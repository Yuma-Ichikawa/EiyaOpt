"""Cooperative portfolio: independent searches share incumbents and bounds on one board.

* HiGHS runs the branch-and-cut tree. It starts first and picks up better incumbents live.
* CP-SAT joins on models that translate to integers without rounding.
* SCIP searches a second tree with other cuts and branching (engines/scip.py).
* Neighbourhood searches re-optimize parts of the best known solution.

Every incumbent is checked against the original rows before it is shared. The search ends
once the best bound of any member meets the best solution of any other.
"""

from __future__ import annotations

import atexit
import math
import os
import threading
from time import perf_counter

from ...matrix import Matrix
from ...schema import Options, Problem, Result
from .. import view
from ..rewrite import tighten
from ..solvers import cpsat, cuopt, eiya, highs, scip
from .board import Board
from .neighborhood import neighbourhood
from .roster import divide
from .tree import polish, tree

__all__ = ["Board", "divide", "polish", "run", "run_cpsat", "run_eiya"]

_SPRINT = 0.35  # seconds before the full field spends core time on a model HiGHS may finish
_SCOUT = 0.03  # seconds before one local search looks for a first solution
_TRANSLATE_FIRST = 5000  # nonzeros up to which the CP-SAT translation takes a few milliseconds


_late: list[threading.Thread] = []


@atexit.register
def _settle():
    """Native code must not run while the interpreter takes itself apart."""
    for thread in _late:
        thread.join(timeout=15)


