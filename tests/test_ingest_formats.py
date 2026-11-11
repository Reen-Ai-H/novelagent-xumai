"""T2 的切章用例表：CASE_TABLE 每行给出输入片段与期望标题列表。"""

from __future__ import annotations

import io
import struct
import zipfile
from xml.sax.saxutils import escape

import pytest

from _ingest_helpers import client
from server import ingest

BODY = "少年沿着河岸走到古城门前，遇到一位故人。两人商议明日的旅程，又在客栈里住了一夜。"


def section(title, body=BODY):
    return f"{title}\n{body}"


# 输入片段 → 期望章节标题列表（正文占位 BODY 均大于 30 字）。
CASE_TABLE = [
    ("chinese", section("第一章 初见"), ["第一章 初见"]),
    ("arabic", section("第12章 重逢"), ["第12章 重逢"]),
    ("fullwidth", section("第１２章 重逢"), ["第１２章 重逢"]),
    ("hui", section("第一回 初见"), ["第一回 初见"]),
    ("jie", section("第一节 初见"), ["第一节 初见"]),
    ("zero-padded", section("001 初见"), ["001 初见"]),
    ("number-dot", section("1. 初见"), ["1. 初见"]),
    ("number-fullwidth-dot", section("１． 初见"), ["１． 初见"]),
    ("chinese-list", section("一、初见"), ["一、初见"]),
    ("bracket", section("【第一章】 初见"), ["第一章 初见"]),
    ("bracket-all", section("【第一章 初见】"), ["第一章 初见"]),
    ("english-digit", section("Chapter 1 Arrival"), ["Chapter 1 Arrival"]),
    ("english-word", section("Chapter One"), ["Chapter One"]),
    ("english-compound", section("CHAPTER Twenty-One Arrival"), ["CHAPTER Twenty-One Arrival"]),
    ("english-roman", section("Chapter IV Arrival"), ["Chapter IV Arrival"]),
    ("zhengwen", section("正文 第一章 初见"), ["第一章 初见"]),
    ("markdown", section("## 第一章 初见 ##"), ["第一章 初见"]),
    ("equals", section("=== 第一章 初见 ==="), ["第一章 初见"]),
    ("dashes", section("---第一章 初见---"), ["第一章 初见"]),
    ("stars", section("*** 第一章 初见 ***"), ["第一章 初见"]),
    ("prologue", section("序章 风雪"), ["序章 风雪"]),
    ("epilogue", section("尾声"), ["尾声"]),
    ("extra-numbered", section("番外一"), ["番外一"]),
    ("volume-only", section("卷一 起程"), ["卷一 起程"]),
    ("volume-number", section("第一卷 起程"), ["第一卷 起程"]),
    ("volume-and-chapters", "第一卷 起程\n" + section("第一章 初见") + "\n" + section("第二章 重逢"),
     ["第一卷 起程 · 第一章 初见", "第二章 重逢"]),
    ("multiple-volumes", "卷一 起程\n" + section("第一章 初见") + "\n卷二 归来\n" + section("第二章 重逢"),
     ["卷一 起程 · 第一章 初见", "卷二 归来 · 第二章 重逢"]),
    ("first-time-not-title", "第一次走进古城，他就迷了路。\n" + BODY, ["第 1 部分"]),
    ("next-day-not-title", "第二天，他又出发了。\n" + BODY, ["第 1 部分"]),
    ("inline-not-title", "他读到了第一章 初见，想起往事。\n" + BODY, ["第 1 部分"]),
    ("decimal-not-title", "1.5公里外有座桥。\n" + BODY, ["第 1 部分"]),
    ("padded-prose-not-title", "001名旅人走进古城。\n" + BODY, ["第 1 部分"]),
    ("overlong-not-title", section("第一章 " + "长" * 61), ["第 1 部分"]),
    ("english-once-not-title", section("Chapter Once upon a time"), ["第 1 部分"]),
    ("toc", "目录\n第一章 初见\n1\n第二章 重逢\n2\n" + section("第一章 初见") + "\n" + section("第二章 重逢"),
     ["第一章 初见", "第二章 重逢"]),
    ("two-short-real-chapters", section("第一章 初见", "短章正文。") + "\n" + section("第二章 重逢", "结束。"),
     ["第一章 初见", "第二章 重逢"]),
    ("thirty-boundary", section("第一章 初见", "字" * 30) + "\n" + section("第二章 重逢"),
     ["第一章 初见", "第二章 重逢"]),
]


