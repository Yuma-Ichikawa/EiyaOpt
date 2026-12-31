"""What does one goal cost the other?

A plan is on the frontier if no other plan is better in one goal without being worse in the
other. Each point is found by limiting the second goal and solving for the first one, then
solving for the second one at that value (the epsilon-constraint method, Haimes et al., 1971).
"""

from __future__ import annotations

from time import perf_counter
from typing import Any

from ..engines.goals import keep, toward
from ..schema import Goal, Problem, Result
from ..solver import solve
from ..verify import evaluate


def goal_from(p: Problem, name: str) -> Goal:
    """A goal of the model by its name, or using less (or more) of what a limit counts."""
    for goal in p.goals:
        if goal.name == name:
            return goal
    for row in p.constraints:
        if row.name == name:
            sense = "max" if row.op == ">=" else "min"
            return Goal(name=name, sense=sense, objective=row.terms)
    raise ValueError(f"There is no goal and no limit with the name {name}")


def _balance(points: list[dict]) -> int | None:
    """The bend of the curve: the point farthest from the line between both ends."""
    if len(points) < 3:
        return None
    a, b = points[0], points[-1]
    x, y = b["value"] - a["value"], b["other"] - a["other"]
    if not x or not y:
        return None

    def distance(q):  # with both goals measured from 0 to 1
        return (q["value"] - a["value"]) / x - (q["other"] - a["other"]) / y

    best = max(range(len(points)), key=lambda i: abs(distance(points[i])))
    return best if abs(distance(points[best])) > 0.02 else None


def tradeoff(
    p: Problem, second: Goal | str | None = None, *, points: int = 9, time_limit: float = 20,
    **options,
) -> dict[str, Any]:  # fmt: skip
    """Plans from the best first goal to the best second goal, and the best balance.

    second is a Goal, or the name of a goal or a limit of the model. Without it, the first of
    the further goals of the model is used.
    """
    if not 2 <= points <= 50:
        raise ValueError("points must be between 2 and 50")
    if second is None:
        if not p.goals:
            raise ValueError("Name a second goal, or a limit whose use should shrink")
        second = p.goals[0]
    goal = goal_from(p, second) if isinstance(second, str) else second
    first = p.model_copy(update={"goals": []})
    other = toward(first, goal)
    deadline = perf_counter() + time_limit
    runs = 2 * points + 2

    def run(q: Problem, start=None) -> Result:
        nonlocal runs
        seconds = max(0.05, (deadline - perf_counter()) / max(1, runs))
        runs -= 1
        return solve(q, start=start, time_limit=max(seconds, 0.05), **options)

    def finish(r: Result, main: Problem, then: Problem) -> dict | None:
        """Without a loss in `main`, the best value for `then`."""
        if not r.values:
            return None
        value = r.objective
        slack = 0.0 if float(value).is_integer() else 1e-7 * max(1.0, abs(value))
        held = keep(main, value + slack if main.sense == "min" else value - slack)
        s = run(held.model_copy(update=_target(then)), r.values)
        values = {k: s.values[k] for k in r.values} if s.values else r.values
        proven = r.status == "optimal" and s.status == "optimal"
        return {
            "value": evaluate(first, values),
            "other": evaluate(other, values),
            "values": values,
            "proven": proven,
        }

    start = finish(run(first), first, other)
    if start is None:
        raise ValueError("The model has no plan yet. Solve it first")
    end = finish(run(other), other, first)
    found = [start]
    if end and abs(end["other"] - start["other"]) > 1e-9 * max(1.0, abs(start["other"])):
        found.append(end)
        gap = end["other"] - start["other"]
        for i in range(1, points - 1):
            limit = start["other"] + gap * i / (points - 1)
            point = finish(
                run(keep(other, limit).model_copy(update=_target(first))), first, other
            )
            if point:
                found.append(point)
    front = _nondominated(found, p.sense, goal.sense)
    return {
        "first": {"name": p.name, "sense": p.sense},
        "second": {"name": goal.name, "sense": goal.sense},
        "points": front,
        "balance": _balance(front),
        "proven": all(q["proven"] for q in front),
    }


def _target(p: Problem) -> dict:
    """The goal of a model, to be used with the limits of another."""
    keys = ("sense", "objective", "quadratic", "offset", "goals")
    return {k: getattr(p, k) for k in keys}


def _nondominated(found: list[dict], first: str, second: str) -> list[dict]:
    """Sorted from the best first goal to the best second goal, without inferior points."""
    a = 1 if first == "min" else -1
    b = 1 if second == "min" else -1
    out: list[dict] = []
    for q in sorted(found, key=lambda q: (a * q["value"], b * q["other"])):
        tiny = 1e-7 * max(1.0, abs(q["other"]))
        if not out or b * q["other"] < b * out[-1]["other"] - tiny:
            out.append(q)
    return out
