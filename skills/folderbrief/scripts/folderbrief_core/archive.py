"""Write local reports and verify the checksum manifest of a handoff ZIP."""
import errno
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import unicodedata
from urllib.parse import quote
import zipfile

from . import ARCHIVE_SIGNATURE, MANIFEST_TYPE, REPORT_TYPE, SIGNATURE, VERSION


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def code_span(value):
    """Keep source text and filenames literal when a Markdown viewer renders them."""
    text = " ↵ ".join(value.splitlines())
    runs = re.findall(r"`+", text)
    fence = "`" * (1 + max((len(run) for run in runs), default=0))
    # CommonMark strips one matching outer space. Padding also separates backticks.
    pad = " " if text.strip(" ") and (text.startswith(("`", " ")) or text.endswith(("`", " "))) else ""
    return fence + pad + text + pad + fence if text else ""


def portable_name(name):
    # Keep Unicode readable and make names such as "draft?.md" portable.
    components = []
    for part in name.split("/"):
        if part in ("", ".", ".."):
            raise ValueError("原檔路徑不完整")
        result = []
        for i, ch in enumerate(part):
            if ch in '%<>:"\\|?*' or ord(ch) < 32 or (i == len(part) - 1 and ch in ". "):
                result.extend("%{:02X}".format(b) for b in ch.encode("utf-8"))
            else:
                result.append(ch)
        safe = "".join(result)
        if re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", safe, re.I):
            safe = "%{:02X}".format(ord(safe[0])) + safe[1:]
        components.append(safe)
    return "/".join(components)


def validate_names(names):
    used, dirs = set(), set()
    for name in names:
        p = PurePosixPath(name)
        if (not name or p.is_absolute() or "\\" in name or str(p) != name
                or ".." in p.parts or any(ord(c) < 32 for c in name)):
            raise ValueError("交接 ZIP 內有無法使用的檔案路徑")
        key = unicodedata.normalize("NFC", name).casefold()
        parents = {str(parent) for parent in PurePosixPath(key).parents}
        if key in used or key in dirs or used.intersection(parents):
            raise ValueError("交接 ZIP 內有重複或跨平台衝突的檔名 " + name)
        used.add(key)
        dirs.update(parents)


def write_archive(target, markdown, attachments):
    files = []
    for name, (role, doc) in sorted(attachments.items()):
        files.append((portable_name(name), role, doc.name, doc.raw))
    validate_names(["brief.md", "manifest.json"] + [path for path, _, _, _ in files])
    links = []
    for path, _, _, _ in files:
        links.append("- [{}]({})".format(code_span(path), quote(path)))
    if links:
        markdown += "\n## ZIP 內的原檔\n\n" + "\n".join(links) + "\n"
    files.insert(0, ("brief.md", "brief", None, markdown.encode("utf-8")))
    manifest = {"type": MANIFEST_TYPE, "schema": 1, "version": VERSION, "files": []}
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.comment = ARCHIVE_SIGNATURE
        for path, role, source, data in files:
            archive.writestr(path, data)
            manifest["files"].append({"path": path, "role": role, "source": source,
                                      "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        archive.writestr("manifest.json", json_bytes(manifest))


def verify_archive(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        validate_names(names)
        if "manifest.json" not in names:
            if archive.comment == b"FolderBrief 1" and "brief.md" in names:
                bad = archive.testzip()
                if bad:
                    raise ValueError("舊版 ZIP 的 CRC 核對失敗 " + bad)
                return "舊版交接 ZIP 的 CRC 核對通過。SHA-256 核驗適用於附 manifest.json 的交接檔。"
            raise ValueError("交接 ZIP 缺少 manifest.json")
        if archive.getinfo("manifest.json").file_size > 4 * 1024 * 1024:
            raise ValueError("交接清單超過可讀上限")
        manifest = json.loads(archive.read("manifest.json"))
        if (not isinstance(manifest, dict) or manifest.get("type") != MANIFEST_TYPE
                or manifest.get("schema") != 1 or not isinstance(manifest.get("files"), list)):
            raise ValueError("無法辨識交接清單格式")
        records = manifest["files"]
        if not all(isinstance(r, dict) and isinstance(r.get("path"), str)
                   and type(r.get("bytes")) is int and isinstance(r.get("sha256"), str) for r in records):
            raise ValueError("交接清單的檔案紀錄不完整")
        expected = [r["path"] for r in records]
        if sorted(expected) != sorted(n for n in names if n != "manifest.json") or "brief.md" not in expected:
            raise ValueError("ZIP 成員與交接清單不一致")
        for record in records:
            name = record["path"]
            if archive.getinfo(name).file_size != record["bytes"]:
                raise ValueError("檔案大小不符 " + name)
            digest = hashlib.sha256()
            with archive.open(name) as source:
                for chunk in iter(lambda: source.read(131072), b""):
                    digest.update(chunk)
            if digest.hexdigest() != record["sha256"]:
                raise ValueError("SHA-256 不符 " + name)
        return "核驗通過，報告及 {} 份原檔的 SHA-256 均與清單相符。".format(len(records) - 1)


def generated(path):
    ext = path.suffix.lower()
    if ext == ".zip":
        try:
            with zipfile.ZipFile(path) as archive:
                return archive.comment in (ARCHIVE_SIGNATURE, b"FolderBrief 1")
        except zipfile.BadZipFile:
            return False
    if ext == ".json":
        with path.open("rb") as f:
            return f.read(96).startswith(('{\n  "type": "' + REPORT_TYPE + '",\n  "schema": 1,').encode())
    with path.open("rb") as f:
        return f.readline(100).rstrip() == SIGNATURE.encode()


def install_new_output(temp, path):
    try:
        os.link(temp, path)
        return
    except OSError as error:
        if error.errno not in {errno.EPERM, errno.EACCES, errno.ENOTSUP, errno.ENOSYS, errno.EXDEV}:
            raise
    # Some removable filesystems do not implement hard links. Reserve the name.
    with path.open("xb") as placeholder:
        identity = os.fstat(placeholder.fileno())
    try:
        os.replace(temp, path)
    except OSError:
        if path.exists() and os.path.samestat(identity, path.lstat()):
            path.unlink()
        raise


def write_result(path, markdown, report, attachments):
    ext = path.suffix.lower()
    if ext not in {".md", ".json", ".zip"}:
        raise ValueError("輸出檔請用 .md、.json 或 .zip")
    existing = path.lstat() if path.exists() and not path.is_symlink() else None
    if path.is_symlink() or (existing and (not path.is_file() or not generated(path))):
        raise ValueError("輸出位置已有其他檔案，請另選名稱")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".folderbrief-", delete=False) as f:
        temp = Path(f.name)
    try:
        if ext == ".zip":
            write_archive(temp, markdown, attachments)
        elif ext == ".json":
            temp.write_bytes(json_bytes(report))
        else:
            temp.write_bytes(markdown.encode("utf-8"))
        if existing:
            current = path.lstat()
            if not os.path.samestat(existing, current) or current.st_mtime_ns != existing.st_mtime_ns:
                raise ValueError("輸出檔在整理期間已變更，請重新執行")
            os.replace(temp, path)
        else:
            install_new_output(temp, path)
    finally:
        temp.unlink(missing_ok=True)
