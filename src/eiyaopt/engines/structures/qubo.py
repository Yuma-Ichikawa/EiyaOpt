"""Quadratic unconstrained binary optimization, including maximum cut, with the QQA package.

Branch and bound needs a product variable per pair and drowns in their weak relaxation. QQA
(https://github.com/Yuma-Ichikawa/QQA4CO, `pip install qqa`) searches the original variables on
CPU and GPU. This module only recognizes the model, passes it on and reports progress.
"""

from __future__ import annotations

import importlib.util
from time import perf_counter

import numpy as np

from ..._extras import install
from ...schema import Problem, Result
from ...verify import evaluate

INSTALL = install("qqa")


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


def search(
    structure, deadline, *, threads=0, seed=0, stop, report, picture=None
) -> tuple[np.ndarray, dict]:
    """Best point found until the deadline. report(energy, source) sees every improvement, and
    picture the relaxed variables while QQA anneals them."""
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
        starts = []
        if picture is not None:
            # A short annealing run gives the search its first start, and something to see.
            first = perf_counter() + min(4.0, 0.25 * budget)
            starts = [_anneal(qqa, torch, qubo, first, seed, stop, report, picture)]
            budget = max(0.05, deadline - perf_counter())

        def improved(energy, x, source):
            report(energy, source)
            if picture is not None:
                picture.show(np.asarray(x), source)

        r = qqa.search_qubo(
            qubo,
            budget=budget,
            threads=threads or None,
            seed=seed,
            starts=starts,
            on_improvement=improved,
            should_stop=stop.is_set,
        )
        details |= {"native": r.native, "gpu": r.accelerated}
        return r.solution.numpy().astype(np.uint8), details
    return _anneal(qqa, torch, qubo, deadline, seed, stop, report, picture), details


def _watch(qqa, torch, picture):
    """A QQA callback that shows the best replica and the energies of all of them."""

    class Watch(qqa.Callback):
        def on_epoch_end(self, state):
            if not picture.due():
                return
            losses = state.losses.detach().reshape(-1)
            best = int(torch.argmin(losses))
            some = losses[:: max(1, len(losses) // 96)].cpu().numpy()
            low, high = float(some.min()), float(some.max())
            level = (some - low) / (high - low) if high > low else np.zeros(len(some))
            x = state.x.detach().reshape(len(losses), -1)[best].clamp(0, 1).cpu().numpy()
            picture.show(
                x, "qqa", replicas=np.round(level, 3).tolist(), field=round(float(state.bg), 4),
                step=round(state.epoch / max(1, state.num_epochs), 4),
            )  # fmt: skip

    return Watch()


def _anneal(qqa, torch, qubo, deadline, seed, stop, report, picture=None) -> np.ndarray:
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
    if picture is not None:
        # One long run shows the transition better than many short ones.
        for _ in range(2):  # the first call also pays for starting up
            began = perf_counter()
            qqa.anneal(Model(), num_epochs=30, verbose=False, record_history=False, polish=False)
        speed = 30 / max(1e-3, perf_counter() - began)
        steps = int(min(6000, max(200, 0.75 * speed * (deadline - perf_counter()))))
    while value == float("inf") or perf_counter() < deadline - 0.02 and not stop.is_set():
        began = perf_counter()
        r = qqa.anneal(
            Model(),
            num_epochs=steps,
            time_limit=max(0.05, deadline - began),
            verbose=False,
            record_history=False,
            callbacks=[_watch(qqa, torch, picture)] if picture is not None else [],
        )
        x = r.best_sol.detach().cpu().reshape(-1).round()
        energy = float(qubo.energy(x.double()))
        if energy < value - 1e-9:
            best, value = x.numpy().astype(np.uint8), energy
            report(energy, "qqa")
            if picture is not None:
                picture.show(best, "qqa", force=True)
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
        message="Found a good solution. Optimality is not proven",
        details=details,
    )
