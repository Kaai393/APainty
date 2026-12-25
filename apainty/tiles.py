"""Sparse copy-on-write planes. Float32 at the math boundary, little-endian u16 at rest."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from typing import NamedTuple

import numpy as np

from .syntax import require

TILE = 128
U16 = np.dtype("<u2")
Load = Callable[[str, int], bytes]
Save = Callable[[bytes], str]


class Box(NamedTuple):
    """Half-open canvas coordinates. Empty boxes are false."""

    x: int
    y: int
    right: int
    bottom: int

    def __bool__(self) -> bool:
        return self.right > self.x and self.bottom > self.y

    @property
    def w(self) -> int:
        return max(0, self.right - self.x)

    @property
    def h(self) -> int:
        return max(0, self.bottom - self.y)

    @property
    def shape(self) -> tuple[int, int]:
        return self.h, self.w

    @property
    def center(self) -> tuple[float, float]:
        return (self.x + self.right) * 0.5, (self.y + self.bottom) * 0.5

    def xywh(self) -> list[int]:
        return [self.x, self.y, self.w, self.h]

    def shift(self, dx: int, dy: int) -> Box:
        return Box(self.x + dx, self.y + dy, self.right + dx, self.bottom + dy)

    def pad(self, r: int) -> Box:
        return Box(self.x - r, self.y - r, self.right + r, self.bottom + r)

    def within(self, other: Box) -> Box:
        return Box(
            max(self.x, other.x),
            max(self.y, other.y),
            min(self.right, other.right),
            min(self.bottom, other.bottom),
        )

    def union(self, other: Box) -> Box:
        if not other:
            return self
        if not self:
            return other
        return Box(
            min(self.x, other.x),
            min(self.y, other.y),
            max(self.right, other.right),
            max(self.bottom, other.bottom),
        )

    def slices(self, parent: Box | None = None) -> tuple[slice, slice]:
        p = parent or EMPTY
        return slice(self.y - p.y, self.bottom - p.y), slice(self.x - p.x, self.right - p.x)

    def grid(self) -> tuple[np.ndarray, np.ndarray]:
        """Broadcastable pixel centres, not corners."""
        x = np.arange(self.x, self.right, dtype="f") + 0.5
        y = np.arange(self.y, self.bottom, dtype="f") + 0.5
        return x[None, :], y[:, None]

    @classmethod
    def around(cls, points: np.ndarray, margin: float = 1) -> Box:
        x, y = np.min(points[:, :2], axis=0)
        r, b = np.max(points[:, :2], axis=0)
        return cls(
            math.floor(x - margin),
            math.floor(y - margin),
            math.ceil(r + margin),
            math.ceil(b + margin),
        )

    @classmethod
    def support(cls, mask: np.ndarray) -> Box:
        xx = np.flatnonzero(mask.any(axis=0))
        if not len(xx):
            return EMPTY
        yy = np.flatnonzero(mask.any(axis=1))
        return cls(int(xx[0]), int(yy[0]), int(xx[-1]) + 1, int(yy[-1]) + 1)


EMPTY = Box(0, 0, 0, 0)


class Plane:
    def __init__(
        self,
        bounds: Box,
        channels: int = 1,
        load: Load | None = None,
        refs: dict[str, str] | None = None,
    ):
        self.bounds = bounds
        self.channels = channels
        self._load = load
        self._refs: dict[tuple[int, int], str | np.ndarray] = {}
        self._cache: dict[tuple[int, int], np.ndarray] = {}
        for key, address in (refs or {}).items():
            x, y = map(int, key.split(","))
            require(
                0 <= x < bounds.w and 0 <= y < bounds.h and not (x % TILE or y % TILE),
                "Invalid tile coordinates",
                "corrupt",
            )
            self._refs[x, y] = address

    def clone(self) -> Plane:
        p = Plane(self.bounds, self.channels, self._load)
        p._refs = self._refs.copy()
        return p

    @property
    def extent(self) -> Box:
        if not self._refs:
            return EMPTY
        xs, ys = zip(*self._refs, strict=True)
        return Box(min(xs), min(ys), max(xs) + TILE, max(ys) + TILE).within(self.bounds)

    def _shape(self, box: Box) -> tuple[int, ...]:
        return (*box.shape, self.channels) if self.channels > 1 else box.shape

    def _tiles(self, box: Box) -> Iterator[tuple[tuple[int, int], Box, Box]]:
        clip = self.bounds.within(box)
        if not clip:
            return
        for y in range(clip.y // TILE * TILE, clip.bottom, TILE):
            for x in range(clip.x // TILE * TILE, clip.right, TILE):
                tile = Box(x, y, min(x + TILE, self.bounds.w), min(y + TILE, self.bounds.h))
                yield (x, y), tile, tile.within(clip)

    def _resolve(self, key: tuple[int, int], tile: Box) -> np.ndarray | None:
        entry = self._refs.get(key)
        if isinstance(entry, str):
            # Reading a tile must not turn a reference into a dirty tile. Bound
            # the decoded window even when panning across a huge paint layer.
            if key not in self._cache:
                assert self._load is not None
                raw = self._load(entry, tile.w * tile.h * self.channels * 2)
                if len(self._cache) >= 64:
                    self._cache.pop(next(iter(self._cache)))
                self._cache[key] = np.frombuffer(raw, U16).reshape(self._shape(tile))
            return self._cache[key]
        return entry

    def read(self, box: Box | None = None) -> np.ndarray:
        region = self.bounds if box is None else box
        out = np.zeros(self._shape(region), "f")
        for key, tile, part in self._tiles(region):
            entry = self._resolve(key, tile)
            if entry is not None:
                out[part.slices(region)] = entry[part.slices(tile)]
        out *= 1 / 65535
        return out

    def put(self, data: np.ndarray, box: Box | None = None) -> None:
        region = self.bounds if box is None else box
        data = np.broadcast_to(data, self._shape(region))
        require(np.isfinite(data).all(), "Non-finite pixel value; operation cancelled", "numeric")
        for key, tile, part in self._tiles(region):
            patch = data[part.slices(region)]
            if tile != part:
                prior = self._resolve(key, tile)
                updated = np.zeros(self._shape(tile), U16) if prior is None else prior.copy()
                updated[part.slices(tile)] = np.rint(np.clip(patch, 0, 1) * 65535)
            else:
                updated = np.rint(np.clip(patch, 0, 1) * 65535).astype(U16)
            if updated.any():
                updated.flags.writeable = False
                self._refs[key] = updated
            else:
                self._refs.pop(key, None)

    def references(self) -> Iterator[tuple[str, int]]:
        """Addresses and expected byte counts of persisted tiles, without decoding them."""
        for (x, y), value in self._refs.items():
            if isinstance(value, str):
                w, h = min(TILE, self.bounds.w - x), min(TILE, self.bounds.h - y)
                yield value, w * h * self.channels * U16.itemsize

    def save(self, store: Save) -> dict:
        refs = {
            f"{x},{y}": v if isinstance(v, str) else store(v.tobytes())
            for (x, y), v in self._refs.items()
        }
        return {"channels": self.channels, "tiles": refs}
