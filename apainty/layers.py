"""Structural edits for typed, ordered layer trees. Names are unique; IDs survive renames."""

from __future__ import annotations

import copy
from dataclasses import asdict

import numpy as np

from .color import BLENDS, over
from .model import Document, Layer
from .registry import command
from .render import render, source
from .syntax import Call, PaintError, known, require
from .tiles import Plane

SET = "name opacity blend clip visible hidden lock ref"
PLACE = "above below into"


def describe(d: Document) -> list[dict]:
    rows = []
    for _, _, layer, parents in d.walk():
        row = {k: v for k, v in asdict(layer).items() if k != "members"}
        row.update(
            group=layer.members is not None,
            parent=parents[-1].id if parents else None,
            mask=layer.mask in d.planes,
            height=layer.height in d.planes,
            ref=layer.id == d.s.reference,
        )
        rows.append(row)
    return rows


def configure(d: Document, node: Layer, c: Call) -> None:
    if "name" in c.opts:
        name = c.get("name")
        require(d.unique(name, node.id) == name, f"Layer {name} already exists")
        node.name = name
    require(
        not ("hidden" in c.opts and "visible" in c.opts), "Specify only one of visible or hidden"
    )
    node.visible = not c.b("hidden") if "hidden" in c.opts else c.b("visible", node.visible)
    node.blend = known(c.get("blend", node.blend), BLENDS, "blend")
    node.lock = c.one("lock", "none alpha all", node.lock)
    node.clip = c.b("clip", node.clip)
    node.opacity = c.unit("opacity", node.opacity)
    if "ref" in c.opts:
        if c.b("ref"):
            d.s.reference = node.id
        elif d.s.reference == node.id:
            d.s.reference = ""


def family(layer: Layer):
    yield layer
    for child in layer.members or []:
        yield from family(child)


def discard(d: Document, layer: Layer) -> None:
    for child in family(layer):
        for key in (child.id, child.height, child.mask):
            d.planes.pop(key, None)
        if d.s.reference == child.id:
            d.s.reference = ""


def movable(d: Document, node: Layer) -> None:
    d.unlocked(node, full=True)
    require(all(n.lock == "none" for n in family(node)), "A child is locked", "locked")


def merge(d: Document, node: Layer, stack: list[Layer], i: int) -> None:
    # Merge isolated groups in place; otherwise merge down one layer.
    group = node.members is not None
    require(group or i > 0, "Nothing below this layer")
    start = i if group else i - 1
    bottom = stack[start]
    movable(d, bottom)
    require(not bottom.clip, "Merge from the bottom of a clipping chain first")
    require(bottom.visible and node.visible, "Show both layers before merging")
    image = render(d, stack=stack[start : i + 1])
    for part in stack[start : i + 1]:
        discard(d, part)
    merged = Layer(bottom.id, bottom.name)
    stack[start : i + 1] = [merged]
    d.planes[merged.id] = Plane(d.box, 4)
    d.planes[merged.id].put(image)
    d.s.active = merged.id
    d.damage = d.box


def move(d: Document, c: Call, node: Layer, stack: list[Layer], i: int) -> None:
    c.check(PLACE.split(), 2, 3)
    where = c.args[2] if len(c.args) == 3 else ""
    require(len(c.opts) + bool(where) == 1, "Choose up, down, top, bottom, into=, above= or below=")
    if where:
        positions = {
            "up": min(i + 1, len(stack) - 1),
            "down": max(i - 1, 0),
            "top": len(stack) - 1,
            "bottom": 0,
        }
        stack.insert(positions[known(where, positions, "position")], stack.pop(i))
        return
    position, key = next(iter(c.opts.items()))
    target = d.layer(key)
    require(
        target.id not in {n.id for n in family(node)}, "Cannot move a layer into its own subtree"
    )
    stack.pop(i)
    dest, index, target, parents = d.locate(key)
    require(all(p.lock != "all" for p in parents), "Destination group is locked", "locked")
    if position == "into":
        if target.members is None:
            raise PaintError("into= must be a group")
        d.unlocked(target)
        target.members.append(node)
    else:
        dest.insert(index + int(position == "above"), node)


