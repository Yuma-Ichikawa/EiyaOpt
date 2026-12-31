"""Exact maximization of a single nonnegative, integer-weight binary knapsack."""

from __future__ import annotations

import math
import time

try:
    from eiyaopt import _knapsack
except ImportError:
    _knapsack = None

HAS_NATIVE = _knapsack is not None
Result = tuple[list[int], bool, int, str]


class Unsupported(ValueError):
    """This instance exceeds the budget of a specialized method.

    start is a feasible point the general route can continue from.
    """

    def __init__(self, message: str, start: dict | None = None):
        super().__init__(message)
        self.start = start


def solve(weights: list[int], profits: list[int], capacity: int, time_limit: float) -> Result:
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
