"""Recognize deliveries from a depot in a model with one decision per arc.

Every stop is entered and left once. Quantities such as loads and times grow along the arcs in
use (Miller, Tucker and Zemlin, 1960), so that no round trip without the depot is possible. Every
row must be explained by this. Otherwise the model is something else, and nothing is assumed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ....matrix import common_step
from ....schema import Problem

_MOST_VARIABLES = 200_000
_FAR = 2**48  # more than any quantity
_FINE = 2**40  # steps of a quantity without a common unit


@dataclass
class Deliveries:
    """Stops are 1 to n, and 0 is the depot. The first quantity grows on every arc."""

    arcs: dict[tuple[int, int], str]
    levels: list[list[str]]  # per quantity: its variable at each stop
    cost: np.ndarray
    pause: np.ndarray  # quantities x (n + 1) x (n + 1)
    low: np.ndarray
    high: np.ndarray
    last: np.ndarray  # limits for stops that lead back to the depot
    unit: list[float]
    fewest: int
    most: int
    fixed: dict[str, float] = field(default_factory=dict)

    def values(self, p: Problem, plan) -> dict[str, int | float]:
        """A plan in the variables of the model. Quantities are as small as they can be."""
        values: dict[str, int | float] = {v.name: 0 for v in p.variables}
        whole = {v.name for v in p.variables if v.kind != "continuous"}
        for k, x in self.fixed.items():
            values[k] = round(x) if k in whole else x
        for stops in plan:
            before = 0
            level = np.zeros(len(self.pause), np.int64)
            for s in stops:
                values[self.arcs[before, s]] = 1
                base = self.pause[:, before, s] + (level if before else 0)
                level = np.maximum(base, self.low[:, s])
                for c, chain in enumerate(self.levels):
                    v = float(level[c]) * self.unit[c]
                    values[chain[s - 1]] = round(v) if chain[s - 1] in whole else v
                before = s
            values[self.arcs[before, 0]] = 1
        return values


class _Other(Exception):
    """The model is something else."""


def _need(condition):
    if not condition:
        raise _Other


@dataclass
class _Row:
    arcs: dict[str, float]
    levels: dict[str, float]
    op: str
    rhs: float


class _Reader:
    def __init__(self, p: Problem):
        self.p = p
        self.low, self.high, self.arc_like = {}, {}, set()
        for v in p.variables:
            self.low[v.name] = -math.inf if v.lb is None else v.lb
            self.high[v.name] = math.inf if v.ub is None else v.ub
            if v.kind == "binary" or v.kind == "integer" and v.lb == 0 and v.ub == 1:
                self.arc_like.add(v.name)
        self.fixed: dict[str, float] = {}

    def read(self) -> Deliveries:
        rows = self._tidy(
            [({k: c for k, c in r.terms.items() if c}, r.op, r.rhs) for r in self.p.constraints]
        )
        visits, counts, balances, steps, edges = self._split(rows)
        steps, edges = self._depot_levels(steps, edges)
        _need(len(steps) >= 2)
        visits, counts = self._visits(visits, counts, balances, {s[0] for s in steps})
        self._stops(visits, steps)
        levels = self._chains(steps)
        pause, low, high, last, unit, levels = self._quantities(levels, steps, edges)
        fewest, most = self._vehicles(counts, balances)
        sign = 1.0 if self.p.sense == "min" else -1.0
        cost = np.full((self.n + 1, self.n + 1), np.inf)
        for arc, k in self.arcs.items():
            cost[arc] = sign * self.p.objective.get(k, 0.0)
        return Deliveries(
            self.arcs, levels, cost, pause, low, high, last, unit, fewest, most, self.fixed
        )  # fmt: skip

    def _tidy(self, rows):
        """Rows of one variable are limits, and fixed variables are numbers."""
        while True:
            for k in self.low:
                if k not in self.fixed and self.low[k] == self.high[k]:
                    self.fixed[k] = self.low[k]
            rest, changed = [], False
            for terms, op, rhs in rows:
                for k in [k for k in terms if k in self.fixed]:
                    terms = dict(terms)
                    rhs -= terms.pop(k) * self.fixed[k]
                if len(terms) > 1:
                    rest.append((terms, op, rhs))
                    continue
                changed = True
                if not terms:
                    _need(rhs >= 0 if op == "<=" else rhs <= 0 if op == ">=" else rhs == 0)
                    continue
                ((k, a),) = terms.items()
                value = rhs / a
                if op == "==" or (op == "<=") == (a > 0):
                    self.high[k] = min(self.high[k], value)
                if op == "==" or (op == ">=") == (a > 0):
                    self.low[k] = max(self.low[k], value)
                _need(self.low[k] <= self.high[k])
            rows = rest
            if not changed:
                break
        # A decision that is certainly taken is rare, and nothing is gained by following it.
        _need(all(self.fixed.get(k, 0) == 0 for k in self.arc_like))
        _need(
            all(
                self.low[k] <= 0 and self.high[k] >= 1
                for k in self.arc_like
                if k not in self.fixed
            )
        )
        return rows

    def _split(self, rows):
        """The rows by their role."""
        visits, counts, balances, steps, edges = [], [], [], [], []
        for terms, op, rhs in rows:
            arcs = {k: c for k, c in terms.items() if k in self.arc_like}
            levels = {k: c for k, c in terms.items() if k not in self.arc_like}
            if not levels:
                size = abs(next(iter(arcs.values())))
                arcs, rhs = {k: c / size for k, c in arcs.items()}, rhs / size
                if all(c == -1 for c in arcs.values()):
                    arcs, rhs = {k: 1.0 for k in arcs}, -rhs
                    op = {"<=": ">=", ">=": "<=", "==": "=="}[op]
                if all(c == 1 for c in arcs.values()):
                    (visits if op == "==" and rhs == 1 else counts).append(
                        (frozenset(arcs), op, rhs)
                    )
                else:
                    _need(op == "==" and rhs == 0 and set(arcs.values()) == {1.0, -1.0})
                    balances.append(
                        [frozenset(k for k, c in arcs.items() if c == s) for s in (1, -1)]
                    )
                continue
            _need(op != "==" and len(arcs) == 1 and len(levels) <= 2)
            ((arc, a),) = arcs.items()
            if op == ">=":
                levels, a, rhs = {k: -c for k, c in levels.items()}, -a, -rhs
            if len(levels) == 2:  # first - second + a x <= rhs
                first, second = sorted(levels, key=lambda k: -levels[k])
                scale = levels[first]
                _need(scale > 0 and levels[second] == -scale)
                steps.append((arc, first, second, a / scale, rhs / scale))
            else:
                ((k, c),) = levels.items()
                edges.append((arc, k, 1 if c > 0 else -1, a / abs(c), rhs / abs(c)))
        return visits, counts, balances, steps, edges

    def _depot_levels(self, steps, edges):
        """A quantity of the depot itself is only a beginning or only an end. Set it so that it
        restricts nothing else."""
        first, second = {s[1] for s in steps}, {s[2] for s in steps}
        others = {e[1] for e in edges}
        for k in first - second - others:
            _need(math.isfinite(self.low[k]) and not self.p.objective.get(k))
            self.fixed[k] = self.low[k]
        for k in second - first - others:
            _need(not self.p.objective.get(k))
            far = max(self.high[a] - rhs + max(big, 0.0) for _, a, b, big, rhs in steps if b == k)
            _need(math.isfinite(min(self.high[k], far)))
            self.fixed[k] = min(self.high[k], max(far, self.low[k]))
        rest = []
        for arc, a, b, big, rhs in steps:
            if a in self.fixed:
                edges.append((arc, b, -1, big, rhs - self.fixed[a]))
            elif b in self.fixed:
                edges.append((arc, a, 1, big, rhs + self.fixed[b]))
            else:
                rest.append((arc, a, b, big, rhs))
        return rest, edges

    def _visits(self, visits, counts, balances, between):
        """The rows that enter or leave a stop once. Rows of the depot hold no arc between stops."""
        known = {arcs for arcs, _, _ in visits}
        for plus, minus in balances:
            if plus in known or minus in known:
                known |= {plus, minus}
        stops = {arcs for arcs in known if not arcs.isdisjoint(between)}
        return stops, counts + [(arcs, "==", 1.0) for arcs in known - stops]

    def _stops(self, visits, steps):
        """Pair the rows that leave and enter the same stop, by the quantities there."""
        where: dict[str, list[frozenset]] = {}
        for row in visits:
            for k in row:
                where.setdefault(k, []).append(row)
        _need(all(len(rows) <= 2 for rows in where.values()))
        leave: dict[str, set] = {}
        enter: dict[str, set] = {}
        for k, first, second, _, _ in steps:
            _need(len(where.get(k, ())) == 2)
            for table, name in ((leave, first), (enter, second)):
                table[name] = table.get(name, set(where[k])) & set(where[k])
        _need(leave.keys() == enter.keys())
        _need(all(len(s) == 1 for t in (leave, enter) for s in t.values()))
        self.place = {k: (next(iter(leave[k])), next(iter(enter[k]))) for k in leave}
        number: dict[tuple, int] = {}
        for v in self.p.variables:  # in the order of the model
            if v.name in self.place:
                number.setdefault(self.place[v.name], len(number) + 1)
        self.n = n = len(number)
        _need(2 * n == len(visits) == len({row for pair in number for row in pair}))
        self.place = {k: number[pair] for k, pair in self.place.items()}
        out = {a: i for (a, _), i in number.items()}
        into = {b: i for (_, b), i in number.items()}
        self.arcs: dict[tuple[int, int], str] = {}
        self.of: dict[str, tuple[int, int]] = {}
        for k, rows in where.items():
            tails, heads = (
                [out[r] for r in rows if r in out],
                [into[r] for r in rows if r in into],
            )
            _need(len(tails) <= 1 and len(heads) <= 1)
            arc = tails[0] if tails else 0, heads[0] if heads else 0
            _need(arc[0] != arc[1] and arc not in self.arcs)
            self.arcs[arc], self.of[k] = k, arc
        for v in self.p.variables:
            _need(v.name in self.of or v.name in self.place or v.name in self.fixed)
            _need(v.name not in self.place or not self.p.objective.get(v.name))

    def _chains(self, steps) -> list[list[str]]:
        """One list of variables, ordered by stop, for each quantity."""
        parent: dict[str, str] = {}

        def root(k):
            while parent.setdefault(k, k) != k:
                parent[k] = k = parent[parent[k]]
            return k

        for _, first, second, _, _ in steps:
            parent[root(first)] = root(second)
        groups: dict[str, dict[int, str]] = {}
        for k, i in self.place.items():
            _need(groups.setdefault(root(k), {}).setdefault(i, k) == k)
        _need(1 <= len(groups) <= 4 and all(len(g) == self.n for g in groups.values()))
        return [[g[i] for i in range(1, self.n + 1)] for g in groups.values()]

    def _quantities(self, chains, steps, edges):
        """Pauses and limits in whole units, with a quantity that always grows first."""
        n, count = self.n, len(chains)
        at = {k: (c, i + 1) for c, chain in enumerate(chains) for i, k in enumerate(chain)}
        low, high = np.full((count, n + 1), -np.inf), np.full((count, n + 1), np.inf)
        last = np.full((count, n + 1), np.inf)
        for k, where in at.items():
            _need(math.isfinite(self.low[k]))
            low[where], high[where] = self.low[k], self.high[k]
        pause = np.full((count, n + 1, n + 1), -np.inf)
        for k, first, second, big, rhs in steps:
            (c, i), (_, j) = at[first], at[second]
            _need(self.of[k] == (i, j))
            _need(high[c, i] - low[c, j] <= rhs + 1e-9)  # without the arc it says nothing
            pause[c, i, j] = max(pause[c, i, j], big - rhs)
        begin = low.copy()
        for k, name, side, a, rhs in edges:
            _need(k in self.of and name in at)
            c, i = at[name]
            if side > 0:  # level + a x <= rhs
                _need(high[c, i] <= rhs + 1e-9 and self.of[k] == (i, 0))
                last[c, i] = min(last[c, i], rhs - a)
            else:  # -level + a x <= rhs
                _need(low[c, i] >= -rhs - 1e-9 and self.of[k] == (0, i))
                begin[c, i] = max(begin[c, i], a - rhs)
        pause[:, 0, 1:] = begin[:, 1:]
        # Somewhere every arc between two stops must cost something, or a closed tour were possible.
        rows, columns = map(list, zip(*((i, j) for i, j in self.arcs if i and j), strict=True))
        growing = [
            (pause[c, rows, columns] > 1e-9).all() and np.isfinite(high[c, 1:]).all()
            for c in range(count)
        ]
        _need(any(growing))
        order = sorted(
            range(count), key=lambda c: (not growing[c], high[c, 1:].max() - low[c, 1:].min())
        )
        kinds = {v.name: v.kind for v in self.p.variables}
        parts, units = [], []
        for c in order:
            whole = {kinds[k] == "integer" for k in chains[c]}
            _need(len(whole) == 1)
            data, unit = _scaled([pause[c], low[c], high[c], last[c]], whole.pop())
            parts.append(data)
            units.append(unit)
        stacked = [np.ascontiguousarray(np.stack([part[q] for part in parts])) for q in range(4)]
        return *stacked, units, [chains[c] for c in order]

    def _vehicles(self, counts, balances) -> tuple[int, int]:
        ways = (
            frozenset(k for (i, _), k in self.arcs.items() if i == 0),
            frozenset(k for (_, j), k in self.arcs.items() if j == 0),
        )
        for plus, minus in balances:
            # As many vehicles return as leave, in any case.
            _need({plus, minus} == set(ways) or plus not in ways and minus not in ways)
        fewest, most = 1, self.n
        for arcs, op, rhs in counts:
            _need(arcs in ways)
            if op != "<=":
                fewest = max(fewest, math.ceil(rhs - 1e-9))
            if op != ">=":
                most = min(most, math.floor(rhs + 1e-9))
        return fewest, most


def _scaled(arrays, whole: bool):
    """Pauses, lower and upper limits in whole units, so that no route is lost to rounding."""
    arrays = [_clean(a) for a in arrays]
    top = max(abs(x) for a in arrays for x in a.ravel().tolist() if math.isfinite(x))
    step = common_step([x for a in arrays for x in a.ravel().tolist() if math.isfinite(x)])
    if whole:
        unit, rounds = 1.0, (np.ceil, np.ceil, np.floor, np.floor)
    elif step and top / float(step) < _FINE:
        unit, rounds = float(step), (np.rint,) * 4
    else:  # no common unit: the steps are far below the tolerance of a limit
        unit, rounds = max(top, 1e-9) / _FINE, (np.floor, np.floor, np.ceil, np.ceil)
    out = []
    for a, r in zip(arrays, rounds, strict=True):
        scaled = np.nan_to_num(r(a / unit), neginf=-_FAR, posinf=_FAR)
        out.append(np.clip(scaled, -_FAR, _FAR).astype(np.int64))
    return out, unit


def _clean(a: np.ndarray) -> np.ndarray:
    """Without the noise of sums of decimals, such as 42.99999999999999."""
    return np.array([float(f"{x:.13g}") for x in a.ravel().tolist()]).reshape(a.shape)


def recognize(p: Problem) -> Deliveries | None:
    if p.quadratic or p.definitions or not 8 <= len(p.variables) <= _MOST_VARIABLES:
        return None
    if len(p.constraints) < 6 or all(v.kind == "binary" for v in p.variables):
        return None
    try:
        return _Reader(p).read()
    except _Other:
        return None
