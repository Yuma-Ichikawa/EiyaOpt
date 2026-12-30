"""Quadratic unconstrained binary optimization, including maximum cut, with the QQA package.

Branch and bound needs a product variable per pair and drowns in their weak relaxation. QQA
(https://github.com/Yuma-Ichikawa/QQA4CO, `pip install qqa`) searches the original variables on
CPU and GPU. This module only recognizes the model, passes it on and reports progress.
"""

from __future__ import annotations

import importlib.util
from time import perf_counter

import numpy as np

from ..schema import Problem, Result
from ..verify import evaluate

INSTALL = 'pip install "eiyaopt[qqa]"'


def available() -> bool:
    return importlib.util.find_spec("qqa") is not None


def recognize(p: Problem):
    """Binary variables, at least one product, and no constraints. Minimization units."""
    if not p.quadratic or p.constraints:
        return None
    if any(v.kind != "binary" or v.lb != 0 or v.ub != 1 for v in p.variables):
        return None
    index = {v.name: i for i, v in enumerate(p.variables)}
    sign = 1.0 if p.sense == "min" else -1.0
    linear = np.zeros(len(index))
    for k, c in p.objective.items():
        linear[index[k]] += sign * c
    pairs, weights = [], []
    for q in p.quadratic:
        i, j = index[q.a], index[q.b]
        if i == j:
            linear[i] += sign * q.c
        else:
            pairs.append((i, j))
            weights.append(sign * q.c)
    edges = np.array(pairs, dtype=np.int64).reshape(-1, 2)
    return linear, edges, np.array(weights, dtype=float)


def search(structure, deadline, *, threads=0, seed=0, stop, report) -> tuple[np.ndarray, dict]:
    """Best point found until the deadline. report(energy, source) sees every improvement."""
    import qqa
    import torch
    from qqa.compile import SparseQUBO

    linear, edges, weights = structure
    qubo = SparseQUBO(
        torch.from_numpy(linear), torch.from_numpy(edges.T), torch.from_numpy(weights)
    )
    budget = max(0.05, deadline - perf_counter())
    details = {"method": "qqa", "qqa": qqa.__version__}
    if hasattr(qqa, "search_qubo"):
        r = qqa.search_qubo(
            qubo,
            budget=budget,
            threads=threads or None,
            seed=seed,
            on_improvement=lambda energy, _, source: report(energy, source),
            should_stop=stop.is_set,
        )
        details |= {"native": r.native, "gpu": r.accelerated}
        return r.solution.numpy().astype(np.uint8), details
    return _anneal(qqa, torch, qubo, deadline, seed, stop, report), details


def _anneal(qqa, torch, qubo, deadline, seed, stop, report) -> np.ndarray:
    """Releases without search_qubo: repeat QQA runs with a growing number of steps."""
    from qqa.problems import QUBOProblem
    from qqa.relaxation import BinaryRelaxation

    class Model(QUBOProblem):
        def __init__(self):
            self.sparse_qubo = qubo.to("cpu", torch.float32)
            self.num_nodes = qubo.num_variables
            self.relaxation = BinaryRelaxation()

        def generate_qubo_matrix(self):
            return self.sparse_qubo.to_dense()

        def loss_fn(self, x):
            return self.sparse_qubo.accelerated_energy(x)

    qqa.fix_seed(seed)
    best, value, steps = np.zeros(qubo.num_variables, np.uint8), float("inf"), 200
    while value == float("inf") or perf_counter() < deadline - 0.02 and not stop.is_set():
        began = perf_counter()
        r = qqa.anneal(
            Model(),
            num_epochs=steps,
            time_limit=max(0.05, deadline - began),
            verbose=False,
            record_history=False,
        )
        x = r.best_sol.detach().cpu().reshape(-1).round()
        energy = float(qubo.energy(x.double()))
        if energy < value - 1e-9:
            best, value = x.numpy().astype(np.uint8), energy
            report(energy, "qqa")
        if perf_counter() - began < 0.25 * (deadline - perf_counter()):
            steps *= 2
    return best


def heuristic_result(p: Problem, x, details) -> Result:
    values = {v.name: int(b) for v, b in zip(p.variables, x, strict=True)}
    return Result(
        status="feasible",
        engine="qubo",
        values=values,
        objective=evaluate(p, values),
        message="良い解を見つけました。最適性は未確定です",
        details=details,
    )
