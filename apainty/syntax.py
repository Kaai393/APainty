"""One input language for argv, paintings and structured agent requests."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any

MAX_COMMANDS = 10_000
MAX_INPUT = 4_000_000
MAX_AREA = 12_582_912
MAX_SIDE = 16_384


class PaintError(Exception):
    """Recoverable diagnostic. Do not retry blindly: inspect code, line and hint."""

    def __init__(self, message: str, code: str = "invalid_input", **details: Any):
        super().__init__(message)
        self.code = code
        self.details = details

    def as_dict(self) -> dict:
        return {"code": self.code, "message": str(self), **self.details}


def require(ok: object, message: str, code: str = "invalid_input") -> None:
    if not ok:
        raise PaintError(message, code)


def known(value: str, choices: Iterable[str], what: str) -> str:
    options = tuple(choices)
    if value not in options:
        match = get_close_matches(value, options, n=1)
        tip = f" Did you mean '{match[0]}'?" if match else ""
        raise PaintError(f"Unknown {what} '{value[:100]}'.{tip}", "unknown_name")
    return value


def number(value: object, name: str = "number", low: float = -1e6, high: float = 1e6) -> float:
    try:
        v = float(str(value))
    except (TypeError, ValueError, OverflowError):
        raise PaintError(f"Expected a number for {name}, got '{str(value)[:60]}'") from None
    require(math.isfinite(v) and low <= v <= high, f"{name} must be finite in [{low:g}, {high:g}]")
    return v


def integer(
    value: object, name: str = "integer", low: int = -1_000_000, high: int = 1_000_000
) -> int:
    v = number(value, name, low, high)
    require(v.is_integer(), f"{name} must be an integer")
    return int(v)


def values(
    value: str, count: int | tuple[int, ...], name: str = "coordinates"
) -> tuple[float, ...]:
    parts = value.split(",")
    sizes = (count,) if isinstance(count, int) else count
    require(
        len(parts) in sizes,
        f"{name}: expected {' or '.join(map(str, sizes))} comma-separated numbers",
    )
    return tuple(number(p, name) for p in parts)


def pair(value: str) -> tuple[float, float]:
    x, y = values(value, 2)
    return x, y


def flag(value: object, name: str = "flag") -> bool:
    text = str(value).lower()
    require(text in ("on", "off", "true", "false", "1", "0"), f"{name} must be 1 or 0")
    return text in ("1", "on", "true")


def dimensions(w: int, h: int) -> tuple[int, int]:
    require(
        0 < w <= MAX_SIDE and 0 < h <= MAX_SIDE and w * h <= MAX_AREA,
        f"Canvas must fit {MAX_SIDE} px/side and {MAX_AREA} px total",
        "limit",
    )
    return w, h


def size(text: str) -> tuple[int, int]:
    require(re.fullmatch(r"[0-9]{1,5}[xX][0-9]{1,5}", text), "Expected WxH, e.g. 800x600")
    w, h = text.lower().split("x")
    return dimensions(int(w), int(h))


def identifier(text: str) -> str:
    require(
        re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,47}", text),
        "Use a short name starting with a letter; letters, digits, _ or -",
    )
    return text


@dataclass(frozen=True, slots=True)
class Call:
    op: str
    args: tuple[str, ...]
    opts: dict[str, str]
    line: int = 1

    def check(self, keys: Iterable[str], minimum: int = 0, maximum: int = 0) -> None:
        if not minimum <= len(self.args) <= maximum:
            expected = str(minimum) if minimum == maximum else f"{minimum}..{maximum}"
            raise PaintError(
                f"{self.op}: expected {expected} positional arguments; got {len(self.args)}"
            )
        allowed = set(keys)
        for key in self.opts:
            known(key, sorted(allowed), f"{self.op} option")

    def get(self, key: str, default: Any = None) -> str:
        if key not in self.opts:
            if default is None:
                raise PaintError(f"Missing {key}=")
            return str(default)
        return self.opts[key]

    def n(
        self, key: str, default: float | None = None, low: float = -1e6, high: float = 1e6
    ) -> float:
        return number(self.get(key, default), key, low, high)

    def unit(self, key: str, default: float = 1.0) -> float:
        return self.n(key, default, 0, 1)

    def i(
        self, key: str, default: int | None = None, low: int = -1_000_000, high: int = 1_000_000
    ) -> int:
        return integer(self.get(key, default), key, low, high)

    def b(self, key: str, default: bool = False) -> bool:
        return flag(self.get(key, default), key)

    def point(self, key: str, default: tuple[float, float] | None = None) -> tuple[float, float]:
        if key not in self.opts and default is not None:
            return default
        return pair(self.get(key))

    def one(self, key: str, choices: str, default: str | None = None) -> str:
        return known(self.get(key, default), choices.split(), key)

    def sub(self, **override: str) -> Call:
        return Call(self.op, self.args, {**self.opts, **override}, self.line)


def argv(tokens: Sequence[str], line: int = 1) -> Call:
    require(tokens and all(isinstance(t, str) for t in tokens), "Expected a command")
    args: list[str] = []
    opts: dict[str, str] = {}
    for token in tokens[1:]:
        if "=" not in token:
            args.append(token)
            continue
        key, value = token.split("=", 1)
        require(key and value, f"Incomplete option: {token[:60]}")
        require(key not in opts, f"Duplicate option '{key}'")
        opts[key] = value
    return Call(tokens[0].lower(), tuple(args), opts, line)


def _scan(source: str) -> Iterator[tuple[list[str], int]]:
    """Semicolons and // comments only outside quotes. Hex colours need no escape."""
    for line, raw in enumerate(source.splitlines(), 1):
        if raw.lstrip().startswith("#"):
            continue
        quote = ""
        tokens: list[str] = []
        buf: list[str] = []
        i = 0
        while i < len(raw):
            c = raw[i]
            i += 1
            if quote:
                if c == quote:
                    quote = ""
                elif c == "\\" and i < len(raw) and raw[i] in (quote, "\\"):
                    buf.append(raw[i])
                    i += 1
                else:
                    buf.append(c)
            elif c in "\"'":
                quote = c
            elif c == "/" and raw[i : i + 1] == "/" and not buf:
                break
            elif c.isspace() or c == ";":
                if buf:
                    tokens.append("".join(buf))
                    buf.clear()
                if c == ";" and tokens:
                    yield tokens, line
                    tokens = []
            else:
                buf.append(c)
        if quote:
            raise PaintError("Unclosed quote", line=line)
        if buf:
            tokens.append("".join(buf))
        if tokens:
            yield tokens, line


