"""Bounded numeric expressions. The AST is interpreted, never compiled or evaluated as Python."""

from __future__ import annotations

import ast
import math
import operator
from collections.abc import Callable
from functools import lru_cache

import numpy as np

from .color import mix, smooth
from .syntax import PaintError, known, require

BINARY: dict[type[ast.AST], Callable] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: np.divide,
    ast.Mod: np.mod,
    ast.Pow: np.power,
    ast.Lt: np.less,
    ast.Gt: np.greater,
    ast.LtE: np.less_equal,
    ast.GtE: np.greater_equal,
    ast.Eq: np.equal,
    ast.NotEq: np.not_equal,
}
CONSTANTS = {"pi": math.pi, "tau": math.tau, "e": math.e}
STROKE = "pressure speed length total t index time x y dir curv rand seed size tilt tiltx tilty base".split()
PIXEL = ["u", "v", "r", "th"]


def noise(x):
    lo = np.floor(x)

    def hashed(v):
        return np.mod(np.sin(v * 12.9898 + 17.43) * 43758.5453, 1)

    return mix(hashed(lo), hashed(lo + 1), smooth(x - lo))


FUNCTIONS: dict[str, Callable] = {
    "sin": np.sin,
    "cos": np.cos,
    "tan": np.tan,
    "abs": np.abs,
    "sqrt": np.sqrt,
    "exp": np.exp,
    "log": np.log,
    "floor": np.floor,
    "round": np.rint,
    "sign": np.sign,
    "min": np.minimum,
    "max": np.maximum,
    "mod": np.mod,
    "mix": mix,
    "pow": np.power,
    "step": lambda a, b: np.greater_equal(b, a),
    "clamp": lambda x, a=0, b=1: np.clip(x, a, b),
    "smoothstep": lambda a, b, x: smooth(np.divide(x - a, b - a)),
    "ease": smooth,
    "fract": lambda x: x % 1,
    "sine": lambda x: 0.5 + 0.5 * np.sin(math.tau * x),
    "tri": lambda x: 1 - np.abs(x % 1 * 2 - 1),
    "noise": noise,
    "noise2": lambda x, y: noise(x + noise(y) * 4),
    "where": np.where,
}


@lru_cache(maxsize=256)
def _parse(text: str) -> ast.expr:
    require(len(text) <= 512, "Expression exceeds 512 characters", "limit")
    try:
        expr = ast.parse(text.replace("^", "**").strip(), mode="eval").body
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise PaintError(f"Invalid expression: {text[:80]}", "expression") from exc
    require(sum(1 for _ in ast.walk(expr)) <= 128, "Expression too complex", "limit")
    return expr


def evaluate(text: str, env: dict, signals: dict[str, str]) -> np.ndarray:
    cache = {**CONSTANTS, **env}
    visiting: set[str] = set()
    budget = 512

    def visit(node: ast.AST):
        nonlocal budget
        budget -= 1
        require(budget > 0, "Signal evaluation budget exceeded", "limit")
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, (int, float))
            and not isinstance(node.value, bool)
        ):
            require(abs(node.value) <= 1e9, "Numeric constant too large")
            return np.float64(node.value)
        if isinstance(node, ast.Name):
            name = node.id
            if name not in cache:
                known(name, signals, "signal")
                require(
                    name not in visiting and len(visiting) < 12,
                    f"Circular or too deep signal: {name}",
                )
                visiting.add(name)
                cache[name] = visit(_parse(signals[name]))
                visiting.remove(name)
            return cache[name]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            v = visit(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.BinOp) and type(node.op) in BINARY:
            return BINARY[type(node.op)](visit(node.left), visit(node.right))
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in BINARY:
            return BINARY[type(node.ops[0])](visit(node.left), visit(node.comparators[0]))
        if isinstance(node, ast.IfExp):
            return np.where(visit(node.test), visit(node.body), visit(node.orelse))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            fn = FUNCTIONS[known(node.func.id, FUNCTIONS, "function")]
            # Do not expose optional `out` arguments on numpy ufuncs.
            if isinstance(fn, np.ufunc):
                require(len(node.args) == fn.nin, f"{node.func.id} expects {fn.nin} arguments")
            return fn(*(visit(arg) for arg in node.args))
        raise PaintError(
            "Only arithmetic, comparisons and named numeric functions are allowed", "expression"
        )

    try:
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            result = np.asarray(visit(_parse(text)), dtype="f")
            require(
                np.isfinite(result).all(), "Expression returned non-finite values", "expression"
            )
            return result
    except (ValueError, TypeError, ArithmeticError) as exc:
        raise PaintError(f"Check domain and arguments: {text[:80]}", "expression") from exc
