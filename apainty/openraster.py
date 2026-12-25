"""Interchange for isolated, PNG-backed OpenRaster stacks. Never extract archive members."""

from __future__ import annotations

import re
import zipfile
import zlib
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from PIL import Image

from .color import over
from .model import Document, Layer
from .psd import u8
from .render import render, source
from .syntax import Call, PaintError, dimensions, integer, known, number, require
from .tiles import Box

MIME = b"image/openraster"
OPS = {
    k: "svg:" + k
    for k in "multiply screen overlay darken lighten color-dodge color-burn hard-light soft-light difference color luminosity hue saturation".split()
}
OPS["normal"] = "svg:src-over"
FROM_OP = {v: k for k, v in OPS.items()}


def png(im: Image.Image) -> bytes:
    raw = BytesIO()
    im.save(raw, "PNG")
    return raw.getvalue()


def _write(d: Document, z: zipfile.ZipFile, root: ET.Element, layers: list[Layer]) -> None:
    # APainty stores bottom first. OpenRaster stores top first.
    clips: list[Layer] = []
    for base in reversed(layers):
        if base.clip:
            clips.append(base)
            continue
        require(
            base.blend in OPS,
            f"{base.name}: ORA does not support {base.blend}; use PSD instead",
            "format",
        )
        attrs = {
            "name": base.name,
            "opacity": str(base.opacity),
            "visibility": "visible" if base.visible else "hidden",
            "composite-op": OPS[base.blend],
        }
        masked = base.mask in d.planes
        if base.members is not None and not clips and not masked:
            group = ET.SubElement(root, "stack", attrs, isolation="isolate")
            _write(d, z, group, base.members)
            continue
        if clips or masked or base.height in d.planes:
            d.warn(
                "ORA renders masks, relief and visible clips into base pixels. Use PSD for separate masks and clips."
            )
        region = d.box if base.members is not None else d.planes[base.id].extent or Box(0, 0, 1, 1)
        image = source(d, base, region)
        for clip in reversed(clips):
            if clip.visible:
                image = over(image, source(d, clip, region), clip.opacity, clip.blend, lock=True)
        clips.clear()
        area = Box.support(image[..., 3] > 0) or Box(0, 0, 1, 1)
        filename = f"data/{base.id}.png"
        z.writestr(filename, png(Image.fromarray(u8(image[area.slices()]))))
        ET.SubElement(
            root, "layer", attrs, src=filename, x=str(region.x + area.x), y=str(region.y + area.y)
        )


def encode(d: Document) -> bytes:
    data = BytesIO()
    root = ET.Element(
        "image",
        version="0.0.6",
        w=str(d.box.w),
        h=str(d.box.h),
        xres=str(d.s.dpi),
        yres=str(d.s.dpi),
    )
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("mimetype", MIME)
        _write(d, archive, ET.SubElement(root, "stack"), d.s.layers)
        archive.writestr(
            "stack.xml",
            ET.tostring(root, encoding="utf-8", xml_declaration=True),
            compress_type=zipfile.ZIP_DEFLATED,
        )
        merged = Image.fromarray(u8(render(d)))
        archive.writestr("mergedimage.png", png(merged))
        merged.thumbnail((256, 256), Image.Resampling.LANCZOS)
        archive.writestr("Thumbnails/thumbnail.png", png(merged))
    return data.getvalue()


def _member(z: zipfile.ZipFile, name: str, limit: int) -> bytes:
    info = z.getinfo(name)
    require(
        info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) and not info.flag_bits & 1,
        "Unsupported archive member",
        "format",
    )
    require(info.file_size <= limit, "OpenRaster member exceeds size budget", "limit")
    with z.open(info) as file:
        data = file.read(limit + 1)
    require(len(data) == info.file_size, "Truncated OpenRaster member", "format")
    return data


