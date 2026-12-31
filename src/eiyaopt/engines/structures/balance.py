"""Balanced resource utilization by bounded meet-in-the-middle search."""

from itertools import combinations_with_replacement
from time import perf_counter

from ...schema import Problem, Result
from ...verify import dot
from .knapsack import Unsupported


def recognize(p: Problem):
    # A row is either a capacity or a capacity with its own explicit nonnegative slack.
    m = len(p.constraints)
    if not 2 <= m <= 8 or len(p.variables) > 34 + m or not p.offset.is_integer():
        return None
    items = [v.name for v in p.variables if v.kind == "binary"]
    slacks = {v.name for v in p.variables if v.kind != "binary"}
    if not 1 <= len(items) <= 34:
        return None
    if any(v.lb != 0 or v.ub != (1 if v.kind == "binary" else None) for v in p.variables):
        return None
    columns = dict.fromkeys(items, 0)
    prices = dict.fromkeys(items, 0)
    free = []
    radix = []
    target = 0
    base = 1
    for row in p.constraints:
        if row.op == ">=" or row.rhs < 0 or not row.rhs.is_integer():
            return None
        slack = None
        size = 0
        for k, a in row.terms.items():
            if a == 0:
                continue
            if a < 0 or not a.is_integer():
                return None
            if k in columns:
                columns[k] += base * int(a)
                prices[k] += int(a)
                size += int(a)
            elif k in slacks and a == 1 and slack is None:
                slack = k
                slacks.remove(k)
            else:
                return None
        if (row.op == "==") != (slack is not None):
            return None
        free.append(slack)
        radix.append(base)
        target += base * int(row.rhs)
        # No sum of the two halves can carry to the next coordinate.
        base *= 1 + max(size, int(row.rhs))
    if slacks:
        return None
    if p.sense == "min":
        if any(k is None or p.objective.get(k) != 1 for k in free) or any(
            p.objective.get(k) for k in items
        ):
            return None
    elif any(p.objective.get(k, 0) != prices[k] for k in items) or any(
        p.objective.get(k) for k in free if k
    ):
        return None
    return items, free, list(columns.values()), target, radix


def _all_sums(columns):
    sums = [0]
    for w in columns:
        sums.extend([v + w for v in sums])
    return sums


def run(p: Problem, structure, deadline):
    names, slacks, cols, target, radix = structure
    mid = (len(cols) + 1) // 2
    left = {value: mask for mask, value in enumerate(_all_sums(cols[:mid]))}
    right = _all_sums(cols[mid:])
    # Integer capacity differences imply integral slack even for continuous slack variables.
    # Prove optimality by excluding all smaller total slack layers. Never call failure infeasible.
    budget = 2_000_000
    for total in range(17):
        for parts in combinations_with_replacement(range(len(radix)), total):
            if perf_counter() >= deadline or budget < len(right):
                raise Unsupported("resource balance search budget exhausted")
            gaps = [parts.count(i) for i in range(len(radix))]
            if any(gap > r.rhs for gap, r in zip(gaps, p.constraints)):
                continue
            goal = target - sum(radix[i] for i in parts)
            budget -= len(right)
            for b, value in enumerate(right):
                a = left.get(goal - value)
                if a is not None:
                    mask = a | (b << mid)
                    x = {name: (mask >> i) & 1 for i, name in enumerate(names)}
                    x.update({k: g for k, g in zip(slacks, gaps) if k is not None})
                    obj = dot(p.objective, x, p.offset)
                    return Result(
                        engine="balance",
                        status="optimal",
                        values=x,
                        objective=obj,
                        bound=obj,
                        gap=0,
                        message="Found the combination with the least unused capacity",
                        details={"method": "meet-in-the-middle", "unused": total},
                    )
    raise Unsupported("resource balance search exhausted 17 layers")
