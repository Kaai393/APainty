"""Area tools. Geometry makes coverage; Document.paint applies the target policy."""

from __future__ import annotations

import math

import numpy as np
from scipy import ndimage as ndi

from .color import BLENDS, lookup, ramp
from .geometry import coverage, shape, symmetry
from .model import Document
from .registry import command
from .render import sample, source
from .syntax import Call, PaintError, identifier, integer, known, pair, require
from .tiles import Box, Plane

TARGET = "opacity blend erase layer mask"
AREA = "pts d r rot n inner rule"
GRAD = "repeat dither space smooth"
FLOOD = "tol contig sample gap"


def paint_mode(c: Call) -> str:
    return "erase" if c.b("erase") else known(c.get("blend", "normal"), BLENDS, "blend")


def gradient(
    d: Document,
    c: Call,
    box: Box,
    *,
    local: Box | None = None,
    matrix: np.ndarray | None = None,
    offset: np.ndarray | None = None,
) -> np.ndarray:
    area = local or d.box
    prefix = "g" if local else ""
    kind = c.one(prefix + "type", "linear radial angle reflected diamond", "linear")
    default = area.center if kind != "linear" else (area.x, area.y)
    a = np.array(c.point(prefix + "from", default), dtype="f")
    b = np.array(
        c.point(
            prefix + "to",
            (area.right, area.center[1]) if kind != "linear" else (area.x, area.bottom),
        ),
        dtype="f",
    )
    if matrix is not None and offset is not None:
        a, b = matrix @ a + offset, matrix @ b + offset
    dx, dy = map(float, b - a)
    distance = dx * dx + dy * dy
    require(distance > 1e-10, "Gradient endpoints must differ")
    x, y = box.grid()
    x, y = x - float(a[0]), y - float(a[1])
    u, v = (x * dx + y * dy) / distance, (y * dx - x * dy) / distance
    match kind:
        case "linear":
            t = u
        case "radial":
            t = np.hypot(u, v)
        case "reflected":
            t = np.abs(u)
        case "diamond":
            t = np.abs(u) + np.abs(v)
        case _:
            t = np.arctan2(v, u) / math.tau % 1
    if c.b("repeat"):
        t %= 1
    if c.b("dither"):
        t += (np.random.default_rng(d.s.seed).random(size=t.shape, dtype="f") - 0.5) / 255
    table = ramp(
        c.get("gradient" if local else "stops"),
        d.s.swatches,
        c.get("space", "oklab"),
        smoothstep=c.b("smooth"),
    )
    return lookup(table, t)


@command(
    "rect ellipse star polygon shape",
    "geometry [fill=] [stroke= sw=] [gradient= gfrom= gto=]",
    f"{TARGET} {AREA} {GRAD} fill stroke sw color gradient gtype gfrom gto sym feather",
    (0, 4),
)
def draw(d: Document, c: Call) -> None:
    """rect x y w h; ellipse cx cy rx [ry]; star cx cy r; polygon pts=; shape d=SVG."""
    paths = shape(c.op, c.args, c)
    local = Box.around(np.concatenate(paths), 0)
    outlined = "stroke" in c.opts and c.get("stroke") != "none"
    fill = "gradient" in c.opts or (
        c.get("fill", "auto") != "none" and (not outlined or "fill" in c.opts or "color" in c.opts)
    )
    require(fill or outlined, "Give a fill or stroke colour")
    mode = paint_mode(c)
    sw = c.n("sw", 1, 0.01, 2048)
    feather = c.n("feather", 0, 0, 256)
    opacity = c.unit("opacity")
    for m, t in symmetry(d, c):
        copies = [p @ m.T + t for p in paths]
        box = Box.around(np.concatenate(copies), 2 + sw * 0.5 + 3 * feather).within(d.box)
        if not box:
            continue
        if fill:
            cov = coverage(
                copies, box, evenodd=c.one("rule", "nonzero evenodd", "nonzero") == "evenodd"
            )
            if feather:
                cov = ndi.gaussian_filter(cov, feather)
            if "gradient" in c.opts:
                color = gradient(d, c, box, local=local, matrix=m, offset=t)
            else:
                color = d.color(c.get("fill", c.get("color", d.s.color)))
            d.paint(c, box, color, cov * opacity, mode=mode)
        if outlined:
            closed = [np.vstack((p, p[0])) for p in copies]
            cov = coverage(closed, box, width=sw)
            if feather:
                cov = ndi.gaussian_filter(cov, feather)
            d.paint(c, box, d.color(c.get("stroke")), cov * opacity, mode=mode)
    if not d.damage:
        d.warn("No pixels changed; check selection, opacity and bounds")


def morphology(mask: np.ndarray, amount: int) -> np.ndarray:
    if amount == 0:
        return mask
    if amount < 0:
        return ndi.minimum_filter(mask, 1 - 2 * amount)
    return ndi.maximum_filter(mask, 1 + 2 * amount)


