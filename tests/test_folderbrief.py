import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from xml.sax.saxutils import escape


CLI = Path(os.environ.get("FOLDERBRIEF_TEST_CLI", Path(__file__).resolve().parents[1] / "folderbrief"))


class FolderBriefTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def cli(self, *args, success=True):
        result = subprocess.run([sys.executable, str(CLI), *map(str, args)], capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout if success else result.stderr

    def put(self, name, text):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return file

    def word(self, name, paragraphs):
        file = self.root / name
        with zipfile.ZipFile(file, "w") as z:
            p = "".join("<w:p><w:r><w:t>{}</w:t></w:r></w:p>".format(escape(t)) for t in paragraphs)
            z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + p + "</w:body></w:document>")
        return file

    def test_example_reports_two_real_uses_and_excludes_old_source_from_current(self):
        report = self.cli("--demo")
        self.assertEqual(report.count("- 待複核 "), 2)
        self.assertIn("README.md:L2", report)
        self.assertIn("提示.txt:L2", report)
        current = report.split("## 素材節錄")[1]
        self.assertNotIn("規格-v1", current)
        self.assertNotIn("素材保存期限：14 日", current)
        self.assertIn("下一次檢查在 14 日後", current)

    def test_word_sources_cross_format_and_archive_original_bytes(self):
        old = self.word("舊版.docx", ["規格", "上傳容量：25 MB。"])
        new = self.word("新版.docx", ["規格", "上傳容量：10 MB。"])
        note = self.put("接手/README.md", "團隊\n請照『上傳容量: 25 MB』辦理。\n")
        z = self.root / "包.zip"
        self.cli(self.root, "--update", old, new, "-o", z)
        with zipfile.ZipFile(z) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(set(archive.namelist()), {"brief.md", "manifest.json", "versions/old/舊版.docx", "versions/current/新版.docx", "sources/接手/README.md"})
            for key, expected in [("versions/current/新版.docx", new), ("versions/old/舊版.docx", old), ("sources/接手/README.md", note)]:
                self.assertEqual(archive.read(key), expected.read_bytes())
            report = archive.read("brief.md").decode()
            for quote in ["新版.docx:P2", "接手/README.md:L2", "請照『上傳容量: 25 MB』辦理。"]:
                self.assertIn(quote, report)
            self.assertIn("(sources/%E6%8E%A5%E6%89%8B/README.md)", report)

    def test_short_fields_keep_values_and_decimal_boundaries(self):
        old = self.put("old.md", "Timeout: 14\n上限：8\n")
        new = self.put("new.md", "Timeout: 7\n上限：4\n")
        self.put("note.md", "Timeout: 140\nTimeout: 14.5\nTimeout: 14\n上限：80\n上限：8\n只有 14\n")
        report = self.cli(self.root, "--update", old, new)
        self.assertEqual(report.count("- 待複核 "), 2)
        self.assertIn("- 待複核 \x60note.md:L3\x60", report)
        self.assertIn("- 待複核 \x60note.md:L5\x60", report)

    def test_moved_and_still_valid_rule_generates_no_hit(self):
        old = self.put("old.md", "Plan limits: 14 days\nOffice hours: Monday\n")
        new = self.put("new.md", "Office hours: Monday\nFor legacy accounts use Plan limits: 14 days in this section.\n")
        self.put("note.md", "Plan limits: 14 days\nOffice hours: Monday\n")
        report = self.cli(self.root, "--update", old, new)
        self.assertNotIn("- 待複核 ", report)

    def test_unpaired_deletion_and_repeated_targets(self):
        old = self.put("old.md", "退件使用紙本申請。\n")
        new = self.put("new.md", "# 新版\n登入完成後可下載出席證明。\n")
        self.put("memo.txt", "退件使用紙本申請。\n其他內容\n過往要求：退件使用紙本申請。\n")
        report = self.cli(self.root, "--update", old, new)
        self.assertEqual(report.count("- 待複核 "), 2)
        self.assertIn("替代句尚未定位", report)
        self.assertNotIn("新版對照", report)

    def test_focus_and_budget_prioritize_actual_hits(self):
        self.put("notes.md", "a\nb\nc\n交件命中\nd\ne\n")
        self.put("more.md", "unrelated\n")
        report = self.cli(self.root, "-q", "交件", "--lines", 1)
        self.assertIn("notes.md:L4", report)
        self.assertNotIn("notes.md:L3", report)
        self.assertNotIn("more.md", report)
        self.assertIn("1 行或段落", report)

    def test_ignores_hidden_symlinks_generated_output_and_build(self):
        doc = self.put("notes.md", "公開原文\n")
        self.put(".private/keep.md", "secret fixture")
        self.put("node_modules/vendor.md", "vendor fixture")
        os.symlink(doc, self.root / "alias.md")
        first = self.root / "first.md"
        self.cli(self.root, "-o", first)
        self.cli(self.root, "-o", first)
        report = self.cli(self.root)
        self.assertIn("notes.md:L1", report)
        for ignored in ["first.md", "alias.md", "secret fixture", "vendor fixture"]:
            self.assertNotIn(ignored, report)

    def test_existing_user_file_and_input_bytes_survive(self):
        note = self.put("handoff.md", "retain me")
        self.cli("--demo", "-o", note, success=False)
        self.assertEqual(note.read_text(), "retain me")
        new = self.put("current.md", "最新原文")
        self.cli(self.root, "--update", note, new, "-o", new, success=False)
        self.assertEqual(new.read_text(), "最新原文")

    def test_corrupt_word_or_invalid_text_is_counted_or_fails_if_authority(self):
        bad = self.root / "broken.docx"
        bad.write_bytes(b"invalid file")
        (self.root / "binary.txt").write_bytes(b"\xff\xff")
        good = self.put("usable.md", "正常文字")
        report = self.cli(self.root)
        self.assertIn("usable.md:L1", report)
        self.assertIn("broken.docx", report)
        self.assertIn("binary.txt", report)
        self.cli(self.root, "--update", bad, good, success=False)

    def test_root_with_spaces_and_utf16_line_locations(self):
        folder = self.root / "my work"
        folder.mkdir()
        (folder / "字詞.txt").write_bytes("first\r\n第二行\r\n".encode("utf-16"))
        report = self.cli(folder, "-q", "第二", "--lines", 1)
        self.assertIn("字詞.txt:L2", report)
        self.assertIn("第二行", report)

    def test_sibling_versions_with_same_basename_keep_distinct_archive_names(self):
        old = self.put("v1/spec.md", "期間：14 日")
        new = self.put("v2/spec.md", "期間：7 日")
        note = self.put("job/spec.md", "期間：14 日")
        out = self.root / "out.zip"
        self.cli(note.parent, "--update", old, new, "-o", out)
        with zipfile.ZipFile(out) as z:
            self.assertEqual(z.read("versions/current/spec.md"), new.read_bytes())
            self.assertEqual(z.read("versions/old/spec.md"), old.read_bytes())
            self.assertEqual(z.read("sources/spec.md"), note.read_bytes())
            report = z.read("brief.md").decode()
        self.assertIn("- 待複核 \x60spec.md:L1\x60", report)
        self.assertIn("新版/spec.md:L1", report)

    def test_empty_folder_is_valid_and_invalid_arguments_fail(self):
        self.assertIn("沒有可節錄", self.cli(self.root))
        self.cli(self.root, "--lines", 0, success=False)
        self.cli(self.root / "missing", success=False)
        self.cli("--demo", self.root, success=False)
        self.cli(self.root, "-o", self.root / "out.bin", success=False)


if __name__ == "__main__":
    unittest.main()
