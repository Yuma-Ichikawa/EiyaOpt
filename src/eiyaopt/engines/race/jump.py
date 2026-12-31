"""Weighted jumps: a local search in C++ that needs no relaxation."""

from __future__ import annotations

from time import perf_counter

import numpy as np

from ...matrix import Matrix
from .board import Board
from .tree import polish

try:
    from eiyaopt import _search
except ImportError:
    _search = None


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
