"""Request boundary shared by the console, Python API and JSON Lines adapter."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import __version__
from .model import Document
from .registry import COMMANDS, validate
from .store import Store, canonical
from .syntax import Call, PaintError, identifier, integer, known, parse, require, size
from .tiles import EMPTY

SPECIAL = {
    "new": "WxH [name= bg=#fff|none dpi=144 seed=1 force=0]",
    "undo": "[steps]",
    "redo": "[steps]",
    "history": "[limit=20]",
    "checkpoint": "NAME [delete=0]",
    "restore": "NAME",
    "verify": "",
    "prune": "keep=N",
    "help": "[command|brushes|filters|blends]",
    "schema": "[command]",
    "version": "",
}


def load_commands() -> None:
    # Registration is explicit: neither the project directory nor its scripts load code.
    from importlib import import_module

    modules = (
        "aids",
        "brushes",
        "compare",
        "drawing",
        "effects",
        "fibers",
        "imaging",
        "inspect",
        "layers",
        "lighting",
        "portrait",
        "transform",
    )
    for module in modules:
        import_module(f".{module}", package=__package__)
    if not {"stroke", "layer", "export", "view", "info", "compare"} <= COMMANDS.keys():
        raise RuntimeError("Incomplete command registry")


def describe(c: Call) -> dict:
    from .brushes import PARAMETERS, PRESETS
    from .color import BLENDS
    from .effects import FILTERS

    c.check((), 0, 1)
    index = {name: spec.describe(name) for name, spec in sorted(COMMANDS.items())}
    for name, usage in SPECIAL.items():
        index[name] = {"usage": (name + " " + usage).strip()}
    if c.op == "version":
        return {"version": __version__}
    topics = {
        "filters": sorted(FILTERS),
        "filter_options": {name: fields.split() for name, fields in sorted(FILTERS.items())},
        "blends": BLENDS,
        "brushes": sorted(PRESETS),
        "parameters": PARAMETERS,
    }
    if c.args:
        key = known(c.args[0], [*topics, *index], "topic")
        return {key: topics.get(key, index.get(key))}
    if c.op == "schema":
        return {"protocol": 1, "version": __version__, "commands": index, **topics}
    return {
        "usage": "apainty [-p DIR] [--json] [--dry-run|--trial] [--brief] [--expect N] command | -c SCRIPT | run FILE|- | serve",
        "start": 'new 1024x768; stroke pts="30,60 120,84 300,40" brush=ink; view',
        "help": "help COMMAND | brushes | parameters | filters | blends; schema for all",
        "commands": sorted(index),
    }


def control(s: Store, c: Call) -> dict:
    head = s.head
    require(s.current, "No project; start with new WxH", "no_project")
    match c.op:
        case "history":
            c.check(["limit"])
            limit = c.i("limit", 20, 1, 1000)
            start = max(0, head["cursor"] - limit + 1)
            return {
                "cursor": head["cursor"],
                "total": len(head["log"]),
                "start": start,
                "log": head["log"][start : start + limit],
                "checkpoints": head["pins"],
            }
        case "undo" | "redo":
            c.check((), 0, 1)
            n = integer(c.args[0], "steps", 1) if c.args else 1
            pos = head["cursor"] + (-n if c.op == "undo" else n)
            require(0 <= pos < len(head["log"]), f"Cannot {c.op} {n}; check history", "history")
            head["cursor"] = pos
            return {"cursor": pos, "label": head["log"][pos]["label"]}
        case "checkpoint" | "restore":
            c.check(["delete"] if c.op == "checkpoint" else [], 1, 1)
            name = identifier(c.args[0])
            if c.op == "restore":
                key = head["pins"][known(name, head["pins"], "checkpoint")]
                s.document(key)
                s.push(key, "restore " + name)
            elif c.b("delete"):
                del head["pins"][known(name, head["pins"], "checkpoint")]
            else:
                head["pins"][name] = s.current
            return {"checkpoint": name}
        case "verify":
            c.check(())
            return s.verify()
        case "prune":
            c.check(["keep"])
            keep = c.i("keep", None, 1)
            cut = max(0, head["cursor"] - keep + 1)
            del head["log"][:cut]
            head["cursor"] -= cut
            return {"forgotten": cut}
    raise PaintError("Run history and help commands separately")


def execute(s: Store, calls: list[Call], label: str) -> list[dict]:
    first = calls[0]
    if first.op in SPECIAL and first.op != "new":
        require(len(calls) == 1, "Run history and help commands separately")
        return [{"op": first.op, **control(s, first)}]
    if first.op == "new":
        first.check("name bg dpi seed force".split(), 1, 1)
        require(
            first.b("force") or not s.current,
            "Project exists; use a different -p DIR or force=1",
            "exists",
        )
        d = Document.create(
            *size(first.args[0]),
            name=first.get("name", "Untitled"),
            bg=first.get("bg", "#fff"),
            dpi=first.i("dpi", 144, 1, 9600),
            seed=first.i("seed", 1, 0, 1_000_000),
        )
    else:
        d = s.document()
    d.output_dir = s.root / "out"
    d.publish = s.publish
    d.baseline = s.baseline
    results = []
    for index, c in enumerate(calls):
        try:
            d.warnings.clear()
            row: dict[str, Any] = {"op": c.op, "line": c.line}
            if index == 0 and c.op == "new":
                row["size"] = [d.box.w, d.box.h]
            else:
                require(c.op not in SPECIAL, "new must be first; history/help commands run alone")
                d.damage = EMPTY
                spec = validate(c)
                row.update(spec.handler(d, c) or {})
                if c.op == "layer":
                    d.validate()
            if d.damage:
                row["bbox"] = d.damage.xywh()
            if d.warnings:
                row["warnings"] = d.warnings.copy()
            row["active"] = d.s.active
            results.append(row)
        except PaintError as exc:
            exc.details.update(line=c.line, op=c.op, index=index)
            if c.op in COMMANDS:
                exc.details["usage"] = COMMANDS[c.op].describe(c.op)["usage"]
            raise
    title = label or (first.op if len(calls) == 1 else f"{first.op} + {len(calls) - 1} operations")
    s.commit(d, title)
    return results


class Project:
    """A project handle does not keep the document open or hold the writer lock between calls."""

    def __init__(self, root: str | Path = ".apainty"):
        self.root = Path(root)
        load_commands()

    def run(
        self,
        script: str | list[dict],
        *,
        expect: int | None = None,
        dry_run: bool = False,
        trial: bool = False,
        brief: bool = False,
        label: str = "",
    ) -> dict:
        return self.run_calls(
            parse(script), expect=expect, dry_run=dry_run, trial=trial, brief=brief, label=label
        )

    def run_calls(
        self,
        calls: list[Call],
        *,
        expect: int | None = None,
        dry_run: bool = False,
        trial: bool = False,
        brief: bool = False,
        label: str = "",
    ) -> dict:
        require(calls, "Expected a command")
        require(
            isinstance(label, str)
            and type(dry_run) is bool
            and (expect is None or type(expect) is int),
            "Expected label:string, dry_run:bool and expect:int",
        )
        require(
            type(trial) is bool and type(brief) is bool and not (trial and dry_run),
            "trial and brief must be boolean; use only one of trial or dry_run",
        )
        if calls[0].op in ("help", "schema", "version"):
            require(len(calls) == 1, "Use help or schema alone")
            return {"ok": True, "results": [describe(calls[0])]}
        store = Store(self.root)
        try:
            with store.transaction(expect=expect, dry=dry_run, trial=trial):
                before = canonical(store.head)
                try:
                    rows = execute(store, calls, label)
                except PaintError as exc:
                    if exc.code not in ("corrupt", "version") and "line" not in exc.details:
                        exc.details.update(line=calls[0].line, op=calls[0].op, index=0)
                    raise
                changed = before != canonical(store.head)
                # Verify wire encodability before publishing any work.
                canonical({"results": rows})
            if calls[0].op == "prune" and not (dry_run or trial):
                rows[0]["removed_objects"] = store.collect()
            if brief and len(rows) > 1:
                # Retain observations, generated layer IDs, warnings and the last receipt.
                keep = {
                    "info",
                    "measure",
                    "pick",
                    "palette",
                    "histogram",
                    "compare",
                    "face",
                    "export",
                    "view",
                }
                rows = [
                    r
                    for i, r in enumerate(rows)
                    if i == len(rows) - 1
                    or r["op"] in keep
                    or {"warnings", "layers", "created"} & r.keys()
                ]
            return {
                "ok": True,
                "revision": store.revision,
                "changed": changed,
                "dry_run": dry_run,
                "trial": trial,
                "count": len(calls),
                "results": rows,
            }
        except OSError as exc:
            raise PaintError(str(exc), "io") from exc
        except MemoryError as exc:
            raise PaintError("Not enough memory; reduce the region or canvas", "limit") from exc
