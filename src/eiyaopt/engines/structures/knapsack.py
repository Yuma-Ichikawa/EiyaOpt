"""Exact maximization of a single nonnegative, integer-weight binary knapsack."""

from __future__ import annotations

import math
import time
from time import perf_counter

from ...schema import Problem, Result

try:
    from eiyaopt import _knapsack
except ImportError:
    _knapsack = None

HAS_NATIVE = _knapsack is not None
Answer = tuple[list[int], bool, int, str]


class Unsupported(ValueError):
    """This instance exceeds the budget of a specialized method.

    start is a feasible point the general route can continue from.
    """

    def __init__(self, message: str, start: dict | None = None):
        super().__init__(message)
        self.start = start


def solve(weights: list[int], profits: list[int], capacity: int, time_limit: float) -> Answer:
    """Return a feasible selection, optimality flag, upper bound and method.

    A timeout preserves a feasible incumbent. The bound is always expressed in
    maximization units. For unsupported problems the caller can try a MILP solver.
    """
    if type(weights) is not list or type(profits) is not list:
        raise TypeError("weights and profits must be lists")
    if len(weights) != len(profits):
        raise ValueError("weights and profits have different lengths")
    if len(weights) > 200_000:
        raise Unsupported("knapsack accepts at most 200,000 items")
    if type(capacity) is not int or not 0 <= capacity <= 10**12:
        raise ValueError("capacity must be an integer in [0, 10^12]")
    if type(time_limit) not in (float, int) or not math.isfinite(time_limit) or time_limit <= 0:
        raise ValueError("time_limit must be finite and positive")
    if _knapsack is None:
        return _python_solve(weights, profits, capacity, time_limit)
    result = _knapsack.solve(weights, profits, capacity, time_limit)
    if result is None:
        raise Unsupported("knapsack exceeded the native frontier or trace memory budget")
    return result


def _python_solve(
    weights: list[int], profits: list[int], capacity: int, time_limit: float
) -> Result:
    """Portable sparse DP, deliberately bounded to protect pure Python clients."""
    start = time.monotonic()
    n = len(weights)
    chosen = [0] * n
    fixed = total_weight = potential = 0
    items = []
    for i, (w, p) in enumerate(zip(weights, profits)):
        if type(w) is not int or not 0 <= w <= 10**12:
            raise ValueError("weights must be integers in [0, 10^12]")
        if type(p) is not int or abs(p) > 10**12:
            raise ValueError("profits must be integers in [-10^12, 10^12]")
        if p > 0 and w <= capacity:
            if w == 0:
                chosen[i] = 1
                fixed += p
            else:
                items.append((i, w, p))
                total_weight += w
                potential += p
    if total_weight <= capacity:
        for i, _, _ in items:
            chosen[i] = 1
        return chosen, True, fixed + potential, "python-reduction"

    # Each mask indexes the remaining items. Keep one best mask per exact weight.
    states = {0: (0, 0)}
    best = best_mask = work = 0
    max_states = 16_000_000 // (256 + len(items) // 7)
    optimal = True
    for j, (_, w, p) in enumerate(items):
        if time.monotonic() - start >= time_limit:
            optimal = False
            break
        work += len(states)
        if len(states) > max_states or work > 2_000_000:
            raise Unsupported("knapsack exceeded the Python DP budget")
        bit = 1 << j
        for used, (score, mask) in list(states.items()):
            new = used + w
            if new <= capacity and score + p > states.get(new, (-1, 0))[0]:
                states[new] = score + p, mask | bit
                if score + p > best:
                    best, best_mask = states[new]
    while best_mask:
        bit = best_mask & -best_mask
        chosen[items[bit.bit_length() - 1][0]] = 1
        best_mask ^= bit
    return chosen, optimal, fixed + (best if optimal else potential), "python-sparse-dp"


def recognize(p: Problem):
    """Partition disjoint integer capacity rows. Complement variables with negative weights."""
    if not p.constraints or len(p.variables) > 200_000:
        return None
    if any(r.op == "==" or not r.rhs.is_integer() for r in p.constraints):
        return None
    if any(v.kind != "binary" or v.lb != 0 or v.ub != 1 for v in p.variables):
        return None
    if not p.offset.is_integer() or any(not c.is_integer() for c in p.objective.values()):
        return None
    sign = 1 if p.sense == "max" else -1
    used = set()
    packs = []
    for r in p.constraints:
        d = 1 if r.op == "<=" else -1
        cap = int(r.rhs) * d
        items = []
        for k, a in r.terms.items():
            if not a:
                continue
            if k in used or not a.is_integer():
                return None
            used.add(k)
            w = int(a) * d
            c = sign * int(p.objective.get(k, 0))
            if w < 0:
                cap -= w
            items.append((k, abs(w), -c if w < 0 else c, w < 0))
        if cap > 10**12:
            return None
        packs.append((r.name, cap, items))
    return sign, used, packs


def run(p: Problem, structure, deadline: float) -> Result:
    sign, used, packs = structure
    x = {
        v.name: int(sign * p.objective.get(v.name, 0) > 0)
        for v in p.variables
        if v.name not in used
    }
    methods = set()
    loss = 0
    for row, capacity, items in packs:
        if capacity < 0:
            return Result(
                status="infeasible",
                engine="knapsack",
                message=f"Constraint {row} cannot be satisfied",
                details={"conflict_rows": [row]},
            )
        if not items:
            continue
        remaining = deadline - perf_counter()
        if remaining <= 0:
            return Result(status="limit", engine="knapsack", message="The time limit was reached")
        gains = [i[2] for i in items]
        selected, optimal, upper, method = solve(
            [i[1] for i in items], gains, capacity, remaining
        )
        achieved = sum(c * b for c, b in zip(gains, selected, strict=True))
        if upper < achieved or (optimal and upper != achieved):
            raise RuntimeError("Inconsistent knapsack bound")
        loss += upper - achieved
        methods.add(method)
        for (k, _, _, flip), bit in zip(items, selected):
            x[k] = 1 - bit if flip else bit
    obj = int(p.offset) + sum(int(c) * x[k] for k, c in p.objective.items())
    return Result(
        status="optimal" if not loss else "feasible",
        engine="knapsack",
        values=x,
        objective=obj,
        bound=obj + sign * loss,
        gap=loss / abs(obj) if obj else (None if loss else 0.0),
        message="Found the optimal solution of the knapsack problem"
        if not loss
        else "Found a feasible solution within the time limit",
        details={"method": ",".join(sorted(methods)), "blocks": len(packs)},
    )
