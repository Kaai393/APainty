"""The dispatcher is also the source of truth for `help` and `schema`."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .model import Document
from .syntax import Call, known

Handler = Callable[[Document, Call], dict | None]


@dataclass(frozen=True)
class Spec:
    usage: str
    purpose: str
    keys: tuple[str, ...]
    arity: tuple[int, int]
    handler: Handler

    def describe(self, op: str) -> dict:
        return {
            "usage": f"{op} {self.usage}".strip(),
            "purpose": self.purpose,
            "options": sorted(self.keys),
            "arity": list(self.arity),
        }


COMMANDS: dict[str, Spec] = {}


def command(
    names: str, usage: str, options: str = "", arity: tuple[int, int] = (0, 0)
) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        for name in names.split():
            if name in COMMANDS:
                raise RuntimeError(f"Duplicate command: {name}")
            COMMANDS[name] = Spec(usage, fn.__doc__ or "", tuple(options.split()), arity, fn)
        return fn

    return register


def validate(c: Call) -> Spec:
    spec = COMMANDS[known(c.op, sorted(COMMANDS), "command")]
    c.check(spec.keys, *spec.arity)
    return spec
