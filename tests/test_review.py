"""Acceptance tests through the same terminal entrypoint as a downloaded copy."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import unquote
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
CLI = Path(os.environ.get("FOLDERBRIEF_TEST_CLI", ROOT / "folderbrief"))
EXAMPLE = ROOT / "examples/交件"


def simple_pdf(pages):
    """Create small public-domain fixtures, including pages with no text."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               ("<< /Type /Pages /Count %d /Kids [%s] >>" %
                (len(pages), " ".join("%d 0 R" % (4 + 2 * i) for i in range(len(pages))))).encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, text in enumerate(pages):
        objects.append(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] "
                        "/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (5 + 2 * i)).encode())
        stream = ("BT /F1 12 Tf 10 200 Td (%s) Tj ET" % text).encode() if text else b""
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(b"%d 0 obj\n" % i + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for at in offsets:
        data.extend(b"%010d 00000 n \n" % at)
    data.extend(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))
    return bytes(data)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def put(self, name, content):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return p

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, str(CLI), *map(str, args)],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr + result.stdout)
        return result.stdout if ok else result.stderr

    def report(self, *args):
        return json.loads(self.cli(*args, "--json"))

    def test_mixed_office_handoff_and_native_locations(self):
        report = self.report(EXAMPLE, "--update", EXAMPLE / "舊版.xlsx", EXAMPLE / "新版.xlsx")
        hits = {f["note"]["ref"]: f["current"]["ref"] for f in report["update"]["findings"]}
        self.assertEqual(hits, {"README.md:L3": "新版.xlsx:'交件'!A2:B2", "說明會.pptx:S2.P2": "新版.xlsx:'交件'!A3:B3",
                                "現場提醒.txt:L1-L2": "新版.xlsx:'交件'!A4"})
        self.assertTrue(report["coverage"]["complete_for_supported_inputs"])
        refs = {r["ref"] for r in report["excerpts"]}
        self.assertTrue({"現場提醒.txt:L1", "現場提醒.txt:L2"}.isdisjoint(refs))
        self.assertIn("現場提醒.txt:L4", refs)
        self.assertTrue(any(r.startswith("收件回條.pdf:Pg1.L") for r in refs))

    def test_rewrapping_a_rule_preserves_it(self):
        old = self.put("old.md", "Keep the original receipt for thirty days.\n")
        new = self.put("new.md", "Keep the original\nreceipt for thirty days.\n")
        self.put("user.md", "Keep the original receipt for thirty days.")
        data = self.report(self.root, "--update", old, new)
        self.assertEqual(data["update"]["findings"], [])
        self.assertEqual(data["update"]["retired"], [])

    def test_wrap_matches_english_and_cjk_but_never_bridges_blank_lines(self):
        old = self.put("old.md", "Keep the original receipt for thirty days.\n\n請保留作業記錄以便交接。\n")
        new = self.put("new.md", "Keep the original receipt for seven days.\n\n請保留交件回條以便交接。\n")
        self.put("copy.md", "請保留作業記錄\n以便交接。\n\nKeep the original\nreceipt for thirty days.\n")
        self.put("sections.md", "請保留作業記錄\n\n以便交接。\n")
        data = self.report(self.root, "--update", old, new)
        self.assertEqual([f["note"]["ref"] for f in data["update"]["findings"]], ["copy.md:L1-L2", "copy.md:L4-L5"])

    def test_pdf_page_boundaries_and_partially_readable_input(self):
        pdf = self.root / "trial.pdf"
        pdf.write_bytes(simple_pdf(["First page", "", "Receipt reference A10"]))
        data = self.report(self.root, "-q", "reference")
        self.assertEqual([v["ref"] for v in data["excerpts"]], ["trial.pdf:Pg3.L1"])
        self.assertFalse(data["coverage"]["complete_for_supported_inputs"])
        self.assertIn("第 2 頁", data["coverage"]["warnings"][0])

    def test_pdf_without_text_does_not_become_an_empty_authority(self):
        pdf = self.root / "scan.pdf"
        pdf.write_bytes(simple_pdf([""]))
        text = self.put("spec.md", "Return the document to the help desk.")
        self.assertIn("OCR", self.cli(self.root, "--update", text, pdf, ok=False))

    def test_pdf_soft_wraps_stop_at_blank_records_and_page_breaks(self):
        old = self.put("old.md", "Keep the original receipt for thirty days.")
        new = self.put("new.md", "Keep the original receipt for seven days.")
        pdf = self.root / "copy.pdf"
        pdf.write_bytes(simple_pdf([r"Keep the original\nreceipt for thirty days.",
                                    r"Keep the original\n\nreceipt for thirty days.",
                                    "Keep the original", "receipt for thirty days."]))
        report = self.report(self.root, "--update", old, new)
        self.assertEqual([h["note"]["ref"] for h in report["update"]["findings"]], ["copy.pdf:Pg1.L1-Pg1.L2"])

    def test_scope_excludes_named_paths_and_reports_unsupported_formats(self):
        self.put(".folderbriefignore", "drafts/\n*.private.md\n")
        self.put("drafts/a.md", "draft text")
        self.put("notes/sub/file.private.md", "private")
        self.put("notes/team.md", "public")
        self.put("notes/skip.md", "excluded")
        self.put("other.png", "unsupported placeholder")
        data = self.report(self.root, "--exclude", "notes/skip.md")
        self.assertEqual([r["file"] for r in data["sources"]], ["notes/team.md"])
        self.assertEqual(data["coverage"]["unsupported"], {"png": 1})

    @unittest.skipUnless(shutil.which("git"), "requires local Git")
    def test_git_subdirectory_respects_gitignore_and_includes_tracked_exceptions(self):
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        self.put(".gitignore", "*.local.md\n")
        self.put("sub/ignored.local.md", "not for handoff")
        self.put("sub/tracked.local.md", "tracked")
        self.put("sub/context.md", "visible")
        self.put("outside.md", "outside")
        subprocess.run(["git", "-C", str(self.root), "add", "-f", "sub/tracked.local.md"], check=True)
        data = self.report(self.root / "sub")
        self.assertTrue(data["coverage"]["git_ignores"])
        self.assertEqual({d["file"] for d in data["sources"]}, {"tracked.local.md", "context.md"})

    def test_json_and_markdown_reruns_skip_their_own_outputs(self):
        self.put("readme.md", "Contact the project team.")
        out = self.root / "brief.json"
        self.cli(self.root, "-o", out)
        self.cli(self.root, "-o", self.root / "brief.md")
        self.cli(self.root, "-o", out)
        self.assertEqual([r["file"] for r in json.loads(out.read_text())["sources"]], ["readme.md"])
        protected = self.put("user.json", '{"type":"user"}')
        self.cli(self.root, "-o", protected, ok=False)
        self.assertEqual(protected.read_text(), '{"type":"user"}')

    def test_raw_findings_are_complete_and_zip_expands_the_limited_preview(self):
        old = self.put("old.txt", "保存期限：14 日。")
        new = self.put("new.txt", "保存期限：7 日。")
        for i in range(45):
            self.put("notes/n%02d.md" % i, "保存期限：14 日。")
        args = (self.root, "--update", old, new)
        self.assertEqual(len(self.report(*args)["update"]["findings"]), 45)
        self.assertEqual(self.cli(*args).count("- 待複核 "), 40)
        self.assertEqual(self.cli(*args, "--all-findings").count("- 待複核 "), 45)
        out = self.root / "full.zip"
        self.cli(*args, "-o", out)
        with ZipFile(out) as z:
            self.assertEqual(z.read("brief.md").decode().count("- 待複核 "), 45)

    def test_manifest_links_and_original_bytes_survive_renamed_zip(self):
        note = self.put("name [1] 100%.md", "A file with punctuation.\n")
        out = self.root / "bundle.zip"
        self.cli(self.root, "-o", out)
        with ZipFile(out) as z:
            data = json.loads(z.read("manifest.json"))
            member = next(r for r in data["files"] if r["role"] == "source")
            self.assertEqual(member["sha256"], hashlib.sha256(note.read_bytes()).hexdigest())
            self.assertEqual(z.read(member["path"]), note.read_bytes())
            import re
            urls = re.findall(r"\]\(([^)]+)\)", z.read("brief.md").decode().split("## ZIP 內的原檔")[1])
            self.assertEqual([unquote(url) for url in urls], [member["path"]])
        renamed = self.root / "給同事.zip"
        out.rename(renamed)
        self.assertIn("1 份原檔", self.cli("--verify", renamed))

    def test_verification_detects_a_changed_original_even_with_valid_zip_crc(self):
        self.put("plan.md", "v1")
        original, changed = self.root / "full.zip", self.root / "edited.zip"
        self.cli(self.root, "-o", original)
        with ZipFile(original) as src, ZipFile(changed, "w") as dst:
            for info in src.infolist():
                content = b"v2" if info.filename == "sources/plan.md" else src.read(info)
                dst.writestr(info.filename, content)
        self.assertIn("SHA-256", self.cli("--verify", changed, ok=False))

    def test_missing_member_is_reported_and_beta_crc_is_distinguished(self):
        original, altered = self.root / "full.zip", self.root / "missing.zip"
        self.cli("--demo", "-o", original)
        with ZipFile(original) as src, ZipFile(altered, "w") as dst:
            for n in src.namelist():
                if n != "brief.md":
                    dst.writestr(n, src.read(n))
        self.assertIn("不一致", self.cli("--verify", altered, ok=False))
        legacy = self.root / "beta.zip"
        with ZipFile(legacy, "w") as z:
            z.comment = b"FolderBrief 1"
            z.writestr("brief.md", "# old format")
        self.assertIn("CRC", self.cli("--verify", legacy))

    def test_python_indentation_is_retained(self):
        self.put("main.py", "def save():\n    return 'receipt'\n")
        result = self.report(self.root, "-q", "return", "--lines", 1)
        self.assertEqual(result["excerpts"][0]["text"], "    return 'receipt'")

    def test_blank_text_is_unsuitable_as_either_explicit_specification(self):
        full = self.put("policy.md", "保存期限：七日。")
        blank = self.put("empty.txt", "\ufeff  \n\t")
        for old, new in ((full, blank), (blank, full)):
            with self.subTest(old=old.name):
                out = self.root / "handoff.zip"
                self.assertIn("沒有可比較的正文", self.cli(self.root, "--update", old, new, "-o", out, ok=False))
                self.assertFalse(out.exists())

    def test_git_workspace_requires_git_before_writing_outputs(self):
        (self.root / ".git").mkdir()
        self.put(".gitignore", "*.draft.md\n")
        self.put("draft.draft.md", "A synthetic draft.")
        output = self.root / "handoff.zip"
        result = subprocess.run([sys.executable, str(CLI), str(self.root), "-o", str(output)],
                                env=dict(os.environ, PATH=str(self.root / "empty-bin")),
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Git", result.stderr)
        self.assertFalse(output.exists())

    def test_source_markdown_is_quoted_and_json_preserves_the_original(self):
        line = "See [draft](draft.md) and `ID`."
        self.put("review [copy].md", line)
        self.assertEqual(self.report(self.root)["excerpts"][0]["text"], line)
        rendered = self.cli(self.root)
        self.assertIn("``" + line + "``", rendered)
        self.assertIn("### `review [copy].md`", rendered)


if __name__ == "__main__":
    unittest.main()
