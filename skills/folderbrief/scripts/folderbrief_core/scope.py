"""Select local inputs with a repeatable and inspectable scope."""
import fnmatch
import os
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .documents import FORMATS

SKIP_DIRS = {"node_modules", "vendor", "build", "dist", "target", "__pycache__", "coverage", "venv"}
SKIP_FILES = {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "composer.lock"}
MAX_FILES = 1000
MAX_TOTAL = 96 * 1024 * 1024


@dataclass
class Scan:
    warnings: list = field(default_factory=list)
    unsupported: Counter = field(default_factory=Counter)
    git_ignores: bool = False
    incomplete: bool = False

    def warn(self, text):
        self.incomplete = True
        self.warnings.append(text)


def ignore_patterns(root, extra):
    ignore_file = root / ".folderbriefignore"
    patterns = []
    if ignore_file.is_file() and not ignore_file.is_symlink():
        for line in ignore_file.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                patterns.append(line)
    return patterns + list(extra)


def ignored(relative, patterns, directory=False):
    parts = relative.parts
    if any(part.startswith(".") or part in SKIP_DIRS for part in parts) or relative.name in SKIP_FILES:
        return True
    for pattern in patterns:
        directories_only = pattern.endswith("/")
        pattern = pattern.rstrip("/")
        anchored = "/" in pattern
        pattern = pattern.lstrip("/")
        for pos, name in enumerate(parts, 1):
            if directories_only and pos == len(parts) and not directory:
                continue
            candidate = "/".join(parts[:pos]) if anchored else name
            if fnmatch.fnmatchcase(candidate, pattern):
                return True
    return False


def scoped_paths(root, excluded, extra, scan):
    patterns = ignore_patterns(root, extra)
    is_repo = any((parent / ".git").exists() for parent in (root, *root.parents))
    git = shutil.which("git") if is_repo else None
    names = None
    if git:
        result = subprocess.run([git, "-C", str(root), "ls-files", "--cached", "--others",
                                 "--exclude-standard", "-z", "--", "."], capture_output=True)
        if result.returncode == 0:
            names = sorted(set(os.fsdecode(s) for s in result.stdout.split(b"\0") if s))
            scan.git_ignores = True
        else:
            raise ValueError("Git 無法列出工作目錄，請檢查 Git 狀態及資料夾權限")
    elif is_repo:
        raise ValueError("這是 Git 工作目錄，但找不到 Git。請讓 git 可在 PATH 中執行，或把要交接的檔案複製到獨立資料夾。")

    def walk():
        def on_error(error):
            scan.warn("無法讀取資料夾 " + str(error.filename))
        for base, dirs, files in os.walk(root, onerror=on_error):
            rel = Path(base).relative_to(root)
            dirs[:] = sorted(name for name in dirs if not ignored(rel / name, patterns, True)
                             and not (Path(base) / name).is_symlink())
            for name in sorted(files):
                yield (rel / name).as_posix()

    symlink_parents = {}
    for name in names if names is not None else walk():
        rel = Path(name)
        if rel.is_absolute() or ".." in rel.parts or ignored(rel, patterns):
            continue
        path = root / rel
        if path in excluded or path.is_symlink():
            continue
        if names is not None:
            if rel.parent not in symlink_parents:
                symlink_parents[rel.parent] = any((root / parent).is_symlink() for parent in rel.parents)
            if symlink_parents[rel.parent]:
                continue
        if not path.is_file():
            continue
        ext = path.suffix.lower().lstrip(".")
        if ext in FORMATS:
            yield path
        else:
            scan.unsupported[ext or "(無副檔名)"] += 1
