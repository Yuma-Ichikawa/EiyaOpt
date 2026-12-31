"""SCIP members of the race.

Differently configured searches of the same model succeed on different instances, and they
gain more from sharing solutions than from sharing one tree. Each member here is one
single-threaded SCIP with its own settings. It publishes solutions and bounds as soon as it
has them, and picks up better solutions from the board between nodes.

The idea follows the concurrent mode of SCIP and "Race, Exchange, Improve" by Mexi and
Rehfeldt (arXiv:2609.05954). PySCIPOpt is optional. Without it the race runs as before.
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path
from time import perf_counter

import numpy as np

from . import highs

try:
    from pyscipopt import (
        SCIP_EVENTTYPE,
        SCIP_HEURTIMING,
        SCIP_PARAMEMPHASIS,
        SCIP_PARAMSETTING,
        SCIP_RESULT,
        Eventhdlr,
        Heur,
        Model,
    )
except ImportError:
    Model = None

_MAX_NONZEROS = 3_000_000


def available() -> bool:
    return Model is not None


def _plain(model):
    """SCIP as shipped: the strongest single setting for proofs."""


def _early(model):
    """Start searching at once. Other members strengthen the model in the meantime."""
    model.setEmphasis(SCIP_PARAMEMPHASIS.FEASIBILITY, True)
    model.setPresolve(SCIP_PARAMSETTING.OFF)


def _light(model):
    """Many nodes instead of strong relaxations."""
    model.setSeparating(SCIP_PARAMSETTING.OFF)
    model.setPresolve(SCIP_PARAMSETTING.FAST)


def _heuristic(model):
    model.setHeuristics(SCIP_PARAMSETTING.AGGRESSIVE)
    model.setPresolve(SCIP_PARAMSETTING.FAST)


def _optimality(model):
    model.setEmphasis(SCIP_PARAMEMPHASIS.OPTIMALITY, True)


SETTINGS = (_plain, _early, _light, _heuristic, _optimality)


def write(p, folder: str) -> str:
    """Hand the model over as a file. Both libraries do this in compiled code."""
    lp, _, _ = highs.build(p)
    solver = highs.new_solver()
    solver.passModel(lp)
    path = str(Path(folder) / "model.mps")
    solver.writeModel(path)
    return path


def compete(
    p,
    board,
    *,
    ident: int,
    seed: int,
    deadline: float,
    relative_gap: float = 0.0,
):
    m = board.m
    if m.a.nnz > _MAX_NONZEROS:
        return
    who = "scip"
    sign = m.sign
    model = Model()
    model.hideOutput()
    with tempfile.TemporaryDirectory(prefix="eiyaopt-") as folder:
        model.readProblem(write(p, folder))
    SETTINGS[ident % len(SETTINGS)](model)
    model.setParam("misc/catchctrlc", False)
    model.setParam("randomization/randomseedshift", (seed + 101 * ident) % 2**31)
    model.setParam("limits/gap", relative_gap)
    model.setParam("limits/time", max(0.01, deadline - perf_counter()))
    order = [int(v.name[1:]) for v in model.getVars()]
    variables = [None] * len(order)
    for j, v in zip(order, model.getVars(), strict=True):
        variables[j] = v
    seen = [math.inf]

    def publish():
        solution = model.getBestSol()
        value = sign * model.getSolObjVal(solution)
        seen[0] = min(seen[0], value)
        if value < board.value:
            x = np.fromiter((model.getSolVal(solution, v) for v in variables), float)
            board.offer(x, who)

    class Report(Eventhdlr):
        def eventinit(self):
            model.catchEvent(SCIP_EVENTTYPE.BESTSOLFOUND, self)
            model.catchEvent(SCIP_EVENTTYPE.NODESOLVED, self)

        def eventexit(self):
            model.dropEvent(SCIP_EVENTTYPE.BESTSOLFOUND, self)
            model.dropEvent(SCIP_EVENTTYPE.NODESOLVED, self)

        def eventexec(self, event):
            if event.getType() == SCIP_EVENTTYPE.BESTSOLFOUND:
                publish()
            else:
                bound = sign * model.getDualbound()
                if bound > board.bound and abs(bound) < 1e19:
                    board.push_bound(bound, who)

    class Share(Heur):
        """Bring the best known solution into this search."""

        def heurexec(self, heurtiming, nodeinfeasible):
            best, value = board.incumbent(), board.value
            if best is None or value >= seen[0] - 1e-7 * max(1.0, abs(value)):
                return {"result": SCIP_RESULT.DIDNOTRUN}
            seen[0] = value
            solution = model.createOrigSol(self)
            for j in np.flatnonzero(best):
                model.setSolVal(solution, variables[j], float(best[j]))
            stored = model.trySol(solution, printreason=False)
            return {"result": SCIP_RESULT.FOUNDSOL if stored else SCIP_RESULT.DIDNOTFIND}

    model.includeEventhdlr(Report(), "eiyaopt-report", "publish solutions and bounds")
    model.includeHeur(
        Share(), "eiyaopt-share", "best solution of the race", "E", priority=10**6, freq=1,
        timingmask=SCIP_HEURTIMING.BEFORENODE | SCIP_HEURTIMING.BEFOREPRESOL,
    )  # fmt: skip
    release = board.on_stop(model.interruptSolve)
    try:
        if not board.stop.is_set():
            model.optimizeNogil()
    finally:
        release()
    status = model.getStatus()
    if status == "infeasible":
        board.infeasible(who)
    elif status in ("optimal", "gaplimit"):
        solution = model.getBestSol()
        x = np.fromiter((model.getSolVal(solution, v) for v in variables), float)
        if not board.offer(x, who) and board.best is None:
            from ..race.tree import polish

            lp, _, _ = highs.build(p)
            fixed = polish(p, lp, x, deadline)
            if fixed is not None:
                board.offer(fixed, who)
        bound = sign * model.getDualbound()
        if status == "optimal":
            board.certify(bound, who)
        else:
            board.push_bound(bound, who)
