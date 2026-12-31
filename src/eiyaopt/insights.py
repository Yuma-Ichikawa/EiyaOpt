"""Turn a result into sentences, and answer the two usual follow-up questions:
what would make an impossible plan possible, and what changes if a number changes."""

from __future__ import annotations

import math
from typing import Any

from .definitions import complete
from .schema import Constraint, Problem, Result, Variable
from .solver import solve
from .verify import dot, evaluate


def number(x) -> str:
    if x is None:
        return "—"
    if x and (abs(x) < 1e-4 or abs(x) >= 1e12):
        return f"{x:.4g}"
    return f"{x:,.4f}".rstrip("0").rstrip(".")


def rows(p: Problem, values) -> list[dict[str, Any]]:
    """Left-hand side, limit and remaining room of every constraint."""
    out = []
    values = complete(p, values)
    for r in p.constraints:
        lhs = dot(r.terms, values)
        gap = r.rhs - lhs if r.op == "<=" else lhs - r.rhs if r.op == ">=" else abs(lhs - r.rhs)
        scale = max(1.0, abs(r.rhs))
        out.append(
            {
                "name": r.name,
                "op": r.op,
                "activity": lhs,
                "rhs": r.rhs,
                "slack": gap,
                "binding": abs(gap) <= 1e-6 * scale,
                "usage": lhs / r.rhs if r.op == "<=" and r.rhs > 0 and lhs >= 0 else None,
            }
        )
    return out


def explain(p: Problem, r: Result, lang: str = "en") -> dict[str, Any]:
    """A headline, supporting points and suggested next steps in Japanese or English."""
    ja = lang == "ja"

    def t(japanese, english):
        return japanese if ja else english

    points: list[dict[str, str]] = []
    steps: list[str] = []

    def add(kind, japanese, english):
        points.append({"kind": kind, "text": t(japanese, english)})

    goal = t("最大" if p.sense == "max" else "最小", "maximum" if p.sense == "max" else "minimum")
    value = number(r.objective)
    if r.status == "optimal":
        headline = t(
            f"{goal}値は {value} です。これより良い答えはありません。",
            f"The {goal} is {value}. No better plan exists.",
        )
    elif r.status == "feasible":
        headline = t(
            f"条件をすべて満たす答えが見つかりました。現在の値は {value} です。",
            f"Found a plan that meets every constraint. Its value is {value}.",
        )
        if r.bound is not None:
            gap = f"{100 * r.gap:.2f}%" if r.gap is not None else "—"
            add(
                "gap",
                f"理論上の限界は {number(r.bound)} で、改善の余地は最大でも {gap} です。",
                f"The theoretical limit is {number(r.bound)}, at most {gap} away.",
            )
        steps.append(
            t(
                "計算時間を延ばすと改善する可能性があります。",
                "A longer time limit may improve it.",
            )
        )
    elif r.status == "infeasible":
        headline = t(
            "すべての条件を同時に満たす答えはありません。", "No plan satisfies every constraint."
        )
        conflict = r.details.get("conflict_rows") or []
        if conflict:
            names = t("、", ", ").join(conflict[:4])
            add("conflict", f"ぶつかっている条件は {names} です。", f"Conflicting: {names}.")
        steps.append(
            t(
                "どの条件をどれだけ緩めれば解けるかを調べられます。",
                "Ask which limits to relax, and by how much.",
            )
        )
    elif r.status in ("unbounded", "infeasible_or_unbounded"):
        headline = t(
            "値をいくらでも良くできてしまいます。上限が足りません。",
            "The objective can improve forever. A limit is missing.",
        )
        sign = 1 if p.sense == "max" else -1
        loose = [
            v.name
            for v in p.decisions
            if (p.definitions and (v.lb is None or v.ub is None))
            or (sign * p.objective.get(v.name, 0) > 0 and v.ub is None)
            or (sign * p.objective.get(v.name, 0) < 0 and v.lb is None)
        ][:4]
        if loose:
            names = t("、", ", ").join(loose)
            add("open", f"{names} に上限や制約を加えてください。", f"Add a limit to {names}.")
    elif r.status == "limit":
        headline = t(
            "時間内に答えが見つかりませんでした。", "No plan was found within the time limit."
        )
        steps.append(t("計算時間を延ばしてください。", "Increase the time limit."))
    else:
        headline = t("計算を完了できませんでした。", "The solve did not finish.")
        if r.message:
            points.append({"kind": "error", "text": r.message})
    if r.values:
        impact = sorted(
            ((p.objective.get(k, 0) * x, k, x) for k, x in r.values.items() if x),
            key=lambda item: -abs(item[0]),
        )
        shown = [item for item in impact if item[0]][:3] or impact[:3]
        if shown:
            names = t("、", ", ").join(f"{k} = {number(x)}" for _, k, x in shown)
            add("drivers", f"値への影響が大きいのは {names} です。", f"Main drivers: {names}.")
        table = rows(p, r.values)
        binding = [q for q in table if q["binding"] and q["op"] != "=="]
        prices = r.details.get("shadow_prices", {})
        priced = sorted(
            (q for q in binding if abs(prices.get(q["name"], 0)) > 1e-9),
            key=lambda q: -abs(prices[q["name"]]),
        )[:3]
        for q in priced:
            # The dual is the rate of change of the objective when the limit moves up.
            price = prices[q["name"]]
            noun = t(
                "必要量" if q["op"] == ">=" else "限度",
                "requirement" if q["op"] == ">=" else "limit",
            )
            verb = t("増えます" if price > 0 else "減ります", "adds" if price > 0 else "removes")
            add(
                "price",
                f"「{q['name']}」の{noun}を 1 増やすと、値は約 {number(abs(price))} {verb}。",
                f"Raising the {noun} of “{q['name']}” by 1 {verb} about {number(abs(price))}.",
            )
        if binding and not priced:
            names = t("、", ", ").join(q["name"] for q in binding[:4])
            add(
                "bottleneck",
                f"余裕がなく、結果を左右している条件は {names} です。",
                f"No room left in {names}. These shape the result.",
            )
        # Large models link their parts with technical rows, whose use tells a person nothing.
        spare = [q for q in table if q["usage"] is not None and 0.005 <= q["usage"] < 0.9]
        if spare and len(table) <= 50:
            q = min(spare, key=lambda q: q["usage"])
            add(
                "spare",
                f"「{q['name']}」は {100 * q['usage']:.0f}% の使用で、余裕があります。",
                f"“{q['name']}” is only {100 * q['usage']:.0f}% used.",
            )
        if binding and p.constraints:
            steps.append(
                t(
                    "限度の数字を変えて比べると、効く条件が分かります。",
                    "Vary a limit to see what matters.",
                )
            )
    return {"headline": headline, "points": points, "next_steps": steps}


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
