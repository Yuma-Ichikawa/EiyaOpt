"""Members that improve known solutions: large neighbourhood search and weighted jumps."""

from __future__ import annotations

import random
from time import perf_counter

import numpy as np

from ...matrix import Matrix
from ..solvers import highs
from .board import Board
from .tree import polish

try:
    from eiyaopt import _search
except ImportError:
    _search = None


def neighbourhood(p, o, lp, board: Board, deadline, ident: int):
    """Large neighbourhood search: free part of the incumbent and solve the rest exactly."""
    import highspy as h

    m = board.m
    rng = np.random.default_rng((o.seed, ident))
    who = "neighborhood"
    n = len(p.variables)
    columns = np.arange(n, dtype=np.int32)
    base_lower, base_upper = m.lb.copy(), m.ub.copy()
    movable = np.flatnonzero(m.integral & (base_lower < base_upper))
    if movable.size < 4:
        return
    s = highs.new_solver()
    highs.configure(s, p, o, lp, mip_rel_gap=1e-3, random_seed=(o.seed + 7919 * ident) % 2**31)
    used = np.flatnonzero(m.cost).astype(np.int32)
    if not used.size:
        return
    infinity = h.kHighsInf
    s.addRow(-infinity, infinity, used.size, used, m.cost[used])
    cutoff_row = s.getNumRow() - 1
    s.HandleKeyboardInterrupt = False
    s.cbMipInterrupt += lambda e: e.interrupt() if board.stop.is_set() else None
    s.cbSimplexInterrupt += lambda e: e.interrupt() if board.stop.is_set() else None
    s.cbMipImprovingSolution += lambda e: board.offer(e.data_out.mip_solution, who)

    relaxed = None
    if ident == 0 and deadline - perf_counter() > 0.5:
        r = highs.new_solver()
        highs.configure(r, p, o, lp, time_limit=min(20.0, (deadline - perf_counter()) / 4))
        r.changeColsIntegrality(n, columns, np.zeros(n, dtype=np.uint8))
        r.HandleKeyboardInterrupt = False
        r.cbSimplexInterrupt += lambda e: e.interrupt() if board.stop.is_set() else None
        r.run()
        if r.getModelStatus() == h.HighsModelStatus.kOptimal:
            relaxed = np.array(r.getSolution().col_value)
            board.push_bound(m.sign * r.getInfo().objective_function_value, who)
        board.relaxed = relaxed
    csc = m.a.tocsc()
    csr = m.a
    jump = Jump(p, lp, m, o.seed + ident) if _search is not None else None
    starts = ["relaxed", "zero", "random"]
    tries = ident
    moves = ["random", "rows", "relaxed", "crossover"]
    weight = dict.fromkeys(moves, 1.0)
    fixed_share = dict.fromkeys(moves, 0.6 + 0.08 * (ident % 4))
    pick = random.Random(o.seed + ident)
    misses = 0
    while not board.stop.is_set() and perf_counter() < deadline - 0.05:
        x = board.incumbent()
        relaxed = getattr(board, "relaxed", None)
        if x is None:
            if relaxed is not None and ident == 0:
                # No solution yet: round the integers the relaxation already agrees on.
                agree = movable[np.abs(relaxed[movable] - np.rint(relaxed[movable])) < 1e-6]
                keep = rng.permutation(agree)[: int(agree.size * fixed_share["random"])]
                _sub(
                    s,
                    base_lower,
                    base_upper,
                    keep,
                    np.rint(relaxed),
                    columns,
                    None,
                    m,
                    cutoff_row,
                    deadline,
                    pick,
                )
                fixed_share["random"] = max(0.0, fixed_share["random"] - 0.15)
                if fixed_share["random"] > 0:
                    continue
            if jump is not None:
                jump.run(board, jump.start(starts[tries % 3], relaxed), 0.5, deadline)
                tries += 1
                continue
            with board.improved:
                board.improved.wait(0.1)
            continue
        value = board.value
        options = [
            k
            for k in moves
            if (k != "relaxed" or relaxed is not None)
            and (k != "crossover" or len(board.pool) > 1)
        ]
        move = pick.choices(options, [weight[k] for k in options])[0]
        count = max(2, int(movable.size * (1 - fixed_share[move])))
        if move == "random":
            free = rng.choice(movable, count, replace=False)
        elif move == "rows":
            free = connected(csr, csc, movable, count, rng)
        else:
            other = relaxed if move == "relaxed" else pick.choice(board.pool[1:])
            differs = movable[np.abs(other[movable] - x[movable]) > 1e-6]
            free = differs
            if differs.size < count:
                extra = rng.choice(movable, count - differs.size, replace=False)
                free = np.union1d(differs, extra)
            elif differs.size > 2 * count:
                free = rng.choice(differs, 2 * count, replace=False)
        keep = np.setdiff1d(movable, free, assume_unique=False)
        status = _sub(
            s,
            base_lower,
            base_upper,
            keep,
            x,
            columns,
            value,
            m,
            cutoff_row,
            deadline,
            pick,
        )
        won = board.value < value and board.by.get("incumbent") == who
        weight[move] = max(0.2, 0.85 * weight[move] + (1.0 if won else 0.0))
        misses = 0 if won else misses + 1
        if jump is not None and misses and misses % 4 == 0:
            misses = 0 if jump.run(board, x, 0.4, deadline) else misses
        if misses > 8:
            # Leave the core to the proof until another member improves the incumbent.
            with board.improved:
                if board.value == value and not board.stop.is_set():
                    board.improved.wait(min(8.0, 0.25 * 2 ** (misses - 9)))
        if not won:
            solved = status in (h.HighsModelStatus.kInfeasible, h.HighsModelStatus.kOptimal)
            step = -0.06 if solved else 0.05
            fixed_share[move] = min(0.95, max(0.05, fixed_share[move] + step))


