"""Quadratic unconstrained binary optimization, which includes maximum cut.

Branch and bound needs a product variable per pair and drowns in their weak relaxation.
Here several tabu searches work on the original variables, a GPU adds diverse starting points,
and good solutions are recombined. Small models are then proved by the general race.
"""

from __future__ import annotations

import os
import threading
from time import perf_counter

import numpy as np
from scipy.sparse import csr_matrix

from .. import gpu
from ..schema import Problem, Result

try:
    from eiyaopt import _search
except ImportError:
    _search = None

HAS_NATIVE = _search is not None


def recognize(p: Problem):
    """Binary variables, at least one product, and no constraints."""
    if not p.quadratic or p.constraints or not HAS_NATIVE:
        return None
    if any(v.kind != "binary" or v.lb != 0 or v.ub != 1 for v in p.variables):
        return None
    index = {v.name: i for i, v in enumerate(p.variables)}
    sign = 1.0 if p.sense == "min" else -1.0
    linear = np.zeros(len(index))
    for k, c in p.objective.items():
        linear[index[k]] += sign * c
    first, second, value = [], [], []
    for q in p.quadratic:
        i, j = index[q.a], index[q.b]
        if i == j:
            linear[i] += sign * q.c
        else:
            first += [i, j]
            second += [j, i]
            value += [sign * q.c] * 2
    n = len(index)
    matrix = csr_matrix((value, (first, second)), shape=(n, n))
    matrix.sum_duplicates()
    matrix.eliminate_zeros()
    return linear, matrix


class Pool:
    """Shared elite solutions of the searching threads."""

    def __init__(self, report, size=16):
        self.lock = threading.Lock()
        self.size, self.report = size, report
        self.points: list[tuple[float, bytes]] = []
        self.best = np.inf
        self.found_at = perf_counter()

    def add(self, energy: float, x: np.ndarray, who: str):
        key = x.tobytes()
        with self.lock:
            if any(key == k for _, k in self.points):
                return
            self.points = sorted([*self.points, (energy, key)], key=lambda e: e[0])[: self.size]
            better = energy < self.best - 1e-9
            if better:
                self.best, self.found_at = energy, perf_counter()
        if better:
            self.report(energy, x, who)

    def pick(self, rng):
        with self.lock:
            points = self.points
        if len(points) < 2:
            return None
        a, b = rng.choice(len(points), 2, replace=False)
        return [np.frombuffer(points[i][1], np.uint8) for i in (min(a, b), max(a, b))]


def search(
    linear,
    matrix,
    deadline,
    *,
    threads=0,
    seed=0,
    stop=None,
    report=lambda *_: None,
    use_gpu=None,
):
    """Best point found until the deadline. report(energy, x, who) sees every improvement."""
    n = len(linear)
    threads = threads or min(8, os.cpu_count() or 1)
    stop = stop or threading.Event()
    pool = Pool(report)
    buffers = (
        matrix.indptr.astype(np.int64),
        matrix.indices.astype(np.int32),
        matrix.data.astype(np.float64),
        np.asarray(linear, np.float64),
    )
    # In a pure cut problem a solution and its complement are the same cut.
    field = np.asarray(matrix.sum(axis=1)).ravel()
    symmetric = matrix.nnz > 0 and np.allclose(2 * linear, -field)
    queue: list[np.ndarray] = []
    waiting = threading.Lock()

    def tabu(ident: int):
        rng = np.random.default_rng((seed, ident))
        slice_seconds = min(0.15 + n / 20_000, 1.0)

        def run(x, seconds, cooling):
            left = deadline - perf_counter()
            if left <= 0.002:
                return np.inf
            return _search.qubo(
                n, matrix.nnz, *buffers, x, min(left, seconds), int(rng.integers(2**63)), cooling
            )[0]

        length = min(0.1 + n / 5000, 0.3 * max(0.05, deadline - perf_counter()))
        x, who = rng.integers(0, 2, n, dtype=np.uint8), "annealing"
        energy = run(x, length, True)
        if energy < np.inf:
            pool.add(energy, x, who)
        while not stop.is_set() and perf_counter() < deadline - 0.002:
            energy = run(x, slice_seconds, False)
            pool.add(energy, x, who if who != "annealing" else "tabu")
            who = "tabu"
            with waiting:
                fresh = queue.pop() if queue else None
            if fresh is not None:
                x, who = fresh.copy(), "gpu"
                continue
            parents = pool.pick(rng)
            if parents is None or rng.random() < 0.15:
                length *= 1.3  # slower cooling reaches better valleys
                x, who = rng.integers(0, 2, n, dtype=np.uint8), "annealing"
                energy = run(x, min(length, 0.3 * (deadline - perf_counter())), True)
                continue
            # Keep what two good solutions share, and mix the rest.
            a, b = parents
            if symmetric:
                b = _aligned(a, b)
            mask = rng.random(n) < rng.uniform(0.3, 0.7)
            x = np.where(mask, a, b).astype(np.uint8)
            flips = rng.random(n) < rng.uniform(0, 0.02)
            x[flips] ^= 1

    def anneal():
        annealer = gpu.Annealer(linear, matrix, seed=seed)
        steps = 400
        while not stop.is_set() and perf_counter() < deadline:
            started = perf_counter()
            points = annealer.run(
                steps, lambda: stop.is_set() or perf_counter() >= deadline
            ).astype(np.float64)
            energies = points @ linear + 0.5 * np.einsum("ij,ij->i", points @ matrix, points)
            order = np.argsort(energies)[: 2 * threads]
            with waiting:
                queue[:] = [points[i].astype(np.uint8) for i in order[::-1]]
            if perf_counter() - started < 1.0:
                steps = min(20_000, steps * 2)

    workers = [threading.Thread(target=tabu, args=(i,), daemon=True) for i in range(threads)]
    if use_gpu is None:
        # Dense products are the GPU's strength. On sparse models the CPU search is ahead, and
        # an Apple GPU shares its memory bandwidth with the CPU.
        density = matrix.nnz / (n * n)
        least = 1000 if density > 0.2 else 10**9
        use_gpu = n >= least and deadline - perf_counter() > 3 and gpu.device() == "cuda"
    use_gpu = bool(use_gpu) and gpu.device() is not None
    if use_gpu:
        workers.append(threading.Thread(target=anneal, daemon=True))
    for w in workers:
        w.start()
    for w in workers[:threads]:
        w.join()
    if use_gpu:
        stop.set() if perf_counter() >= deadline else None
        workers[-1].join(timeout=5)
    energy, key = pool.points[0]
    return energy, np.frombuffer(key, np.uint8).copy(), use_gpu


def _aligned(a, b):
    """A cut equals its complement. Compare the two on the side where they agree more."""
    return 1 - b if np.count_nonzero(a == b) * 2 < len(a) else b


def heuristic_result(p: Problem, x, elapsed_details) -> Result:
    from ..verify import evaluate

    values = {v.name: int(b) for v, b in zip(p.variables, x, strict=True)}
    return Result(
        status="feasible",
        engine="qubo",
        values=values,
        objective=evaluate(p, values),
        message="良い解を見つけました。最適性は未確定です",
        details={"method": "parallel-tabu", **elapsed_details},
    )
