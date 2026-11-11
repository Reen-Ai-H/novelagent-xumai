"""手动评测工具（会调用真实模型，不进入 CI）。正文与临时数据库不会写进报告。"""

from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server import ingest
from server.config import Settings
from server.llm import LLM, LLMError, Usage, build_llm
from server.pipeline.runner import run_job
from server.schemas import Board
from server.store import Store


class CountingLLM:
    def __init__(self, llm: LLM) -> None:
        self.llm = llm
        self.provider, self.model = llm.provider, llm.model
        self.calls = 0

    async def json(self, system: str, user: str) -> tuple[dict[str, Any], Usage]:
        self.calls += 1
        return await self.llm.json(system, user)


def statistics(board: Board, texts: dict[int, str], *, discarded_items: int = 0) -> dict[str, Any]:
    """只统计，不调用模型；引用命中率的分母为已发布证据数，空集合返回 None。"""
    kinds = ("characters", "relationships", "plotlines", "events", "foreshadowings", "settings")
    cards = [c for kind in kinds for c in getattr(board, kind)]
    evidence = [e for c in cards for e in c.evidence]
    hits = sum(bool(e.quote) and e.quote in texts.get(e.chapter, "") for e in evidence)
    ids = {c.id for c in board.characters}
    refs = sum(r.source not in ids or r.target not in ids for r in board.relationships)
    refs += sum(any(cid not in ids for cid in e.characters) for e in board.events)
    events_per_line = Counter(line for e in board.events for line in e.plotlines)
    return {
        "counts": {kind: len(getattr(board, kind)) for kind in kinds},
        "evidence_count": len(evidence), "evidence_hits": hits,
        "evidence_hit_rate": hits / len(evidence) if evidence else None,
        "invalid_character_references": refs,
        "characters_without_chapters": sum(not c.chapters for c in board.characters),
        "plotlines_without_events": sum(not events_per_line[p.id] for p in board.plotlines),
        "unpaired_foreshadowings": sum(not f.payoffs for f in board.foreshadowings),
        "discarded_items": discarded_items, "events_per_line": dict(events_per_line),
    }


def _cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def render_report(board: Board, stats: dict[str, Any], *, elapsed: float, calls: int) -> str:
    job = board.book.job
    rate = stats["evidence_hit_rate"]
    lines = [f"# 拆解评测 · {_cell(board.book.title)}", "",
             f"- 状态：{board.book.status}；{_cell(job.message if job else '')}",
             f"- 模型：{_cell(job.provider if job else '')} / {_cell(job.model if job else '')}",
             f"- 耗时：{elapsed:.2f} 秒", f"- 调用次数（含重试）：{calls}",
             f"- token：输入 {job.prompt_tokens if job else 0}，输出 {job.completion_tokens if job else 0}",
             "- Codex 通道未返回用量时 token 显示 0，表示未知。", "", "## 卡片数量", "",
             "| 类型 | 数量 |", "| --- | ---: |"]
    lines += [f"| {kind} | {count} |" for kind, count in stats["counts"].items()]
    lines += ["", "## 人物", "", "| 名字 | 别名 | 定位 | 出场章数 |", "| --- | --- | --- | ---: |"]
    lines += [f"| {_cell(c.name)} | {_cell('、'.join(c.aliases))} | {_cell(c.role)} | {len(c.chapters)} |"
              for c in board.characters]
    lines += ["", "## 剧情线", "", "| 剧情线 | 事件数 |", "| --- | ---: |"]
    lines += [f"| {_cell(p.title)} | {stats['events_per_line'].get(p.id, 0)} |" for p in board.plotlines]
    lines += ["", "## 自动体检", "",
              f"- 未配对伏笔：{stats['unpaired_foreshadowings']}",
              f"- 已发布证据原文命中率：{'无证据，无法计算' if rate is None else f'{rate:.1%}'}"
              f"（{stats['evidence_hits']}/{stats['evidence_count']}）",
              f"- 引用不存在人物的关系/事件：{stats['invalid_character_references']}",
              f"- 出场章节为空的人物：{stats['characters_without_chapters']}",
              f"- 无事件剧情线：{stats['plotlines_without_events']}",
              f"- 校验丢弃条目（含无效引用证据）：{stats['discarded_items']}",
              "", "证据命中率检查发布后的引用；模型未通过校验的条目计入丢弃数。", ""]
    if job and job.error:
        lines += [f"任务错误：{_cell(job.error)}", ""]
    return "\n".join(lines)


async def evaluate(path: Path, provider: str | None, out: Path) -> bool:
    # 供应商密钥可由进程环境提供；不加载 .env。
    kwargs = {"LLM_PROVIDER": provider} if provider else {}
    with tempfile.TemporaryDirectory(prefix="xumai-eval-") as directory:
        cfg = Settings(_env_file=None, XUMAI_DATA_DIR=directory, XUMAI_SEED_DEMO=False, **kwargs)
        llm = build_llm(cfg)
        if llm is None:
            raise LLMError("没有可用的模型，请配置供应商环境变量或登录 Codex CLI。", retryable=False)
        counted = CountingLLM(llm)
        try:
            text = ingest.decode_upload(path.name, path.read_bytes())
            store = Store(cfg.db_path)
            book_id = store.create_book("local", path.stem, ingest.split_chapters(text))
            job = store.enqueue_job("local", book_id)
            store.claim_job()
            started = time.perf_counter()
            analysis = await run_job(store, counted, cfg, job.id, book_id)
            elapsed = time.perf_counter() - started
            board = store.board("local", book_id)
            texts = {ch["idx"]: ch["content"] for ch in store.chapters_raw(book_id)}
            stats = statistics(board, texts, discarded_items=analysis.discarded_items if analysis else 0)
            out.write_text(render_report(board, stats, elapsed=elapsed, calls=counted.calls), encoding="utf-8")
            return board.book.status == "ready"
        finally:
            close = getattr(llm, "aclose", None)
            if close:
                await close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("novel", type=Path)
    parser.add_argument("--provider", choices=("codex", "openai", "deepseek"))
    parser.add_argument("--out", type=Path, default=Path("report.md"))
    args = parser.parse_args()
    try:
        success = asyncio.run(evaluate(args.novel, args.provider, args.out))
    except (OSError, ingest.IngestError, LLMError) as exc:
        # 文件异常可能含路径，模型异常已由 LLM 出口脱敏，不输出正文或原始响应。
        print(str(exc) if isinstance(exc, (ingest.IngestError, LLMError)) else "无法读取输入或写入报告。",
              file=sys.stderr)
        return 1
    print(f"报告已写入 {args.out}")
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
