"""What looks odd about a model, before anybody solves it."""

from __future__ import annotations

import math
from typing import Any

from ..schema import Constraint, Problem


def _range(p: Problem, terms: dict) -> tuple[float, float]:
    """The smallest and largest value of a sum within the limits of its decisions."""
    limits = {v.name: v for v in p.variables}
    low = high = 0.0
    for k, c in terms.items():
        v = limits[k]
        a = -math.inf if v.lb is None else v.lb
        b = math.inf if v.ub is None else v.ub
        low += c * (a if c > 0 else b) if c else 0
        high += c * (b if c > 0 else a) if c else 0
    return low, high


def _limit(p: Problem, row: Constraint) -> tuple[str, dict] | None:
    if not any(row.terms.values()):
        return "empty", {}
    low, high = _range(p, row.terms)
    tiny = 1e-9 * max(1.0, abs(row.rhs))
    if (row.op != ">=" and low > row.rhs + tiny) or (row.op != "<=" and high < row.rhs - tiny):
        return "impossible", {}
    if (row.op == "<=" and high <= row.rhs + tiny) or (row.op == ">=" and low >= row.rhs - tiny):
        return "idle", {}
    return None


def _open_ended(p: Problem) -> list[str]:
    """Decisions that improve the goal and that nothing holds back."""
    sign = 1 if p.sense == "max" else -1
    out = []
    for v in p.decisions:
        gain = sign * p.objective.get(v.name, 0)
        if not gain or (v.ub if gain > 0 else v.lb) is not None:
            continue
        held = any(
            row.op == "==" or (c * gain > 0) == (row.op == "<=")
            for row in p.constraints
            if (c := row.terms.get(v.name))
        )
        if not held:
            out.append(v.name)
    return out


_TEXTS = {
    "impossible": (
        "“{name}” cannot be met, whatever the decisions are.",
        "「{name}」は、どう決めても満たせません。",
    ),
    "endless": (
        "Nothing limits “{name}”, and more of it always improves the goal.",
        "「{name}」には限度がなく、増やすほど目標が良くなります。",
    ),
    "unused": (
        "“{name}” appears neither in the goal nor in a limit.",
        "「{name}」は、目標にも条件にも出てきません。",
    ),
    "empty": (
        "“{name}” limits nothing: all its numbers are 0.",
        "「{name}」の係数はすべて 0 で、何も制限していません。",
    ),
    "idle": (
        "“{name}” holds for every plan, so it changes nothing.",
        "「{name}」はどんな計画でも満たされるので、効いていません。",
    ),
    "goalless": (
        "The goal is empty. Any plan within the limits counts as best.",
        "目標が空です。条件を満たす計画はすべて最良とみなされます。",
    ),
    "units": (
        "The numbers of “{name}” differ by a factor of {factor:.0e}. Check the units.",
        "「{name}」の数の大きさが {factor:.0e} 倍も違います。単位を確認してください。",
    ),
}  # fmt: skip
_MANY = {  # the same remark about more than two things
    "unused": (
        "“{name}” and {count} more appear neither in the goal nor in a limit.",
        "「{name}」ほか {count} 件は、目標にも条件にも出てきません。",
    ),
    "empty": (
        "“{name}” and {count} more limit nothing: all their numbers are 0.",
        "「{name}」ほか {count} 件の係数はすべて 0 で、何も制限していません。",
    ),
    "idle": (
        "“{name}” and {count} more hold for every plan, so they change nothing.",
        "「{name}」ほか {count} 件はどんな計画でも満たされるので、効いていません。",
    ),
    "units": (
        "The numbers of “{name}” and {count} more differ by a factor of {factor:.0e}. Check the units.",
        "「{name}」ほか {count} 件の数の大きさが {factor:.0e} 倍も違います。単位を確認してください。",
    ),
}
_SERIOUS = ("impossible", "endless")


def advise(p: Problem, lang: str = "en", *, most: int = 6) -> list[dict[str, Any]]:
    """Likely mistakes, the serious ones first."""
    found: list[tuple[str, dict]] = []
    curved = {k for d in p.definitions for k in (*d.terms, *d.by)}
    squares = {k for q in p.quadratic for k in (q.a, q.b)}
    if not (p.objective or p.quadratic):
        found.append(("goalless", {"name": ""}))
    if not p.definitions and not p.quadratic:
        found += [("endless", {"name": k}) for k in _open_ended(p)]
    used = {k for r in p.constraints for k, c in r.terms.items() if c}.union(
        p.objective, curved, squares, *(g.objective for g in p.goals)
    )
    found += [("unused", {"name": v.name}) for v in p.decisions if v.name not in used]
    for row in p.constraints:
        if verdict := _limit(p, row):
            found.append((verdict[0], {"name": row.name} | verdict[1]))
        sizes = [abs(c) for c in (*row.terms.values(), row.rhs) if c]
        if sizes and max(sizes) / min(sizes) >= 1e7:
            found.append(("units", {"name": row.name, "factor": max(sizes) / min(sizes)}))
    found.sort(key=lambda q: q[0] not in _SERIOUS)
    texts, short = {}, []
    for kind, more in found:
        count = sum(k == kind for k, _ in found) - 1
        if kind in _MANY and count > 1:
            if kind in texts:
                continue
            texts[kind], more = _MANY[kind], more | {"count": count}
        short.append((kind, more, texts.get(kind, _TEXTS[kind])))
    language = 1 if lang == "ja" else 0
    return [
        {
            "kind": kind,
            "serious": kind in _SERIOUS,
            "name": more["name"],
            "text": text[language].format(**more),
        }
        for kind, more, text in short[:most]
    ]
