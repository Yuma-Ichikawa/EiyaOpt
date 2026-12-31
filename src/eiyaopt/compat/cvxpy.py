"""EiyaOpt as a solver for CVXPY:

    import cvxpy as cp
    from eiyaopt.compat.cvxpy import EIYAOPT

    problem.solve(solver=EIYAOPT(), time_limit=30)

CVXPY turns the problem into linear limits first, so linear and mixed-integer problems work.
"""

from __future__ import annotations

import numpy as np
from cvxpy import settings as names
from cvxpy.constraints import NonNeg, Zero
from cvxpy.reductions.solution import Solution, failure_solution
from cvxpy.reductions.solvers.conic_solvers.conic_solver import ConicSolver

from .scipy import milp

_STATUS = {
    0: names.OPTIMAL, 2: names.INFEASIBLE, 3: names.UNBOUNDED, 4: names.INFEASIBLE_OR_UNBOUNDED,
}  # fmt: skip


class EIYAOPT(ConicSolver):
    MIP_CAPABLE = True
    SUPPORTED_CONSTRAINTS = [Zero, NonNeg]  # noqa: RUF012
    MI_SUPPORTED_CONSTRAINTS = SUPPORTED_CONSTRAINTS

    def name(self) -> str:
        return "EIYAOPT"

    def import_solver(self) -> None:
        """Nothing to import: EiyaOpt is this package."""

    def cite(self, data) -> str:
        from ..citations import cite

        return cite()

    def apply(self, problem):
        data, inverse = super().apply(problem)
        x = data[names.PARAM_PROB].x
        data[names.BOOL_IDX] = [int(i[0]) for i in x.boolean_idx]
        data[names.INT_IDX] = [int(i[0]) for i in x.integer_idx]
        return data, inverse

    def solve_via_data(self, data, warm_start, verbose, solver_opts, solver_cache=None):
        a, b, dims = data[names.A], data[names.B], data[names.DIMS]
        whole = np.zeros(len(data[names.C]))
        whole[data[names.BOOL_IDX]] = whole[data[names.INT_IDX]] = 1
        low = np.full(len(whole), -np.inf)
        high = np.full(len(whole), np.inf)
        low[data[names.BOOL_IDX]], high[data[names.BOOL_IDX]] = 0, 1
        # Rows are A x + s = b, with s = 0 for equations and s >= 0 for the others.
        lower = np.concatenate([b[: dims.zero], np.full(len(b) - dims.zero, -np.inf)])
        rows = [(a, lower, b)] if len(b) else None
        return milp(
            data[names.C], integrality=whole, bounds=(low, high), constraints=rows, **solver_opts
        )

    def invert(self, solution, inverse_data):
        attributes = {names.SOLVE_TIME: solution.result.elapsed}
        if solution.x is None:
            status = _STATUS.get(solution.status, names.SOLVER_ERROR)
            return failure_solution(status, attributes)
        status = names.OPTIMAL if solution.success else names.USER_LIMIT
        value = solution.fun + inverse_data[names.OFFSET]
        return Solution(status, value, {inverse_data[self.VAR_ID]: solution.x}, {}, attributes)
