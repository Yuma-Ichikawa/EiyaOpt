"""Weighted interval packing with a checkable dual bound."""

from time import perf_counter

from ...schema import Problem, Result


def recognize(p: Problem):
    if not p.constraints or any(r.op != "<=" or r.rhs != 1 for r in p.constraints):
        return None
    if any(v.kind != "binary" or v.lb != 0 or v.ub != 1 for v in p.variables):
        return None
    if any(not c.is_integer() for c in p.objective.values()) or not p.offset.is_integer():
        return None
    spans = {v.name: (0, 0) for v in p.variables}
    for i, row in enumerate(p.constraints, 1):
        for k, c in row.terms.items():
            if c:
                start, end = spans[k]
                if c != 1 or (end and end != i - 1):
                    return None
                spans[k] = start or i, i
    return spans


def check_prices(p: Problem, prices: list[int], objective: float) -> bool:
    """Verify weak duality independently of the DP on the original rows."""
    if (
        len(prices) != len(p.constraints)
        or any(type(x) is not int or x < 0 for x in prices)
        or not p.offset.is_integer()
        or any(not c.is_integer() for c in p.objective.values())
        or any(v.kind != "binary" or v.lb != 0 or v.ub != 1 for v in p.variables)
    ):
        return False
    sign = 1 if p.sense == "max" else -1
    covered = {v.name: 0 for v in p.variables}
    for price, r in zip(prices, p.constraints):
        if r.op != "<=" or r.rhs != 1:
            return False
        for k, c in r.terms.items():
            if c not in (0, 1):
                return False
            if c:
                covered[k] += price
    # Use the upper bounds x <= 1 for any residual profit.
    residual = sum(max(0, sign * int(p.objective.get(k, 0)) - v) for k, v in covered.items())
    return int(p.offset) + sign * (sum(prices) + residual) == objective


def run(p: Problem, spans, deadline: float) -> Result:
    sign = 1 if p.sense == "max" else -1
    m = len(p.constraints)
    ending = [[] for _ in range(m + 1)]
    x = dict.fromkeys(spans, 0)
    best = [0] * (m + 1)
    last = [None] * (m + 1)
    for k, (s, t) in spans.items():
        gain = sign * int(p.objective.get(k, 0))
        if gain > 0:
            if t:
                ending[t].append((k, s, gain))
            else:
                x[k] = 1
                best[0] += gain
    for t in range(1, m + 1):
        if t % 256 == 1 and perf_counter() >= deadline:
            return Result(status="limit", engine="interval", message="The time limit was reached")
        best[t] = best[t - 1]
        for k, s, gain in ending[t]:
            candidate = best[s - 1] + gain
            if candidate > best[t]:
                best[t], last[t] = candidate, (k, s - 1)
    pos = m
    while pos:
        if last[pos] is None:
            pos -= 1
        else:
            k, pos = last[pos]
            x[k] = 1
    prices = [best[i] - best[i - 1] for i in range(1, m + 1)]
    obj = int(p.offset) + sign * best[m]
    if not check_prices(p, prices, obj):
        return Result(
            status="error", engine="interval", message="The dual bound could not be confirmed"
        )
    return Result(
        status="optimal",
        engine="interval",
        values=x,
        objective=obj,
        bound=obj,
        gap=0,
        message="Found the optimal interval schedule and checked its dual certificate",
        details={"method": "interval-dp", "row_prices": prices},
    )
