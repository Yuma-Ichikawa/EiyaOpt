"""What would make an impossible plan possible?"""

from __future__ import annotations

from typing import Any

from ..schema import Constraint, Problem, Variable
from ..solver import solve


def relax(p: Problem, *, time_limit: float = 10, threads: int = 0) -> dict[str, Any]:
    """Smallest total change of the limits, relative to their size, that permits a plan."""
    taken = {v.name for v in p.variables} | {r.name for r in p.constraints}

    def fresh(k):
        while k in taken:
            k += "'"
        taken.add(k)
        return k

    variables, constraints, objective, slack = list(p.variables), [], {}, {}
    for r in p.constraints:
        terms = dict(r.terms)
        weight = 1 / max(1.0, abs(r.rhs))
        weight = max(weight, 1e-9)
        for direction in (1, -1):
            if (direction, r.op) in ((1, "<="), (-1, ">=")):
                pass
            elif r.op != "==":
                continue
            k = fresh(f"{r.name}{'+' if direction > 0 else '-'}")
            variables.append(Variable(name=k))
            terms[k] = -float(direction)
            objective[k] = weight
            slack[k] = (r, direction)
        constraints.append(Constraint(name=r.name, terms=terms, op=r.op, rhs=r.rhs))
    elastic = Problem(
        name="relaxation",
        sense="min",
        variables=variables,
        constraints=constraints,
        objective=objective,
        definitions=p.definitions,
    )
    r = solve(elastic, time_limit=time_limit, threads=threads)
    if not r.values:
        return {"possible": False, "changes": [], "status": r.status}
    changes: dict[str, dict] = {}
    for k, (row, direction) in slack.items():
        amount = r.values[k]
        if amount > 1e-7 * max(1.0, abs(row.rhs)):
            to = row.rhs + direction * amount
            changes[row.name] = {
                "constraint": row.name,
                "op": row.op,
                "from": row.rhs,
                "to": round(to, 9),
                "change": round(direction * amount, 9),
            }
    return {
        "possible": True,
        "status": r.status,
        "changes": sorted(changes.values(), key=lambda c: -abs(c["change"])),
    }
