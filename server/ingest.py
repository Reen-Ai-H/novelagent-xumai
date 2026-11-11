"""导入：把上传的文件变成 [(章节标题, 正文)]。

当前支持 TXT / Markdown 与直接粘贴。DOCX / EPUB 见 docs/tasks/T2（交给 Codex 实现），
实现时只需要在 decode_upload 里按扩展名分派，split_chapters 不用动。
"""

from __future__ import annotations

import re

_NUM = r"[0-9０-９零〇一二两三四五六七八九十百千万]+"
_HEADING = re.compile(
    rf"^[ \t　#]*(?:"
    rf"第{_NUM}[章回节卷集部篇幕话][^\n]{{0,40}}"
    rf"|(?:序章|序言|楔子|引子|前言|尾声|后记|终章|番外)[^\n]{{0,30}}"
    rf"|Chapter\s+\d+[^\n]{{0,40}}"
    rf"|{_NUM}[、.．]\s*[^\n]{{1,30}}"
    rf")[ \t　]*$",
    re.MULTILINE | re.IGNORECASE,
)
FALLBACK_CHUNK = 4000


class IngestError(ValueError):
    """面向用户的导入错误，message 可直接展示。"""


def decode_upload(filename: str, raw: bytes) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "txt"
    if ext not in {"txt", "md", "markdown", "text"}:
        raise IngestError(f"暂不支持 .{ext} 文件，请先转换为 TXT 或 Markdown。")
    for encoding in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise IngestError("无法识别文件编码，请另存为 UTF-8 后重试。")


def normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("﻿", "")
    text = re.sub(r"[ \t　]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def split_chapters(text: str) -> list[tuple[str, str]]:
    """按章节标题切分；识别不出标题时按长度在段落边界切成「第 N 部分」。"""

    text = normalize(text)
    if not text:
        raise IngestError("没有读到正文内容。")
    marks = [m for m in _HEADING.finditer(text)]
    # 标题过少说明多半是误判（例如正文里的编号列表），退回按长度切分。
    if len(marks) >= 2:
        chapters: list[tuple[str, str]] = []
        preface = text[: marks[0].start()].strip()
        if len(preface) > 200:
            chapters.append(("开篇", preface))
        for i, mark in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
            body = text[mark.end():end].strip()
            title = mark.group().strip(" \t　#")
            if body:
                chapters.append((title, body))
        if chapters:
            return chapters
    return _split_by_length(text)


def _split_by_length(text: str) -> list[tuple[str, str]]:
    parts: list[str] = []
    buffer = ""
    for paragraph in text.split("\n"):
        buffer += paragraph + "\n"
        if len(buffer) >= FALLBACK_CHUNK:
            parts.append(buffer.strip())
            buffer = ""
    if buffer.strip():
        parts.append(buffer.strip())
    return [(f"第 {i + 1} 部分", part) for i, part in enumerate(parts)]


def guess_title(filename: str, text: str) -> str:
    stem = re.sub(r"\.[^.]+$", "", filename or "").strip()
    stem = re.sub(r"[《》\[\]【】]|(全本|完本|精校版?|txt|TXT|下载)", "", stem).strip(" -_")
    if stem:
        return stem[:60]
    first = normalize(text).split("\n", 1)[0].strip(" #《》")
    return first[:30] or "未命名作品"
