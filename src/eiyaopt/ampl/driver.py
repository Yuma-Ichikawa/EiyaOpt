"""The calling convention of AMPL: solve stub.nl and leave the answer in stub.sol."""

from __future__ import annotations

import os
from pathlib import Path

from ..schema import Problem, Result
from ..solver import solve
from .reader import load

_CODES = {"optimal": 0, "feasible": 100, "infeasible": 200, "unbounded": 300, "limit": 400}


def solution(p: Problem, r: Result, rows: int) -> str:
    """The sol format: a message, the values and a code for the outcome."""
    values = [repr(float(r.values[v.name])) for v in p.decisions] if r.values else []
    found = "" if r.objective is None else f"; objective {r.objective:.15g}"
    return "\n".join([
        f"EiyaOpt: {r.message or r.status}{found}", "", "Options", "3", "1", "1", "0",
        str(rows), "0", str(len(p.decisions)), str(len(values)), *values,
        f"objno 0 {_CODES.get(r.status, 500)}", "",
    ])  # fmt: skip


def run(arguments: list[str]) -> int:
    """Solve stub.nl and write stub.sol. Options look like time_limit=60."""
    stub, *rest = [a for a in arguments if a != "-AMPL"]
    path = Path(stub if stub.endswith(".nl") else stub + ".nl")
    options: dict[str, float | int | str] = {}
    kinds = {
        "time_limit": float,
        "relative_gap": float,
        "threads": int,
        "seed": int,
        "engine": str,
    }
    for item in [*os.environ.get("eiyaopt_options", "").split(), *rest]:
        key, _, value = item.partition("=")
        if key not in kinds or not value:
            raise ValueError(f"Unknown option {item}. Choose from {', '.join(kinds)}")
        options[key] = kinds[key](value)
    p = load(path)
    r = solve(p, **options)
    rows = int(path.read_bytes().split(b"\n", 2)[1].split()[1])
    path.with_suffix(".sol").write_text(solution(p, r, rows), encoding="utf8")
    print(f"EiyaOpt: {r.message or r.status}" + (f", {r.objective:.10g}" if r.values else ""))
    return 0
