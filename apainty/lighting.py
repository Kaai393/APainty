"""Derive editable lighting passes from painted coverage, never from object templates."""

from __future__ import annotations

import math

import numpy as np
from scipy import ndimage as ndi

from .color import BLENDS, luma, mix, premul, smooth, straight
from .effects import gaussian, noise_field
from .model import Document, Layer
from .registry import command
from .render import illuminate, light_vector, relief, render, source
from .syntax import Call, known, require
from .tiles import Box

BASE_KEYS = "layer name clip opacity blend"
LIGHT_KEYS = "dir color soft steps dist dark"


def base_layer(d: Document, c: Call) -> Layer:
    base = d.layer(c.opts.get("layer"))
    require(not base.clip, f"{base.name} is clipped. Specify layer=BASE for the whole stack")
    return base


def top_image(d: Document, base: Layer, box: Box) -> np.ndarray:
    stack, i, _, _ = d.locate(base.id)
    end = d.locate(d.stack_top(base).id)[1]
    return render(d, box, stack=stack[i : end + 1])


def pass_layer(
    d: Document,
    c: Call,
    base: Layer,
    box: Box,
    name: str,
    rgb: np.ndarray,
    alpha: np.ndarray,
    *,
    blend: str = "normal",
    clip: bool = True,
) -> Layer:
    clip = c.b("clip", clip)
    # An outside keyline lives under its base. It must not overprint later marks,
    # nor interrupt the base's contiguous run of clips.
    layer = d.add(
        name,
        above=d.stack_top(base).id if clip else "",
        below="" if clip else base.id,
        clip=clip,
        opacity=c.unit("opacity"),
        blend=known(c.get("blend", blend), BLENDS, "blend"),
    )
    out = np.empty((*box.shape, 4), "f")
    out[..., :3] = rgb[..., :3]
    out[..., 3] = np.clip(alpha, 0, 1)
    if clip:
        # Drop invisible data outside the silhouette without double-antialiasing the edge.
        out[..., 3] *= source(d, base, box, lit=False)[..., 3] > 0
    out[out[..., 3] <= 0, :3] = 0
    d.paint(Call("pass", (), {}), box, out)
    d.s.active = base.id
    return layer


def silhouette(d: Document, ids: set[str]) -> tuple[Box, np.ndarray]:
    area = Box(0, 0, 0, 0)
    for key in ids:
        layer = d.layer(key)
        area = area.union(d.box if layer.members is not None else d.planes[key].extent)
    require(area, "Empty source silhouette")
    alpha = np.zeros(area.shape, "f")
    for key in ids:
        coverage = source(d, d.layer(key), area, lit=False)[..., 3]
        alpha += coverage * (1 - alpha)
    bounds = Box.support(alpha > 0.02)
    require(bounds, "No visible source pixels")
    return bounds.shift(area.x, area.y), alpha[bounds.slices()]


def padded(d: Document, ids: set[str], margin: int) -> tuple[Box, np.ndarray]:
    bounds, mask = silhouette(d, ids)
    box = bounds.pad(margin).within(d.box)
    field = np.zeros(box.shape, "f")
    field[bounds.slices(box)] = mask
    return box, field


def _inside(alpha: np.ndarray) -> np.ndarray:
    solid = alpha > 0.45
    if solid.all():
        return np.full_like(alpha, max(alpha.shape))
    return ndi.distance_transform_edt(solid).astype("f")


def _cool(rgb: np.ndarray, dark: float, shift: float = 0.16) -> np.ndarray:
    tint = np.array([0.43, 0.4, 0.78], "f")
    return mix(rgb, tint * luma(rgb)[..., None], shift) * (1 - dark)


def _bands(v: np.ndarray, steps: int, soft: float) -> np.ndarray:
    if not steps:
        return v
    band = np.clip(v, 0, 1) * steps
    return (np.floor(band) + smooth((band % 1 - 0.5) / max(soft, 0.001) + 0.5)) / steps


@command(
    "light",
    "[on|off|bake|clear] [angle=135 elev=45 depth=1 gloss=.26 layers=all|IDs]",
    "angle elev depth gloss layers",
    (0, 1),
)
def light(d: Document, c: Call) -> dict:
    """Change live impasto lighting or bake/clear the height maps of selected layers."""
    state = d.s.light.copy()
    state.update(
        angle=c.n("angle", state["angle"]),
        elev=c.n("elev", state["elev"], 0, 90),
        depth=c.n("depth", state["depth"], 0, 12),
        gloss=c.unit("gloss", state["gloss"]),
    )
    op = known(c.args[0], ("on", "off", "bake", "clear"), "light action") if c.args else "on"
    state["on"] = op != "off"
    d.s.light = state
    if op in ("bake", "clear"):
        ids = None if c.get("layers", "all") == "all" else d.ids(c.get("layers"))
        for _, _, layer, _ in d.walk():
            if layer.height in d.planes and (ids is None or layer.id in ids):
                d.unlocked(layer)
                if op == "bake":
                    plane = d.planes[layer.id]
                    box = plane.extent
                    if box:
                        plane.put(relief(d, layer, box, plane.read(box)), box)
                del d.planes[layer.height]
    d.damage = d.box
    return state


