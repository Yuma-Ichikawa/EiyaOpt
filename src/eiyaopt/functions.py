"""Nonlinear functions of decisions: exp, log, sqrt, sin, products, quotients, powers and more.

Each use of a function becomes a variable with a definition, such as ``exp#1 = exp(2 x + 1)``.
Objectives and constraints stay linear in these variables, so every format, check and view that
knows linear models still works. Equal definitions share one variable.
"""

from __future__ import annotations

from .definitions import FUNCTIONS, power
from .expressions import Expr


def _apply(function: str, x, exponent: float | None = None):
    if not isinstance(x, Expr):
        x = float(x)
        return power(x, exponent) if function == "power" else FUNCTIONS[function](x)
    return x.owner.define(function, x, exponent=exponent)


def exp(x):
    return _apply("exp", x)


def log(x):
    """The natural logarithm. The argument has to stay positive."""
    return _apply("log", x)


def sqrt(x):
    return _apply("power", x, 0.5)


def sin(x):
    return _apply("sin", x)


def cos(x):
    return _apply("cos", x)


def tan(x):
    return sin(x) / cos(x)


def tanh(x):
    return _apply("tanh", x)


def absolute(x):
    return _apply("abs", x)


def maximum(*items):
    """The largest of some expressions, exactly."""
    items = list(items[0]) if len(items) == 1 and not isinstance(items[0], Expr) else list(items)
    items = [x.constant if isinstance(x, Expr) and x.is_number else x for x in items]
    symbolic = [x for x in items if isinstance(x, Expr)]
    numbers = [float(x) for x in items if not isinstance(x, Expr)]
    if not symbolic:
        return max(numbers)
    best = symbolic[0]
    for x in symbolic[1:] + ([Expr(best.owner, {}, max(numbers))] if numbers else []):
        best = best.owner.define("max", best, by=x)
    return best


def minimum(*items):
    items = list(items[0]) if len(items) == 1 and not isinstance(items[0], Expr) else list(items)
    return -maximum([-x for x in items])


__all__ = [
    "absolute", "cos", "exp", "log", "maximum", "minimum", "sin", "sqrt", "tan", "tanh",
]  # fmt: skip
