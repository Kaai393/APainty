"""Brush state, pen input and batching. One-shot overrides never leak into later calls."""

from __future__ import annotations

import numpy as np

from .color import hexcode, ramp
from .geometry import points, svg, symmetry
from .marks import raster
from .model import Document
from .presets import CONTROLS, PARAMETERS, PRESETS, settings
from .registry import command
from .signals import CONSTANTS, FUNCTIONS, PIXEL, STROKE, evaluate
from .syntax import Call, identifier, known, require
from .trajectory import walk

BRUSH_KEYS = " ".join(PARAMETERS)
STROKE_KEYS = f"{BRUSH_KEYS} brush color layer mask sym curve close assist"


def resolve(d: Document, name: str) -> dict:
    if name in d.s.brushes:
        return d.s.brushes[name].copy()
    return {
        key: str(value)
        for key, value in PRESETS[known(name, [*PRESETS, *d.s.brushes], "brush")].items()
    }


def configure(d: Document, c: Call) -> dict:
    if "brush" in c.opts:
        options = resolve(d, c.get("brush"))
    else:
        options = {**resolve(d, d.s.brush), **d.s.settings}
    options.update({k: v for k, v in c.opts.items() if k in PARAMETERS})
    return settings(options, d.s.seed)


@command(
    "brush",
    "[PRESET | list | save NAME | del NAME] [color=] [parameters...]",
    BRUSH_KEYS + " color",
    (0, 2),
)
def brush(d: Document, c: Call) -> dict:
    """Set sticky brush options or manage named, project-local snapshots. See help parameters."""
    verb = c.args[0] if c.args else ""
    if verb == "list":
        c.check((), 1, 1)
        return {"presets": sorted(PRESETS), "saved": sorted(d.s.brushes)}
    if verb == "del":
        c.check((), 2, 2)
        name = known(c.args[1], d.s.brushes, "saved brush")
        del d.s.brushes[name]
        if name == d.s.brush:
            d.s.brush = "round"
            d.s.settings = {}
    elif verb and verb != "save":
        require(len(c.args) == 1, "Use brush PRESET options...")
        resolve(d, verb)
        d.s.brush = verb
        d.s.settings = {}
    if "color" in c.opts:
        d.s.color = hexcode(d.color(c.get("color")))
    d.s.settings.update({k: v for k, v in c.opts.items() if k in PARAMETERS})
    cfg = configure(d, c)
    if cfg["cgrad"]:
        ramp(cfg["cgrad"], d.s.swatches)
    for k in ["cmap", "shade", *["ctl." + s for s in CONTROLS]]:
        if cfg.get(k):
            variables = STROKE + PIXEL if k == "shade" else STROKE
            evaluate(cfg[k], dict.fromkeys(variables, 0.5), d.s.signals)
    if verb == "save":
        require(len(c.args) == 2, "brush save NAME")
        name = identifier(c.args[1])
        require(name not in {*PRESETS, "save", "del", "list"}, "Choose a non-reserved brush name")
        d.s.brushes[name] = {**resolve(d, d.s.brush), **d.s.settings}
        d.s.brush = name
        d.s.settings = {}
    return {"brush": d.s.brush, "settings": d.s.settings, "color": d.s.color}


@command("signal", 'set NAME "expression" | list | del NAME', "", (1, 3))
def signal(d: Document, c: Call) -> dict:
    """Define a reusable numeric controller. See docs/BRUSHES.md for available signals."""
    op = known(c.args[0], ("set", "list", "del"), "signal action")
    if op == "set":
        c.check((), 3, 3)
        name = identifier(c.args[1])
        require(
            name not in {*STROKE, *PIXEL, *FUNCTIONS, *CONSTANTS} and name.isidentifier(),
            "Signal needs an unused arithmetic identifier",
        )
        d.s.signals[name] = c.args[2]
        evaluate(name, dict.fromkeys(STROKE, 0.5), d.s.signals)
    elif op == "del":
        c.check((), 2, 2)
        del d.s.signals[known(c.args[1], d.s.signals, "signal")]
    else:
        c.check((), 1, 1)
    return {"signals": d.s.signals.copy()}