class Jump:
    """Native weighted search on the original rows. It needs no relaxation, so it often finds
    first solutions of large models before the tree does, and improves them with small steps."""

    def __init__(self, p, lp, m: Matrix, seed: int):
        self.p, self.lp, self.m = p, lp, m
        self.rng = np.random.default_rng((seed, 99))
        csr, csc = m.a.tocsr(), m.a.tocsc()

        def plain(x):
            return np.nan_to_num(np.array(x, float), posinf=1e300, neginf=-1e300)

        self.arrays = (
            csr.indptr.astype(np.int64), csr.indices.astype(np.int32), csr.data.astype(float),
            csc.indptr.astype(np.int64), csc.indices.astype(np.int32), csc.data.astype(float),
            plain(m.lower), plain(m.upper), plain(m.lb), plain(m.ub),
            m.integral.astype(np.uint8), (m.sign * m.cost).astype(float),
        )  # fmt: skip
        self.mixed = not m.integral.all()

    def start(self, kind, relaxed=None):
        """Points to begin from: bounds near zero, the rounded relaxation, or random values."""
        m = self.m
        low = np.where(np.isfinite(m.lb), m.lb, np.minimum(m.ub, 0))
        high = np.where(np.isfinite(m.ub), m.ub, np.maximum(low, 0) + 1)
        if kind == "relaxed" and relaxed is not None:
            up = self.rng.random(len(relaxed)) < relaxed - np.floor(relaxed)
            return np.where(m.integral, np.floor(relaxed) + up, relaxed)
        if kind == "random":
            x = low + self.rng.random(len(low)) * (high - low)
            return np.where(m.integral, np.rint(x), x)
        return np.clip(np.zeros(len(low)), low, high)

    def run(self, board: Board, x, seconds: float, deadline: float) -> bool:
        m = self.m
        x = np.array(x, float)
        value = board.value - m.sign * m.offset if board.best is not None else 1e300
        margin = max(m.step * 0.999, 1e-6 * max(1.0, abs(value))) if value < 1e299 else 0.0
        found, _ = _search.mip(
            m.a.shape[0], m.a.shape[1], m.a.nnz, *self.arrays, x, value, margin,
            max(0.01, min(seconds, deadline - perf_counter())), int(self.rng.integers(2**63)),
            board.halt,
        )  # fmt: skip
        if found >= 1e299 or board.stop.is_set():
            return False
        better = board.offer(x, "jump")
        if self.mixed and self.m.a.nnz < 2_000_000 and not board.stop.is_set():
            # The integers may be good while the continuous part is only a first guess.
            fixed = polish(self.p, self.lp, x, min(deadline, perf_counter() + 2))
            if fixed is not None:
                better |= board.offer(fixed, "jump")
        return better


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


def _sub(s, base_lower, base_upper, keep, x, columns, value, m, cutoff_row, deadline, pick):
    import highspy as h

    lower, upper = base_lower.copy(), base_upper.copy()
    lower[keep] = upper[keep] = np.clip(x[keep], base_lower[keep], base_upper[keep])
    s.clearSolver()
    s.changeColsBounds(len(columns), columns, lower, upper)
    infinity = h.kHighsInf
    if value is None:
        s.changeRowBounds(cutoff_row, -infinity, infinity)
    else:
        # Rows are stated in user units: sign * (cost @ x) must beat the incumbent.
        margin = max(m.step * 0.999, 1e-6 * max(1.0, abs(value)))
        target = m.sign * (value - margin) - m.offset
        if m.sign > 0:
            s.changeRowBounds(cutoff_row, -infinity, target)
        else:
            s.changeRowBounds(cutoff_row, target, infinity)
    left = deadline - perf_counter()
    s.setOptionValue("time_limit", s.getRunTime() + max(0.05, min(left, 4.0, 0.5 + left / 8)))
    s.setOptionValue("mip_max_nodes", 400)
    s.setOptionValue("random_seed", pick.randrange(2**31 - 1))
    s.run()
    return s.getModelStatus()
