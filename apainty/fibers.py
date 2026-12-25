"""Guide-following ribbons for tapered hair, fibers, grass and calligraphic strokes."""

from __future__ import annotations

import math

import numpy as np

from .color import mix
from .geometry import arclength, catmull, coverage, points, resample, symmetry
from .lighting import BASE_KEYS, base_layer, pass_layer, top_image
from .model import Document
from .registry import command
from .syntax import Call, require, values
from .tiles import Box


def ribbon(path: np.ndarray, width: np.ndarray) -> np.ndarray:
    tangent = np.gradient(path[:, :2], axis=0)
    normal = np.column_stack((-tangent[:, 1], tangent[:, 0]))
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 0.00001)
    offset = normal * width[:, None] * 0.5
    return np.concatenate((path[:, :2] + offset, (path[:, :2] - offset)[::-1]))


def lay(buffer: np.ndarray, box: Box, poly: np.ndarray, color: np.ndarray, amount: float) -> None:
    """Single coverage per filament, independent of point density."""
    area = Box.around(poly, 2).within(box)
    if not area:
        return
    sl = area.slices(box)
    dst = buffer[sl]
    alpha = coverage([poly], area) * amount
    if color.ndim > 1:
        color = color[sl]
    total = dst[..., 3] + alpha * (1 - dst[..., 3])
    dst[..., :3] += (color[..., :3] - dst[..., :3]) * (alpha / np.maximum(total, 1e-8))[..., None]
    dst[..., 3] = total


@command(
    "strands",
    'guides="x,y x,y x,y|..." [count=70 spread=12 wmin=.55 wmax=1.8 sheen=...]',
    f"{BASE_KEYS} guides count spread converge fan wave vary taper wmin wmax alpha var mode sheen sheenamt sheencolor color seed sym",
)
def strands(d: Document, c: Call) -> dict:
    """Comb tapered strands along smooth guides. Optional sheen bands follow painted locks."""
    base = base_layer(d, c)
    count = c.i("count", 70, 1, 1500)
    spread = c.n("spread", 12, 0, 1024)
    converge = c.unit("converge", 0)
    fan = c.n("fan", 0, -1, 4)
    wave = c.n("wave", 1.7, 0, 200)
    vary = c.unit("vary", 0.29)
    taper = c.n("taper", 0.56, 0.03, 4)
    lo = c.n("wmin", 0.55, 0.05, 64)
    hi = c.n("wmax", 1.8, lo, 128)
    opacity = c.unit("alpha", 0.56)
    variation = c.unit("var", 0.24)
    rng = np.random.default_rng(c.i("seed", d.s.seed, 0))
    mode = c.one("mode", "light dark mix", "mix")
    guides = [catmull(points(spec, minimum=2)) for spec in c.get("guides").split("|")]
    mirrors = symmetry(d, c)
    require(
        len(guides) * count * len(mirrors) <= 8000, "Split fibers into smaller batches", "limit"
    )
    all_paths = [guide @ m.T + t for guide in guides for m, t in mirrors]
    area = Box.around(np.concatenate(all_paths), spread * (1 + max(fan, 0)) + wave + hi + 2).within(
        d.box
    )
    require(area, "Guides outside of canvas")
    stack = top_image(d, base, area)
    if "color" in c.opts:
        stack[..., :3] = d.color(c.get("color"))[:3]
    if "sheen" in c.opts:
        x, y = area.grid()
        band = np.zeros(area.shape, "f")
        for spec in c.get("sheen").split("|"):
            cx, cy, rx, ry = values(spec, 4, "sheen")
            require(rx > 0 and ry > 0, "Positive sheen radii required")
            band = np.maximum(band, np.exp(-(((x - cx) / rx) ** 2) - ((y - cy) / ry) ** 2))
        stack[..., :3] = mix(
            stack[..., :3],
            d.color(c.get("sheencolor", "#fff4cd"))[:3],
            band[..., None] * c.unit("sheenamt", 0.8),
        )
    tones = np.zeros(area.shape, "f")
    coverage_sum = np.zeros_like(tones)
    for path in all_paths:
        arc = arclength(path)
        require(arc[-1] > 0, "Guide needs distinct points")
        u = np.linspace(0, 1, int(np.clip(arc[-1] / 5, 12, 180)))
        for _ in range(count):
            a, b = rng.uniform(0, 0.46 * vary, 2)
            t = a + u * (1 - a - b)
            center = resample(path, t * arc[-1], arc)
            tangent = np.gradient(center, axis=0)
            normal = np.column_stack((-tangent[:, 1], tangent[:, 0]))
            normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-6)
            shift = spread * rng.uniform(-1, 1) * (1 + fan * t) * (1 - converge * (1 - t))
            shift += wave * np.sin(t * math.tau * rng.uniform(0.6, 2.7) + rng.uniform(0, 6.28))
            w = rng.uniform(lo, hi) * np.sin(math.pi * u).clip(0) ** taper
            poly = ribbon(center + shift[:, None] * normal, w)
            bounds = Box.around(poly).within(area)
            if not bounds:
                continue
            sl = bounds.slices(area)
            weight = coverage([poly], bounds) * rng.uniform(0.4, 1) * opacity
            tone = rng.uniform(0.18, 1) * (
                1 if mode == "light" or (mode == "mix" and rng.random() < 0.52) else -1
            )
            coverage_sum[sl] += weight * (1 - coverage_sum[sl])
            tones[sl] = mix(tones[sl], tone, weight / np.maximum(coverage_sum[sl], 1e-7))
    t = tones[..., None]
    target = np.where(t > 0, np.array([1, 0.96, 0.86], "f"), np.array([0.06, 0.03, 0.13], "f"))
    rgb = mix(stack[..., :3], target, np.abs(t) * variation)
    layer = pass_layer(d, c, base, area, c.get("name", "Fibers"), rgb, coverage_sum)
    return {"created": [layer.id], "strands": count * len(all_paths)}
