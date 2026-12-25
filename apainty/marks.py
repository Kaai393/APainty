"""Dab rasterization. Accumulate a private stroke first; apply opacity exactly once."""

from __future__ import annotations

import math

import numpy as np

from .color import luma, mix, over
from .effects import process, remap
from .media import Reservoir, grain, water
from .model import Document
from .render import sample
from .signals import evaluate
from .syntax import Call, pair, parse, require
from .tiles import Box
from .trajectory import Stream


def tip_distance(u: np.ndarray, v: np.ndarray, cfg: dict) -> np.ndarray:
    kind = cfg["tip"]
    if kind == "square":
        return np.maximum(abs(u), abs(v))
    if kind == "diamond":
        return abs(u) + abs(v)
    if kind == "cross":
        return np.minimum(np.maximum(abs(u) * 3, abs(v)), np.maximum(abs(u), abs(v) * 3))
    if kind == "spark":
        return (np.sqrt(abs(u)) + np.sqrt(abs(v))) ** 2
    if kind == "droplet":
        return np.hypot(u / (0.65 + 0.32 * v), v)
    r = np.hypot(u, v)
    if kind == "round":
        return r
    if kind == "ring":
        return abs(r - 0.78) / 0.22
    theta = np.arctan2(v, u)
    if kind == "blob":
        return r / (0.79 + 0.11 * np.sin(theta * 5) + 0.09 * np.cos(theta * 7))
    n = 3 if kind == "triangle" else cfg["sides"]
    sector = math.tau / n
    theta = (theta + math.pi / 2) % sector - sector / 2
    if kind == "star":
        return r * (
            np.cos(theta) / cfg["inner"]
            + np.abs(np.sin(theta))
            * (1 - math.cos(sector / 2) / cfg["inner"])
            / math.sin(sector / 2)
        )
    return r * np.cos(theta) / math.cos(math.pi / n)


def finish(cov: np.ndarray, box: Box, cfg: dict) -> None:
    pattern = cfg["pattern"]
    x, y = box.grid()
    if pattern != "none":
        theta = math.radians(cfg["pangle"])
        c, s = math.cos(theta) / cfg["pscale"], math.sin(theta) / cfg["pscale"]
        u, v = x * c + y * s, y * c - x * s
        a, b = abs(u % 1 - 0.5) * 2, abs(v % 1 - 0.5) * 2
        match pattern:
            case "stripes" | "hatch":
                val = a
            case "crosshatch" | "grid":
                val = np.minimum(a, b)
            case "dots":
                val = np.hypot(a, b) / 1.4142
            case "cells":
                val = np.maximum(a, b)
            case "checker":
                val = (np.floor(u) + np.floor(v)) % 2
            case "waves":
                val = 2 * abs((u + 0.25 * np.sin(v * math.pi)) % 1 - 0.5)
            case "rings":
                val = np.hypot(u, v) % 1
            case "noise":
                val = np.sin(x * 19.17 + y * 76.35) * 43859 % 1
            case _:
                bayer = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]])
                val = (bayer[y.astype(int) % 4, x.astype(int) % 4] + 0.5) / 16
        threshold = cfg["pmode"] == "threshold"
        feature = np.clip(((cov if threshold else cfg["pduty"]) - val) * cfg["pscale"] + 0.5, 0, 1)
        cov[:] = mix(cov, feature * (cov > 0) if threshold else cov * feature, cfg["pamount"])
    steps = max(1, cfg["levels"] - 1)
    if cfg["dither"]:
        cov += (cov > 0) * ((x * 0.75487766 + y * 0.56984029) % 1 - 0.5) * cfg["dither"] / steps
    if cfg["levels"] > 1 or cfg["dither"]:
        cov[:] = np.rint(cov * steps) / steps
    np.clip(cov, 0, 1, out=cov)


