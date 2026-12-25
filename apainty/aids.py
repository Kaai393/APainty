"""Drawing aids construct input for the same renderer used by hand-authored gestures."""

from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage as ndi

from .brushes import STROKE_KEYS, paint_paths
from .color import hexcode, luma, mix
from .geometry import ellipse, points
from .model import Document
from .registry import command
from .render import render, sample
from .syntax import Call, flag, integer, known, require
from .transform import rect


@command(
    "guide",
    'grid|iso|persp|off [assist=0 size=64 angle=0 vp="x,y ..." rays=24] | assist on|off',
    "size angle vp rays assist",
    (1, 2),
)
def guide(d: Document, c: Call) -> dict:
    """Set construction axes. view guide=1 displays them without putting them on the canvas."""
    kind = known(c.args[0], ("grid", "iso", "persp", "assist", "off"), "guide")
    if kind == "assist":
        c.check((), 2, 2)
        d.s.guide = {**d.s.guide, "assist": flag(c.args[1])}
    else:
        require(len(c.args) == 1, "Use guide TYPE options...")
        d.s.guide = {
            "type": kind,
            "assist": c.b("assist"),
            "angle": c.n("angle", 0),
            "size": c.i("size", 64, 4, 4096),
        }
        if kind == "persp":
            vp = points(c.get("vp"))
            require(len(vp) <= 3, "Use 1..3 vanishing points")
            d.s.guide.update(vp=vp.tolist(), rays=c.i("rays", 24, 3, 120))
    return d.s.guide


