"""Identical-bin packing and cutting stock, solved by column generation.

The usual model assigns items to numbered bins. Its bins are interchangeable and its relaxation
is weak, so branch and bound drowns in symmetric copies of the same plan. Here whole bin
fillings are the variables. Pricing is an exact knapsack, and rounding up the relaxation nearly
always gives the true number of bins.

    minimize  sum_j c y_j
    subject to sum_j x_ij = d_i  (or >=),   sum_i w_i x_ij <= C y_j
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from time import perf_counter

import numpy as np

from ...matrix import common_step
from ...schema import Problem, Result
from .knapsack import Unsupported

_MAX_CAPACITY = 100_000


@dataclass(frozen=True)
class _Bins:
    items: list[dict[str, str]]  # item -> {bin: variable}
    weights: list[int]
    demand: list[int]
    capacity: int
    bins: list[str]
    cost: float


def recognize(p: Problem) -> _Bins | None:
    """Accept only the pure model: one capacity per bin, one demand per item, nothing else."""
    if len(p.constraints) < 4 or p.sense != "min":
        return None
    opened = {k for k, c in p.objective.items() if c}
    kinds = {v.name: v for v in p.variables}
    if not opened or len({p.objective[k] for k in opened}) != 1:
        return None
    cost = p.objective[next(iter(opened))]
    if cost <= 0 or any(
        kinds[k].kind == "continuous" or (kinds[k].lb, kinds[k].ub) != (0, 1) for k in opened
    ):
        return None
    demands, capacities, links, order = [], {}, [], []
    for r in p.constraints:
        terms = {k: c for k, c in r.terms.items() if c}
        used = [k for k in terms if k in opened]
        sign = 1 if r.op == "<=" else -1
        if not used:
            if r.op == "<=" or r.rhs < 1 or not r.rhs.is_integer():
                return None
            if any(c != 1 for c in terms.values()):
                return None
            demands.append((terms, int(r.rhs)))
        elif len(used) == 2 and len(terms) == 2:
            # y_b - y_a <= 0: bin a must be opened before bin b. Any solution can be renumbered to satisfy it.
            if r.op == "==" or r.rhs or sorted(terms.values()) != [-1, 1]:
                return None
            order.append(tuple(sorted(terms, key=lambda k: terms[k] * sign)))
        elif len(used) == 1 and r.op != "==" and r.rhs == 0:
            y = used[0]
            size = -terms.pop(y) * sign
            if size <= 0 or any(c * sign <= 0 for c in terms.values()):
                return None
            if len(terms) == 1 and y in capacities:
                links.append((y, next(iter(terms)), size / abs(next(iter(terms.values())))))
            elif y in capacities:
                return None
            else:
                capacities[y] = ({k: c * sign for k, c in terms.items()}, size)
        else:
            return None
    if set(capacities) != opened or len(demands) < 2:
        return None
    if len({size for _, size in capacities.values()}) != 1:
        return None
    home = {}
    for y, (terms, _) in capacities.items():
        for k in terms:
            if k in home:
                return None
            home[k] = y
    items, weights = [], []
    for terms, _ in demands:
        places = {}
        found = set()
        for k in terms:
            if k not in home or home[k] in places:
                return None
            places[home[k]] = k
            found.add(capacities[home[k]][0][k])
        if len(found) != 1 or len(places) != len(opened):
            return None
        items.append(places)
        weights.append(found.pop())
    counted = sum(len(t) for t, _ in demands)
    if counted != len(home) or counted + len(opened) != len(p.variables):
        return None
    size = next(iter(capacities.values()))[1]
    step = common_step([*weights, size])
    if step is None or size / float(step) > _MAX_CAPACITY:
        return None
    whole = [round(w / float(step)) for w in weights]
    capacity = round(size / float(step))
    for places, (_, d), w in zip(items, demands, whole, strict=True):
        fits = min(d, capacity // w)
        for k in places.values():
            v = kinds[k]
            if v.kind == "continuous" or v.lb != 0 or (v.ub is not None and v.ub < fits):
                return None
    names = {k: i for i, places in enumerate(items) for k in places.values()}
    for y, k, size in links:
        # A link x <= u y is redundant if u covers every quantity that fits.
        if k not in names or home[k] != y or size < capacity // whole[names[k]]:
            return None
    # The order must be a chain or a part of one, otherwise renumbering could fail.
    ranked = _rank(list(capacities), order)
    if ranked is None:
        return None
    return _Bins(items, whole, [d for _, d in demands], capacity, ranked, cost)


def _rank(bins, order):
    """Sort bins so that every pair (earlier, later) from the order rows is respected."""
    before: dict[str, set[str]] = {b: set() for b in bins}
    for earlier, later in order:
        before[later].add(earlier)
    done, out = set(), []
    pending = list(bins)
    while pending:
        ready = [b for b in pending if before[b] <= done]
        if not ready:
            return None
        out += ready
        done.update(ready)
        pending = [b for b in pending if b not in done]
    return out


def _fill(sizes, counts, capacity):
    """Best-fit decreasing on a multiset. Return a list of patterns."""
    order = sorted(range(len(sizes)), key=lambda i: -sizes[i])
    room: list[int] = []
    patterns: list[Counter] = []
    by_room: dict[int, list[int]] = {}
    import bisect

    levels: list[int] = []
    for i in order:
        for _ in range(counts[i]):
            at = bisect.bisect_left(levels, sizes[i])
            if at == len(levels):
                patterns.append(Counter({i: 1}))
                room.append(capacity - sizes[i])
                b = len(room) - 1
            else:
                level = levels[at]
                b = by_room[level].pop()
                if not by_room[level]:
                    del by_room[level]
                    levels.pop(at)
                patterns[b][i] += 1
                room[b] -= sizes[i]
            if room[b] not in by_room:
                by_room[room[b]] = []
                bisect.insort(levels, room[b])
            by_room[room[b]].append(b)
    return patterns


def _price(sizes, limits, prices, capacity):
    """Most valuable filling of one bin: a bounded knapsack by dynamic programming."""
    best = np.zeros(capacity + 1)
    stages = []
    for i, (w, limit, price) in enumerate(zip(sizes, limits, prices, strict=True)):
        if price <= 1e-12:
            continue
        copies = min(limit, capacity // w)
        chunk = 1
        while copies > 0:
            take = min(chunk, copies)
            weight = take * w
            candidate = best[: capacity + 1 - weight] + take * price
            better = candidate > best[weight:] + 1e-12
            np.copyto(best[weight:], candidate, where=better)
            stages.append((i, take, weight, better))
            copies -= take
            chunk *= 2
    pattern = Counter()
    room = capacity
    for i, take, weight, better in reversed(stages):
        if room >= weight and better[room - weight]:
            pattern[i] += take
            room -= weight
    return float(best[capacity]), pattern


def pack(sizes, counts, capacity: int, deadline: float, limit: int = 0):
    """Fewest bins for a multiset of sizes: patterns, a lower bound and statistics.

    The search ends early once it is known whether limit bins are enough.
    """
    import highspy as h

    best = _fill(sizes, counts, capacity)
    lower = _simple_bound(sizes, counts, capacity)

    def settled():
        return lower >= len(best) or len(best) <= limit or 0 < limit < lower

    columns: list[Counter] = []
    known = set()

    def add(pattern: Counter):
        key = tuple(sorted(pattern.items()))
        if key in known:
            return False
        known.add(key)
        columns.append(pattern)
        index = np.array([i for i, _ in key], dtype=np.int32)
        value = np.array([c for _, c in key], dtype=float)
        master.addCol(1.0, 0.0, h.kHighsInf, len(key), index, value)
        return True

    master = h.Highs()
    master.setOptionValue("output_flag", False)
    master.setOptionValue("threads", 1)
    for c in counts:
        master.addRow(float(c), h.kHighsInf, 0, np.array([], np.int32), np.array([], float))
    for i, w in enumerate(sizes):
        add(Counter({i: min(counts[i], capacity // w)}))
    for pattern in best:
        add(pattern)

    rounds = 0
    solved = settled()
    while not solved and perf_counter() < deadline:
        master.run()
        solution = master.getSolution()
        prices = np.maximum(np.array(solution.row_dual), 0)
        value, pattern = _price(sizes, counts, prices.tolist(), capacity)
        rounds += 1
        # Farley's bound: prices divided by the best filling are feasible for the dual.
        total = float(prices @ counts) / max(1.0, value)
        lower = max(lower, math.ceil(total - 1e-6))
        if settled():
            solved = True
        elif value <= 1 + 1e-9 or not add(pattern):
            break
        if rounds % 20 == 0:
            rounded = _round(solution.col_value, columns, sizes, counts, capacity)
            best = min(best, rounded, key=len)
            solved = settled()
    if not solved and columns and perf_counter() < deadline:
        master.run()
        rounded = _round(master.getSolution().col_value, columns, sizes, counts, capacity)
        best = min(best, rounded, key=len)
        if not settled():
            goal = max(lower, limit)
            whole = _integer(master, columns, sizes, counts, capacity, goal, deadline)
            best = min(best, whole, key=len)
    return best, lower, {"patterns": len(columns), "rounds": rounds}


def run(p: Problem, data: _Bins, deadline: float) -> Result:
    if any(w > data.capacity for w in data.weights):
        return _infeasible("An item does not fit into any bin")
    sizes = sorted(set(data.weights), reverse=True)
    at = {w: i for i, w in enumerate(sizes)}
    counts = [0] * len(sizes)
    for w, d in zip(data.weights, data.demand, strict=True):
        counts[at[w]] += d
    if sum(counts) > 200_000:
        raise Unsupported("packing accepts at most 200,000 pieces")
    best, lower, work = pack(sizes, counts, data.capacity, deadline)
    if lower > len(data.bins):
        return _infeasible("There are too few bins")
    if len(best) > len(data.bins):
        raise Unsupported("packing found no plan within the available bins")
    values = _assign(p, data, best, sizes, at)
    objective = data.cost * len(best) + p.offset
    bound = data.cost * lower + p.offset
    done = lower >= len(best)
    if data.cost.is_integer() and p.offset.is_integer():
        objective, bound = int(objective), int(bound)
    return Result(
        status="optimal" if done else "feasible",
        engine="packing",
        values=values,
        objective=objective,
        bound=objective if done else bound,
        gap=0.0 if done else (objective - bound) / abs(objective),
        message="Found a packing with the fewest bins"
        if done
        else "Found a feasible solution. Optimality is not proven",
        details={"method": "column-generation", **work},
    )


def _infeasible(message):
    return Result(status="infeasible", engine="packing", message=message)


def _simple_bound(sizes, counts, capacity) -> int:
    """Martello and Toth's L2 bound, evaluated at every distinct size."""
    total = sum(w * c for w, c in zip(sizes, counts, strict=True))
    best = math.ceil(total / capacity)
    for limit in [0, *(w for w in sizes if 2 * w <= capacity)]:
        large = [(w, c) for w, c in zip(sizes, counts, strict=True) if w > capacity - limit]
        middle = [
            (w, c)
            for w, c in zip(sizes, counts, strict=True)
            if 2 * w > capacity and w <= capacity - limit
        ]
        small = sum(
            w * c for w, c in zip(sizes, counts, strict=True) if limit <= w and 2 * w <= capacity
        )
        alone = sum(c for _, c in large) + sum(c for _, c in middle)
        room = sum((capacity - w) * c for w, c in middle)
        best = max(best, alone + max(0, math.ceil((small - room) / capacity)))
    return best


