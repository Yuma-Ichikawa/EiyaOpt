"""The world has changed. How can the new plan stay close to the one people already know?"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..engines.goals import fresh
from ..schema import Constraint, Goal, Problem, Result, Variable
from ..solver import solve
from ..verify import evaluate
from .tradeoff import tradeoff

CHANGES = "changes"


def _closeness(p: Problem, old: Mapping[str, float]) -> tuple[Problem, Goal]:
    """The model with one more goal: the number of decisions that differ from the old plan.

    A decision without limits cannot be counted by a yes/no variable. Its change counts in
    proportion to its old size instead.
    """
    used = {v.name for v in p.variables} | {r.name for r in p.constraints}
    variables, rows, terms, constant = list(p.variables), list(p.constraints), {}, 0.0

    def new(name: str, **more) -> str:
        name = fresh(name, used)
        used.add(name)
        variables.append(Variable(name=name, **more))
        return name

    def limit(name: str, coefficients: dict, rhs: float):
        name = fresh(name, used)
        used.add(name)
        kept = {k: c for k, c in coefficients.items() if c}
        rows.append(Constraint(name=name, terms=kept, op="<=", rhs=rhs))

    for v in p.decisions:
        if v.name not in old:
            continue  # it did not exist before
        was = float(old[v.name])
        if v.lb is not None and was < v.lb or v.ub is not None and was > v.ub:
            constant += 1  # it has to change
            continue
        if v.kind == "binary":
            constant += round(was)
            terms[v.name] = -1.0 if round(was) else 1.0
            continue
        up = None if v.ub is None else v.ub - was
        down = None if v.lb is None else was - v.lb
        if up is None or down is None:
            size = 1 / max(1.0, abs(was))
            moved = new(f"{v.name} moved")
            terms[moved] = size
            limit(f"{v.name} moved up", {v.name: 1.0, moved: -1.0}, was)
            limit(f"{v.name} moved down", {v.name: -1.0, moved: -1.0}, -was)
            continue
        changed = new(f"{v.name} changed", kind="binary")
        terms[changed] = 1.0
        if up > 0:
            limit(f"{v.name} raised", {v.name: 1.0, changed: -up}, was)
        if down > 0:
            limit(f"{v.name} lowered", {v.name: -1.0, changed: -down}, -was)
    extended = p.model_copy(update={"variables": variables, "constraints": rows, "goals": []})
    return extended, Goal(name=CHANGES, sense="min", objective=terms, offset=constant)


def differences(p: Problem, old: Mapping, new: Mapping) -> list[dict[str, Any]]:
    """The decisions that differ, the largest relative change first."""
    out = []
    for v in p.decisions:
        a, b = old.get(v.name), new[v.name]
        if a is None or abs(a - b) > 1e-6 * max(1.0, abs(a)):
            out.append({"name": v.name, "from": a, "to": b})
    return sorted(
        out, key=lambda c: -abs(c["to"] - (c["from"] or 0)) / max(1, abs(c["from"] or 0))
    )


def _clean(p: Problem, values: Mapping) -> dict:
    return {v.name: values[v.name] for v in p.decisions}


def replan(
    p: Problem, old: Mapping[str, float], *, within: float = 0.02, time_limit: float = 20,
    **options,
) -> Result:  # fmt: skip
    """A plan for the new model that changes as little as possible of the old one.

    within is the share of the best possible value that may be given up for it. The result lists
    the changes, and says how many the best plan without this wish would have needed.
    """
    if not 0 <= within <= 1:
        raise ValueError("within must be between 0 and 1")
    extended, goal = _closeness(p, old)
    # The model itself is quicker to solve than the one that counts changes.
    free = solve(p.model_copy(update={"goals": []}), time_limit=0.4 * time_limit, **options)
    if not free.values:
        return free
    goal = goal.model_copy(update={"within": within})
    wanted = extended.model_copy(update={"goals": [goal]})
    r = solve(wanted, time_limit=max(0.1, time_limit - free.elapsed), **options)
    values = _clean(p, r.values) if r.values else free.values
    details = {k: x for k, x in r.details.items() if k != "goals"}
    details["changes"] = differences(p, old, values)
    details["best"] = {
        "objective": free.objective,
        "changes": len(differences(p, old, free.values)),
    }
    value = evaluate(p, values)
    return Result(
        status=r.status if r.values else "feasible",
        engine=r.engine,
        objective=value,
        values=values,
        elapsed=free.elapsed + r.elapsed,
        details=details | {"verified": True},
    )


def closeness(p: Problem, old: Mapping[str, float], **options) -> dict[str, Any]:
    """The trade-off between the value of a plan and the number of changes."""
    extended, goal = _closeness(p, old)
    found = tradeoff(extended, goal, **options)
    for q in found["points"]:
        q["values"] = _clean(p, q["values"])
        q["changes"] = differences(p, old, q["values"])
    return found
