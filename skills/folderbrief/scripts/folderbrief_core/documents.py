"""Read supported local originals and preserve their native source locations."""
import codecs
import io
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

TEXT = set("md markdown mdx txt rst adoc csv tsv py js jsx ts tsx css html sh sql toml yaml yml json".split())
FORMATS = TEXT | {"docx", "xlsx", "pptx", "pdf"}
MAX_FILE = 16 * 1024 * 1024
MAX_XML = 16 * 1024 * 1024
MAX_XML_TOTAL = 48 * 1024 * 1024
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
SLIDE = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
DRAW = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
READ_ERRORS = (OSError, ValueError, KeyError, ET.ParseError, zipfile.BadZipFile, RuntimeError)


@dataclass
class Document:
    path: Path
    name: str
    raw: bytes
    lines: list
    unit: str = "L"
    locations: list = field(default_factory=list)
    notices: list = field(default_factory=list)

    def locator(self, i):
        return self.locations[i] if self.locations else self.unit + str(i + 1)

    def ref(self, start, end=None):
        ref = self.name + ":" + self.locator(start)
        if end is not None and end != start:
            ref += "-" + self.locator(end)
        return ref


class OfficeParts:
    def __init__(self, archive):
        self.archive = archive
        self.read_bytes = 0

    def xml(self, name):
        info = self.archive.getinfo(name)
        self.read_bytes += info.file_size
        if info.file_size > MAX_XML or self.read_bytes > MAX_XML_TOTAL:
            raise ValueError("Office 正文超過解讀上限")
        data = self.archive.read(info)
        if b"<!DOCTYPE" in data.replace(b"\0", b"").upper():
            raise ValueError("無法解讀帶 DTD 的 Office 正文")
        return ET.fromstring(data)

    def relationships(self, part):
        folder, filename = posixpath.split(part)
        links = self.xml(posixpath.join(folder, "_rels", filename + ".rels"))
        result = {}
        for link in links:
            if link.get("TargetMode") == "External":
                continue
            target = unquote(link.attrib["Target"])
            absolute = posixpath.normpath(posixpath.join(folder, target)).lstrip("/")
            if absolute.startswith("../") or absolute == "..":
                raise ValueError("Office 關聯超出文件範圍")
            result[link.attrib["Id"]] = (absolute, link.get("Type", "").rsplit("/", 1)[-1])
        return result


def read_word(doc, parts):
    body = parts.xml("word/document.xml").find(WORD + "body")
    if body is None:
        raise ValueError("缺少 Word 正文")
    skipped = {WORD + n for n in ("del", "moveFrom", "drawing", "pict", "txbxContent")}

    def paragraphs(node):
        if node.tag in skipped:
            return
        if node.tag == WORD + "p":
            yield "".join(inline(node))
        else:
            for child in node:
                yield from paragraphs(child)

    def inline(node):
        for child in node:
            if child.tag == WORD + "t":
                yield child.text or ""
            elif child.tag in (WORD + "tab", WORD + "br", WORD + "cr"):
                yield " "
            elif child.tag not in skipped and child.tag != WORD + "p":
                yield from inline(child)
    doc.unit = "P"
    doc.lines = list(paragraphs(body))


def read_slides(doc, parts):
    part = "ppt/presentation.xml"
    order = parts.xml(part).find(SLIDE + "sldIdLst")
    links = parts.relationships(part)
    for number, entry in enumerate(order if order is not None else (), 1):
        slide = parts.xml(links[entry.attrib[REL + "id"]][0])
        if slide.get("show") in ("0", "false"):
            continue
        for i, paragraph in enumerate(slide.iter(DRAW + "p"), 1):
            text = "".join((node.text or "") if node.tag == DRAW + "t" else " "
                           for node in paragraph.iter() if node.tag in (DRAW + "t", DRAW + "br", DRAW + "tab")).strip()
            if text:
                doc.lines.append(text)
                doc.locations.append("S{}.P{}".format(number, i))


def rich_string(node):
    # Phonetic annotations (rPh) repeat the displayed value in some workbooks.
    pieces = []
    for child in node:
        if child.tag == SHEET + "t":
            pieces.append(child.text or "")
        elif child.tag == SHEET + "r":
            pieces.extend(t.text or "" for t in child.findall(SHEET + "t"))
    return "".join(pieces)


def date_styles(parts, path):
    if not path:
        return {}
    root = parts.xml(path)
    formats = {}
    for num in root.findall(SHEET + "numFmts/" + SHEET + "numFmt"):
        code = re.sub(r'"[^"]*"|\\.|\[[^]]*\]', "", num.get("formatCode", "").lower())
        day = bool(re.search(r"[yd]", code))
        time = bool(re.search(r"[hs]", code))
        if day or time:
            formats[num.get("numFmtId")] = "both" if day and time else ("date" if day else "time")
    kinds = {str(i): "date" for i in range(14, 18)}
    kinds.update({str(i): "time" for i in range(18, 22)})
    kinds["22"] = "both"
    kinds.update(formats)
    return {str(i): kinds[xf.get("numFmtId")] for i, xf in enumerate(root.findall(SHEET + "cellXfs/" + SHEET + "xf"))
            if xf.get("numFmtId") in kinds}