@pytest.mark.parametrize("case,text,expected", CASE_TABLE, ids=[row[0] for row in CASE_TABLE])
def test_chapter_case_table(case, text, expected):
    assert [title for title, _ in ingest.split_chapters(text)] == expected


def make_zip(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return stream.getvalue()


def docx_bytes():
    paragraphs = []
    for title, body, style in [("第一章 初见", BODY, "Heading1"), ("第二章 重逢", BODY, "标题1")]:
        paragraphs.append(f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>'
                          f'<w:r><w:t>{title[:3]}</w:t></w:r><w:r><w:t>{title[3:]}</w:t></w:r></w:p>')
        paragraphs.append(f'<w:p><w:r><w:t>{body}</w:t></w:r></w:p>')
    return make_zip({"word/document.xml": '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                     '<w:body>' + ''.join(paragraphs) + '</w:body></w:document>'})


def epub_files(headings=("河岸", "归来")):
    files = {
        "META-INF/container.xml": '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>',
        "OPS/book.opf": '<package xmlns="http://www.idpf.org/2007/opf"><manifest>'
            '<item id="second" href="text/second.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="first" href="text/first.xhtml" media-type="application/xhtml+xml"/>'
            '</manifest><spine><itemref idref="first"/><itemref idref="second"/></spine></package>',
    }
    # ZIP 插入顺序及 manifest 顺序故意与 spine 相反。
    for name, title, level in [("second", headings[1], 3), ("first", headings[0], 1)]:
        heading = f"<h{level}><span>{escape(title)}</span></h{level}>" if title else ""
        files[f"OPS/text/{name}.xhtml"] = ('<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml">'
            '<head><title>不应进入正文</title><style>.hidden {}</style></head><body>'
            f'{heading}<p>{BODY}</p><p>甲 &amp; 乙<br/>继续前行。</p>'
            '<script>不应进入正文</script></body></html>')
    return files


@pytest.mark.parametrize("filename,payload,titles", [
    ("小说.txt", (section("第一章 初见") + "\n" + section("第二章 重逢")).encode("gbk"), ["第一章 初见", "第二章 重逢"]),
    ("小说.DOCX", docx_bytes(), ["第一章 初见", "第二章 重逢"]),
    ("小说.epub", make_zip(epub_files()), ["河岸", "归来"]),
])
def test_upload_formats(client, filename, payload, titles):
    response = client.post("/api/books", files={"file": (filename, payload)})
    assert response.status_code == 201, response.text
    book = response.json()
    assert book["status"] == "draft"
    assert book["chapter_count"] == len(titles)
    assert book["warnings"] == []
    board = client.get(f'/api/books/{book["id"]}/board').json()
    assert [chapter["title"] for chapter in board["chapters"]] == titles
    assert book["word_count"] == sum(chapter["words"] for chapter in board["chapters"])
    if filename.endswith("epub"):
        content = client.get(f'/api/books/{book["id"]}/chapters/1').json()["content"]
        assert "不应进入正文" not in content
        assert "甲 & 乙\n继续前行。" in content
        assert not content.startswith("河岸")  # 标题行不重复进正文（正文里本身有「河岸」一词）


def test_epub_unclear_structure_uses_heading_rules():
    files = epub_files(("第一章 初见", ""))
    files["OPS/text/second.xhtml"] = files["OPS/text/second.xhtml"].replace("<p>", "<p>第二章 重逢</p><p>", 1)
    text = ingest.decode_upload("book.epub", make_zip(files))
    assert text.chapters is None
    assert [t for t, _ in ingest.split_chapters(text)] == ["第一章 初见", "第二章 重逢"]


def test_epub_multiple_headings_falls_back():
    files = epub_files(("第一章 初见", "第二章 重逢"))
    files["OPS/text/first.xhtml"] = files["OPS/text/first.xhtml"].replace("</body>", f"<h2>第二节 插曲</h2><p>{BODY}</p></body>")
    text = ingest.decode_upload("book.epub", make_zip(files))
    assert [t for t, _ in ingest.split_chapters(text)] == ["第一章 初见", "第二节 插曲", "第二章 重逢"]


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "utf-16-be"])
def test_text_encodings(encoding):
    raw = section("第一章 初见").encode(encoding)
    if encoding == "utf-16-be":
        raw = b"\xfe\xff" + raw
    assert ingest.split_chapters(ingest.decode_upload("test.md", raw))[0][0] == "第一章 初见"


def test_ads_are_whole_lines_only():
    text = section("第一章 初见", BODY + "\n本书由某站整理\n更多精彩小说，尽在某站\n阅读地址：https://example.invalid/book\n"
                   "他说本书由某站整理，却没有署名。\n更多精彩还在明天。")
    content = ingest.split_chapters(text)[0][1]
    assert "\n本书由某站整理\n" not in content
    assert "更多精彩小说，尽在某站" not in content
    assert "阅读地址" not in content
    assert "他说本书由某站整理，却没有署名。" in content
    assert "更多精彩还在明天。" in content


def test_volume_preface_is_preserved():
    chapters = ingest.split_chapters("第一卷 起程\n卷首题记。\n" + section("第一章 初见"))
    assert chapters == [("第一卷 起程 · 第一章 初见", "卷首题记。\n\n" + BODY)]


def test_fallback_and_long_chapter_warnings(client):
    response = client.post("/api/books", data={"text": "无标题的段落。\n" * 1500})
    assert response.status_code == 201
    book = response.json()
    assert book["chapter_count"] > 1
    assert book["warnings"] == ["未识别到章节标题，已按长度切分。"]
    assert client.get(f'/api/books/{book["id"]}').json()["warnings"] is None
    assert client.get("/api/books").json()[0]["warnings"] is None
    response = client.post("/api/books", data={"text": section("第一章 长章", "字" * 30001)})
    assert response.status_code == 201
    assert response.json()["chapter_count"] == 1
    assert response.json()["warnings"] == ["第 1 章超过 3 万字。"]
    assert ingest.split_chapters_with_warnings(section("第一章 边界", "字" * 30000))[1] == []


def bomb_bytes():
    # 伪造中央目录的未压缩长度，超过 200MB 时必须在解压前拒绝。
    raw = bytearray(docx_bytes())
    central = raw.index(b"PK\x01\x02")
    struct.pack_into("<I", raw, central + 24, 200 * 1024 * 1024 + 1)
    return bytes(raw)


def encrypted_zip_bytes():
    raw = bytearray(docx_bytes())
    local = raw.index(b"PK\x03\x04")
    central = raw.index(b"PK\x01\x02")
    for pos in (local + 6, central + 8):
        struct.pack_into("<H", raw, pos, struct.unpack_from("<H", raw, pos)[0] | 1)
    return bytes(raw)


@pytest.mark.parametrize("filename,payload,message", [
    ("bad.docx", b"not a zip SECRET_BODY", "损坏"),
    ("bad.epub", b"not a zip SECRET_BODY", "损坏"),
    ("bad.docx", make_zip({"other.xml": "SECRET_BODY"}), "损坏"),
    ("bad.docx", make_zip({"word/document.xml": "<broken>SECRET_BODY"}), "损坏"),
    ("bad.epub", make_zip({"META-INF/container.xml": "<container/>"}), "目录"),
    ("bomb.docx", bomb_bytes(), "200MB"),
    ("encrypted.docx", encrypted_zip_bytes(), "加密"),
    ("encrypted.docx", bytes.fromhex("D0CF11E0") + b"SECRET_BODY", "加密"),
    ("encrypted.epub", make_zip({**epub_files(), "META-INF/encryption.xml": "<encryption/>"}), "加密"),
    ("fake.txt", docx_bytes(), "不是文本"),
    ("fake.txt", b"%PDF-1.7 SECRET_BODY", "不是文本"),
    ("fake.txt", b"\x00\x01SECRET_BODY", "不是文本"),
    ("bad.mobi", b"SECRET_BODY", "暂不支持"),
])
def test_invalid_upload_is_readable_422(client, filename, payload, message):
    response = client.post("/api/books", files={"file": (filename, payload)})
    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert "SECRET_BODY" not in response.text
    assert client.get("/api/books").json() == []
    assert client.get("/api/runtime").status_code == 200


def test_zip_actual_expansion_budget(monkeypatch):
    # 小预算验证实际读取限制，不能只相信中央目录。
    monkeypatch.setattr(ingest, "MAX_UNCOMPRESSED_BYTES", 32)
    archive = ingest._Archive(make_zip({"a": "字" * 8}))
    try:
        assert len(archive.read("a")) == 24
        with pytest.raises(ingest.IngestError, match="200MB"):
            archive.read("a")
    finally:
        archive.zip.close()


def test_zip_total_expansion_is_bounded(monkeypatch):
    monkeypatch.setattr(ingest, "MAX_UNCOMPRESSED_BYTES", 32)
    with pytest.raises(ingest.IngestError, match="200MB"):
        ingest.decode_upload("book.docx", make_zip({"a": b"x" * 20, "b": b"x" * 20}))


def test_zip_corrupt_compressed_stream_is_422(client):
    raw = bytearray(docx_bytes())
    local = raw.index(b"PK\x03\x04")
    name_length, extra_length = struct.unpack_from("<HH", raw, local + 26)
    data_start = local + 30 + name_length + extra_length
    raw[data_start:data_start + 4] = b"\xff\xff\xff\xff"
    response = client.post("/api/books", files={"file": ("bad.docx", bytes(raw))})
    assert response.status_code == 422
    assert "损坏" in response.json()["detail"]


def test_epub_missing_spine_and_missing_member_are_422(client):
    for missing in ("spine", "member"):
        files = epub_files()
        if missing == "spine":
            files["OPS/book.opf"] = files["OPS/book.opf"].replace(
                '<spine><itemref idref="first"/><itemref idref="second"/></spine>', "")
        else:
            del files["OPS/text/first.xhtml"]
        response = client.post("/api/books", files={"file": ("bad.epub", make_zip(files))})
        assert response.status_code == 422
        assert isinstance(response.json()["detail"], str)


@pytest.mark.parametrize("xml", [
    '<!DOCTYPE document [<!ENTITY x "SECRET_BODY">]><document>&x;</document>',
    '<!DOCTYPE document [<!ENTITY x SYSTEM "file:///SECRET_BODY">]><document>&x;</document>',
])
def test_xml_entities_rejected(client, xml):
    response = client.post("/api/books", files={"file": ("bad.docx", make_zip({"word/document.xml": xml}))})
    assert response.status_code == 422
    assert "XML" in response.json()["detail"]
    assert "SECRET_BODY" not in response.text


@pytest.mark.parametrize("href", ["../../../secret.xhtml", "https://example.invalid/book", "/secret.xhtml", "..%2f..%2fsecret.xhtml"])
def test_epub_invalid_paths(client, href):
    files = epub_files()
    files["OPS/book.opf"] = files["OPS/book.opf"].replace("text/first.xhtml", href)
    response = client.post("/api/books", files={"file": ("bad.epub", make_zip(files))})
    assert response.status_code == 422
    assert "路径无效" in response.json()["detail"]


def test_empty_import_is_422(client):
    for data in ({}, {"text": "\n \t"}, {"text": "本书由某站整理"}):
        response = client.post("/api/books", data=data)
        assert response.status_code == 422
        assert "没有读到正文" in response.json()["detail"]