def _layer_name(raw: str) -> str:
    name = re.sub("[,=\\x00-\\x1f]", " ", raw).strip()[:100].strip()
    if not name:
        return "Paint"
    return "Paint " + name if re.fullmatch("L?\\d+", name) else name


def load(d: Document, c: Call, path: Path) -> dict:
    c.check(["name", "x", "y", "opacity"], 1, 1)
    require(path.stat().st_size <= 512 * 1024 * 1024, "ORA files must be under 512 MiB", "limit")
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            require(
                1 <= len(names) <= 1024 and len(set(names)) == len(names),
                "Invalid archive index",
                "format",
            )
            require(
                names[0] == "mimetype" and _member(z, "mimetype", 32) == MIME,
                "Not an OpenRaster file",
                "format",
            )
            root = fromstring(_member(z, "stack.xml", 1_048_576), forbid_dtd=True)
            require(
                root.tag == "image" and len(root) == 1 and root[0].tag == "stack",
                "Expected a root stack",
                "format",
            )
            w, h = dimensions(integer(root.get("w")), integer(root.get("h")))
            x, y = c.i("x", 0), c.i("y", 0)
            viewport = Box(x, y, x + w, y + h).within(d.box)
            require(viewport, "Imported canvas outside project")
            group = d.add(
                c.get("name", _layer_name(path.stem)), group=True, opacity=c.unit("opacity")
            )
            count = 0
            samples = 0

            def visit(node: ET.Element, parent: Layer, level: int) -> None:
                nonlocal count, samples
                require(level <= 15, "ORA stack too deep", "limit")
                for elem in reversed(node):
                    count += 1
                    require(count <= 500, "Too many layers", "limit")
                    require(
                        elem.tag in ("stack", "layer"),
                        "Only PNG layers and isolated stacks can be imported",
                        "format",
                    )
                    name = _layer_name(elem.get("name", "Paint"))
                    op = known(elem.get("composite-op", "svg:src-over"), FROM_OP, "ORA blend")
                    visible = (
                        known(
                            elem.get("visibility", "visible"), ("visible", "hidden"), "visibility"
                        )
                        == "visible"
                    )
                    layer = d.add(
                        name,
                        group=elem.tag == "stack",
                        into=parent.id,
                        blend=FROM_OP[op],
                        visible=visible,
                        opacity=number(elem.get("opacity", "1"), "opacity", 0, 1),
                    )
                    if elem.tag == "stack":
                        require(
                            elem.get("isolation", "isolate") == "isolate",
                            "Convert pass-through groups to isolated before importing",
                            "format",
                        )
                        visit(elem, layer, level + 1)
                        continue
                    member = elem.get("src", "")
                    require(
                        member.startswith("data/")
                        and member.lower().endswith(".png")
                        and ".." not in member.split("/"),
                        "Expected data/*.png",
                        "format",
                    )
                    payload = _member(z, member, 64 * 1024 * 1024)
                    with Image.open(BytesIO(payload), formats=["PNG"]) as image:
                        width, height = dimensions(*image.size)
                        samples += width * height
                        require(samples <= 128_000_000, "Too many decoded ORA pixels", "limit")
                        left = x + integer(elem.get("x", "0"))
                        top = y + integer(elem.get("y", "0"))
                        region = Box(left, top, left + width, top + height)
                        part = viewport.within(region)
                        if part:
                            data = np.asarray(image.convert("RGBA"), dtype="f") / 255
                            d.planes[layer.id].put(data[part.slices(region)], part)

            visit(root[0], group, 1)
            require(count, "Empty OpenRaster stack", "format")
    except (
        KeyError,
        ValueError,
        ET.ParseError,
        DefusedXmlException,
        zipfile.BadZipFile,
        OSError,
        zlib.error,
        Image.DecompressionBombError,
    ) as exc:
        raise PaintError("Invalid or unsupported OpenRaster archive", "format") from exc
    d.s.active = group.id
    d.damage = viewport
    return {"group": group.id, "count": count, "source_size": [w, h]}
