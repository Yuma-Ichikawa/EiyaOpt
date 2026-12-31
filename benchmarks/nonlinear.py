"""Nonlinear and nonconvex problems of MINLPLib, solved by EiyaOpt and SCIP.

    python benchmarks/nonlinear.py --set holdout --time 10 --out nonlinear.json
    python benchmarks/nonlinear.py --show nonlinear.json

The instances (CC BY 4.0, https://www.minlplib.org) are downloaded once. A proof counts only if
the value agrees with the best known one. SCIP is optional: pip install "eiyaopt[scip]".
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import urllib.request
from pathlib import Path
from time import perf_counter

HERE = Path(__file__).parent
CACHE = HERE / ".cache" / "minlplib"


def fetch(name: str) -> Path:
    path = CACHE / f"{name}.nl"
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(f"https://www.minlplib.org/nl/{name}.nl", timeout=60) as r:
            path.write_bytes(r.read())
    return path


def eiyaopt(path: Path, seconds: float, threads: int):
    from eiyaopt import read_problem, solve

    p = read_problem(path)
    start = perf_counter()
    r = solve(p, time_limit=seconds, threads=threads)
    return r.status == "optimal", r.objective, perf_counter() - start


def scip(path: Path, seconds: float, threads: int):
    import pyscipopt

    m = pyscipopt.Model()
    m.hideOutput()
    m.setParam("limits/time", seconds)
    m.setParam("limits/gap", 1e-6)
    m.readProblem(str(path))
    start = perf_counter()
    m.optimize()
    value = m.getObjVal() if m.getNSols() else None
    return m.getStatus() in ("optimal", "gaplimit"), value, perf_counter() - start


SOLVERS = {"eiyaopt": eiyaopt, "scip": scip}


def one(job):
    solver, name, sense, best, seconds, threads = job
    row = {"solver": solver, "name": name, "best": best}
    try:
        proven, value, elapsed = SOLVERS[solver](fetch(name), seconds, threads)
    except Exception as exc:  # noqa: BLE001 (a crash is a result, too)
        return row | {"outcome": "error", "said": str(exc)[:100], "time": seconds}
    outcome = "nothing"
    if value is not None:
        worse = (value - best) * (1 if sense == "min" else -1)
        close = abs(worse) <= 1e-5 * max(1.0, abs(best))
        outcome = (
            "proven" if proven and close else "wrong" if proven else "best" if close else "found"
        )
    return row | {"outcome": outcome, "value": value, "time": round(elapsed, 3)}


def show(rows, seconds: float):
    print(
        "| | Proven optimal | Best known value found | Total time |\n| --- | ---: | ---: | ---: |"
    )
    names = {"eiyaopt": "EiyaOpt", "scip": "SCIP"}
    for solver in dict.fromkeys(r["solver"] for r in rows):
        mine = [r for r in rows if r["solver"] == solver]
        count = {k: sum(r["outcome"] == k for r in mine) for k in ("proven", "best", "wrong")}
        time = sum(r["time"] if r["outcome"] == "proven" else seconds for r in mine)
        print(f"| {names[solver]} | {count['proven']} of {len(mine)} | "
              f"{count['proven'] + count['best']} of {len(mine)} | {time:.0f} s |"
              + (f" {count['wrong']} wrong" if count["wrong"] else ""))  # fmt: skip


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", choices=["development", "holdout"], default="development")
    parser.add_argument("--time", type=float, default=10)
    parser.add_argument("--threads", type=int, default=1, help="for EiyaOpt. SCIP uses one")
    parser.add_argument("--jobs", type=int, default=4, help="problems solved at the same time")
    parser.add_argument("--solvers", default="eiyaopt,scip")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--show", type=Path)
    args = parser.parse_args()
    if args.show:
        saved = json.loads(args.show.read_text())
        return show(saved["rows"], saved["time"])
    chosen = json.loads((HERE / "nonlinear.json").read_text())[args.set]
    for name in chosen:
        fetch(name)
    rows = []
    with multiprocessing.get_context("spawn").Pool(args.jobs, maxtasksperchild=8) as pool:
        for solver in args.solvers.split(","):
            jobs = [(solver, k, *about, args.time, args.threads) for k, about in chosen.items()]
            rows += pool.map(one, jobs, chunksize=1)
    if args.out:
        about = {"set": args.set, "time": args.time, "threads": args.threads, "rows": rows}
        args.out.write_text(json.dumps(about, indent=1) + "\n")
    show(rows, args.time)
    return None


if __name__ == "__main__":
    main()
