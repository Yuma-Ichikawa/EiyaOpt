"""Compare EiyaOpt with HiGHS, SCIP and optionally Gurobi on MIPLIB 2017 instances.

    python benchmarks/compare.py --set holdout --time-limit 20 --threads 8 \
        --data ~/miplib --out benchmarks/reports/holdout.json

Every solver gets the same model, threads and wall-clock limit and runs alone. Returned
points are checked with eiyaopt.verify against the original rows. Results are appended after
each run, so an interrupted comparison continues where it stopped.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
import time
import urllib.request
from importlib import metadata
from pathlib import Path

HERE = Path(__file__).parent
SETS = json.loads((HERE / "instances.json").read_text(encoding="utf8"))


def fetch(name: str, folder: Path) -> Path:
    path = folder / f"{name}.mps.gz"
    if not path.exists():
        folder.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(SETS["source"] + path.name, timeout=120) as response:
            path.write_bytes(response.read())
    return path


def references(folder: Path) -> dict[str, float | None]:
    path = folder / Path(SETS["solutions"]).name
    if not path.exists():
        with urllib.request.urlopen(SETS["solutions"], timeout=120) as response:
            path.write_bytes(response.read())
    out: dict[str, float | None] = {}
    for line in path.read_text().splitlines():
        kind, name, *rest = line.split()
        if kind in ("=opt=", "=best="):
            out[name] = float(rest[0])
        elif kind == "=inf=":
            out[name] = None
    # The published 6741.38 for binkar10_1 uses the integrality tolerance. The instance page
    # lists 6742.2 as its exact value, and SCIP and HiGHS prove 6742.200024.
    return out | SETS["exact"]


def solve_once(path: Path, solver: str, seconds: float, threads: int) -> dict:
    """Runs in a fresh process. Reading the file is not part of the measured time."""
    from eiyaopt import read_problem, solve, verify

    problem = read_problem(path)
    bound, values, extra = None, {}, {}
    if solver == "scip":
        from pyscipopt import SCIP_EVENTTYPE, Eventhdlr, Model

        with tempfile.TemporaryDirectory() as folder:
            plain = Path(folder) / "model.mps"
            plain.write_bytes(gzip.decompress(path.read_bytes()))
            model = Model()
            model.hideOutput()
            model.readProblem(str(plain))
        model.setParam("limits/time", seconds)
        trace = []

        class Watch(Eventhdlr):
            def eventinit(self):
                model.catchEvent(SCIP_EVENTTYPE.BESTSOLFOUND, self)

            def eventexec(self, event):
                value = model.getSolObjVal(model.getBestSol())
                trace.append({"t": time.perf_counter() - start, "objective": value})

        model.includeEventhdlr(Watch(), "watch", "solution times")
        start = time.perf_counter()
        # The packaged SCIP searches one tree. Its concurrent mode needs another build.
        model.optimize()
        wall = time.perf_counter() - start
        status = {"optimal": "optimal", "infeasible": "infeasible"}.get(model.getStatus())
        if model.getNSols():
            best = model.getBestSol()
            values = {v.name: model.getSolVal(best, v) for v in model.getVars()}
            status = status or "feasible"
        status, bound = status or "limit", model.getDualbound()
        extra = {"trace": trace}
    elif solver == "gurobi":
        import gurobipy as gp

        with tempfile.TemporaryDirectory() as folder:
            plain = Path(folder) / "model.mps"
            plain.write_bytes(gzip.decompress(path.read_bytes()))
            model = gp.read(str(plain))
        model.Params.OutputFlag, model.Params.MIPGap = 0, 0
        model.Params.TimeLimit, model.Params.Threads = seconds, threads
        start = time.perf_counter()
        model.optimize()
        wall = time.perf_counter() - start
        status = {2: "optimal", 3: "infeasible"}.get(model.Status)
        if model.SolCount:
            values = {v.VarName: v.X for v in model.getVars()}
            status = status or "feasible"
        status, bound = status or "limit", model.ObjBound
    else:
        # Load the libraries first, as a running service would have done.
        solve({"sense": "max", "variables": [{"name": "x", "ub": 1}], "objective": {"x": 1}})
        start = time.perf_counter()
        engine = "auto" if solver == "eiyaopt" else "highs"
        r = solve(problem, engine=engine, time_limit=seconds, threads=threads)
        wall = time.perf_counter() - start
        status, values, bound = r.status, r.values, r.bound
        extra = {"engine": r.engine, "credit": r.details.get("credit")}
        extra |= {"improvements": r.details.get("improvements"), "message": r.message}
        extra["trace"] = r.details.get("trace") or []
    row = {"status": status, "wall": round(wall, 3), "bound": bound, "objective": None, **extra}
    if values:
        integral = {v.name for v in problem.variables if v.kind != "continuous"}
        values = {k: round(x) if k in integral else x for k, x in values.items()}
        check = verify(problem, values)
        row |= {"objective": check.objective, "verified": check.valid}
        row["max_violation"] = check.max_violation
    return row


def gap(value, reference):
    if value is None or reference is None or not math.isfinite(value):
        return None
    return abs(value - reference) / max(1.0, abs(reference), abs(value))


def primal_integral(row: dict, reference, seconds: float) -> float:
    """Average gap over the time limit, as MIPfeas defines it. Before a solution it is 2."""

    def distance(value):
        if abs(value) < 1e-6 and abs(reference) < 1e-6:
            return 0.0
        if value * reference < 0:
            return 1.0
        return min(1.0, abs(value - reference) / max(abs(value), abs(reference)))

    area, since, current = 0.0, 0.0, 2.0
    points = [
        (p["t"], p["objective"]) for p in row.get("trace", []) if p["objective"] is not None
    ]
    if row.get("verified") and row["objective"] is not None:
        points.append((row["wall"], row["objective"]))  # solved without progress reports
    for t, value in points:
        t = min(max(t, since), seconds)
        area += current * (t - since)
        since, current = t, distance(value)
    return (area + current * (seconds - since)) / seconds


def score(row: dict, reference, known: bool, seconds: float) -> dict:
    """Judge a run against the published optimum rather than its own claim."""
    out = {"primal_gap": 1.0, "correct": True}
    if reference is not None:
        out["primal_integral"] = round(primal_integral(row, reference, seconds), 6)
    if row.get("verified"):
        out["primal_gap"] = min(1.0, gap(row["objective"], reference) or 0.0)
    if row["status"] == "optimal":
        out["correct"] = bool(row.get("verified")) and out["primal_gap"] <= 1e-6
    elif row["status"] == "infeasible":
        out["correct"] = known and reference is None
        out["primal_gap"] = 0.0
    out["solved"] = row["status"] in ("optimal", "infeasible") and out["correct"]
    return out


def shifted_mean(times: list[float], shift: float = 1.0) -> float:
    return math.exp(sum(math.log(t + shift) for t in times) / len(times)) - shift


def summarize(runs: list[dict], solvers: list[str], limit: float) -> dict:
    out = {}
    for solver in solvers:
        rows = [r for r in runs if r["solver"] == solver]
        if rows:
            out[solver] = {
                "instances": len(rows),
                "solved": sum(r["solved"] for r in rows),
                "with_solution": sum(bool(r.get("verified")) for r in rows),
                "wrong": sum(not r["correct"] for r in rows),
                "shifted_mean_seconds": round(
                    shifted_mean([min(r["wall"], limit) if r["solved"] else limit for r in rows]),
                    3,
                ),
                "mean_primal_gap": round(sum(r["primal_gap"] for r in rows) / len(rows), 5),
                "primal_integral": round(
                    shifted_mean(
                        [r["primal_integral"] for r in rows if "primal_integral" in r], 0.001
                    ),
                    5,
                ),
            }
    return out


def version(name):
    if name == "eiyaopt":  # the code that runs, whatever is installed
        import eiyaopt

        return eiyaopt.__version__
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", choices=("development", "holdout", "small"), default="holdout")
    parser.add_argument("--solvers", default="eiyaopt,highs,scip")
    parser.add_argument("--time-limit", type=float, default=20)
    parser.add_argument("--threads", type=int, default=min(8, os.cpu_count() or 1))
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--one", nargs=2, metavar=("NAME", "SOLVER"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.one:
        name, solver = args.one
        row = solve_once(fetch(name, args.data), solver, args.time_limit, args.threads)
        print("RESULT " + json.dumps(row))
        return 0
    known = references(args.data)
    solvers = args.solvers.split(",")
    report = {
        "set": args.set, "time_limit": args.time_limit, "threads": args.threads,
        "machine": {"system": platform.platform(), "processor": platform.processor(),
                    "cores": os.cpu_count()},
        "versions": {k: version(k) for k in ("eiyaopt", "highspy", "ortools", "pyscipopt")},
        "runs": [],
    }  # fmt: skip
    if args.out.exists():
        saved = json.loads(args.out.read_text(encoding="utf8"))
        if any(saved[k] != report[k] for k in ("set", "time_limit", "threads", "versions")):
            parser.error("The report belongs to other settings. Choose another --out.")
        report = saved
    done = {(r["instance"], r["solver"]) for r in report["runs"]}
    for name in SETS[args.set]:
        path = fetch(name, args.data)
        for solver in solvers:
            if (name, solver) in done:
                continue
            command = [sys.executable, __file__, "--data", args.data, "--out", args.out]
            command += ["--time-limit", str(args.time_limit), "--threads", str(args.threads)]
            try:
                run = subprocess.run(
                    [*command, "--one", name, solver], capture_output=True, text=True,
                    timeout=3 * args.time_limit + 60, check=False,
                )  # fmt: skip
                lines = [x for x in run.stdout.splitlines() if x.startswith("RESULT ")]
                row = json.loads(lines[-1][7:]) if lines else None
                error = run.stderr[-300:]
            except subprocess.TimeoutExpired:
                row, error = None, "killed"
            row = row or {"status": "error", "wall": args.time_limit, "message": error}
            row |= score(row, known.get(name), name in known, args.time_limit)
            row.pop("trace", None)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            row = {"instance": name, "solver": solver, "reference": known.get(name), **row}
            report["runs"].append(row | {"sha256": digest})
            report["summary"] = summarize(report["runs"], solvers, args.time_limit)
            args.out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf8")
            print(f"{name:20}{solver:9}{row['status']:11}{row['wall']:8.2f}s"
                  f"  gap {100 * row['primal_gap']:.3f}%  PI {row.get('primal_integral', 0):.4f}"
                  f"  {'' if row['correct'] else 'WRONG'}",
                  flush=True)  # fmt: skip
    print(json.dumps(report["summary"], indent=1))
    return int(any(not r["correct"] for r in report["runs"] if r["solver"] == "eiyaopt"))


if __name__ == "__main__":
    raise SystemExit(main())
