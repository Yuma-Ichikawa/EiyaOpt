"""How good can a plan of routes be? A linear program that chooses among routes.

Labels find the routes that improve it, and what it proves is a bound close to the best plan. Two
kinds of cuts bring it closer: enough vehicles must enter every group of stops (rounded
capacities), and of the routes that share at least two of three stops, one can be used at most
(Chvátal-Gomory cuts of rank 1, Jepsen et al., 2008).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from time import perf_counter

import numpy as np

from ...solvers import highs

try:
    from eiyaopt import _routes
except ImportError:
    _routes = None

Stops = tuple[int, ...]
MOST_TRIPLES = 128  # what a label can remember


class Impossible(Exception):
    """No set of routes reaches every stop."""


class OutOfTime(Exception):
    pass


def decode(raw: bytes) -> Stops:
    return tuple(np.frombuffer(raw, np.int32).tolist())


def length(cost: np.ndarray, stops: Stops) -> float:
    way = [0, *stops, 0]
    return float(cost[way[:-1], way[1:]].sum())


def is_direct(pause: np.ndarray) -> bool:
    """Whether no detour between two stops arrives earlier than the direct way."""
    for kind in pause:
        t = kind[1:, 1:].astype(float)
        t[t < -(2**47)] = np.inf
        np.fill_diagonal(t, 0.0)
        if any((t[:, [k]] + t[[k], :] < t - 1e-9).any() for k in range(len(t))):
            return False
    return True


def as_table(routes: list[Stops]) -> np.ndarray:
    """One row per route: the depot, the stops, and the depot until the end."""
    table = np.zeros((len(routes), max(map(len, routes), default=0) + 2), np.int16)
    for k, stops in enumerate(routes):
        table[k, 1 : len(stops) + 1] = stops
    return table


@dataclass
class Group:
    """Stops that need several vehicles."""

    inside: np.ndarray  # by stop, with the depot first
    least: int

    def counts(self, table: np.ndarray) -> np.ndarray:
        """How often every route enters the group."""
        member = self.inside[table]
        return (member[:, 1:] & ~member[:, :-1]).sum(axis=1)


@dataclass
class Triple:
    """Three stops: at most one route visits two of them."""

    stops: Stops

    def counts(self, table: np.ndarray) -> np.ndarray:
        a, b, c = self.stops
        return ((table == a) | (table == b) | (table == c)).sum(axis=1) // 2


def find_triples(member: np.ndarray, x: np.ndarray, more: float = 1.02):
    """Violated triples of stops from 0, the worst first. member: stops x routes."""
    n, found = len(member), []
    a = member.astype(float)
    pair = (a * x) @ a.T
    for i in range(n - 2):
        rest = a[i + 1 :]
        three = (rest * a[i] * x) @ rest.T
        mine = pair[i, i + 1 :]
        total = mine[:, None] + mine[None, :] + pair[i + 1 :, i + 1 :] - 2 * three
        js, ks = np.nonzero(np.triu(total, 1) > more)
        worth = total[js, ks].tolist()
        found += [
            (w, (i, i + 1 + j, i + 1 + k))
            for w, j, k in zip(worth, js.tolist(), ks.tolist(), strict=True)
        ]
    found.sort(key=lambda f: (-f[0], f[1]))
    return found


@dataclass
class Prices:
    """What native code needs to know about a solution of the linear program."""

    reduced: np.ndarray
    triples: np.ndarray
    amounts: np.ndarray
    value: float


class Relaxation:
    """The linear program over routes, with a price for every stop, for vehicles and for cuts."""

    def __init__(self, d, deadline: float):
        import highspy as h

        self.d, self.n, self.deadline = d, len(d.cost) - 1, deadline
        self.inf = h.kHighsInf
        self.data = (self.n, len(d.pause), d.cost, d.pause, d.low, d.high, d.last)
        self.direct = is_direct(d.pause)
        self.routes: list[tuple[float, Stops]] = []
        self.known: set[Stops] = set()
        self.alive: list[bool] = []
        self.cuts: list[Group | Triple] = []  # one row each, after the stops and the vehicles
        self.seen: set = set()
        self.frozen: Prices | None = None
        self.slowest = 0.0  # seconds of the last complete pricing
        self.demand = self._demand()
        both = d.cost + d.cost.T
        order = np.argsort(
            np.where(np.isfinite(both), both, np.inf)[1:, 1:], axis=1, kind="stable"
        )
        self.near = np.zeros((self.n + 1, self.n + 1), np.uint8)
        for j in range(self.n):
            self.near[j + 1, order[j, :9] + 1] = 1
            self.near[j + 1, j + 1] = 1
        self.s = s = highs.new_solver()
        s.setOptionValue("threads", 1)
        none = np.array([], np.int32), np.array([], float)
        for _ in range(self.n):
            s.addRow(1.0, 1.0, 0, *none)
        s.addRow(float(d.fewest), float(min(d.most, self.n)), 0, *none)
        # Until the routes reach every stop, one may be skipped at a price.
        self.penalty = 4.0 * float(np.abs(d.cost[np.isfinite(d.cost)]).max()) + 1.0
        for i in range(self.n + 1):
            s.addCol(self.penalty, 0.0, self.inf, 1, np.array([i], np.int32), np.ones(1))
        self.slacks = self.n + 1
        self.bound = -math.inf
        self.value, self.duals, self.x = 0.0, np.zeros(self.n + 1), np.zeros(0)

    def _demand(self) -> list[tuple[np.ndarray, int]]:
        """Quantities that depend on the stop alone, such as loads, and how much one route can hold."""
        out = []
        for c in range(len(self.d.pause)):
            p = self.d.pause[c]
            arcs = np.isfinite(self.d.cost)
            arcs[0], arcs[:, 0] = False, False
            least = np.where(arcs, p, np.iinfo(np.int64).max).min(axis=0)[1:]
            first = np.where(np.isfinite(self.d.cost[0, 1:]), p[0, 1:], self.d.low[c, 1:])
            amount = np.minimum(least, first)
            room = int(np.minimum(self.d.high[c, 1:], self.d.last[c, 1:]).max())
            if (amount >= 0).all() and amount.sum() > room > 0:
                out.append((amount.astype(np.int64), room))
        return out

    def add(self, routes: list[tuple[float, Stops]]) -> int:
        """Columns for the routes that are new."""
        fresh = []
        for cost, stops in routes:
            if stops not in self.known:
                self.known.add(stops)
                fresh.append((cost, stops))
        if not fresh:
            return 0
        table = as_table([stops for _, stops in fresh])
        counts = np.zeros((len(fresh), self.n + 1 + len(self.cuts)))
        for k, (_, stops) in enumerate(fresh):
            np.add.at(counts[k], np.array(stops) - 1, 1.0)
        counts[:, self.n] = 1.0
        for q, cut in enumerate(self.cuts):
            counts[:, self.n + 1 + q] = cut.counts(table)
        which, rows = np.nonzero(counts)
        starts = np.searchsorted(which, np.arange(len(fresh)))
        cost = np.array([c for c, _ in fresh])
        self.s.addCols(
            len(fresh), cost, np.zeros(len(fresh)), np.full(len(fresh), self.inf), len(rows),
            starts.astype(np.int32), rows.astype(np.int32), counts[which, rows],
        )  # fmt: skip
        self.routes += fresh
        self.alive += [True] * len(fresh)
        return len(fresh)

    def solve(self):
        self.s.run()
        solution = self.s.getSolution()
        self.x = np.array(solution.col_value)
        self.duals = np.array(solution.row_dual)
        self.value = self.s.getInfo().objective_function_value

    def prices(self) -> Prices:
        """The cost of every arc after the prices of stops, vehicles and groups, and the triples."""
        out = self.d.cost.copy()
        out[:, 1:] -= self.duals[: self.n]
        out[0, 1:] -= self.duals[self.n]
        triples, amounts = [], []
        for cut, y in zip(self.cuts, self.duals[self.n + 1 :].tolist(), strict=True):
            if isinstance(cut, Group):
                if y:
                    out[np.ix_(~cut.inside, cut.inside)] -= y
            elif y < 0:
                triples += cut.stops
                amounts.append(-y)
        return Prices(
            np.ascontiguousarray(out),
            np.array(triples, np.int32),
            np.array(amounts, float),
            self.value,
        )

    def native(self, at: Prices) -> tuple:
        return self.data, at.reduced, at.triples, at.amounts, self.near

    def converge(self, tell=None, watch=None):
        """Generate routes until no other one can help."""
        quick = True
        while True:
            if watch:
                watch()
            self.solve()
            left = self.deadline - perf_counter()
            if left <= 0:
                raise OutOfTime
            at = self.prices()
            began = perf_counter()
            complete, least, found = _routes.price(
                self.native(at), 40 + 4 * self.n, left, quick, self.direct
            )
            if not quick:
                self.slowest = perf_counter() - began
            new = self.add([(c, decode(raw)) for _, c, raw in found])
            if not quick and complete and self.x[: self.slacks].sum() < 1e-7:
                # Even if every vehicle took the best new route, the value could not fall lower.
                self._raise(self.value + min(self.d.most, self.n) * min(0.0, least), tell)
            if new:
                continue
            if quick:
                quick = False
                continue
            if not complete:
                raise OutOfTime
            if self.x[: self.slacks].sum() > 1e-7:
                if self.penalty > 1e12:
                    raise Impossible
                self.penalty *= 8
                for j in range(self.slacks):
                    self.s.changeColCost(j, self.penalty)
                quick = True
                continue
            self._raise(self.value, tell)
            return

    def _raise(self, value: float, tell):
        value -= 1e-7 * max(1.0, abs(value))
        if value > self.bound:
            self.bound = value
            if tell:
                tell(value)

    def _used(self) -> list[tuple[float, Stops]]:
        x = self.x[self.slacks :]
        return [(float(x[k]), self.routes[k][1]) for k in np.flatnonzero(x > 1e-6).tolist()]

    def remember(self) -> int:
        """Forbid the repetitions of the current solution."""
        changed = 0
        for _, stops in self._used():
            last: dict[int, int] = {}
            for i, s in enumerate(stops):
                if s in last:
                    for between in stops[last[s] + 1 : i]:
                        if not self.near[between, s] and self.near[between].sum() < 24:
                            self.near[between, s] = 1
                            changed += 1
                last[s] = i
        if changed:
            for k, (_, stops) in enumerate(self.routes):
                if self.alive[k] and len(set(stops)) < len(stops) and self._forgets(stops):
                    self.alive[k] = False
                    self.s.changeColBounds(self.slacks + k, 0.0, 0.0)
        return changed

    def _forgets(self, stops: Stops) -> bool:
        """Whether the route returns to a stop that it should remember."""
        memory: set[int] = set()
        for s in stops:
            if s in memory:
                return True
            memory = {m for m in memory if self.near[s, m]} | {s}
        return False

    def separate(self) -> int:
        """Groups of stops that too few vehicles enter."""
        flow = np.zeros((self.n + 1, self.n + 1))
        for x, stops in self._used():
            way = [0, *stops, 0]
            np.add.at(flow, (way[:-1], way[1:]), x)
        into = flow[:, 1:].sum(axis=0)
        mutual = (flow + flow.T)[1:, 1:]
        found: list[tuple[float, np.ndarray]] = []
        for amount, room in self.demand:
            for seed in range(self.n):
                inside = np.zeros(self.n, bool)
                pull = np.zeros(self.n)
                inner, load = 0.0, 0
                j = seed
                for _ in range(self.n - 1):
                    inside[j] = True
                    inner += pull[j]
                    load += int(amount[j])
                    pull += mutual[j]
                    entering = float(into[inside].sum()) - inner
                    need = -(-load // room)
                    if entering < need - 0.02:
                        found.append((need - entering, inside.copy()))
                    # Prefer what is connected, then what fills the next vehicle.
                    score = np.where(inside, -1.0, pull + 1e-3 * amount / room)
                    j = int(score.argmax())
                    if score[j] < 1e-2:
                        break
        found.sort(key=lambda f: -f[0])
        cuts: list[Group | Triple] = []
        for _, members in found:
            key = np.packbits(members).tobytes()
            if key not in self.seen and len(cuts) < 40:
                self.seen.add(key)
                need = max(-(-int(a[members].sum()) // room) for a, room in self.demand)
                cuts.append(Group(np.r_[False, members], need))
        return self._add_cuts(cuts)

    def separate_triples(self, most: int = 40) -> int:
        """Three stops that several routes share."""
        used = self._used()
        member = np.zeros((self.n, len(used)), bool)
        for k, (_, stops) in enumerate(used):
            member[np.array(stops) - 1, k] = True
        self._drop_triples()
        room = MOST_TRIPLES - sum(isinstance(c, Triple) for c in self.cuts)
        known = {c.stops for c in self.cuts if isinstance(c, Triple)}
        cuts: list[Group | Triple] = []
        uses = np.zeros(self.n, int)
        for _, triple in find_triples(member, np.array([x for x, _ in used]), 1.05):
            at, stops = list(triple), tuple(i + 1 for i in triple)
            if len(cuts) >= min(room, most):
                break
            if uses[at].max() < 5 and stops not in known:
                uses[at] += 1
                cuts.append(Triple(stops))
        return self._add_cuts(cuts)

    def _drop_triples(self):
        """Triples without a price only slow the labels down."""
        duals = self.duals[self.n + 1 :]
        idle = [
            q
            for q, cut in enumerate(self.cuts)
            if isinstance(cut, Triple) and abs(duals[q]) < 1e-9
        ]
        if idle:
            self.s.deleteRows(len(idle), np.array([self.n + 1 + q for q in idle], np.int32))
            gone = set(idle)
            self.cuts = [c for q, c in enumerate(self.cuts) if q not in gone]

    def _add_cuts(self, cuts: list[Group | Triple]) -> int:
        table = as_table([stops for _, stops in self.routes])
        for cut in cuts:
            counts = cut.counts(table)
            at = np.flatnonzero(counts)
            data = counts[at].astype(float)
            at = at + self.slacks
            if isinstance(cut, Group):
                # While a stop is skipped, its slack pays for the entry as well.
                skipped = np.flatnonzero(cut.inside[1:])
                at, data = np.r_[skipped, at], np.r_[np.ones(len(skipped)), data]
                low, high = float(cut.least), self.inf
            else:
                low, high = -self.inf, 1.0
            self.cuts.append(cut)
            self.s.addRow(low, high, len(at), at.astype(np.int32), data)
        return len(cuts)

    def freeze(self):
        """Keep the prices of a complete solution for list()."""
        self.frozen = self.prices()
        self.frozen_cuts = list(self.cuts)

    def list(self, limit: float, most: int, seconds: float) -> list[tuple[float, Stops]] | None:
        """Every route that a plan of a cost up to the limit may use, or None if there are too
        many. The reduced costs of all routes of a plan add up to its distance from the bound."""
        at = self.frozen
        reach = limit - at.value + 1e-6 * max(1.0, abs(at.value)) + 1e-7 * self.n
        complete, _, found = _routes.list(
            self.native(at), reach, most, max(0.01, seconds), self.direct
        )
        return [(c, decode(raw)) for _, c, raw in found] if complete else None
