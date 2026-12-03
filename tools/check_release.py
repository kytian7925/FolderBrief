"""Check each installable artifact in a fresh directory without site packages."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
VERSION = runpy.run_path(str(ROOT / "skills/folderbrief/scripts/folderbrief_core/__init__.py"))["VERSION"]


def check(out):
    full = "FolderBrief-" + VERSION
    skill = "folderbrief-skill-" + VERSION
    wheel = "folderbrief-" + VERSION + "-py3-none-any.whl"
    expected = {full + ".zip", skill + ".zip", wheel}
    sums = {}
    for line in (out / "SHA256SUMS.txt").read_text(encoding="ascii").splitlines():
        digest, name = line.split("  ")
        if name not in expected or name in sums:
            raise ValueError("Unexpected checksum record " + name)
        sums[name] = digest
    if set(sums) != expected:
        raise ValueError("Incomplete release checksum file")
    for name, digest in sums.items():
        if hashlib.sha256((out / name).read_bytes()).hexdigest() != digest:
            raise ValueError("Checksum mismatch " + name)
    with zipfile.ZipFile(out / (full + ".zip")) as bundle, zipfile.ZipFile(out / (skill + ".zip")) as install:
        runtime = install.read("folderbrief/scripts/folderbrief.pyz")
        if runtime != bundle.read(full + "/folderbrief") or runtime != bundle.read(full + "/skills/folderbrief/scripts/folderbrief.pyz"):
            raise ValueError("Distributions contain different runtimes")
        for arc, base in [(bundle, full), (install, "folderbrief")]:
            for name in ["LICENSE", "THIRD-PARTY-NOTICES/pypdf-LICENSE", "THIRD-PARTY-NOTICES/typing_extensions-LICENSE"]:
                if not arc.read(base + "/" + name).strip():
                    raise ValueError("Empty license file " + name)
        if (out / wheel).read_bytes() != bundle.read(full + "/wheels/" + wheel):
            raise ValueError("Embedded wheel differs")
        with tempfile.TemporaryDirectory(prefix="folderbrief install ") as work:
            work = Path(work)
            tool = work / "installed skill" / "scripts" / "folderbrief.pyz"
            tool.parent.mkdir(parents=True)
            tool.write_bytes(runtime)
            example = ROOT / "examples/交件"
            cmd = [sys.executable, "-I", "-S", str(tool)]
            def run(*args):
                return subprocess.check_output([*cmd, *map(str, args)], cwd=work).decode("utf-8")
            if run("--version").strip() != "FolderBrief " + VERSION:
                raise ValueError("Portable version mismatch")
            args = (example, "--update", example / "舊版.xlsx", example / "新版.xlsx")
            if run(*args) != (ROOT / "examples/交接預覽.md").read_text(encoding="utf-8"):
                raise ValueError("Example preview differs from the released runtime")
            report = json.loads(run(*args, "--json"))
            if len(report["update"]["findings"]) != 3 or not report["coverage"]["complete_for_supported_inputs"]:
                raise ValueError("Incomplete mixed-format example")
            handoff = work / "handoff.zip"
            run(*args, "-o", handoff)
            run("--verify", handoff)
            run("--verify", ROOT / "examples/交接範例.zip")
    print("Release hashes, licenses, offline runtime, example and ZIP verification passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path)
    check(parser.parse_args().output_directory.resolve())
