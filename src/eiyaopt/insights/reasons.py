"""Why is something not part of the plan? Force it, and see what it costs or what it breaks."""

from __future__ import annotations

from typing import Any

from ..schema import Problem, Result
from ..solver import solve
from .replanning import differences
from .scenarios import modify
from .story import number


def _opposite(p: Problem, name: str, was: float) -> float:
    """The question people usually mean: the other answer, or one more, or one less."""
    v = next((v for v in p.decisions if v.name == name), None)
    if v is None:
        raise ValueError(f"There is no decision with the name {name}")
    if v.kind == "binary":
        return 1.0 - round(was)
    more = was + 1
    return more if v.ub is None or more <= v.ub else was - 1


def why_not(
    p: Problem, r: Result, name: str, value: float | None = None, *, time_limit: float = 10,
    lang: str = "en", **options,
) -> dict[str, Any]:  # fmt: skip
    """What happens if a decision takes another value.

    The answer has the cost in units of the goal and the other decisions that would change, or
    the limits that make the value impossible.
    """
    if not r.values:
        raise ValueError("Solve the model first")
    was = r.values.get(name, 0)
    to = _opposite(p, name, was) if value is None else float(value)
    q = modify(p, {"lb": {name: to}, "ub": {name: to}})
    s = solve(q, time_limit=time_limit, **options)
    out: dict[str, Any] = {"name": name, "from": was, "to": to, "status": s.status}
    ja = lang == "ja"
    what = f"{name} = {number(to)}"
    if not s.values:
        conflict = s.details.get("conflict_rows") or []
        out |= {"possible": False if s.status == "infeasible" else None, "conflict": conflict}
        if s.status == "infeasible":
            text = f"{what} は不可能です。" if ja else f"{what} is impossible."
            if conflict:
                names = ("、" if ja else ", ").join(conflict[:4])
                text += f"{names} とぶつかります。" if ja else f" It conflicts with {names}."
        else:
            text = "時間内に分かりませんでした。" if ja else "There was no answer in time."
        return out | {"text": text}
    cost = (r.objective - s.objective) * (1 if p.sense == "max" else -1)
    changes = [c for c in differences(p, r.values, s.values) if c["name"] != name]
    tiny = 1e-7 * max(1.0, abs(r.objective))
    values = number(s.objective), number(r.objective), number(abs(cost))
    if cost > tiny:
        text = (
            f"{what} にすると、値は {values[1]} から {values[0]} になり、{values[2]} 悪くなります。"
            if ja
            else f"With {what} the value is {values[0]} instead of {values[1]}, worse by {values[2]}."
        )
    elif cost < -tiny:
        text = (
            f"{what} にすると、値は {values[0]} に良くなります。"
            if ja
            else f"With {what} the value improves to {values[0]}."
        )
    else:
        text = (
            f"{what} でも値は変わりません。同じくらい良い計画です。"
            if ja
            else f"With {what} the value stays the same. That plan is just as good."
        )
    return out | {
        "possible": True, "objective": s.objective, "cost": cost, "changes": changes,
        "values": s.values, "proven": s.status == "optimal" and r.status == "optimal", "text": text,
    }  # fmt: skip
