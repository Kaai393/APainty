"""Stateless filter kernels shared by destructive adjustments and the FX pen."""

from __future__ import annotations

import math

import numpy as np
from scipy import ndimage as ndi

from .color import blend, lookup, luma, mix, premul, ramp, smooth, straight
from .geometry import points
from .model import Document
from .registry import command
from .syntax import Call, known, require, values
from .tiles import Box

FILTERS = {
    "blur": "radius",
    "sharpen": "radius amount",
    "glow": "radius amount",
    "bloom": "threshold radius amount transition",
    "motion": "dist angle",
    "spinblur": "angle center",
    "zoomblur": "amount center",
    "brightness": "brightness contrast",
    "hsl": "hue sat light",
    "colorize": "hue sat",
    "levels": "in-black in-white out-black out-white gamma channels",
    "curves": "points channels",
    "colorbalance": "shadows midtones highlights preserve",
    "recolor": "from to tol soft",
    "invert": "",
    "desaturate": "amount",
    "threshold": "level",
    "posterize": "levels",
    "gradmap": "stops space",
    "pixelate": "size",
    "kuwahara": "radius",
    "edges": "strength",
    "noise": "amount mono seed",
    "clouds": "scale octaves stops contrast seed",
    "perlin": "scale octaves amount seed",
    "vignette": "center color softness radius amount",
    "twirl": "angle radius center",
    "bulge": "amount radius center",
    "chroma": "amount angle",
    "distort": "scale amount seed",
    "halftone": "size angle",
    "glitch": "seed amount period",
}
FILTER_KEYS = " ".join(sorted({k for group in FILTERS.values() for k in group.split()}))


def gaussian(image: np.ndarray, sigma: float) -> np.ndarray:
    if not sigma:
        return image.copy()
    work = premul(image)
    # Three matched-variance boxes approximate large Gaussians in constant time per pixel.
    if sigma > 6:
        width = 2 * round(sigma) + 1
        for _ in range(3):
            ndi.uniform_filter(work, size=(width, width, 1), output=work)
    else:
        work = ndi.gaussian_filter(work, (sigma, sigma, 0))
    return straight(work)


def remap(
    image: np.ndarray, x: np.ndarray, y: np.ndarray, *, mode: str = "reflect", order: int = 1
) -> np.ndarray:
    """Inverse mapping. x,y are continuous *edge* coordinates in the source array."""
    rgba = image.ndim == 3
    data = premul(image) if rgba else image[..., None]
    coords = np.broadcast_arrays(y - 0.5, x - 0.5)
    out = np.stack(
        [
            ndi.map_coordinates(band, coords, order=order, mode=mode)
            for band in np.moveaxis(data, -1, 0)
        ],
        axis=-1,
    )
    return straight(out) if rgba else out[..., 0]


def noise_field(box: Box, scale: float, octaves: int, rng: np.random.Generator) -> np.ndarray:
    """Smooth, repeatable lattice value noise in approximately -1..1."""
    x, y = box.grid()
    field = np.zeros(box.shape, "f")
    for i in range(octaves):
        cell = max(1, scale / 2**i)
        lattice = rng.uniform(-1, 1, (int(box.h / cell) + 3, int(box.w / cell) + 3)).astype("f")
        field += ndi.map_coordinates(
            lattice,
            np.broadcast_arrays((y - box.y) / cell, (x - box.x) / cell),
            order=3,
            mode="reflect",
        ) * (0.52**i)
        if cell <= 1:
            break
    return field * 0.65


def hue_shift(rgb: np.ndarray, degrees: float | np.ndarray) -> np.ndarray:
    """Rotate hue on the RGB hexagon without changing max or min channels."""
    hi, lo = rgb.max(-1), rgb.min(-1)
    chroma = hi - lo
    r, g, b = np.moveaxis(rgb, -1, 0)
    delta = np.maximum(chroma, 1e-7)
    h = np.where(
        hi == r, (g - b) / delta, np.where(hi == g, 2 + (b - r) / delta, 4 + (r - g) / delta)
    )
    h = (h + degrees / 60)[..., None]
    primaries = np.clip(np.abs((h + np.array([0, 4, 2], "f")) % 6 - 3) - 1, 0, 1)
    return lo[..., None] + chroma[..., None] * primaries


def _kuwahara(image: np.ndarray, radius: int) -> np.ndarray:
    # Choose the lowest-variance quadrant at each pixel, preserving strong contours.
    rgb = image[..., :3]
    value = luma(rgb)
    best = np.full(value.shape, np.inf, "f")
    out = rgb.copy()
    for dx in [-radius, radius]:
        for dy in [-radius, radius]:
            n = radius * 2 + 1
            avg = ndi.uniform_filter(value, n, origin=(dy, dx))
            var = ndi.uniform_filter(value**2, n, origin=(dy, dx)) - avg**2
            select = var < best
            out[select] = ndi.uniform_filter(rgb, (n, n, 1), origin=(dy, dx, 0))[select]
            best[select] = var[select]
    return out


