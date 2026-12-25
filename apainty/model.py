"""Project state and the single gate for writing paint into a layer or a mask."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .color import BLENDS, luma, mix, over, rgba
from .syntax import Call, PaintError, dimensions, known, require
from .tiles import EMPTY, Box, Load, Plane, Save


@dataclass(slots=True)
class Layer:
    id: str
    name: str
    opacity: float = 1
    blend: str = "normal"
    visible: bool = True
    clip: bool = False
    lock: str = "none"
    mask_on: bool = True
    edit_mask: bool = False
    members: list[Layer] | None = None

    @property
    def mask(self) -> str:
        return f"m:{self.id}"

    @property
    def height(self) -> str:
        return f"h:{self.id}"

    @classmethod
    def decode(cls, data: dict, depth: int = 0) -> Layer:
        require(depth <= 16, "Group nesting limit is 16", "limit")
        fields = data.copy()
        if fields.get("members") is not None:
            fields["members"] = [cls.decode(x, depth + 1) for x in fields["members"]]
        return cls(**fields)


@dataclass
class State:
    width: int
    height: int
    name: str = "Untitled"
    dpi: int = 144
    seed: int = 1
    bg: str = "#fff"
    active: str = ""
    next_id: int = 1
    layers: list[Layer] = field(default_factory=list)
    reference: str = ""
    color: str = "#242337"
    brush: str = "round"
    settings: dict[str, str] = field(default_factory=dict)
    brushes: dict[str, dict[str, str]] = field(default_factory=dict)
    swatches: dict[str, str] = field(default_factory=dict)
    signals: dict[str, str] = field(default_factory=dict)
    symmetry: dict = field(default_factory=lambda: {"type": "off"})
    guide: dict = field(default_factory=lambda: {"type": "off"})
    texture: dict = field(
        default_factory=lambda: {"type": "paper", "scale": 2.4, "depth": 0.55, "seed": 42}
    )
    light: dict = field(
        default_factory=lambda: {
            "on": True,
            "angle": 135.0,
            "elev": 45.0,
            "depth": 1.0,
            "gloss": 0.26,
        }
    )


class Document:
    def __init__(self, state: State, planes: dict[str, Plane] | None = None):
        dimensions(state.width, state.height)
        self.s = state
        self.planes = planes or {}
        self.damage = EMPTY
        self.warnings: list[str] = []
        self.output_dir = Path("out")
        self.publish: Callable[[Path, bytes], None] | None = None
        self.baseline: Callable[[str], Document] | None = None

    @property
    def box(self) -> Box:
        return Box(0, 0, self.s.width, self.s.height)

    @classmethod
    def create(cls, width: int, height: int, **kw: Any) -> Document:
        d = cls(State(width, height, **kw))
        if d.s.bg != "none":
            layer = d.add("Background")
            d.planes[layer.id].put(d.color(d.s.bg))
        d.add("Layer 1")
        d.damage = d.box
        return d

    @classmethod
    def decode(cls, data: dict, load: Load) -> Document:
        state = State(**data["state"])
        state.layers = [Layer.decode(x) for x in data["state"]["layers"]]
        d = cls(state)
        for name, p in data["planes"].items():
            require(p["channels"] in (1, 4), "Invalid channel count", "corrupt")
            expected = 4 if re.fullmatch(r"L[0-9]+", name) else 1
            require(p["channels"] == expected, "Mismatched plane type", "corrupt")
            d.planes[name] = Plane(d.box, p["channels"], load, p["tiles"])
        d.validate()
        return d

    def encode(self, store: Save) -> dict:
        self.validate()
        return {
            "state": asdict(self.s),
            "planes": {key: p.save(store) for key, p in self.planes.items()},
        }

    def validate(self) -> None:
        names: set[str] = set()
        ids: set[str] = set()
        for _, i, layer, parents in self.walk():
            require(
                len(parents) <= 16 and len(ids) < 512, "Limit: 512 layers, 16 group levels", "limit"
            )
            require(
                i > 0 or not layer.clip,
                f"{layer.name}: a clip needs a base layer below it in the same group",
            )
            require(
                layer.id not in ids and layer.name not in names,
                "Layer names and IDs must be unique",
            )
            require(
                layer.members is not None or layer.id in self.planes,
                "Missing paint plane",
                "corrupt",
            )
            require(not layer.edit_mask or layer.mask in self.planes, "Missing mask", "corrupt")
            known(layer.blend, BLENDS, "blend")
            ids.add(layer.id)
            names.add(layer.name)
        require(self.s.active in ids, "Keep at least one active layer")
        require(not self.s.reference or self.s.reference in ids, "Invalid reference layer")

    def color(self, text: str | None = None) -> np.ndarray:
        return rgba(self.s.color if text is None else text, self.s.swatches)

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def walk(self) -> Iterator[tuple[list[Layer], int, Layer, tuple[Layer, ...]]]:
        def visit(stack: list[Layer], parents: tuple[Layer, ...]):
            for i, layer in enumerate(stack):
                yield stack, i, layer, parents
                if layer.members:
                    yield from visit(layer.members, (*parents, layer))

        return visit(self.s.layers, ())

    def locate(self, key: str | None = None) -> tuple[list[Layer], int, Layer, tuple[Layer, ...]]:
        key = key or self.s.active
        if key.isdecimal():
            key = "L" + key
        for entry in self.walk():
            layer = entry[2]
            if key in (layer.id, layer.name):
                return entry
        raise PaintError(f"Unknown layer '{key}'; run layer list", "no_layer")

    def layer(self, key: str | None = None) -> Layer:
        return self.locate(key)[2]

    def ids(self, text: str) -> set[str]:
        return {self.layer(key.strip()).id for key in text.split(",")}

    def unique(self, base: str, ignore: str = "") -> str:
        require(
            0 < len(base) <= 120
            and base.strip() == base
            and not re.fullmatch(r"L?\d+", base)
            and not any(ch in base for ch in ",=\n\t\x00"),
            "Use a descriptive layer name without commas or =",
        )
        taken = {node.name for _, _, node, _ in self.walk() if node.id != ignore}
        result = base
        n = 2
        while result in taken:
            result = f"{base} {n}"
            n += 1
        return result

    def fresh_id(self) -> str:
        key = f"L{self.s.next_id}"
        self.s.next_id += 1
        return key

    def add(
        self,
        name: str,
        *,
        above: str = "",
        below: str = "",
        into: str = "",
        group: bool = False,
        **kw: Any,
    ) -> Layer:
        require(sum(map(bool, (above, below, into))) <= 1, "Choose one of above=, below=, into=")
        if into:
            parent = self.layer(into)
            if parent.members is None:
                raise PaintError("into= requires a group")
            self.unlocked(parent)
            stack = parent.members
            index = len(stack)
        elif self.s.layers:
            stack, index, _, parents = self.locate(above or below or self.s.active)
            require(all(p.lock != "all" for p in parents), "Group is locked", "locked")
            if not below:
                index += 1
                if not above:
                    while index < len(stack) and stack[index].clip:
                        index += 1
        else:
            stack, index = self.s.layers, 0
        layer = Layer(self.fresh_id(), self.unique(name), members=[] if group else None, **kw)
        stack.insert(index, layer)
        if not group:
            self.planes[layer.id] = Plane(self.box, 4)
        self.s.active = layer.id
        return layer

    def stack_top(self, base: Layer) -> Layer:
        stack, i, _, _ = self.locate(base.id)
        while i + 1 < len(stack) and stack[i + 1].clip:
            i += 1
        return stack[i]

    def unlocked(self, layer: Layer, *, full: bool = False) -> None:
        parents = self.locate(layer.id)[3]
        require(
            layer.lock != "all" and all(p.lock != "all" for p in parents),
            f"{layer.name} or group is locked",
            "locked",
        )
        require(
            not full or layer.lock != "alpha", f"{layer.name}: release alpha lock first", "locked"
        )

    def target(self, call: Call) -> tuple[Layer, str]:
        layer = self.layer(call.opts.get("layer"))
        self.unlocked(layer)
        key = layer.mask if call.b("mask", layer.edit_mask) else layer.id
        require(
            key in self.planes,
            "Add a mask before editing it"
            if key == layer.mask
            else "Select a paint layer, not a group",
        )
        if not layer.visible or any(not p.visible for p in self.locate(layer.id)[3]):
            self.warn(f"{layer.id} is hidden")
        if key == layer.mask and not layer.mask_on:
            self.warn(f"{layer.id} mask is disabled")
        return layer, key

    def selection(self, box: Box) -> np.ndarray | float:
        return self.planes["sel"].read(box) if "sel" in self.planes else 1.0

    def paint(
        self,
        call: Call,
        box: Box,
        paint: np.ndarray,
        coverage: Any = 1.0,
        *,
        mode: str = "normal",
        height: Any = 0.0,
        replace: bool = False,
    ) -> None:
        """Paint, erase, or replace (filters). Coverage excludes paint alpha."""
        layer, key = self.target(call)
        if not box:
            return
        plane = self.planes[key]
        amount = np.clip(coverage * self.selection(box), 0, 1)
        old = plane.read(box)
        if key == layer.mask:
            value = 0.0 if mode == "erase" else luma(paint)
            result = mix(old, value, amount * paint[..., 3])
        elif replace:
            from .color import premul, straight

            if layer.lock == "alpha":
                result = old.copy()
                result[..., :3] = mix(old[..., :3], paint[..., :3], np.asarray(amount)[..., None])
            else:
                result = straight(mix(premul(old), premul(paint), np.asarray(amount)[..., None]))
        else:
            require(
                not (mode == "erase" and layer.lock == "alpha"),
                "Cannot erase with alpha lock",
                "locked",
            )
            result = over(old, paint, amount, mode, layer.lock == "alpha")
        plane.put(result, box)
        if key == layer.id and (layer.height in self.planes or np.any(height)):
            field = self.planes.setdefault(layer.height, Plane(self.box))
            h = field.read(box)
            if mode == "erase":
                h *= 1 - amount * paint[..., 3]
            else:
                h += height * amount * paint[..., 3]
            field.put(h * (result[..., 3] > 0), box)
        changed = np.abs(result - old) > 0.5 / 65535
        support = Box.support(changed.any(-1) if changed.ndim == 3 else changed)
        self.damage = self.damage.union(support.shift(box.x, box.y))
