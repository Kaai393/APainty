"""Inverse maps shared by colour, coverage and material height planes."""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np
from scipy import ndimage as ndi

from .color import over, premul, straight
from .effects import remap
from .geometry import points, rotate
from .model import Document
from .registry import command
from .syntax import Call, PaintError, dimensions, integer, pair, require, values
from .tiles import Box, Plane


def rect(spec: str) -> Box:
    parts = spec.split(",")
    require(len(parts) == 4, "Use x,y,width,height")
    x, y, w, h = (integer(t) for t in parts)
    dimensions(w, h)
    return Box(x, y, x + w, y + h)


def _affine(c: Call, box: Box) -> np.ndarray:
    scale = values(c.get("scale", "1"), (1, 2), "scale")
    require(all(abs(n) >= 0.0001 for n in scale), "Scale must be nonzero")
    skew = values(c.get("skew", "0"), (1, 2), "skew")
    require(max(map(abs, skew)) < 89, "Keep skew below 89 degrees")
    flip = c.one("flip", "none h v", "none")
    shear = np.array(
        [
            [1, math.tan(math.radians(skew[0]))],
            [0 if len(skew) == 1 else math.tan(math.radians(skew[1])), 1],
        ]
    )
    linear = (
        rotate(c.n("rotate", 0))
        @ shear
        @ np.diag([scale[0] * (-1 if flip == "h" else 1), scale[-1] * (-1 if flip == "v" else 1)])
    )
    pivot = np.array(c.point("pivot", box.center))
    transform = np.eye(3)
    transform[:2, :2] = linear
    transform[:2, 2] = c.point("move", (0, 0)) + pivot - linear @ pivot
    require(abs(np.linalg.det(transform)) > 1e-10, "Degenerate transform")
    return np.linalg.inv(transform)


def _quad(box: Box, spec: str) -> np.ndarray:
    dest = points(spec, minimum=4)
    require(len(dest) == 4, "Expected four destination corners: TL TR BR BL")
    edges = np.roll(dest, -1, axis=0) - dest
    turn = edges[:, 0] * np.roll(edges[:, 1], -1) - edges[:, 1] * np.roll(edges[:, 0], -1)
    require((turn > 1e-6).all() or (turn < -1e-6).all(), "Corner pin must be a convex quad")
    points_in = [(box.x, box.y), (box.right, box.y), (box.right, box.bottom), (box.x, box.bottom)]
    # Solve for output-to-input homography, normalizing at the centre of the quad.
    center = dest.mean(axis=0)
    rows = []
    for (u, v), (x, y) in zip(points_in, dest - center, strict=True):
        rows.extend([[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]])
    try:
        coefficients = np.linalg.solve(rows, np.ravel(points_in))
    except np.linalg.LinAlgError as exc:
        raise PaintError("Singular quad") from exc
    matrix = np.r_[coefficients, 1].reshape(3, 3)
    matrix[:, 2] -= matrix[:, :2] @ center
    return matrix


def _map(d: Document, c: Call) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    x, y = d.box.grid()
    if c.op == "warp":
        dx = np.zeros(d.box.shape, "f")
        dy = np.zeros_like(dx)
        sum_weight = np.zeros_like(dx)
        r = c.n("radius", 150, 1, 16384)
        pins = c.get("pins").split()
        require(0 < len(pins) <= 128, "Use 1..128 warp pins")
        for pin in pins:
            require(pin.count(">") == 1, 'Use pins="x,y>x2,y2 ..."')
            (ax, ay), (bx, by) = map(pair, pin.split(">"))
            weight = np.maximum(0, 1 - np.hypot(x - bx, y - by) / r) ** c.n("falloff", 2, 0.1, 10)
            dx += weight * (bx - ax)
            dy += weight * (by - ay)
            sum_weight += weight
        return x - dx / np.maximum(1, sum_weight), y - dy / np.maximum(1, sum_weight), None
    selected = Box.support(d.planes["sel"].read() > 0) if "sel" in d.planes else d.box
    require(selected, "Nothing selected")
    crop = None
    if "quad" in c.opts:
        c.check(["quad", "from", "layer", "mask", "kernel"])
        box = rect(c.get("from")) if "from" in c.opts else selected
        matrix = _quad(box, c.get("quad"))
        crop = np.zeros(d.box.shape, "f")
        crop[box.within(d.box).slices()] = 1
    else:
        require("from" not in c.opts, "from= requires quad=")
        matrix = _affine(c, selected)

    def term(row):
        return x * float(row[0]) + y * float(row[1]) + float(row[2])

    z = term(matrix[2])
    z = np.where(abs(z) < 1e-7, 1e-7, z)
    return term(matrix[0]) / z, term(matrix[1]) / z, crop


