"""Build a repository ZIP with root-level files; do not include a Git database or local state."""

from __future__ import annotations

import argparse
import hashlib
import tomllib
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from apainty import __version__
from apainty.store import atomic

ROOT = Path(__file__).resolve().parents[1]
FIXED = (
    "README.md",
    "LICENSE",
    "AGENTS.md",
    "CONTRIBUTING.md",
    "CHANGELOG.md",
    "SECURITY.md",
    "pyproject.toml",
    ".gitignore",
    ".gitattributes",
    ".github/workflows/ci.yml",
    "apainty/py.typed",
    "examples/manifest.json",
)
PATTERNS = (
    "apainty/**/*.py",
    "tools/*.py",
    "tests/**/*.py",
    "docs/*.md",
    "examples/*.apt",
    "examples/*.jpg",
)


def sources() -> list[Path]:
    files = {ROOT / name for name in FIXED}
    for pattern in PATTERNS:
        files.update(ROOT.glob(pattern))
    for path in files:
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(ROOT):
            raise ValueError(f"Invalid release input: {path}")
    return sorted(files, key=lambda path: path.relative_to(ROOT).as_posix())


def archive() -> bytes:
    with (ROOT / "pyproject.toml").open("rb") as f:
        if tomllib.load(f)["project"]["version"] != __version__:
            raise ValueError("Package version mismatch")
    stream = BytesIO()
    with ZipFile(stream, "w") as output:
        for path in sources():
            name = path.relative_to(ROOT).as_posix()
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            entry.compress_type = ZIP_STORED if path.suffix == ".jpg" else ZIP_DEFLATED
            output.writestr(entry, path.read_bytes())
    stream.seek(0)
    with ZipFile(stream) as check:
        if damaged := check.testzip():
            raise ValueError("Damaged ZIP member: " + damaged)
    return stream.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist", help="Destination directory")
    opts = parser.parse_args()
    target = opts.out / f"APainty-{__version__}.zip"
    data = archive()
    checksum = hashlib.sha256(data).hexdigest()
    atomic(target, data)
    atomic(target.with_suffix(".zip.sha256"), f"{checksum}  {target.name}\n".encode("ascii"))
    print(f"{target} ({len(data):,} bytes)\nSHA-256 {checksum}")


if __name__ == "__main__":
    main()