def parse(source: str | list[dict]) -> list[Call]:
    calls: list[Call] = []
    if isinstance(source, str):
        require(len(source) <= MAX_INPUT, "Script too long", "limit")
        for tokens, line in _scan(source):
            try:
                calls.append(argv(tokens, line))
            except PaintError as exc:
                exc.details["line"] = line
                raise
            require(len(calls) <= MAX_COMMANDS, "Split this batch into smaller passes", "limit")
    else:
        require(isinstance(source, list), "Pass a script string or list of command objects")
        require(len(source) <= MAX_COMMANDS, "Too many commands", "limit")
        for line, item in enumerate(source, 1):
            if not isinstance(item, dict) or set(item) - {"op", "args", "opts"}:
                raise PaintError("Command object keys: op, args, opts", line=line)
            op, args, opts = item.get("op"), item.get("args", []), item.get("opts", {})
            if not isinstance(op, str) or not isinstance(args, list) or not isinstance(opts, dict):
                raise PaintError("Expected op:string, args:list, opts:object", line=line)
            require(
                all(isinstance(x, (str, float, int)) for x in [*args, *opts.values()]),
                "Arguments must be scalars",
            )
            if not op or any(not str(k) or not str(v) for k, v in opts.items()):
                raise PaintError(
                    "Command names, option names and values must be non-empty", line=line
                )
            if any(isinstance(v, float) and not math.isfinite(v) for v in (*args, *opts.values())):
                raise PaintError("Numbers must be finite", line=line)
            calls.append(
                Call(
                    op.lower(),
                    tuple(map(str, args)),
                    {str(k): str(v) for k, v in opts.items()},
                    line,
                )
            )
    require(0 < len(calls) <= MAX_COMMANDS, f"Expected 1..{MAX_COMMANDS} commands")
    return calls