def process(d: Document, c: Call, image: np.ndarray, box: Box) -> np.ndarray:
    name = known(c.args[0], FILTERS, "filter")
    c.check(FILTERS[name].split() + ["layer", "opacity", "mask"], 1, 1)
    out = image.copy()
    rgb = out[..., :3]
    x, y = box.grid()
    x, y = x - box.x, y - box.y
    rng = np.random.default_rng(c.i("seed", d.s.seed, 0))
    if name in ("blur", "sharpen", "bloom", "glow"):
        radius = c.n("radius", 3 if name in ("blur", "sharpen") else 14, 0, 512)
        if name == "blur":
            return gaussian(image, radius)
        amount = c.n("amount", 0.8, 0, 10)
        if name == "sharpen":
            rgb += (rgb - gaussian(image, radius)[..., :3]) * amount
        else:
            light = image.copy()
            if name == "bloom":
                light[..., 3] *= smooth(
                    (luma(rgb) - c.unit("threshold", 0.65)) / c.n("transition", 0.18, 0.001, 1)
                )
            glow = gaussian(light, radius)
            rgb[:] = blend(rgb, glow[..., :3] * glow[..., 3:] * amount, "screen")
            out[..., 3] = np.maximum(out[..., 3], glow[..., 3] * amount)
    elif name == "brightness":
        strength = c.n("contrast", 0, -100, 100) / 100
        rgb[:] = (
            (rgb - 0.5) * (1 + strength) / max(0.01, 1 - strength)
            + 0.5
            + c.n("brightness", 0, -100, 100) / 100
        )
    elif name in ("hsl", "colorize"):
        hue = c.n("hue", 0, -360, 360)
        sat = c.n("sat", 60 if name == "colorize" else 0, -100, 100) / 100
        if name == "colorize":
            tint = d.color(f"hsl({hue},{max(sat, 0)},0.5)")
            rgb[:] = blend(rgb, tint[:3], "color")
        else:
            rgb[:] = hue_shift(rgb, hue)
            center = 0.5 * (rgb.max(-1, keepdims=True) + rgb.min(-1, keepdims=True))
            rgb[:] = mix(center, rgb, 1 + sat)
            lift = c.n("light", 0, -100, 100) / 100
            rgb[:] = mix(rgb, float(lift > 0), abs(lift))
    elif name == "colorbalance":
        lum = luma(rgb)
        adjusted = rgb.copy()
        for key, weight in [
            ("shadows", (1 - lum) ** 2),
            ("midtones", 4 * lum * (1 - lum)),
            ("highlights", lum**2),
        ]:
            vec = np.array(values(c.get(key, "0,0,0"), 3, key), "f")
            require(np.max(abs(vec)) <= 100, "Balance components: -100..100")
            adjusted += weight[..., None] * vec / 100
        rgb[:] = blend(rgb, adjusted, "color") if c.b("preserve", True) else adjusted
    elif name == "recolor":
        before, after = d.color(c.get("from"))[:3], d.color(c.get("to"))[:3]
        dist = np.max(np.abs(rgb - before), -1) * 100
        f = 1 - smooth((dist - c.n("tol", 20, 0, 100)) / c.n("soft", 15, 0.001, 100))
        rgb += (after - before) * f[..., None]
    elif name in ("levels", "curves"):
        channels = c.get("channels", "rgb")
        require(set(channels) <= set("rgb"), "channels must be a subset of rgb")
        if name == "curves":
            knots = points(c.get("points"), minimum=2)
            require(
                np.all(np.diff(knots[:, 0]) > 0) and knots.min() >= 0 and knots.max() <= 255,
                "Curve points must increase in x and fit 0..255",
            )
        else:
            a, b = c.n("in-black", 0, 0, 255), c.n("in-white", 255, 0, 255)
            require(a < b, "in-black must be less than in-white")
            lo, hi = c.n("out-black", 0, 0, 255), c.n("out-white", 255, 0, 255)
        for ch in set(channels):
            band = rgb[..., "rgb".index(ch)]
            if name == "curves":
                band[:] = np.interp(band * 255, *knots.T) / 255
            else:
                band[:] = (
                    mix(
                        lo,
                        hi,
                        np.clip((band * 255 - a) / (b - a), 0, 1)
                        ** (1 / c.n("gamma", 1, 0.01, 100)),
                    )
                    / 255
                )
    elif name == "invert":
        rgb[:] = 1 - rgb
    elif name == "desaturate":
        rgb[:] = mix(rgb, luma(rgb)[..., None], c.unit("amount"))
    elif name == "threshold":
        rgb[:] = (luma(rgb) > c.unit("level", 0.5))[..., None]
    elif name == "posterize":
        n = c.i("levels", 5, 2, 256) - 1
        rgb[:] = np.rint(rgb * n) / n
    elif name == "gradmap":
        rgb[:] = lookup(ramp(c.get("stops"), d.s.swatches, c.get("space", "oklab")), luma(rgb))[
            ..., :3
        ]
    elif name == "pixelate":
        n = c.i("size", 8, 1, 1024)
        return remap(
            straight(ndi.uniform_filter(premul(image), (n, n, 1))),
            x // n * n + n * 0.5,
            y // n * n + n * 0.5,
            mode="nearest",
        )
    elif name == "kuwahara":
        rgb[:] = _kuwahara(image, c.i("radius", 3, 1, 64))
    elif name == "edges":
        value = luma(rgb)
        rgb[:] = np.hypot(ndi.sobel(value, 0), ndi.sobel(value, 1))[..., None] * c.n(
            "strength", 1, 0, 100
        )
    elif name == "noise":
        rgb += rng.normal(
            0, c.n("amount", 12, 0, 255) / 255, (*box.shape, 1 if c.b("mono", True) else 3)
        )
    elif name in ("perlin", "clouds", "distort"):
        scale = c.n("scale", 80, 1, 5000)
        field = noise_field(box, scale, c.i("octaves", 5, 1, 10), rng)
        if name == "clouds":
            table = ramp(c.get("stops", "#202234 #fafaff"), d.s.swatches)
            return lookup(table, 0.5 + field * c.n("contrast", 1, 0, 10))
        if name == "distort":
            amt = c.n("amount", 10, -4096, 4096)
            return remap(image, x + field * amt, y + noise_field(box, scale, 4, rng) * amt)
        rgb += field[..., None] * c.unit("amount", 0.3)
    elif name in ("twirl", "bulge", "vignette"):
        cx, cy = c.point("center", box.center)
        u, v = x + box.x - cx, y + box.y - cy
        if name == "vignette":
            radius = c.n("radius", 0.5, 0, 3)
            f = smooth(
                (np.hypot(u * 2 / box.w, v * 2 / box.h) - radius) / c.n("softness", 0.8, 0.001, 3)
            )
            rgb[:] = mix(
                rgb, d.color(c.get("color", "#15132b"))[:3], f[..., None] * c.unit("amount", 0.6)
            )
        else:
            fall = (
                np.maximum(0, 1 - np.hypot(u, v) / c.n("radius", min(box.w, box.h) / 2, 0.1, 16384))
                ** 2
            )
            if name == "bulge":
                f = fall * c.n("amount", 0.7, -1, 1)
                return remap(image, x - u * f, y - v * f)
            angle = np.radians(c.n("angle", 120)) * fall
            a, b = np.cos(angle) - 1, np.sin(angle)
            return remap(image, x + a * u + b * v, y - b * u + a * v)
    elif name == "chroma":
        angle = math.radians(c.n("angle", 0))
        amt = c.n("amount", 4, -1024, 1024)
        for channel, sign in [(0, 1), (2, -1)]:
            rgb[..., channel] = remap(
                rgb[..., channel],
                x + math.cos(angle) * amt * sign,
                y + math.sin(angle) * amt * sign,
            )
    elif name == "halftone":
        spacing = c.n("size", 8, 1, 512)
        angle = math.radians(c.n("angle", 45))
        a, b = math.cos(angle) / spacing, math.sin(angle) / spacing
        r = np.hypot((x * a + y * b) % 1 - 0.5, (y * a - x * b) % 1 - 0.5)
        rgb[:] = smooth((r - np.sqrt((1 - luma(rgb).clip(0, 1)) / math.pi)) * spacing + 0.5)[
            ..., None
        ]
    elif name == "glitch":
        period = c.i("period", 9, 1, 512)
        displace = rng.normal(0, c.unit("amount", 0.4) * box.w * 0.06, (box.h // period + 1, 1))
        return remap(image, x + displace[(np.arange(box.h) // period)], y, mode="grid-wrap")
    else:
        angle = math.radians(c.n("angle", 15))
        cx, cy = c.point("center", box.center)
        u, v = x + box.x - cx, y + box.y - cy
        out.fill(0)
        for t in np.linspace(-0.5, 0.5, 15):
            if name == "motion":
                s = t * c.n("dist", 20, 0, 4096)
                sx, sy = x + s * math.cos(angle), y + s * math.sin(angle)
            elif name == "zoomblur":
                s = t * c.unit("amount", 0.2)
                sx, sy = x + s * u, y + s * v
            else:
                a, b = math.cos(t * angle) - 1, math.sin(t * angle)
                sx, sy = x + a * u - b * v, y + a * v + b * u
            out += premul(remap(image, sx, sy)) / 15
        return straight(out)
    return np.clip(out, 0, 1)


@command("filter", "NAME [layer=] [opacity=] ...", f"layer mask opacity {FILTER_KEYS}", (1, 1))
def adjustment(d: Document, c: Call) -> None:
    """Apply a raster filter through the selection. See help filters for names."""
    _, key = d.target(c)
    image = d.planes[key].read()
    if image.ndim == 2:
        image = np.stack((image, image, image, np.ones_like(image)), axis=-1)
    d.paint(c, d.box, process(d, c, image, d.box), c.unit("opacity"), replace=True)
