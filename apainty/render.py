"""Layer stack evaluation, including isolated groups, clipping and live relief."""

from __future__ import annotations

import math

import numpy as np

from .color import over
from .model import Document, Layer
from .tiles import Box


def light_vector(angle: float, elevation: float) -> tuple[float, float, float]:
    a, e = math.radians(angle), math.radians(elevation)
    return math.cos(a) * math.cos(e), -math.sin(a) * math.cos(e), math.sin(e)


def illuminate(
    height: np.ndarray, direction: tuple[float, float, float], power: float
) -> tuple[np.ndarray, np.ndarray]:
    """Central differences in screen space, Lambert and halfway-vector lobes."""
    h = np.pad(height, 1, mode="edge")
    x = 0.5 * (h[1:-1, :-2] - h[1:-1, 2:])
    y = 0.5 * (h[:-2, 1:-1] - h[2:, 1:-1])
    iz = 1 / np.sqrt(1 + x * x + y * y)
    lx, ly, lz = direction
    dot = (x * lx + y * ly + lz) * iz
    spec = np.clip((dot + iz) / math.sqrt(2 + 2 * lz), 0, 1) ** power
    return dot, spec


def relief(d: Document, layer: Layer, box: Box, paint: np.ndarray) -> np.ndarray:
    lamp = d.s.light
    if layer.height not in d.planes or not lamp["on"] or not box:
        return paint
    height = d.planes[layer.height].read(box.pad(1)) * lamp["depth"] * 9
    light = light_vector(lamp["angle"], lamp["elev"])
    diffuse, spec = illuminate(height, light, 38)
    delta = (diffuse - light[2]) * 0.65
    gloss = np.maximum(spec - ((1 + light[2]) * 0.5) ** 19, 0) * lamp["gloss"]
    paint[..., :3] *= 1 + delta[1:-1, 1:-1, None]
    paint[..., :3] += gloss[1:-1, 1:-1, None]
    return np.clip(paint, 0, 1, out=paint)


def render(
    d: Document,
    box: Box | None = None,
    *,
    only: set[str] | None = None,
    hide: set[str] | None = None,
    stack: list[Layer] | None = None,
) -> np.ndarray:
    region = d.box if box is None else box
    hidden = hide or set()
    out = np.zeros((*region.shape, 4), "f")
    layers = stack if stack is not None else d.s.layers
    cursor = 0
    while cursor < len(layers):
        base = layers[cursor]
        cursor += 1
        end = cursor
        while end < len(layers) and layers[end].clip:
            end += 1
        clips = layers[cursor:end]
        cursor = end
        if base.id in hidden or not base.visible or base.opacity == 0:
            continue
        if only is not None and base.id not in only and base.members is None:
            continue
        area = region if base.members is not None else d.planes[base.id].extent.within(region)
        if not area:
            continue
        image = source(d, base, area, only=only, hide=hidden)
        if not image[..., 3].any():
            continue
        for clip in clips:
            if not clip.visible or clip.id in hidden or (only is not None and clip.id not in only):
                continue
            part = area if clip.members is not None else d.planes[clip.id].extent.within(area)
            if part:
                sl = part.slices(area)
                image[sl] = over(
                    image[sl],
                    source(d, clip, part, hide=hidden),
                    clip.opacity,
                    clip.blend,
                    lock=True,
                )
        sl = area.slices(region)
        out[sl] = over(out[sl], image, base.opacity, base.blend)
    return out


def source(
    d: Document,
    layer: Layer,
    box: Box,
    *,
    only: set[str] | None = None,
    hide: set[str] | None = None,
    lit: bool = True,
    masked: bool = True,
) -> np.ndarray:
    if layer.members is not None:
        children = None if only is not None and layer.id in only else only
        image = render(d, box, only=children, hide=hide, stack=layer.members)
    else:
        image = d.planes[layer.id].read(box)
        if lit:
            relief(d, layer, box, image)
    if masked and layer.mask_on and layer.mask in d.planes:
        image[..., 3] *= d.planes[layer.mask].read(box)
    return image


def sample(d: Document, ref: str, box: Box, active: str | None = None) -> np.ndarray:
    if ref == "all":
        return render(d, box)
    layer = d.layer(active if ref == "layer" else ref)
    return source(d, layer, box)
