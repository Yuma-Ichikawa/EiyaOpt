"""From the board to a result."""

from __future__ import annotations

import math

from ...schema import Result
from ..solvers import highs
from .board import Board


def terminal(s) -> bool:
    import highspy as h

    return s.getModelStatus() in (
        h.HighsModelStatus.kUnbounded,
        h.HighsModelStatus.kUnboundedOrInfeasible,
        h.HighsModelStatus.kInfeasible,
        h.HighsModelStatus.kOptimal,
    )


def conclude(p, board: Board, outcome, names, deadline, engine=None) -> Result:
    """Turn the board into a result, and say who contributed what."""
    m = board.m
    solo = set(names) == {"highs"}
    engine = engine or ("highs" if solo else "portfolio")
    details = {"trace": board.trace}
    if "highs" in outcome:
        s, code = outcome["highs"]
        details.update(version=s.version(), nodes=s.getInfo().mip_node_count)
        if board.best is None and board.proof != "infeasible" or solo and board.best is None:
            r = highs.interpret(s, p, code, True, deadline)
            if r.status not in ("optimal", "feasible"):
                return r.model_copy(update={"engine": engine, "details": r.details | details})
    if not solo:
        details["members"] = {k: names.count(k) for k in dict.fromkeys(names)}
        details["credit"] = dict(board.by)
        details["improvements"] = dict(board.wins)
    if board.errors:
        details["member_errors"] = board.errors
    if board.best is None:
        if board.proof == "infeasible":
            details.update(highs.conflict(p, deadline))
            return Result(
                engine=engine,
                status="infeasible",
                message="No feasible solution exists",
                details=details,
            )
        return Result(
            engine=engine,
            status="limit",
            message="No feasible solution was found within the time limit",
            bound=m.sign * board.bound if math.isfinite(board.bound) else None,
            details=details,
        )
    if board.nodes is not None:
        details["nodes"] = board.nodes
    done = board.proof == "optimal"
    if done and board.by.get("bound") == "eiya":
        details["rigorous"] = board.rigorous
    gap = 0.0 if done else board.gap()
    return Result(
        engine=engine,
        status="optimal" if done else "feasible",
        values=m.values(board.best),
        objective=m.sign * board.value,
        bound=m.sign * (board.value if done else board.bound)
        if done or math.isfinite(board.bound)
        else None,
        gap=gap if math.isfinite(gap) else None,
        message="Found the optimal solution"
        if done
        else "Found a feasible solution. Optimality is not proven",
        details=details,
    )
