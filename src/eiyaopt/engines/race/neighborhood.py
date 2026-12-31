"""Large neighbourhood search: free a part of the best solution and solve the rest exactly."""

from __future__ import annotations

import random
from time import perf_counter

import numpy as np

from ..solvers import highs
from .board import Board
from .jump import Jump, _search

_WHO = "neighborhood"
_MOVES = ("random", "rows", "relaxed", "crossover")


class Neighbourhood:
    """One searcher. It learns which moves pay off and how much of a solution to keep."""

    def __init__(self, p, o, lp, board: Board, deadline: float, ident: int):
        self.p, self.o, self.lp, self.board = p, o, lp, board
        self.deadline, self.ident, self.m = deadline, ident, board.m
        self.rng = np.random.default_rng((o.seed, ident))
        self.pick = random.Random(o.seed + ident)
        self.columns = np.arange(len(p.variables), dtype=np.int32)
        self.movable = np.flatnonzero(self.m.integral & (self.m.lb < self.m.ub))
        self.csr, self.csc = self.m.a, self.m.a.tocsc()
        self.weight = dict.fromkeys(_MOVES, 1.0)
        self.kept = dict.fromkeys(_MOVES, 0.6 + 0.08 * (ident % 4))  # share that stays fixed
        self.misses, self.tries = 0, ident

    def run(self):
        used = np.flatnonzero(self.m.cost).astype(np.int32)
        if self.movable.size < 4 or not used.size:
            return
        self.solver = self.prepare(used)
        if self.ident == 0 and self.deadline - perf_counter() > 0.5:
            self.relax()
        self.jump = None
        if _search is not None:
            self.jump = Jump(self.p, self.lp, self.m, self.o.seed + self.ident)
        while not self.board.stop.is_set() and perf_counter() < self.deadline - 0.05:
            x = self.board.incumbent()
            if x is None:
                self.look_for_first()
            else:
                self.improve(x, self.board.value)

    # Preparation

    def interruptible(self, solver):
        solver.HandleKeyboardInterrupt = False
        solver.cbSimplexInterrupt += lambda e: e.interrupt() if self.board.stop.is_set() else None

    def prepare(self, used):
        """HiGHS for the small problems, with a row that asks for a better value."""
        s = highs.new_solver()
        seed = (self.o.seed + 7919 * self.ident) % 2**31
        highs.configure(s, self.p, self.o, self.lp, mip_rel_gap=1e-3, random_seed=seed)
        s.addRow(-np.inf, np.inf, used.size, used, self.m.cost[used])
        self.cutoff_row = s.getNumRow() - 1
        self.interruptible(s)
        s.cbMipInterrupt += lambda e: e.interrupt() if self.board.stop.is_set() else None
        s.cbMipImprovingSolution += lambda e: self.board.offer(e.data_out.mip_solution, _WHO)
        return s

    def relax(self):
        """The linear relaxation guides all searchers, and its value is a first bound."""
        import highspy as h

        r = highs.new_solver()
        limit = min(20.0, (self.deadline - perf_counter()) / 4)
        highs.configure(r, self.p, self.o, self.lp, time_limit=limit)
        n = self.columns.size
        r.changeColsIntegrality(n, self.columns, np.zeros(n, dtype=np.uint8))
        self.interruptible(r)
        r.run()
        if r.getModelStatus() == h.HighsModelStatus.kOptimal:
            self.board.relaxed = np.array(r.getSolution().col_value)
            self.board.push_bound(self.m.sign * r.getInfo().objective_function_value, _WHO)

    # Without a solution

    def look_for_first(self):
        relaxed = self.board.relaxed
        if relaxed is not None and self.ident == 0:
            # Round the integers that the relaxation already agrees on.
            near = np.abs(relaxed[self.movable] - np.rint(relaxed[self.movable])) < 1e-6
            agree = self.movable[near]
            keep = self.rng.permutation(agree)[: int(agree.size * self.kept["random"])]
            self.solve_rest(keep, np.rint(relaxed), None)
            self.kept["random"] = max(0.0, self.kept["random"] - 0.15)
            if self.kept["random"] > 0:
                return
        if self.jump is not None:
            begin = self.jump.start(("relaxed", "zero", "random")[self.tries % 3], relaxed)
            self.jump.run(self.board, begin, 0.5, self.deadline)
            self.tries += 1
            return
        with self.board.improved:
            self.board.improved.wait(0.1)

    # With a solution

    def improve(self, x, value: float):
        move = self.choose()
        free = self.free(move, x)
        keep = np.setdiff1d(self.movable, free, assume_unique=False)
        status = self.solve_rest(keep, x, value)
        won = self.board.value < value and self.board.by.get("incumbent") == _WHO
        self.learn(move, won, status)
        if self.jump is not None and self.misses and self.misses % 4 == 0:
            self.misses *= not self.jump.run(self.board, x, 0.4, self.deadline)
        if self.misses > 8:
            self.rest(value)

    def choose(self) -> str:
        ready = {
            "relaxed": self.board.relaxed is not None, "crossover": len(self.board.pool) > 1,
        }  # fmt: skip
        options = [k for k in _MOVES if ready.get(k, True)]
        return self.pick.choices(options, [self.weight[k] for k in options])[0]

    def free(self, move: str, x):
        """The variables that may change."""
        movable = self.movable
        count = max(2, int(movable.size * (1 - self.kept[move])))
        if move == "random":
            return self.rng.choice(movable, count, replace=False)
        if move == "rows":
            return connected(self.csr, self.csc, movable, count, self.rng)
        other = self.board.relaxed if move == "relaxed" else self.pick.choice(self.board.pool[1:])
        differs = movable[np.abs(other[movable] - x[movable]) > 1e-6]
        if differs.size < count:
            extra = self.rng.choice(movable, count - differs.size, replace=False)
            return np.union1d(differs, extra)
        if differs.size > 2 * count:
            return self.rng.choice(differs, 2 * count, replace=False)
        return differs

    def learn(self, move: str, won: bool, status):
        import highspy as h

        self.weight[move] = max(0.2, 0.85 * self.weight[move] + (1.0 if won else 0.0))
        self.misses = 0 if won else self.misses + 1
        if not won:
            solved = status in (h.HighsModelStatus.kInfeasible, h.HighsModelStatus.kOptimal)
            step = -0.06 if solved else 0.05
            self.kept[move] = min(0.95, max(0.05, self.kept[move] + step))

    def rest(self, value: float):
        """Leave the core to the proof until another member improves the incumbent."""
        with self.board.improved:
            if self.board.value == value and not self.board.stop.is_set():
                self.board.improved.wait(min(8.0, 0.25 * 2 ** (self.misses - 9)))

    def solve_rest(self, keep, x, value: float | None):
        """Solve with the variables in keep fixed to x. Solutions reach the board by themselves."""
        s, m = self.solver, self.m
        lower, upper = m.lb.copy(), m.ub.copy()
        lower[keep] = upper[keep] = np.clip(x[keep], m.lb[keep], m.ub[keep])
        s.clearSolver()
        s.changeColsBounds(self.columns.size, self.columns, lower, upper)
        low, high = -np.inf, np.inf
        if value is not None:
            # Rows are stated in user units: sign * (cost @ x) must beat the incumbent.
            margin = max(m.step * 0.999, 1e-6 * max(1.0, abs(value)))
            target = m.sign * (value - margin) - m.offset
            low, high = (low, target) if m.sign > 0 else (target, high)
        s.changeRowBounds(self.cutoff_row, low, high)
        left = self.deadline - perf_counter()
        slice_ = max(0.05, min(left, 4.0, 0.5 + left / 8))
        s.setOptionValue("time_limit", s.getRunTime() + slice_)
        s.setOptionValue("mip_max_nodes", 400)
        s.setOptionValue("random_seed", self.pick.randrange(2**31 - 1))
        s.run()
        return s.getModelStatus()


def connected(csr, csc, movable, count, rng):
    """Grow a set of variables that share constraints, starting from a random one."""
    allowed = np.zeros(csr.shape[1], bool)
    allowed[movable] = True
    chosen: list[int] = []
    seen = np.zeros(csr.shape[1], bool)
    queue = [int(rng.choice(movable))]
    seen[queue[0]] = True
    while len(chosen) < count:
        if not queue:
            rest = movable[~seen[movable]]
            if not rest.size:
                break
            queue.append(int(rng.choice(rest)))
            seen[queue[0]] = True
        j = queue.pop(int(rng.integers(len(queue))))
        chosen.append(j)
        rows = csc.indices[csc.indptr[j] : csc.indptr[j + 1]]
        for i in rng.permutation(rows)[:3]:
            near = csr.indices[csr.indptr[i] : csr.indptr[i + 1]]
            near = near[allowed[near] & ~seen[near]]
            if near.size > 24:
                near = rng.choice(near, 24, replace=False)
            seen[near] = True
            queue.extend(near.tolist())
    return np.array(chosen, dtype=np.int64)
