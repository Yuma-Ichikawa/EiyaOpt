"""The value of a definition, computed independently of any solver."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping

from .schema import Definition, Problem

FUNCTIONS = {
    "exp": math.exp, "log": math.log, "sin": math.sin, "cos": math.cos, "tanh": math.tanh,
    "abs": abs,
}  # fmt: skip


def power(x: float, exponent: float) -> float:
    if -1e-12 < x < 0 and not exponent.is_integer():
        x = 0.0  # rounding of a sum that cannot be negative
    if x < 0 and not exponent.is_integer() or x == 0 and exponent < 0:
        raise ValueError(f"{x:g} has no power {exponent:g}")
    return x**exponent


def complete(p: Problem, values: Mapping) -> Mapping:
    """Values with those of all functions, calculated from the decisions."""
    if not p.definitions:
        return values
    out = dict(values)
    for d in p.definitions:
        out[d.variable] = value_of(d, out)
    return out


def needed(definitions: Iterable[Definition], names: Iterable[str]) -> list[Definition]:
    """The definitions behind some variables, directly or through others, in their order."""
    names, out = set(names), []
    for d in reversed(list(definitions)):
        if d.variable in names:
            names.update(d.terms, d.by)
            out.append(d)
    return out[::-1]


def value_of(d: Definition, values: dict) -> float:
    """What a definition demands of its variable. ValueError outside of the domain."""

    def side(terms, constant):
        return math.fsum([constant, *(c * values[k] for k, c in terms.items())])

    x = side(d.terms, d.constant)
    if d.function == "product":
        return x * side(d.by, d.by_constant)
    if d.function == "max":
        return max(x, side(d.by, d.by_constant))
    if d.function == "power":
        return power(x, d.exponent)
    return float(FUNCTIONS[d.function](x))
