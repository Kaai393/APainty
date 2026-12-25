"""Bounded-memory feedback about a proposed edit, independent of project metadata."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from .color import premul
from .imaging import _publish, _save_image
from .model import Document
from .registry import command
from .render import render
from .syntax import Call, PaintError, require
from .tiles import EMPTY, Box
from .transform import rect


@command(
    "compare",
    "[to=CHECKPOINT rect=x,y,w,h threshold=.004 out=changes.png]",
    "to rect threshold out",
)
def compare(d: Document, c: Call) -> dict:
    """Measure visible changes against a pin or the saved state at the start of this request."""
    if d.baseline is None:
        raise PaintError("Missing baseline reader")
    before = d.baseline(c.get("to", ""))
    require(d.box == before.box, "Comparison requires matching canvas dimensions")
    area = rect(c.get("rect")).within(d.box) if "rect" in c.opts else d.box
    require(area, "Comparison area is outside the canvas")
    threshold = c.unit("threshold", 1 / 255)
    total = 0.0
    count = 0
    peak = 0.0
    bounds = EMPTY
    proof = Image.new("RGB", (area.w, area.h)) if "out" in c.opts else None
    for top in range(area.y, area.bottom, 128):
        band = Box(area.x, top, area.right, min(top + 128, area.bottom))
        delta = np.abs(premul(render(d, band)) - premul(render(before, band))).max(axis=-1)
        changed = delta > threshold
        bounds = bounds.union(Box.support(changed).shift(band.x, band.y))
        total += float(delta.sum(dtype="d"))
        count += int(changed.sum())
        peak = max(peak, float(delta.max()))
        if proof is not None:
            heat = np.sqrt(delta) * changed
            data = np.stack((heat, heat**2, 0.32 * heat), axis=-1)
            proof.paste(Image.fromarray(np.rint(data * 255).astype("u1")), (0, band.y - area.y))
    result = {
        "pixels": count,
        "fraction": count / (area.w * area.h),
        "max_delta": peak,
        "mean_delta": total / (area.w * area.h),
        "bounds": bounds.xywh() if bounds else None,
    }
    if proof is not None:
        path = Path(c.get("out"))
        require(path.suffix.lower() == ".png", "Change maps are PNG files")
        result.update(_publish(d, path, _save_image(proof.convert("RGBA"), "PNG", d.s.dpi, 100)))
    return result
