"""Global optimization with nonlinear functions, in objectives and in constraints.

The native search divides boxes and proves its answer. This module brings a model into the form
it wants: every function has plain variables as arguments, and sums get a variable of their own.
"""

from __future__ import annotations

import math
import os
import time
from time import perf_counter

import numpy as np

from ...schema import Definition, Options, Problem, Result
from ...verify import evaluate, verify
from .. import view
from ..rewrite import squares

try:
    from eiyaopt import _spatial
except ImportError:
    _spatial = None

_CODES = {
    "affine": 0, "product": 1, "power": 2, "exp": 3, "log": 4, "sin": 5, "tanh": 6, "abs": 7,
    "entropy": 8,
}  # fmt: skip
TOLERANCE = 1e-6  # relative distance between value and bound that counts as a proof
ABSOLUTE = 1e-7  # the same for values near zero
_LARGEST = 1e15
_TIDY = 2000  # variables for which rounding is tried


def available() -> bool:
    return _spatial is not None


class Flat:
    """The arrays of a problem in which functions have single variables as arguments."""

    def __init__(self, p: Problem):
        self.p, self.sign = p, 1.0 if p.sense == "min" else -1.0
        self.index = {v.name: i for i, v in enumerate(p.variables)}
        self.lb = [-math.inf if v.lb is None else v.lb for v in p.variables]
        self.ub = [math.inf if v.ub is None else v.ub for v in p.variables]
        self.integral = [v.kind != "continuous" for v in p.variables]
        self.rows: list[dict[int, float]] = []
        self.low: list[float] = []
        self.high: list[float] = []
        self.codes: list[tuple[int, int, int, int]] = []
        self.powers: list[float] = []
        self.sums: dict[tuple, int] = {}
        for r in p.constraints:
            low = r.rhs if r.op != "<=" else -math.inf
            high = r.rhs if r.op != ">=" else math.inf
            self.row({self.index[k]: c for k, c in r.terms.items()}, low, high)
        self.logs = {
            d.variable: (d.terms, d.constant) for d in p.definitions if d.function == "log"
        }
        for d in p.definitions:
            self.define(d, self.index[d.variable])
        self.offset = p.offset
        cost = self.goal()
        self.cost = np.array([cost.get(j, 0.0) for j in range(len(self.lb))])

    def goal(self) -> dict[int, float]:
        """The objective, to be minimized, as a sum of variables."""
        p, quadratic = self.p, {}
        for q in p.quadratic:
            key = (q.a, q.b) if q.a <= q.b else (q.b, q.a)
            quadratic[key] = quadratic.get(key, 0.0) + self.sign * q.c
        linear = {k: self.sign * c for k, c in p.objective.items()}
        found, products, linear, constant = squares.complete(quadratic, linear)
        self.offset += self.sign * constant
        cost = {self.index[k]: c for k, c in linear.items()}
        for d, form, shift in found:
            cost[self.square(form, shift)] = d
        mixed = {k for a, b in products if a != b for k in (a, b)}
        for (a, b), c in products.items():
            if a != b:
                out = self.new()
                self.multiply(out, ({a: 1.0}, 0.0), ({b: 1.0}, 0.0))
            else:
                j, shift = self.index[a], 0.0
                if a not in mixed:  # c x^2 + t x = c (x + t / 2c)^2 - t^2 / 4c is tighter
                    shift = cost.pop(j, 0.0) / (2 * c)
                    self.offset -= self.sign * c * shift * shift
                out = self.square({a: 1.0}, shift)
            cost[out] = cost.get(out, 0.0) + c
        return cost

    def square(self, terms: dict[str, float], constant: float) -> int:
        a = self.argument(terms, constant)
        out = self.new()
        self.function("power", out, a, a, 2.0)
        return out

    def row(self, terms, low, high) -> int:
        self.rows.append(terms)
        self.low.append(low)
        self.high.append(high)
        return len(self.rows) - 1

    def new(self) -> int:
        self.lb.append(-math.inf)
        self.ub.append(math.inf)
        self.integral.append(False)
        return len(self.lb) - 1

    def argument(self, terms: dict[str, float], constant: float) -> int:
        """The variable that holds a sum."""
        if not constant and len(terms) == 1 and next(iter(terms.values())) == 1:
            return self.index[next(iter(terms))]
        key = (tuple(sorted(terms.items())), constant)
        if key not in self.sums:
            j = self.new()
            i = self.row(
                {**{self.index[k]: c for k, c in terms.items()}, j: -1.0}, -constant, -constant
            )
            self.function("affine", j, i, 0)
            self.sums[key] = j
        return self.sums[key]

    def function(self, name: str, out: int, a: int, b: int, power: float = 0.0):
        self.codes.append((_CODES[name], out, a, b))
        self.powers.append(power)

    def define(self, d: Definition, out: int):
        x, y = (d.terms, d.constant), (d.by, d.by_constant)
        if d.function == "product":
            self.multiply(out, x, y)
        elif d.function == "max":
            self.larger(out, x, y)
        elif d.function == "cos":
            a = self.argument(d.terms, d.constant + math.pi / 2)
            self.function("sin", out, a, a)
        else:
            a = self.argument(*x)
            self.function(d.function, out, a, a, d.exponent or 0.0)

    def multiply(self, out: int, x, y):
        for one, two in ((x, y), (y, x)):
            lone = next(iter(two[0])) if len(two[0]) == 1 and not two[1] else None
            if lone in self.logs and two[0][lone] == 1 and self.logs[lone] == one:
                a = self.argument(*one)  # x log x has a finite range at 0, log x has none
                return self.function("entropy", out, a, a)
        a, b = self.argument(*x), self.argument(*y)
        if a == b:
            return self.function("power", out, a, a, 2.0)
        return self.function("product", out, a, b)

    def larger(self, out: int, x, y):
        """max(x, y) = (x + y + |x - y|) / 2, and it is at least x and at least y."""

        def mix(f, g):
            terms = {self.index[k]: f * c for k, c in x[0].items() if f}
            for k, c in y[0].items():
                if g:
                    terms[self.index[k]] = terms.get(self.index[k], 0.0) + g * c
            return terms, f * x[1] + g * y[1]

        def bring(terms, constant, into):
            i = self.row({**terms, into: -1.0}, -constant, -constant)
            self.function("affine", into, i, 0)

        gap, size = self.new(), self.new()
        bring(*mix(1.0, -1.0), gap)
        self.function("abs", size, gap, gap)
        terms, constant = mix(0.5, 0.5)
        bring({**terms, size: 0.5}, constant, out)
        for pair in ((1.0, 0.0), (0.0, 1.0)):
            terms, constant = mix(*pair)
            self.row({**terms, out: -1.0}, -math.inf, -constant)

    def start(self, threads: int, seed: int, seconds: float, gap: float, draw: bool):
        starts = np.cumsum([0, *(len(r) for r in self.rows)]).astype(np.int32)
        index = np.array([j for r in self.rows for j in r], np.int32)
        value = np.array([c for r in self.rows for c in r.values()], float)
        size = np.array([max(map(abs, r.values()), default=1.0) for r in self.rows])
        allowed = 5e-7 * np.minimum(1.0, 1e3 * size) if self.rows else np.zeros(0)
        return _spatial.start(
            len(self.lb), len(self.rows), len(index), len(self.codes), starts, index, value,
            self.cost, np.array(self.lb, float), np.array(self.ub, float),
            np.array(self.low, float), np.array(self.high, float), allowed,
            np.array(self.integral, np.uint8), np.array(self.codes, np.int32).reshape(-1),
            np.array(self.powers, float), threads, seed, max(0.01, seconds), gap, draw,
        )  # fmt: skip

    def values(self, x) -> dict[str, int | float]:
        """Values of the decisions, inside of their limits."""
        out: dict[str, int | float] = {}
        for v in self.p.decisions:
            a = x[self.index[v.name]]
            a = round(a) if v.kind != "continuous" else float(a)
            low, high = v.lb if v.lb is not None else a, v.ub if v.ub is not None else a
            out[v.name] = type(a)(min(max(a, low), high))
        return out


