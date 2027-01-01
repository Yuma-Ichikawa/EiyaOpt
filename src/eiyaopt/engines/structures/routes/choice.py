"""The best plan among listed routes: cuts and prices make the list short, a small model decides."""

from __future__ import annotations

import math
from time import perf_counter

import numpy as np

from ....schema import Constraint, Problem, Variable
from ...solvers import highs
from .columns import Group, Stops, Triple, as_table, find_triples


class Choice:
    """Each stop on one of the listed routes. Cuts and prices make the list short."""

    def __init__(self, d, routes: list[tuple[float, Stops]], cuts: list[Group | Triple]):
        self.d, self.routes, self.n = d, routes, len(d.cost) - 1
        self.cost = np.array([c for c, _ in routes])
        table = as_table([stops for _, stops in routes])
        self.member = np.zeros((self.n, len(routes)), np.float32)
        for column in table.T[1:]:
            at = np.flatnonzero(column)
            self.member[column[at] - 1, at] = 1.0
        # Rows beyond the stops and the vehicles, with their limits.
        self.extra = np.array([c.counts(table) for c in cuts], np.float32).reshape(
            -1, len(routes)
        )
        self.low = [float(c.least) if isinstance(c, Group) else -math.inf for c in cuts]
        self.high = [math.inf if isinstance(c, Group) else 1.0 for c in cuts]
        self.triples = {tuple(s - 1 for s in c.stops) for c in cuts if isinstance(c, Triple)}
        self.active = np.arange(len(routes)) < 20 * self.n  # they come in the order of their cost
        self.penalty = 4.0 * float(np.abs(self.cost).max(initial=0.0)) + 1.0

    def _keep(self, mask: np.ndarray):
        self.routes = [r for r, k in zip(self.routes, mask.tolist(), strict=True) if k]
        self.cost, self.member = self.cost[mask], self.member[:, mask]
        self.extra, self.active = self.extra[:, mask], self.active[mask]

    def _columns(self, s, at: np.ndarray):
        rows = np.vstack(
            [self.member[:, at], np.ones((1, len(at)), np.float32), self.extra[:, at]]
        )
        which, where = np.nonzero(rows.T)
        starts = np.searchsorted(which, np.arange(len(at)))
        s.addCols(
            len(at), self.cost[at], np.zeros(len(at)), np.full(len(at), self.inf), len(where),
            starts.astype(np.int32), where.astype(np.int32), rows[where, which].astype(float),
        )  # fmt: skip

    def _relax(self, deadline: float):
        """The linear program: value, x and reduced costs of all routes, and prices of the cuts.

        Most routes stay out of it until their reduced cost is negative.
        """
        import highspy as h

        self.inf = h.kHighsInf
        s = highs.new_solver()
        s.setOptionValue("threads", 1)
        none = np.array([], np.int32), np.array([], float)
        fleet = float(self.d.fewest), float(min(self.d.most, self.n))
        for low, high in [(1.0, 1.0)] * self.n + [fleet, *zip(self.low, self.high, strict=True)]:
            s.addRow(max(low, -self.inf), min(high, self.inf), 0, *none)
        for i in range(self.n + 1):  # a stop may be skipped at a price, which keeps it solvable
            s.addCol(self.penalty, 0.0, self.inf, 1, np.array([i], np.int32), np.ones(1))
        inside = np.flatnonzero(self.active)
        self._columns(s, inside)
        while True:
            s.setOptionValue("time_limit", s.getRunTime() + max(0.01, deadline - perf_counter()))
            s.run()
            if s.getModelStatus() != h.HighsModelStatus.kOptimal:
                return None
            solution = s.getSolution()
            y = np.array(solution.row_dual)
            reduced = (
                self.cost - y[: self.n] @ self.member - y[self.n] - y[self.n + 1 :] @ self.extra
            )
            new = np.flatnonzero((reduced < -1e-7) & ~self.active)
            if len(new):
                new = new[np.argsort(reduced[new], kind="stable")[: 10 * self.n]]
                self.active[new] = True
                self._columns(s, new)
                inside = np.r_[inside, new]
                continue
            x = np.array(solution.col_value)
            value = s.getInfo().objective_function_value
            if x[: self.n + 1].sum() > 1e-7 and self.penalty < 1e12:
                self.penalty *= 8
                for j in range(self.n + 1):
                    s.changeColCost(j, self.penalty)
                continue
            full = np.zeros(len(self.cost))
            full[inside] = x[self.n + 1 :]
            return value - 1e-7 * max(1.0, abs(value)), full, reduced, y[self.n + 1 :]

    def shrink(self, limit: float, deadline: float, tell=None) -> float:
        """Add cuts, and drop the routes that no plan below the limit uses. Returns the bound."""
        bound, stalled = -math.inf, 0
        while len(self.routes):
            found = self._relax(deadline)
            if found is None:
                return bound
            value, x, reduced, prices = found
            stalled = 0 if value > bound + 0.02 * max(0.0, limit - bound) else stalled + 1
            bound = max(bound, value)
            if tell:
                tell(bound)
            if bound > limit:
                break
            whole = (np.minimum(x, 1 - x) < 1e-6).all()
            last = whole or stalled >= 4 or perf_counter() > deadline
            if last or len(self.low) > 150:
                self._drop_cuts(np.abs(prices) > 1e-9)
            if not last and not self._cut(x):
                stalled = 4
            self.active = reduced < 0.1 * (limit - value)
            self._keep(reduced <= limit - value)
            if last:
                return bound
        self._keep(np.zeros(len(self.routes), bool))
        return math.inf

    def _drop_cuts(self, used: np.ndarray):
        self.extra = self.extra[used]
        self.low = [v for v, k in zip(self.low, used.tolist(), strict=True) if k]
        self.high = [v for v, k in zip(self.high, used.tolist(), strict=True) if k]

    def _cut(self, x: np.ndarray) -> int:
        """Three stops: at most one route that visits two of them."""
        used = np.flatnonzero(x > 1e-6)
        rows, uses = [], np.zeros(self.n, int)
        for _, triple in find_triples(self.member[:, used], x[used]):
            at = list(triple)
            if triple in self.triples or uses[at].max() >= 6:
                continue
            uses[at] += 1
            self.triples.add(triple)
            rows.append((self.member[at].sum(axis=0) >= 2).astype(np.float32))
            if len(rows) >= 60:
                break
        if rows:
            self.extra = np.vstack([self.extra, *rows])
            self.low += [-math.inf] * len(rows)
            self.high += [1.0] * len(rows)
        return len(rows)

    def problem(self) -> Problem:
        names = [f"r{k}" for k in range(len(self.routes))]
        variables = [Variable(name=k, kind="binary") for k in names]

        def row(label, coefficients, op, rhs):
            at = np.flatnonzero(coefficients).tolist()
            terms = {names[k]: float(coefficients[k]) for k in at}
            return Constraint(name=label, terms=terms, op=op, rhs=rhs)

        rows = [row(f"stop {i + 1}", self.member[i], "==", 1) for i in range(self.n)]
        every = np.ones(len(names))
        if self.d.most < self.n:
            rows.append(row("at most", every, "<=", self.d.most))
        if self.d.fewest > 0:
            rows.append(row("at least", every, ">=", self.d.fewest))
        for q, (coefficients, low, high) in enumerate(
            zip(self.extra, self.low, self.high, strict=True)
        ):
            upper = math.isfinite(high)
            rows.append(
                row(f"cut {q + 1}", coefficients, "<=" if upper else ">=", high if upper else low)
            )
        objective = {k: float(c) for k, c in zip(names, self.cost.tolist(), strict=True) if c}
        return Problem(
            name="routes", sense="min", variables=variables, constraints=rows, objective=objective
        )
