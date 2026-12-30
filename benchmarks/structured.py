"""Models whose textbook formulation is weak, where recognizing the structure pays off.

    python benchmarks/structured.py --solvers eiyaopt,highs,scip --time-limit 20 --out r.json

Every solver receives the same linear model. EiyaOpt has to recognize the structure itself.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import tempfile
import time
from pathlib import Path

from eiyaopt import Model, Problem, export, quicksum, solve, verify

# Fisher and Thompson (1963), 10 x 10: machine and duration of each operation. Optimum 930.
FT10 = """0 29 1 78 2 9 3 36 4 49 5 11 6 62 7 56 8 44 9 21
0 43 2 90 4 75 9 11 3 69 1 28 6 46 5 46 7 72 8 30
1 91 0 85 3 39 2 74 8 90 5 10 7 12 6 89 9 45 4 33
1 81 2 95 0 71 4 99 6 9 8 52 7 85 3 98 9 22 5 43
2 14 0 6 1 22 5 61 3 26 4 69 8 21 7 49 9 72 6 53
2 84 1 2 5 52 3 95 8 48 9 72 0 47 6 65 4 6 7 25
1 46 0 37 3 61 2 13 6 32 5 21 9 32 8 89 7 30 4 55
2 31 0 86 1 46 5 74 4 32 6 88 8 19 9 48 7 36 3 79
0 76 1 69 3 76 5 51 2 85 9 11 6 40 7 89 4 26 8 74
1 85 0 13 2 61 6 7 8 64 9 76 5 47 3 52 4 90 7 45"""


def jobshop(jobs) -> Problem:
    """Big-M formulation (Manne, 1960) with continuous start times."""
    m = Model("jobshop")
    horizon = sum(d for job in jobs for _, d in job)
    start = {(j, k): m.var(f"s{j}_{k}") for j, job in enumerate(jobs) for k in range(len(job))}
    end = m.var("makespan")
    machines: dict[int, list] = {}
    for j, job in enumerate(jobs):
        for k, (machine, d) in enumerate(job):
            machines.setdefault(machine, []).append((start[j, k], d))
            following = start[j, k + 1] if k + 1 < len(job) else end
            m.add(following >= start[j, k] + d)
    for machine, tasks in machines.items():
        for a, (s, p) in enumerate(tasks):
            for b, (t, q) in enumerate(tasks[:a]):
                y = m.binary(f"y{machine}_{a}_{b}")
                m.add(s + p <= t + horizon * y)
                m.add(t + q <= s + horizon * (1 - y))
    return m.minimize(end).problem()


def random_jobshop(n, machines, seed):
    rng = random.Random(seed)
    return [
        [(k, rng.randint(1, 99)) for k in rng.sample(range(machines), machines)] for _ in range(n)
    ]


def packing(n, seed, capacity=1000, low=150, high=500) -> Problem:
    rng = random.Random(seed)
    sizes = [rng.randint(low, high) for _ in range(n)]
    bins = range(-(-sum(sizes) * 5 // (4 * capacity)) + 1)
    m = Model("packing")
    use = [m.binary(f"y{j}") for j in bins]
    put = [[m.binary(f"x{i}_{j}") for j in bins] for i in range(n)]
    for row in put:
        m.add(quicksum(row) == 1)
    for j in bins:
        m.add(quicksum(w * put[i][j] for i, w in enumerate(sizes)) <= capacity * use[j])
    return m.minimize(quicksum(use)).problem()


def tour(n, seed) -> Problem:
    """Miller, Tucker and Zemlin (1960)."""
    rng = random.Random(seed)
    at = [(rng.random() * 1000, rng.random() * 1000) for _ in range(n)]
    m = Model("tour")
    x = {
        (i, j): m.binary(f"x{i}_{j}") for i in range(n) for j in range(n) if i != j
    }  # fmt: skip
    u = [None, *(m.var(f"u{i}", lb=1, ub=n - 1) for i in range(1, n))]
    for i in range(n):
        m.add(quicksum(x[i, j] for j in range(n) if j != i) == 1)
        m.add(quicksum(x[j, i] for j in range(n) if j != i) == 1)
    for i in range(1, n):
        for j in range(1, n):
            if i != j:
                m.add(u[i] - u[j] + n * x[i, j] <= n - 1)
    cost = {
        (i, j): round(((at[i][0] - at[j][0]) ** 2 + (at[i][1] - at[j][1]) ** 2) ** 0.5)
        for i, j in x
    }
    return m.minimize(quicksum(c * x[k] for k, c in cost.items())).problem()


def cut(n, degree, seed) -> Problem:
    """Maximum cut as a quadratic objective. Linear solvers get the standard linearization."""
    rng = random.Random(seed)
    m = Model("cut")
    x = [m.binary(f"x{i}") for i in range(n)]
    edges = {tuple(sorted(rng.sample(range(n), 2))) for _ in range(n * degree // 2)}
    return m.maximize(quicksum(x[i] + x[j] - 2 * x[i] * x[j] for i, j in sorted(edges))).problem()


def suite() -> dict[str, tuple[str, callable]]:
    ft10 = [
        list(zip(*[iter(map(int, line.split()))] * 2, strict=True)) for line in FT10.splitlines()
    ]
    return {
        "jobshop-ft10": ("scheduling", lambda: jobshop(ft10)),
        "jobshop-8x8": ("scheduling", lambda: jobshop(random_jobshop(8, 8, 1))),
        "jobshop-15x5": ("scheduling", lambda: jobshop(random_jobshop(15, 5, 2))),
        "packing-60": ("packing", lambda: packing(60, 1)),
        "packing-120": ("packing", lambda: packing(120, 2)),
        "packing-250": ("packing", lambda: packing(250, 3)),
        "tour-25": ("tour", lambda: tour(25, 1)),
        "tour-50": ("tour", lambda: tour(50, 2)),
        "tour-100": ("tour", lambda: tour(100, 3)),
        "cut-60": ("cut", lambda: cut(60, 6, 1)),
        "cut-200": ("cut", lambda: cut(200, 6, 2)),
        "cut-1000": ("cut", lambda: cut(1000, 10, 3)),
    }


def other(problem: Problem, solver: str, seconds: float, threads: int):
    """SCIP or Gurobi on the exported file. Returns status, objective and bound."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "model.lp"
        path.write_text(export(problem, "lp"), encoding="utf8")
        if solver == "scip":
            from pyscipopt import Model as Scip

            model = Scip()
            model.hideOutput()
            model.readProblem(str(path))
            model.setParam("limits/time", seconds)
            start = time.perf_counter()
            model.optimize()
            wall = time.perf_counter() - start
            found = model.getNSols() > 0
            status = (
                "optimal" if model.getStatus() == "optimal" else "feasible" if found else "limit"
            )
            return status, model.getObjVal() if found else None, model.getDualbound(), wall
        import gurobipy as gp

        model = gp.read(str(path))
    model.Params.OutputFlag, model.Params.MIPGap = 0, 0
    model.Params.TimeLimit, model.Params.Threads = seconds, threads
    start = time.perf_counter()
    model.optimize()
    wall = time.perf_counter() - start
    status = "optimal" if model.Status == 2 else "feasible" if model.SolCount else "limit"
    return status, model.ObjVal if model.SolCount else None, model.ObjBound, wall


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--solvers", default="eiyaopt,highs,scip")
    parser.add_argument("--only", default="")
    parser.add_argument("--time-limit", type=float, default=20)
    parser.add_argument("--threads", type=int, default=min(8, os.cpu_count() or 1))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    solve({"sense": "max", "variables": [{"name": "x", "ub": 1}], "objective": {"x": 1}})
    runs = []
    for name, (family, build) in suite().items():
        if not any(k in name for k in args.only.split(",")):
            continue
        problem = build()
        for solver in args.solvers.split(","):
            if solver in ("eiyaopt", "highs"):
                engine = "auto" if solver == "eiyaopt" else "highs"
                start = time.perf_counter()
                r = solve(
                    problem, engine=engine, time_limit=args.time_limit, threads=args.threads
                )
                wall = time.perf_counter() - start
                row = {"status": r.status, "objective": r.objective, "bound": r.bound,
                       "engine": r.engine}  # fmt: skip
                assert not r.values or verify(problem, r.values).valid
            else:
                status, value, bound, wall = other(problem, solver, args.time_limit, args.threads)
                row = {"status": status, "objective": value, "bound": bound}
            runs.append(
                {"case": name, "family": family, "solver": solver, "wall": round(wall, 3)} | row
            )
            print(f"{name:15}{solver:9}{row['status']:10}{wall:8.2f}s  {row['objective']}"
                  f"  bound {row['bound']}  {row.get('engine', '')}", flush=True)  # fmt: skip
    if args.out:
        report = {"time_limit": args.time_limit, "threads": args.threads, "runs": runs}
        args.out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
