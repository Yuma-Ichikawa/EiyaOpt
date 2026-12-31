"""EiyaOpt's own branch and cut solver, written in C++ (native/core).

It uses every core for one tree, and it cuts off a branch only if the bound holds in spite of
rounding errors. On models with a few hundred rows it visits far more nodes per second than
general solvers. This module prepares the data and connects the search to the board of the race.

Three versions of the model can be searched:

* Small models as they are. A row such as 0.1 x + 0.2 y <= 0.3 has no exact form in binary
  numbers, so rows are multiplied by a common denominator wherever the decimals allow it. Proofs
  hold for the model as it was typed.
* Larger models after the presolve of HiGHS. Proofs then rely on its tolerances for this step.
* Either of them with the root cuts of HiGHS, once these are ready and start from a better bound.
"""

from __future__ import annotations

import contextlib
import copy
import math
import threading
import time
from fractions import Fraction
from time import perf_counter

import numpy as np
from scipy.sparse import csc_matrix, csr_matrix

from ...matrix import Matrix, common_step, rational
from . import highs

try:
    from eiyaopt import _core
except ImportError:
    _core = None

_MAX_ROWS = 20_000
_MAX_COLUMNS = 40_000
_MAX_NONZEROS = 500_000
_LARGEST = 2.0**50


def available() -> bool:
    return _core is not None


def excels(m: Matrix) -> bool:
    """Small models, where many thousands of nodes per second decide."""
    return suits(m) and m.a.shape[0] <= 300 and m.a.shape[1] <= 2000


def suits(m: Matrix) -> bool:
    """Whether the solver can handle a model of this size."""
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
    """Data in the form the solver wants: whole numbers if possible, minimization."""

    def __init__(self, m: Matrix):
        self._load(m.a, m.lower, m.upper, m.sign * m.cost, m.sign * m.offset)
        self.lb, self.ub, self.integral = m.lb, m.ub, m.integral
        self.pool: list[tuple[bytes, bytes, float]] = []

    def _load(self, a: csr_matrix, lower, upper, cost, offset):
        self.a, self.offset, self.exact = a, offset, True
        self.data, self.lower, self.upper = a.data.copy(), lower.copy(), upper.copy()
        factor = np.ones(a.shape[0])
        for i in range(a.shape[0]):
            s, e = a.indptr[i], a.indptr[i + 1]
            sides = [v for v in (lower[i], upper[i]) if math.isfinite(v)]
            values = np.array([*a.data[s:e], *sides])
            scaled = _whole(values)
            if scaled is None:
                self.exact = False
            else:
                values = scaled[0]
            # Powers of two change the size of a row without any rounding.
            top = np.abs(values[: e - s]).max(initial=0.0)
            # Rows with large entries stay large, since the tolerance is stated in their units.
            if top > 1e6 or 0 < top < 1e-2:
                values = np.ldexp(values, (17 if top > 1 else 4) - math.frexp(top)[1])
            if e > s:
                factor[i] = abs(values[0] / a.data[s])
            self.data[s:e] = values[: e - s]
            if math.isfinite(lower[i]):
                self.lower[i] = values[e - s]
            if math.isfinite(upper[i]):
                self.upper[i] = values[-1]
        # The board accepts a violation of 1e-6 in the units of the model. In a row with tiny
        # units that would be a lot, so such rows are judged by their enlarged numbers.
        self.allowed = 5e-7 * np.minimum(1.0, factor)
        scaled = _whole(cost)
        self.cost, self.scale = scaled if scaled else (cost, 1.0)
        self.exact &= scaled is not None
        self.whole = scaled is not None

    def value(self, inner: float) -> float:
        """An objective value of the solver in the minimization units of the board."""
        if not math.isfinite(inner):
            return inner
        return float(Fraction(inner) / rational(self.scale)) + self.offset

    def inner(self, value: float) -> float:
        return float(rational(value - self.offset) * rational(self.scale))

    def restore(self, x: np.ndarray):
        return x

    @property
    def step(self) -> float:
        used = np.flatnonzero(self.cost)
        return 1.0 if self.whole and used.size and self.integral[used].all() else 0.0

    def start(self, threads: int, seed: int, seconds: float, draw: bool):
        a = self.a
        return _core.start(
            a.shape[1], a.shape[0], a.nnz, a.indptr.astype(np.int32), a.indices.astype(np.int32),
            self.data.astype(float), self.cost.astype(float), self.lb.astype(float),
            self.ub.astype(float), self.lower.astype(float), self.upper.astype(float),
            self.allowed.astype(float), self.integral.astype(np.uint8), self.pool, self.step,
            threads, seed % 2**63, max(0.01, seconds), draw,
        )  # fmt: skip


