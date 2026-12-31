"""What changes if a number changes?"""

from __future__ import annotations

import math
from typing import Any

from ..schema import Problem
from ..solver import solve


def modify(p: Problem, change: dict[str, Any]) -> Problem:
    """Return a copy with other limits, coefficients or bounds.

    change may contain rhs {constraint: number}, objective {variable: number}, lb and ub
    {variable: number or null}.
    """
    unknown = set(change) - {"rhs", "objective", "lb", "ub"}
    if unknown:
        raise ValueError(f"Only rhs, objective, lb and ub can change, not {', '.join(unknown)}")
    data = p.model_dump()
    by_row = {r["name"]: r for r in data["constraints"]}
    by_var = {v["name"]: v for v in data["variables"]}
    for k, value in (change.get("rhs") or {}).items():
        if k not in by_row:
            raise ValueError(f"Constraint {k} does not exist")
        by_row[k]["rhs"] = float(value)
    for key in ("lb", "ub"):
        for k, value in (change.get(key) or {}).items():
            if k not in by_var:
                raise ValueError(f"Variable {k} does not exist")
            by_var[k][key] = None if value is None else float(value)
    for k, value in (change.get("objective") or {}).items():
        if k not in by_var:
            raise ValueError(f"Variable {k} does not exist")
        data["objective"][k] = float(value)
    return Problem.model_validate(data)


def compare(p: Problem, scenarios: list[dict[str, Any]], *, time_limit: float = 10, **options):
    """Solve named variations of a model. Each scenario has a name and a change."""
    out = []
    for i, item in enumerate(scenarios):
        name = str(item.get("name") or f"#{i + 1}")
        q = modify(p, {k: v for k, v in item.items() if k != "name"})
        r = solve(q, time_limit=time_limit, **options)
        out.append(
            {
                "name": name,
                "status": r.status,
                "objective": r.objective,
                "values": r.values,
                "elapsed": r.elapsed,
            }
        )
    return out


def sweep(
    p: Problem, kind: str, name: str, start: float, stop: float, steps: int = 11, **options
):
    """Objective as one number moves from start to stop."""
    if kind not in ("rhs", "objective", "lb", "ub"):
        raise ValueError("kind must be rhs, objective, lb or ub")
    if not 2 <= steps <= 101 or not (math.isfinite(start) and math.isfinite(stop)):
        raise ValueError("steps must be between 2 and 101")
    at = [start + (stop - start) * i / (steps - 1) for i in range(steps)]
    results = compare(p, [{"name": repr(v), kind: {name: v}} for v in at], **options)
    return [{"at": v, **r} for v, r in zip(at, results, strict=True)]