@command(
    "layer",
    "list|new|set|select|show|hide|rename|dup|del|clear|move|group|ungroup|merge|flatten [ID] ...",
    f"{SET} {PLACE} group fill bg",
    (1, 3),
)
def layers(d: Document, c: Call) -> dict:
    """Manage layers, ordering, clipping, locks and isolated groups. IDs and names both work."""
    op = c.args[0]
    if op == "list":
        c.check((), 1, 1)
        return {"layers": describe(d)}
    if op == "new":
        c.check(f"{SET} {PLACE} group fill".split(), 1, 1)
        group = c.b("group")
        layer = d.add(
            c.get("name", "Group" if group else "Paint"),
            group=group,
            **{k: c.opts[k] for k in PLACE.split() if k in c.opts},
        )
        configure(d, layer, c)
        if "fill" in c.opts:
            require(not group, "Groups have no pixels")
            d.planes[layer.id].put(d.color(c.get("fill")))
            d.damage = d.box
        return {"name": layer.name}
    if op == "flatten":
        c.check(["bg", "name"], 1, 1)
        require(
            all(node.lock == "none" for _, _, node, _ in d.walk()),
            "Unlock layers before flattening",
            "locked",
        )
        image = render(d)
        if "bg" in c.opts:
            image = over(np.broadcast_to(d.color(c.get("bg")), image.shape), image)
        for node in d.s.layers:
            discard(d, node)
        d.s.layers.clear()
        node = d.add(c.get("name", "Merged"))
        d.planes[node.id].put(image)
        d.damage = d.box
        return {"name": node.name}
    if op == "group":
        c.check(SET.split(), 2, 2)
        ids = d.ids(c.args[1])
        stack = d.locate(next(iter(ids)))[0]
        indices = [i for i, node in enumerate(stack) if node.id in ids]
        require(
            len(indices) == len(ids) and indices[-1] - indices[0] + 1 == len(ids),
            "Group consecutive siblings only",
        )
        members = stack[indices[0] : indices[-1] + 1]
        for node in members:
            d.unlocked(node)
        node = Layer(d.fresh_id(), d.unique(c.get("name", "Group")), members=members)
        stack[indices[0] : indices[-1] + 1] = [node]
        d.s.active = node.id
        configure(d, node, c)
        return {"name": node.name}
    stack, i, node, _ = d.locate(c.args[1] if len(c.args) > 1 else None)
    if op == "set":
        c.check(SET.split(), 1, 2)
        configure(d, node, c)
    elif op == "move":
        d.unlocked(node)
        move(d, c, node, stack, i)
    elif op == "rename":
        c.check((), 3, 3)
        configure(d, node, c.sub(name=c.args[2]))
    else:
        c.check((), 1, 2)
        known(op, "select show hide dup del clear ungroup merge".split(), "layer action")
        if op == "select":
            d.s.active = node.id
        elif op in ("show", "hide"):
            node.visible = op == "show"
        elif op == "dup":
            duplicate = copy.deepcopy(node)
            stack.insert(i + 1, duplicate)
            for old, new in zip(family(node), family(duplicate), strict=True):
                new.id = d.fresh_id()
                new.name = d.unique(old.name + " copy")
                for a, b in ((old.id, new.id), (old.mask, new.mask), (old.height, new.height)):
                    if a in d.planes:
                        d.planes[b] = d.planes[a].clone()
            d.s.active = duplicate.id
        else:
            movable(d, node)
            if op == "del":
                removed = {n.id for n in family(node)}
                stack.pop(i)
                discard(d, node)
                require(d.s.layers, "Cannot delete last layer")
                if d.s.active in removed:
                    d.s.active = (stack[min(i, len(stack) - 1)] if stack else d.s.layers[-1]).id
            elif op == "clear":
                require(node.members is None, "Cannot clear a group")
                d.planes[node.id] = Plane(d.box, 4)
                d.planes.pop(node.height, None)
                d.damage = d.box
            elif op == "ungroup":
                if not node.members:
                    raise PaintError("Select a nonempty group")
                stack[i : i + 1] = node.members
                d.planes.pop(node.mask, None)
                if d.s.reference == node.id:
                    d.s.reference = ""
                d.s.active = node.members[-1].id
            else:
                merge(d, node, stack, i)
    return {"target": node.id}


@command(
    "mask",
    "add [white|black|sel|alpha] | edit on|off | enable|disable|apply|del|invert",
    "layer",
    (1, 2),
)
def masks(d: Document, c: Call) -> None:
    """White reveals, black conceals. Painting a mask writes luminance, not layer colour."""
    layer = d.layer(c.opts.get("layer"))
    op = c.args[0]
    d.unlocked(layer, full=op == "apply")
    key = layer.mask
    if op == "add":
        require(key not in d.planes, "Delete or apply the existing mask first")
        initial = known(
            c.args[1] if len(c.args) > 1 else "white",
            ("white", "black", "sel", "alpha"),
            "mask source",
        )
        mask = Plane(d.box)
        if initial == "alpha":
            mask.put(source(d, layer, d.box)[..., 3])
        if initial == "white":
            mask.put(np.array(1, "f"))
        if initial == "sel":
            mask.put(np.asarray(d.selection(d.box)))
        d.planes[key] = mask
        layer.mask_on = True
        return
    require(key in d.planes, "No mask. Use mask add first")
    known(op, "edit enable disable apply del invert".split(), "mask action")
    if op == "edit":
        c.check(["layer"], 2, 2)
        layer.edit_mask = c.sub(on=c.args[1]).b("on")
        return
    c.check(["layer"], 1, 1)
    if op in ("enable", "disable"):
        layer.mask_on = op == "enable"
    elif op == "invert":
        d.planes[key].put(1 - d.planes[key].read())
    else:
        if op == "apply":
            require(layer.members is None, "Rasterize group with layer merge first")
            image = d.planes[layer.id].read()
            image[..., 3] *= d.planes[key].read()
            d.planes[layer.id].put(image)
            d.damage = d.box
        del d.planes[key]
        layer.edit_mask = False


@command("copy cut", "[layer=ID] [name=]", "layer name")
def extract(d: Document, c: Call) -> None:
    """Lift selected pixels to a new layer; cut additionally removes them from the source."""
    layer = d.layer(c.opts.get("layer"))
    require(layer.members is None, "Select a paint layer")
    image = d.planes[layer.id].read()
    amount = d.selection(d.box)
    if c.op == "cut":
        d.unlocked(layer, full=True)
        old = image.copy()
        old[..., 3] *= 1 - amount
        d.planes[layer.id].put(old)
    image[..., 3] *= amount
    new = d.add(c.get("name", layer.name + " lift"), above=d.stack_top(layer).id)
    d.planes[new.id].put(image)
    if layer.height in d.planes:
        h = d.planes[layer.height].read()
        d.planes[new.height] = Plane(d.box)
        d.planes[new.height].put(h * amount)
        if c.op == "cut":
            d.planes[layer.height].put(h * (1 - amount))
    d.damage = d.box
