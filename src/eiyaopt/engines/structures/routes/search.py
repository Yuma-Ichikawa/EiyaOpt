"""The steps from a first plan to a proven one."""

from __future__ import annotations

import math
import os
import queue
import threading
from time import perf_counter, sleep

import numpy as np

from ....matrix import common_step
from ....schema import Problem, Result
from ....verify import evaluate
from ..knapsack import Unsupported
from .choice import Choice
from .columns import Impossible, OutOfTime, Relaxation, Stops, _routes, decode, length
from .model import Deliveries

_MOST_STOPS = 120  # for a proof
_FEW_ROUTES, _MOST_ROUTES = 20_000, 150_000
_MOST_CHOICES = 12_000


class _Done(Exception):
    """The bound has reached the plan, or nobody waits any more."""


class _Crew:
    """Threads that look for better plans by ruin and recreate while the bound is at work."""

    def __init__(self, d: Deliveries, threads: int):
        self.d, self.halt = d, bytearray(1)
        self.data = (len(d.cost) - 1, len(d.pause), d.cost, d.pause, d.low, d.high, d.last)
        self.found: queue.SimpleQueue = queue.SimpleQueue()
        self.best: list[Stops] = []
        self.threads = [
            threading.Thread(target=self._work, args=(k,), daemon=True) for k in range(threads)
        ]

    def improve(self, plan: list[Stops], rounds: int, seconds: float, heat: float, seed: int):
        """A plan as (cost, routes), or None if it misses a stop."""
        d = self.d
        begin = [np.array(r, np.int32).tobytes() for r in plan]
        whole, _, found, _ = _routes.improve(
            self.data, d.fewest, d.most, begin, rounds, seconds, heat, seed, self.halt
        )
        if not whole:
            return None
        routes = [decode(raw) for raw in found]
        return sum(length(d.cost, r) for r in routes), routes

    def _work(self, k: int):
        rounds, turn = 20_000, k
        while not self.halt[0]:
            # In turn: from nothing, and from the best plan with less shaking.
            plan, heat = (self.best, 0.3) if turn % 2 else ([], 2.0)
            result = self.improve(plan, rounds, 60.0, heat, 1000 * (k + 1) + turn)
            if result:
                self.found.put(result)
            rounds, turn = min(2 * rounds, 2_000_000), turn + 1

    def start(self):
        for t in self.threads:
            t.start()

    def stop(self):
        self.halt[0] = 1
        for t in self.threads:
            if t.is_alive():
                t.join()


