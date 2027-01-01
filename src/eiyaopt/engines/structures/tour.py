"""Travelling salesman models with order variables (Miller, Tucker and Zemlin).

    sum_j x_ij = 1,  sum_i x_ij = 1,  u_i - u_j + M x_ij <= M - 1   for all i, j except the depot

This textbook form has one of the weakest relaxations in use. The recognizer checks that the
rows describe exactly the Hamiltonian cycles. The solver then works on circuits directly: 2-opt
and Or-opt give a tour, CP-SAT's circuit constraint improves it and proves the bound.
"""

from __future__ import annotations

import itertools
import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from time import perf_counter

import numpy as np

from ...matrix import common_step
from ...schema import Problem, Result
from ...verify import dot
from ..solvers import cpsat
from . import circuit
from .knapsack import Unsupported

try:
    from eiyaopt import _tour
except ImportError:
    _tour = None


@dataclass(frozen=True)
class _Tour:
    arcs: dict[tuple[int, int], str]
    order: list[str | None]  # order variable of each city, None for the depot
    first: float  # smallest allowed position


def recognize(p: Problem) -> _Tour | None:
    kinds = {v.name: v for v in p.variables}
    positions = [v for v in p.variables if v.kind != "binary"]
    if len(positions) < 3 or any(p.objective.get(v.name) for v in positions):
        return None
    place = {v.name: i for i, v in enumerate(positions)}
    rows: list[set[str]] = []
    links = {}
    for r in p.constraints:
        terms = {k: c for k, c in r.terms.items() if c}
        if r.op == "==":
            if r.rhs != 1 or any(c != 1 or kinds[k].kind != "binary" for k, c in terms.items()):
                return None
            rows.append(set(terms))
            continue
        sign = 1 if r.op == "<=" else -1
        ends = {terms[k] * sign: k for k in terms if k in place}
        arcs = [k for k in terms if k not in place]
        if len(terms) != 3 or set(ends) != {1, -1} or len(arcs) != 1:
            return None
        big = terms[arcs[0]] * sign
        if r.rhs * sign != big - 1 or big < len(positions):
            return None
        if arcs[0] in links:
            return None
        links[arcs[0]] = place[ends[1]], place[ends[-1]]
    n = len(positions) + 1
    if len(rows) != 2 * n:
        return None
    low = positions[0].lb
    if low is None or any(
        v.lb != low or (v.ub is not None and v.ub < low + n - 2) for v in positions
    ):
        return None
    where: dict[str, list[int]] = {}
    for i, names in enumerate(rows):
        for k in names:
            where.setdefault(k, []).append(i)
    if any(len(ends) != 2 for ends in where.values()):
        return None
    if len(where) + len(positions) != len(p.variables):
        return None
    leave: dict[int, int] = {}
    enter: dict[int, int] = {}
    # An arc between two ordinary cities names both of its rows, once one side is known.
    seen = {}
    for k, (i, j) in links.items():
        if k not in where:
            return None
        seen.setdefault(("out", i), []).append(set(where[k]))
        seen.setdefault(("in", j), []).append(set(where[k]))
    for (side, city), options in seen.items():
        common = set.intersection(*options)
        if len(options) < 2 or len(common) != 1:
            return None
        (leave if side == "out" else enter)[city] = common.pop()
    if len(leave) != n - 1 or len(enter) != n - 1:
        return None
    used = [*leave.values(), *enter.values()]
    rest = set(range(len(rows))) - set(used)
    if len(set(used)) != 2 * (n - 1) or len(rest) != 2:
        return None
    # The depot's rows are told apart by the arcs that leave it.
    a, b = rest
    to_city = {row: city for city, row in enter.items()}
    from_city = {row: city for city, row in leave.items()}
    depot = n - 1
    arcs = {}
    for depot_out, depot_in in ((a, b), (b, a)):
        arcs = {}
        for k, (r, s) in where.items():
            for out, into in ((r, s), (s, r)):
                i = depot if out == depot_out else from_city.get(out)
                j = depot if into == depot_in else to_city.get(into)
                if i is not None and j is not None:
                    break
            else:
                break
            if i == j or (i, j) in arcs or (depot not in (i, j) and links.get(k) != (i, j)):
                break
            arcs[i, j] = k
        else:
            break
        arcs = {}
    if len(arcs) != len(where) or any(kinds[k].lb != 0 for k in where):
        return None
    arcs = {ij: k for ij, k in arcs.items() if kinds[k].ub == 1}
    return _Tour(arcs, [v.name for v in positions] + [None], low)


