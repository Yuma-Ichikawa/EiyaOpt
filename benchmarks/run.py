"""Paired wall-clock comparisons on the same EiyaOpt model. See README.md."""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import math
import os
import platform
import random
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from importlib import import_module, metadata
from pathlib import Path
from statistics import median
from types import SimpleNamespace

from eiyaopt import Problem, __version__, read_problem, solve, verify
from eiyaopt.engines.structures.knapsack import HAS_NATIVE

FAMILIES = ("uncorrelated", "correlated", "subset_sum", "assignment", "interval", "milp", "lp")
FORMATS = (".mps", ".lp", ".mps.gz", ".lp.gz", ".json")
ABS_TOL, REL_TOL = 1e-6, 1e-8


def example(family: str, seed: int) -> Problem:
    """Generate one deterministic, bounded, feasible instance."""
    rng = random.Random(seed)
    variables, rows, objective = [], [], {}

    def add(name, coefficient, kind="binary", upper=1):
        variables.append({"name": name, "kind": kind, "lb": 0, "ub": upper})
        objective[name] = coefficient

    def row(name, terms, op, rhs):
        rows.append({"name": name, "terms": terms, "op": op, "rhs": rhs})

    if family in ("uncorrelated", "correlated", "subset_sum"):
        weights = {f"x{i}": rng.randint(1, 100) for i in range(128)}
        for key, weight in weights.items():
            profit = weight + 10 if family == "correlated" else weight
            add(key, rng.randint(1, 100) if family == "uncorrelated" else profit)
        row("capacity", weights, "<=", sum(weights.values()) // 2)
    elif family == "assignment":
        size = 28
        for i in range(size):
            for j in range(size):
                add(f"x{i}_{j}", rng.randint(1, 1000))
        for i in range(size):
            row(f"worker{i}", {f"x{i}_{j}": 1 for j in range(size)}, "==", 1)
            row(f"task{i}", {f"x{j}_{i}": 1 for j in range(size)}, "==", 1)
    elif family == "interval":
        slots = [{} for _ in range(80)]
        for i in range(240):
            add(f"x{i}", rng.randint(1, 100))
            start = rng.randrange(len(slots))
            for slot in slots[start : start + rng.randint(1, 12)]:
                slot[f"x{i}"] = 1
        for i, terms in enumerate(slots):
            if terms:
                row(f"time{i}", terms, "<=", 1)
    elif family in ("milp", "lp"):
        # Identical coefficients in both controls. Only integrality changes.
        for i in range(24):
            kind = ("binary", "integer", "continuous")[i % 3]
            add(
                f"x{i}",
                rng.randint(1, 80),
                kind if family == "milp" else "continuous",
                [1, 3, 2.5][i % 3],
            )
        for i in range(12):
            costs = {key: rng.randint(1, 40) for key in objective}
            total = sum(costs[v["name"]] * v["ub"] for v in variables)
            row(f"resource{i}", costs, "<=", math.floor(total * rng.uniform(0.3, 0.65)))
    else:
        raise ValueError(f"Unknown family {family}")
    return Problem.model_validate(
        {
            "name": f"{family}_{seed}",
            "sense": "min" if family == "assignment" else "max",
            "variables": variables,
            "constraints": rows,
            "objective": objective,
            "offset": -2.5 if family in ("milp", "lp") else 0,
        }
    )


def gurobi_solve(problem, gp, env, seed, deadline):
    """Translate the normalized model directly. Never read a second input file."""
    grb = gp.GRB
    kinds = {"binary": grb.BINARY, "integer": grb.INTEGER, "continuous": grb.CONTINUOUS}
    ops = {"<=": grb.LESS_EQUAL, ">=": grb.GREATER_EQUAL, "==": grb.EQUAL}
    with gp.Model(env=env) as model:
        model.Params.Threads = 1
        model.Params.Seed = seed
        model.Params.IntFeasTol = 1e-7
        model.Params.FeasibilityTol = 1e-7
        model.Params.MIPGap = 0.0
        model.Params.MIPGapAbs = 0.0
        variables = {
            v.name: model.addVar(
                lb=-grb.INFINITY if v.lb is None else v.lb,
                ub=grb.INFINITY if v.ub is None else v.ub,
                vtype=kinds[v.kind],
            )
            for v in problem.variables
        }

        def expr(terms):
            return gp.LinExpr(list(terms.values()), [variables[key] for key in terms])

        sense = grb.MINIMIZE if problem.sense == "min" else grb.MAXIMIZE
        model.setObjective(expr(problem.objective) + problem.offset, sense)
        for row in problem.constraints:
            model.addLConstr(expr(row.terms), ops[row.op], row.rhs)
        model.update()
        # Model construction consumes the same wall-clock budget as on the HiGHS path.
        remaining = deadline - time.perf_counter()
        if remaining <= 0:
            return SimpleNamespace(
                engine="gurobi",
                status="limit",
                values={},
                objective=None,
                bound=None,
                gap=None,
                elapsed=0.0,
                message="Time budget spent building the model",
            )
        model.Params.TimeLimit = remaining
        model.optimize()
        has_solution = model.SolCount > 0
        status = {
            grb.OPTIMAL: "optimal",
            grb.INFEASIBLE: "infeasible",
            grb.UNBOUNDED: "unbounded",
            grb.INF_OR_UNBD: "infeasible_or_unbounded",
            grb.TIME_LIMIT: "feasible" if has_solution else "limit",
        }.get(model.Status, "error")
        values = {}
        if has_solution and status in {"optimal", "feasible"}:
            values = model.getAttr("X", variables)
        return SimpleNamespace(
            engine="gurobi",
            status=status,
            message=f"GRB status {model.Status}",
            objective=model.ObjVal if values else None,
            values=values,
            bound=model.ObjBound
            if model.IsMIP
            else (model.ObjVal if status == "optimal" else None),
            gap=model.MIPGap if model.IsMIP and values else None,
            elapsed=model.Runtime,
            details={"solver_seconds": model.Runtime},
        )


def close(a, b):
    return math.isclose(a, b, abs_tol=ABS_TOL, rel_tol=REL_TOL)


def finite(value):
    return value if value is not None and math.isfinite(value) else None


def run_once(problem, engine, seed, limit, gurobi):
    """Time translation, solve and extraction. Audit the returned point afterwards."""
    record = {"requested": engine, "seed": seed, "status": "error", "verified": None}
    start = time.perf_counter()
    try:
        if engine == "gurobi":
            result = gurobi_solve(problem, *gurobi, seed, start + limit)
        else:
            result = solve(problem, engine=engine, seed=seed, relative_gap=0, time_limit=limit)
        record.update(
            wall_s=time.perf_counter() - start,
            engine=result.engine,
            status=result.status,
            objective=finite(result.objective),
            bound=finite(result.bound),
            gap=finite(result.gap),
            reported_s=finite(result.elapsed),
        )
        details = getattr(result, "details", {})
        record["method"] = details.get("method")
        record["solver_s"] = finite(details.get("solver_seconds"))
        if result.status != "optimal":
            record["message"] = str(result.message)[:500]
        if result.status in {"optimal", "feasible"} or result.values:
            audit = verify(problem, result.values)
            record["max_violation"] = audit.max_violation
            record["recomputed_objective"] = finite(audit.objective)
            record["verified"] = (
                audit.valid
                and finite(audit.objective) is not None
                and record["objective"] is not None
                and close(audit.objective, result.objective)
            )
            if not record["verified"]:
                record.update(status="invalid", message="Primal or objective check failed")
    except Exception as exc:  # noqa: BLE001 - preserve all failed trials, including native errors
        record.setdefault("wall_s", time.perf_counter() - start)
        record.update(status="error", message=f"{type(exc).__name__}: {exc}"[:500])
    return record


def conflicts(records, sense):
    """Detect contradictions across both engines and repetitions."""
    statuses = {r["status"] for r in records}
    points = [r["objective"] for r in records if r["verified"]]
    optima = [r["objective"] for r in records if r["status"] == "optimal"]
    if points and "infeasible" in statuses:
        return "Infeasible despite a verified point"
    if "unbounded" in statuses and "infeasible" in statuses:
        return "Conflicting terminal statuses"
    if optima:
        if statuses & {"unbounded", "infeasible_or_unbounded"}:
            return "An optimum contradicts another terminal status"
        best = (min if sense == "min" else max)(points)
        if any(not close(value, best) for value in optima):
            return "Incompatible objective values"
    return None


def benchmark(case, problem, engines, args, gurobi, index):
    encoded = json.dumps(
        problem.model_dump(mode="json"), sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")
    case.update(
        sha256=hashlib.sha256(encoded).hexdigest(),
        sense=problem.sense,
        n_variables=len(problem.variables),
        n_constraints=len(problem.constraints),
    )
    records = case["runs"]
    for repeat in range(args.repeats):
        offset = (index + repeat) % len(engines)
        for engine in engines[offset:] + engines[:offset]:
            result = run_once(problem, engine, args.seed + repeat, args.time_limit, gurobi)
            records.append(dict(repeat=repeat, **result))
    case["conflict"] = conflicts(records, problem.sense)
    for engine in engines:
        runs = [r for r in records if r["requested"] == engine]
        if not case["conflict"] and all(r["status"] == "optimal" for r in runs):
            case["median_s"][engine] = median(r["wall_s"] for r in runs)


def summarize(cases, engines):
    """All attempts count. Compare times only on paired, verified optima."""
    summary = {}
    for group in [*dict.fromkeys(case["group"] for case in cases), "ALL"]:
        subset = [case for case in cases if group == "ALL" or case["group"] == group]
        rows = {}
        for engine in engines:
            counts = Counter(
                r["status"] for c in subset for r in c["runs"] if r["requested"] == engine
            )
            times = [c["median_s"][engine] for c in subset if engine in c["median_s"]]
            paired = [c["median_s"] for c in subset if {engine, "auto"} <= c["median_s"].keys()]
            ratios = [pair[engine] / pair["auto"] for pair in paired if pair["auto"] > 0]
            rows[engine] = {
                "cases": len(subset),
                "optimal": len(times),
                "statuses": dict(counts),
                "median_s": median(times) if times else None,
                "paired": len(ratios),
                "median_ratio_to_auto": median(ratios) if ratios else None,
            }
        summary[group] = rows
    return summary


def show(report):
    print("group          engine    optimal   median ms   pairs  time/auto  runs")
    for group, rows in report["summary"].items():
        for engine, row in rows.items():
            mid, ratio = row["median_s"], row["median_ratio_to_auto"]
            ms = f"{1000 * mid:.3f}" if mid is not None else "-"
            relative = f"{ratio:.2f}x" if ratio is not None and engine != "auto" else "-"
            statuses = " ".join(f"{k}={v}" for k, v in row["statuses"].items())
            opt = f"{row['optimal']}/{row['cases']}"
            print(
                f"{group:14} {engine:8} {opt:>8} {ms:>11} {row['paired']:7} "
                f"{relative:>10}  {statuses}"
            )
    for case in report["cases"]:
        if case.get("error") or case.get("conflict"):
            print(case["name"], case.get("error") or case["conflict"], file=sys.stderr)
    print("Ratios > 1 favor auto on paired cases. See JSON for failures and raw timings.")


def version(package):
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("benchmarks/results.json"))
    parser.add_argument("--instances", type=int, default=2, help="synthetic cases per family")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261231)
    parser.add_argument("--time-limit", type=float, default=1.0, help="seconds per solve")
    parser.add_argument("--glob", action="append", default=[], help="replace synthetic suite")
    parser.add_argument("--gurobi", action="store_true", help="opt in with an authorized license")
    args = parser.parse_args(argv)
    if min(args.repeats, args.instances) < 1 or not 0 < args.time_limit <= 86400:
        parser.error("Expected positive repeats, instances, and time limit in (0, 86400].")
    if not 0 <= args.seed <= 2_000_000_000 - max(args.repeats, args.instances):
        parser.error("Invalid seed range.")
    paths = set()
    for pattern in args.glob:
        found = {
            Path(s).resolve() for s in glob.glob(pattern, recursive=True) if Path(s).is_file()
        }
        if not found or any(not p.name.lower().endswith(FORMATS) for p in found):
            parser.error(f"Expected a supported model file matching {pattern!r} ({FORMATS}).")
        paths.update(found)
    if args.out.resolve() in paths:
        parser.error("The output file must not be an input file.")
    # Exclude lazy imports for all engines, even with a subsecond time limit.
    for package in ("highspy", "scipy.optimize"):
        import_module(package)
    engines = ["auto", "highs"]
    gurobi = None
    if args.gurobi:
        try:
            import gurobipy as gp
        except ImportError as exc:
            parser.error(f"Missing optional gurobipy dependency: {exc}")
        try:
            env = gp.Env(empty=True)
            env.setParam("OutputFlag", 0)
            env.start()
            gurobi = gp, env
            engines.append("gurobi")
        except gp.GurobiError as exc:
            parser.error(f"Cannot start requested Gurobi environment: {exc}")
    jobs = [("local", path) for path in sorted(paths)] or [
        (family, args.seed + i) for i in range(args.instances) for family in FAMILIES
    ]
    cases = []
    report = {
        "schema": 1,
        "benchmark_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "started_utc": datetime.now(UTC).isoformat(),
        "engines": engines,
        "versions": {
            "python": platform.python_version(),
            "eiyaopt": __version__,
            "native_knapsack": HAS_NATIVE,
            "highspy": version("highspy"),
            "scipy": version("scipy"),
            "numpy": version("numpy"),
            "pydantic": version("pydantic"),
            "gurobi": gp.gurobi.version() if gurobi else None,
        },
        "system": {
            "os": platform.system(),
            "release": platform.release(),
            "arch": platform.machine(),
            "processor": platform.processor(),
            "logical_cpus": os.cpu_count(),
        },
        "settings": {
            "seed": args.seed,
            "repeats": args.repeats,
            "threads": 1,
            "time_limit": args.time_limit,
            "instances_per_family": None if paths else args.instances,
            "objective_abs_tol": ABS_TOL,
            "objective_rel_tol": REL_TOL,
            "relative_gap": 0,
        },
        "cases": cases,
    }
    try:
        for i, (group, source) in enumerate(jobs):
            local = isinstance(source, Path)
            name = source.name if local else f"{group}_{source}"
            case = {"group": group, "name": name, "runs": [], "median_s": {}}
            cases.append(case)
            try:
                if local:
                    with source.open("rb") as stream:
                        case["file_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
                    problem = read_problem(source)
                else:
                    problem = example(group, source)
                benchmark(case, problem, engines, args, gurobi, i)
            except Exception as exc:  # noqa: BLE001 - retain unreadable cases in the denominator
                case["error"] = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        if gurobi:
            env.dispose()
    report["summary"] = summarize(cases, engines)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )
    show(report)
    print(f"Report saved to {args.out}")
    return int(
        any(
            c.get("error")
            or c.get("conflict")
            or any(r["status"] in ("invalid", "error") for r in c["runs"])
            for c in cases
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
