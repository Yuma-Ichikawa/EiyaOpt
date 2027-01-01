"""Models whose textbook formulation is weak, where recognizing the structure pays off.

    python benchmarks/structured.py --solvers eiyaopt,highs,scip --time-limit 20 --out r.json

Every solver receives the same model. EiyaOpt has to recognize the structure itself. Products of
binary variables are linearized for HiGHS.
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


def routes(n, vehicles, seed, windows=False) -> Problem:
    """Deliveries with a load limit, and optionally time windows. Node 0 is the depot."""
    rng = random.Random(seed)
    at = [(50, 50), *((rng.random() * 100, rng.random() * 100) for _ in range(n))]
    demand = [0, *(rng.randint(5, 25) for _ in range(n))]
    room = -(-sum(demand) * 6 // (5 * vehicles))
    far = [[round(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5) for b in at] for a in at]
    m = Model("routes")
    nodes, stops = range(n + 1), range(1, n + 1)
    x = {(i, j): m.binary(f"x{i}_{j}") for i in nodes for j in nodes if i != j}
    load = [None, *(m.var(f"load{i}", lb=demand[i], ub=room) for i in stops)]
    for i in stops:
        m.add(quicksum(x[i, j] for j in nodes if j != i) == 1)
        m.add(quicksum(x[j, i] for j in nodes if j != i) == 1)
    m.add(quicksum(x[0, j] for j in stops) <= vehicles)
    for i in stops:
        for j in stops:
            if i != j:
                m.add(load[i] - load[j] + room * x[i, j] <= room - demand[j])
    if windows:
        opens = [rng.randint(0, 200) for _ in nodes]
        time_ = [None, *(m.var(f"t{i}", lb=opens[i], ub=opens[i] + 90) for i in stops)]
        for i in stops:
            m.add(time_[i] >= far[0][i] * x[0, i])
            for j in stops:
                if i != j:
                    big = opens[i] + 90 + far[i][j] + 10
                    m.add(time_[i] + far[i][j] + 10 <= time_[j] + big * (1 - x[i, j]))
    return m.minimize(quicksum(far[i][j] * v for (i, j), v in x.items())).problem()


def cut(n, degree, seed) -> Problem:
    """Maximum cut as a quadratic objective. Linear solvers get the standard linearization."""
    rng = random.Random(seed)
    m = Model("cut")
    x = [m.binary(f"x{i}") for i in range(n)]
    edges = {tuple(sorted(rng.sample(range(n), 2))) for _ in range(n * degree // 2)}
    return m.maximize(quicksum(x[i] + x[j] - 2 * x[i] * x[j] for i, j in sorted(edges))).problem()


def halves(n, density, seed) -> Problem:
    """Two teams of equal size with as few ties between them as possible."""
    rng = random.Random(seed)
    m = Model("halves")
    x = [m.binary(f"x{i}") for i in range(n)]
    m.add(quicksum(x) == n // 2)
    ties = [(i, j) for i in range(n) for j in range(i) if rng.random() < density]
    return m.minimize(quicksum(x[i] + x[j] - 2 * x[i] * x[j] for i, j in ties)).problem()


def products(n, seed) -> Problem:
    """Yes/no decisions where every pair has a gain or a loss of its own (QUBO)."""
    rng = random.Random(seed)
    m = Model("products")
    x = [m.binary(f"x{i}") for i in range(n)]
    pairs = quicksum(rng.randint(-100, 100) * x[i] * x[j] for i in range(n) for j in range(i))
    return m.minimize(pairs + quicksum(rng.randint(-100, 100) * v for v in x)).problem()


def portfolio(n, most, seed) -> Problem:
    """The lowest variance for a return, with a limit on the number of positions."""
    rng = random.Random(seed)
    m = Model("portfolio")
    w = [m.var(f"w{i}", ub=0.3) for i in range(n)]
    use = [m.binary(f"z{i}") for i in range(n)]
    factors = [[rng.gauss(0.8, 0.3), *(rng.gauss(0, 0.4) for _ in range(4))] for _ in range(n)]
    gains = [0.03 + 0.06 * f[0] + rng.gauss(0, 0.02) for f in factors]
    for a, b in zip(w, use, strict=True):
        m.add(a <= 0.3 * b)
        m.add(a >= 0.02 * b)
    m.add(quicksum(w) == 1)
    m.add(quicksum(use) <= most)
    m.add(quicksum(g * v for g, v in zip(gains, w, strict=True)) >= sorted(gains)[3 * n // 5])
    shared = [quicksum(factors[i][k] * w[i] for i in range(n)) for k in range(5)]
    own = quicksum(rng.uniform(0.01, 0.1) * v * v for v in w)
    return m.minimize(quicksum(0.03 * f * f for f in shared) + own).problem()


def regression(rows, n, most, seed) -> Problem:
    """Least squares with a limited number of variables (best subset)."""
    rng = random.Random(seed)
    data = []
    for _ in range(rows):
        row = [rng.gauss(0, 1)]
        for _ in range(n - 1):  # neighbours are correlated
            row.append(0.5 * row[-1] + 0.866 * rng.gauss(0, 1))
        data.append(row)
    true = {j: rng.choice([-1, 1]) * rng.uniform(0.5, 2) for j in rng.sample(range(n), most)}
    seen = [sum(b * row[j] for j, b in true.items()) + rng.gauss(0, 1.5) for row in data]
    m = Model("regression")
    b = [m.var(f"b{j}", lb=-5, ub=5) for j in range(n)]
    use = [m.binary(f"z{j}") for j in range(n)]
    for v, z in zip(b, use, strict=True):
        m.add(v <= 5 * z)
        m.add(v >= -5 * z)
    m.add(quicksum(use) <= most)
    both = [
        [sum(r[i] * r[j] for r in data) / rows for j in range(n)] for i in range(n)
    ]  # fmt: skip
    with_y = [sum(r[j] * y for r, y in zip(data, seen, strict=True)) / rows for j in range(n)]
    square = quicksum(both[i][j] * b[i] * b[j] for i in range(n) for j in range(n))
    rest = sum(y * y for y in seen) / rows
    return m.minimize(
        square - 2 * quicksum(g * v for g, v in zip(with_y, b, strict=True)) + rest
    ).problem()


def coloring(n, density, colors, seed) -> Problem:
    """Timetable: exams with a student in common need different slots."""
    rng = random.Random(seed)
    m = Model("coloring")
    use = [m.binary(f"y{c}") for c in range(colors)]
    x = [[m.binary(f"x{v}_{c}") for c in range(colors)] for v in range(n)]
    for row in x:
        m.add(quicksum(row) == 1)
    for u in range(n):
        for v in range(u):
            if rng.random() < density:
                for c in range(colors):
                    m.add(x[u][c] + x[v][c] <= use[c])
    for v in range(n):  # exams without a conflict still need an open slot
        for c in range(colors):
            m.add(x[v][c] <= use[c])
    return m.minimize(quicksum(use)).problem()


def balance(jobs, machines, seed, low=20, high=100) -> Problem:
    """Identical machines: finish the last job as early as possible."""
    rng = random.Random(seed)
    m = Model("balance")
    end = m.var("end")
    x = [[m.binary(f"x{i}_{j}") for j in range(machines)] for i in range(jobs)]
    length = [rng.randint(low, high) for _ in range(jobs)]
    for row in x:
        m.add(quicksum(row) == 1)
    for j in range(machines):
        m.add(quicksum(p * x[i][j] for i, p in enumerate(length)) <= end)
    return m.minimize(end).problem()


def independent(n, density, seed) -> Problem:
    """Choose the most valuable projects when some pairs exclude each other."""
    rng = random.Random(seed)
    m = Model("independent")
    x = [m.binary(f"x{i}") for i in range(n)]
    for i in range(n):
        for j in range(i):
            if rng.random() < density:
                m.add(x[i] + x[j] <= 1)
    return m.maximize(quicksum(rng.randint(1, 50) * v for v in x)).problem()


def location(customers, sites, seed) -> Problem:
    """Open sites and serve customers, with one linking row per site."""
    rng = random.Random(seed)

    def place():
        return rng.random() * 100, rng.random() * 100

    where = [place() for _ in range(sites)]
    who = [(place(), rng.randint(5, 30)) for _ in range(customers)]
    m = Model("location")
    y = [m.binary(f"y{j}") for j in range(sites)]
    x = [[m.var(f"x{i}_{j}") for j in range(sites)] for i in range(customers)]
    for row in x:
        m.add(quicksum(row) == 1)
    for j in range(sites):
        m.add(quicksum(x[i][j] for i in range(customers)) <= customers * y[j])
    freight = quicksum(
        round(d * ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 / 4) * x[i][j]
        for i, (a, d) in enumerate(who)
        for j, b in enumerate(where)
    )
    return m.minimize(400 * quicksum(y) + freight).problem()


def budgets(items, limits, seed) -> Problem:
    """Choose projects under several budgets at once. No special structure, only few rows."""
    rng = random.Random(seed)
    m = Model("budgets")
    x = [m.binary(f"x{i}") for i in range(items)]
    needs = [[rng.randint(10, 999) for _ in x] for _ in range(limits)]
    for row in needs:
        m.add(quicksum(a * v for a, v in zip(row, x, strict=True)) <= sum(row) // 2)
    gains = [sum(row[i] for row in needs) // limits + rng.randint(0, 500) for i in range(items)]
    return m.maximize(quicksum(g * v for g, v in zip(gains, x, strict=True))).problem()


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
        "routes-20": ("routes", lambda: routes(20, 4, 2)),
        "routes-25-windows": ("routes", lambda: routes(25, 6, 3, windows=True)),
        "routes-50-windows": ("routes", lambda: routes(50, 10, 3, windows=True)),
        "coloring-30": ("coloring", lambda: coloring(30, 0.4, 10, 1)),
        "coloring-50": ("coloring", lambda: coloring(50, 0.4, 13, 2)),
        "coloring-70": ("coloring", lambda: coloring(70, 0.5, 18, 3)),
        "balance-20x4": ("balance", lambda: balance(20, 4, 1)),
        "balance-40x12": ("balance", lambda: balance(40, 12, 2)),
        "balance-100x30": ("balance", lambda: balance(100, 30, 3)),
        "independent-80": ("independent", lambda: independent(80, 0.3, 1)),
        "independent-150": ("independent", lambda: independent(150, 0.4, 2)),
        "independent-300": ("independent", lambda: independent(300, 0.5, 3)),
        "location-80": ("location", lambda: location(80, 40, 1)),
        "location-200": ("location", lambda: location(200, 80, 2)),
        "location-400": ("location", lambda: location(400, 100, 3)),
        "budgets-100x5": ("budgets", lambda: budgets(100, 5, 1)),
        "budgets-250x5": ("budgets", lambda: budgets(250, 5, 2)),
        "budgets-150x10": ("budgets", lambda: budgets(150, 10, 3)),
        "cut-60": ("cut", lambda: cut(60, 6, 1)),
        "cut-200": ("cut", lambda: cut(200, 6, 2)),
        "cut-1000": ("cut", lambda: cut(1000, 10, 3)),
        "halves-30": ("halves", lambda: halves(30, 0.5, 1)),
        "halves-50": ("halves", lambda: halves(50, 0.5, 2)),
        "halves-70": ("halves", lambda: halves(70, 0.5, 3)),
        "products-30": ("products", lambda: products(30, 1)),
        "products-60": ("products", lambda: products(60, 2)),
        "products-100": ("products", lambda: products(100, 3)),
        "portfolio-40": ("portfolio", lambda: portfolio(40, 8, 1)),
        "portfolio-100": ("portfolio", lambda: portfolio(100, 10, 2)),
        "portfolio-200": ("portfolio", lambda: portfolio(200, 10, 3)),
        "regression-30": ("regression", lambda: regression(100, 30, 6, 1)),
        "regression-60": ("regression", lambda: regression(200, 60, 8, 2)),
        "regression-100": ("regression", lambda: regression(300, 100, 8, 3)),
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
                try:
                    r = solve(
                        problem, engine=engine, time_limit=args.time_limit, threads=args.threads
                    )
                except ValueError:  # HiGHS has no quadratic goals with whole numbers
                    runs.append({"case": name, "family": family, "solver": solver, "wall": None,
                                 "status": "unsupported", "objective": None, "bound": None})  # fmt: skip
                    print(f"{name:15}{solver:9}unsupported", flush=True)
                    continue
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
