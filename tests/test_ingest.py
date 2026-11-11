import pytest

from server.ingest import FALLBACK_CHUNK, IngestError, decode_upload, guess_title, normalize, split_chapters


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "gb18030", "utf-16", "utf-16-le", "utf-16-be"])
def test_decode(encoding):
    text = "第一章 相遇\n林舟走过旧桥。"
    # BOM-less UTF-16 is ambiguous; explicit endian input uses its BOM.
    raw = text.encode(encoding)
    if encoding == "utf-16-le":
        raw = b"\xff\xfe" + raw
    elif encoding == "utf-16-be":
        raw = b"\xfe\xff" + raw
    assert decode_upload("旧桥.txt", raw) == text


@pytest.mark.parametrize("titles", [
    ["第一章 相遇", "第二章 开门"], ["第1回 相遇", "第2回 开门"],
    ["Chapter 1 Meeting", "Chapter 2 Door"], ["序章", "第一章 相遇"],
    ["楔子", "第一章 相遇"], ["## 第一章 相遇", "## 第二章 开门"],
])
def test_headings(titles):
    result = split_chapters(f"{titles[0]}\n桥上相遇。\n{titles[1]}\n打开门锁。")
    assert result == [(titles[0].lstrip("# "), "桥上相遇。"),
                      (titles[1].lstrip("# "), "打开门锁。")]


def test_fallback_at_paragraph_boundary():
    paragraphs = ["桥" * (FALLBACK_CHUNK // 2)] * 5
    result = split_chapters("\n".join(paragraphs))
    assert [title for title, _ in result] == ["第 1 部分", "第 2 部分", "第 3 部分"]
    assert "\n".join(body for _, body in result) == "\n".join(paragraphs)


def test_long_preface_is_preserved():
    preface = "前" * 201
    assert split_chapters(preface + "\n第一章\n相遇\n第二章\n开门")[0] == ("开篇", preface)


@pytest.mark.parametrize("text", ["", " \t\r\n　", "\ufeff"])
def test_empty_text(text):
    with pytest.raises(IngestError, match="没有读到正文"):
        split_chapters(text)


@pytest.mark.parametrize("filename", ["novel.mobi", "novel.zip", "novel.exe"])
def test_unsupported_extension(filename):
    with pytest.raises(IngestError, match="暂不支持"):
        decode_upload(filename, b"content")


def test_invalid_encoding():
    with pytest.raises(IngestError, match="无法识别文件编码"):
        decode_upload("novel.txt", b"\xff")


@pytest.mark.parametrize("filename,text,expected", [
    ("《旧桥》精校版.txt", "正文", "旧桥"), ("", "# 《桥上》\n正文", "桥上"),
    ("", "", "未命名作品"), ("x" * 80 + ".md", "正文", "x" * 60),
])
def test_guess_title(filename, text, expected):
    assert guess_title(filename, text) == expected


def test_normalize():
    assert normalize("\ufeff桥  \r\n\r\n\r\n门\r ") == "桥\n\n门"
