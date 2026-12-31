"""The HiGHS member: full branch and cut that exchanges solutions while it runs."""

from __future__ import annotations

import math
from time import perf_counter

import numpy as np

from ...schema import Options
from ..solvers import highs
from .board import Board


def tree(p, o, lp, board: Board, deadline, outcome, *, name="highs", **options):
    """Full branch and cut in HiGHS, exchanging solutions with the board while it runs."""
    import highspy as h

    s = highs.new_solver()
    highs.configure(s, p, o, lp, time_limit=max(0.01, deadline - perf_counter()), **options)
    scale = 2.0 ** highs.objective_scale(p)
    sign = board.m.sign
    known = math.inf

    def interrupt(event):
        if board.stop.is_set():
            event.interrupt()
        # The sign of an unset bound is infinite in either sense and is ignored.
        board.push_bound(sign * event.data_out.mip_dual_bound / scale, name)

    def improving(event):
        nonlocal known
        known = min(known, sign * event.data_out.objective_function_value / scale)
        board.offer(event.data_out.mip_solution, name)

    def share(event):
        nonlocal known
        if board.value < known - 1e-7 * max(1.0, abs(known)):
            x, known = board.incumbent(), board.value
            if x is not None:
                event.data_in.setSolution(np.asarray(x, float))

    s.cbMipInterrupt += interrupt
    s.cbSimplexInterrupt += lambda e: e.interrupt() if board.stop.is_set() else None
    s.cbMipImprovingSolution += improving
    s.cbMipUserSolution += share
    s.HandleKeyboardInterrupt = False
    code = s.run()
    status = s.getModelStatus()
    if status == h.HighsModelStatus.kInfeasible:
        # A shared solution contradicts infeasibility. Trust the checked point.
        board.infeasible(name)
    elif status == h.HighsModelStatus.kOptimal:
        solution = s.getSolution()
        if solution.value_valid:
            x = np.array(solution.col_value)
            if not board.offer(x, name) and board.best is None:
                fixed = polish(p, lp, x, deadline)
                if fixed is not None:
                    board.offer(fixed, name)
        info = s.getInfo()
        if o.relative_gap == 0 or info.mip_gap <= 1e-9:
            board.certify(sign * info.mip_dual_bound, name)
        else:
            board.push_bound(sign * info.mip_dual_bound, name)
    outcome[name] = (s, code)


def polish(p, lp, x, deadline):
    """Fix the integers and re-solve the continuous part to tight tolerances."""
    import highspy as h

    s = highs.new_solver()
    highs.configure(s, p, Options(), lp, time_limit=max(0.01, deadline - perf_counter()))
    s.setOptionValue("primal_feasibility_tolerance", 1e-9)
    n = len(p.variables)
    integral = np.array([v.kind != "continuous" for v in p.variables])
    lower, upper = np.array(lp.col_lower_, float), np.array(lp.col_upper_, float)
    lower[integral] = upper[integral] = np.rint(np.asarray(x)[integral])
    s.changeColsBounds(n, np.arange(n, dtype=np.int32), lower, upper)
    s.changeColsIntegrality(n, np.arange(n, dtype=np.int32), np.zeros(n, dtype=np.uint8))
    s.HandleKeyboardInterrupt = False
    s.run()
    if s.getModelStatus() != h.HighsModelStatus.kOptimal:
        return None
    return np.array(s.getSolution().col_value)
