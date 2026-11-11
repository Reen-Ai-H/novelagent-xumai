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
from .scaling import combine_characters, dumps, packets, prune_events, strings, unique, windows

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
    except (TypeError, ValueError, OverflowError):
        return default


def _norm(name: Any) -> str:
    return str(name or "").strip().lower()


class Analysis:
    def __init__(self, store: Store, llm: LLM, settings: Settings, job_id: str, book_id: str) -> None:
        self.store, self.llm, self.settings = store, llm, settings
        self.job_id, self.book_id = job_id, book_id
        self.title = ""
        self.chapters: list[dict[str, Any]] = []
        self.failed_chapters: list[int] = []
        self.discarded_items = 0
        self.calls = 0

    def _safe(self, model: type[M], data: Any) -> M | None:
        if issubclass(model, S.CardBase) and isinstance(data, dict):
            data = {**data, "evidence": []}  # 证据只从逐章抽取中逐字核对后组装。
        result = _safe(model, data)
        if result is None:
            self.discarded_items += 1
        return result

    def _items(self, data: dict[str, Any], key: str) -> list[dict[str, Any]]:
        return _list(data, key)

    # ---------- 基础设施 ----------

    def _progress(self, **fields: Any) -> None:
        if self.store.job_status(self.job_id) == "cancelled":
            raise Cancelled()
        self.store.update_job(self.job_id, **fields)

    async def _ask(self, system: str, user: str) -> dict[str, Any]:
        self._progress()
        self.calls += 1
        data, usage = await call_with_retry(self.llm, system, user)
        for key in ("characters", "events", "plotlines", "relationships", "foreshadowing",
                    "foreshadowings", "settings"):
            if key not in data:
                continue
            value = data[key]
            if isinstance(value, list):
                self.discarded_items += sum(not isinstance(v, dict) for v in value)
            else:
                self.discarded_items += 1
            data[key] = _list(data, key)
        self.store.update_job(
            self.job_id,
            add_prompt_tokens=usage.prompt_tokens,
            add_completion_tokens=usage.completion_tokens,
        )
        return data

    # ---------- 阶段 1：逐章抽取 ----------

    def _window(self, content: str) -> list[str]:
        return windows(content, self.settings.chapter_char_limit)

    def _merge_windows(self, parts: list[dict[str, Any]]) -> dict[str, Any]:
        if len(parts) == 1:
            return parts[0]
        result: dict[str, Any] = {
            "summary": "\n".join(str(p.get("summary") or "") for p in parts)[:1500],
            "tension": max(_clip(p.get("tension"), 0, 100, 30) for p in parts),
            "pov": next((p.get("pov") for p in parts if isinstance(p.get("pov"), str)), ""),
        }
        for key in ("characters", "events", "relationships", "foreshadowing", "settings"):
            items = [item for p in parts for item in self._items(p, key)]
            result[key] = combine_characters(items) if key == "characters" else items
        return result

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
        fatal_error: LLMError | None = None

        async def work(ch: dict[str, Any]) -> None:
            nonlocal done, fatal_error
            async with gate:
                if fatal_error is not None:
                    raise fatal_error
                try:
                    parts = []
                    for content in self._window(ch["content"]):
                        user = P.EXTRACT_USER.format(
                            title=self.title, roster=self._roster(ch["idx"]), index=ch["idx"],
                            chapter_title=ch["title"], content=content,
                        )
                        parts.append(await self._ask(P.EXTRACT_SYSTEM, user))
                    data = self._merge_windows(parts)
                    ch["extraction"] = data
                    self.store.save_extraction(self.book_id, ch["idx"], data)
                except LLMError as exc:
                    if not exc.retryable:
                        fatal_error = exc
                        raise
                    self.failed_chapters.append(ch["idx"])
                    # 只在内存中占位，不缓存失败；续跑仍会重读此章。
                    ch["extraction"] = {}
                async with lock:
                    done += 1
                    self._progress(done=done, message=f"已处理 {done}/{len(self.chapters)} 章")

        tasks = [asyncio.create_task(work(ch)) for ch in todo]
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        if len(self.failed_chapters) > min(10, len(self.chapters) // 20):
            raise LLMError(f"有 {len(self.failed_chapters)} 章未读完，超过容错范围，请重试。")

    # ---------- 阶段 2-4：全书综合 ----------

    async def _bounded(self, system: str, user: str) -> dict[str, Any]:
        if len(system) + len(user) > self.settings.synthesis_char_budget:
            raise LLMError("综合输入超过字符预算，请调大 synthesis_char_budget。", retryable=False)
        return await self._ask(system, user)

    async def _map(self, system: str, prefix: str, lines: list[str], *, roster: bool = False,
                   names: list[str] | None = None) -> list[dict[str, Any]]:
        budget = self.settings.synthesis_char_budget
        reserve = budget // 4 if roster or names else 0
        chunks = packets(lines, budget - len(system) - len(prefix) - reserve)
        known: list[dict[str, Any]] = []
        results = []
        for chunk in chunks or [""]:
            header = ""
            if reserve:
                entries = ([str(c.get("name", "")) + "（" + "／".join(strings(c.get("aliases"))) + "）"
                            for c in known] if roster else names or [])
                # 按完整条目传递，名单本身也必须服从输入预算。
                header = "已确定人物（含别名）：\n"
                for entry in entries:
                    if len(header) + len(entry) + 1 > reserve:
                        break
                    header += entry + "\n"
            data = await self._bounded(system, prefix + header + chunk)
            results.append(data)
            if roster:
                known = combine_characters(known + self._items(data, "characters"))
        return results

    def _combine(self, kind: str, results: list[dict[str, Any]]) -> dict[str, Any]:
        keys = {"cast": ("characters",), "plot": ("plotlines", "events"),
                "threads": ("relationships", "foreshadowings", "settings")}[kind]
        combined: dict[str, Any] = {}
        for key in keys:
            items = [item for result in results for item in self._items(result, key)]
            if kind == "cast":
                combined[key] = combine_characters(items)
                continue
            grouped: dict[str, dict[str, Any]] = {}
            for item in items:
                if key == "relationships":
                    identity = dumps(sorted([_norm(item.get("a")), _norm(item.get("b"))]))
                else:
                    identity = _norm(item.get("id") if key == "events" else
                                     item.get("title") or item.get("name"))
                if not identity:
                    self.discarded_items += 1
                    continue
                old = grouped.get(identity, {})
                merged = {**old, **item}
                for field, value in old.items():
                    if isinstance(value, list) and isinstance(item.get(field), list):
                        merged[field] = unique(value + item[field])
                if key == "foreshadowings" and merged.get("payoffs"):
                    merged["status"] = "resolved" if any(
                        x.get("status") == "resolved" for x in (old, item)) else "partial"
                grouped[identity] = merged
            combined[key] = list(grouped.values())
        if kind == "plot":
            combined["overview"] = next((r["overview"] for r in reversed(results) if r.get("overview")), {})
        return combined

    async def _reduce(self, kind: str, results: list[dict[str, Any]]) -> dict[str, Any]:
        if len(results) == 1:
            return results[0]
        system = {"cast": P.CAST_MERGE_SYSTEM, "plot": P.PLOT_MERGE_SYSTEM,
                  "threads": P.THREADS_MERGE_SYSTEM}[kind]
        prefix = f"作品：《{self.title[:200]}》\n中间结果（连续片段，按原顺序）：\n"
        capacity = self.settings.synthesis_char_budget - len(system) - len(prefix)
        # 剧情线用来源编号归并，事件成员与节拍在代码中保留，避免千章事件表反复送入模型。
        sources: dict[str, list[str]] = {}
        beats = [e for r in results for e in self._items(r, "events")] if kind == "plot" else []
        if kind == "plot":
            for r in results:
                r.pop("events", None)
                for line in self._items(r, "plotlines"):
                    ref = f"L{len(sources) + 1}"
                    sources[ref] = strings(line.get("events"))
                    line["events"] = [ref]
        if kind == "threads":
            serial = 0
            for result in results:
                for key in ("relationships", "foreshadowings", "settings"):
                    for item in self._items(result, key):
                        serial += 1
                        item["sources"] = [f"T{serial}"]
        combined = self._combine(kind, results)
        def records(data: dict[str, Any]) -> list[str]:
            return [dumps({key: [item]}) for key, value in data.items() if isinstance(value, list)
                    for item in value] + ([dumps({"overview": data["overview"]})]
                                         if data.get("overview") else [])

        chunks = packets([record for r in results for record in records(r)], capacity) or [""]
        # 分层归并。模型输出不收敛时保守保留所有中间卡片，避免死循环或丢失记录。
        for _ in range(8):
            reduced = [await self._bounded(system, prefix + chunk) for chunk in chunks]
            if kind == "plot":
                for result in reduced:
                    for line in self._items(result, "plotlines"):
                        refs = strings(line.get("events"))
                        self.discarded_items += sum(ref not in sources for ref in refs)
                        line["events"] = [ref for ref in refs if ref in sources]
                covered = {ref for r in reduced for line in self._items(r, "plotlines")
                           for ref in strings(line.get("events")) if ref in sources}
                combined["plotlines"] = [line for line in combined["plotlines"]
                                         if not set(strings(line.get("events"))) <= covered]
            if kind == "threads":
                for key in ("relationships", "foreshadowings", "settings"):
                    covered = {ref for r in reduced for item in self._items(r, key)
                               for ref in strings(item.get("sources"))}
                    combined[key] = [item for item in combined[key]
                                     if not (strings(item.get("sources")) and
                                             set(strings(item.get("sources"))) <= covered)]
            combined = self._combine(kind, [combined, *reduced])
            if len(chunks) == 1:
                break
            next_chunks = packets(records(self._combine(kind, reduced)), capacity) or [""]
            if sum(map(len, next_chunks)) >= sum(map(len, chunks)):
                break
            chunks = next_chunks
        if kind == "plot":
            for line in combined.get("plotlines", []):
                line["events"] = unique([eid for ref in strings(line.get("events"))
                                         for eid in sources.get(ref, [])])
            combined["events"] = beats
        return combined

    async def _cast(self) -> list[dict[str, Any]]:
        self._progress(stage="cast", message="正在整理人物")
        lines = []
        for ch in self.chapters:
            for c in _list(ch["extraction"], "characters"):
                aliases = "／".join(strings(c.get("aliases")))
                facts = "；".join(strings(c.get("facts")))
                lines.append(f"第{ch['idx']}章 {c.get('name')}"
                             f"{'（' + aliases + '）' if aliases else ''}：{facts}")
        if not lines:
            return []
        data = await self._reduce("cast", await self._map(
            P.CAST_SYSTEM, f"作品：《{self.title[:200]}》\n人物笔记：\n", lines, roster=True))
        return _list(data, "characters")

    def _event_table(self) -> dict[str, dict[str, Any]]:
        table: dict[str, dict[str, Any]] = {}
        for ch in self.chapters:
            for n, e in enumerate(_list(ch["extraction"], "events"), 1):
                if e.get("title"):
                    table[f"E{ch['idx']}-{n}"] = {**e, "chapter": ch["idx"]}
                else:
                    self.discarded_items += 1
        return table

    async def _plot(self, events: dict[str, dict[str, Any]]) -> dict[str, Any]:
        self._progress(stage="plot", message="正在梳理剧情线")
        lines = []
        by_chapter: dict[int, list[tuple[str, dict[str, Any]]]] = {}
        for eid, event in events.items():
            by_chapter.setdefault(event["chapter"], []).append((eid, event))
        for ch in self.chapters:
            lines.append(f"第{ch['idx']}章《{ch['title']}》：{ch['extraction'].get('summary', '')}")
            for eid, e in by_chapter.get(ch["idx"], []):
                lines.append(f"  [{eid}] {e['title']}：{e.get('summary', '')}")
        return await self._reduce("plot", await self._map(
            P.PLOT_SYSTEM, f"作品：《{self.title[:200]}》共 {len(self.chapters)} 章\n", lines))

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
        lines = [*("关系 " + x for x in rel), *("伏笔 " + x for x in fore), *("设定 " + x for x in sets)]
        return await self._reduce("threads", await self._map(
            P.THREADS_SYSTEM, f"作品：《{self.title[:200]}》\n", lines, names=names))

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
            card = self._safe(S.Character, raw)
            if card is None:
                continue
            if not card.name.strip():
                self.discarded_items += 1
                continue
            if any(_norm(alias) in ids for alias in (card.name, *card.aliases)):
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
                    (ids[_norm(a)] for a in strings(c.get("aliases")) if _norm(a) in ids), None)
                if not cid:
                    continue
                present.append(cid)
                presence.setdefault(cid, set()).add(ch["idx"])
                quote = str(c.get("quote") or "").strip()
                if 4 <= len(quote) <= 200 and quote in ch["content"]:
                    evidence.setdefault(cid, []).append(S.Evidence(chapter=ch["idx"], quote=quote))
                elif quote:
                    self.discarded_items += 1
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
            card = self._safe(S.Plotline, {**raw, "characters": who(raw.get("characters"))})
            if card is None:
                continue
            protected = next((c for c in kept if isinstance(c, S.Plotline)
                              and _norm(c.title) == _norm(card.title)), None)
            if protected:
                card.id = protected.id
            else:
                card.id = new_id("c")
                cards.append(card)
            for eid in strings(raw.get("events")):
                line_of.setdefault(str(eid), []).append(card.id)
        beats = {str(e.get("id")): e for e in _list(plot, "events")}
        for eid, e in events.items():
            if ("event", _norm(e["title"])) in kept_keys:
                continue
            meta = beats.get(eid, {})
            card = self._safe(S.Event, {
                "chapter": e["chapter"], "title": e["title"], "summary": e.get("summary") or "",
                "beat": meta.get("beat") if meta.get("beat") in get_args(S.Beat) else "development",
                "weight": _clip(meta.get("weight", e.get("weight")), 1, 5, 3),
                "plotlines": line_of.get(eid, []), "characters": who(e.get("characters")),
            })
            if card and not any(isinstance(c, S.Event) and c.chapter == card.chapter
                                and _norm(c.title) == _norm(card.title) for c in kept):
                card.id = new_id("c")
                cards.append(card)

        selected = prune_events([c for c in cards if isinstance(c, S.Event)], len(self.chapters))
        selected_ids = {c.id for c in selected}
        cards = [c for c in cards if not isinstance(c, S.Event) or c.id in selected_ids]

        # 关系、伏笔、设定
        seen_pairs = {frozenset((c.source, c.target)) for c in kept if isinstance(c, S.Relationship)}
        for raw in _list(threads, "relationships"):
            a, b = ids.get(_norm(raw.get("a"))), ids.get(_norm(raw.get("b")))
            if (a and b and any(isinstance(c, S.Relationship) and
                               {c.source, c.target} == {a, b} for c in kept)):
                continue
            if not a or not b or a == b or frozenset((a, b)) in seen_pairs:
                self.discarded_items += 1
                continue
            card = self._safe(S.Relationship, {**raw, "source": a, "target": b,
                                          "strength": _clip(raw.get("strength"), 1, 5, 3)})
            if card:
                seen_pairs.add(frozenset((a, b)))
                card.id = new_id("c")
                cards.append(card)
        for raw in _list(threads, "foreshadowings"):
            card = self._safe(S.Foreshadowing, {**raw, "characters": who(raw.get("characters"))})
            if card and ("foreshadowing", _norm(card.title)) not in kept_keys:
                card.id = new_id("c")
                cards.append(card)
        for raw in _list(threads, "settings"):
            card = self._safe(S.Setting, raw)
            if card and ("setting", _norm(card.name)) not in kept_keys:
                card.id = new_id("c")
                cards.append(card)

        overview = self._safe(S.Overview, plot.get("overview", {})) or S.Overview()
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


async def run_job(store: Store, llm: LLM | None, settings: Settings, job_id: str,
                  book_id: str) -> Analysis | None:
    """执行一个任务并把结局写回 jobs/books。任何异常都落成可重试的失败，不让 worker 崩溃。"""

    analysis = None
    try:
        if llm is None:
            raise LLMError("还没有配置可用的模型：请在 .env 中填写 API Key，或安装并登录 Codex CLI。",
                           retryable=False)
        analysis = Analysis(store, llm, settings, job_id, book_id)
        await analysis.run()
        message = (f"拆解完成，有 {len(analysis.failed_chapters)} 章未读完"
                   if analysis.failed_chapters else "拆解完成")
        store.update_job(job_id, status="done", stage="done", message=message, finished_at=now())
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
    return analysis


def _fail(store: Store, job_id: str, book_id: str, message: str) -> None:
    if store.job_status(job_id) == "cancelled":
        return
    store.update_job(job_id, status="failed", stage="failed", error=message, finished_at=now())
    store.set_book_status(book_id, "failed")
