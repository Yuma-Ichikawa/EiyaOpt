"""NVIDIA cuOpt as an optional member: GPU linear programming and MILP heuristics.

Needs Linux, an NVIDIA GPU and `pip install cuopt-cu12` (or -cu13). cuOpt exchanges incumbents
with the other members through its solution callbacks. Everything it returns is checked against
the original model like any other solution.
"""

from __future__ import annotations

import importlib.util
import math
import threading
from functools import cache
from time import perf_counter

import numpy as np

from ...matrix import Matrix
from ...schema import Options, Problem, Result

_BUSY = threading.Lock()


@cache
def available() -> bool:
    if importlib.util.find_spec("cuopt") is None:
        return False
    try:
        from cuopt import linear_programming  # noqa: F401
    except Exception:  # noqa: BLE001 - a missing driver raises many different errors
        return False
    return True


def _model(m: Matrix):
    from cuopt import linear_programming as lp

    data = lp.DataModel()
    a = m.a.tocsr()
    data.set_csr_constraint_matrix(
        a.data.astype(np.float64), a.indices.astype(np.int32), a.indptr.astype(np.int32)
    )
    data.set_constraint_lower_bounds(m.lower.astype(np.float64))
    data.set_constraint_upper_bounds(m.upper.astype(np.float64))
    # Minimization in every case, as on the shared board.
    data.set_objective_coefficients((m.sign * m.cost).astype(np.float64))
    data.set_objective_offset(float(m.sign * m.offset))
    data.set_variable_lower_bounds(m.lb.astype(np.float64))
    data.set_variable_upper_bounds(m.ub.astype(np.float64))
    if m.integral.any():
        data.set_variable_types(np.where(m.integral, "I", "C").astype("U1"))
    return data


def _settings(seconds: float, **options):
    from cuopt import linear_programming as lp

    settings = lp.SolverSettings()
    for name, value in {"time_limit": seconds, "log_to_console": False, **options}.items():
        settings.set_parameter(name, value)
    return settings


def solve_lp(p: Problem, o: Options, deadline: float) -> Result | None:
    """Solve an LP on the GPU and move to a vertex, so that the accuracy matches the CPU path.
    None asks the caller to use HiGHS instead."""
    from cuopt import linear_programming as lp

    m = Matrix(p)
    seconds = deadline - perf_counter()
    with _BUSY:
        solution = lp.Solve(
            _model(m),
            _settings(
                seconds,
                crossover=True,
                absolute_primal_tolerance=1e-8,
                relative_primal_tolerance=1e-9,
                absolute_dual_tolerance=1e-8,
                relative_dual_tolerance=1e-9,
                relative_gap_tolerance=1e-9,
            ),
        )
    reason = str(solution.get_termination_reason()).lower()
    if "infeasible" in reason and "dual" not in reason:
        return None  # let the CPU confirm it and name the rows in conflict
    x = m.clean(solution.get_primal_solution())
    if x is None or "optimal" not in reason:
        return None
    value = m.objective(x)
    bound = m.sign * float(solution.get_dual_objective())
    if not math.isclose(value, bound, rel_tol=1e-6, abs_tol=1e-6):
        return None
    return Result(
        engine="cuopt",
        status="optimal",
        values=m.values(x),
        objective=value,
        bound=value,
        gap=0.0,
        message="Found the optimal solution",
        details={"method": "gpu", "solver_seconds": float(solution.get_solve_time())},
    )


def compete(m: Matrix, board, *, seed: int, deadline: float):
    """Search on the GPU in growing time slices, starting from the best solution on the board."""
    from cuopt import linear_programming as lp
    from cuopt.linear_programming.internals import GetSolutionCallback, SetSolutionCallback

    class Found(GetSolutionCallback):
        def get_solution(self, solution, solution_cost, solution_bound, user_data):
            board.offer(np.array(solution, float), "cuopt")
            board.push_bound(float(solution_bound[0]), "cuopt")

    class Share(SetSolutionCallback):
        def set_solution(self, solution, solution_cost, solution_bound, user_data):
            x, value = board.incumbent(), board.value
            if x is not None:
                solution[:] = x
                solution_cost[0] = float(value)

    data = _model(m)
    seconds = 5.0
    while (
        not board.stop.is_set() and perf_counter() < deadline - 0.5 and _BUSY.acquire(timeout=1)
    ):
        try:
            options = {"mip_relative_gap": 0.0, "mip_absolute_gap": 0.0, "random_seed": seed}
            settings = _settings(min(seconds, deadline - perf_counter()), **options)
            found, share = Found(), Share()
            settings.set_mip_callback(found, None)
            settings.set_mip_callback(share, None)
            solution = lp.Solve(data, settings)
        finally:
            _BUSY.release()
        x = np.array(solution.get_primal_solution(), float)
        if x.size == len(m.names):
            board.offer(x, "cuopt")
        bound = solution.get_milp_stats().get("solution_bound")
        if bound is not None and math.isfinite(bound):
            board.push_bound(float(bound), "cuopt")
        if "optimal" in str(solution.get_termination_reason()).lower():
            return
        seconds *= 2
        seed += 1