def _effect(
    d: Document,
    cfg: dict,
    c: Call,
    box: Box,
    cov: np.ndarray,
    stream: Stream,
    field: np.ndarray | None,
) -> None:
    layer, key = d.target(c)
    mode = cfg["mode"]
    if mode == "clone":
        require(bool(cfg["clone"]) != bool(cfg["cloneoff"]), "Use clone=sx,sy or cloneoff=dx,dy")
        offset = (
            pair(cfg["cloneoff"])
            if cfg["cloneoff"]
            else np.asarray(pair(cfg["clone"])) - stream.values[0, :2]
        )
        delta = tuple(map(round, offset))
        source = sample(d, cfg["sample"], box.shift(*delta), layer.id)
        d.paint(c, box, source, cov, mode=cfg["blend"])
        return
    if mode == "filter":
        calls = parse("filter " + cfg["fx"])
        require(
            len(calls) == 1 and len(calls[0].args) == 1, 'fx="blur radius=3" expects one filter'
        )
        fx = calls[0]
    else:
        fx = Call("filter", (mode,), {})
    # Filter with a halo, so the brush envelope never becomes a hard sampling edge.
    pad = int(cfg["size"]) if mode == "liquify" else math.ceil(fx.n("radius", 15, 0, 512) * 3)
    region = box.pad(pad).within(d.box)
    image = d.planes[key].read(region)
    if image.ndim == 2:
        image = np.stack((image, image, image, np.ones_like(image)), axis=-1)
    if mode == "liquify":
        assert field is not None
        x, y = box.grid()
        offset = np.clip(field, -pad, pad) * cfg["distort"]
        result = remap(image, x - region.x - offset[..., 0], y - region.y - offset[..., 1])
    elif mode in ("dodge", "burn", "saturate"):
        result = image[box.slices(region)].copy()
        rgb = result[..., :3]
        if mode == "saturate":
            rgb[:] = mix(luma(rgb)[..., None], rgb, 1.6)
        elif mode == "dodge":
            rgb[:] = 1 - (1 - rgb) ** 1.6
        else:
            rgb[:] = rgb**1.6
        np.clip(result, 0, 1, out=result)
    else:
        result = process(d, fx, image, region)[box.slices(region)]
    d.paint(c, box, result, cov, replace=True)


