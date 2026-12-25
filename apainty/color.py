"""Straight sRGB + coverage. Keep interpolation, mixing and alpha composition distinct."""

from __future__ import annotations

import colorsys
import re
from typing import Any

import numpy as np
from PIL import ImageColor

from .syntax import PaintError, known, number, require, values

BLENDS = """normal darken multiply color-burn linear-burn darker-color lighten screen color-dodge
linear-dodge lighter-color overlay soft-light hard-light vivid-light linear-light pin-light
hard-mix difference exclusion subtract divide hue saturation color luminosity""".split()


def rgba(text: str, swatches: dict[str, str] | None = None) -> np.ndarray:
    if text.startswith("@"):
        palette = swatches or {}
        text = palette[known(text[1:], palette, "swatch")]
    if text in ("none", "transparent"):
        return np.zeros(4, "f")
    hsv = re.fullmatch(r"(hsl|hsv)\(([^)]+)\)", text.lower())
    if hsv and "%" not in text:
        h, s, v = values(hsv[2], 3, "hue,saturation,value")
        require(0 <= s <= 1 and 0 <= v <= 1, "Use fractions for saturation and lightness or add %")
        rgb = (
            colorsys.hsv_to_rgb(h % 360 / 360, s, v)
            if hsv[1] == "hsv"
            else colorsys.hls_to_rgb(h % 360 / 360, v, s)
        )
        return np.array([*rgb, 1], "f")
    try:
        col = np.array(ImageColor.getcolor(text, "RGBA"), "f") / 255
        require((col <= 1).all() and (col >= 0).all(), "RGB channels must be in 0..255")
        return col
    except (ValueError, OverflowError):
        raise PaintError(
            f"Bad colour '{text[:80]}'; try #abc, #rrggbbaa or hsl(30,80%,45%)"
        ) from None


def hexcode(color: np.ndarray) -> str:
    parts = np.rint(color.clip(0, 1) * 255).astype("u1")
    return "#" + (parts[:3] if len(parts) == 4 and parts[3] == 255 else parts).tobytes().hex()


def luma(rgb: np.ndarray) -> np.ndarray:
    return rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722


def mix(a: Any, b: Any, t: Any) -> np.ndarray:
    return a + (b - a) * t


def smooth(t: np.ndarray) -> np.ndarray:
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def premul(image: np.ndarray) -> np.ndarray:
    result = image.copy()
    result[..., :3] *= image[..., 3:]
    return result


def straight(image: np.ndarray) -> np.ndarray:
    result = image.copy()
    result[..., :3] /= np.maximum(image[..., 3:], 1e-8)
    return np.clip(result, 0, 1)


def _set_luma(src: np.ndarray, lum: np.ndarray) -> np.ndarray:
    out = src + (lum - luma(src))[..., None]
    lo, hi = out.min(-1), out.max(-1)
    # Scale chroma around target luminance, rather than clipping individual channels.
    scale = np.minimum(lum / np.maximum(lum - lo, 1e-7), (1 - lum) / np.maximum(hi - lum, 1e-7))
    return mix(lum[..., None], out, np.minimum(scale, 1)[..., None])


