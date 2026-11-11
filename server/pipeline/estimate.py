"""拆解前粗估。笔记长度和归并压缩率未知，不能用作账单或精确配额。"""

import math
from typing import Any

from ..config import Settings
from ..schemas import AnalysisEstimate
from . import prompts as P
from .scaling import windows


def estimate(chapters: list[dict[str, Any]], settings: Settings) -> AnalysisEstimate:
    chars = sum(len(ch["content"]) for ch in chapters)
    unread = [ch for ch in chapters if not ch.get("extraction")]
    extracts = sum(len(windows(ch["content"], settings.chapter_char_limit)) for ch in unread)
    prompt_chars = sum(len(ch["content"]) for ch in unread) + extracts * (len(P.EXTRACT_SYSTEM) + 500)
    calls = extracts
    # 三阶段笔记各按原文的 10% 加每章固定概要开销估计，归并按约 50% 压缩估计。
    notes = chars * 0.1 + len(chapters) * 200
    for system, reducer in ((P.CAST_SYSTEM, P.CAST_MERGE_SYSTEM),
                            (P.PLOT_SYSTEM, P.PLOT_MERGE_SYSTEM),
                            (P.THREADS_SYSTEM, P.THREADS_MERGE_SYSTEM)):
        capacity = max(1, settings.synthesis_char_budget * 0.75 - len(system) - 300)
        batches = max(1, math.ceil(notes / capacity))
        calls += batches
        prompt_chars += notes + batches * (len(system) + 300)
        while batches > 1:
            batches = math.ceil(batches / 2)
            calls += batches
            prompt_chars += batches * (len(reducer) + min(notes * 0.5, capacity) + 300)
    return AnalysisEstimate(chapters=len(chapters), chars=chars, calls=calls,
                            prompt_tokens_estimate=math.ceil(prompt_chars * 0.7))