class _Search:
    def __init__(self, p: Problem, d: Deliveries, deadline, solve_rest, emit, cancel, threads):
        self.p, self.d, self.deadline = p, d, deadline
        self.solve_rest, self.emit, self.cancel = solve_rest, emit, cancel
        self.began, self.n = perf_counter(), len(d.cost) - 1
        self.sign = 1.0 if p.sense == "min" else -1.0
        step = common_step([c for c in d.cost[np.isfinite(d.cost)].tolist() if c])
        self.unit = float(step) if step else 0.0
        self.cost, self.plan, self.low = math.inf, [], -math.inf
        self.proven = -math.inf  # no plan costs less, by listing the routes that it could use
        self.crew = _Crew(d, threads)
        self.details = {"method": "column generation"}

    def left(self) -> float:
        if self.cancel is not None and self.cancel.is_set():
            return 0.0
        return self.deadline - perf_counter()

    def up(self, value: float) -> float:
        """The next cost that a plan can have."""
        return math.ceil(value / self.unit - 1e-6) * self.unit if self.unit else value

    def tell(self, bound: float | None = None):
        if bound is not None:
            self.low = max(self.low, min(self.up(bound), self.cost))
        if self.emit and math.isfinite(self.cost) and math.isfinite(self.low):
            a, b = (self.sign * v + self.p.offset for v in (self.cost, self.low))
            self.emit({"t": round(perf_counter() - self.began, 3), "objective": a, "bound": b,
                       "gap": abs(a - b) / max(1e-10, abs(a)), "source": "routes"})  # fmt: skip

    @property
    def done(self) -> bool:
        return self.low >= self.cost - 1e-9 * max(1.0, abs(self.cost))

    @property
    def room(self) -> float:
        """The most that a better plan can cost."""
        return self.cost - self.unit if self.unit else self.cost

    def watch(self):
        """What the crew found in the meantime."""
        while not self.crew.found.empty():
            self.adopt(self.crew.found.get())
        if self.done or self.left() <= 0:
            raise _Done

    def adopt(self, found):
        if found and found[0] < self.cost - 1e-9:
            self.cost, self.plan = found
            self.crew.best = self.plan
            self.tell()

    def choose(self, routes, relaxation: Relaxation, limit: float) -> bool:
        """The best plan among the routes, if it costs at most limit. False if time ran out."""
        choice = Choice(self.d, routes, relaxation.frozen_cuts)
        bound = choice.shrink(limit, self.deadline, lambda b: self.tell(min(b, limit)))
        self.details["routes"] = len(choice.routes)
        if not choice.routes:
            return True
        if len(choice.routes) > _MOST_CHOICES or self.left() < 0.02:
            return False
        r = self.solve_rest(choice.problem(), None, self.deadline, None)
        if r.values:
            used = [k for k in range(len(choice.routes)) if r.values[f"r{k}"] > 0.5]
            plan = [choice.routes[k][1] for k in used]
            self.adopt((sum(length(self.d.cost, s) for s in plan), plan))
        if r.bound is not None:
            self.tell(min(max(bound, r.bound), limit))
        return r.status in ("optimal", "infeasible")

    def prove(self, relaxation: Relaxation):
        """Bound, list, choose. Every round finishes the proof or brings the bound closer."""
        relaxation.add([(length(self.d.cost, stops), stops) for stops in self.plan])
        last, weak, failed = -math.inf, 0, math.inf
        while True:
            relaxation.converge(self.tell, self.watch)
            relaxation.freeze()
            self.details["columns"] = len(relaxation.routes)
            self.watch()
            room = self.room
            gap = room - relaxation.bound
            gain, last = relaxation.bound - last, relaxation.bound
            weak = weak + 1 if gain < 0.03 * gap else 0
            # Cuts are cheap as long as the labels are, so lists come when cuts bring little.
            if gap < 0.7 * failed and (weak or relaxation.slowest > 0.01 * self.left()):
                listed = relaxation.list(room, _FEW_ROUTES, 0.2 + 0.05 * self.left())
                if listed is None:
                    failed = gap
                elif self.choose(listed, relaxation, room):
                    self.tell(self.cost)  # all plans up to this cost were considered
                    return
            # First what costs the labels nothing, then repetitions, then triples.
            added = relaxation.separate() if weak < 2 else 0
            if not added:
                added = relaxation.remember()
            if (not added or weak) and relaxation.slowest < 0.05 * self.left():
                added += relaxation.separate_triples()
            if not added or weak > 8:
                return

    def widen(self, relaxation: Relaxation) -> bool:
        """Plans within a distance of the bound use routes within that distance only. Look as far
        as the list stays short enough. False if nothing changed."""
        base = max(self.proven, relaxation.frozen.value)
        room = self.room
        width = room - base if math.isfinite(room) else 0.01 * abs(base) + self.unit
        for _ in range(12):
            limit = min(room, base + width)
            seconds = min(3.0 + 0.1 * self.left(), 0.5 * self.left())
            listed = relaxation.list(limit, _MOST_ROUTES, seconds)
            self.watch()
            if listed is not None:
                break
            width *= 0.6
        else:
            return False
        if not self.choose(listed, relaxation, limit):
            return False
        self.tell(self.cost if limit >= room or self.cost <= limit else limit)
        better = limit > self.proven + 1e-3 * (self.unit or abs(room - base))
        self.proven = max(self.proven, limit)
        return better

    def values(self):
        return self.d.values(self.p, self.plan) if self.plan else None

    def result(self) -> Result:
        if not self.plan:
            raise Unsupported("routes found no plan in time")
        values = self.values()
        objective = evaluate(self.p, values)
        limit = objective if self.done else self.sign * self.low + self.p.offset
        known = math.isfinite(limit)
        self.details["picture"] = {"kind": "routes", "routes": [list(r) for r in self.plan]}
        return Result(
            status="optimal" if self.done else "feasible",
            engine="routes",
            values=values,
            objective=objective,
            bound=limit if known else None,
            gap=abs(objective - limit) / max(1e-10, abs(objective)) if known else None,
            details=self.details,
            message="Found the optimal solution"
            if self.done
            else "Found a feasible solution. Optimality is not proven",
        )


def run(
    p: Problem,
    d: Deliveries,
    deadline: float,
    *,
    solve_rest,
    emit=None,
    cancel=None,
    threads=None,
) -> Result:
    n = len(d.cost) - 1
    others = max(1, min(4, threads or os.cpu_count() or 1) - 1)
    search = _Search(p, d, deadline, solve_rest, emit, cancel, others)
    search.adopt(search.crew.improve([], 2000 + 100 * n, 0.1 * search.left(), 2.0, 1))
    search.crew.start()
    try:
        if n > _MOST_STOPS:
            until = perf_counter() + 0.5 * search.left()
            while perf_counter() < until:
                sleep(0.05)
                search.watch()
            raise Unsupported("too many stops for a proof", search.values())
        relaxation = Relaxation(d, perf_counter() + 0.75 * search.left())
        try:
            search.prove(relaxation)
        except OutOfTime:
            pass
        while not search.done:
            search.watch()
            if relaxation.frozen is None or not search.widen(relaxation):
                sleep(0.05)
    except _Done:
        pass
    except Impossible:
        return Result(status="infeasible", engine="routes", message="No feasible solution exists")
    finally:
        search.crew.stop()
    return search.result()
