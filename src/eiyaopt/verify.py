"""Independent evaluation of the *original* model in user units."""

from __future__ import annotations

import math
from collections.abc import Mapping
from numbers import Real

from .definitions import complete
from .schema import Problem, Strict


class Check(Strict):
    valid: bool
    objective: float | int | None
    violations: list[str]
    max_violation: float | None


def dot(terms, values, offset=0):
    # Keep all-integral objectives exact even beyond the binary64 precision range.
    if offset == int(offset) and all(
        int(values[k]) == values[k] and int(c) == c for k, c in terms.items()
    ):
        return int(offset) + sum(int(c) * int(values[k]) for k, c in terms.items())
    return math.fsum([offset, *(values[k] * c for k, c in terms.items())])


def evaluate(model: Problem, values):
    """Objective in user units, exact when every coefficient and value is integral."""
    values = complete(model, values)
    total = dot(model.objective, values, model.offset)
    if not model.quadratic:
        return total
    products = [(q.c, values[q.a], values[q.b]) for q in model.quadratic]
    if isinstance(total, int) and all(int(x) == x for q in products for x in q):
        return total + sum(int(c) * int(a) * int(b) for c, a, b in products)
    return math.fsum([total, *(c * a * b for c, a, b in products)])


def verify(
    model: Problem, values: Mapping[str, float | int], *, tolerance: float = 1e-6
) -> Check:
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("tolerance must be finite and nonnegative")
    if (
        not isinstance(values, Mapping)
        or not len(model.decisions) <= len(values) <= len(model.variables)
        or any(v.name not in values for v in model.decisions)
    ):
        return Check(
            valid=False,
            objective=None,
            violations=["The variables do not match the model"],
            max_violation=None,
        )
    worst = 0.0
    errors = []

    def note(label, residual):
        nonlocal worst
        worst = max(worst, residual)
        if residual > tolerance and len(errors) < 10:
            errors.append(f"{label} ({residual:.6g})")

    try:
        # Values of functions are calculated here, whatever the caller says about them.
        values = complete(model, values)
        for v in model.variables:
            x = values[v.name]
            if isinstance(x, bool) or not isinstance(x, Real) or not math.isfinite(x):
                raise ValueError
            if v.lb is not None:
                note(f"{v.name} lower bound", v.lb - x)
            if v.ub is not None:
                note(f"{v.name} upper bound", x - v.ub)
            if v.kind != "continuous":
                note(f"{v.name} integrality", abs(x - round(x)))
        for r in model.constraints:
            lhs = dot(r.terms, values)
            if not math.isfinite(lhs):
                raise ValueError
            delta = lhs - (int(r.rhs) if r.rhs.is_integer() else r.rhs)
            note(r.name, abs(delta) if r.op == "==" else delta if r.op == "<=" else -delta)
        objective = evaluate(model, values)
        if not math.isfinite(objective):
            raise ValueError
    except (OverflowError, ValueError):
        return Check(
            valid=False,
            objective=None,
            violations=["The solution contains an invalid number"],
            max_violation=None,
        )
    return Check(valid=not errors, objective=objective, violations=errors, max_violation=worst)