@command(
    "form",
    "[layer=BASE round=px dir=135 elev=48 shade=.9 light=.62 spec=0 steps=0]",
    f"{BASE_KEYS} src dir elev round depth smooth shade light spec gloss steps soft color lcolor speccolor sss inset edge bounce bump bscale seed parts dark shift",
)
def form(d: Document, c: Call) -> dict:
    """Infer curved relief from local silhouette thickness. Emit separate editable lighting passes."""
    base = base_layer(d, c)
    radius = c.n("round", max(2, max(d.box.shape) / 10), 1, 2048)
    blur = c.n("smooth", max(1.65, min(8, radius * 0.085)), 0, 128)
    ids = d.ids(c.get("src", base.id))
    box, mask = padded(d, ids, 4 + math.ceil(blur * 3))
    dist = _inside(mask)
    # Estimate medial radius by a large and a small max filter. Thin strokes can taper
    # without inheriting the full radius of an adjacent palm or torso.
    reach = ndi.maximum_filter(dist, 2 * round(radius) + 1)
    local = ndi.maximum_filter(dist, 2 * max(1, round(radius * 0.27)) + 1)
    thickness = np.clip(np.minimum(reach, 1.36 * local), 1.25, max(1.25, radius))
    h = np.sqrt(np.maximum(0, thickness**2 - np.maximum(0, thickness - dist + 0.35) ** 2)) * c.n(
        "depth", 1, 0, 5
    )
    if c.n("bump", 0, 0, 12):
        h += (
            c.n("bump")
            * noise_field(
                box, c.n("bscale", 20, 1, 512), 4, np.random.default_rng(c.i("seed", d.s.seed, 0))
            )
            * mask
        )
    if blur:
        h = ndi.gaussian_filter(h, blur, mode="nearest")
    vector = light_vector(c.n("dir", 135), c.n("elev", 48, 5, 90))
    dot, spec = illuminate(h, vector, c.n("gloss", 54, 1, 400))
    flat = vector[2]
    turn = 1 - smooth((dist - 1) / np.maximum(thickness * 0.34, 1))
    dark = np.clip((flat - dot) / (flat + 0.44) + turn * c.unit("edge", 0.15), 0, 1)
    bright = smooth((dot - flat) / max(1 - flat, 0.075))
    steps = c.i("steps", 0, 0, 8)
    soft = c.unit("soft", 0.22)
    dark = _bands(dark, steps, soft)
    bright = _bands(bright, steps, soft)
    region = (mask > 0).astype("f")
    if inset := c.n("inset", 0, 0, 512):
        region *= smooth(dist - inset)
    rgb = source(d, base, box)[..., :3]
    shadow = _cool(rgb, c.unit("dark", 0.48), c.unit("shift", 0.22))
    scatter = c.unit("sss", 0) * np.exp(-(((dot - 0.17) / 0.26) ** 2))
    shadow = mix(shadow, rgb * np.array([1.16, 0.58, 0.47], "f"), scatter[..., None])
    shadow += np.array([0.25, 0.49, 0.86], "f") * (turn * dark * c.unit("bounce", 0.17))[..., None]
    if "color" in c.opts:
        shadow = rgb * d.color(c.get("color"))[:3]
    highlight = mix(rgb, d.color(c.get("lcolor", "#fff1ce"))[:3], 0.49)
    glint = d.color(c.get("speccolor", "#fffcf8"))
    weights = {
        "shade": (shadow, dark * c.n("shade", 0.94, 0, 4)),
        "light": (highlight, bright * c.n("light", 0.62, 0, 4)),
        "spec": (glint, spec * c.n("spec", 0, 0, 4)),
    }
    result = []
    for key in c.get("parts", "shade,light,spec").split(","):
        color, alpha = weights[known(key, weights, "lighting part")]
        if np.max(alpha * region) > 1e-5:
            result.append(
                pass_layer(
                    d, c, base, box, c.get("name", "Form") + " " + key, color, region * alpha
                ).id
            )
    if not result:
        d.warn("No light variation; paint a silhouette on transparent pixels first")
    return {"created": result}


@command(
    "outline",
    "[width=2 color=auto inside=0 feather=0 src=IDs]",
    f"{BASE_KEYS} src width color inside feather dark shift",
)
def outline(d: Document, c: Call) -> dict:
    """Build a subpixel keyline; auto ink takes its hue from the nearest painted edge."""
    base = base_layer(d, c)
    width = c.n("width", 2, 0.05, 512)
    feather = c.n("feather", 0, 0, 128)
    inside = c.b("inside")
    box, mask = padded(d, d.ids(c.get("src", base.id)), math.ceil(width + 3 * feather) + 2)
    solid = mask > 0.4
    dist = _inside(mask) if inside else _inside(1 - mask)
    weight = np.clip(width + 1 - dist, 0, 1)
    alpha = weight * solid if inside else weight * (1 - mask)
    if feather:
        alpha = ndi.gaussian_filter(alpha, feather)
    if c.get("color", "auto") == "auto":
        rgb = source(d, base, box)[..., :3]
        indices = ndi.distance_transform_edt(~solid, return_distances=False, return_indices=True)
        rgb = _cool(rgb[tuple(indices)], c.unit("dark", 0.58), c.unit("shift", 0.32))
    else:
        rgb = d.color(c.get("color"))
    created = pass_layer(d, c, base, box, c.get("name", "Outline"), rgb, alpha, clip=inside)
    return {"created": [created.id]}


