"""Run small MIPLIB 2017 benchmark matrices and verify the returned solutions."""

import argparse
import hashlib
import json
import math
import platform
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import highspy

from eiyaopt import __version__, read_problem, solve

CASES = ["markshare_4_0", "markshare2", "gen-ip054", "enlight_hard", "timtab1"]


HOLDOUT = ["pk1", "gen-ip002", "sp150x300d", "neos-3046615-murg", "neos859080"]


def check_solution(checker, path, result):
    with TemporaryDirectory() as temp:
        sol = Path(temp) / "solution.sol"
        sol.write_text(
            f"=obj= {result.objective}\n"
            + "".join(f"{k} {v}\n" for k, v in result.values.items())
        )
        proc = subprocess.run(
            [str(checker.resolve()), str(path), str(sol), "1e-6", "1e-6"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        log = [
            line
            for line in proc.stdout.splitlines()
            if line.startswith(("Check SOL:", "Maximum violations:"))
        ]
        ok = "Check SOL: Integrality 1 Constraints 1 Objective 1" in log and proc.returncode == 0
        return {"valid": ok, "summary": log, "returncode": proc.returncode}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("data", "checker", "solu", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--time-limit", type=float, default=10)
    parser.add_argument("--holdout", action="store_true")
    args = parser.parse_args()
    refs = {}
    for line in args.solu.read_text().splitlines():
        row = line.split()
        if len(row) >= 3 and row[0] == "=opt=":
            refs[row[1]] = float(row[2])
        if len(row) >= 2 and row[0] == "=inf=":
            refs[row[1]] = None
    report = {
        "eiyaopt": __version__,
        "highs": highspy.Highs().version(),
        "python": platform.python_version(),
        "reference": args.solu.name,
        "time_limit": args.time_limit,
        "seed": 0,
        "threads": 1,
        "relative_gap": 0,
        "tolerance": 1e-6,
        "cases": [],
    }
    failed = False
    for name in HOLDOUT if args.holdout else CASES:
        path = args.data / (name + ".mps.gz")
        case = {"name": name, "reference": refs[name]}
        try:
            case["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            model = read_problem(path)
            r = solve(model, time_limit=args.time_limit)
            case.update(r.model_dump(exclude={"values"}))
            if r.values:
                case["checker"] = check_solution(args.checker, path, r)
                case["matches_reference"] = refs[name] is not None and math.isclose(
                    r.objective, refs[name], rel_tol=1e-8, abs_tol=1e-6
                )
                failed |= not case["checker"]["valid"] or (
                    r.status == "optimal" and not case["matches_reference"]
                )
            if refs[name] is None:
                case["matches_reference"] = r.status == "infeasible"
                failed |= r.status not in ("infeasible", "limit")
            elif r.status not in ("optimal", "feasible", "limit"):
                failed = True
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            case.update(status="error", error=str(exc)[:300])
            failed = True
        print(name, case, flush=True)
        report["cases"].append(case)
    args.out.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
