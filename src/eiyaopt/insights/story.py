"""Turn a result into sentences."""

from __future__ import annotations

from typing import Any

from ..definitions import complete
from ..schema import Problem, Result
from ..verify import dot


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
    stages = r.details.get("goals", [])
    for stage in stages[1:]:
        if "value" not in stage:
            continue
        name, best = stage["name"], number(stage["value"])
        ends = ("最大", "highest") if stage["sense"] == "max" else ("最小", "lowest")
        add(
            "goal",
            f"「{name}」は {best} で、先の目標を守る範囲での{ends[0]}です。",
            f"“{name}” is {best}, the {ends[1]} that the goals before it allow.",
        )
    if stages and stages[0]["best"] is not None:
        lost = abs(stages[0]["best"] - r.objective)
        if lost > 1e-6 * max(1.0, abs(r.objective)):
            top = number(stages[0]["best"])
            add(
                "goal",
                f"1 つ目の目標だけなら {top} まで届きます。",
                f"The first goal alone could reach {top}.",
            )
            headline = t(
                f"値は {value} です。目標の優先順位と許容幅の中で最も良い計画です。",
                f"The value is {value}, the best plan for your goals in their order.",
            )
    if r.values:
        impact = sorted(
            ((p.objective.get(k, 0) * x, k, x) for k, x in r.values.items() if x),
            key=lambda item: -abs(item[0]),
        )
        shown = [item for item in impact if item[0]][:3] or impact[:3]
        if shown:
            kinds = {v.name: v.kind for v in p.variables}
            names = t("、", ", ").join(
                k if kinds.get(k) == "binary" else f"{k} = {number(x)}" for _, k, x in shown
            )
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
