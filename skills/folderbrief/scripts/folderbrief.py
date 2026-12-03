#!/usr/bin/env python3
"""Build a local project brief, trace old wording and verify a portable handoff."""
import argparse
from collections import defaultdict
from contextlib import nullcontext
from pathlib import Path
import sys
import tempfile

from folderbrief_core import REPORT_TYPE, SIGNATURE, VERSION
from folderbrief_core.archive import code_span, generated, json_bytes, verify_archive, write_result
from folderbrief_core.documents import READ_ERRORS, read_document
from folderbrief_core.matching import compare_versions, find_copies
from folderbrief_core.scope import MAX_FILES, MAX_TOTAL, Scan, scoped_paths


def demo(root):
    texts = {
        "規格-v1.md": "# 交件規格\n素材保存期限：14 日。\n匯出格式：單一 CSV 檔。\n",
        "規格-v2.md": "# 交件規格\n素材保存期限：7 日。\n匯出格式：附索引的 ZIP 檔。\n",
        "README.md": "# 合作交件\n交接要求沿用「素材保存期限：14 日」。\n聯絡窗口在交接清單。\n",
        "提示.txt": "給 coding AI 的說明\n匯出格式：單一 CSV 檔。\n保留檔名中的日期。\n",
        "排程.txt": "下一次檢查在 14 日後。\n",
    }
    for name, contents in texts.items():
        (root / name).write_text(contents, encoding="utf-8")
    return root / "規格-v1.md", root / "規格-v2.md"


def priority(doc):
    return (not doc.path.name.lower().startswith("readme"),
            doc.path.suffix.lower() not in {".md", ".txt", ".docx", ".rst"}, doc.name.casefold(), doc.name)


def choose_excerpts(docs, blocked, focus, budget):
    primary, secondary = [], []
    needle = focus.casefold() if focus else ""
    for doc in docs:
        available = [i for i, line in enumerate(doc.lines) if line.strip() and i not in blocked[doc.name]]
        if needle:
            hits = [i for i in available if needle in doc.lines[i].casefold()]
            if hits:
                primary.append((doc.name, iter(hits)))
                neighbours = {n for i in hits for n in (i - 1, i + 1)} - set(hits)
                # An adjacent native record belongs to the same sheet, slide or PDF page.
                if doc.locations:
                    def section(i):
                        loc = doc.locator(i)
                        return loc.rsplit("!", 1)[0] if "!" in loc else loc.split(".", 1)[0]
                    neighbours = {n for i in hits for n in (i - 1, i + 1) if n in neighbours
                                  and 0 <= n < len(doc.lines) and section(n) == section(i)}
                secondary.append((doc.name, iter(i for i in available if i in neighbours)))
        elif available:
            primary.append((doc.name, iter(available)))
    chosen = defaultdict(list)
    for pools in (primary, secondary):
        while pools and budget:
            active = []
            for name, indexes in pools:
                i = next(indexes, None)
                if i is not None:
                    chosen[name].append(i)
                    active.append((name, indexes))
                    budget -= 1
                    if not budget:
                        break
            pools = active
    return chosen


def shorten(text, size=260, focus=""):
    if len(text) <= size:
        return text
    pos = text.casefold().find(focus.casefold()) if focus else 0
    start = max(0, min(max(0, pos) - 45, len(text) - size))
    return ("…" if start else "") + text[start:start + size] + ("…" if start + size < len(text) else "")


def evidence(doc, start, end):
    return {"file": doc.name, "first": doc.locator(start), "last": doc.locator(end),
            "ref": doc.ref(start, end), "text": "\n".join(doc.lines[start:end + 1]).rstrip()}


def read_pair(root, pair, output):
    if not pair:
        return None, None
    paths = [p.expanduser().resolve(strict=True) for p in pair]
    if paths[0].samefile(paths[1]):
        raise ValueError("舊版與新版是同一個檔案")
    loaded = []
    for path in paths:
        if output is not None and (output == path or (output.is_file() and output.samefile(path))):
            raise ValueError("輸出位置與規格檔相同")
        name = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name
        try:
            doc = read_document(path, name)
            if not any(line.strip() for line in doc.lines):
                raise ValueError("指定規格沒有可比較的正文")
            loaded.append(doc)
        except READ_ERRORS as error:
            raise ValueError("無法讀取指定規格 {} ({})".format(path, error)) from error
    return loaded[0], loaded[1]


