"""Immutable content, one replaceable head. No Python objects are deserialized from disk."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import zlib
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from filelock import FileLock, Timeout

from .model import Document
from .syntax import PaintError, require

FORMAT = 1
MANIFEST_LIMIT = 32 * 1024 * 1024


def canonical(data: dict) -> bytes:
    return json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def stage(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pending-", delete=False) as f:
        try:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            Path(f.name).unlink(missing_ok=True)
            raise
        return Path(f.name)


def atomic(path: Path, content: bytes) -> None:
    pending = stage(path, content)
    try:
        pending.replace(path)
        if hasattr(os, "O_DIRECTORY"):
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        pending.unlink(missing_ok=True)


class Store:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.head_path = self.root / "HEAD.json"
        self.head: dict = {}
        self.pending: dict[Path, Path] = {}
        self.outputs: set[Path] = set()
        self.dry = False
        self.trial = False

    @property
    def revision(self) -> int:
        return self.head["revision"]

    @property
    def current(self) -> str | None:
        return self.head["log"][self.head["cursor"]]["id"] if self.head["log"] else None

    def baseline(self, name: str) -> Document:
        if not name:
            return self.document()
        require(name in self.head["pins"], f"No checkpoint named {name}; inspect history")
        return self.document(self.head["pins"][name])

    @contextmanager
    def transaction(self, *, expect: int | None, dry: bool, trial: bool = False):
        self.dry = dry
        self.trial = trial
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            with FileLock(str(self.root / "write.lock"), timeout=10):
                self._read_head()
                if expect is not None and expect != self.revision:
                    raise PaintError(
                        f"Revision changed: expected {expect}, found {self.revision}. Read info and replan.",
                        "conflict",
                        revision=self.revision,
                    )
                before = canonical(self.head)
                yield
                if dry:
                    return
                if not trial and before != canonical(self.head):
                    self.head["revision"] += 1
                    encoded = canonical(self.head)
                    require(
                        len(encoded) <= MANIFEST_LIMIT, "History full; prune old revisions", "limit"
                    )
                    atomic(self.head_path, encoded)
                for output, temp in self.pending.items():
                    try:
                        temp.replace(output)
                    except OSError as exc:
                        raise PaintError(
                            f"Output publication failed at {output}: {exc}",
                            "publish_failed",
                            committed=not trial,
                            revision=self.revision,
                        ) from exc
        except Timeout:
            raise PaintError("Project busy; retry after current pass", "busy") from None
        finally:
            for path in self.pending.values():
                path.unlink(missing_ok=True)
            self.pending.clear()
            self.outputs.clear()

    def _read_head(self) -> None:
        if not self.head_path.exists():
            self.head = {"format": FORMAT, "revision": 0, "log": [], "cursor": -1, "pins": {}}
            return
        require(
            self.head_path.stat().st_size <= MANIFEST_LIMIT, "Oversized project header", "corrupt"
        )
        try:
            head = json.loads(self.head_path.read_bytes())
            require(
                head["format"] == FORMAT,
                "Unsupported project format; check migration notes",
                "version",
            )
            require(
                0 <= head["cursor"] < len(head["log"])
                and isinstance(head["revision"], int)
                and isinstance(head["pins"], dict),
                "Invalid history",
                "corrupt",
            )
            for entry in head["log"]:
                self._path(entry["id"])
            for key in head["pins"].values():
                self._path(key)
            self.head = head
        except (TypeError, ValueError, KeyError, IndexError, RecursionError) as exc:
            raise PaintError("Malformed project head; restore a backup", "corrupt") from exc

    def _path(self, key: str) -> Path:
        require(re.fullmatch("[a-f0-9]{64}", key), "Invalid content address", "corrupt")
        return self.root / "objects" / key[:2] / key[2:]

    def store(self, data: bytes) -> str:
        key = digest(data)
        if not (self.dry or self.trial):
            path = self._path(key)
            if not path.is_file():
                atomic(path, zlib.compress(data, 3))
        return key

    def read(self, key: str, size: int = 0) -> bytes:
        path = self._path(key)
        limit = size or MANIFEST_LIMIT
        try:
            require(path.stat().st_size <= limit + 65536, "Oversized object", "corrupt")
            stream = zlib.decompressobj()
            raw = stream.decompress(path.read_bytes(), limit + 1)
            require(
                stream.eof
                and not stream.unused_data
                and len(raw) <= limit
                and (not size or len(raw) == size)
                and digest(raw) == key,
                f"Damaged object {key[:12]}",
                "corrupt",
            )
            return raw
        except (FileNotFoundError, zlib.error) as exc:
            raise PaintError(f"Cannot read project object {key[:12]}", "corrupt") from exc

    def document(self, key: str | None = None) -> Document:
        address = key or self.current
        if not address:
            raise PaintError(
                "No project here. Start with new 1024x768 or set -p DIR.", "no_project"
            )
        try:
            return Document.decode(json.loads(self.read(address)), self.read)
        except (TypeError, AttributeError, KeyError, ValueError, IndexError, RecursionError) as exc:
            raise PaintError("Invalid document manifest", "corrupt") from exc

    def push(self, key: str, label: str) -> None:
        if self.current == key:
            return
        log = self.head["log"]
        del log[self.head["cursor"] + 1 :]
        log.append(
            {
                "id": key,
                "label": label[:160],
                "time": datetime.now(UTC).isoformat(timespec="seconds"),
            }
        )
        self.head["cursor"] = len(log) - 1

    def commit(self, d: Document, label: str) -> None:
        data = canonical(d.encode(self.store))
        require(len(data) <= MANIFEST_LIMIT, "Project manifest too large", "limit")
        self.push(self.store(data), label)

    def publish(self, path: Path, data: bytes) -> None:
        path = path.resolve()
        require(
            not path.is_relative_to(self.root / "objects")
            and path not in (self.head_path, self.root / "write.lock"),
            "Reserved project file",
        )
        require(not path.is_dir(), "Output is a directory")
        require(path not in self.outputs, f"Duplicate output {path}; use distinct names")
        self.outputs.add(path)
        if not self.dry:
            self.pending[path] = stage(path, data)

    def verify(self) -> dict:
        roots = {x["id"] for x in self.head["log"]} | set(self.head["pins"].values())
        lengths: dict[str, int] = {}
        for key in roots:
            d = self.document(key)
            for plane in d.planes.values():
                for addr, length in plane.references():
                    if addr not in lengths:
                        self.read(addr, length)
                        lengths[addr] = length
                    require(lengths[addr] == length, "Tile size mismatch", "corrupt")
        seen = roots | set(lengths)
        return {
            "snapshots": len(roots),
            "tiles": len(seen - roots),
            "reachable_bytes": sum(self._path(k).stat().st_size for k in seen),
        }

    def collect(self) -> int:
        """Only called after a successful transaction, with a fresh lock and head."""
        count = 0
        with self.transaction(expect=None, dry=False):
            live = {x["id"] for x in self.head["log"]} | set(self.head["pins"].values())
            for key in tuple(live):
                for p in json.loads(self.read(key))["planes"].values():
                    live.update(p["tiles"].values())
            for path in (self.root / "objects").glob("??/*"):
                addr = path.parent.name + path.name
                if (
                    re.fullmatch("[a-f0-9]{64}", addr)
                    and addr not in live
                    and not path.parent.is_symlink()
                ):
                    path.unlink()
                    count += 1
        return count