def excel_datetime(value, kind, uses_1904):
    serial = float(value)
    if not uses_1904 and 60 <= serial < 61 and kind != "time":
        # Excel's serial 60 represents its historical fictitious leap day.
        time = (datetime(1900, 1, 1) + timedelta(days=serial % 1)).strftime("%H:%M:%S")
        return "1900-02-29" + (" " + time if kind == "both" else "")
    epoch = datetime(1904, 1, 1) if uses_1904 else datetime(1899, 12, 30)
    if not uses_1904 and 0 <= serial < 60:
        serial += 1
    result = epoch + timedelta(days=serial)
    return result.strftime({"date": "%Y-%m-%d", "time": "%H:%M:%S", "both": "%Y-%m-%d %H:%M:%S"}[kind])


def cell_text(cell, strings, styles, uses_1904):
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        inline = cell.find(SHEET + "is")
        return rich_string(inline) if inline is not None else ""
    value = cell.findtext(SHEET + "v", "")
    if not value:
        formula = cell.find(SHEET + "f")
        return "=" + formula.text if formula is not None and formula.text else ""
    if kind == "s":
        i = int(value)
        if not 0 <= i < len(strings):
            raise ValueError("Excel 共用字串索引不存在")
        return strings[i]
    if kind == "b":
        return "TRUE" if value == "1" else "FALSE"
    if kind == "n" and cell.get("s") in styles:
        try:
            return excel_datetime(value, styles[cell.get("s")], uses_1904)
        except (OverflowError, ValueError):
            pass
    return value


def column_name(number):
    letters = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def read_workbook(doc, parts):
    part = "xl/workbook.xml"
    book = parts.xml(part)
    links = parts.relationships(part)
    by_kind = {kind: path for path, kind in links.values()}
    strings = []
    if "sharedStrings" in by_kind:
        strings = [rich_string(s) for s in parts.xml(by_kind["sharedStrings"]).findall(SHEET + "si")]
    styles = date_styles(parts, by_kind.get("styles"))
    settings = book.find(SHEET + "workbookPr")
    uses_1904 = settings is not None and settings.get("date1904") in ("1", "true")
    for sheet in book.findall(SHEET + "sheets/" + SHEET + "sheet"):
        if sheet.get("state", "visible") != "visible":
            continue
        path, kind = links[sheet.attrib[REL + "id"]]
        if kind != "worksheet":
            continue
        grid = parts.xml(path).find(SHEET + "sheetData")
        if grid is None:
            continue
        for row_index, row in enumerate(grid.findall(SHEET + "row"), 1):
            entries = []
            for col, cell in enumerate(row.findall(SHEET + "c"), 1):
                value = cell_text(cell, strings, styles, uses_1904).strip()
                if value:
                    ref = cell.get("r") or column_name(col) + row.get("r", str(row_index))
                    entries.append((ref, " ".join(value.splitlines())))
            if entries:
                cell_range = entries[0][0] + (":" + entries[-1][0] if len(entries) > 1 else "")
                values = [text for _, text in entries]
                doc.lines.append(("：" if len(entries) == 2 else " | ").join(values))
                doc.locations.append("'{}'!{}".format(sheet.get("name", "").replace("'", "''"), cell_range))


def read_pdf(doc):
    try:
        from pypdf import PdfReader
    except ImportError as error:
        raise ValueError("PDF 需要 pypdf，請使用 ZIP 內的獨立指令或離線 wheel 安裝") from error
    missing = []
    try:
        reader = PdfReader(io.BytesIO(doc.raw), strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("PDF 需要密碼")
        for page_number, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            if not text.strip():
                missing.append(str(page_number))
                continue
            for line_number, line in enumerate(text.splitlines(), 1):
                doc.lines.append(line)
                doc.locations.append("Pg{}.L{}".format(page_number, line_number))
    except Exception as error:
        raise ValueError("PDF 無法讀取 ({})".format(error)) from error
    if not doc.lines:
        raise ValueError("PDF 沒有可擷取文字。掃描件請先做 OCR")
    if missing:
        doc.notices.append("PDF 第 {} 頁沒有可擷取文字".format("、".join(missing[:20]) + (" 等" if len(missing) > 20 else "")))


def read_document(path, name):
    ext = path.suffix.lower().lstrip(".")
    if ext not in FORMATS:
        raise ValueError("不支援這個副檔名")
    if not path.is_file():
        raise ValueError("請提供一般檔案")
    with path.open("rb") as handle:
        raw = handle.read(MAX_FILE + 1)
    if len(raw) > MAX_FILE:
        raise ValueError("檔案超過 16 MiB")
    doc = Document(path, name, raw, [])
    if ext == "pdf":
        read_pdf(doc)
    elif ext in ("docx", "xlsx", "pptx"):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            {"docx": read_word, "xlsx": read_workbook, "pptx": read_slides}[ext](doc, OfficeParts(archive))
    else:
        encoding = "utf-16" if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
        text = raw.decode(encoding)
        if "\0" in text:
            raise ValueError("不是文字檔")
        doc.lines = text.splitlines()
    return doc