def build_report(root, pair, focus, budget, output, patterns):
    scan = Scan()
    old, new = read_pair(root, pair, output)
    excluded = {d.path for d in (old, new) if d}
    if output:
        excluded.add(output)
    docs, total = [], 0
    for path in scoped_paths(root, excluded, patterns, scan):
        if len(docs) >= MAX_FILES:
            scan.warn("已達 1,000 份素材上限，後續檔案未檢查")
            break
        name = path.relative_to(root).as_posix()
        try:
            if path.suffix.lower() in {".md", ".json"} and generated(path):
                continue
            doc = read_document(path, name)
        except READ_ERRORS as error:
            scan.warn("{} ({})".format(name, error))
            continue
        if doc.lines and doc.lines[0] == SIGNATURE:
            continue
        cost = max(len(doc.raw), sum(len(line.encode("utf-8")) for line in doc.lines))
        if total + cost > MAX_TOTAL:
            scan.warn("已達 96 MiB 掃描上限，後續檔案未檢查")
            break
        docs.append(doc)
        total += cost
    docs.sort(key=priority)
    attachments, blocked = {}, defaultdict(set)
    update = None
    all_docs = list(docs)
    if old:
        reserved = {d.name for d in docs}
        if old.name == new.name:
            old.name, new.name = "舊版/" + old.name, "新版/" + new.name
        for role, doc in (("舊版", old), ("新版", new)):
            while doc.name in reserved:
                doc.name = role + "/" + doc.name
            reserved.add(doc.name)
        all_docs = [old, new] + docs
        changes, added = compare_versions(old, new)
        findings = []
        for doc, first, last, text in find_copies(docs, changes):
            prior, current, alignment = changes[text]
            blocked[doc.name].update(range(first, last + 1))
            findings.append({"note": evidence(doc, first, last), "literal": text,
                             "old": evidence(old, prior.start, prior.end),
                             "current": evidence(new, current.start, current.end) if current else None,
                             "alignment": alignment})
        added_spans = dict.fromkeys((r.start, r.end) for r in added)
        update = {"old": old.name, "current": new.name, "findings": findings,
                  "retired": [evidence(old, prior.start, prior.end) for prior, _, _ in changes.values()],
                  "added": [evidence(new, a, b) for a, b in added_spans]}
        attachments["versions/old/" + old.path.name] = ("previous", old)
        attachments["versions/current/" + new.path.name] = ("current", new)
        docs.insert(0, new)
    for doc in all_docs:
        for notice in doc.notices:
            scan.warn(doc.name + " (" + notice + ")")
    chosen = choose_excerpts(docs, blocked, focus, budget)
    excerpts = []
    for doc in docs:
        for i in sorted(chosen.get(doc.name, [])):
            item = evidence(doc, i, i)
            item["text"] = shorten(item["text"], focus=focus)
            excerpts.append(item)
        if doc is not new and (doc.name in chosen or blocked.get(doc.name)):
            attachments["sources/" + doc.name] = ("source", doc)
    report = {"type": REPORT_TYPE, "schema": 1, "version": VERSION,
              "focus": focus or None, "line_budget": budget, "update": update, "excerpts": excerpts,
              "sources": [{"file": d.name, "bytes": len(d.raw), "records": len(d.lines)} for d in all_docs],
              "coverage": {"files_read": len(all_docs), "files_excerpted": len(chosen), "records_excerpted": len(excerpts),
                           "git_ignores": scan.git_ignores, "unsupported": dict(sorted(scan.unsupported.items())),
                           "complete_for_supported_inputs": not scan.incomplete, "warnings": scan.warnings}}
    return report, attachments


def display(text, literal=""):
    return code_span(shorten(" ↵ ".join(text.splitlines()), focus=literal))


