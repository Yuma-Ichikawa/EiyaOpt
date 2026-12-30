"""Use EiyaOpt inside existing PuLP 4 programs: problem.solve(EiyaOptSolver())."""

from __future__ import annotations

import pulp
from pulp.apis.core import clocks
from pulp.constants import LpSolveStatus

from .io import from_pulp
from .schema import Problem
from .solver import solve

_STATUS = {
    "optimal": LpSolveStatus.Optimal,
    "infeasible": LpSolveStatus.Infeasible,
    "unbounded": LpSolveStatus.Unbounded,
    "infeasible_or_unbounded": LpSolveStatus.Undefined,
    "feasible": LpSolveStatus.TimeLimit,
    "limit": LpSolveStatus.TimeLimit,
}


class EiyaOptSolver(pulp.LpSolver):
    """Solve a PuLP problem in process and write the values back to its variables."""

    name = "EiyaOpt"

    def __init__(self, mip=True, msg=False, timeLimit=None, **options):
        super().__init__(mip=mip, msg=msg, timeLimit=timeLimit, **options)
        self.result = None

    def available(self) -> bool:
        return True

    def actualSolve(self, lp, **_):
        start = clocks()
        problem = from_pulp(lp)
        if not self.mip:
            data = problem.model_dump()
            for v in data["variables"]:
                v["kind"] = "continuous"
            problem = Problem.model_validate(data)
        gap = self.optionsDict.get("gapRel") or 0
        r = solve(
            problem,
            time_limit=self.timeLimit or 86400,
            relative_gap=gap,
            threads=self.optionsDict.get("threads") or 0,
        )
        self.result = r
        if self.msg:
            print(f"EiyaOpt  {r.status}  {r.objective}  {r.elapsed:.3f} s")
        for v in lp.variables():
            if v.name in r.values:
                v.varValue = r.values[v.name]
        prices = r.details.get("shadow_prices")
        if prices:
            for constraint in lp.constraints():
                constraint.pi = prices.get(constraint.name)
        status = _STATUS.get(r.status, LpSolveStatus.Undefined)
        if r.status == "feasible" and gap and r.gap is not None and r.gap <= gap:
            status = LpSolveStatus.GapLimit
        return self.buildStats(lp, status, bool(r.values), start=start, best_bound=r.bound)
