"""Headless image regression tool. Run from the repository root as python -m tools.examples."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from apainty import Project, __version__
from apainty.store import atomic
from apainty.syntax import PaintError, parse

ROOT = Path(__file__).resolve().parents[1] / "examples"
MANIFEST = ROOT / "manifest.json"


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def status(item: dict) -> str:
    script = ROOT / (item["id"] + ".apt")
    jpg = script.with_suffix(".jpg")
    if not script.exists() or not jpg.exists():
        return "missing"
    if item.get("engine", "").split(".")[0] != __version__.split(".")[0]:
        return "previous major"
    if fingerprint(script) != item.get("script_sha256"):
        return "script changed"
    if fingerprint(jpg) != item.get("jpeg_sha256"):
        return "image changed"
    with Image.open(jpg) as im:
        if im.format != "JPEG" or list(im.size) != item["size"]:
            return "unexpected format or size"
        im.verify()
    return "current"


def paint(item: dict, check_only: bool) -> None:
    script = ROOT / (item["id"] + ".apt")
    preview = script.with_suffix(".jpg")
    calls = parse(script.read_text(encoding="utf-8"))
    if calls[0].op != "new" or any(c.op in ("import", "view", "export", "compare") for c in calls):
        raise ValueError("Study must be self-contained and start with new")
    with TemporaryDirectory() as tmp:
        target = Path(tmp) / "render.jpg"
        calls.extend(parse(f'export "{target.as_posix()}" quality=96'))
        try:
            reply = Project(Path(tmp) / "canvas").run_calls(calls, trial=True)
        except PaintError as exc:
            raise SystemExit(f"{script.name}: {exc.as_dict()}") from exc
        if reply["results"][-1]["size"] != item["size"]:
            raise ValueError("Wrong study dimensions")
        for row in reply["results"]:
            if row.get("warnings"):
                print(script.name, row["line"], row["warnings"])
        if check_only:
            with Image.open(preview) as before, Image.open(target) as after:
                difference = np.abs(np.asarray(before, dtype="f") - np.asarray(after, dtype="f"))
            if difference.mean() > 1.25 or np.mean(difference > 24) > 0.004:
                raise SystemExit(
                    f"{script.name}: visual regression ({difference.mean():.3f} mean byte error)"
                )
        else:
            atomic(preview, target.read_bytes())
            item.update(
                engine=__version__,
                script_sha256=fingerprint(script),
                jpeg_sha256=fingerprint(preview),
            )
        print(f"{item['id']}: {len(calls) - 1} commands, {target.stat().st_size:,} bytes")


def main() -> int:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    entries = {row["id"]: row for row in data["studies"]}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "render", "check", "verify"))
    parser.add_argument("ids", nargs="*")
    args = parser.parse_args()
    if set(args.ids) - entries.keys():
        parser.error("Choose from " + ", ".join(entries))
    ok = True
    for key in args.ids or entries:
        item = entries[key]
        if args.action == "render":
            paint(item, False)
            atomic(MANIFEST, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode())
        result = status(item)
        print(key, result, flush=True)
        if result != "current":
            ok = False
        elif args.action == "verify":
            paint(item, True)
    return int(not ok and args.action != "status")


if __name__ == "__main__":
    raise SystemExit(main())
