"""Local imports. Never accept a file path from the HTTP API."""

from __future__ import annotations

import gzip
import math
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from .engines.solvers.highs import new_solver
from .schema import Problem, loads
from .text import parse


def read_problem(file: str | Path) -> Problem:
    path = Path(file)
    suffix = path.suffix.lower()
    if not path.exists():
        raise FileNotFoundError(f"There is no file {path}")
    if suffix == ".json":
        return Problem.model_validate(loads(path.read_bytes()))
    if suffix in (".eiya", ".txt"):
        return parse(path.read_text(encoding="utf-8-sig"))
    if suffix == ".nl":
        from .ampl import load

        return load(path)
    if suffix == ".xlsx":
        from .workbook import read

        return read(path.read_bytes())
    if suffix == ".gz" and Path(path.stem).suffix.lower() in (".mps", ".lp"):
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / path.stem
            with gzip.open(path, "rb") as src, output.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            return read_problem(output)
    if suffix not in (".lp", ".mps"):
        raise ValueError(
            "Supported files: .eiya, .xlsx, .json, .lp, .mps, .nl, .lp.gz and .mps.gz"
        )
    import highspy as h

    s = new_solver()
    if s.readModel(str(path)) != h.HighsStatus.kOk:
        raise ValueError(
            "The file could not be read without errors or warnings. Check its format"
        )
    if s.getHessianNumNz() or s.getNumLinearObjectives() > 1:
        raise ValueError("The model needs a single linear objective")
    s.ensureRowwise()
    lp = s.getLp()
    matrix = lp.a_matrix_
    names = lp.col_names_ or [f"x{i}" for i in range(lp.num_col_)]
    variables = []
    flags = lp.integrality_
    for i, k in enumerate(names):
        lo, hi = float(lp.col_lower_[i]), float(lp.col_upper_[i])
        kind = "continuous"
        if flags and flags[i] != h.HighsVarType.kContinuous:
            if flags[i] != h.HighsVarType.kInteger:
                raise ValueError(f"{k}: this variable type is not supported")
            kind = "binary" if (lo, hi) == (0, 1) else "integer"
        variables.append(
            {
                "name": k,
                "kind": kind,
                "lb": None if lo == -math.inf else lo,
                "ub": None if hi == math.inf else hi,
            }
        )
    rows = []
    row_names = lp.row_names_ or [f"r{i}" for i in range(lp.num_row_)]
    # Pull array-valued properties once: highspy can return copies.
    starts, indices, vals = matrix.start_, matrix.index_, matrix.value_
    lower, upper = lp.row_lower_, lp.row_upper_
    for i, k in enumerate(row_names):
        terms = {names[indices[j]]: float(vals[j]) for j in range(starts[i], starts[i + 1])}
        lo, hi = float(lower[i]), float(upper[i])
        if lo == hi:
            rows.append({"name": k, "terms": terms, "op": "==", "rhs": hi})
        else:
            if lo != -math.inf:
                rows.append(
                    {
                        "name": k if hi == math.inf else k + "#lb",
                        "terms": terms,
                        "op": ">=",
                        "rhs": lo,
                    }
                )
            if hi != math.inf:
                rows.append({"name": k, "terms": terms, "op": "<=", "rhs": hi})
    return Problem.model_validate(
        {
            "name": lp.model_name_ or path.stem,
            "variables": variables,
            "objective": {k: float(c) for k, c in zip(names, lp.col_cost_, strict=True) if c},
            "offset": lp.offset_,
            "constraints": rows,
            "sense": "max" if lp.sense_ == h.ObjSense.kMaximize else "min",
        }
    )


def from_pulp(model) -> Problem:
    """Convert a PuLP linear problem without requiring a PuLP solver."""
    data = model.toDict()
    if data["sos1"] or data["sos2"]:
        raise ValueError("SOS constraints are not supported")

    def terms(r):
        pairs = r["coefficients"]
        result = {v["name"]: v["value"] for v in pairs}
        if len(pairs) != len(result):
            raise ValueError("The PuLP model has duplicate variable names")
        return result

    variables = []
    for v in data["variables"]:
        lo, hi = v["lowBound"], v["upBound"]
        kind = {"Continuous": "continuous", "Integer": "integer", "Binary": "binary"}[v["cat"]]
        if kind == "integer" and (lo, hi) == (0, 1):
            kind = "binary"
        variables.append({"name": v["name"], "kind": kind, "lb": lo, "ub": hi})
    return Problem.model_validate(
        {
            "name": data["parameters"]["name"] or "PuLP",
            "sense": {-1: "max", 1: "min"}[data["parameters"]["sense"]],
            "objective": terms(data["objective"] or {"coefficients": []}),
            "offset": model.objective.constant if model.objective is not None else 0,
            "variables": variables,
            "constraints": [
                {
                    "name": r["name"] or f"r{i}",
                    "terms": terms(r),
                    "op": {-1: "<=", 0: "==", 1: ">="}[r["sense"]],
                    "rhs": -r["constant"],
                }
                for i, r in enumerate(data["constraints"])
            ],
        }
    )