def run(
    p: Problem,
    o: Options,
    deadline: float,
    *,
    start: float,
    cancel=None,
    emit=None,
    on_view=None,
    members=None,
    begin=None,
) -> Result:
    m = Matrix(p)
    lp, _, _ = highs.build(p)
    tighten.add_rows(lp, tighten.split_links(m))
    board = Board(m, o.relative_gap, start, emit)
    board.relaxed = None
    if begin is not None:
        board.offer(begin, "start")
    outcome: dict = {}
    threads = o.threads or min(8, os.cpu_count() or 1)
    launched: list[threading.Thread] = []
    names: list[str] = []

    def launch(name, target, *args, **kwargs):
        def guarded():
            try:
                target(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - one member may fail, the race goes on
                board.errors.append(f"{name}: {type(exc).__name__}: {exc}"[:300])

        thread = threading.Thread(target=guarded, daemon=True, name=f"eiyaopt-{name}")
        launched.append(thread)
        names.append(name)
        thread.start()
        return thread

    def wait(seconds):
        """Sleep until the board is settled, the main tree is done or time is up."""
        end = perf_counter() + seconds
        while perf_counter() < end and not board.stop.is_set() and main.is_alive():
            if cancel is not None and cancel.is_set():
                return
            board.stop.wait(min(0.02, max(0.0, end - perf_counter())))

    def start_tree(roster):
        return launch(
            "highs", tree, p, o, lp, board, deadline, outcome, threads=roster.get("highs", 1)
        )

    exact, main = None, None
    translate = threads > 2 or bool(members)
    if translate and m.a.nnz > _TRANSLATE_FIRST:
        # HiGHS need not wait for the translation. Its share depends on the integers alone.
        main = start_tree(members or divide(threads, "pure" if m.integral.all() else None))
    if translate:
        exact = cpsat.build(m, min(deadline, perf_counter() + 5))
        if exact == "infeasible":
            board.infeasible("cpsat")
            return _conclude(p, m, board, outcome, ["cpsat"], deadline)
    kind = None
    if exact is not None:
        led = exact.machines or exact.routes
        kind = "machines" if led else "lifted" if exact.lifted else "pure"
    roster = members or divide(threads, kind, small=eiya.excels(m))
    if on_view and not members and not roster.get("eiya") and threads > 1 and eiya.suits(m):
        roster = roster | {"eiya": 1}  # the member whose search tree can be shown
    main = main or start_tree(roster)
    searches = roster.get("neighborhood", 0)

    def start_scip(i):
        launch(
            "scip", scip.compete, p, board, ident=i, seed=o.seed, deadline=deadline,
            relative_gap=o.relative_gap,
        )  # fmt: skip

    def start_eiya():
        if roster.get("eiya") and eiya.suits(m):
            launch(
                "eiya", eiya.compete, m, board, threads=roster["eiya"], seed=o.seed,
                deadline=deadline, tree=view.Tree(on_view, start) if on_view else None,
            )  # fmt: skip

    if len(roster) > 1:
        early = eiya.excels(m)
        if early:
            start_eiya()
        if o.engine != "portfolio":
            wait(min(_SCOUT, max(0.0, deadline - perf_counter())))
            if searches and main.is_alive() and not board.stop.is_set():
                launch("neighborhood", neighbourhood, p, o, lp, board, deadline, searches)
                searches -= 1
            wait(min(_SPRINT - _SCOUT, max(0.0, deadline - perf_counter())))
        if main.is_alive() and not board.stop.is_set() and not (cancel and cancel.is_set()):
            if exact is not None and roster.get("cpsat"):
                launch(
                    "cpsat",
                    cpsat.compete,
                    m,
                    exact,
                    board,
                    threads=roster["cpsat"],
                    seed=o.seed,
                    deadline=deadline,
                )
            if threads > 1 and members is None and cuopt.available():
                launch("cuopt", cuopt.compete, m, board, seed=o.seed, deadline=deadline)
            if not early:
                start_eiya()
            for i in range(roster.get("scip", 0)):
                start_scip(i)
            for i in range(searches):
                launch("neighborhood", neighbourhood, p, o, lp, board, deadline, i)
    while any(t.is_alive() for t in launched) and not board.stop.is_set():
        if (cancel is not None and cancel.is_set()) or perf_counter() >= deadline:
            break
        # HiGHS may give up on numerics or memory while other members still make progress.
        if not main.is_alive() and "highs" in outcome and _terminal(outcome["highs"][0]):
            break
        board.stop.wait(0.02)
    board.finish()
    for thread, name in zip(launched, names, strict=True):
        # cuOpt and some steps inside HiGHS cannot be interrupted. They end in the background.
        thread.join(timeout={"cuopt": 0.2, "neighborhood": 0.5}.get(name, 10))
        if thread.is_alive():
            _late.append(thread)
    return _conclude(p, m, board, outcome, names, deadline)


def run_cpsat(
    p: Problem, o: Options, deadline: float, *, start, cancel=None, emit=None, on_view=None
) -> Result:
    """CP-SAT alone, for models that translate without rounding."""
    m = Matrix(p)
    exact = cpsat.build(m, deadline)
    if exact is None:
        raise ValueError(
            "cpsat needs bounded integer variables and coefficients with few decimals"
        )
    board = Board(m, o.relative_gap, start, emit)
    if exact == "infeasible":
        board.infeasible("cpsat")
    else:
        done = threading.Event()

        def watch():
            while not done.wait(0.02):
                if cancel is not None and cancel.is_set():
                    board.finish()

        threading.Thread(target=watch, daemon=True).start()
        try:
            cpsat.compete(m, exact, board, threads=o.threads or 0, seed=o.seed, deadline=deadline)
        finally:
            done.set()
    return _conclude(p, m, board, {}, ["cpsat"], deadline, engine="cpsat")


def run_eiya(
    p: Problem, o: Options, deadline: float, *, start, cancel=None, emit=None, on_view=None
) -> Result:
    """The branch and cut of EiyaOpt alone."""
    m = Matrix(p)
    if not eiya.suits(m):
        raise ValueError("eiya needs integer variables and at most 1,200 constraints")
    board = Board(m, o.relative_gap, start, emit)
    done = threading.Event()

    def watch():
        while not done.wait(0.02):
            if cancel is not None and cancel.is_set():
                board.finish()

    threading.Thread(target=watch, daemon=True).start()
    tree = view.Tree(on_view, start) if on_view else None
    threads = o.threads or min(8, os.cpu_count() or 1)
    try:
        eiya.compete(m, board, threads=threads, seed=o.seed, deadline=deadline, tree=tree)
    finally:
        done.set()
    return _conclude(p, m, board, {}, ["eiya"], deadline, engine="eiya")


def _terminal(s) -> bool:
    import highspy as h

    return s.getModelStatus() in (
        h.HighsModelStatus.kUnbounded,
        h.HighsModelStatus.kUnboundedOrInfeasible,
        h.HighsModelStatus.kInfeasible,
        h.HighsModelStatus.kOptimal,
    )


def _conclude(p, m, board: Board, outcome, names, deadline, engine=None) -> Result:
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
