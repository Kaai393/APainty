"""Data-only brushes. Numeric entries are (default, minimum, maximum)."""

from __future__ import annotations

from .color import BLENDS
from .syntax import Call, known, require, values

NUMERIC = {
    "size": (18, 0.1, 2048),
    "flow": (0.85, 0, 1),
    "opacity": (1, 0, 1),
    "spacing": (0.14, 0.015, 4),
    "hardness": (0.9, 0, 1),
    "roundness": (1, 0.025, 1),
    "angle": (0, -36000, 36000),
    "offset": (0, -4096, 4096),
    "scatter": (0, 0, 8),
    "jitter": (0, 0, 1),
    "hue": (0, -720, 720),
    "sat": (0, -1, 1),
    "light": (0, -1, 1),
    "pressure": (0.82, 0, 1),
    "pflow": (0.3, 0, 1),
    "tilt": (0, 0, 1),
    "smooth": (0, 0, 1),
    "grain": (0, 0, 1),
    "wet": (0, 0, 1),
    "bloom": (0, 0, 1),
    "granul": (0, 0, 1),
    "thick": (0, 0, 1),
    "pickup": (0.25, 0, 1),
    "mix": (0.45, 0, 1),
    "load": (1, 0, 1),
    "dry": (0, 0, 1),
    "reload": (0, 0, 1),
    "tone": (0.2, 0, 1),
    "thin": (0, 0, 1),
    "distort": (0.5, 0, 1),
    "smudge": (0.75, 0, 1),
    "flat": (0.7, 0, 1),
    "snap": (0, 0, 2048),
    "pscale": (9, 0.5, 2048),
    "pangle": (30, -360, 360),
    "pduty": (0.45, 0, 1),
    "pamount": (1, 0, 1),
    "dither": (0, 0, 1),
    "inner": (0.5, 0.01, 0.99),
    "jitterangle": (0, 0, 360),
    "jitterflow": (0, 0, 1),
}
WHOLE = {
    "bristles": (32, 1, 256),
    "count": (1, 1, 32),
    "seed": (1, 0, 1000000),
    "sides": (5, 3, 24),
    "levels": (0, 0, 256),
}
FLAGS = {"follow": False, "aa": True}
ENUMS = {
    "mode": "paint erase mix bristle knife smudge blur sharpen dodge burn saturate desaturate liquify clone filter",
    "tip": "round square diamond ring star poly triangle cross spark blob droplet",
    "blend": " ".join(BLENDS),
    "build": "over max add",
    "cpick": "off start dab",
    "pattern": "none stripes hatch crosshatch dots checker grid waves rings noise bayer cells",
    "pmode": "mask threshold",
    "liq": "push twirl twirlccw pinch expand crystals",
}
TEXT = {
    "cgrad": "",
    "cmap": "t",
    "csrc": "all",
    "sample": "layer",
    "shade": "",
    "p": "flat",
    "taper": "0,0",
    "clone": "",
    "cloneoff": "",
    "fx": "",
}
CONTROLS = "size flow angle roundness hardness scatter offset hue sat light".split()
PARAMETERS = {
    **NUMERIC,
    **WHOLE,
    **FLAGS,
    **ENUMS,
    **TEXT,
    **{"ctl." + k: "expression" for k in CONTROLS},
}

