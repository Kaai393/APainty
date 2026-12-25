"""Low-token observations. Measurements use original pixels, not the scaled proof."""

from __future__ import annotations

import colorsys
import math

import numpy as np
from PIL import Image

from .color import hexcode, linear, luma
from .layers import describe
from .model import Document
from .registry import command
from .render import sample
from .syntax import Call, identifier, known, pair, require
from .tiles import Box
from .transform import rect


@command("info", "[brief=0]", "brief")
def info(d: Document, c: Call) -> dict:
    """Inspect the canvas, active layer, brush, selection, and persistent settings."""
    state = d.s
    summary = {
        "name": state.name,
        "size": [state.width, state.height],
        "dpi": state.dpi,
        "seed": state.seed,
        "layer": d.layer().name,
        "color": state.color,
        "brush": state.brush,
        "settings": state.settings.copy(),
        "selection": Box.support(d.planes["sel"].read() > 0).xywh() if "sel" in d.planes else None,
    }
    if not c.b("brief"):
        summary.update(
            layers=describe(d),
            swatches=state.swatches.copy(),
            symmetry=state.symmetry,
            guide=state.guide,
            texture=state.texture,
            light=state.light,
            reference=state.reference,
        )
    return summary


@command("color bg", "COLOR", "", (1, 1))
def color(d: Document, c: Call) -> dict:
    """Set pen colour or the fallback proof/JPEG matte, not the Background layer."""
    value = hexcode(d.color(c.args[0]))
    if c.op == "color":
        d.s.color = value
    else:
        d.s.bg = value
    return {c.op: value}


@command("swatch", "list | set NAME COLOR | del NAME", "", (1, 3))
def swatch(d: Document, c: Call) -> dict:
    """Save a named colour, then reference it with @NAME."""
    op = known(c.args[0], ("list", "set", "del"), "swatch action")
    n = {"list": 1, "set": 3, "del": 2}[op]
    c.check((), n, n)
    if op == "set":
        d.s.swatches[identifier(c.args[1])] = hexcode(d.color(c.args[2]))
    elif op == "del":
        del d.s.swatches[known(c.args[1], d.s.swatches, "swatch")]
    return {"swatches": d.s.swatches.copy()}


@command("harmony", "[base= scheme=analogous n=5 save=prefix]", "scheme base n save")
def harmony(d: Document, c: Call) -> dict:
    """Derive related colours in HLS; optionally store as prefix1, prefix2, ..."""
    colors = d.color(c.opts.get("base"))
    h, lightness, s = colorsys.rgb_to_hls(*colors[:3])
    n = c.i("n", 5, 2, 16)
    schemes: dict[str, list[int] | np.ndarray] = {
        "complementary": [0, 180],
        "split": [0, 150, 210],
        "triadic": [0, 120, 240],
        "tetradic": [0, 60, 180, 240],
        "square": [0, 90, 180, 270],
        "analogous": np.linspace(-45, 45, n),
        "monochrome": np.zeros(n),
    }
    scheme = known(c.get("scheme", "analogous"), schemes, "scheme")
    out = []
    for i, deg in enumerate(schemes[scheme]):
        value = 0.14 + i * 0.72 / (n - 1) if scheme == "monochrome" else lightness
        col = hexcode(np.asarray(colorsys.hls_to_rgb((h + deg / 360) % 1, value, s)))
        out.append(col)
        if "save" in c.opts:
            d.s.swatches[identifier(c.get("save") + str(i + 1))] = col
    return {"colors": out}


@command("pick", "x,y [r=0 sample=all|layer|ID save=NAME]", "sample r save", (1, 1))
def pick(d: Document, c: Call) -> dict:
    """Alpha-weighted colour at the original scale, optionally averaged over a square radius."""
    x, y = map(math.floor, pair(c.args[0]))
    require(0 <= x < d.box.w and 0 <= y < d.box.h, "Pick inside the canvas")
    box = Box(x, y, x + 1, y + 1).pad(c.i("r", 0, 0, 512)).within(d.box)
    pixels = sample(d, c.get("sample", "all"), box)
    alpha = pixels[..., 3]
    rgb = (pixels[..., :3] * alpha[..., None]).sum(axis=(0, 1)) / max(float(alpha.sum()), 1e-7)
    value = np.r_[rgb, alpha.mean()].clip(0, 1)
    h, lightness, s = colorsys.rgb_to_hls(*value[:3])
    color = hexcode(value)
    if "save" in c.opts:
        d.s.swatches[identifier(c.get("save"))] = color
    return {
        "hex": color,
        "rgba": np.rint(value * 255).astype(int).tolist(),
        "hsl": [round(float(h) * 360, 2), round(float(s), 3), round(float(lightness), 3)],
    }


@command("palette", "[n=6 sample=all rect=x,y,w,h save=prefix]", "sample rect n save")
@command("histogram measure", "[sample=all rect=x,y,w,h bins=16]", "sample rect bins")
def analyze(d: Document, c: Call) -> dict:
    """Dominant colours, coverage and value grouping. Transparent samples never count as black."""
    box = rect(c.get("rect")).within(d.box) if "rect" in c.opts else d.box
    require(box, "Empty measurement region")
    image = sample(d, c.get("sample", "all"), box)
    alpha = image[..., 3]
    region = Box.support(alpha > 0).shift(box.x, box.y)
    result = {"bounds": region.xywh(), "coverage": round(float(alpha.mean()), 5)}
    if not region:
        return result
    colors = image[alpha > 0, :3]
    weights = alpha[alpha > 0]
    if c.op == "palette":
        # Fixed stride bounds memory and makes repeated requests stable.
        step = max(1, len(colors) // 100000)
        pix = np.rint(colors[::step] * 255).astype("u1")
        quant = Image.fromarray(pix[None, :, :]).quantize(
            colors=c.i("n", 6, 1, 32), method=Image.Quantize.MEDIANCUT
        )
        counts = np.bincount(np.asarray(quant)[0], weights=weights[::step])
        palette = np.asarray(quant.getpalette()).reshape(-1, 3)
        entries = []
        for index in np.argsort(-counts):
            if counts[index] <= 0:
                continue
            code = hexcode(palette[index] / 255)
            entries.append({"hex": code, "fraction": round(float(counts[index] / counts.sum()), 4)})
            if "save" in c.opts:
                d.s.swatches[identifier(c.get("save") + str(len(entries)))] = code
        result["palette"] = entries
    else:
        value = luma(colors)
        hist = np.histogram(value, c.i("bins", 16, 2, 256), range=(0, 1), weights=weights)[0]
        avg = np.average(value, weights=weights)
        result.update(
            mean=round(float(avg), 4),
            contrast=round(float(np.sqrt(np.average((value - avg) ** 2, weights=weights))), 4),
            luminance=round(float(np.average(luma(linear(colors)), weights=weights)), 4),
            histogram=np.round(hist.astype(float) / hist.sum(), 5).tolist(),
        )
    return result
