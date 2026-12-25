"""Construction landmarks and local, scalable portrait studies. No bitmap assets."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import ndimage as ndi

from .color import mix, over, smooth
from .fibers import lay, ribbon
from .geometry import catmull, coverage, rotate
from .lighting import BASE_KEYS, base_layer, pass_layer
from .model import Document
from .registry import command
from .render import source
from .syntax import Call, pair, require
from .tiles import Box

FACE_KEYS = "top chin cx w style tilt yaw"
# Width/height, orbital line, eye width, nose, mouth, lower jaw breadth.
RATIOS = {
    "anime": (0.808, 0.584, 0.245, 0.737, 0.835, 0.29),
    "chibi": (0.935, 0.64, 0.28, 0.775, 0.852, 0.35),
    "realistic": (0.746, 0.512, 0.193, 0.711, 0.822, 0.348),
    "kpop": (0.733, 0.538, 0.206, 0.707, 0.817, 0.30),
}


@dataclass(frozen=True)
class Head:
    center: np.ndarray
    matrix: np.ndarray
    width: float
    height: float
    yaw: float
    ratios: tuple

    def at(self, x: float, y: float) -> np.ndarray:
        turn = self.yaw * max(0, 1 - abs(x) * 2) * math.sin(y * math.pi)
        return self.center + self.matrix @ np.array(
            [(x + turn) * self.width, (y - 0.5) * self.height]
        )

    def outline(self) -> np.ndarray:
        jaw = self.ratios[-1]
        half = [
            (0, 0),
            (0.26, 0.046),
            (0.435, 0.178),
            (0.50, 0.39),
            (0.474, 0.606),
            (0.416, 0.746),
            (jaw, 0.843),
            (0.135, 0.97),
            (0, 1),
        ]
        knots = [self.at(x, y) for x, y in half] + [self.at(-x, y) for x, y in half[-2:0:-1]]
        return catmull(np.array(knots), True)


def head(d: Document, c: Call) -> Head:
    top, chin = c.n("top"), c.n("chin")
    height = chin - top
    require(10 <= height <= 16384, "chin must be 10..16384 below top")
    ratios = RATIOS[c.one("style", "anime chibi realistic kpop", "anime")]
    width = c.n("w", height * ratios[0], 8, 16384)
    return Head(
        np.array([c.n("cx", d.box.w / 2), (top + chin) * 0.5]),
        rotate(c.n("tilt", 0)),
        width,
        height,
        c.n("yaw", 0, -1, 1) * 0.22,
        ratios,
    )


def _path(points: np.ndarray) -> str:
    return "M" + " ".join(f"{x:.2f},{y:.2f}" for x, y in points) + "Z"


@command(
    "face",
    "top=Y chin=Y [cx= w= style=anime|chibi|realistic|kpop guide=1]",
    f"{FACE_KEYS} guide color",
)
def face(d: Document, c: Call) -> dict:
    """Report landmarks and silhouette coordinates; optionally paint a removable construction layer."""
    h = head(d, c)
    _, eyes, width, nose, mouth, _ = h.ratios

    def pt(x, y):
        return h.at(x, y).round(2).tolist()

    outline = h.outline()
    neck = np.array(
        [
            h.at(x, y)
            for x, y in [
                (-0.178, 0.84),
                (-0.17, 1.07),
                (-0.36, 1.15),
                (-0.8, 1.23),
                (-0.97, 1.4),
                (0.97, 1.4),
                (0.8, 1.23),
                (0.36, 1.15),
                (0.17, 1.07),
                (0.178, 0.84),
            ]
        ]
    )
    result = {
        "outline": _path(outline[::3]),
        "neck": _path(neck),
        "chin": pt(0, 1),
        "hairline": pt(0, 0.22),
        "shoulder_y": pt(0, 1.23)[1],
        "nose": {
            "bridge": pt(0, eyes - 0.036),
            "tip": pt(0, nose),
            "base": pt(0, nose + 0.036),
            "nostrils": [pt(-0.073, nose + 0.023), pt(0.073, nose + 0.023)],
        },
        "mouth": {
            "left": pt(-0.145, mouth - 0.008),
            "center": pt(0, mouth),
            "right": pt(0.145, mouth - 0.008),
            "lower_lip": pt(0, mouth + 0.035),
        },
    }
    for side, sign in [("l", -1), ("r", 1)]:
        result[side] = {
            "eye": pt(sign * 0.212, eyes),
            "w": round(h.width * width * (1 + sign * h.yaw * 0.36), 2),
            "inner": pt(sign * (0.212 - width / 2), eyes + 0.009),
            "outer": pt(sign * (0.212 + width / 2), eyes - 0.013),
            "brow": [
                pt(sign * 0.085, eyes - 0.078),
                pt(sign * 0.239, eyes - 0.109),
                pt(sign * 0.37, eyes - 0.077),
            ],
            "ear": pt(sign * 0.48, eyes + 0.085),
            "jaw": pt(sign * h.ratios[-1], 0.843),
        }
    if c.b("guide"):
        node = d.add("Construction", opacity=0.62)
        lines = [outline, neck, np.array([h.at(0, 0), h.at(0, 1)])]
        for y in (eyes, eyes - 0.09, nose, mouth):
            lines.append(np.array([h.at(-0.5, y), h.at(0.5, y)]))
        for key in ("l", "r"):
            lines.append(np.array(result[key]["brow"]))
        d.paint(
            Call("guide", (), {}),
            d.box,
            d.color(c.get("color", "#4688ec")),
            coverage(lines, d.box, width=1.3),
        )
        result["guide"] = node.id
    return result


@command(
    "contour",
    "top=Y chin=Y [layer=Skin style= dir=135 strength=.8]",
    f"{FACE_KEYS} {BASE_KEYS} dir strength side",
)
def contour(d: Document, c: Call) -> dict:
    """Model orbital sockets, bridge, cheekbones and lips on two clipped paint layers."""
    h = head(d, c)
    base = base_layer(d, c)
    box = Box.around(h.outline(), 2).within(d.box)
    require(box, "Face outside canvas")
    _, eye, _, nose, mouth, _ = h.ratios
    x, y = box.grid()
    m = h.matrix
    u = (
        (x - float(h.center[0])) * float(m[0, 0]) + (y - float(h.center[1])) * float(m[1, 0])
    ) / h.width
    v = (
        (x - float(h.center[0])) * float(m[0, 1]) + (y - float(h.center[1])) * float(m[1, 1])
    ) / h.height + 0.5
    u -= h.yaw * np.cos(u * math.pi) * np.sin(v * math.pi)
    sign = 1 if math.cos(math.radians(c.n("dir", 135))) < 0 else -1

    def dab(cx, cy, rx, ry, skew=0):
        return np.exp(-(((u - cx - skew * (v - cy)) / rx) ** 2) - ((v - cy) / ry) ** 2)

    shade = (
        dab(sign * 0.078, nose - 0.046, 0.052, 0.095, sign * 0.39) * 0.68
        + dab(sign * 0.019, nose + 0.035, 0.09, 0.019) * 0.74
    )
    shade += 0.64 * dab(sign * 0.034, nose + 0.049, 0.048, 0.046, -sign * 0.12) + 0.55 * dab(
        0, mouth + 0.061, 0.104, 0.023
    )
    shade += 0.5 * dab(0, mouth - 0.014, 0.126, 0.017) + 0.27 * dab(
        sign * 0.02, mouth - 0.045, 0.023, 0.028
    )
    shade += smooth(0.5 + u * sign) * c.unit("side", 0.45)
    light = 0.74 * dab(-sign * 0.031, nose - 0.054, 0.038, 0.114) + dab(
        -sign * 0.01, nose, 0.043, 0.024
    )
    light += 0.54 * dab(-sign * 0.102, 0.37, 0.19, 0.12) + 0.58 * dab(
        -sign * 0.027, 0.929, 0.105, 0.046
    )
    for side in (-1, 1):
        shade += dab(side * 0.205, eye - 0.036, 0.164, 0.063, -side * 0.26) * 0.65
        shade += (
            dab(side * 0.212, eye + 0.05, 0.119, 0.03) * 0.28
            + dab(side * 0.401, eye + 0.16, 0.106, 0.183, -side * 0.31) * 0.47
        )
        shade += dab(side * 0.06, nose + 0.022, 0.021, 0.009) * 0.89
        light += dab(side * 0.23, eye + 0.112, 0.123, 0.052, -side * 0.38) * (
            0.63 if side != sign else 0.31
        )
        light += dab(side * 0.183, eye - 0.114, 0.139, 0.028) * 0.25
    strength = c.n("strength", 0.8, 0, 3)
    rgb = source(d, base, box)[..., :3]
    dark = mix(rgb, np.array([0.32, 0.074, 0.13], "f"), 0.64)
    lit = mix(rgb, np.array([1, 0.965, 0.868], "f"), 0.82)
    name = c.get("name", "Contour")
    layers = [
        pass_layer(d, c, base, box, name + " shade", dark, (1 - np.exp(-shade)) * strength),
        pass_layer(d, c, base, box, name + " light", lit, (1 - np.exp(-light)) * strength),
    ]
    return {"created": [node.id for node in layers]}


@command(
    "brow",
    "inner=x,y peak=x,y outer=x,y [thick= color= density=1 hair=.85]",
    "inner peak outer thick tail color soft density hair seed layer mask opacity",
)
def brow(d: Document, c: Call) -> None:
    """A powdered bed and individual tapered hairs along a three-point arch."""
    knots = np.array([c.point(k) for k in ("inner", "peak", "outer")])
    span = float(np.linalg.norm(knots[-1] - knots[0]))
    require(2 < span < 4096, "Brow needs distinct endpoints")
    thick = c.n("thick", span * 0.145, 0.2, 512)
    box = Box.around(knots, thick * 2 + 4).within(d.box)
    require(box, "Brow outside canvas")
    color = d.color(c.get("color", "#513332"))
    tail = c.unit("tail", 1)
    rng = np.random.default_rng(c.i("seed", d.s.seed, 0))
    t = np.linspace(0, 1, 60)
    mid = catmull(knots)
    center = np.stack([np.interp(t, np.linspace(0, 1, len(mid)), a) for a in mid.T], axis=1)
    profile = thick * (0.32 + 0.79 * np.sin(math.pi * t) ** 0.58) * (1 - 0.95 * t**2.1 * tail)
    filled = coverage([ribbon(center, profile)], box)
    d.paint(
        c,
        box,
        color,
        ndi.gaussian_filter(filled, max(0.4, thick * 0.12))
        * c.unit("soft", 0.56)
        * c.unit("opacity"),
    )
    ink = np.zeros((*box.shape, 4), "f")
    for _ in range(round(span * c.n("density", 1, 0, 6) * 1.48)):
        i = int(rng.integers(0, len(t) - 2))
        start = center[i] + [0, profile[i] * rng.uniform(-0.1, 0.65)]
        end = center[min(59, i + int(5 + 9 * t[i]))] + [0, -profile[i] * rng.uniform(0.2, 0.61)]
        path = catmull(np.array([start, mix(start, end, 0.53) - [0, thick * 0.145], end]))
        hair = c.n("hair", 0.86, 0.1, 16) * rng.uniform(0.6, 1.35)
        lay(
            ink,
            box,
            ribbon(path, hair * np.linspace(1, 0.05, len(path))),
            color * rng.uniform(0.72, 1.32),
            rng.uniform(0.42, 0.92),
        )
    d.paint(c, box, ink, c.unit("opacity"))


@command(
    "eye",
    "x,y w=px [style=anime|real side=l|r color=#41849b look=0,0]",
    "w style side color skin lash look lw lashlen tilt open iris pupil hi light seed layer mask opacity",
    (1, 1),
)
def eye(d: Document, c: Call) -> None:
    """Local lid curves, polar iris fibers, corneal reflections, waterline and lash flicks."""
    cx, cy = pair(c.args[0])
    w = c.n("w", None, 4, 4096)
    real = c.one("style", "anime real", "anime") == "real"
    sign = 1 if c.one("side", "l r", "l") == "l" else -1
    opening = c.n("open", 1, 0.04, 2)
    left, top = round(cx - w), round(cy - w)
    box = Box(left, top, left + math.ceil(2 * w), top + math.ceil(2 * w)).within(d.box)
    require(box, "Eye outside canvas")
    ink = np.zeros((*box.shape, 4), "f")
    x, y = box.grid()
    angle = math.radians(c.n("tilt", 5))
    a, b = math.cos(angle), math.sin(angle)
    u = sign * ((x - cx) * a + (y - cy) * b * sign) / w
    v = ((y - cy) * a - (x - cx) * b * sign) / w
    rise = (0.175 if real else 0.274) * opening
    fall = (0.113 if real else 0.209) * opening

    def lids(t):
        envelope = np.maximum(0, 1 - (2 * t) ** 2)
        return -rise * envelope**0.78 * (1 - 0.4 * t), fall * envelope**0.95 * (1 + 0.28 * t)

    upper, lower = lids(u)

    def edge(distance):
        return np.clip(0.5 + w * distance, 0, 1)

    def bell(distance, width):
        return np.exp(-((distance / max(0.0001, width)) ** 2))

    def glint(x, y, rx, ry):
        return np.exp(-(((u - x) / rx) ** 2) - ((v - y) / ry) ** 2)

    def daub(color, amount):
        nonlocal ink
        src = np.empty_like(ink)
        src[..., :3] = np.clip(color[..., :3], 0, 1)
        src[..., 3] = 1
        ink = over(ink, src, np.clip(amount, 0, 1))

    lash = d.color(c.get("lash", "#291928" if not real else "#341c20"))[:3]
    skin = d.color(c.get("skin", "#efb399"))[:3]
    base = d.color(c.get("color", "#3984b4"))[:3]
    width = c.n("lw", 1, 0.1, 4)
    gate = smooth((0.505 - abs(u)) / 0.09)
    sclera = edge(np.minimum.reduce([v - upper, lower - v, 0.5 - abs(u)]))
    daub(
        skin * [0.64, 0.42, 0.51],
        (0.43 * bell(v - upper, 0.098) + 0.25 * bell(v - lower, 0.096)) * gate,
    )
    daub(skin * [0.58, 0.31, 0.34], bell(v - upper + 0.073, 0.011) * gate * 0.56)
    white = (
        np.array([1.0, 0.973, 0.963], "f")
        - (0.18 * bell(upper - v, rise * 0.67) + 0.15 * (u * 2) ** 2)[..., None]
    )
    daub(white, sclera)
    look = np.array(c.point("look", (0, 0)))
    require(max(abs(look)) <= 1, "look=x,y in -1..1")
    ix, iy = look[0] * 0.235 * sign, look[1] * 0.115 - 0.025
    r = (0.181 if real else 0.24) * c.n("iris", 1, 0.1, 2)
    du, dv = (u - ix) / r, (v - iy) / (r * (1 if real else 1.14))
    rad = np.hypot(du, dv)
    theta = np.arctan2(dv, du)
    iris = sclera * edge((1 - rad) * r)
    rng = np.random.default_rng(c.i("seed", d.s.seed, 0))
    fiber = (
        sum(
            np.sin(theta * i + rad * rng.uniform(2, 6) + rng.uniform(0, 6.28))
            for i in (31, 51, 73, 125, 169)
        )
        * 0.057
    )
    val = 0.58 + np.clip(dv, -1, 1) * 0.55 + 0.26 * bell(rad - 0.65, 0.25) + fiber
    body = (
        base * val[..., None]
        + np.array([0.18, 0.114, 0.061], "f") * bell(rad - 0.42, 0.165)[..., None]
    )
    body = mix(body, lash, smooth((rad - 0.8) / 0.19)[..., None])
    daub(body, iris)
    pupil = (0.418 if real else 0.46) * c.n("pupil", 1, 0, 2)
    daub(lash * 0.41, iris * edge((pupil - rad) * r))
    daub(lash * 0.63, sclera * bell(v - upper, 0.055) * 0.76)
    daub(skin * [0.9, 0.56, 0.62], glint(0.452, 0.006, 0.074, 0.03) * sclera * 0.78)
    daub(np.array([1, 0.92, 0.85]), gate * bell(v - lower - 0.005, 0.008) * 0.81)
    top_width = (0.036 if real else 0.067) * width * np.clip(1 - 1.4 * u, 0.16, 1.4)
    daub(lash, gate * edge(np.minimum(v - upper + top_width * 0.84, upper - v + top_width * 0.16)))
    daub(lash, bell(v - lower - 0.015, 0.008 * width) * gate * np.clip(0.49 - u, 0, 1))
    light = math.radians(c.n("light", 135))
    tx, ty = math.cos(light) * sign, -math.sin(light)
    hi = c.unit("hi", 1)
    highlight = glint(ix + tx * r * 0.52, iy + ty * r * 0.52, r * 0.38, r * 0.24)
    daub(np.array([0.76, 0.91, 1]), sclera * hi * highlight * 0.62)
    daub(
        np.ones(3),
        hi
        * sclera
        * (
            smooth((highlight - 0.69) * 7)
            + glint(ix - tx * r * 0.38, iy - ty * r * 0.62, r * 0.115, r * 0.105)
        ),
    )
    if not real:
        daub(np.array([0.94, 1, 0.86]), iris * glint(ix, iy + r * 0.78, r * 0.45, r * 0.18) * 0.72)
    count = 26 if real else 6
    length = c.n("lashlen", 1, 0, 3)
    for i in range(count):
        t = i / count
        x0 = -0.472 + t * (0.8 if real else 0.35)
        y0 = lids(x0)[0]
        span = length * (1 - t * 0.83) * rng.uniform(0.77, 1.22)
        if not span:
            continue
        local = np.array(
            [
                [x0, y0],
                [x0 - 0.071 * span, y0 - 0.032 * span],
                [x0 - 0.137 * span, y0 - (0.125 if real else 0.142) * span],
            ]
        )
        line = catmull(local)
        line[:, 0] *= sign
        path = line @ rotate(math.degrees(angle) * sign).T * w + [cx, cy]
        width_px = (0.012 if real else 0.044) * width * w * (1 - t * 0.55)
        lay(
            ink,
            box,
            ribbon(path, np.linspace(width_px, 0.02, len(path))),
            lash,
            0.83 if real else 1,
        )
    d.paint(c, box, ink, c.unit("opacity"))