def _improve(cost, tour, deadline):
    """2-opt style segment moves that keep the direction, so costs may be asymmetric."""
    n = len(tour)
    better = True
    while better and perf_counter() < deadline:
        better = False
        for length in (1, 2, 3):
            i = 0
            while i < n and perf_counter() < deadline:
                t = np.roll(tour, -i)
                segment, rest = t[:length], t[length:]
                before = rest[-1]
                gain = (
                    cost[before, segment[0]] + cost[segment[-1], rest[0]] - cost[before, rest[0]]
                )
                a, b = rest[:-1], rest[1:]
                extra = cost[a, segment[0]] + cost[segment[-1], b] - cost[a, b]
                j = int(np.argmin(extra))
                if extra[j] < gain - 1e-9:
                    tour = np.concatenate([rest[: j + 1], segment, rest[j + 1 :]])
                    better = True
                i += 1
        # Reversal of a segment, with the cost of its arcs in the other direction.
        for i in range(n - 2):
            t = tour
            forward = np.concatenate([[0], np.cumsum(cost[t[:-1], t[1:]])])
            backward = np.concatenate([[0], np.cumsum(cost[t[1:], t[:-1]])])
            j = np.arange(i + 2, n)
            after = t[(j + 1) % n]
            old = cost[t[i], t[i + 1]] + cost[t[j], after] + forward[j] - forward[i + 1]
            new = cost[t[i], t[j]] + cost[t[i + 1], after] + backward[j] - backward[i + 1]
            k = int(np.argmin(new - old))
            if (new - old)[k] < -1e-9:
                stop = j[k]
                tour = np.concatenate([t[: i + 1], t[i + 1 : stop + 1][::-1], t[stop + 1 :]])
                better = True
            if perf_counter() >= deadline:
                break
    return tour


def _start(cost, deadline, seed):
    """Nearest neighbour from several cities, improved, then random restarts of segments."""
    n = len(cost)
    rng = np.random.default_rng(seed)
    best, value = None, np.inf

    def length(t):
        return float(cost[t, np.roll(t, -1)].sum())

    for first in rng.permutation(n)[: min(n, 8)]:
        left = np.ones(n, bool)
        tour = [int(first)]
        left[first] = False
        while len(tour) < n:
            row = np.where(left, cost[tour[-1]], np.inf)
            tour.append(int(np.argmin(row)))
            left[tour[-1]] = False
        tour = _improve(cost, np.array(tour), deadline)
        if length(tour) < value:
            best, value = tour, length(tour)
        if perf_counter() >= deadline:
            return best, value
    while perf_counter() < deadline and n >= 8:
        # Double bridge: exchange two neighbouring segments without reversing them.
        a, b, c = np.sort(rng.choice(np.arange(1, n), 3, replace=False))
        kicked = np.concatenate([best[:a], best[b:c], best[a:b], best[c:]])
        tour = _improve(cost, kicked, deadline)
        if length(tour) < value:
            best, value = tour, length(tour)
    return best, value


def _same_both_ways(cost: np.ndarray, top: float) -> bool:
    """Every pair exists and costs the same in both directions."""
    return bool((cost <= top).sum() >= len(cost) * (len(cost) - 1) and (cost == cost.T).all())