PRESETS: dict[str, dict[str, float | int | bool | str]] = {
    "round": {},
    "hard": dict(hardness=1, flow=1, build="max"),
    "flat": dict(size=34, tip="square", angle=32, roundness=0.37, hardness=0.92),
    "soft": dict(size=68, hardness=0, flow=0.12, pressure=0.25, pflow=0.8),
    "airbrush": dict(size=120, hardness=0, flow=0.055, pressure=0.18, pflow=1, spacing=0.09),
    "hardair": dict(size=60, hardness=0.65, flow=0.1, pflow=0.9),
    "eraser": dict(mode="erase", size=32, hardness=0.96, flow=1),
    "soft-eraser": dict(mode="erase", size=62, hardness=0.05, flow=0.18),
    "ink": dict(size=6, p="natural", hardness=1, pressure=1, spacing=0.08, flow=1, build="max"),
    "pen": dict(size=3, hardness=1, pressure=0.58, spacing=0.1, flow=1),
    "gpen": dict(size=7, angle=26, roundness=0.74, p="nuki", pressure=0.99, hardness=0.99, flow=1),
    "maru": dict(size=2.5, hardness=1, p="natural", pressure=0.92, spacing=0.08, flow=1),
    "lash": dict(size=6, p="fall", hardness=1, pressure=1, spacing=0.065, flow=1),
    "liner": dict(size=2.2, flow=1, hardness=1, pressure=0.85, build="max"),
    "pencil": dict(
        size=4,
        hardness=0.7,
        pressure=0.58,
        pflow=0.88,
        flow=0.32,
        grain=0.84,
        tilt=0.92,
        p="natural",
    ),
    "charcoal": dict(size=25, hardness=0.38, flow=0.32, grain=1, tilt=1, scatter=0.04, jitter=0.15),
    "chalk": dict(
        size=21, hardness=0.86, grain=0.86, flow=0.4, tip="square", roundness=0.63, angle=55
    ),
    "pastel": dict(
        mode="mix", size=27, grain=0.69, hardness=0.71, flow=0.42, pickup=0.08, mix=0.19
    ),
    "crayon": dict(size=14, grain=0.9, hardness=0.84, flow=0.53, roundness=0.69, angle=24),
    "marker": dict(
        size=26, roundness=0.48, angle=42, opacity=0.55, flow=1, build="max", blend="multiply"
    ),
    "gouache": dict(size=38, roundness=0.78, hardness=0.88, grain=0.2, flow=0.76),
    "acrylic": dict(
        mode="bristle",
        size=44,
        bristles=42,
        roundness=0.6,
        thick=0.19,
        pickup=0.035,
        mix=0.05,
        tone=0.1,
        grain=0.15,
    ),
    "oil": dict(
        mode="bristle",
        size=40,
        roundness=0.72,
        thick=0.38,
        bristles=30,
        grain=0.19,
        pickup=0.21,
        follow=True,
    ),
    "oilflat": dict(
        mode="bristle",
        tip="square",
        size=54,
        roundness=0.28,
        angle=90,
        thick=0.47,
        bristles=46,
        follow=True,
        spacing=0.06,
    ),
    "impasto": dict(
        mode="bristle",
        size=35,
        thick=0.88,
        pickup=0.1,
        mix=0.28,
        tone=0.28,
        bristles=22,
        follow=True,
    ),
    "drybrush": dict(
        mode="bristle", size=45, dry=0.7, load=0.7, grain=0.99, bristles=27, pickup=0.04, flow=0.48
    ),
    "roller": dict(
        mode="bristle",
        size=88,
        tip="square",
        roundness=0.34,
        angle=90,
        follow=True,
        bristles=80,
        tone=0.07,
        thick=0.23,
    ),
    "knife": dict(
        mode="knife",
        tip="square",
        size=55,
        angle=90,
        roundness=0.17,
        spacing=0.055,
        follow=True,
        load=0,
        pickup=0.63,
        thin=0.04,
    ),
    "loaded-knife": dict(
        mode="knife",
        tip="square",
        size=60,
        angle=90,
        roundness=0.2,
        spacing=0.07,
        follow=True,
        thick=0.8,
        pickup=0.11,
    ),
    "watercolor": dict(
        size=65,
        hardness=0.42,
        flow=0.19,
        opacity=0.68,
        blend="multiply",
        wet=0.8,
        bloom=0.4,
        granul=0.65,
        grain=0.12,
    ),
    "wash": dict(
        size=115,
        hardness=0.28,
        flow=0.09,
        opacity=0.52,
        blend="multiply",
        wet=0.45,
        bloom=0.38,
        granul=0.34,
    ),
    "smudge": dict(mode="smudge", size=35, hardness=0.3, flow=0.47),
    "blender": dict(mode="mix", size=40, pickup=0.52, mix=0.78, hardness=0.25, flow=0.32),
    "blush": dict(size=80, hardness=0, flow=0.12, opacity=0.39, blend="multiply"),
    "sponge": dict(
        tip="blob", size=14, flow=0.3, spacing=0.35, scatter=1.4, count=5, jitter=0.7, grain=0.6
    ),
    "splatter": dict(size=10, spacing=0.64, scatter=3.4, count=6, jitter=0.95, flow=0.89),
    "pixel": dict(
        tip="square", size=8, snap=8, aa=False, flow=1, hardness=1, build="max", pressure=0
    ),
    "mosaic": dict(tip="square", size=12, snap=12, aa=False, flow=1, cpick="dab", build="max"),
    "dither": dict(pattern="bayer", pmode="threshold", size=45, hardness=0.24, flow=0.12),
    "halftone": dict(pattern="dots", pmode="threshold", size=85, hardness=0.1, flow=0.1),
    "hatch": dict(pattern="hatch", size=46, pduty=0.26),
    "crosshatch": dict(pattern="crosshatch", size=62, pduty=0.2),
    "dotted": dict(spacing=1.7, size=7, flow=1, hardness=1),
    "prism": dict(size=14, cgrad="#f15 #fe5 #1ba #56f #c28", hardness=0.9),
    "ribbon": dict(size=48, roundness=0.19, angle=58, spacing=0.04, flow=0.86),
    "sine": {"size": 6, "ctl.offset": "size*2*sin(length*.08)"},
    "bubbles": dict(tip="ring", spacing=1.3, scatter=1.5, jitter=0.7),
    "confetti": dict(
        tip="square",
        size=10,
        spacing=1.4,
        scatter=3,
        count=3,
        jitterangle=180,
        roundness=0.45,
        cgrad="#f13 #fd3 #19e",
        cmap="rand",
    ),
    "sparks": dict(
        tip="spark", spacing=1.4, scatter=2.2, count=3, jitter=0.7, blend="linear-dodge"
    ),
    "glint": dict(tip="spark", size=30, flow=1, hardness=0.75, blend="screen"),
    "fxbrush": dict(mode="filter", fx="blur radius=4", size=64, hardness=0.3),
    **{
        k: dict(mode=k, size=48, hardness=0.4, flow=0.35)
        for k in ("clone", "liquify", "blur", "sharpen", "dodge", "burn", "saturate", "desaturate")
    },
    **{
        k: dict(mode="liquify", liq=k, size=92, hardness=0.3, flow=0.29)
        for k in ("pinch", "expand", "twirl", "crystals")
    },
}


def settings(options: dict[str, str], seed: int) -> dict:
    c = Call("brush", (), options)
    cfg: dict = {key: c.n(key, default, lo, hi) for key, (default, lo, hi) in NUMERIC.items()}
    cfg.update(
        {
            key: c.i(key, seed if key == "seed" else default, lo, hi)
            for key, (default, lo, hi) in WHOLE.items()
        }
    )
    cfg.update({key: c.b(key, default) for key, default in FLAGS.items()})
    cfg.update({key: c.one(key, choices, choices.split()[0]) for key, choices in ENUMS.items()})
    cfg.update({key: c.get(key, default) for key, default in TEXT.items()})
    for key in CONTROLS:
        if "ctl." + key in options:
            cfg["ctl." + key] = options["ctl." + key]
    require(all(0 <= x <= 1 for x in values(cfg["taper"], 2, "taper")), "Taper fractions are 0..1")
    if cfg["p"][0].isalpha():
        known(cfg["p"], "flat bell rise fall natural pulse nuki swell".split(), "pressure profile")
    else:
        require(
            all(0 <= x <= 1 for x in values(cfg["p"], tuple(range(1, 65)), "pressure profile")),
            "Pressure values are 0..1",
        )
    return cfg
