"""纯代码的切窗、预算分包及保守归并。不会丢弃章节中段或另行调用模型。"""

from __future__ import annotations

import json
import math
from typing import Any, Iterable

from ..llm import LLMError


def windows(content: str, limit: int) -> list[str]:
    result = []
    while len(content) > limit:
        boundary = content.rfind("\n", 0, limit)
        end = boundary + 1 if boundary >= 0 else limit
        result.append(content[:end])
        content = content[end:]
    if content or not result:
        result.append(content)
    return result


def packets(records: Iterable[str], capacity: int) -> list[str]:
    """保留所有文字；极长单条笔记按连续片段分包。"""
    if capacity < 1:
        raise LLMError("综合输入预算不足，请调大 synthesis_char_budget。", retryable=False)
    result, current = [], ""
    for record in records:
        text = record + "\n"
        if current and len(text) <= capacity and len(current) + len(text) > capacity:
            result.append(current)
            current = ""
        while text:
            size = min(len(text), capacity - len(current))
            current += text[:size]
            text = text[size:]
            if len(current) == capacity:
                result.append(current)
                current = ""
    if current:
        result.append(current)
    return result


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def combine_characters(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """别名交集表示模型已明确确认同一人；保留所有批次的事实与弧光。"""
    result: list[dict[str, Any]] = []
    for item in items:
        names = {str(n).strip().lower() for n in [item.get("name", ""), *strings(item.get("aliases"))] if n}
        matched = []
        for old in result:
            old_names = {str(n).strip().lower() for n in [old.get("name", ""), *strings(old.get("aliases"))] if n}
            if names & old_names:
                matched.append(old)
                names |= old_names
        merged = dict(item)
        for old in reversed(matched):
            result.remove(old)
            for key, value in old.items():
                if isinstance(value, list):
                    merged[key] = unique(value + (merged.get(key) if isinstance(merged.get(key), list) else []))
                elif value and not merged.get(key):
                    merged[key] = value
        if matched:
            merged["aliases"] = unique(strings(merged.get("aliases")) +
                                       [str(x["name"]) for x in [*matched, item]
                                        if x.get("name") and x["name"] != merged.get("name")])
            merged["aliases"] = [alias for alias in merged["aliases"]
                                 if alias.strip().lower() != str(merged.get("name", "")).strip().lower()]
        result.append(merged)
    # 新条目的多个别名可能把两个此前独立的人连接起来，再执行到稳定。
    return combine_characters(result) if len(result) < len(items) else result


def strings(value: Any) -> list[str]:
    return [x for x in value if isinstance(x, str)] if isinstance(value, list) else []


def unique(items: list[Any]) -> list[Any]:
    seen: set[str] = set()
    result = []
    for item in items:
        key = dumps(item)
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def prune_events(events: list[Any], chapter_count: int) -> list[Any]:
    target = math.floor(max(120, chapter_count * 1.2))
    if len(events) <= target:
        return events
    ranked = sorted(events, key=lambda e: -e.weight)  # 同分保持原文顺序
    mandatory: set[str] = set()
    chapters: set[int] = set()
    lines: dict[str, list[Any]] = {}
    for event in ranked:
        if event.chapter not in chapters:
            mandatory.add(event.id)
            chapters.add(event.chapter)
    for event in events:
        for line in event.plotlines:
            lines.setdefault(line, []).append(event)
    for group in lines.values():
        ordered = sorted(group, key=lambda e: e.chapter)
        mandatory.update((ordered[0].id, ordered[-1].id))
    # 首尾与逐章覆盖优先，必要时允许超过软上限。
    for event in ranked:
        if len(mandatory) >= target:
            break
        mandatory.add(event.id)
    return [event for event in events if event.id in mandatory]
