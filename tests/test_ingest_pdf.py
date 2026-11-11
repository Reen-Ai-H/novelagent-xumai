"""PDF 导入：现场拼一个最小 PDF，不提交二进制夹具。"""

import pytest

from server import ingest

BODY = "The rain kept falling on the old ferry and nobody spoke for a while."


def make_pdf(lines: list[str]) -> bytes:
    ops = "BT /F1 12 Tf 72 760 Td " + " ".join(f"({line}) Tj 0 -18 Td" for line in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(ops)} >>\nstream\n{ops}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = "%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    out += "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


def test_pdf_text_is_extracted_and_split_into_chapters():
    text = ingest.decode_upload("book.pdf", make_pdf(
        ["Chapter 1 Ferry", BODY, "- 1 -", "Chapter 2 Manor", BODY]))
    chapters = ingest.split_chapters(text)
    assert [title for title, _ in chapters] == ["Chapter 1 Ferry", "Chapter 2 Manor"]
    assert all(content == BODY for _, content in chapters)


def test_reflow_joins_wrapped_lines_and_drops_page_numbers():
    lines = ["第一章 渡口", "秋雨下了三天，青石渡的船", "都停了。", "12", "沈砚站在渡口。", "第 3 页",
             "第二章 柳家庄", "雁城的柳家庄比传闻中", "更冷清。"]
    assert ingest.reflow_pdf_lines(lines) == (
        "第一章 渡口\n秋雨下了三天，青石渡的船都停了。\n沈砚站在渡口。\n"
        "第二章 柳家庄\n雁城的柳家庄比传闻中更冷清。")


def test_reflow_keeps_space_between_wrapped_english_words():
    assert ingest.reflow_pdf_lines(["the old", "ferry."]) == "the old ferry."


@pytest.mark.parametrize("raw,message", [
    (b"not a pdf at all", "格式与扩展名不符"),
    (b"%PDF-1.4\n%%EOF\n", "无法读取"),
    (make_pdf(["hi"]), "扫描版"),
])
def test_bad_pdfs_report_readable_errors(raw, message):
    with pytest.raises(ingest.IngestError, match=message):
        ingest.decode_upload("book.pdf", raw)


def test_pdf_upload_through_api(client):
    response = client.post("/api/books", files={"file": ("book.pdf", make_pdf(
        ["Chapter 1 Ferry", BODY, "Chapter 2 Manor", BODY]))})
    assert response.status_code == 201, response.text
    assert response.json()["chapter_count"] == 2
