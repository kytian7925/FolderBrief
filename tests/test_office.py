"""Format regressions that do not require a desktop Office installation."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

CLI = Path(os.environ.get("FOLDERBRIEF_TEST_CLI", Path(__file__).resolve().parents[1] / "folderbrief"))
SHEET = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
SLIDE = "http://schemas.openxmlformats.org/presentationml/2006/main"
DRAW = "http://schemas.openxmlformats.org/drawingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006/relationships"


def rels(entries):
    return '<Relationships xmlns="{}">{}</Relationships>'.format(PACKAGE, "".join(
        '<Relationship Id="{}" Type="{}/{}" Target="{}"/>'.format(key, REL, kind, path)
        for key, kind, path in entries))


class OfficeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def read(self, *args):
        return json.loads(subprocess.check_output([sys.executable, str(CLI), str(self.root), "--json", *args], text=True))

    def workbook(self, calendar):
        with ZipFile(self.root / "book.xlsx", "w") as z:
            z.writestr("xl/workbook.xml",
                       '<workbook xmlns="{}" xmlns:r="{}"><workbookPr date1904="{}"/><sheets>'
                       '<sheet name="Apostrophe&apos;s" r:id="s"/><sheet name="Hidden" r:id="h" state="hidden"/>'
                       '</sheets></workbook>'.format(SHEET, REL, calendar))
            z.writestr("xl/_rels/workbook.xml.rels", rels([("s", "worksheet", "/xl/worksheets/main.xml"),
                       ("h", "worksheet", "worksheets/h.xml"), ("str", "sharedStrings", "strings.xml"),
                       ("sty", "styles", "styles.xml")]))
            z.writestr("xl/strings.xml", '<sst xmlns="{}"><si><r><t>Due </t></r><r><t>date</t></r>'
                       '<rPh><t>phonetic</t></rPh></si></sst>'.format(SHEET))
            z.writestr("xl/styles.xml", '<styleSheet xmlns="{}"><numFmts><numFmt numFmtId="165" formatCode="yyyy-mm-dd"/></numFmts>'
                       '<cellXfs><xf numFmtId="0"/><xf numFmtId="165"/></cellXfs></styleSheet>'.format(SHEET))
            z.writestr("xl/worksheets/main.xml",
                       '<worksheet xmlns="{}"><sheetData><row r="4"><c r="B4" t="s"><v>0</v></c>'
                       '<c r="D4" s="1"><v>1</v></c></row><row r="9"><c r="A9"><f>SUM(1,2)</f><v>3</v></c>'
                       '<c r="C9"><f>SUM(2,3)</f></c></row><row r="10"><c r="A10" t="b"><v>0</v></c></row>'
                       '</sheetData></worksheet>'.format(SHEET))
            z.writestr("xl/worksheets/h.xml", '<worksheet xmlns="{}"><sheetData><row r="1"><c r="A1" t="inlineStr">'
                       '<is><t>HIDDEN CONTENT</t></is></c></row></sheetData></worksheet>'.format(SHEET))

    def test_xlsx_uses_true_range_visible_sheet_rich_strings_and_formula_cache(self):
        self.workbook("0")
        d = self.read()
        by = {i["first"]: i["text"] for i in d["excerpts"]}
        self.assertEqual(by, {"'Apostrophe''s'!B4:D4": "Due date：1900-01-01",
                              "'Apostrophe''s'!A9:C9": "3：=SUM(2,3)", "'Apostrophe''s'!A10": "FALSE"})
        self.assertTrue(d["coverage"]["complete_for_supported_inputs"])

    def test_xlsx_1904_calendar(self):
        self.workbook("1")
        d = self.read("-q", "1904")
        self.assertEqual(d["excerpts"][0]["text"], "Due date：1904-01-02")

    def test_slides_follow_presentation_order_and_skip_hidden_slides(self):
        def slide(text, hidden=False):
            return ('<p:sld xmlns:p="{}" xmlns:a="{}" show="{}"><p:cSld><a:p><a:r><a:t>{}</a:t>'
                    '</a:r></a:p></p:cSld></p:sld>').format(SLIDE, DRAW, 0 if hidden else 1, text)
        with ZipFile(self.root / "deck.pptx", "w") as z:
            z.writestr("ppt/presentation.xml", '<p:presentation xmlns:p="{}" xmlns:r="{}"><p:sldIdLst>'
                       '<p:sldId r:id="third"/><p:sldId r:id="first"/><p:sldId r:id="second"/>'
                       '</p:sldIdLst></p:presentation>'.format(SLIDE, REL))
            z.writestr("ppt/_rels/presentation.xml.rels", rels([("first", "slide", "slides/slide1.xml"),
                       ("second", "slide", "slides/slide2.xml"), ("third", "slide", "slides/slide3.xml")]))
            for i, text in enumerate(["hidden", "last visible", "first visible"], 1):
                z.writestr("ppt/slides/slide%d.xml" % i, slide(text, i == 1))
        rows = self.read()["excerpts"]
        self.assertEqual([(r["first"], r["text"]) for r in rows],
                         [("S1.P1", "first visible"), ("S3.P1", "last visible")])

    def test_word_tracks_current_body_and_preserves_table_paragraph_positions(self):
        word = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        with ZipFile(self.root / "form.docx", "w") as z:
            z.writestr("word/document.xml", '<w:document xmlns:w="{}"><w:body><w:p><w:r><w:t>Header</w:t></w:r></w:p>'
                       '<w:p/><w:tbl><w:tr><w:tc><w:p><w:del><w:r><w:t>Old</w:t></w:r></w:del>'
                       '<w:ins><w:r><w:t>Current</w:t><w:tab/><w:t>rule</w:t></w:r></w:ins></w:p>'
                       '</w:tc></w:tr></w:tbl></w:body></w:document>'.format(word))
        rows = self.read()["excerpts"]
        self.assertEqual([(r["first"], r["text"]) for r in rows], [("P1", "Header"), ("P3", "Current rule")])


if __name__ == "__main__":
    unittest.main()