def _dodge(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.minimum(1, a / np.maximum(1 - b, 1e-7))


def blend(a: np.ndarray, b: np.ndarray, mode: str) -> np.ndarray:
    """RGB blend function alone. `a` is destination, `b` is incoming colour."""
    match mode:
        case "normal":
            return b
        case "multiply":
            return a * b
        case "darken":
            return np.minimum(a, b)
        case "lighten":
            return np.maximum(a, b)
        case "screen":
            return a + b - a * b
        case "color-dodge":
            return _dodge(a, b)
        case "color-burn":
            return 1 - _dodge(1 - a, 1 - b)
        case "linear-dodge":
            return np.minimum(1, a + b)
        case "linear-burn":
            return np.maximum(0, a + b - 1)
        case "lighter-color" | "darker-color":
            keep = luma(a) > luma(b) if mode == "lighter-color" else luma(a) < luma(b)
            return np.where(keep[..., None], a, b)
        case "overlay":
            return np.where(a <= 0.5, 2 * a * b, 1 - 2 * (1 - a) * (1 - b))
        case "hard-light":
            return blend(b, a, "overlay")
        case "soft-light":
            d = np.where(a <= 0.25, ((16 * a - 12) * a + 4) * a, np.sqrt(a))
            return np.where(b <= 0.5, a - (1 - 2 * b) * a * (1 - a), a + (2 * b - 1) * (d - a))
        case "linear-light":
            return np.clip(a + 2 * b - 1, 0, 1)
        case "pin-light":
            return np.where(b < 0.5, np.minimum(a, 2 * b), np.maximum(a, 2 * b - 1))
        case "vivid-light":
            return np.where(b < 0.5, 1 - _dodge(1 - a, 1 - 2 * b), _dodge(a, 2 * b - 1))
        case "hard-mix":
            return (a + b >= 1).astype("f")
        case "difference":
            return np.abs(a - b)
        case "exclusion":
            return a + b - 2 * a * b
        case "subtract":
            return np.maximum(0, a - b)
        case "divide":
            return _dodge(a, 1 - b)
        case "color":
            return _set_luma(b, luma(a))
        case "luminosity":
            return _set_luma(a, luma(b))
        case "hue" | "saturation":
            hue, sat = (b, a) if mode == "hue" else (a, b)
            ratio = np.ptp(sat, axis=-1) / np.maximum(np.ptp(hue, axis=-1), 1e-6)
            return _set_luma((hue - hue.min(-1, keepdims=True)) * ratio[..., None], luma(a))
    raise PaintError(f"Unknown blend {mode}")


def over(
    dst: np.ndarray, src: np.ndarray, amount: Any = 1.0, mode: str = "normal", lock: bool = False
) -> np.ndarray:
    """Source-over, with optional source-atop for alpha lock / isolated clip stacks."""
    out = np.empty_like(dst)
    da, sa = dst[..., 3:], (src[..., 3] * amount)[..., None]
    a, b = dst[..., :3], src[..., :3]
    if mode == "erase":
        out[..., 3:] = da if lock else da * (1 - sa)
        out[..., :3] = a
    elif lock:
        out[..., 3:] = da
        out[..., :3] = mix(a, blend(a, b, mode), sa)
    else:
        rgb = b if mode == "normal" else mix(b, blend(a, b, mode), da)
        out[..., 3:] = sa + da * (1 - sa)
        out[..., :3] = mix(a, rgb, sa / np.maximum(out[..., 3:], 1e-8))
    out[..., :3] *= out[..., 3:] > 0
    return np.clip(out, 0, 1, out=out)


def linear(c: np.ndarray) -> np.ndarray:
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def srgb(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


# Björn Ottosson's Oklab matrices, applied to rows of samples.
_LMS = np.array(
    [
        [0.4122214708, 0.5363325363, 0.0514459929],
        [0.2119034982, 0.6806995451, 0.1073969566],
        [0.0883024619, 0.2817188376, 0.6299787005],
    ],
    "f",
).T
_LAB = np.array(
    [
        [0.2104542553, 0.793617785, -0.0040720468],
        [1.9779984951, -2.428592205, 0.4505937099],
        [0.0259040371, 0.7827717662, -0.808675766],
    ],
    "f",
).T


def ramp(
    spec: str, swatches: dict[str, str], space: str = "oklab", *, smoothstep: bool = False
) -> np.ndarray:
    """Compile colour[:position] stops to a bounded lookup table once per operation."""
    known(space, ("oklab", "linear", "srgb"), "gradient space")
    items = spec.split()
    require(
        2 <= len(items) <= 128, 'Use 2..128 space-separated stops, e.g. stops="#113 #fa0:.4 #fff"'
    )
    pos, colors = [], []
    for i, item in enumerate(items):
        text, sep, at = item.partition(":")
        pos.append(number(at, "stop", 0, 1) if sep else i / (len(items) - 1))
        colors.append(rgba(text, swatches))
    require(np.all(np.diff(pos) > 0), "Gradient positions must increase")
    cols = np.array(colors)
    if space != "srgb":
        cols[:, :3] = linear(cols[:, :3])
    if space == "oklab":
        cols[:, :3] = np.cbrt(cols[:, :3] @ _LMS) @ _LAB
    cols[:, :3] *= cols[:, 3:]
    indices = np.interp(np.linspace(0, 1, 4097), pos, np.arange(len(pos)))
    i = np.minimum(indices.astype(int), len(pos) - 2)
    u = (indices - i).astype("f")[:, None]
    table = mix(cols[i], cols[i + 1], smooth(u) if smoothstep else u)
    table[:, :3] /= np.maximum(table[:, 3:], 1e-7)
    if space == "oklab":
        table[:, :3] = (table[:, :3] @ np.linalg.inv(_LAB)) ** 3 @ np.linalg.inv(_LMS)
    if space != "srgb":
        table[:, :3] = srgb(table[:, :3])
    return np.clip(table, 0, 1)


def lookup(table: np.ndarray, t: np.ndarray) -> np.ndarray:
    return table[np.rint(np.clip(t, 0, 1) * (len(table) - 1)).astype("i")]