def _round(values, columns, sizes, counts, capacity):
    """Keep the integral part of the relaxation and pack the remainder greedily."""
    left = list(counts)
    plan = []
    order = sorted(range(len(values)), key=lambda j: -values[j])
    for passes in (math.floor, math.ceil):
        for j in order:
            if values[j] < 1e-9:
                break
            times = passes(values[j] - 1e-9) if passes is math.ceil else passes(values[j] + 1e-9)
            for _ in range(times):
                pattern = columns[j]
                if any(left[i] < c for i, c in pattern.items()):
                    break
                for i, c in pattern.items():
                    left[i] -= c
                plan.append(pattern)
    return plan + _fill(sizes, left, capacity)


def _integer(master, columns, sizes, counts, capacity, goal, deadline):
    """Solve the restricted master with integral pattern counts."""
    import highspy as h

    n = len(columns)
    master.changeColsIntegrality(n, np.arange(n, dtype=np.int32), np.full(n, 1, dtype=np.uint8))
    master.setOptionValue("time_limit", master.getRunTime() + max(0.05, min(
        20.0, 0.7 * (deadline - perf_counter()))))  # fmt: skip
    master.setOptionValue("objective_target", float(goal))
    master.run()
    if master.getInfo().primal_solution_status != h.SolutionStatus.kSolutionStatusFeasible:
        return _fill(sizes, counts, capacity)
    left, plan = list(counts), []
    for j, v in enumerate(master.getSolution().col_value):
        for _ in range(round(v)):
            trimmed = Counter({i: min(c, left[i]) for i, c in columns[j].items() if left[i]})
            if trimmed:
                plan.append(trimmed)
                for i, c in trimmed.items():
                    left[i] -= c
    return plan + _fill(sizes, left, capacity)


def _assign(p, data: _Bins, plan, sizes, at):
    """Hand the pieces of each size to the items that ask for them."""
    waiting: dict[int, list[list[int]]] = {i: [] for i in range(len(sizes))}
    for item, (w, d) in enumerate(zip(data.weights, data.demand, strict=True)):
        waiting[at[w]].append([item, d])
    values = {v.name: 0 for v in p.variables}
    for name, pattern in zip(data.bins, plan, strict=False):
        values[name] = 1
        for i, count in pattern.items():
            while count:
                item, left = waiting[i][-1]
                take = min(count, left)
                values[data.items[item][name]] += take
                count -= take
                if take == left:
                    waiting[i].pop()
                else:
                    waiting[i][-1][1] -= take
    return values
