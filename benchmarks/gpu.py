"""Measure what a GPU adds: python benchmarks/gpu.py [--json out.json]

1. Relaxed updates per second of the annealer.
2. Dense quadratic binary problems: the CPU search alone, and with GPU starting points.
3. Large sparse LPs with cuOpt against HiGHS, if cuOpt is installed.
Every returned solution is evaluated on the original data.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from scipy.sparse import csr_matrix

from eiyaopt import Problem, gpu, solve
from eiyaopt.engines import cuopt, qubo


def dense(n: int):
    """Beasley-style data: integer coefficients between -100 and 100."""
    rng = np.random.default_rng(n)
    q = np.triu(rng.integers(-100, 101, (n, n)).astype(float), 1)
    return rng.integers(-100, 101, n).astype(float), csr_matrix(q + q.T)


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
    if gpu.device() is None:
        raise SystemExit("No GPU found. Install PyTorch for CUDA or use an Apple silicon Mac.")
    out["annealer"] = gpu.benchmark()
    print(out["annealer"], flush=True)

    def record(**row):
        out["cases"].append(row)
        print(row, flush=True)

    for n in map(int, args.sizes.split(",")):
        linear, matrix = dense(n)
        for use in (False, True):
            trace = []
            start = perf_counter()
            energy, x, used = qubo.search(
                linear, matrix, start + args.seconds, use_gpu=use,
                report=lambda e, _, who: trace.append((perf_counter() - start, e, who)),  # noqa: B023
            )  # fmt: skip
            point = x.astype(float)
            assert abs(point @ linear + 0.5 * point @ (matrix @ point) - energy) < 1e-3
            wins = sum(who == "gpu" for *_, who in trace)
            record(case=f"dense-{n}", gpu=used, energy=energy, seconds_to_best=round(trace[-1][0], 2),
                   gpu_improvements=wins)  # fmt: skip
        annealer = gpu.Annealer(linear, matrix)
        annealer.run(10)
        start = perf_counter()
        points = annealer.run(1000).astype(float)
        wall = perf_counter() - start
        energies = points @ linear + 0.5 * np.einsum("ij,ij->i", points @ matrix, points)
        record(case=f"dense-{n}", method="annealer only", energy=energies.min(), seconds=round(wall, 2),
               copies=annealer.copies)  # fmt: skip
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
