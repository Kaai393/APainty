"""Material reservoirs and substrate. All randomness is local to a seeded stroke."""

from __future__ import annotations

import math

import numpy as np
from scipy import ndimage as ndi

from .color import mix, smooth
from .effects import noise_field
from .tiles import Box


def grain(box: Box, texture: dict) -> np.ndarray:
    """Analytic, anchored tooth: identical at any crop origin, independent of stroke order."""
    x, y = box.grid()
    k = math.tau / texture["scale"]
    phase = texture["seed"] * 0.217
    fine = np.sin(x * 79.2 + y * 39.51 + phase) * np.sin(x * 11.37 - y * 55.587)
    if texture["type"] == "canvas":
        weave = np.cos(x * k + 0.39 * np.sin(y * k * 0.53)) * np.cos(y * k + 0.3 * np.sin(x * k))
    elif texture["type"] == "paper":
        weave = np.sin((x + y) * k + 0.62 * np.sin(x * k * 0.34)) * np.cos(
            (x - y) * 0.45 * k + phase
        )
    else:
        return np.ones(box.shape, "f")
    return np.clip(1 - texture["depth"] * (0.74 + 0.68 * weave + 0.41 * fine), 0, 1)


def water(coverage: np.ndarray, cfg: dict, paper: np.ndarray, rng: np.random.Generator) -> None:
    """Granulation, pigment migration towards wet boundaries, and bloom tide lines."""
    if cfg["granul"]:
        coverage *= 1 + cfg["granul"] * (0.55 - paper) * 0.7
    if cfg["wet"]:
        sigma = max(0.7, min(8, cfg["size"] * 0.05))
        blur = ndi.gaussian_filter(coverage, sigma, mode="constant")
        boundary = np.maximum(0, blur - ndi.minimum_filter(coverage, 3))
        coverage[:] = coverage * (1 - 0.39 * cfg["wet"]) + boundary * cfg["wet"] * 1.8
    if cfg["bloom"]:
        h, w = coverage.shape
        n = noise_field(Box(0, 0, w, h), max(5, cfg["size"] * 0.63), 4, rng)
        coverage *= 1 + cfg["bloom"] * (
            0.6 * np.exp(-(((n - 0.18) / 0.09) ** 2)) - 0.51 * smooth(n * 3)
        )
    np.clip(coverage, 0, 1, out=coverage)


def pigment(a: np.ndarray, b: np.ndarray, t: np.ndarray) -> np.ndarray:
    # Interpolate optical density, with a small diffuse component to keep black mixes workable.
    return 0.75 * (np.exp(mix(np.log(0.035 + a), np.log(0.035 + b), t)) - 0.035) + 0.25 * mix(
        a, b, t
    )


class Reservoir:
    """Across-tip lanes carry independent pigment, height and paint supply between dabs."""

    def __init__(self, cfg: dict, color: np.ndarray, rng: np.random.Generator):
        self.cfg = cfg
        self.knife = cfg["mode"] == "knife"
        self.smudge = cfg["mode"] == "smudge"
        self.bristle = cfg["mode"] == "bristle"
        n = cfg["bristles"] if self.bristle or self.knife else 1
        self.paint = np.broadcast_to(color[:3], (n, 3)).copy()
        self.load = np.full(n, 0 if self.smudge else cfg["load"], "f")
        self.tone = (
            rng.uniform(-1, 1, n).astype("f") * cfg["tone"] if self.bristle else np.zeros(n, "f")
        )
        self.fiber = rng.uniform(0.62, 1, n).astype("f") if self.bristle else np.ones(n, "f")
        self.n = n

    def deposit(
        self, canvas: np.ndarray, u: np.ndarray, alpha: np.ndarray, color: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray]:
        p = self.cfg
        coord = (u + 1) * (0.5 * self.n)
        lane = np.clip(coord.astype("i"), 0, self.n - 1)
        # Every bristle samples the paint it passed over, not just the centre pixel.
        weight = alpha * canvas[..., 3]
        areas = np.bincount(lane.ravel(), weights=alpha.ravel(), minlength=self.n)
        wet = np.bincount(lane.ravel(), weights=weight.ravel(), minlength=self.n)
        pigment_under = np.stack(
            [
                np.bincount(lane.ravel(), weights=(weight * band).ravel(), minlength=self.n)
                for band in np.moveaxis(canvas[..., :3], -1, 0)
            ],
            axis=1,
        )
        pigment_under = np.divide(pigment_under, np.maximum(wet[:, None], 1e-7))
        pickup = np.clip(wet / np.maximum(areas, 1e-7), 0, 1).astype("f")
        depth = self.load.copy()
        drag = self.paint.copy()
        fraction = np.where(self.load < 0.01, 1, p["pickup"]) * pickup
        if self.smudge:
            fraction = np.where(self.load < 0.01, 1, 1 - p["smudge"]) * pickup
        self.paint[:] = pigment(self.paint, pigment_under, fraction[:, None])
        self.paint[:] = mix(self.paint, color[:3], p["reload"])
        self.load[:] = np.clip(
            self.load * (1 - p["dry"] * p["spacing"] * 0.72)
            + fraction * (1 - self.load)
            + p["reload"],
            0,
            1,
        )
        if self.smudge or self.knife:
            self.load *= 0.986
            chosen = drag[lane]
        else:
            chosen = pigment(self.paint[lane], canvas[..., :3], canvas[..., 3:] * (p["mix"] * 0.45))
        alpha *= depth[lane] * (1 - 0.65 * p["thin"])
        ridge = np.ones_like(alpha)
        if self.bristle:
            ridge = (0.5 + 0.5 * np.sin(np.pi * coord) ** 2) * self.fiber[lane]
            alpha *= ridge
            chosen *= 1 + self.tone[lane, None]
        if self.knife:
            ridge = 0.45 + np.abs(u) ** 4
        return np.clip(chosen, 0, 1), ridge