class Presolved(Prepared):
    """The model after HiGHS's presolve."""

    def __init__(self, m: Matrix):
        import highspy as h

        lp, _, _ = highs.build(m.problem)
        outer = highs.new_solver()
        outer.setOptionValue("threads", 1)
        outer.passModel(lp)
        outer.presolve()
        q = outer.getPresolvedLp()
        if q.num_col_ == 0 or q.num_row_ == 0:
            raise ValueError("nothing is left after presolve")
        self.outer, self.reduced = outer, q
        matrix = q.a_matrix_
        parts = (np.array(matrix.value_), np.array(matrix.index_), np.array(matrix.start_))
        shape = (q.num_row_, q.num_col_)
        by_rows = matrix.format_ == h.MatrixFormat.kRowwise
        a = (csr_matrix if by_rows else csc_matrix)(parts, shape=shape).tocsr()
        sign = 1.0 if q.sense_ == h.ObjSense.kMinimize else -1.0
        lower, upper = np.array(q.row_lower_), np.array(q.row_upper_)
        self._load(a, lower, upper, sign * np.array(q.col_cost_), sign * q.offset_)
        self.lb, self.ub = np.array(q.col_lower_), np.array(q.col_upper_)
        kinds = list(q.integrality_) or [h.HighsVarType.kContinuous] * q.num_col_
        self.integral = np.array([k != h.HighsVarType.kContinuous for k in kinds])
        self.exact, self.pool, self.bound, self.sign = False, [], -math.inf, sign

    def restore(self, x: np.ndarray):
        import highspy as h

        solution = h.HighsSolution()
        solution.col_value = x.tolist()
        solution.value_valid = True
        self.outer.postsolve(solution)
        return np.array(self.outer.getSolution().col_value)

    def guided(self, stop, seconds: float) -> Presolved:
        """The same model together with the cuts and the bound of HiGHS's root node."""
        root = highs.new_solver()
        root.setOptionValue("threads", 1)
        root.setOptionValue("time_limit", seconds)
        root.passModel(self.reduced)
        pool, columns, bound = [], self.reduced.num_col_, -math.inf

        def cuts(event):
            d = event.data_out
            if pool or d.cutpool_num_col != columns:
                return  # a restart has changed the variables
            start, index = np.array(d.cutpool_start), np.array(d.cutpool_index, np.int32)
            value, top = np.array(d.cutpool_value, float), np.array(d.cutpool_upper)
            for i in range(d.cutpool_num_cut):
                s, e = start[i], start[i + 1]
                if e > s and math.isfinite(top[i]):
                    pool.append((index[s:e].tobytes(), value[s:e].tobytes(), float(top[i])))

        def watch(event):
            nonlocal bound
            if math.isfinite(event.data_out.mip_dual_bound):
                bound = max(bound, self.sign * event.data_out.mip_dual_bound)
            if stop.is_set() or event.data_out.mip_node_count >= 1:
                event.interrupt()

        root.cbMipGetCutPool += cuts
        root.cbMipInterrupt += watch
        root.HandleKeyboardInterrupt = False
        highs.launch(root)
        out = copy.copy(self)
        out.pool, out.bound = pool, bound
        return out


