"""Cooperative portfolio: independent searches share incumbents and bounds on one board.

* HiGHS runs the branch-and-cut tree. It starts first and picks up better incumbents live.
* CP-SAT joins on models that translate to integers without rounding.
* Our own branch and cut takes small and hard models.
* SCIP searches a second tree with other cuts and branching if it is installed.
* Neighbourhood searches re-optimize parts of the best known solution.

Every incumbent is checked against the original rows before it is shared. The search ends
once the best bound of any member meets the best solution of any other.
"""

from __future__ import annotations

import os
import threading
from time import perf_counter

from ...matrix import Matrix
from ...schema import Options, Problem, Result
from .. import view
from ..rewrite import tighten
from ..solvers import cpsat, cuopt, eiya, highs, scip
from .board import Board
from .conclude import conclude, terminal
from .crew import Crew, listening
from .neighborhood import Neighbourhood
from .roster import divide
from .tree import polish, tree

__all__ = ["Board", "divide", "polish", "run", "run_cpsat", "run_eiya"]

_SPRINT = 0.35  # seconds before the full field spends core time on a model HiGHS may finish
_SCOUT = 0.03  # seconds before one local search looks for a first solution
_RIVALS = 3.0  # seconds before another tree of HiGHS joins
_TRANSLATE_FIRST = 5000  # nonzeros up to which the CP-SAT translation takes a few milliseconds


def _threads(o: Options) -> int:
    return o.threads or min(8, os.cpu_count() or 1)


