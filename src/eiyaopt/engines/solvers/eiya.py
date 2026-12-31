"""EiyaOpt's own branch and cut solver, written in C++ (native/core).

It is made for models with up to a few hundred rows that need very many nodes. There it visits
far more of them per second than general solvers, and it cuts off a branch only if the bound
holds in spite of rounding errors. This module prepares the data and connects the search to the
board of the race.

Preparation matters for exactness: a row such as 0.1 x + 0.2 y <= 0.3 has no exact form in binary
numbers. Rows are therefore multiplied by a common denominator, so that the solver sees whole
numbers wherever the decimals of the model allow it.
"""

from __future__ import annotations

import math
import time
from fractions import Fraction
from time import perf_counter

import numpy as np

from ...matrix import Matrix, common_step, rational

try:
    from eiyaopt import _core
except ImportError:
    _core = None

_MAX_ROWS = 1200
_MAX_COLUMNS = 12_000
_MAX_NONZEROS = 300_000
_LARGEST = 2.0**50


def available() -> bool:
    return _core is not None


def excels(m: Matrix) -> bool:
    """Small models, where many thousands of nodes per second decide."""
    return suits(m) and m.a.shape[0] <= 200 and m.a.shape[1] <= 2000


def suits(m: Matrix) -> bool:
    """Whether the dense basis inverse of the solver fits this model."""
    rows, columns = m.a.shape
    return (
        available()
        and 0 < rows <= _MAX_ROWS
        and columns <= _MAX_COLUMNS
        and m.a.nnz <= _MAX_NONZEROS
        and bool(m.integral.any())
    )


def _whole(values: np.ndarray, limit=10**9) -> tuple[np.ndarray, float] | None:
    """Multiples of a common step, and one over that step. None if there is no short one."""
    step = common_step(values.tolist(), limit)
    if step is None:
        return None
    if step == 1:
        return values, 1.0
    out = np.array([float(rational(v) / step) for v in values.tolist()])
    if np.abs(out).max(initial=0) > _LARGEST:
        return None
    return out, float(1 / step)


class Prepared:
    def __init__(self, m: Matrix):
        a = m.a
        self.exact = True
        data, lower, upper = a.data.copy(), m.lower.copy(), m.upper.copy()
        factor = np.ones(a.shape[0])
        for i in range(a.shape[0]):
            s, e = a.indptr[i], a.indptr[i + 1]
            sides = [v for v in (m.lower[i], m.upper[i]) if math.isfinite(v)]
            scaled = _whole(np.array([*a.data[s:e], *sides]))
            if scaled is None:
                self.exact = False
                values = np.array([*a.data[s:e], *sides])
            else:
                values = scaled[0]
            # Powers of two change the size of a row without any rounding.
            top = np.abs(values[: e - s]).max(initial=1.0)
            if top > 1e4 or top < 1e-2:
                values = np.ldexp(values, 6 - math.frexp(top)[1])
            if e > s:
                factor[i] = abs(values[0] / a.data[s])
            data[s:e] = values[: e - s]
            rest = list(values[e - s :])
            lower[i] = rest.pop(0) if math.isfinite(m.lower[i]) else -math.inf
            upper[i] = rest.pop(-1) if math.isfinite(m.upper[i]) and rest else (
                lower[i] if math.isfinite(m.upper[i]) else math.inf
            )  # fmt: skip
        # The board accepts a violation of 1e-6 in the units of the model.
        self.allowed = 5e-7 * factor
        cost = m.sign * m.cost
        scaled = _whole(cost)
        self.cost, self.scale = scaled if scaled else (cost, 1.0)
        self.exact &= scaled is not None
        used = np.flatnonzero(self.cost)
        self.step = 1.0 if scaled and used.size and m.integral[used].all() else 0.0
        self.offset = m.sign * m.offset
        self.data, self.lower, self.upper, self.m = data, lower, upper, m

    def value(self, inner: float) -> float:
        """An objective value of the solver in the minimization units of the board."""
        if not math.isfinite(inner):
            return inner
        return float(Fraction(inner) / rational(self.scale)) + self.offset

    def start(self, threads: int, seed: int, seconds: float, draw: bool):
        a = self.m.a
        return _core.start(
            a.shape[1], a.shape[0], a.nnz, a.indptr.astype(np.int32), a.indices.astype(np.int32),
            self.data.astype(float), self.cost.astype(float), self.m.lb.astype(float),
            self.m.ub.astype(float), self.lower.astype(float), self.upper.astype(float),
            self.allowed.astype(float), self.m.integral.astype(np.uint8), self.step, threads, seed % 2**63, seconds, draw,
        )  # fmt: skip


def compete(m: Matrix, board, *, threads: int, seed: int, deadline: float, tree=None):
    """Search until the board is settled. Every solution and bound is reported to it."""
    who = "eiya"
    ready = Prepared(m)
    left = deadline - perf_counter()
    if left <= 0:
        return
    handle = ready.start(threads, seed, left, tree is not None)
    known, pause = math.inf, 0.001
    while True:
        news = _core.poll(handle)
        for _, point in news["found"]:
            board.offer(np.frombuffer(point), who)
        known = min(known, news["best"])
        if math.isfinite(news["bound"]) and not news["unproven"]:
            board.push_bound(ready.value(news["bound"]), who)
        if tree is not None:
            _draw(tree, news, ready, force=news["finished"])
        if news["finished"] or board.stop.is_set():
            break
        if board.best is not None:
            outside = float(rational(board.value - ready.offset) * rational(ready.scale))
            if outside < known - 1e-9 * max(1.0, abs(known)):
                # A little above the true value, so that rounding cannot cut the solution off.
                _core.offer(handle, outside + 1e-9 * max(1.0, abs(outside)))
                known = outside
        time.sleep(pause)
        pause = min(0.02, 1.3 * pause)
    _core.stop(handle)
    if not news["exhausted"] or news["unproven"]:
        return
    board.nodes = news["nodes"]
    if board.best is None:
        if not math.isfinite(news["best"]):
            board.infeasible(who)
        return
    board.rigorous = ready.exact and news["rigorous"]
    # Without a common step of all values, branches were cut off within 1e-9 of the best one.
    slack = 0.0 if ready.step else 1e-9 * max(1.0, abs(board.value))
    board.certify(board.value - slack, who)


def _draw(tree, news, ready, force=False):
    sign = ready.m.sign
    for number, parent, depth, bound, state in news["drawn"]:
        value = sign * ready.value(bound) if math.isfinite(bound) else None
        tree.node(number, parent, depth, value, state)
    tree.focus = news["focus"]
    tree.stats = {"total": news["nodes"], "open": news["open"], "cuts": news["cuts"]}
    tree.flush(force)
