"""Paths are transient pen trajectories, not scene objects. Coordinates refer to pixel edges."""

from __future__ import annotations

import math
import re

import aggdraw
import numpy as np
from PIL import Image

from .model import Document
from .syntax import Call, known, number, require, values
from .tiles import Box

MAX_POINTS = 100_000


def points(spec: str, *, pen: bool = False, minimum: int = 1) -> np.ndarray:
    rows = spec.split()
    require(
        minimum <= len(rows) <= MAX_POINTS,
        f'Expected {minimum}..{MAX_POINTS} points: "x,y x,y ..."',
    )
    seq = []
    for row in rows:
        nums = values(row, (2, 3, 5) if pen else 2, "point")
        if len(nums) > 2:
            require(
                0 <= nums[2] <= 1 and all(abs(x) <= 1 for x in nums[3:]),
                "Pressure 0..1, tilt axes -1..1",
            )
        seq.append((*nums, *(1.0, 0.0, 0.0)[len(nums) - 2 :]) if pen else nums)
    return np.array(seq, dtype=float)


def catmull(path: np.ndarray, closed: bool = False) -> np.ndarray:
    if len(path) < 3:
        return path
    data = np.vstack((path[-1], path, path[:2])) if closed else np.vstack((path[0], path, path[-1]))
    a, b, c, e = (data[i : len(data) - 3 + i] for i in range(4))
    length = np.linalg.norm(c[:, :2] - b[:, :2], axis=1)
    steps = np.clip(np.ceil(np.sqrt(length) * 1.6), 3, 128).astype(int)
    require(steps.sum() <= MAX_POINTS, "Too many curve segments", "limit")
    idx = np.repeat(np.arange(len(steps)), steps)
    t = ((np.arange(len(idx)) - (np.cumsum(steps) - steps)[idx]) / steps[idx])[:, None]
    m, n = 0.5 * (c - a), 0.5 * (e - b)
    curve = b[idx] + t * (
        m[idx] + t * ((3 * (c - b) - 2 * m - n)[idx] + t * (2 * (b - c) + m + n)[idx])
    )
    result = np.vstack((curve, c[-1]))
    if path.shape[1] > 2:
        result[:, 2] = np.clip(result[:, 2], 0, 1)
    return result


def resample(path: np.ndarray, distances: np.ndarray, arc: np.ndarray | None = None) -> np.ndarray:
    if arc is None:
        arc = arclength(path)
    return np.stack([np.interp(distances, arc, axis) for axis in path.T], axis=1)


def arclength(path: np.ndarray) -> np.ndarray:
    return np.r_[0, np.cumsum(np.linalg.norm(np.diff(path[:, :2], axis=0), axis=1))]


def _arc(start: np.ndarray, end: np.ndarray, args: list[float]) -> np.ndarray:
    rx, ry, angle, large, forward = args[:5]
    require(large in (0, 1) and forward in (0, 1), "Arc flags must be 0 or 1")
    if not rx or not ry or np.array_equal(start, end):
        return end[None, :]
    r = np.abs([rx, ry])
    a = math.radians(angle)
    rot = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    v = ((start - end) * 0.5 @ rot) / r
    scale = max(1.0, float(np.linalg.norm(v)))
    v /= scale
    r *= scale
    delta = np.array([v[1], -v[0]]) * math.sqrt(max(0, 1 / max(1e-30, v @ v) - 1))
    if large == forward:
        delta = -delta
    center = (start + end) * 0.5 + (delta * r) @ rot.T
    start_angle = math.atan2(*(v - delta)[::-1])
    sweep = (math.atan2(*(-v - delta)[::-1]) - start_angle) % math.tau
    if not forward:
        sweep -= math.tau
    n = int(np.clip(abs(sweep) * math.sqrt(r.max() * 2), 4, 1024))
    angles = np.linspace(start_angle, start_angle + sweep, n + 1)[1:]
    return center + np.stack((np.cos(angles), np.sin(angles)), axis=1) * r @ rot.T


_TOKEN = re.compile(r"[MLHVCSQTAZmlhvcsqtaz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_COUNTS = dict(M=2, L=2, H=1, V=1, C=6, S=4, Q=4, T=2, A=7)


def svg(text: str) -> list[np.ndarray]:
    """Flatten absolute and relative M L H V C S Q T A Z, including repeated tuples."""
    tokens = _TOKEN.findall(text)
    require(
        tokens and tokens[0] in ("M", "m") and not _TOKEN.sub("", text).strip(" \t,"),
        "Expected an SVG path beginning with M",
    )
    out: list[np.ndarray] = []
    parts: list[np.ndarray] = []
    pos = first = ctrl = np.zeros(2)
    command = prev = ""
    i = total = 0
    while i < len(tokens):
        if tokens[i].isalpha():
            command = tokens[i]
            i += 1
        op = command.upper()
        if op == "Z":
            require(parts, "Unexpected Z")
            parts.append(first[None, :])
            pos = first
            command, prev = "", op
            continue
        require(op in _COUNTS, "Expected another SVG command")
        n = _COUNTS[op]
        require(i + n <= len(tokens), f"{command} expects {n} coordinates")
        args = [number(t, "path coordinate") for t in tokens[i : i + n]]
        i += n
        delta = pos if command.islower() else np.zeros(2)
        end = np.array(args[-2:]) + delta
        if op == "H":
            end = np.array([end[0], pos[1]])
        if op == "V":
            end = np.array([pos[0], end[1]])
        if op == "M":
            if parts:
                out.append(np.concatenate(parts))
            parts = []
            first = end
            command = "l" if command == "m" else "L"
        if op in ("C", "S", "Q", "T"):
            cubic = op in ("C", "S")
            if op in ("S", "T"):
                reflects = prev in (("C", "S") if cubic else ("Q", "T"))
                c1 = 2 * pos - ctrl if reflects else pos
            else:
                c1 = np.array(args[:2]) + delta
            ctrl = np.array(args[-4:-2]) + delta if cubic else c1
            length = np.linalg.norm(np.diff([pos, c1, ctrl, end], axis=0), axis=1).sum()
            t = np.linspace(0, 1, int(np.clip(2 * math.sqrt(length), 4, 256)) + 1)[1:, None]
            if cubic:
                segment = (
                    (1 - t) ** 3 * pos
                    + 3 * (1 - t) ** 2 * t * c1
                    + 3 * (1 - t) * t**2 * ctrl
                    + t**3 * end
                )
            else:
                segment = (1 - t) ** 2 * pos + 2 * (1 - t) * t * c1 + t**2 * end
        elif op == "A":
            segment = _arc(pos, end, args)
        else:
            segment = end[None, :]
        total += len(segment)
        require(
            total <= MAX_POINTS and np.all(np.abs(segment) <= 1e6),
            "Path exceeds point or coordinate limit",
            "limit",
        )
        parts.append(segment)
        pos, prev = end, op
    if parts:
        out.append(np.concatenate(parts))
    return out


def rotate(degrees: float) -> np.ndarray:
    a = math.radians(degrees)
    return np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])


