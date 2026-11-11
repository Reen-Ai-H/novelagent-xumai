"""拆解管线：逐章抽取（并发、可断点续跑）→ 人物合并 → 剧情结构 → 关系/伏笔/设定 → 一次性发布。

    extract   每章一次调用，结果缓存在 chapters.extraction，重启后不重复花钱
    cast      全书人物笔记 → 人物卡
    plot      章节概要 + 事件清单 → 总览、剧情线、事件节拍
    threads   关系/伏笔/设定笔记 → 合并去重
    finalize  名字映射为 id、校验证据、事务发布

模型输出一律当作不可信输入：逐条校验，坏条目丢弃而不是让整本失败。
"""

from __future__ import annotations

import asyncio
import logging
from collections import Counter
from typing import Any, TypeVar, get_args

from pydantic import ValidationError

from .. import schemas as S
from ..config import Settings
from ..llm import LLM, LLMError, call_with_retry
from ..store import Store, new_id, now
from . import prompts as P

logger = logging.getLogger("xumai.pipeline")
M = TypeVar("M", bound=S.Model)


class Cancelled(Exception):
    pass


def _safe(model: type[M], data: Any) -> M | None:
    try:
        return model.model_validate(data)
    except (ValidationError, TypeError):
        return None


def _list(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = data.get(key)
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _clip(value: Any, low: int, high: int, default: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def _norm(name: Any) -> str:
    return str(name or "").strip().lower()


class Analysis:
    def __init__(self, store: Store, llm: LLM, settings: Settings, job_id: str, book_id: str) -> None:
        self.store, self.llm, self.settings = store, llm, settings
        self.job_id, self.book_id = job_id, book_id
        self.title = ""
        self.chapters: list[dict[str, Any]] = []

    # ---------- 基础设施 ----------

    def _progress(self, **fields: Any) -> None:
        if self.store.job_status(self.job_id) == "cancelled":
            raise Cancelled()
        self.store.update_job(self.job_id, **fields)

    async def _ask(self, system: str, user: str) -> dict[str, Any]:
        data, usage = await call_with_retry(self.llm, system, user)
        self.store.update_job(
            self.job_id,
            add_prompt_tokens=usage.prompt_tokens,
            add_completion_tokens=usage.completion_tokens,
        )
        return data

    # ---------- 阶段 1：逐章抽取 ----------

    def _window(self, content: str) -> str:
        limit = self.settings.chapter_char_limit
        if len(content) <= limit:
            return content
        head = int(limit * 0.7)
        return content[:head] + "\n……（中间部分省略）……\n" + content[-(limit - head):]

    def _roster(self, before: int) -> str:
        names: Counter[str] = Counter()
        for ch in self.chapters:
            if ch["idx"] < before and ch["extraction"]:
                for c in _list(ch["extraction"], "characters"):
                    if c.get("name"):
                        names[str(c["name"])] += 1
        return "、".join(n for n, _ in names.most_common(40)) or "（暂无）"

    async def _extract(self) -> None:
        todo = [ch for ch in self.chapters if not ch["extraction"]]
        done = len(self.chapters) - len(todo)
        self._progress(stage="extract", total=len(self.chapters), done=done,
                       message="正在逐章阅读")
        gate = asyncio.Semaphore(self.settings.llm_concurrency)
        lock = asyncio.Lock()

        async def work(ch: dict[str, Any]) -> None:
            nonlocal done
            async with gate:
                user = P.EXTRACT_USER.format(
                    title=self.title, roster=self._roster(ch["idx"]), index=ch["idx"],
                    chapter_title=ch["title"], content=self._window(ch["content"]),
                )
                data = await self._ask(P.EXTRACT_SYSTEM, user)
                ch["extraction"] = data
                self.store.save_extraction(self.book_id, ch["idx"], data)
                async with lock:
                    done += 1
                    self._progress(done=done, message=f"已读完 {done}/{len(self.chapters)} 章")

        results = await asyncio.gather(*(work(ch) for ch in todo), return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result

    # ---------- 阶段 2-4：全书综合 ----------

    async def _cast(self) -> list[dict[str, Any]]:
        self._progress(stage="cast", message="正在整理人物")
        lines = []
        for ch in self.chapters:
            for c in _list(ch["extraction"], "characters"):
                aliases = "／".join(map(str, c.get("aliases") or []))
                facts = "；".join(map(str, c.get("facts") or []))
                lines.append(f"第{ch['idx']}章 {c.get('name')}"
                             f"{'（' + aliases + '）' if aliases else ''}：{facts}")
        if not lines:
            return []
        data = await self._ask(P.CAST_SYSTEM, f"作品：《{self.title}》\n人物笔记：\n" + "\n".join(lines))
        return _list(data, "characters")

    def _event_table(self) -> dict[str, dict[str, Any]]:
        table: dict[str, dict[str, Any]] = {}
        for ch in self.chapters:
            for n, e in enumerate(_list(ch["extraction"], "events"), 1):
                if e.get("title"):
                    table[f"E{ch['idx']}-{n}"] = {**e, "chapter": ch["idx"]}
        return table

    async def _plot(self, events: dict[str, dict[str, Any]]) -> dict[str, Any]:
        self._progress(stage="plot", message="正在梳理剧情线")
        lines = []
        for ch in self.chapters:
            lines.append(f"第{ch['idx']}章《{ch['title']}》：{ch['extraction'].get('summary', '')}")
            for eid, e in events.items():
                if e["chapter"] == ch["idx"]:
                    lines.append(f"  [{eid}] {e['title']}：{e.get('summary', '')}")
        return await self._ask(P.PLOT_SYSTEM, f"作品：《{self.title}》共 {len(self.chapters)} 章\n" + "\n".join(lines))

    async def _threads(self, names: list[str]) -> dict[str, Any]:
        self._progress(stage="threads", message="正在连接关系与伏笔")
        rel, fore, sets = [], [], []
        for ch in self.chapters:
            x = ch["extraction"]
            rel += [f"第{ch['idx']}章 {r.get('a')}—{r.get('b')}（{r.get('label', '')}）：{r.get('note', '')}"
                    for r in _list(x, "relationships")]
            fore += [f"第{ch['idx']}章 [{f.get('type', 'plant')}] {f.get('title')}：{f.get('detail', '')}"
                     for f in _list(x, "foreshadowing")]
            sets += [f"第{ch['idx']}章 {s.get('name')}（{s.get('category', '')}）：{s.get('description', '')}"
                     for s in _list(x, "settings")]
        user = (f"作品：《{self.title}》\n人物名单：{'、'.join(names)}\n\n关系笔记：\n" + "\n".join(rel)
                + "\n\n伏笔笔记：\n" + "\n".join(fore) + "\n\n设定笔记：\n" + "\n".join(sets))
        return await self._ask(P.THREADS_SYSTEM, user)

    # ---------- 阶段 5：组装与发布 ----------

    def _finalize(self, cast: list[dict[str, Any]], events: dict[str, dict[str, Any]],
                  plot: dict[str, Any], threads: dict[str, Any]) -> None:
        self._progress(stage="finalize", message="正在生成作品图谱")
        kept = self.store.kept_cards(self.book_id)
        kept_keys = {(c.kind, _norm(getattr(c, "name", None) or getattr(c, "title", "")))  # type: ignore[attr-defined]
                     for c in kept}
        # Reuse previous character ids so protected relationships/events keep
        # pointing at the same people when unedited AI cards are replaced.
        previous_characters = {_norm(name): cid for name, cid in
                               self.store.character_ids(self.book_id).items()}
        cards: list[S.CardBase] = []
        ids: dict[str, str] = {}  # 任意称呼 → character id

        for c in kept:
            if isinstance(c, S.Character):
                for alias in (c.name, *c.aliases):
                    ids[_norm(alias)] = c.id

        characters: list[S.Character] = []
        for raw in cast:
            raw = {**raw, "importance": _clip(raw.get("importance"), 0, 100, 50)}
            card = _safe(S.Character, raw)
            if card is None or not card.name.strip() or ("character", _norm(card.name)) in kept_keys:
                continue
            card.id = previous_characters.get(_norm(card.name)) or new_id("c")
            for alias in (card.name, *card.aliases):
                ids.setdefault(_norm(alias), card.id)
            characters.append(card)

        def who(names: Any) -> list[str]:
            found = [ids.get(_norm(n)) for n in (names if isinstance(names, list) else [])]
            return list(dict.fromkeys(i for i in found if i))

        # 出场章节、原文证据、章节摘要
        presence: dict[str, set[int]] = {}
        evidence: dict[str, list[S.Evidence]] = {}
        digests: list[S.ChapterDigest] = []
        for ch in self.chapters:
            x, present = ch["extraction"], []
            for c in _list(x, "characters"):
                cid = ids.get(_norm(c.get("name"))) or next(
                    (ids[_norm(a)] for a in c.get("aliases") or [] if _norm(a) in ids), None)
                if not cid:
                    continue
                present.append(cid)
                presence.setdefault(cid, set()).add(ch["idx"])
                quote = str(c.get("quote") or "").strip()
                if 4 <= len(quote) <= 200 and quote in ch["content"]:
                    evidence.setdefault(cid, []).append(S.Evidence(chapter=ch["idx"], quote=quote))
            digests.append(S.ChapterDigest(
                index=ch["idx"], title=ch["title"], words=ch["word_count"],
                summary=str(x.get("summary") or ""), tension=_clip(x.get("tension"), 0, 100, 30),
                pov=str(x.get("pov") or ""), characters=list(dict.fromkeys(present)),
            ))
        for card in characters:
            card.chapters = sorted(presence.get(card.id, ()))
            card.evidence = evidence.get(card.id, [])[:6]
            card.arc_stages = [s for s in card.arc_stages if s.chapter <= len(self.chapters)]
        cards += characters

        # 剧情线与事件
        line_of: dict[str, list[str]] = {}
        kept_lines = {_norm(c.title): c for c in kept if isinstance(c, S.Plotline)}
        for raw in _list(plot, "plotlines"):
            card = _safe(S.Plotline, {**raw, "characters": who(raw.get("characters"))})
            if card is None:
                continue
            existing = kept_lines.get(_norm(card.title))
            if existing:
                card.id = existing.id
            else:
                card.id = new_id("c")
                cards.append(card)
            for eid in raw.get("events") or []:
                line_of.setdefault(str(eid), []).append(card.id)
        beats = {str(e.get("id")): e for e in _list(plot, "events")}
        for eid, e in events.items():
            meta = beats.get(eid, {})
            card = _safe(S.Event, {
                "chapter": e["chapter"], "title": e["title"], "summary": e.get("summary") or "",
                "beat": meta.get("beat") if meta.get("beat") in get_args(S.Beat) else "development",
                "weight": _clip(meta.get("weight", e.get("weight")), 1, 5, 3),
                "plotlines": line_of.get(eid, []), "characters": who(e.get("characters")),
            })
            if card and not any(isinstance(c, S.Event) and c.chapter == card.chapter
                                and _norm(c.title) == _norm(card.title) for c in kept):
                card.id = new_id("c")
                cards.append(card)

        # 关系、伏笔、设定
        seen_pairs = {frozenset((c.source, c.target)) for c in kept if isinstance(c, S.Relationship)}
        for raw in _list(threads, "relationships"):
            a, b = ids.get(_norm(raw.get("a"))), ids.get(_norm(raw.get("b")))
            if not a or not b or a == b or frozenset((a, b)) in seen_pairs:
                continue
            card = _safe(S.Relationship, {**raw, "source": a, "target": b,
                                          "strength": _clip(raw.get("strength"), 1, 5, 3)})
            if card:
                seen_pairs.add(frozenset((a, b)))
                card.id = new_id("c")
                cards.append(card)
        for raw in _list(threads, "foreshadowings"):
            card = _safe(S.Foreshadowing, {**raw, "characters": who(raw.get("characters"))})
            if card and ("foreshadowing", _norm(card.title)) not in kept_keys:
                card.id = new_id("c")
                cards.append(card)
        for raw in _list(threads, "settings"):
            card = _safe(S.Setting, raw)
            if card and ("setting", _norm(card.name)) not in kept_keys:
                card.id = new_id("c")
                cards.append(card)

        overview = _safe(S.Overview, plot.get("overview")) or S.Overview()
        self.store.publish_analysis(self.book_id, overview, digests, cards)

    async def run(self) -> None:
        book_chapters = self.store.chapters_raw(self.book_id)
        if not book_chapters:
            raise LLMError("这本书没有可分析的章节。", retryable=False)
        self.chapters = book_chapters
        self.title = self.store.book_title(self.book_id)
        self.store.update_job(self.job_id, provider=self.llm.provider, model=self.llm.model)
        await self._extract()
        cast = await self._cast()
        events = self._event_table()
        plot = await self._plot(events)
        names = [str(c.get("name")) for c in cast if c.get("name")]
        threads = await self._threads(names)
        self._finalize(cast, events, plot, threads)


async def run_job(store: Store, llm: LLM | None, settings: Settings, job_id: str, book_id: str) -> None:
    """执行一个任务并把结局写回 jobs/books。任何异常都落成可重试的失败，不让 worker 崩溃。"""

    try:
        if llm is None:
            raise LLMError("还没有配置可用的模型：请在 .env 中填写 API Key，或安装并登录 Codex CLI。",
                           retryable=False)
        await Analysis(store, llm, settings, job_id, book_id).run()
        store.update_job(job_id, status="done", stage="done", message="拆解完成", finished_at=now())
    except Cancelled:
        logger.info("job %s cancelled", job_id)
    except LLMError as exc:
        _fail(store, job_id, book_id, str(exc))
    except Exception as exc:  # noqa: BLE001 - worker 必须存活；异常文本可能含正文，只记类型和位置
        tb = exc.__traceback__
        while tb and tb.tb_next:
            tb = tb.tb_next
        where = f"{tb.tb_frame.f_code.co_filename}:{tb.tb_lineno}" if tb else "?"
        logger.error("job %s crashed: %s at %s", job_id, type(exc).__name__, where)
        _fail(store, job_id, book_id, "拆解过程出现意外错误，可以直接重试，已读完的章节不会重复计费。")


def _fail(store: Store, job_id: str, book_id: str, message: str) -> None:
    if store.job_status(job_id) == "cancelled":
        return
    store.update_job(job_id, status="failed", stage="failed", error=message, finished_at=now())
    store.set_book_status(book_id, "failed")
