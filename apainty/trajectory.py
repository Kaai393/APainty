"""Convert stylus samples into a deterministic, arc-length-spaced stream of dabs."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import ndimage as ndi

from .color import lookup, ramp, smooth
from .effects import hue_shift
from .geometry import arclength, catmull, resample
from .model import Document
from .presets import CONTROLS, NUMERIC
from .signals import evaluate
from .syntax import require, values
from .tiles import Box


@dataclass
class Stream:
    bounds: Box
    signals: dict
    colors: np.ndarray
    values: np.ndarray


def profile(name: str, t: np.ndarray) -> np.ndarray | float:
    match name:
        case "flat":
            return 1.0
        case "rise":
            return t
        case "fall":
            return 1 - t
        case "bell":
            return np.sin(t * math.pi)
        case "natural":
            return 0.18 + 0.82 * np.sin(math.pi * t).clip(0) ** 0.43
        case "pulse":
            return 0.58 + 0.42 * np.sin(t * math.tau * 3)
        case "nuki":
            return np.minimum(smooth(t / 0.16), smooth((1 - t) / 0.46)) ** 0.6
        case "swell":
            return (np.sin(math.pi * t).clip(0) ** 0.65) * (0.6 + 0.7 * t)
        case _:
            vals = np.array(name.split(","), "f")
            return np.interp(t, np.linspace(0, 1, len(vals)), vals)


def walk(
    d: Document,
    path: np.ndarray,
    cfg: dict,
    color: np.ndarray,
    rng: np.random.Generator,
    *,
    curved: bool,
) -> Stream:
    path = path.copy()
    if path.shape[1] == 2:
        path = np.column_stack((path, np.ones(len(path)), np.zeros((len(path), 2))))
    if cfg["smooth"] and len(path) > 2:
        path[1:-1] = ndi.gaussian_filter1d(path, cfg["smooth"] * 2, axis=0, mode="nearest")[1:-1]
    original = arclength(path)
    delta = np.diff(original, prepend=0)
    if len(path) > 1:
        delta[0] = delta[1]
    speed = delta / (delta + max(1e-6, float(delta.mean())))
    curve = catmull(path) if curved else path
    arc = arclength(curve)
    length = arc[-1]
    # Keep pressure-sensitive tips connected even when approaching subpixel radii.
    n = 1 if length < 1e-6 else 1 + math.ceil(length / max(0.22, cfg["size"] * cfg["spacing"]))
    require(
        n * cfg["count"] <= 100_000, "Stroke too long; increase spacing or split the path", "limit"
    )
    distances = np.linspace(0, length, n)
    pos = resample(curve, distances, arc)
    t = distances / length if length else np.zeros(n)
    angle = (
        np.unwrap(np.arctan2(*np.gradient(pos[:, :2], axis=0).T[::-1])) if n > 1 else np.zeros(n)
    )
    curv = np.gradient(angle) / math.pi if n > 1 else np.zeros(1)
    pressure = pos[:, 2].clip(0, 1)
    if n > 1:
        pressure *= profile(cfg["p"], t)
    tilt = np.hypot(*pos[:, 3:5].T).clip(0, 1)
    repeat = cfg["count"]
    count = n * repeat

    def copies(a):
        return np.repeat(a, repeat)

    env = dict(
        t=copies(t),
        pressure=copies(pressure),
        speed=copies(np.interp(t * original[-1], original, speed)),
        length=copies(distances),
        total=length,
        index=np.arange(count, dtype=float),
        time=copies(distances / 160),
        x=copies(pos[:, 0]),
        y=copies(pos[:, 1]),
        dir=copies(np.degrees(angle)),
        curv=copies(curv),
        rand=rng.random(count),
        size=cfg["size"],
        seed=cfg["seed"],
        tilt=copies(tilt),
        tiltx=copies(pos[:, 3]),
        tilty=copies(pos[:, 4]),
    )
    direction = copies(angle)
    pressure, tilt, t = env["pressure"], env["tilt"], env["t"]
    params = {k: np.full(count, cfg[k], dtype=float) for k in CONTROLS}
    params["size"] *= (1 - cfg["pressure"] * (1 - pressure)) * (1 + cfg["tilt"] * tilt * 0.75)
    params["flow"] *= 1 - cfg["pflow"] * (1 - pressure)
    params["roundness"] *= 1 - cfg["tilt"] * tilt * 0.84
    params["angle"] += cfg["tilt"] * np.degrees(np.arctan2(env["tilty"], env["tiltx"]))
    if cfg["follow"]:
        params["angle"] += env["dir"]
    for key in CONTROLS:
        if "ctl." + key in cfg:
            value = evaluate(cfg["ctl." + key], {**env, "base": cfg[key]}, d.s.signals)
            params[key][:] = np.clip(value, *NUMERIC[key][1:])
        if key == "size":
            env[key] = params[key]
    size = params["size"]
    flow = params["flow"]
    size *= 1 - cfg["jitter"] * rng.random(count)
    flow *= 1 - cfg["jitterflow"] * rng.random(count)
    params["angle"] += cfg["jitterangle"] * rng.uniform(-1, 1, count)
    start, end = values(cfg["taper"], 2)
    if n > 1 and start:
        size *= smooth(t / start)
    if n > 1 and end:
        size *= smooth((1 - t) / end)
    size[:] = np.clip(size, 0, 2048)
    flow[pressure <= 0] = 0
    dx, dy = rng.uniform(-1, 1, (2, count)) * params["scatter"] * size
    x = env["x"] + dx - params["offset"] * np.sin(direction)
    y = env["y"] + dy + params["offset"] * np.cos(direction)
    if snap := cfg["snap"]:
        x, y = (np.floor(x / snap) + 0.5) * snap, (np.floor(y / snap) + 0.5) * snap
    colors = np.broadcast_to(color, (count, 4)).copy()
    if cfg["cgrad"]:
        table = ramp(cfg["cgrad"], d.s.swatches)
        colors[:] = lookup(table, evaluate(cfg["cmap"], {**env, "base": t}, d.s.signals))
    if params["hue"].any():
        colors[:, :3] = hue_shift(colors[:, :3], params["hue"])
    rgb = colors[:, :3]
    rgb += (
        params["sat"][:, None] * (rgb - rgb.mean(axis=1, keepdims=True)) + params["light"][:, None]
    )
    np.clip(colors, 0, 1, out=colors)
    extent = size * 0.72 + 2
    require(
        float(np.sum((extent * 2) ** 2)) <= 240_000_000,
        "Stroke dab area exceeds pass budget; increase spacing",
        "limit",
    )
    bounds = Box(
        math.floor(min(x - extent)),
        math.floor(min(y - extent)),
        math.ceil(max(x + extent)),
        math.ceil(max(y + extent)),
    ).within(d.box)
    matrix = np.stack(
        (
            x,
            y,
            size * 0.5,
            np.radians(params["angle"]),
            params["roundness"].clip(0.025, 1),
            params["hardness"],
            flow,
        ),
        axis=1,
    )
    return Stream(bounds, env, colors, matrix)