class _Run:
    """One search and its news."""

    def __init__(self, data: Prepared, board, threads, seed, deadline, draw):
        self.data, self.board, self.known = data, board, math.inf
        self.handle = data.start(threads, seed, deadline - perf_counter(), draw)

    def step(self, who, tree=None) -> dict:
        data, board = self.data, self.board
        news = _core.poll(self.handle)
        for _, point in news["found"]:
            x = data.restore(np.frombuffer(point))
            if len(x) == len(board.m.lb):
                board.offer(x, who)
        self.known = min(self.known, news["best"])
        if math.isfinite(news["bound"]) and not news["unproven"]:
            board.push_bound(data.value(news["bound"]), who)
        if tree is not None:
            _draw(tree, news, data, board.m.sign)
        if board.best is not None:
            outside = data.inner(board.value)
            if outside < self.known - 1e-9 * max(1.0, abs(self.known)):
                # A little above the true value, so that rounding cannot cut the solution off.
                _core.offer(self.handle, outside + 1e-9 * max(1.0, abs(outside)))
                self.known = outside
        return news

    def stop(self):
        _core.stop(self.handle)


def _presolved(m: Matrix) -> Prepared:
    """Larger models shrink first. Exact arithmetic matters less for them than size."""
    try:
        return Presolved(m)
    except ValueError:
        return Prepared(m)


def compete(m: Matrix, board, *, threads: int, seed: int, deadline: float, tree=None):
    """Search until the board is settled. Every solution and bound is reported to it."""
    who = "eiya"
    if perf_counter() >= deadline:
        return
    small = excels(m)
    data: Prepared = Prepared(m) if small else _presolved(m)
    run = _Run(data, board, threads, seed, deadline, tree is not None)
    guide: list[Presolved] = []
    halt = threading.Event()

    def look():
        with contextlib.suppress(ValueError):
            ready = data if isinstance(data, Presolved) else Presolved(m)
            guide.append(ready.guided(halt, max(0.1, 0.25 * (deadline - perf_counter()))))

    helper = threading.Thread(target=look, daemon=True)
    pause, began = 0.001, perf_counter()
    waiting = deadline - began > 1.0
    try:
        while True:
            news = run.step(who, tree)
            if news["finished"] or board.stop.is_set():
                break
            if waiting and helper.ident is None and perf_counter() - began > 0.15:
                helper.start()  # most small models are finished before this pays off
            if waiting and guide:
                waiting = False
                start = guide[0].bound if guide[0].pool else -math.inf
                own = run.data.value(news["bound"])
                span = abs(board.value - own) if board.best is not None else abs(own)
                if start > own + 0.02 * span:
                    run.stop()
                    run = _Run(guide[0], board, threads, seed, deadline, tree is not None)
                    if tree is not None:
                        tree.restart()
            time.sleep(pause)
            pause = min(0.02, 1.3 * pause)
    finally:
        halt.set()
        run.stop()
    if not news["exhausted"] or news["unproven"]:
        return
    board.nodes = news["nodes"]
    if board.best is None:
        if not math.isfinite(news["best"]):
            board.infeasible(who)
        return
    data = run.data
    board.rigorous = data.exact and news["rigorous"]
    # Without a common step of all values, branches were cut off within 1e-9 of the best one.
    slack = 0.0 if data.step else 1e-9 * max(1.0, abs(board.value))
    board.certify(board.value - slack, who)


def _draw(tree, news, data, sign):
    for number, parent, depth, bound, state in news["drawn"]:
        value = sign * data.value(bound) if math.isfinite(bound) else None
        tree.node(number, parent, depth, value, state)
    tree.focus = news["focus"]
    tree.stats = {"total": news["nodes"], "open": news["open"], "cuts": news["cuts"]}
    tree.flush(news["finished"])
