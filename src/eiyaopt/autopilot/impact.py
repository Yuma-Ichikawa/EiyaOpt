"""How much better is the plan? Everything here is calculated, nothing is estimated by an AI.

The plan is compared with the one in use today if the material contains it. Otherwise it is
compared with what a careful person does without a solver: meet each requirement in turn with the
cheapest option that is left, then add what pays most until something runs out. Drivers go to the
nearest stop that still fits.
"""

from __future__ import annotations

import math
from itertools import pairwise

import numpy as np

from ..engines.structures import routes
from ..matrix import Matrix
from ..schema import Problem
from ..verify import evaluate, verify

_MAX_NONZEROS = 200_000


class _Hand:
    """A plan that grows by hand: amounts only go up, and no limit is ever exceeded."""

    def __init__(self, p: Problem):
        self.m = m = Matrix(p)
        self.rows, self.columns = m.a, m.a.tocsc()
        self.cost = m.sign * m.cost  # smaller is better
        self.x = np.where(np.isfinite(m.lb), m.lb, np.minimum(0.0, m.ub))
        self.activity = self.rows @ self.x

    def column(self, j):
        a = self.columns
        s, e = a.indptr[j], a.indptr[j + 1]
        return a.indices[s:e], a.data[s:e]

    def row(self, i):
        a = self.rows
        s, e = a.indptr[i], a.indptr[i + 1]
        return a.indices[s:e], a.data[s:e]

    def raise_by(self, j, step):
        at, what = self.column(j)
        self.x[j] += step
        self.activity[at] += what * step

    def room(self, j, wanted, depth=0) -> float:
        """How far x_j can go up. Switches that stand in the way are turned on."""
        m = self.m
        step = min(wanted, m.ub[j] - self.x[j])
        for i, a in zip(*self.column(j), strict=True):
            if step <= 1e-9:
                return 0.0
            if depth and a < 0 and math.isinf(m.upper[i]):
                continue  # "if open, then at least one" is met by what follows
            slack = m.upper[i] - self.activity[i] if a > 0 else self.activity[i] - m.lower[i]
            if abs(a) * step <= slack + 1e-9:
                continue
            if depth < 2:
                self.open(i, a > 0, abs(a) * step - slack, j, depth)
                slack = m.upper[i] - self.activity[i] if a > 0 else self.activity[i] - m.lower[i]
            step = min(step, max(0.0, slack) / abs(a))
        if m.integral[j]:
            step = math.floor(step + 1e-7)
        return step if step > 1e-9 else 0.0

    def open(self, i, above, need, but, depth):
        """Make room in row i with whole decisions such as opening a site or adding a shift."""
        for k, a in zip(*self.row(i), strict=True):
            helps = a < 0 if above else a > 0
            if k == but or not helps or not self.m.integral[k] or need <= 1e-9:
                continue
            step = self.room(k, math.ceil(need / abs(a) - 1e-9), depth + 1)
            if step:
                self.raise_by(k, step)
                need -= abs(a) * step

    def require(self):
        """Meet every lower limit, one after the other, with the cheapest options first."""
        for i in range(len(self.m.lower)):
            at, what = self.row(i)
            order = sorted(
                (self.cost[j] / a, k)
                for k, (j, a) in enumerate(zip(at, what, strict=True))
                if a > 0
            )
            for _, k in order:
                missing = self.m.lower[i] - self.activity[i]
                if missing <= 1e-9:
                    break
                j, a = at[k], what[k]
                wanted = missing / a
                if self.m.integral[j]:
                    wanted = math.ceil(wanted - 1e-9)
                step = self.room(j, wanted)
                if step:
                    self.raise_by(j, step)

    def improve(self):
        for j in np.argsort(self.cost, kind="stable"):
            if self.cost[j] >= 0:
                break
            step = self.room(j, 1e12)
            if step and step < 1e11:
                self.raise_by(j, step)


def _rounds(p: Problem, d) -> dict[str, float] | None:
    """Routes as most people plan them: always to the nearest stop that still fits, or to the one
    that closes first. When nothing fits any more, the next vehicle starts."""
    n, kinds = len(d.cost) - 1, range(len(d.pause))
    best, plan = math.inf, None
    for urgent in (0.0, 0.3, 1.0):
        left, rounds = set(range(1, n + 1)), []
        while left and len(rounds) < d.most:
            at, level, way = 0, [0] * len(d.pause), []
            while True:
                options = []
                for j in left:
                    then = [
                        max((level[k] if at else 0) + int(d.pause[k, at, j]), int(d.low[k, j]))
                        for k in kinds
                    ]
                    fits = all(
                        then[k] <= min(int(d.high[k, j]), int(d.last[k, j])) for k in kinds
                    )
                    if fits and math.isfinite(d.cost[at, j]) and math.isfinite(d.cost[j, 0]):
                        closes = min(float(d.high[k, j]) * d.unit[k] for k in kinds)
                        key = (1 - urgent) * float(d.cost[at, j]) + urgent * closes
                        options.append((key, j, then))
                if not options:
                    break
                _, at, level = min(options)
                way.append(at)
                left.discard(at)
            if not way:
                break
            rounds.append(way)
        if left or len(rounds) < d.fewest:
            continue
        cost = sum(float(d.cost[a, b]) for w in rounds for a, b in pairwise([0, *w, 0]))
        if cost < best:
            best, plan = cost, rounds
    if plan is None:
        return None
    values = d.values(p, plan)
    return values if verify(p, values).valid else None


def by_hand(p: Problem) -> dict[str, float] | None:
    """The plan of a person who decides one thing after the other. None if that leads nowhere."""
    if p.quadratic or p.definitions or sum(len(r.terms) for r in p.constraints) > _MAX_NONZEROS:
        return None
    if deliveries := routes.recognize(p):
        return _rounds(p, deliveries)
    hand = _Hand(p)
    hand.require()
    hand.improve()
    x = hand.m.clean(hand.x)
    if x is None:
        return None
    values = hand.m.values(x)
    return values if verify(p, values).valid else None


def compare(p: Problem, values: dict[str, float], today: dict[str, float] | None = None) -> dict:
    """The best plan next to today's plan, or next to one made by hand."""
    best = float(evaluate(p, values))
    broken: list[str] = []
    if today:
        before = {v.name: float(today.get(v.name, max(0.0, v.lb or 0.0))) for v in p.decisions}
        kind = "today"
        broken = verify(p, before).violations[:5]
    else:
        before, kind = by_hand(p), "by_hand"
    if before is None:
        return {"kind": None, "best": best, "sense": p.sense}
    old = float(evaluate(p, before))
    gain = best - old if p.sense == "max" else old - best
    usage = []
    for r in p.constraints:
        if r.op != "<=" or r.rhs <= 0 or any(c < 0 for c in r.terms.values()):
            continue
        used = [math.fsum(c * v[k] for k, c in r.terms.items()) for v in (before, values)]
        usage.append({"name": r.name, "limit": r.rhs, "before": used[0], "after": used[1]})
    usage.sort(key=lambda u: -abs(u["after"] - u["before"]) / u["limit"])
    changed = sum(abs(before[k] - x) > 1e-6 for k, x in values.items())
    return {
        "kind": kind,
        "sense": p.sense,
        "before": old,
        "best": best,
        "gain": gain,
        "percent": 100 * gain / abs(old) if abs(old) > 1e-9 else None,
        "broken": broken,
        "changed": changed,
        "decisions": len(values),
        "usage": usage[:8],
        "plan": before,
    }