def raster(d: Document, c: Call, cfg: dict, stream: Stream, rng: np.random.Generator) -> None:
    layer, key = d.target(c)
    box = stream.bounds
    if not box:
        return
    mode = cfg["mode"]
    wet = mode in ("mix", "bristle", "knife", "smudge")
    effect = not wet and mode not in ("paint", "erase")
    buffer = np.zeros((*box.shape, 4), "f")
    cov = buffer[..., 3]
    field = np.zeros((*box.shape, 2), "f") if mode == "liquify" else None
    material = Reservoir(cfg, stream.colors[0], rng) if wet else None
    canvas = sample(d, cfg["sample"], box, layer.id) if wet else None
    if cfg["cpick"] != "off":
        ref = sample(d, cfg["csrc"], box, layer.id)
        xy = stream.values[:, :2].astype(int)
        picked = ref[(xy[:, 1] - box.y).clip(0, box.h - 1), (xy[:, 0] - box.x).clip(0, box.w - 1)]
        stream.colors[:] = picked if cfg["cpick"] == "dab" else picked[0]
    paper = grain(box, d.s.texture) if cfg["grain"] or cfg["granul"] else None
    raised = cfg["thick"] or (mode == "knife" and layer.height in d.planes)
    depth = np.zeros(box.shape, "f") if raised else None
    prior = (
        d.planes[layer.height].read(box) if mode == "knife" and layer.height in d.planes else 0.0
    )
    last = stream.values[0, :2]
    for i, (cx, cy, r, angle, ratio, hardness, flow) in enumerate(stream.values.tolist()):
        if flow <= 0 or r <= 0:
            continue
        pad = r * 1.42 + 1
        part = Box(
            math.floor(cx - pad), math.floor(cy - pad), math.ceil(cx + pad), math.ceil(cy + pad)
        ).within(box)
        if not part:
            continue
        sl = part.slices(box)
        x, y = part.grid()
        dx, dy = x - cx, y - cy
        a, b = math.cos(angle), math.sin(angle)
        denom = max(0.04, r)
        u, v = (dx * a + dy * b) / denom, (dy * a - dx * b) / max(0.04, r * ratio)
        dist = tip_distance(u, v, cfg)
        if cfg["aa"]:
            transition = max(1 - hardness, 0.9 / max(r * ratio, 0.3))
            alpha = np.clip(
                (1 - dist) / transition + max(0, 0.5 - (1 - hardness) / (2 * transition)), 0, 1
            )
            if hardness < 0.92:
                alpha *= alpha * (3 - 2 * alpha)
            alpha *= min(1, r * 2)
        else:
            alpha = (dist <= 1).astype("f")
        if cfg["shade"]:
            env = {k: v[i] if isinstance(v, np.ndarray) else v for k, v in stream.signals.items()}
            env.update(x=x, y=y, u=u, v=v, r=dist, th=np.arctan2(v, u), base=1.0)
            alpha *= evaluate(cfg["shade"], env, d.s.signals).clip(0, 1)
        if cfg["grain"]:
            assert paper is not None
            alpha *= mix(1.0, paper[sl], cfg["grain"])
        col = stream.colors[i]
        alpha *= flow * col[3]
        rgb = col[:3]
        ridge: float | np.ndarray = 1.0
        ink = buffer[sl]
        old = ink[..., 3]
        if material is not None:
            assert canvas is not None
            under = over(canvas[sl], ink)
            # A lane follows the gesture, not the rotating footprint. Project the
            # elliptical support onto the direction normal to the current tangent.
            heading = math.radians(stream.signals["dir"][i])
            projected = math.hypot(math.sin(angle - heading), ratio * math.cos(angle - heading))
            across = (dy * math.cos(heading) - dx * math.sin(heading)) / max(0.04, r * projected)
            rgb, ridge = material.deposit(under, across, alpha, col)
        if field is not None:
            match cfg["liq"]:
                case "push":
                    delta = stream.values[i, :2] - last
                case "twirl" | "twirlccw":
                    delta = np.stack(np.broadcast_arrays(-dy, dx), axis=-1) * (
                        0.21 if cfg["liq"] == "twirl" else -0.21
                    )
                case "crystals":
                    delta = rng.uniform(-r * 0.18, r * 0.18, (*part.shape, 2))
                case _:
                    delta = np.stack(np.broadcast_arrays(dx, dy), axis=-1) * (
                        0.21 if cfg["liq"] == "expand" else -0.21
                    )
            field[sl] += alpha[..., None] * delta
        last = stream.values[i, :2]
        if depth is not None:
            depth[sl] += alpha * cfg["thick"] * ridge * (1 - cfg["thin"]) * 0.35
        if cfg["build"] == "max":
            delta = np.maximum(0, alpha - old)
            total = old + delta
            incoming = delta
        elif cfg["build"] == "add":
            total = np.minimum(1, old + alpha)
            incoming = total - old
        else:
            total = old + (1 - old) * alpha
            incoming = alpha
        if not effect:
            ink[..., :3] += (rgb - ink[..., :3]) * (incoming / np.maximum(total, 1e-7))[..., None]
        old[:] = total
    if cfg["wet"] or cfg["granul"] or cfg["bloom"]:
        water(cov, cfg, paper if paper is not None else np.ones_like(cov), rng)
    finish(cov, box, cfg)
    if effect:
        _effect(d, cfg, c, box, cov * cfg["opacity"], stream, field)
        return
    height = depth if depth is not None else 0.0
    if mode == "knife":
        height = height - prior * cfg["flat"]
    d.paint(
        c,
        box,
        buffer,
        cfg["opacity"],
        mode="erase" if mode == "erase" else cfg["blend"],
        height=height,
    )