class Race:
    """One model, one board and a crew that shares what it finds."""

    def __init__(self, p: Problem, o: Options, deadline: float, *, start, cancel, emit, on_view):
        self.p, self.o, self.deadline, self.start = p, o, deadline, start
        self.cancel, self.on_view = cancel, on_view
        self.m = Matrix(p)
        self.lp, _, _ = highs.build(p)
        tighten.add_rows(self.lp, tighten.split_links(self.m))
        self.board = Board(self.m, o.relative_gap, start, emit)
        self.crew = Crew(self.board)
        self.outcome: dict = {}
        self.main: threading.Thread | None = None

    # Conditions

    def called_off(self) -> bool:
        return self.cancel is not None and self.cancel.is_set()

    def going(self) -> bool:
        return self.main.is_alive() and not self.board.stop.is_set() and not self.called_off()

    def wait(self, seconds: float):
        """Sleep until the board is settled, the main tree is done or time is up."""
        end = min(self.deadline, perf_counter() + seconds)
        while perf_counter() < end and self.going():
            self.board.stop.wait(min(0.02, max(0.0, end - perf_counter())))

    # The line-up

    def translate(self, wanted: bool):
        """The model for CP-SAT, "infeasible", or None. Large ones translate beside the tree."""
        if not wanted:
            return None
        return cpsat.build(self.m, min(self.deadline, perf_counter() + 5))

    def line_up(self, exact, members) -> dict[str, int]:
        if members:
            return members
        kind = None
        if exact is not None:
            led = exact.machines or exact.routes
            kind = "machines" if led else "lifted" if exact.lifted else "pure"
        threads = _threads(self.o)
        roster = divide(threads, kind, small=eiya.excels(self.m), own=eiya.suits(self.m))
        if self.on_view and not roster.get("eiya") and threads > 1 and eiya.suits(self.m):
            roster = roster | {"eiya": 1}  # the member whose search tree can be shown
        return roster

    # The members

    def start_tree(self, roster):
        self.main = self.crew.launch(
            "highs", tree, self.p, self.o, self.lp, self.board, self.deadline, self.outcome,
            threads=roster.get("highs", 1),
        )  # fmt: skip

    def start_rivals(self, count: int):
        """More trees of HiGHS that take other turns. The luckiest one decides the time.

        They leave the search for solutions to the others and concentrate on the proof.
        """
        for i in range(count):
            other = self.o.model_copy(update={"seed": self.o.seed + 1 + i})
            self.crew.launch(
                "highs", tree, self.p, other, self.lp, self.board, self.deadline, {},
                threads=1, mip_heuristic_effort=0.01,
            )  # fmt: skip

    def start_eiya(self, roster):
        if roster.get("eiya") and eiya.suits(self.m):
            picture = view.Tree(self.on_view, self.start) if self.on_view else None
            self.crew.launch(
                "eiya", eiya.compete, self.m, self.board, threads=roster["eiya"],
                seed=self.o.seed, deadline=self.deadline, tree=picture,
            )  # fmt: skip

    def start_search(self, ident: int):
        search = Neighbourhood(self.p, self.o, self.lp, self.board, self.deadline, ident)
        self.crew.launch("neighborhood", search.run)

    def start_field(self, roster, exact, scouts: int, own_line_up: bool):
        """Everybody who has not started yet."""
        if exact is not None and roster.get("cpsat"):
            self.crew.launch(
                "cpsat", cpsat.compete, self.m, exact, self.board, threads=roster["cpsat"],
                seed=self.o.seed, deadline=self.deadline,
            )  # fmt: skip
        if own_line_up and _threads(self.o) > 1 and cuopt.available():
            self.crew.launch(
                "cuopt",
                cuopt.compete,
                self.m,
                self.board,
                seed=self.o.seed,
                deadline=self.deadline,
            )
        if "eiya" not in self.crew.names:
            self.start_eiya(roster)
        for i in range(roster.get("scip", 0)):
            self.crew.launch(
                "scip", scip.compete, self.p, self.board, ident=i, seed=self.o.seed,
                deadline=self.deadline, relative_gap=self.o.relative_gap,
            )  # fmt: skip
        for i in range(roster.get("neighborhood", 0) - scouts):
            self.start_search(i)

    # The race

    def run(self, members=None) -> Result:
        wanted = _threads(self.o) > 2 or bool(members)
        if wanted and self.m.a.nnz > _TRANSLATE_FIRST:
            # HiGHS need not wait for the translation. Its share depends on the integers alone.
            pure = "pure" if self.m.integral.all() else None
            self.start_tree(members or divide(_threads(self.o), pure))
        exact = self.translate(wanted)
        if exact == "infeasible":
            self.board.infeasible("cpsat")
            return conclude(self.p, self.board, self.outcome, ["cpsat"], self.deadline)
        roster = self.line_up(exact, members)
        if self.main is None:
            self.start_tree(roster)
        if len(roster) > 1:
            self.release(roster, exact, members is None)
        self.follow(roster.get("rivals", 0))
        self.crew.dismiss()
        return conclude(self.p, self.board, self.outcome, self.crew.names, self.deadline)

    def release(self, roster, exact, own_line_up: bool):
        """Start the others in stages, since many models are finished within a blink."""
        if eiya.excels(self.m):
            self.start_eiya(roster)
        scouts = 0
        if self.o.engine != "portfolio":
            self.wait(_SCOUT)
            if roster.get("neighborhood") and self.going():
                scouts = 1
                self.start_search(roster["neighborhood"])
            self.wait(_SPRINT - _SCOUT)
        if self.going():
            self.start_field(roster, exact, scouts, own_line_up)

    def follow(self, rivals: int = 0):
        while self.crew.busy() and not self.board.stop.is_set():
            if rivals and perf_counter() - self.start > _RIVALS:
                self.start_rivals(rivals)
                rivals = 0
            if self.called_off() or perf_counter() >= self.deadline:
                return
            # HiGHS may give up on numerics or memory while other members still make progress.
            over = not self.main.is_alive() and "highs" in self.outcome
            if over and terminal(self.outcome["highs"][0]):
                return
            self.board.stop.wait(0.02)


def run(
    p: Problem, o: Options, deadline: float, *, start: float, cancel=None, emit=None,
    on_view=None, members=None, begin=None,
) -> Result:  # fmt: skip
    """Several solvers at once. `members` fixes the line-up, `begin` is a known solution."""
    race = Race(p, o, deadline, start=start, cancel=cancel, emit=emit, on_view=on_view)
    if begin is not None:
        race.board.offer(begin, "start")
    return race.run(members)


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
        with listening(board, cancel):
            cpsat.compete(m, exact, board, threads=o.threads or 0, seed=o.seed, deadline=deadline)
    return conclude(p, board, {}, ["cpsat"], deadline, engine="cpsat")


def run_eiya(
    p: Problem, o: Options, deadline: float, *, start, cancel=None, emit=None, on_view=None
) -> Result:
    """The branch and cut of EiyaOpt alone."""
    m = Matrix(p)
    if not eiya.suits(m):
        raise ValueError("eiya needs integer variables and at most 1,200 constraints")
    board = Board(m, o.relative_gap, start, emit)
    picture = view.Tree(on_view, start) if on_view else None
    with listening(board, cancel):
        eiya.compete(m, board, threads=_threads(o), seed=o.seed, deadline=deadline, tree=picture)
    return conclude(p, board, {}, ["eiya"], deadline, engine="eiya")
