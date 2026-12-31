"""Are there different plans that are almost as good?"""

from __future__ import annotations

from typing import Any

from ..schema import Constraint, Problem, Result
from ..solver import solve
from ..verify import evaluate


def alternatives(
    p: Problem,
    r: Result,
    *,
    count: int = 3,
    within: float = 0.05,
    time_limit: float = 5,
    **options,
) -> list[dict[str, Any]]:
    """Clearly different plans whose value is within a share of the best one.

    Hop, skip and jump (Brill, 1979): keep the objective nearly optimal and minimize the use of
    whatever the earlier plans used. This works for every kind of variable.
    """
    if not r.values or not 0 <= within <= 1 or not 1 <= count <= 10:
        raise ValueError(
            "Finding other plans needs a solved result and a tolerance between 0 and 1"
        )
    if p.quadratic:
        raise ValueError("Other plans are not available for models with squares or products")
    room = within * max(abs(r.objective - p.offset), 1e-9)
    label = "objective"
    while any(c.name == label for c in p.constraints):
        label += "'"
    worst = r.objective - p.offset + (room if p.sense == "min" else -room)
    guard = Constraint(
        name=label, terms=p.objective, op="<=" if p.sense == "min" else ">=", rhs=worst
    )
    plans, out = [r.values], []
    for _ in range(count):
        used: dict[str, float] = {}
        for plan in plans:
            for k, x in plan.items():
                if abs(x) > 1e-6:
                    # Relative use, so that a large quantity does not drown a yes/no choice.
                    used[k] = used.get(k, 0.0) + 1.0 / x
        if not used:
            break
        q = p.model_copy(
            update={
                "sense": "min",
                "objective": used,
                "offset": 0.0,
                "goals": [],
                "constraints": [*p.constraints, *([guard] if p.objective else [])],
            }
        )
        found = solve(q, time_limit=time_limit, **options)
        if not found.values:
            break
        values = found.values
        if any(all(abs(values[k] - plan[k]) <= 1e-6 for k in values) for plan in plans):
            break
        plans.append(values)
        changes = [
            {"name": k, "from": x, "to": values[k]}
            for k, x in r.values.items()
            if abs(values[k] - x) > 1e-6
        ]
        out.append(
            {
                "objective": evaluate(p, values),
                "values": values,
                "changes": sorted(changes, key=lambda c: -abs(c["to"] - c["from"])),
            }
        )
    better = -1 if p.sense == "max" else 1
    return sorted(out, key=lambda a: better * a["objective"])
