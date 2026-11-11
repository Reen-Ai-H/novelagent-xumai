"""离线解码 TXT / Markdown / DOCX / EPUB / PDF，清理并识别章节。"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
import zlib
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

_NUM = r"[0-9０-９零〇一二两三四五六七八九十百千万]+"
_EN_NUM = (r"(?:\d+|[ivxlcdm]+|(?:one|two|three|four|five|six|seven|eight|nine|ten|"
           r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
           r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred)"
           r"(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?)")
_CHAPTER = re.compile(
    rf"^(?:第{_NUM}[章回节集篇幕话].*|(?:序章|序言|楔子|引子|前言|尾声|后记|终章)(?:[\s：:].*)?"
    rf"|番外(?:{_NUM})?(?:[\s：:].*)?|Chapter\s+{_EN_NUM}(?=$|[\s:：.]).*"
    rf"|{_NUM}、\s*\S.*|{_NUM}[.．]\s+\S.*|[0-9０-９]{{3,}}\s+\S.*)$",
    re.IGNORECASE,
)
_VOLUME = re.compile(rf"^(?:第{_NUM}[卷部]|卷{_NUM})(?:[\s：:].*)?$")
# 只删整行的明确站点宣传，保留小说中一般性的“更多精彩”叙述。
_ADS = re.compile(
    r"^(?:本书由.{1,60}(?:整理|提供|上传|校对)(?:发布)?[。！!]?"
    r"|更多精彩(?:小说|内容)?[，,：: ]*(?:尽在|请访问|请关注|请到|敬请关注).{1,80}"
    r"|(?:手机|小说)?(?:下载|阅读)(?:地址|网址)[：:]\s*(?:https?://|www\.)\S+)\s*$"
)
FALLBACK_CHUNK = 4000
MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
MAX_HEADING_LENGTH = 60


class IngestError(ValueError):
    """中文消息可直接展示，绝不附带上传内容或底层异常。"""


class DecodedText(str):
    """兼容纯文本调用方，同时保留 EPUB 的可靠 spine 分章。"""

    chapters: list[tuple[str, str]] | None

    def __new__(cls, text: str, chapters: list[tuple[str, str]] | None = None):
        instance = super().__new__(cls, text)
        instance.chapters = chapters
        return instance


class _Archive:
    def __init__(self, raw: bytes):
        self.zip = zipfile.ZipFile(io.BytesIO(raw))
        self.used = 0
        entries = self.zip.infolist()
        if any(info.flag_bits & 1 for info in entries):
            self.zip.close()
            raise IngestError("文件已加密，请解除加密后重新导入。")
        if sum(info.file_size for info in entries) > MAX_UNCOMPRESSED_BYTES:
            self.zip.close()
            raise IngestError("文件解压后超过 200MB，请拆分后导入。")

    def read(self, name: str) -> bytes:
        remaining = MAX_UNCOMPRESSED_BYTES - self.used
        with self.zip.open(name) as stream:
            data = stream.read(remaining + 1)
        self.used += len(data)
        if self.used > MAX_UNCOMPRESSED_BYTES:
            raise IngestError("文件解压后超过 200MB，请拆分后导入。")
        return data


def _xml(raw: bytes) -> ET.Element:
    # 禁用实体声明，也覆盖 UTF-16/32 XML；保留 XHTML 常见的 DOCTYPE html。
    probe = raw.replace(b"\x00", b"").upper()
    if b"<!ENTITY" in probe:
        raise IngestError("文件包含不支持的 XML 声明，请重新导出后导入。")
    return ET.fromstring(raw)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _docx(archive: _Archive) -> str:
    root = _xml(archive.read("word/document.xml"))
    if _local(root.tag) != "document":
        raise IngestError("DOCX 正文结构无效，请重新导出文件。")
    lines = []
    for paragraph in root.iter():
        if _local(paragraph.tag) != "p":
            continue
        parts = []
        for node in paragraph.iter():
            kind = _local(node.tag)
            if kind == "t":
                parts.append(node.text or "")
            elif kind in ("br", "cr"):
                parts.append("\n")
            elif kind == "tab":
                parts.append("\t")
        lines.append("".join(parts))
    return "\n".join(lines)


class _XHTML(HTMLParser):
    _BLOCKS = {"p", "div", "section", "article", "li", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.headings: list[str] = []
        self.heading: list[str] | None = None
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"head", "script", "style"}:
            self.hidden += 1
        if self.hidden:
            return
        if tag in self._BLOCKS:
            self.parts.append("\n")
        if tag in {"h1", "h2", "h3"}:
            self.heading = []

    def handle_endtag(self, tag):
        if tag in {"head", "script", "style"}:
            self.hidden = max(0, self.hidden - 1)
            return
        if self.hidden:
            return
        if tag in {"h1", "h2", "h3"} and self.heading is not None:
            self.headings.append("".join(self.heading).strip())
            self.heading = None
        if tag in self._BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)
            if self.heading is not None:
                self.heading.append(data)


def _member(base: str, href: str) -> str:
    url = urlsplit(href)
    path = unquote(url.path)
    name = posixpath.normpath(posixpath.join(base, path))
    if url.scheme or url.netloc or name.startswith(("/", "../")) or "\\" in name:
        raise IngestError("EPUB 内部文件路径无效，请重新导出文件。")
    return name


def _epub(archive: _Archive) -> DecodedText:
    if "META-INF/encryption.xml" in archive.zip.namelist():
        raise IngestError("EPUB 文件已加密，请解除加密后重新导入。")
    container = _xml(archive.read("META-INF/container.xml"))
    rootfile = next((n for n in container.iter() if _local(n.tag) == "rootfile"), None)
    if rootfile is None:
        raise IngestError("EPUB 缺少书籍目录，请重新导出文件。")
    opf_name = _member("", rootfile.attrib["full-path"])
    opf = _xml(archive.read(opf_name))
    manifest = {n.attrib["id"]: n for n in opf.iter() if _local(n.tag) == "item"}
    spine = next((n for n in opf.iter() if _local(n.tag) == "spine"), None)
    if spine is None:
        raise IngestError("EPUB 缺少阅读顺序，请重新导出文件。")
    texts, chapters = [], []
    structured = True
    for ref in spine:
        if _local(ref.tag) != "itemref" or ref.get("linear") == "no":
            continue
        item = manifest[ref.attrib["idref"]]
        if item.get("media-type") not in {"application/xhtml+xml", "text/html"}:
            raise IngestError("EPUB 正文格式不受支持，请重新导出文件。")
        root = _xml(archive.read(_member(posixpath.dirname(opf_name), item.attrib["href"])))
        if _local(root.tag) != "html":
            raise IngestError("EPUB 正文结构无效，请重新导出文件。")
        for node in root.iter():
            node.tag = _local(node.tag)
        parser = _XHTML()
        parser.feed(ET.tostring(root, encoding="unicode", method="html"))
        parser.close()
        text = normalize("".join(parser.parts))
        texts.append(text)
        title = parser.headings[0] if len(parser.headings) == 1 else ""
        body = normalize(text[len(title):]) if title and text.startswith(title + "\n") else ""
        if not body:
            structured = False
        chapters.append((title, body))
    if not texts:
        raise IngestError("EPUB 没有可读取的正文。")
    return DecodedText("\n\n".join(texts), chapters if structured else None)


_PAGE_NO = re.compile(r"^(?:[-—–·\s]*\d{1,4}[-—–·\s]*|第\s*\d{1,4}\s*页(?:\s*[/共]\s*\d{1,4}\s*页?)?|\d{1,4}\s*/\s*\d{1,4})$")
_SENTENCE_END = "。！？…—”’」』）》!?.\"'"
MAX_PDF_PAGES = 5000


def reflow_pdf_lines(lines: list[str]) -> str:
    """PDF 按版面逐行给字：去掉页码行，把被版面折断的句子接回同一段。

    一行不以句末标点收尾、且下一行不是章节标题时，视为同一段被折行。
    """

    out: list[str] = []
    for raw_line in lines:
        line = raw_line.strip(" \t\u3000")
        if not line or _PAGE_NO.fullmatch(line):
            continue
        heading = bool(_CHAPTER.match(line) or _VOLUME.match(line)) and len(line) <= MAX_HEADING_LENGTH
        previous = out[-1] if out else ""
        previous_heading = bool(previous) and len(previous) <= MAX_HEADING_LENGTH and bool(
            _CHAPTER.match(previous) or _VOLUME.match(previous))
        if previous and not heading and not previous_heading and previous[-1] not in _SENTENCE_END:
            glue = " " if previous[-1].isascii() and line[0].isascii() else ""
            out[-1] = previous + glue + line
        else:
            out.append(line)
    return "\n".join(out)


def _pdf(raw: bytes) -> str:
    # pypdf 是纯 Python 实现，只在导入 PDF 时才加载。
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    if not raw.startswith(b"%PDF"):
        raise IngestError("文件损坏或格式与扩展名不符，请重新导出 PDF 后导入。")
    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            raise IngestError("PDF 已加密，请解除密码保护后重新导入。")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise IngestError(f"PDF 超过 {MAX_PDF_PAGES} 页，请拆分后导入。")
        lines: list[str] = []
        for page in reader.pages:
            lines.extend((page.extract_text() or "").splitlines())
    except IngestError:
        raise
    except (PyPdfError, ValueError, KeyError, IndexError, TypeError, AttributeError, OSError,
            RecursionError, zlib.error):
        raise IngestError("这个 PDF 无法读取，请重新导出，或转换为 TXT / DOCX 后导入。") from None
    text = reflow_pdf_lines(lines)
    if len("".join(text.split())) < 50:
        raise IngestError("没有从 PDF 中读到文字。扫描版（图片）PDF 需要先做文字识别（OCR）再导入。")
    return text


def decode_upload(filename: str, raw: bytes) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "txt"
    if ext in {"docx", "epub"}:
        archive = None
        try:
            if raw.startswith(bytes.fromhex("D0CF11E0")):
                raise IngestError("文件已加密或为旧版 Word 格式，请另存为未加密的 DOCX。")
            archive = _Archive(raw)
            return _docx(archive) if ext == "docx" else _epub(archive)
        except IngestError:
            raise
        except (zipfile.BadZipFile, LookupError, ET.ParseError, OSError, RuntimeError,
                NotImplementedError, ValueError, EOFError, zlib.error):
            raise IngestError("文件损坏或格式与扩展名不符，请重新导出 DOCX / EPUB 后导入。") from None
        finally:
            if archive is not None:
                archive.zip.close()
    if ext == "pdf":
        return _pdf(raw)
    if ext not in {"txt", "md", "markdown", "text"}:
        raise IngestError("暂不支持此文件格式，请转换为 TXT、Markdown、DOCX、EPUB 或 PDF。")
    utf16 = raw.startswith((b"\xff\xfe", b"\xfe\xff"))
    if (raw.startswith((b"PK\x03\x04", b"%PDF", bytes.fromhex("D0CF11E0")))
            or (b"\x00" in raw and not utf16)):
        raise IngestError("文件内容不是文本，请检查文件扩展名。")
    encodings = ("utf-16",) if utf16 else ("utf-8-sig", "gb18030")
    for encoding in encodings:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise IngestError("无法识别文件编码，请另存为 UTF-8 后重试。")


def normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\ufeff", "")
    text = "\n".join(line.rstrip(" \t　") for line in text.split("\n") if not _ADS.fullmatch(line.strip()))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _heading(line: str) -> tuple[str, bool] | None:
    title = line.strip(" \t　#=*-")
    title = re.sub(r"^正文\s+", "", title)
    title = re.sub(r"^[【\[]([^】\]]+)[】\]]", r"\1", title).strip()
    if len(title) > MAX_HEADING_LENGTH:
        return None
    if _VOLUME.fullmatch(title):
        return title, True
    if _CHAPTER.fullmatch(title):
        return title, False
    return None


def split_chapters_with_warnings(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    direct = getattr(text, "chapters", None)
    fallback = False
    if direct:
        chapters = [(title, normalize(body)) for title, body in direct]
    else:
        cleaned = normalize(text)
        if not cleaned:
            raise IngestError("没有读到正文内容。")
        lines = cleaned.split("\n")
        marks = [(i, heading) for i, line in enumerate(lines) if (heading := _heading(line))]
        # 卷章并存时卷只作前缀，单独的卷结构则直接作为章节。
        has_chapter = any(not heading[1] for _, heading in marks)
        segments = []
        for m, (start, (title, is_volume)) in enumerate(marks):
            end = marks[m + 1][0] if m + 1 < len(marks) else len(lines)
            body = "\n".join(lines[start + 1:end]).strip()
            if is_volume and has_chapter:
                segments.append((title, body, True))
                continue
            segments.append((title, body, False))
        # 连续的短标题段落是目录；只在后面确有正文时剔除，保留独立短章。
        discarded = set()
        run = []
        for i, (title, body, is_volume) in enumerate(segments):
            if is_volume:
                continue
            if len("".join(body.split())) < 30:
                run.append(i)
            else:
                if len(run) >= 2:
                    discarded.update(run)
                run = []
        chapters = []
        if marks:
            preface = "\n".join(lines[:marks[0][0]]).strip()
            if len(preface) > 200 and not re.search(r"(?:^|\n)目\s*录(?:\n|$)", preface):
                chapters.append(("开篇", preface))
        pending = ""
        volume = ""
        for i, (title, body, is_volume) in enumerate(segments):
            if is_volume:
                volume = title
                pending = "\n\n".join(p for p in (pending, body) if p)
            elif i not in discarded and body:
                chapters.append((f"{volume} · {title}" if volume else title,
                                 "\n\n".join(p for p in (pending, body) if p)))
                pending = ""
                volume = ""
        if not chapters:
            chapters = _split_by_length(cleaned)
            fallback = True
    warnings = ["未识别到章节标题，已按长度切分。"] if fallback else []
    refined: list[tuple[str, str]] = []
    for title, body in chapters:
        parts, how = _subdivide(title, body)
        if how:
            warnings.append(f"「{title}」过长，已按{how}细分为 {len(parts)} 节。")
        elif len("".join(body.split())) > 30000:
            warnings.append(f"第 {len(refined) + 1} 章超过 3 万字。")  # 没有段落边界，切不开
        refined.extend(parts)
    return refined, warnings


OVERSIZE = 15000
_PUNCT = set("，。！？；：、…—“”‘’「」『』（）()《》<>,.!?;:\"'~-")


def _bare_title(line: str) -> bool:
    """没有「第X章」字样的小标题：独占一行、很短、不含任何标点（对白和叙述句都带标点）。"""

    text = line.strip()
    return 2 <= len(text) <= 12 and not any(ch in _PUNCT for ch in text) and not text.isdigit()


def _by_length(title: str, body: str) -> list[tuple[str, str]]:
    pieces, buffer = [], ""
    for paragraph in body.split("\n"):
        buffer += paragraph + "\n"
        if len(buffer) >= FALLBACK_CHUNK * 1.5:
            pieces.append(buffer.strip())
            buffer = ""
    if buffer.strip():
        if pieces and len(buffer) < FALLBACK_CHUNK * 0.4:
            pieces[-1] += "\n" + buffer.strip()  # 尾巴太短就并入上一节
        else:
            pieces.append(buffer.strip())
    if len(pieces) < 2:
        return [(title, body)]
    return [(f"{title}（{n}）", piece) for n, piece in enumerate(pieces, 1)]


def _subdivide(title: str, body: str) -> tuple[list[tuple[str, str]], str]:
    """一章塞了几万字，多半是整本书只有一个可识别的标题。超长章节必须再切，
    否则拆出来只有一个时间点，脉络图和人物出场都无从谈起。

    先找不带章节字样的小标题；找不到再按长度在段落边界切。返回 (小节, 细分方式)。
    """

    if len("".join(body.split())) <= OVERSIZE:
        return [(title, body)], ""
    lines = body.split("\n")
    marks = [i for i, line in enumerate(lines) if _bare_title(line)]
    # 小标题下面必须跟着正文，连续的短行（如诗句、名单）不算。
    marks = [i for i in marks if i + 1 < len(lines) and i + 1 not in marks and lines[i + 1].strip()]
    if len(marks) >= 2:
        sections: list[tuple[str, str]] = []
        head = "\n".join(lines[:marks[0]]).strip()
        if head:
            sections.append((title, head))
        for m, start in enumerate(marks):
            end = marks[m + 1] if m + 1 < len(marks) else len(lines)
            text = "\n".join(lines[start + 1:end]).strip()
            if text:
                sections.append((lines[start].strip(), text))
        out: list[tuple[str, str]] = []
        for section_title, text in sections:
            out.extend(_by_length(section_title, text)
                       if len("".join(text.split())) > OVERSIZE else [(section_title, text)])
        return out, "小标题"
    parts = _by_length(title, body)
    return parts, "长度" if len(parts) > 1 else ""


def split_chapters(text: str) -> list[tuple[str, str]]:
    return split_chapters_with_warnings(text)[0]


def _split_by_length(text: str) -> list[tuple[str, str]]:
    parts, buffer = [], ""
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