class _Trip:
    """The best trip and the best bound so far, in whole units."""

    def __init__(self, cost: np.ndarray, top: float, deadline: float, threads: int, tell):
        self.cost, self.top, self.deadline, self.threads = cost, top, deadline, threads
        self.tell, self.tour, self.value, self.bound = tell, None, math.inf, -math.inf

    def length(self, tour) -> float:
        return float(self.cost[tour, np.roll(tour, -1)].sum())

    def offer(self, tour):
        value = self.length(tour)
        if value < self.value and value <= self.top * len(tour):
            self.tour, self.value = tour, value
            self.report()

    def report(self, bound: float | None = None):
        if bound is not None:
            self.bound = max(self.bound, bound)
        if self.tour is not None and math.isfinite(self.bound):
            self.tell(self.value, min(self.value, self.bound))

    @property
    def done(self) -> bool:
        return math.ceil(self.bound - 1e-6) >= self.value

    def search(self, order_by: np.ndarray, seconds: float, seed: int, threads: int = 0):
        """Several searches at once, over the cities that order_by calls near."""
        n = len(self.cost)
        whole = np.ascontiguousarray(
            np.where(self.cost <= self.top, self.cost, 4 * n * (self.top + 1))
        )
        whole = whole.astype(np.int64)
        near = np.argsort(order_by + np.diag(np.full(n, np.inf)), axis=1)[:, : min(10, n - 1)]
        near = np.ascontiguousarray(near.astype(np.int32))
        start = np.arange(n) if self.tour is None else self.tour
        start = np.ascontiguousarray(start.astype(np.int32))

        def one(k):
            _, raw = _tour.improve(n, near.shape[1], whole, near, start, seconds, seed + k)
            return np.frombuffer(raw, np.int32).copy()

        threads = threads or self.threads
        with ThreadPoolExecutor(threads) as pool:
            for tour in pool.map(one, range(threads)):
                self.offer(tour)

    def prove(self, cancel=None) -> bool:
        """Bound the length, remove hopeless pairs, and search the rest. True if it is settled."""
        budget = perf_counter() + 0.6 * (self.deadline - perf_counter())
        _, through, lp = circuit.tighten(self.cost, self.tour, self.value, budget, self.report)
        if through is None:
            return False
        if self.done:
            return True
        # The prices show which cities belong together.
        seconds = min(0.002 * len(self.cost), 0.1 * (self.deadline - perf_counter()))
        self.search(through, seconds, 100)
        stop = threading.Event()

        def go_on():
            for seed in itertools.count(1000, 1000):
                if stop.is_set() or self.threads < 2:
                    return
                self.search(through, 0.5, seed, self.threads - 1)

        helper = threading.Thread(target=go_on, daemon=True)
        helper.start()
        try:
            _, final = circuit.branch(
                lp, through, lambda: self.value, self.deadline, self.report, self.offer
            )
        finally:
            stop.set()
            helper.join()
        if final:
            self.bound = self.value
        return final


def _none() -> Result:
    return Result(status="infeasible", engine="tour", message="No route visits every stop")


