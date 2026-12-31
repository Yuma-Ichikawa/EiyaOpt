"""The value of a model over two of its decisions, for a picture of the ground it searches."""

from __future__ import annotations

import math

import numpy as np

from .schema import Definition, Problem
from .verify import evaluate

_MOST = 5000  # variables and terms, so that a picture stays instant

_FUNCTIONS = {
    "exp": np.exp, "log": np.log, "sin": np.sin, "cos": np.cos, "tanh": np.tanh, "abs": np.abs,
}  # fmt: skip


def _sum(terms, constant, at):
    total = constant
    for k, c in terms.items():
        total = total + c * at[k]
    return total


def _apply(d: Definition, at):
    x = _sum(d.terms, d.constant, at)
    if d.function == "product":
        return x * _sum(d.by, d.by_constant, at)
    if d.function == "max":
        return np.maximum(x, _sum(d.by, d.by_constant, at))
    if d.function == "power":
        return np.power(x, d.exponent)
    return _FUNCTIONS[d.function](x)


def _range(v, best: float) -> tuple[float, float]:
    """The limits of a decision, or a window around its best value."""
    width = max(2.0, 2 * abs(best))
    low = v.lb if v.lb is not None and best - v.lb < 1e4 else best - width
    high = v.ub if v.ub is not None and v.ub - best < 1e4 else best + width
    return (low, high) if high > low else (low - 1, high + 1)


def survey(p: Problem, values: dict, axes: list[str] | None = None, steps: int = 57) -> dict:
    """Values on a grid. Every other decision keeps its best value."""
    open_ = [v for v in p.decisions if v.kind != "binary" and v.lb != v.ub]
    if axes:
        open_ = [v for name in axes for v in p.decisions if v.name == name]
    size = len(p.variables) + len(p.quadratic) + sum(len(r.terms) for r in p.constraints)
    if len(open_) < 2 or size > _MOST or any(v.name not in values for v in p.decisions):
        raise ValueError("A landscape needs two decisions with a range")
    x, y = open_[:2]
    (x0, x1), (y0, y1) = _range(x, values[x.name]), _range(y, values[y.name])
    across, along = np.linspace(x0, x1, steps), np.linspace(y0, y1, steps)
    at = {v.name: float(values[v.name]) for v in p.decisions}
    at[x.name], at[y.name] = np.meshgrid(across, along)
    with np.errstate(all="ignore"):
        for d in p.definitions:
            at[d.variable] = _apply(d, at)
        height = _sum(p.objective, p.offset, at)
        for q in p.quadratic:
            height = height + q.c * at[q.a] * at[q.b]
        height = np.broadcast_to(height, (steps, steps))
        allowed = np.isfinite(height)
        for r in p.constraints:
            gap = _sum(r.terms, -r.rhs, at)
            if r.op != "==":  # an equation holds on a line that no grid would meet
                allowed = allowed & ((gap if r.op == "<=" else -gap) <= 1e-9 * (1 + abs(r.rhs)))
    return {
        "axes": [x.name, y.name],
        "x": across.tolist(),
        "y": along.tolist(),
        "height": [[float(z) if math.isfinite(z) else None for z in row] for row in height],
        "allowed": allowed.tolist(),
        "best": [float(values[x.name]), float(values[y.name]), float(evaluate(p, values))],
        "slice": len(p.decisions) > 2,
    }