def run(p: Problem, o: Options, deadline: float, *, start, cancel=None, emit=None, on_view=None):
    if _spatial is None:
        raise ValueError(
            "Nonlinear models need the native kernels. Install a C++ compiler or a wheel"
        )
    flat = Flat(p)
    threads = o.threads or min(8, os.cpu_count() or 1)
    gap = max(TOLERANCE, o.relative_gap)
    handle = flat.start(threads, o.seed, deadline - perf_counter(), gap, on_view is not None)
    tree = view.Tree(on_view, start) if on_view else None
    race = _Follow(flat, start, emit)
    pause = 0.001
    try:
        while True:
            news = _spatial.poll(handle)
            race.take(news)
            if tree is not None:
                _draw(tree, news, flat)
            if news["finished"]:
                break
            if cancel is not None and cancel.is_set() or perf_counter() > deadline + 1:
                _spatial.stop(handle)
            time.sleep(pause)
            pause = min(0.02, 1.3 * pause)
    finally:
        _spatial.stop(handle)
    return race.result(news, gap)


class _Follow:
    """Collects news of the search and turns the last of them into a result."""

    def __init__(self, flat: Flat, start: float, emit):
        self.flat, self.start, self.emit = flat, start, emit
        self.values, self.objective, self.bound = None, math.inf, -math.inf
        self.broken = 0.0  # by how much the values miss a constraint
        self.trace: list[dict] = []

    def take(self, news):
        flat, before = self.flat, (self.objective, self.bound)
        for _, raw in news["found"]:
            try:
                values = flat.values(np.frombuffer(raw).tolist())
                objective = flat.sign * evaluate(flat.p, values)
            except (ValueError, OverflowError):
                continue
            check = verify(flat.p, values)
            cleaner = check.valid and check.max_violation < 0.1 * self.broken
            if check.valid and objective < self.objective or cleaner:
                self.values, self.objective = values, objective
                self.broken = check.max_violation
        if abs(news["bound"]) < _LARGEST:
            self.bound = max(self.bound, news["bound"] + flat.sign * flat.offset)
        if (self.objective, self.bound) != before:
            self.note()

    def gap(self) -> float | None:
        if self.values is None or not math.isfinite(self.bound):
            return None
        return max(0.0, self.objective - self.bound) / max(1e-9, abs(self.objective))

    def note(self):
        sign = self.flat.sign
        point = {
            "t": round(perf_counter() - self.start, 4),
            "objective": None if self.values is None else sign * self.objective,
            "bound": sign * self.bound if math.isfinite(self.bound) else None,
            "gap": self.gap(), "source": "eiya",
        }  # fmt: skip
        self.trace.append(point)
        if len(self.trace) > 400:
            del self.trace[1:-1:2]
        if self.emit:
            self.emit(point)

    def tidy(self):
        """Prefer 4 to 3.9999999825 if the plan stays as good and keeps its limits as well."""
        p, sign = self.flat.p, self.flat.sign
        if self.values is None or len(p.variables) > _TIDY:
            return
        allowed = max(1e-9, self.broken)
        most = self.objective + 1e-10 * max(1.0, abs(self.objective))
        for digits in range(8):
            values = {
                k: x if isinstance(x, int) else round(x, digits) for k, x in self.values.items()
            }
            check = verify(p, values)
            if check.valid and check.max_violation <= allowed and sign * check.objective <= most:
                self.values, self.objective = values, sign * check.objective
                return

    def result(self, news, tolerance: float) -> Result:
        self.tidy()
        sign = self.flat.sign
        details = {
            "trace": self.trace, "nodes": news["nodes"], "functions": len(self.flat.codes),
        }  # fmt: skip
        complete = news["exhausted"] and not news["unproven"]
        if self.values is None:
            if complete and not math.isfinite(news["best"]):
                return Result(engine="spatial", status="infeasible", details=details,
                              message="No feasible solution exists")  # fmt: skip
            return Result(engine="spatial", status="limit", details=details,
                          bound=sign * self.bound if math.isfinite(self.bound) else None,
                          message="No feasible solution was found within the time limit")  # fmt: skip
        if news["unlimited"]:
            return Result(engine="spatial", status="unbounded", details=details,
                          message="The objective is unbounded. Check the bounds of the variables")  # fmt: skip
        slack = max(ABSOLUTE, tolerance * abs(self.objective))
        done = complete or self.objective - self.bound <= slack * 1.01
        if done:
            self.bound = max(self.bound, self.objective - slack)
        message = "Found a feasible solution. Optimality is not proven"
        if done:
            message = "Found the optimal solution"
        elif news["endless"]:
            message = "Found a good solution. Give every variable limits to get a proof"
        return Result(
            engine="spatial", status="optimal" if done else "feasible", values=self.values,
            objective=sign * self.objective, message=message, details=details,
            bound=sign * self.bound if math.isfinite(self.bound) else None,
            gap=0.0 if done else self.gap(),
        )  # fmt: skip


def _draw(tree, news, flat: Flat):
    shift = flat.offset
    for number, parent, depth, bound, state in news["drawn"]:
        value = flat.sign * bound + shift if abs(bound) < _LARGEST else None
        tree.node(number, max(0, parent), depth, value, state)
    tree.stats = {"total": news["nodes"], "open": news["open"], "cuts": 0}
    tree.flush(news["finished"])