@command(
    "celshade rimlight",
    "[dir=135 dist=12 steps=1 color= soft=0]",
    f"{BASE_KEYS} {LIGHT_KEYS} mode shift",
)
def offset_shade(d: Document, c: Call) -> dict:
    """Use a shifted silhouette to add stepped shadow or edge light."""
    base = base_layer(d, c)
    rim = c.op == "rimlight"
    light = light_vector(c.n("dir", 45 if rim else 135), 0)
    dist = c.n("dist", 5 if rim else 18, 0, 2048)
    steps = c.i("steps", 1, 1, 12)
    soft = c.n("soft", 0, 0, 256)
    box, mask = padded(d, {base.id}, math.ceil(3 * soft + dist) + 1)
    alpha = np.zeros_like(mask)
    for step in range(1, steps + 1):
        offset = dist * step / steps * (1 if rim else -1)
        shifted = ndi.shift(mask, (light[1] * offset, light[0] * offset), order=1, mode="nearest")
        alpha += (1 - shifted) / steps
    if soft:
        alpha = ndi.gaussian_filter(alpha, soft)
    mode = c.one("mode", "color tint", "tint" if "color" in c.opts else "color")
    if rim:
        rgb = d.color(c.get("color", "#ffe4ac"))
    elif mode == "color":
        rgb = _cool(source(d, base, box)[..., :3], c.unit("dark", 0.29), c.unit("shift", 0.2))
    else:
        rgb = d.color(c.get("color", "#aa97c2"))
    style = "screen" if rim else "multiply" if mode == "tint" else "normal"
    created = pass_layer(
        d, c, base, box, c.get("name", "Rim" if rim else "Cel"), rgb, alpha, blend=style
    )
    return {"created": [created.id]}


@command(
    "castshadow",
    "from=IDs onto=IDs [dir=135 dist=14 blur=8 contact=0]",
    "from onto name dir dist blur opacity contact contactopacity color grow dark shift blend",
)
def shadow(d: Document, c: Call) -> dict:
    """Project a union of caster alphas onto one or more painted bases with contact occlusion."""
    ids = d.ids(c.get("from"))
    receivers = d.ids(c.get("onto"))
    require(not ids & receivers, "Use different caster and receiver layers")
    dist = c.n("dist", 14, 0, 4096)
    blur = c.n("blur", dist * 0.55, 0, 512)
    contact = c.n("contact", 0, 0, 128)
    grow = c.i("grow", 0, 0, 256)
    box, mask = padded(d, ids, math.ceil(dist + 3 * max(blur, contact) + grow + 1))
    if grow:
        mask = ndi.maximum_filter(mask, 2 * grow + 1)
    light = light_vector(c.n("dir", 135), 0)
    alpha = ndi.shift(mask, (-light[1] * dist, -light[0] * dist), order=1, mode="constant")
    if blur:
        alpha = ndi.gaussian_filter(alpha, blur)
    if contact:
        alpha += ndi.gaussian_filter(mask, contact) * c.unit("contactopacity", 0.65) * (1 - alpha)
    result = []
    active = d.s.active
    for key in sorted(receivers):
        base = d.layer(key)
        require(not base.clip, "Target the base, not a clip")
        rgb = _cool(source(d, base, box)[..., :3], c.unit("dark", 0.48), c.unit("shift", 0.32))
        if "color" in c.opts:
            rgb = d.color(c.get("color"))
        result.append(pass_layer(d, c, base, box, c.get("name", "Shadow"), rgb, alpha).id)
    d.s.active = active
    return {"created": result}


@command(
    "dof",
    "map=ID [max=10 focus=0 range=.04 levels=5 name=Focus]",
    "map max focus range levels name",
)
def focus(d: Document, c: Call) -> dict:
    """Interpolate a premultiplied blur pyramid using a grayscale depth layer."""
    depth = d.layer(c.get("map"))
    image = render(d, hide={depth.id})
    field = luma(source(d, depth, d.box))
    n = c.i("levels", 5, 2, 12)
    radius = c.n("max", 10, 0.1, 256)
    weight = np.clip(abs(field - c.unit("focus", 0)) - c.unit("range", 0.04), 0, 1) * (n - 1)
    output = np.zeros_like(image)
    for i in range(n):
        influence = np.maximum(0, 1 - np.abs(weight - i))
        if influence.any():
            output += premul(gaussian(image, radius * i / (n - 1))) * influence[..., None]
    layer = d.add(c.get("name", "Focus"), above=d.s.layers[-1].id)
    d.paint(Call("focus", (), {}), d.box, straight(output))
    return {"created": [layer.id]}