@command(
    "quickshape",
    'pts="..." [kind=auto|line|circle|ellipse|rect|polygon|triangle|arc]',
    STROKE_KEYS + " pts kind",
)
def quick(d: Document, c: Call) -> dict:
    """Fit a rough gesture to a regular primitive, then redraw with the selected brush."""
    p = points(c.get("pts"), minimum=2)
    low, high = p.min(axis=0), p.max(axis=0)
    radius = (high - low) * 0.5
    center = low + radius
    kind = c.one("kind", "auto line circle ellipse rect polygon triangle arc", "auto")
    if kind == "auto":
        if len(p) == 2 or min(radius) < 1:
            kind = "line"
        elif len(p) == 3:
            kind = "triangle"
        elif len(p) <= 5:
            kind = "rect"
        else:
            shape = np.linalg.norm((p - center) / radius, axis=1)
            kind = (
                "polygon"
                if np.std(shape) > 0.2
                else "circle"
                if min(radius) / max(radius) > 0.9
                else "ellipse"
            )
    if kind == "line":
        p = p[[0, -1]]
    elif kind == "rect":
        p = np.array([low, [high[0], low[1]], high, [low[0], high[1]], low])
    elif kind == "triangle":
        p = np.vstack((p[:3], p[0]))
    elif kind == "polygon":
        p = np.vstack((p, p[0]))
    elif kind in ("circle", "ellipse"):
        p = ellipse(*center, *(radius if kind == "ellipse" else [radius.mean()] * 2))
    else:
        require(len(p) >= 3, "Arc requires three points")
        t = np.linspace(0, 1, 80)[:, None]
        control = 2 * p[len(p) // 2] - 0.5 * (p[0] + p[-1])
        p = (1 - t) ** 2 * p[0] + 2 * t * (1 - t) * control + t**2 * p[-1]
    return {"kind": kind, **paint_paths(d, c, [p])}


@command(
    "text",
    '"Label" x y [size=32 color= align=left|center|right rot=]',
    "layer mask size color align rot opacity",
    (3, 3),
)
def lettering(d: Document, c: Call) -> None:
    """Paint labels using Pillow's bundled font. Use a literal \\n for a second line."""
    text = c.args[0].replace("\\n", "\n")
    require(0 < len(text) <= 500, "Text length 1..500")
    x, y = map(integer, c.args[1:])
    font = ImageFont.load_default(c.i("size", 32, 2, 512))
    align = c.one("align", "left center right", "left")
    mask = Image.new("L", (d.box.w, d.box.h))
    draw = ImageDraw.Draw(mask)
    bounds = draw.multiline_textbbox((0, 0), text, font=font)
    dx = (bounds[2] - bounds[0]) * {"left": 0, "center": 0.5, "right": 1}[align]
    draw.multiline_text((x - dx, y), text, fill=255, font=font, align=align)
    if "rot" in c.opts:
        mask = mask.rotate(-c.n("rot"), Image.Resampling.BICUBIC, center=(x, y))
    cov = np.asarray(mask, dtype="f") * (c.unit("opacity") / 255)
    d.paint(c, d.box, d.color(c.opts.get("color")), cov)


@command(
    "generate",
    "flow|hatch|stipple|spiral|rings [rect= n= at= r= turns= ...]",
    STROKE_KEYS + " rect n at r turns dir len scale gap cross wobble from gamma",
    (1, 1),
)
def generate(d: Document, c: Call) -> dict:
    """Generate gesture families, not stamped objects. All normal brush parameters still work."""
    kind = known(c.args[0], ("flow", "hatch", "stipple", "spiral", "rings"), "generator")
    box = rect(c.get("rect")).within(d.box) if "rect" in c.opts else d.box
    require(box, "Empty generation region")
    n = c.i("n", 12 if kind == "rings" else 60, 1, 5000)
    turns = c.n("turns", 5, 0.05, 100)
    angle = math.radians(c.n("dir", 32))
    rng = np.random.default_rng(c.i("seed", d.s.seed, 0))
    paths = []
    if kind in ("rings", "spiral"):
        x, y = c.point("at", box.center)
        radius = c.n("r", min(box.shape) / 2, 0.1, 32768)
        if kind == "rings":
            require(n <= 500, "Limit rings to 500")
            paths = [ellipse(x, y, r, r) for r in np.linspace(radius / n, radius, n)]
        else:
            t = np.linspace(0, 1, math.ceil(turns * 96))
            paths = [
                np.stack(
                    [
                        x + radius * t * np.cos(t * turns * math.tau),
                        y + radius * t * np.sin(t * turns * math.tau),
                    ],
                    axis=1,
                )
            ]
    elif kind == "hatch":
        gap = c.n("gap", 14, 1, 4096)
        diagonal = math.hypot(box.w, box.h)
        for a in [angle, angle + math.pi / 2] if c.b("cross") else [angle]:
            unit = np.array([math.cos(a), math.sin(a)])
            normal = np.array([-unit[1], unit[0]])
            for dist in np.arange(-diagonal / 2, diagonal / 2, gap):
                center = box.center + normal * dist
                first, last = -diagonal, diagonal
                for axis, lo, hi in zip(
                    range(2), (box.x, box.y), (box.right, box.bottom), strict=True
                ):
                    if abs(unit[axis]) < 1e-6:
                        if not lo <= center[axis] <= hi:
                            last = first
                    else:
                        bounds = sorted(
                            [(lo - center[axis]) / unit[axis], (hi - center[axis]) / unit[axis]]
                        )
                        first, last = max(first, bounds[0]), min(last, bounds[1])
                if last > first:
                    path = (
                        center
                        + unit * np.linspace(first, last, 7)[:, None]
                        + normal * rng.normal(0, c.n("wobble", 0, 0, 256), (7, 1))
                    )
                    paths.append(path)
    elif kind == "stipple":
        if "from" in c.opts:
            image = sample(d, c.get("from"), box)
            weight = (1 - luma(image).clip(0, 1)) ** c.n("gamma", 1, 0.1, 8) * image[..., 3]
            prob = weight.ravel().astype(float)
            require(prob.sum() > 0, "No dark pixels to sample")
            indices = rng.choice(len(prob), n, p=prob / prob.sum())
            seeds = np.stack((indices % box.w + box.x, indices // box.w + box.y), axis=1).astype(
                float
            )
        else:
            seeds = rng.uniform([box.x, box.y], [box.right, box.bottom], (n, 2))
        paths = [p[None, :] for p in seeds]
    else:
        length = c.n("len", 60, 1, 4096)
        scale = c.n("scale", 90, 1, 4096)
        for start in rng.uniform([box.x, box.y], [box.right, box.bottom], (n, 2)):
            line = [start]
            for _ in range(20):
                x, y = line[-1]
                a = angle + turns * 0.23 * (math.sin(x / scale) + math.cos(y / scale))
                line.append(line[-1] + np.array([math.cos(a), math.sin(a)]) * length / 20)
            paths.append(np.array(line))
    return {"paths": len(paths), **paint_paths(d, c, paths)}


@command("animesetup", "[sketch=#4f6bd6]", "sketch")
def anime(d: Document, c: Call) -> dict:
    """Create an editable illustration stack, ending on the sketch layer."""
    result = []
    for name, blend, opacity, clip in [
        ("Flats", "normal", 1, False),
        ("Shade", "multiply", 0.76, True),
        ("Deep", "multiply", 0.62, True),
        ("Light", "screen", 0.75, True),
        ("Lineart", "normal", 1, False),
        ("Glow", "linear-dodge", 0.48, False),
        ("Grade", "overlay", 0.26, False),
        ("Sketch", "normal", 0.45, False),
    ]:
        result.append(d.add(name, blend=blend, opacity=opacity, clip=clip).id)
    d.s.brush = "maru"
    d.s.settings = {}
    d.s.color = hexcode(d.color(c.get("sketch", "#4f6bd6")))
    return {"created": result}


@command(
    "lineart",
    "tint|weight|colorize [color= amount= from= dark=.56 mix=1]",
    "layer color amount from dark mix",
    (1, 1),
)
def ink(d: Document, c: Call) -> None:
    """Recolour ink from underlying materials or change its weight."""
    layer, key = d.target(c)
    require(layer.id == key, "Disable mask editing for lineart")
    image = d.planes[key].read()
    op = known(c.args[0], ("tint", "weight", "colorize"), "lineart action")
    if op == "weight":
        amount = c.i("amount", 1, -32, 32)
        a = image[..., 3]
        if amount > 0:
            idx = ndi.distance_transform_edt(a == 0, return_distances=False, return_indices=True)
            image[..., :3] = image[tuple(idx)][..., :3]
            a[:] = ndi.maximum_filter(a, 1 + amount * 2)
        elif amount < 0:
            a[:] = ndi.minimum_filter(a, 1 - amount * 2)
    else:
        if op == "tint":
            color = d.color(c.get("color"))[:3]
        else:
            paint = render(d, only=d.ids(c.get("from")) if "from" in c.opts else None, hide={key})
            color = paint[..., :3] * (1 - c.unit("dark", 0.56))
        image[..., :3] = mix(image[..., :3], color, c.unit("mix", 1))
    d.paint(c, d.box, image, replace=True)
