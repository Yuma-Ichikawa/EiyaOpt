"""Measure what a GPU adds: python benchmarks/gpu.py [--json out.json]

1. Dense quadratic binary problems with QQA: the CPU search alone, and with GPU populations.
2. Large sparse LPs with cuOpt against HiGHS, if cuOpt is installed.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from eiyaopt import Problem, gpu, solve
from eiyaopt.engines.solvers import cuopt


def dense(n: int):
    """Beasley-style data: integer coefficients between -100 and 100."""
    import torch
    from qqa.compile import SparseQUBO

    rng = np.random.default_rng(n)
    q = np.triu(rng.integers(-100, 101, (n, n)).astype(float))
    return SparseQUBO.from_dense(torch.from_numpy(q))


def transport(sources: int, targets: int) -> Problem:
    rng = np.random.default_rng(1)
    cost = rng.integers(1, 100, (sources, targets))
    demand = rng.integers(1, 50, targets)
    supply = int(demand.sum() * 1.2 / sources) + 1
    names = [[f"x{i}_{j}" for j in range(targets)] for i in range(sources)]
    rows = [
        {"name": f"s{i}", "terms": dict.fromkeys(names[i], 1.0), "op": "<=", "rhs": supply}
        for i in range(sources)
    ]
    rows += [
        {"name": f"d{j}", "terms": {names[i][j]: 1.0 for i in range(sources)}, "op": ">=",
         "rhs": int(demand[j])}
        for j in range(targets)
    ]  # fmt: skip
    return Problem.model_validate(
        {
            "sense": "min",
            "variables": [{"name": k} for row in names for k in row],
            "objective": {
                names[i][j]: int(cost[i, j]) for i in range(sources) for j in range(targets)
            },
            "constraints": rows,
        }
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seconds", type=float, default=10)
    parser.add_argument("--sizes", default="2000,5000,10000")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    out = {"device": gpu.describe(), "cases": []}
    print(out["device"], flush=True)
    if gpu.device() is None:
        raise SystemExit("No GPU found. Install PyTorch for CUDA or use an Apple silicon Mac.")

    def record(**row):
        out["cases"].append(row)
        print(row, flush=True)

    import qqa

    if hasattr(qqa, "search_qubo"):
        for n in map(int, args.sizes.split(",")):
            qubo = dense(n)
            for use in (False, True):
                r = qqa.search_qubo(qubo, budget=args.seconds, accelerate=use)
                record(case=f"dense-{n}", gpu=use, objective=r.objective, native=r.native,
                       seconds_to_best=round(r.seconds_to_best, 2),
                       sources=sorted({s for *_, s in r.history}))  # fmt: skip
    else:
        print(f"QQA {qqa.__version__} has no search_qubo. Skipping the QUBO part.")
    if cuopt.available():
        for size in (200, 600):
            p = transport(size, size)
            for engine in ("highs", "cuopt"):
                r = solve(p, engine=engine, time_limit=300)
                record(case=f"transport-{size}", engine=r.engine, status=r.status,
                       objective=r.objective, seconds=round(r.elapsed, 2))  # fmt: skip
    if args.json:
        args.json.write_text(json.dumps(out, indent=1) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