def run(p: Problem, data: _Tour, deadline: float, *, threads=0, cancel=None, emit=None) -> Result:
    if not cpsat.HAS_CPSAT:
        raise Unsupported("tour needs OR-Tools")
    n = len(data.order)
    sign = 1 if p.sense == "min" else -1
    step = common_step([p.objective.get(k, 0) for k in data.arcs.values()])
    if step is None:
        if any(p.objective.values()):
            raise Unsupported("tour costs do not scale to integers")
        step = 1
    unit = float(step)
    whole = {ij: sign * round(p.objective.get(k, 0) / unit) for ij, k in data.arcs.items()}
    top = max(map(abs, whole.values()), default=0)
    if top * n > 2**50:
        raise Unsupported("tour costs are too large")
    forbidden = (top + 1) * (n + 1) * 4
    cost = np.full((n, n), float(forbidden))
    for (i, j), c in whole.items():
        cost[i, j] = c
    threads = threads or min(8, os.cpu_count() or 1)

    def tell(best, bound):
        if emit:
            best, bound = (sign * v * unit + p.offset for v in (best, bound))
            gap = abs(best - bound) / max(1e-10, abs(best))
            emit({"t": round(perf_counter() - began, 3), "objective": best, "bound": bound,
                  "gap": gap, "source": "circuit"})  # fmt: skip

    began = perf_counter()
    trip = _Trip(cost, top, deadline, threads, tell)
    left = deadline - began
    settled = False
    symmetric = n >= 8 and _tour is not None and _same_both_ways(cost, top)
    if symmetric and (cost[cost <= top] >= 0).all():
        trip.search(cost, min(0.05 * left, 0.002 * n), 0)
        settled = trip.tour is not None and trip.prove(cancel)
    else:
        found, value = _start(cost, began + min(0.08 * left, 0.004 * n), 0)
        if value < forbidden - top * n:
            trip.offer(found)
    if settled:
        return _answer(p, data, trip.tour, sign, unit, None, n)
    if trip.tour is not None and perf_counter() > deadline - 0.1:
        return _answer(p, data, trip.tour, sign, unit, trip.bound, n)
    tour = trip.tour
    cp_model = cpsat.cp_model
    model = cp_model.CpModel()
    arcs = {ij: model.new_bool_var("") for ij in whole}
    model.add_circuit([(i, j, v) for (i, j), v in arcs.items()])
    if {i for i, _ in arcs} != set(range(n)):
        return _none()
    model.minimize(
        cp_model.LinearExpr.weighted_sum(list(arcs.values()), [whole[ij] for ij in arcs])
    )
    if tour is not None:
        chosen = set(zip(tour.tolist(), np.roll(tour, -1).tolist(), strict=True))
        for ij, v in arcs.items():
            model.add_hint(v, ij in chosen)
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = threads
    solver.parameters.max_time_in_seconds = max(0.05, deadline - perf_counter())

    class Watch(cp_model.CpSolverSolutionCallback):
        def on_solution_callback(self):
            tell(self.objective_value, max(trip.bound, self.best_objective_bound))

    with cpsat.stopping(solver, cancel):
        status = solver.solve(model, Watch())
    if status == cp_model.INFEASIBLE:
        return _none()
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        following = {i: j for (i, j), v in arcs.items() if solver.boolean_value(v)}
        order, city = [], n - 1
        for _ in range(n):
            order.append(city)
            city = following[city]
        trip.offer(np.array(order))
    if trip.tour is None:
        return Result(status="limit", engine="tour", message="The time limit was reached")
    done = status == cp_model.OPTIMAL
    bound = None if done else max(trip.bound, solver.best_objective_bound)
    return _answer(p, data, trip.tour, sign, unit, bound, n)


def _answer(p: Problem, data: _Tour, tour, sign, unit, bound, n: int) -> Result:
    """The result for a round trip. Without a bound it is proven."""
    order = np.roll(tour, -int(np.flatnonzero(tour == n - 1)[0])).tolist()
    values = {v.name: 0 for v in p.variables}
    for position, (city, after) in enumerate(zip(order, order[1:] + order[:1], strict=True)):
        if data.order[city] is not None:
            values[data.order[city]] = data.first + position - 1
        values[data.arcs[city, after]] = 1
    objective = dot(p.objective, values, p.offset)
    done = bound is None
    limit = objective if done else sign * bound * unit + p.offset
    return Result(
        status="optimal" if done else "feasible",
        engine="tour",
        values=values,
        objective=objective,
        bound=limit,
        gap=0.0 if done else abs(objective - limit) / max(1e-10, abs(objective)),
        message="Found the shortest tour"
        if done
        else "Found a feasible solution. Optimality is not proven",
        details={"method": "circuit", "cities": n, "picture": _picture(p, data, order)},
    )


def _picture(p: Problem, data: _Tour, order: list[int]) -> dict:
    """The stops in their order, for a drawing of the trip."""
    return {"kind": "trip", "order": order}