@command(
    "transform",
    '[move=dx,dy rotate=deg scale=s|sx,sy flip=h|v skew=ax,ay pivot=x,y | quad="TL TR BR BL" from=x,y,w,h]',
    "layer mask move rotate scale flip skew pivot quad from kernel",
)
@command("move", "dx dy", "layer mask kernel", (2, 2))
@command("rotate scale flip", "value", "layer mask kernel", (1, 1))
@command(
    "warp", 'pins="x,y>x2,y2 ..." [radius=150 falloff=2]', "layer mask pins radius falloff kernel"
)
def transform(d: Document, c: Call) -> None:
    """Warp the layer or lift and transform selected pixels. Height follows colour."""
    layer, key = d.target(c)
    d.unlocked(layer, full=True)
    if c.args:
        c = c.sub(**{c.op: ",".join(c.args)})
    sx, sy, crop_mask = _map(d, c)
    order = {"nearest": 0, "linear": 1, "cubic": 3}[
        c.one("kernel", "nearest linear cubic", "linear")
    ]

    def warp(arr):
        return remap(arr, sx, sy, mode="grid-constant", order=order)

    selection = d.selection(d.box)
    moved = np.clip(warp(selection), 0, 1) if isinstance(selection, np.ndarray) else None
    keys = [key]
    if key == layer.id and layer.height in d.planes:
        keys.append(layer.height)
    for plane_key in keys:
        plane = d.planes[plane_key]
        original = plane.read()
        region = selection * crop_mask if crop_mask is not None else selection
        if original.ndim == 3:
            content = original.copy()
            content[..., 3] *= region
            result = warp(content)
            if moved is not None:
                original[..., 3] *= 1 - selection
                result = over(original, result)
        else:
            result = warp(original * region)
            if moved is not None:
                result += original * (1 - selection) * (1 - moved)
        plane.put(result)
    if moved is not None:
        d.planes["sel"].put(moved)
    d.damage = d.box


@command("offset", "dx dy", "layer mask", (2, 2))
@command("tile", "from=x,y,w,h [to=x,y,w,h brick=0 mirror=0]", "from to layer mask brick mirror")
def repeat(d: Document, c: Call) -> None:
    """Repeat a patch, or wrap a shifted layer for seam inspection."""
    layer, key = d.target(c)
    d.unlocked(layer, full=True)
    region = rect(c.get("to")).within(d.box) if "to" in c.opts else d.box
    require(region, "Tile destination is outside the canvas")
    if c.op == "offset":
        dx, dy = map(integer, c.args)

        def apply(a):
            return np.roll(a, (dy, dx), axis=(0, 1))
    else:
        patch = rect(c.get("from"))
        require(patch.within(d.box) == patch, "Tile source must fit canvas")
        x, y = region.grid()
        u, v = (x - region.x) / patch.w, (y - region.y) / patch.h
        u = u + np.floor(v) * c.unit("brick", 0)
        if c.b("mirror"):
            u = 1 - np.abs(u % 2 - 1)
            v = 1 - np.abs(v % 2 - 1)

        def apply(a):
            return remap(a[patch.slices()], (u % 1) * patch.w, (v % 1) * patch.h, mode="grid-wrap")

    for k in (key, layer.height) if key == layer.id and layer.height in d.planes else (key,):
        plane = d.planes[k]
        plane.put(apply(plane.read()), region)
    d.damage = region


def _all(d: Document, size: tuple[int, int], fn: Callable[[Plane], np.ndarray]) -> None:
    box = Box(0, 0, *dimensions(*size))
    for key, p in list(d.planes.items()):
        updated = Plane(box, p.channels)
        if p.extent:
            updated.put(fn(p))
        d.planes[key] = updated
    d.s.width, d.s.height = size
    d.s.guide = {"type": "off"}
    d.s.symmetry = {"type": "off"}
    d.damage = box


@command("canvas", "[flip=h|v] [rotate=90|180|270]", "flip rotate")
@command("resize", "w h | scale=factor [kernel=nearest|linear|cubic]", "scale kernel", (0, 2))
@command("crop", "x y w h", "", (4, 4))
@command("canvassize", "w h [anchor=center|topleft|...]", "anchor", (2, 2))
def canvas(d: Document, c: Call) -> dict:
    """Reframe every plane, including saved selections and masks. Resets guides and symmetry."""
    w, h = d.box.w, d.box.h
    if c.op == "canvas":
        flip = c.one("flip", "none h v", "none")
        angle = c.one("rotate", "0 90 180 270", "0")
        require(flip != "none" or angle != "0", "Specify flip or rotate")
        quarter = int(angle) // 90

        def apply(p):
            a = p.read()
            if flip != "none":
                a = np.flip(a, axis=1 if flip == "h" else 0)
            return np.rot90(a, -quarter, axes=(0, 1))

        _all(d, (h, w) if quarter % 2 else (w, h), apply)
    elif c.op == "resize":
        require(
            (len(c.args) == 2 and "scale" not in c.opts) or (not c.args and "scale" in c.opts),
            "Use width height or scale=",
        )
        if c.args:
            width, height = map(integer, c.args)
        else:
            k = c.n("scale", None, 0.0001, 1000)
            width, height = round(w * k), round(h * k)
        dimensions(width, height)
        order = {"nearest": 0, "linear": 1, "cubic": 3}[
            c.one("kernel", "nearest linear cubic", "cubic")
        ]
        x, y = Box(0, 0, width, height).grid()

        def apply(p):
            a = p.read()
            if order and (w > width or h > height):
                sigma = [max(0, (h / height - 1) * 0.5), max(0, (w / width - 1) * 0.5)]
                a = (
                    straight(ndi.gaussian_filter(premul(a), (*sigma, 0)))
                    if a.ndim == 3
                    else ndi.gaussian_filter(a, sigma)
                )
            return remap(a, x * w / width, y * h / height, mode="nearest", order=order)

        _all(d, (width, height), apply)
    else:
        if c.op == "crop":
            left, top, width, height = map(integer, c.args)
        else:
            width, height = map(integer, c.args)
            anchor = c.one(
                "anchor",
                "center top bottom left right topleft topright bottomleft bottomright",
                "center",
            )
            left = 0 if "left" in anchor else w - width if "right" in anchor else (w - width) // 2
            top = 0 if "top" in anchor else h - height if "bottom" in anchor else (h - height) // 2
        region = Box(left, top, left + width, top + height)
        _all(d, (width, height), lambda p: p.read(region))
    return {"size": [d.s.width, d.s.height]}
