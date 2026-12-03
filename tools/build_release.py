#!/usr/bin/env python3
"""Build the offline distribution and installable skill from reviewed files."""
import argparse
import hashlib
import io
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/folderbrief"
VERSION = runpy.run_path(str(SKILL / "scripts/folderbrief_core/__init__.py"))["VERSION"]
STAMP = (2026, 12, 3, 0, 0, 0)


def member(archive, name, data, executable=False):
    info = zipfile.ZipInfo(name, STAMP)
    info.create_system = 3
    info.external_attr = (0o100755 if executable else 0o100644) << 16
    archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def source_files():
    manifest = ROOT / "tools/release-files.txt"
    files = []
    for name in manifest.read_text(encoding="utf-8").splitlines():
        if not name or name.startswith("#"):
            continue
        path = ROOT / name
        if not path.is_file() or path.resolve() != path or not path.is_relative_to(ROOT):
            raise ValueError("Missing or invalid release input " + name)
        files.append(path)
    return sorted(files)


def portable(wheels):
    contents = {"__main__.py": b"from folderbrief import cli\nraise SystemExit(cli())\n"}
    notices = {}
    for path in wheels:
        with zipfile.ZipFile(path) as wheel:
            for item in wheel.infolist():
                if item.is_dir():
                    continue
                if item.filename in contents:
                    raise ValueError("Duplicate application member " + item.filename)
                data = wheel.read(item)
                contents[item.filename] = data
                if ".dist-info/licenses/" in item.filename:
                    notices[path.name.split("-")[0] + "-" + Path(item.filename).name] = data
    buffer = io.BytesIO()
    buffer.write(b"#!/usr/bin/env python3\n")
    with zipfile.ZipFile(buffer, "a") as archive:
        for name, data in sorted(contents.items()):
            member(archive, name, data)
    return buffer.getvalue(), notices


def dependency_wheels(vendor_dir):
    paths = []
    for line in (ROOT / "tools/dependency-wheels.txt").read_text(encoding="ascii").splitlines():
        pin = re.fullmatch(r"([\w.-]+)==([\w.]+) --hash=sha256:([0-9a-f]{64})", line)
        if not pin:
            raise ValueError("Invalid dependency pin in tools/dependency-wheels.txt")
        name, version, digest = pin.groups()
        path = vendor_dir / (name.replace("-", "_") + "-" + version + "-py3-none-any.whl")
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Missing or mismatched dependency wheel " + path.name)
        paths.append(path)
    return paths


def build(vendor_dir, out):
    vendors = dependency_wheels(vendor_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = source_files()
    with tempfile.TemporaryDirectory(dir=out, prefix=".folderbrief-build-") as work:
        stage = Path(work)
        project = stage / "project"
        for source in files:
            target = project / source.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        env = dict(os.environ, SOURCE_DATE_EPOCH="1796256000", PIP_DISABLE_PIP_VERSION_CHECK="1",
                   PIP_NO_INDEX="1", PYTHONDONTWRITEBYTECODE="1")
        subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-index", "--no-build-isolation", "--no-deps",
                        "-w", str(stage), str(project)], check=True, env=env)
        own = next(stage.glob("folderbrief-*.whl"))
        app, notices = portable([own, *vendors])
        notices = {k: v for k, v in notices.items() if not k.startswith("folderbrief-")}
        prefix = "FolderBrief-" + VERSION + "/"
        release = stage / (prefix[:-1] + ".zip")
        with zipfile.ZipFile(release, "w") as archive:
            member(archive, prefix + "folderbrief", app, True)
            member(archive, prefix + "skills/folderbrief/scripts/folderbrief.pyz", app, True)
            for source in files:
                member(archive, prefix + source.relative_to(ROOT).as_posix(), source.read_bytes())
            for wheel in [own, *vendors]:
                member(archive, prefix + "wheels/" + wheel.name, wheel.read_bytes())
            for name, data in sorted(notices.items()):
                member(archive, prefix + "THIRD-PARTY-NOTICES/" + name, data)
        skill_zip = stage / ("folderbrief-skill-" + VERSION + ".zip")
        with zipfile.ZipFile(skill_zip, "w") as archive:
            for source in files:
                if source.is_relative_to(SKILL):
                    member(archive, "folderbrief/" + source.relative_to(SKILL).as_posix(), source.read_bytes())
            member(archive, "folderbrief/scripts/folderbrief.pyz", app, True)
            member(archive, "folderbrief/LICENSE", (ROOT / "LICENSE").read_bytes())
            for name, data in sorted(notices.items()):
                member(archive, "folderbrief/THIRD-PARTY-NOTICES/" + name, data)
        products = (release, skill_zip, own)
        for product in products:
            with zipfile.ZipFile(product) as archive:
                if archive.testzip() is not None:
                    raise ValueError("Integrity check failed for " + product.name)
        checks = "".join(hashlib.sha256(f.read_bytes()).hexdigest() + "  " + f.name + "\n" for f in products)
        sums = stage / "SHA256SUMS.txt"
        sums.write_text(checks, encoding="ascii")
        for file in (*products, sums):
            os.replace(file, out / file.name)
    print(checks, end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", type=Path, default=ROOT / "wheels")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build(args.wheelhouse.resolve(), args.out.resolve())
