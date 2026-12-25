"""PSD v1 writer: RGB/8, ZIP layer channels, raw merged proof. See Adobe File Formats, ch. 2."""

from __future__ import annotations

import struct
import zlib
from io import BytesIO

import numpy as np

from .color import BLENDS, over
from .model import Document, Layer
from .render import render, source
from .syntax import require
from .tiles import EMPTY, Box

KEYS = dict(
    zip(
        BLENDS,
        (
            "norm",
            "dark",
            "mul ",
            "idiv",
            "lbrn",
            "dkCl",
            "lite",
            "scrn",
            "div ",
            "lddg",
            "lgCl",
            "over",
            "sLit",
            "hLit",
            "vLit",
            "lLit",
            "pLit",
            "hMix",
            "diff",
            "smud",
            "fsub",
            "fdiv",
            "hue ",
            "sat ",
            "colr",
            "lum ",
        ),
        strict=True,
    )
)


def pack(fmt: str, *values) -> bytes:
    return struct.pack(">" + fmt, *values)


def block(payload: bytes) -> bytes:
    return pack("I", len(payload)) + payload


def tag(key: bytes, data: bytes) -> bytes:
    return b"8BIM" + key + block(data) + b"\0" * (len(data) % 2)


def coords(box: Box) -> bytes:
    return pack("4i", box.y, box.x, box.bottom, box.right)


def u8(data: np.ndarray) -> np.ndarray:
    return np.rint(np.clip(data, 0, 1) * 255).astype("u1")


def _record(d: Document, node: Layer, divider: int, pixels: BytesIO) -> bytes:
    key = KEYS[node.blend].encode("ascii")
    closing = divider == 3
    name = "</Layer group>" if closing else node.name
    mask = b""
    channels: dict[int, np.ndarray | None] = {}
    area = EMPTY
    if not divider:
        # Crop private layer data, never its independently editable mask.
        area = d.planes[node.id].extent
        if area:
            src = source(d, node, area, masked=False)
            bounds = Box.support(src[..., 3] > 0).shift(area.x, area.y)
            if bounds:
                small = u8(src[bounds.slices(area)])
                area = bounds
                for ch in (-1, 0, 1, 2):
                    channels[ch] = small[..., ch]
        if not channels:
            area = Box(0, 0, 1, 1)
            channels = {ch: np.zeros((1, 1), "u1") for ch in (-1, 0, 1, 2)}
    else:
        channels = {ch: None for ch in (-1, 0, 1, 2)}
    if not closing and node.mask in d.planes:
        mask = coords(d.box) + pack("BBH", 0, 0 if node.mask_on else 2, 0)
        channels[-2] = u8(d.planes[node.mask].read())
    header = coords(area) + pack("H", len(channels))
    for ch, data in channels.items():
        payload = b"\0\0" if data is None else pack("H", 2) + zlib.compress(data.tobytes(), 5)
        header += pack("hI", ch, len(payload))
        pixels.write(payload)
    flags = (
        (0 if node.visible or closing else 2) | int(node.lock == "alpha") | (24 if divider else 0)
    )
    header += (
        b"8BIM"
        + (b"norm" if closing else key)
        + pack(
            "4B",
            255 if closing else round(node.opacity * 255),
            int(node.clip and not closing),
            flags,
            0,
        )
    )
    legacy = name.encode("mac_roman", errors="replace")[:255]
    legacy = bytes([len(legacy)]) + legacy
    legacy += b"\0" * (-len(legacy) % 4)
    unicode = name.encode("utf-16-be")
    extra = block(mask) + block(b"") + legacy + tag(b"luni", pack("I", len(unicode) // 2) + unicode)
    if not closing:
        extra += tag(b"lyid", pack("I", int(node.id[1:])))
    if divider:
        extra += tag(b"lsct", pack("I", divider) + (b"" if closing else b"8BIM" + key))
    return header + block(extra)


def _order(stack: list[Layer]):
    for layer in stack:
        if layer.members is None:
            yield layer, 0
        else:
            yield layer, 3
            yield from _order(layer.members)
            yield layer, 1


def encode(d: Document) -> bytes:
    pixels = BytesIO()
    records = []
    for layer, divider in _order(d.s.layers):
        records.append(_record(d, layer, divider, pixels))
        require(
            pixels.tell() < 1_500_000_000,
            "PSD too large; merge or hide and delete unused layers",
            "limit",
        )
    layer_data = pack("h", len(records)) + b"".join(records) + pixels.getvalue()
    layer_data += b"\0" * (len(layer_data) % 2)
    dpi = d.s.dpi << 16
    resolution = b"8BIM" + pack("H", 1005) + b"\0\0" + block(pack("IHHIHH", dpi, 1, 1, dpi, 1, 1))
    header = b"8BPS" + pack("H6xHIIHH", 1, 3, d.box.h, d.box.w, 8, 3)
    result = BytesIO()
    result.write(header + block(b"") + block(resolution))
    result.write(block(block(layer_data) + block(b"")))
    result.write(pack("H", 0))
    # Embed our composite for readers that do not implement every blend mode.
    matte = over(d.color("white")[None, None, :], d.color(d.s.bg))[0, 0]
    composite = u8(over(np.broadcast_to(matte, (*d.box.shape, 4)), render(d)))
    for channel in range(3):
        result.write(composite[..., channel].tobytes())
    return result.getvalue()
