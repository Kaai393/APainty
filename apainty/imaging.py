"""File adapters and observation proofs. No preview overlay ever enters paint planes."""

from __future__ import annotations

import io
import math
import struct
import zlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError

from . import openraster, psd
from .color import luma, over
from .model import Document
from .registry import command
from .render import render, sample
from .syntax import Call, PaintError, dimensions, integer, known, require, size
from .tiles import Box
from .transform import rect


def _png16(pixels: np.ndarray, dpi: int) -> bytes:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload))
        )

    h, w, _ = pixels.shape
    ppm = round(dpi / 0.0254)
    raw = np.rint(np.clip(pixels, 0, 1) * 65535).astype(">u2")
    enc = zlib.compressobj(6)
    content = b"".join(enc.compress(b"\0" + row.tobytes()) for row in raw) + enc.flush()
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 16, 6, 0, 0, 0))
        + chunk(b"sRGB", b"\x00")
        + chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1))
        + chunk(b"IDAT", content)
        + chunk(b"IEND", b"")
    )


def _region(d: Document, c: Call) -> Box:
    box = rect(c.get("rect")).within(d.box) if "rect" in c.opts else d.box
    require(box, "Crop does not intersect canvas")
    return box


def _flatten(d: Document, c: Call, box: Box, matte: str | None = None) -> np.ndarray:
    if c.b("mask"):
        layer = d.layer(c.opts.get("layer"))
        require(layer.mask in d.planes, "No mask on this layer")
        mask = d.planes[layer.mask].read(box)
        image = np.stack((mask, mask, mask, np.ones_like(mask)), axis=-1)
    elif "layer" in c.opts:
        image = sample(d, c.get("layer"), box)
    else:
        only = d.ids(c.get("layers")) if "layers" in c.opts else None
        hide = d.ids(c.get("hide")) if "hide" in c.opts else None
        image = render(d, box, only=only, hide=hide)
    bg = c.opts.get("bg", matte)
    if bg and bg != "none":
        if bg == "checker":
            x, y = box.grid()
            val = 0.8 + ((x // 12 + y // 12) % 2) * 0.13
            background = np.stack([val, val, val, np.ones_like(val)], axis=-1)
        else:
            background = np.broadcast_to(d.color(bg), image.shape)
        image = over(background, image)
    return image


def _save_image(img: Image.Image, kind: str, dpi: int, quality: int) -> bytes:
    stream = io.BytesIO()
    if kind == "JPEG":
        bg = Image.new("RGB", img.size, "white")
        bg.paste(img, mask=img.getchannel("A"))
        img = bg
    img.save(stream, format=kind, dpi=(dpi, dpi), quality=quality, subsampling=0)
    return stream.getvalue()


def _publish(d: Document, path: Path, data: bytes) -> dict:
    if d.publish is None:
        raise PaintError("Missing output sink")
    d.publish(path, data)
    return {"path": str(path), "bytes": len(data)}


@command(
    "export",
    "FILE.png|jpg|webp|psd|ora [rect= scale= quality=94 depth=8|16 bg=]",
    "rect scale quality depth bg layers hide layer mask",
    (1, 1),
)
def export(d: Document, c: Call) -> dict:
    """Write a flattened image, 16-bit RGBA PNG or layered PSD/ORA. No proof annotations."""
    path = Path(c.args[0])
    codecs = {
        ".png": "PNG",
        ".jpg": "JPEG",
        ".jpeg": "JPEG",
        ".webp": "WEBP",
        ".psd": "PSD",
        ".ora": "ORA",
    }
    kind = codecs[known(path.suffix.lower(), codecs, "export extension")]
    if kind == "ORA":
        c.check((), 1, 1)
        return _publish(d, path, openraster.encode(d))
    if kind == "PSD":
        c.check((), 1, 1)
        return _publish(d, path, psd.encode(d))
    box = _region(d, c)
    pixels = _flatten(d, c, box, d.s.bg if kind == "JPEG" else None)
    scale = c.n("scale", 1, 0.001, 256)
    width, height = dimensions(round(box.w * scale), round(box.h * scale))
    if c.one("depth", "8 16", "8") == "16":
        require(kind == "PNG" and scale == 1, "depth=16 requires native-scale PNG")
        data = _png16(pixels, d.s.dpi)
    else:
        img = Image.fromarray(psd.u8(pixels))
        if scale != 1:
            img = img.resize((width, height), Image.Resampling.LANCZOS)
        data = _save_image(img, kind, d.s.dpi, c.i("quality", 94, 1, 100))
    return {**_publish(d, path, data), "size": [width, height]}


@command(
    "import", "FILE [name= x=0 y=0 scale=1 fit=0 ref=0]", "name x y scale fit ref opacity", (1, 1)
)
def load(d: Document, c: Call) -> dict:
    """Import PNG, JPEG, TIFF or WebP into a layer; OpenRaster imports as a group."""
    path = Path(c.args[0])
    if path.suffix.lower() == ".ora":
        return openraster.load(d, c, path)
    try:
        with Image.open(path, formats=["PNG", "JPEG", "WEBP", "TIFF"]) as img:
            dimensions(*img.size)
            pic = ImageOps.exif_transpose(img).convert("RGBA")
    except (UnidentifiedImageError, Image.DecompressionBombError, ValueError, SyntaxError) as exc:
        raise PaintError(f"Unsupported or damaged image: {path}", "image") from exc
    fit = c.b("fit")
    scale = c.n("scale", 1, 0.0001, 1024)
    if fit:
        scale *= min(d.box.w / pic.width, d.box.h / pic.height)
    w, h = dimensions(round(pic.width * scale), round(pic.height * scale))
    if scale != 1:
        pic = pic.resize((w, h), Image.Resampling.LANCZOS)
    x = c.i("x", (d.box.w - w) // 2 if fit else 0)
    y = c.i("y", (d.box.h - h) // 2 if fit else 0)
    box = Box(x, y, x + w, y + h)
    d.damage = box.within(d.box)
    require(d.damage, "Image completely outside canvas")
    layer = d.add(c.get("name", path.stem or "Imported"), opacity=c.unit("opacity"))
    d.planes[layer.id].put(np.asarray(pic, dtype="f") / 255, box)
    if c.b("ref"):
        d.s.reference = layer.id
    return {"name": layer.name}


def _grid(
    proof: Image.Image, d: Document, c: Call, box: Box, origin: int, sx: float, sy: float
) -> None:
    overlay = Image.new("RGBA", proof.size)
    pen = ImageDraw.Draw(overlay)
    value = c.get("grid", "auto" if origin else "0")
    if value == "auto":
        step = next((k * 10**n for n in range(6) for k in (1, 2, 5) if k * 10**n * sx >= 58), 10000)
    else:
        step = integer(value, "grid", 0, 16384)
    if step:
        for x in range(math.ceil(box.x / step) * step, box.right, step):
            xx = origin + round((x - box.x) * sx)
            pen.line(
                (xx, origin, xx, proof.height),
                fill=(60, 105, 160, 100 if x % (step * 5) == 0 else 60),
            )
            if origin:
                pen.text((xx + 1, 5), str(x), fill="white")
        for y in range(math.ceil(box.y / step) * step, box.bottom, step):
            yy = origin + round((y - box.y) * sy)
            pen.line(
                (origin, yy, proof.width, yy),
                fill=(60, 105, 160, 100 if y % (step * 5) == 0 else 60),
            )
            if origin:
                pen.text((1, yy + 1), str(y), fill="white")
    guide = d.s.guide
    if c.b("guide") and guide["type"] != "off":
        length = math.hypot(box.w, box.h) * 2

        def project(x, y):
            return origin + (x - box.x) * sx, origin + (y - box.y) * sy

        def line(x, y, a):
            u, v = length * math.cos(a), length * math.sin(a)
            pen.line((project(x - u, y - v), project(x + u, y + v)), fill=(255, 121, 54, 155))

        if guide["type"] == "persp":
            for x, y in guide["vp"]:
                for angle in np.linspace(0, math.pi, guide["rays"], endpoint=False):
                    line(x, y, angle)
        else:
            spacing = guide["size"]
            for angle in [30, 90, 150] if guide["type"] == "iso" else [0, 90]:
                a = math.radians(angle + guide["angle"])
                u, v = -math.sin(a), math.cos(a)
                start = (box.center[0] * u + box.center[1] * v) % spacing
                for i in range(-int(length / spacing) - 1, int(length / spacing) + 2):
                    delta = i * spacing - start
                    line(box.center[0] + delta * u, box.center[1] + delta * v, a)
    proof.alpha_composite(overlay)


@command(
    "view",
    "[out=proof.png] [rect=x,y,w,h | at=x,y size=640x480] [zoom= max=900 grid=auto rulers=1]",
    "out at rect zoom max size grid rulers guide selection bg mask layer layers hide grayscale flip",
)
def view(d: Document, c: Call) -> dict:
    """Write a zoomable PNG and return its exact canvas-to-proof coordinate transform."""
    require(not ("rect" in c.opts and "at" in c.opts), "Use rect= or at=, not both")
    require("size" not in c.opts or "at" in c.opts, "size=WxH requires at=x,y")
    path = Path(c.get("out", d.output_dir / "view.png"))
    require(path.suffix.lower() == ".png", "view writes .png; use export for other formats")
    box = _region(d, c)
    limit = c.i("max", 900, 1, 8192)
    if "at" in c.opts:
        zoom = c.n("zoom", 4, 0.01, 256)
        x, y = c.point("at")
        require(0 <= x < box.w and 0 <= y < box.h, "Centre outside canvas")
        pw, ph = size(c.get("size", "640x480"))
        w, h = min(box.w, max(1, round(pw / zoom))), min(box.h, max(1, round(ph / zoom)))
        left, top = (
            min(box.w - w, max(0, round(x - w / 2))),
            min(box.h - h, max(0, round(y - h / 2))),
        )
        box = Box(left, top, left + w, top + h)
    else:
        zoom = c.n("zoom", min(1, limit / max(box.w, box.h)), 0.001, 256)
    w, h = dimensions(max(1, round(box.w * zoom)), max(1, round(box.h * zoom)))
    pixels = _flatten(d, c, box, "checker")
    if c.b("grayscale"):
        pixels[..., :3] = luma(pixels)[..., None]
    if c.b("selection") and "sel" in d.planes:
        selected = d.planes["sel"].read(box)
        pixels[..., :3] *= 0.45 + 0.55 * selected[..., None]
        pixels[..., 2] += 0.18 * (1 - selected)
    img = Image.fromarray(psd.u8(pixels)).resize(
        (w, h), Image.Resampling.NEAREST if zoom >= 3 else Image.Resampling.LANCZOS
    )
    origin = 32 if c.b("rulers") else 0
    proof = Image.new("RGBA", (w + origin, h + origin), "#1f2531")
    proof.paste(img, (origin, origin))
    sx, sy = w / box.w, h / box.h
    _grid(proof, d, c, box, origin, sx, sy)
    ox, oy = origin - box.x * sx, origin - box.y * sy
    if c.b("flip"):
        proof = ImageOps.mirror(proof)
        sx, ox = -sx, proof.width - ox
    data = _save_image(proof, "PNG", d.s.dpi, 100)
    return {
        **_publish(d, path, data),
        "rect": box.xywh(),
        "size": list(proof.size),
        "mapping": {
            "rule": "proof = canvas * scale + offset",
            "scale": [sx, sy],
            "offset": [ox, oy],
        },
    }