def markdown(report, show_all=False):
    lines = [SIGNATURE, "# FolderBrief", "", "以下節錄來自指定的文件。請依目前交接任務解讀引文，並按標示的位置核對。", ""]
    update = report["update"]
    if update:
        lines += ["## 規格更新", "", "舊版 {} → 新版 {}".format(code_span(update["old"]), code_span(update["current"])), "",
                  "找到 {} 處仍含舊原文的引用，供逐項複核。".format(len(update["findings"]))]
        findings = update["findings"] if show_all else update["findings"][:40]
        for hit in findings:
            prior, note, current = hit["old"], hit["note"], hit["current"]
            lines += ["", "- 待複核 " + code_span(note["ref"]),
                      "  - 文件寫法　" + display(note["text"], hit["literal"]),
                      "  - 舊文 {}　{}".format(code_span(prior["ref"]), display(prior["text"], hit["literal"]))]
            if current:
                label = "新版對照" if hit["alignment"] == "field" else "新版對照（相近字句）"
                lines.append("  - {} {}　{}".format(label, code_span(current["ref"]), display(current["text"])))
            else:
                lines.append("  - 在可讀的新版內容中，替代句尚未定位。")
        if len(findings) < len(update["findings"]):
            lines.append("\n另有 {} 處。加上 `--all-findings` 可展開全部。".format(len(update["findings"]) - len(findings)))
        if update["added"]:
            lines += ["", "### 新版新增或改寫的原文", ""]
            added = update["added"] if show_all else update["added"][:12]
            lines += ["- {}　{}".format(code_span(a["ref"]), display(a["text"])) for a in added]
            if len(added) < len(update["added"]):
                lines.append("另有 {} 項，可用 `--all-findings` 查看。".format(len(update["added"]) - len(added)))
    lines += ["", "## 素材節錄"]
    if report["focus"]:
        lines += ["", "選取含 {} 的原文及鄰近內容。".format(code_span(report["focus"]))]
    last_file = None
    for item in report["excerpts"]:
        if item["file"] != last_file:
            lines += ["", "### " + code_span(item["file"]), ""]
            last_file = item["file"]
        lines.append("- {}　{}".format(code_span(item["ref"]), code_span(item["text"])))
    if not report["excerpts"]:
        lines += ["", "目前條件沒有可節錄的文字。"]
    coverage = report["coverage"]
    lines += ["", "## 範圍", "", "已讀 {files_read} 份檔案，節錄 {files_excerpted} 份中的 {records_excerpted} 行或段落。".format(**coverage),
              "L 為文字行，P 為 Word 段落，Pg 為 PDF 頁，S 為投影片。Excel 使用工作表及儲存格範圍。"]
    if update:
        lines.append("複核位置來自原文字句比對。語意改寫及單獨數字仍需人工判斷。")
    if coverage["unsupported"]:
        groups = ["{} × {}".format(code_span(ext), count) for ext, count in coverage["unsupported"].items()]
        lines.append("略過未支援格式　" + "、".join(groups))
    if coverage["warnings"]:
        lines += ["", "有 {} 項讀取或範圍提示。".format(len(coverage["warnings"]))]
        lines += ["- " + code_span(w) for w in coverage["warnings"]]
    return "\n".join(lines).strip() + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="folderbrief", description="整理本機資料夾、追查舊規格引文，並產生可核對的交接文件。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="試用　folderbrief --demo\n整理　folderbrief . -q 交件 --lines 12\n"
               "交接　folderbrief . --update old.docx new.docx -o handoff.zip\n核驗　folderbrief --verify handoff.zip")
    parser.add_argument("folder", nargs="?", type=Path, help="要整理的資料夾")
    parser.add_argument("--update", nargs=2, type=Path, metavar=("OLD", "NEW"), help="明確指定舊版和新版規格")
    parser.add_argument("-q", "--focus", metavar="文字", help="只節錄含字詞的內容及鄰近文字")
    parser.add_argument("--lines", type=int, default=60, metavar="N", help="素材節錄總行數，預設 60")
    parser.add_argument("--exclude", action="append", default=[], metavar="GLOB", help="從資料夾略過指定檔案或目錄，可重複")
    parser.add_argument("--all-findings", action="store_true", help="在 Markdown 展開全部規格命中及新版變動")
    parser.add_argument("--json", action="store_true", help="在終端輸出機器可讀的完整報告")
    parser.add_argument("-o", "--output", type=Path, help="寫入 .md、.json 或含所引原檔的 .zip")
    parser.add_argument("--verify", metavar="交接.zip", type=Path, help="核對交接 ZIP 的成員及 SHA-256")
    parser.add_argument("--demo", action="store_true", help="使用內建工作資料試跑")
    parser.add_argument("--version", action="version", version="FolderBrief " + VERSION)
    args = parser.parse_args(argv)
    if args.verify:
        if any((args.folder, args.update, args.focus, args.output, args.demo, args.json, args.all_findings, args.exclude, args.lines != 60)):
            parser.error("--verify 單獨使用")
        print(verify_archive(args.verify.expanduser()))
        return
    if args.lines < 1:
        parser.error("--lines 必須大於零")
    if args.focus is not None and not args.focus.strip():
        parser.error("-q 需要可搜尋的字詞")
    if args.json and args.output and args.output.suffix.lower() != ".json":
        parser.error("--json 搭配 -o 時請使用 .json 副檔名")
    if args.demo and (args.folder or args.update):
        parser.error("--demo 會自備資料夾與兩份規格")
    if not args.demo and not args.folder:
        parser.error("請指定資料夾，或用 --demo 試跑")
    dest = args.output.expanduser() if args.output else None
    out = dest.parent.resolve() / dest.name if dest else None
    with tempfile.TemporaryDirectory() if args.demo else nullcontext() as trial:
        root = Path(trial).resolve() if args.demo else args.folder.expanduser().resolve()
        if not root.is_dir():
            parser.error("找不到資料夾 " + str(root))
        versions = demo(root) if args.demo else args.update
        report, files = build_report(root, versions, args.focus, args.lines, out, args.exclude)
        if args.json and not out:
            sys.stdout.write(json_bytes(report).decode("utf-8"))
        elif out:
            rendered = "" if out.suffix.lower() == ".json" else markdown(report, args.all_findings or out.suffix.lower() == ".zip")
            write_result(out, rendered, report, files)
            print("已寫入 " + str(out), file=sys.stderr)
        else:
            sys.stdout.write(markdown(report, args.all_findings))


def cli():
    try:
        if not sys.stdout.isatty() and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        main()
        return 0
    except BrokenPipeError:
        return 0
    except READ_ERRORS as error:
        print("FolderBrief — " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(cli())