@command("symmetry", "off|x|y|xy|radial [axis=x,y n=6]", "axis n", (1, 1))
def sym(d: Document, c: Call) -> dict:
    """Reflect pen paths and filled shapes; override a mark with sym=off."""
    mode = known(c.args[0], ("off", "x", "y", "xy", "radial"), "symmetry")
    d.s.symmetry = {"type": mode, "n": c.i("n", 6, 2, 72), "axis": c.point("axis", d.box.center)}
    return d.s.symmetry


def _assist(path: np.ndarray, guide: dict) -> np.ndarray:
    if len(path) < 2 or guide["type"] == "off":
        return path
    origin = path[0, :2]
    if guide["type"] == "persp":
        candidates = np.array(guide["vp"]) - origin
    else:
        angles = [30, 90, 150] if guide["type"] == "iso" else [0, 90]
        radians = np.radians(np.array(angles) + guide.get("angle", 0))
        candidates = np.stack((np.cos(radians), np.sin(radians)), axis=1)
    directions = candidates / np.maximum(1e-8, np.linalg.norm(candidates, axis=1)[:, None])
    axis = directions[np.argmax(abs(directions @ (path[-1, :2] - origin)))]
    result = path.copy()
    result[:, :2] = origin + ((path[:, :2] - origin) @ axis)[:, None] * axis
    return result


def paint_paths(d: Document, c: Call, paths: list[np.ndarray], *, curved: bool = False) -> dict:
    d.target(c)
    cfg = configure(d, c)
    rng = np.random.default_rng(cfg["seed"])
    color = d.color(c.opts.get("color"))
    total = 0
    for path in paths:
        if c.b("close") and not np.array_equal(path[0], path[-1]):
            path = np.vstack([path, path[0]])
        if c.b("assist", d.s.guide.get("assist", False)):
            path = _assist(path, d.s.guide)
        for matrix, offset in symmetry(d, c):
            copy = path.copy()
            copy[:, :2] = copy[:, :2] @ matrix.T + offset
            if copy.shape[1] > 3:
                copy[:, 3:5] = copy[:, 3:5] @ matrix.T
            stream = walk(d, copy, cfg, color, rng, curved=curved)
            total += len(stream.values)
            require(total <= 250000, "Split large batches into passes", "limit")
            raster(d, c, cfg, stream, rng)
    if not d.damage:
        d.warn("No pixels changed; check selection, opacity, bounds and source")
    return {"dabs": total}


@command(
    "stroke line poly dot",
    'pts="x,y[,p[,tx,ty]] ..." | d="M..." [brush= color= size= ...]',
    STROKE_KEYS + " pts d",
    (0, 1),
)
def stroke(d: Document, c: Call) -> dict:
    """Paint a smooth trajectory, straight polyline or one dab. Options are local to the mark."""
    require(
        len(c.args) + ("pts" in c.opts) + ("d" in c.opts) == 1, "Supply one point list or d=SVG"
    )
    if "d" in c.opts:
        paths = svg(c.get("d"))
    else:
        spec = c.args[0] if c.args else c.get("pts")
        paths = [points(spec, pen=True)]
        if "p" not in c.opts and any(row.count(",") >= 2 for row in spec.split()):
            c = c.sub(p="flat")
    if c.op == "dot":
        require(len(paths) == 1 and len(paths[0]) == 1, "dot x,y")
    if c.op in ("line", "poly"):
        require(all(len(p) > 1 for p in paths), "Use two or more points")
    return paint_paths(d, c, paths, curved=c.b("curve", c.op == "stroke" and "d" not in c.opts))


@command("texture", "canvas|paper|off [scale=2.4 depth=.55 seed=42]", "scale depth seed", (1, 1))
def texture(d: Document, c: Call) -> dict:
    """Set shared, canvas-anchored grain for future marks."""
    d.s.texture = {
        "type": known(c.args[0], ("canvas", "paper", "off"), "texture"),
        "scale": c.n("scale", 2.4, 0.1, 2048),
        "depth": c.unit("depth", 0.55),
        "seed": c.i("seed", 42, 0),
    }
    return d.s.texture
