"""Several goals in order of importance.

The first goal is solved as usual. Every further one is pursued among the plans that keep the
goals before it at their best value, or within the share of it that the model allows to give up.
"""

from __future__ import annotations

from collections.abc import Callable
from time import perf_counter

from ..expressions import Definitions, Expr
from ..schema import Constraint, Goal, Problem, Result
from ..verify import evaluate


class _Names(Definitions):
    """Definitions whose new names differ from everything in a model."""

    def __init__(self):
        super().__init__()
        self.used: set[str] = set()

    def taken(self, name: str) -> bool:
        return name in self.used


def fresh(name: str, used) -> str:
    while name in used:
        name += "'"
    return name


def toward(p: Problem, goal: Goal) -> Problem:
    """The same limits with another goal."""
    update = {"sense": goal.sense, "objective": goal.objective, "offset": goal.offset}
    return p.model_copy(update=update | {"quadratic": [], "goals": []})


def keep(p: Problem, limit: float, label: str = "goal") -> Problem:
    """The model with one more limit: its goal may not become worse than this value."""
    terms, offset, update = p.objective, p.offset, {}
    if p.quadratic:
        # Products are allowed in a goal only. As definitions they can enter a limit.
        names = _Names.of(p)
        names.used = {v.name for v in p.variables}
        products: dict[tuple[str, str], float] = {}
        for q in p.quadratic:
            products[q.a, q.b] = products.get((q.a, q.b), 0.0) + q.c
        old = len(names.made)
        plain = names.lower(Expr(names, dict(p.objective), p.offset, products))
        terms, offset = plain.terms, plain.constant
        made = list(names.made.values())[old:]
        new = {d.variable for d in made}
        update = {
            "variables": [*p.variables, *(v for v in names.variables() if v.name in new)],
            "definitions": [*p.definitions, *made],
        }
    row = Constraint(
        name=fresh(label, {r.name for r in p.constraints}),
        terms=terms, op="<=" if p.sense == "min" else ">=", rhs=limit - offset,
    )  # fmt: skip
    return p.model_copy(update=update | {"constraints": [*p.constraints, row]})


def lenient(p: Problem, value: float, within: float) -> float:
    """The worst value of the goal that still counts, a little beyond it if it has decimals."""
    room = within * abs(value)
    if not room and not float(value).is_integer():
        room = 1e-9 * max(1.0, abs(value))
    return value + room if p.sense == "min" else value - room


def run(p: Problem, deadline: float, solve: Callable[..., Result]) -> Result:
    """solve(problem, seconds, start) answers one goal."""

    def share(left: int) -> float:
        return max(0.05, (deadline - perf_counter()) / left)

    first = p.model_copy(update={"goals": []})
    r = solve(first, share(1 + len(p.goals)), None)
    if not r.values:
        return r
    values, proven = r.values, r.status == "optimal"
    stages = [{"name": "", "sense": p.sense, "best": r.objective, "proven": proven}]
    current, best = first, r.objective
    for i, goal in enumerate(p.goals):
        current = toward(
            keep(current, lenient(current, best, goal.within), f"goal {i + 1}"), goal
        )
        s = solve(current, share(len(p.goals) - i), values)
        stage = {"name": goal.name, "sense": goal.sense, "best": s.objective}
        stages.append(stage | {"proven": s.status == "optimal"})
        proven &= s.status == "optimal"
        if not s.values:  # time is up, and the plan so far is still valid
            break
        values, best = {k: s.values[k] for k in values}, s.objective
    for stage, goal in zip(stages, [None, *p.goals], strict=False):
        stage["value"] = evaluate(toward(first, goal) if goal else first, values)
    value = stages[0]["value"]
    same = abs(value - r.objective) <= 1e-8 * max(1.0, abs(value))
    # Prices and the course of the search belong to the first goal alone.
    dropped = ("shadow_prices", "reduced_costs")
    details = {k: x for k, x in r.details.items() if k not in dropped} | {"goals": stages}
    return r.model_copy(
        update={
            "status": "optimal" if proven else "feasible",
            "objective": value,
            "values": values,
            "bound": r.bound if same or r.status != "optimal" else None,
            "gap": r.gap if same else None,
            "details": details,
        }
    )