def flood(d: Document, c: Call, at: str) -> np.ndarray:
    px, py = pair(at)
    x, y = math.floor(px), math.floor(py)
    require(0 <= x < d.box.w and 0 <= y < d.box.h, "Seed lies outside canvas")
    ref = c.get("sample", d.s.reference or "layer")
    image = sample(d, ref, d.box, c.opts.get("layer"))
    image[..., :3] *= image[..., 3:]
    distance = np.max(np.abs(image - image[y, x]), axis=-1)
    inside = distance <= c.n("tol", 10, 0, 100) / 100
    gap = c.i("gap", 0, 0, 128)
    if c.b("contig", True):
        if gap:
            inside = morphology(inside, -gap)
            require(inside[y, x], "Seed too close to edge; reduce gap")
        labels, _ = ndi.label(inside)
        inside = labels == labels[y, x]
        if gap:
            inside = morphology(inside, gap)
    return inside.astype("f")


@command(
    "fill colordrop",
    "[x,y] [color= tol=10 grow=0 gap=0 sample=layer|all|ID]",
    f"{TARGET} {FLOOD} color grow feather",
    (0, 1),
)
@command("clear", "[layer=ID] [opacity=]", "layer mask opacity")
@command(
    "gradient",
    'stops="color color[:t] ..." [from=x,y to=x,y type=linear]',
    f"{TARGET} {GRAD} from to type stops",
)
def area(d: Document, c: Call) -> None:
    """Paint the whole selection, a connected region, a gradient, or clear through the selection."""
    mode = "erase" if c.op == "clear" else paint_mode(c)
    color = gradient(d, c, d.box) if c.op == "gradient" else d.color(c.opts.get("color"))
    if mode == "erase":
        color = d.color("white")
    amount = c.unit("opacity")
    if c.args:
        cov = morphology(flood(d, c, c.args[0]), c.i("grow", 0, -256, 256))
        feather = c.n("feather", 0, 0, 256)
        amount = amount * (ndi.gaussian_filter(cov, feather) if feather else cov)
    else:
        require(c.op != "colordrop", "colordrop requires x,y")
    d.paint(c, d.box, color, amount, mode=mode)


@command(
    "select",
    "rect|ellipse|poly|path|color|alpha|all|none|invert|grow|shrink|feather|save|load|saved|delsaved ...",
    f"{AREA} {FLOOD} feather mode layer",
    (1, 5),
)
def select(d: Document, c: Call) -> dict:
    """Change the soft selection. Use mode=replace|add|sub|intersect, or save/load NAME."""
    op, *args = c.args
    mode = c.one("mode", "replace add sub intersect", "replace")
    old = d.planes.get("sel")
    if op == "none":
        c.check((), 1, 1)
        d.planes.pop("sel", None)
        return {"selection": None}
    if op == "saved":
        c.check((), 1, 1)
        return {"saved": sorted(k[4:] for k in d.planes if k.startswith("sel:"))}
    if op in ("save", "delsaved", "load"):
        c.check(["mode", "feather"] if op == "load" else [], 2, 2)
        key = "sel:" + identifier(args[0])
        if op == "save":
            if old is None:
                raise PaintError("No selection to save")
            d.planes[key] = old.clone()
            return {"saved": args[0]}
        require(key in d.planes, "No such selection; use select saved")
        if op == "delsaved":
            del d.planes[key]
            return {"deleted": args[0]}
        mask = d.planes[key].read()
    elif op in ("grow", "shrink", "feather", "invert"):
        n = 1 if op == "invert" else 2
        c.check((), n, n)
        if old is None:
            raise PaintError("Use select all or select a region first")
        mask = old.read()
        if op == "invert":
            mask = 1 - mask
        elif op == "feather":
            mask = ndi.gaussian_filter(mask, integer(args[0], "radius", 0, 256))
        else:
            mask = morphology(
                mask, integer(args[0], "radius", 0, 2048) * (1 if op == "grow" else -1)
            )
    elif op == "color":
        c.check(f"{FLOOD} layer mode feather".split(), 2, 2)
        mask = flood(d, c, args[0])
    elif op == "alpha":
        c.check(["layer", "mode", "feather"], 1, 2)
        mask = source(d, d.layer(args[0] if args else c.opts.get("layer")), d.box)[..., 3]
    elif op == "all":
        c.check(["mode"], 1, 1)
        mask = np.ones(d.box.shape, "f")
    else:
        known(op, ("rect", "ellipse", "poly", "path"), "selection")
        paths = shape(op, tuple(args), c)
        mask = coverage(
            paths, d.box, evenodd=c.one("rule", "nonzero evenodd", "nonzero") == "evenodd"
        )
    feather = c.n("feather", 0, 0, 256)
    if feather:
        mask = ndi.gaussian_filter(mask, feather)
    if mode != "replace" and old is not None:
        prior = old.read()
        if mode == "add":
            mask = np.maximum(mask, prior)
        elif mode == "sub":
            mask = prior * (1 - mask)
        else:
            mask = prior * mask
    plane = Plane(d.box)
    plane.put(mask)
    d.planes["sel"] = plane
    bbox = Box.support(mask > 0)
    return {"selection": bbox.xywh(), "coverage": round(float(mask.mean()), 5)}