def ellipse(x: float, y: float, rx: float, ry: float) -> np.ndarray:
    require(min(rx, ry) > 0, "Radii must be positive")
    t = np.linspace(0, math.tau, int(np.clip(7 * math.sqrt(max(rx, ry)), 24, 1024)))
    return np.column_stack((x + rx * np.cos(t), y + ry * np.sin(t)))


def shape(kind: str, args: tuple[str, ...], c: Call) -> list[np.ndarray]:
    if kind in ("shape", "path"):
        require(not args, 'Use d="M ... Z"')
        paths = svg(c.get("d"))
        require(all(len(p) >= 3 for p in paths), "Filled paths need three or more vertices")
        return paths
    if kind in ("poly", "polygon"):
        require(len(args) + ("pts" in c.opts) == 1, "Give one list of polygon points")
        poly = points(args[0] if args else c.get("pts"), minimum=3)
        center = poly.mean(axis=0)
    else:
        nums = [number(a) for a in args]
        if kind == "rect":
            require(len(nums) == 4, "rect x y width height")
            x, y, w, h = nums
            require(w > 0 and h > 0, "Rectangle dimensions must be positive")
            center = np.array([x + w / 2, y + h / 2])
            r = min(c.n("r", 0, 0), w / 2, h / 2)
            corners = np.array([[x + w, y], [x + w, y + h], [x, y + h], [x, y]])
            if r:
                parts = []
                for i, corner in enumerate(corners):
                    theta = np.linspace(i - 1, i, int(4 + math.sqrt(r))) * math.pi / 2
                    sector = np.stack([np.cos(theta), np.sin(theta)], axis=1)
                    parts.append(corner + r * (sector - np.sign(corner - center)))
                poly = np.concatenate(parts)
            else:
                poly = corners
        elif kind == "star":
            require(len(nums) == 3 and nums[2] > 0, "star cx cy radius")
            center = np.array(nums[:2])
            n = c.i("n", 5, 3, 128)
            theta = np.arange(n * 2) * math.pi / n - math.pi / 2
            radii = nums[2] * np.tile([1, c.unit("inner", 0.45)], n)
            poly = center + np.stack((np.cos(theta) * radii, np.sin(theta) * radii), axis=1)
        else:
            require(kind == "ellipse" and len(nums) in (3, 4), "ellipse cx cy rx [ry]")
            center = np.array(nums[:2])
            poly = ellipse(nums[0], nums[1], nums[2], nums[-1])
    return [(poly - center) @ rotate(c.n("rot", 0)).T + center]


def coverage(
    paths: list[np.ndarray], box: Box, width: float = 0.0, evenodd: bool = False
) -> np.ndarray:
    if evenodd and len(paths) > 1:
        result = np.zeros(box.shape, "f")
        for sub in paths:
            region = Box.around(sub).within(box)
            if region:
                view = result[region.slices(box)]
                m = coverage([sub], region, width)
                view[:] = view + m - 2 * view * m
        return result
    img = Image.new("L", (box.w, box.h))
    draw = aggdraw.Draw(img)
    path = aggdraw.Path()
    for row in paths:
        pts = (row[:, :2] - [box.x, box.y]).tolist()
        path.moveto(*pts[0])
        for x, y in pts[1:]:
            path.lineto(x, y)
        if not width or pts[0] == pts[-1]:
            path.close()
    draw.path(path, aggdraw.Pen("white", float(width)) if width else aggdraw.Brush("white"))
    draw.flush()
    return np.asarray(img, dtype="f") * (1 / 255)


def symmetry(d: Document, c: Call) -> list[tuple[np.ndarray, np.ndarray]]:
    config = d.s.symmetry
    mode = known(c.get("sym", config["type"]), ("off", "x", "y", "xy", "radial"), "symmetry")
    center = np.array(config.get("axis", d.box.center))
    matrices = [np.eye(2)]
    if mode == "radial":
        n = config.get("n", 6)
        matrices = [rotate(360 * i / n) for i in range(n)]
    elif mode != "off":
        if "x" in mode:
            matrices.append(np.diag([-1, 1]))
        if "y" in mode:
            matrices.append(np.diag([1, -1]))
        if mode == "xy":
            matrices.append(-np.eye(2))
    return [(m, center - m @ center) for m in matrices]
