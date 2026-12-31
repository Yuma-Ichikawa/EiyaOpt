"""Cooperative portfolio: independent searches share incumbents and bounds on one board.

* HiGHS runs the branch-and-cut tree. It starts first and picks up better incumbents live.
* CP-SAT joins on models that translate to integers without rounding.
* SCIP searches a second tree with other cuts and branching (engines/scip.py).
* Neighbourhood searches re-optimize parts of the best known solution.

Every incumbent is checked against the original rows before it is shared. The search ends
once the best bound of any member meets the best solution of any other.
"""

from __future__ import annotations

import math
import os
import random
import threading
from time import perf_counter

import numpy as np

from ..matrix import Matrix
from ..schema import Options, Problem, Result
from . import cpsat, cuopt, highs, scip, tighten

try:
    from eiyaopt import _search
except ImportError:
    _search = None

_SPRINT = 0.35  # seconds before the full field spends core time on a model HiGHS may finish
_SCOUT = 0.03  # seconds before one local search looks for a first solution
_TRANSLATE_FIRST = 5000  # nonzeros up to which the CP-SAT translation takes a few milliseconds
_TRACE = 400


class Board:
    def __init__(self, m: Matrix, relative_gap: float, start: float, emit=None):
        self.m, self.relative_gap, self.start, self.emit = m, relative_gap, start, emit
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.improved = threading.Condition(self.lock)
        self.best: np.ndarray | None = None
        self.value = math.inf  # minimization units, offset included
        self.bound = -math.inf
        self.by: dict[str, str] = {}
        self.wins: dict[str, int] = {}
        self.proof: str | None = None
        self.trace: list[dict] = []
        self.pool: list[np.ndarray] = []
        self.errors: list[str] = []
        self._stoppers: list = []

    def incumbent(self):
        with self.lock:
            return self.best

    def gap(self) -> float:
        if self.best is None or not math.isfinite(self.bound):
            return math.inf
        difference = max(0.0, self.value - self.bound)
        return difference / max(abs(self.value), 1e-10) if difference else 0.0

    def _settled(self) -> bool:
        """Whether the bound meets the best solution. Callers then finish without the lock,
        since stopping a member calls into a library that may hold locks of its own."""
        if self.best is None:
            return False
        difference = self.value - self.bound
        rounding = max(1e-9, 1e-9 * abs(self.value))
        if difference <= rounding:
            self.proof = self.proof or "optimal"
        return difference <= max(rounding, self.relative_gap * abs(self.value))

    def finish(self):
        self.stop.set()
        with self.lock:
            stoppers, self._stoppers = self._stoppers, []
            self.improved.notify_all()
        for call in stoppers:
            call()

    def on_stop(self, call):
        with self.lock:
            self._stoppers.append(call)
        if self.stop.is_set():
            call()

        def release():
            with self.lock:
                if call in self._stoppers:
                    self._stoppers.remove(call)

        return release

    def _record(self, who):
        sign = self.m.sign
        point = {
            "t": round(perf_counter() - self.start, 4),
            "objective": None if self.best is None else sign * self.value,
            "bound": sign * self.bound if math.isfinite(self.bound) else None,
            "gap": self.gap() if math.isfinite(self.gap()) else None,
            "source": who,
        }
        self.trace.append(point)
        if len(self.trace) > _TRACE:
            del self.trace[1:-1:2]
        if self.emit:
            self.emit(point)

    def offer(self, x, who: str) -> bool:
        value = self.m.sign * self.m.objective(np.asarray(x, float))
        if value >= self.value - 1e-9 * max(1.0, abs(self.value)) and self.best is not None:
            return False
        x = self.m.clean(x)
        if x is None:
            return False
        value = self.m.sign * self.m.objective(x)
        with self.lock:
            if self.best is not None and value >= self.value:
                return False
            self.best, self.value = x, value
            self.by["incumbent"] = who
            self.wins[who] = self.wins.get(who, 0) + 1
            self.pool = [x, *self.pool][:8]
            self._record(who)
            settled = self._settled()
            self.improved.notify_all()
        if settled:
            self.finish()
        return True

    def push_bound(self, value: float, who: str):
        if not math.isfinite(value):
            return
        value = self.m.tighten(value)
        with self.lock:
            if value <= self.bound + 1e-12 * max(1.0, abs(self.bound)):
                return
            shown = self.bound
            self.bound = value
            self.by["bound"] = who
            # Bounds arrive in tiny steps. Record the ones a person could see.
            if not math.isfinite(shown) or abs(value - shown) > 1e-4 * max(1.0, abs(value)):
                self._record(who)
            settled = self._settled()
        if settled:
            self.finish()

    def certify(self, bound: float, who: str):
        """A completed tree search. Allow the solver's own feasibility tolerance."""
        self.push_bound(bound, who)
        with self.lock:
            if self.best is not None and self.value - bound <= 1e-6 * max(1.0, abs(self.value)):
                self.proof = self.proof or "optimal"
                self.by["bound"] = who
        self.finish()

    def infeasible(self, who: str):
        with self.lock:
            if self.best is None:
                self.proof = "infeasible"
                self.by["bound"] = who
        self.finish()


def _tree(p, o, lp, board: Board, deadline, outcome, *, name="highs", **options):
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


def _neighbourhood(p, o, lp, board: Board, deadline, ident: int):
    """Large neighbourhood search: free part of the incumbent and solve the rest exactly."""
    import highspy as h

    m = board.m
    rng = np.random.default_rng((o.seed, ident))
    who = "neighborhood"
    n = len(p.variables)
    columns = np.arange(n, dtype=np.int32)
    base_lower, base_upper = m.lb.copy(), m.ub.copy()
    movable = np.flatnonzero(m.integral & (base_lower < base_upper))
    if movable.size < 4:
        return
    s = highs.new_solver()
    highs.configure(s, p, o, lp, mip_rel_gap=1e-3, random_seed=(o.seed + 7919 * ident) % 2**31)
    used = np.flatnonzero(m.cost).astype(np.int32)
    if not used.size:
        return
    infinity = h.kHighsInf
    s.addRow(-infinity, infinity, used.size, used, m.cost[used])
    cutoff_row = s.getNumRow() - 1
    s.HandleKeyboardInterrupt = False
    s.cbMipInterrupt += lambda e: e.interrupt() if board.stop.is_set() else None
    s.cbSimplexInterrupt += lambda e: e.interrupt() if board.stop.is_set() else None
    s.cbMipImprovingSolution += lambda e: board.offer(e.data_out.mip_solution, who)

    relaxed = None
    if ident == 0 and deadline - perf_counter() > 0.5:
        r = highs.new_solver()
        highs.configure(r, p, o, lp, time_limit=min(20.0, (deadline - perf_counter()) / 4))
        r.changeColsIntegrality(n, columns, np.zeros(n, dtype=np.uint8))
        r.HandleKeyboardInterrupt = False
        r.cbSimplexInterrupt += lambda e: e.interrupt() if board.stop.is_set() else None
        r.run()
        if r.getModelStatus() == h.HighsModelStatus.kOptimal:
            relaxed = np.array(r.getSolution().col_value)
            board.push_bound(m.sign * r.getInfo().objective_function_value, who)
        board.relaxed = relaxed
    csc = m.a.tocsc()
    csr = m.a
    jump = _Jump(p, lp, m, o.seed + ident) if _search is not None else None
    starts = ["relaxed", "zero", "random"]
    tries = ident
    moves = ["random", "rows", "relaxed", "crossover"]
    weight = dict.fromkeys(moves, 1.0)
    fixed_share = dict.fromkeys(moves, 0.6 + 0.08 * (ident % 4))
    pick = random.Random(o.seed + ident)
    misses = 0
    while not board.stop.is_set() and perf_counter() < deadline - 0.05:
        x = board.incumbent()
        relaxed = getattr(board, "relaxed", None)
        if x is None:
            if relaxed is not None and ident == 0:
                # No solution yet: round the integers the relaxation already agrees on.
                agree = movable[np.abs(relaxed[movable] - np.rint(relaxed[movable])) < 1e-6]
                keep = rng.permutation(agree)[: int(agree.size * fixed_share["random"])]
                _sub(
                    s,
                    base_lower,
                    base_upper,
                    keep,
                    np.rint(relaxed),
                    columns,
                    None,
                    m,
                    cutoff_row,
                    deadline,
                    pick,
                )
                fixed_share["random"] = max(0.0, fixed_share["random"] - 0.15)
                if fixed_share["random"] > 0:
                    continue
            if jump is not None:
                jump.run(board, jump.start(starts[tries % 3], relaxed), 0.5, deadline)
                tries += 1
                continue
            with board.improved:
                board.improved.wait(0.1)
            continue
        value = board.value
        options = [
            k
            for k in moves
            if (k != "relaxed" or relaxed is not None)
            and (k != "crossover" or len(board.pool) > 1)
        ]
        move = pick.choices(options, [weight[k] for k in options])[0]
        count = max(2, int(movable.size * (1 - fixed_share[move])))
        if move == "random":
            free = rng.choice(movable, count, replace=False)
        elif move == "rows":
            free = _connected(csr, csc, movable, count, rng)
        else:
            other = relaxed if move == "relaxed" else pick.choice(board.pool[1:])
            differs = movable[np.abs(other[movable] - x[movable]) > 1e-6]
            free = differs
            if differs.size < count:
                extra = rng.choice(movable, count - differs.size, replace=False)
                free = np.union1d(differs, extra)
            elif differs.size > 2 * count:
                free = rng.choice(differs, 2 * count, replace=False)
        keep = np.setdiff1d(movable, free, assume_unique=False)
        status = _sub(
            s,
            base_lower,
            base_upper,
            keep,
            x,
            columns,
            value,
            m,
            cutoff_row,
            deadline,
            pick,
        )
        won = board.value < value and board.by.get("incumbent") == who
        weight[move] = max(0.2, 0.85 * weight[move] + (1.0 if won else 0.0))
        misses = 0 if won else misses + 1
        if jump is not None and misses and misses % 4 == 0:
            misses = 0 if jump.run(board, x, 0.4, deadline) else misses
        if misses > 8:
            # Leave the core to the proof until another member improves the incumbent.
            with board.improved:
                if board.value == value and not board.stop.is_set():
                    board.improved.wait(min(8.0, 0.25 * 2 ** (misses - 9)))
        if not won:
            solved = status in (h.HighsModelStatus.kInfeasible, h.HighsModelStatus.kOptimal)
            step = -0.06 if solved else 0.05
            fixed_share[move] = min(0.95, max(0.05, fixed_share[move] + step))


class _Jump:
    """Native weighted search on the original rows. It needs no relaxation, so it often finds
    first solutions of large models before the tree does, and improves them with small steps."""

    def __init__(self, p, lp, m: Matrix, seed: int):
        self.p, self.lp, self.m = p, lp, m
        self.rng = np.random.default_rng((seed, 99))
        csr, csc = m.a.tocsr(), m.a.tocsc()

        def plain(x):
            return np.nan_to_num(np.array(x, float), posinf=1e300, neginf=-1e300)

        self.arrays = (
            csr.indptr.astype(np.int64), csr.indices.astype(np.int32), csr.data.astype(float),
            csc.indptr.astype(np.int64), csc.indices.astype(np.int32), csc.data.astype(float),
            plain(m.lower), plain(m.upper), plain(m.lb), plain(m.ub),
            m.integral.astype(np.uint8), (m.sign * m.cost).astype(float),
        )  # fmt: skip
        self.mixed = not m.integral.all()

    def start(self, kind, relaxed=None):
        """Points to begin from: bounds near zero, the rounded relaxation, or random values."""
        m = self.m
        low = np.where(np.isfinite(m.lb), m.lb, np.minimum(m.ub, 0))
        high = np.where(np.isfinite(m.ub), m.ub, np.maximum(low, 0) + 1)
        if kind == "relaxed" and relaxed is not None:
            up = self.rng.random(len(relaxed)) < relaxed - np.floor(relaxed)
            return np.where(m.integral, np.floor(relaxed) + up, relaxed)
        if kind == "random":
            x = low + self.rng.random(len(low)) * (high - low)
            return np.where(m.integral, np.rint(x), x)
        return np.clip(np.zeros(len(low)), low, high)

    def run(self, board: Board, x, seconds: float, deadline: float) -> bool:
        m = self.m
        x = np.array(x, float)
        value = board.value - m.sign * m.offset if board.best is not None else 1e300
        margin = max(m.step * 0.999, 1e-6 * max(1.0, abs(value))) if value < 1e299 else 0.0
        found, _ = _search.mip(
            m.a.shape[0], m.a.shape[1], m.a.nnz, *self.arrays, x, value, margin,
            max(0.01, min(seconds, deadline - perf_counter())), int(self.rng.integers(2**63)),
        )  # fmt: skip
        if found >= 1e299 or board.stop.is_set():
            return False
        better = board.offer(x, "jump")
        if self.mixed and self.m.a.nnz < 2_000_000 and not board.stop.is_set():
            # The integers may be good while the continuous part is only a first guess.
            fixed = polish(self.p, self.lp, x, min(deadline, perf_counter() + 2))
            if fixed is not None:
                better |= board.offer(fixed, "jump")
        return better


def _connected(csr, csc, movable, count, rng):
    """Grow a set of variables that share constraints, starting from a random one."""
    allowed = np.zeros(csr.shape[1], bool)
    allowed[movable] = True
    chosen: list[int] = []
    seen = np.zeros(csr.shape[1], bool)
    queue = [int(rng.choice(movable))]
    seen[queue[0]] = True
    while len(chosen) < count:
        if not queue:
            rest = movable[~seen[movable]]
            if not rest.size:
                break
            queue.append(int(rng.choice(rest)))
            seen[queue[0]] = True
        j = queue.pop(int(rng.integers(len(queue))))
        chosen.append(j)
        rows = csc.indices[csc.indptr[j] : csc.indptr[j + 1]]
        for i in rng.permutation(rows)[:3]:
            near = csr.indices[csr.indptr[i] : csr.indptr[i + 1]]
            near = near[allowed[near] & ~seen[near]]
            if near.size > 24:
                near = rng.choice(near, 24, replace=False)
            seen[near] = True
            queue.extend(near.tolist())
    return np.array(chosen, dtype=np.int64)


def _sub(s, base_lower, base_upper, keep, x, columns, value, m, cutoff_row, deadline, pick):
    import highspy as h

    lower, upper = base_lower.copy(), base_upper.copy()
    lower[keep] = upper[keep] = np.clip(x[keep], base_lower[keep], base_upper[keep])
    s.clearSolver()
    s.changeColsBounds(len(columns), columns, lower, upper)
    infinity = h.kHighsInf
    if value is None:
        s.changeRowBounds(cutoff_row, -infinity, infinity)
    else:
        # Rows are stated in user units: sign * (cost @ x) must beat the incumbent.
        margin = max(m.step * 0.999, 1e-6 * max(1.0, abs(value)))
        target = m.sign * (value - margin) - m.offset
        if m.sign > 0:
            s.changeRowBounds(cutoff_row, -infinity, target)
        else:
            s.changeRowBounds(cutoff_row, target, infinity)
    left = deadline - perf_counter()
    s.setOptionValue("time_limit", s.getRunTime() + max(0.05, min(left, 4.0, 0.5 + left / 8)))
    s.setOptionValue("mip_max_nodes", 400)
    s.setOptionValue("random_seed", pick.randrange(2**31 - 1))
    s.run()
    return s.getModelStatus()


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
            "highs", _tree, p, o, lp, board, deadline, outcome, threads=roster.get("highs", 1)
        )

    exact, main = None, None
    translate = threads > 2 or bool(members)
    if translate and m.a.nnz > _TRANSLATE_FIRST:
        # HiGHS need not wait for the translation. Its share depends on the integers alone.
        main = start_tree(members or _roster(threads, "pure" if m.integral.all() else None))
    if translate:
        exact = cpsat.build(m, min(deadline, perf_counter() + 5))
        if exact == "infeasible":
            board.infeasible("cpsat")
            return _conclude(p, m, board, outcome, ["cpsat"], deadline)
    kind = None
    if exact is not None:
        led = exact.machines or exact.routes
        kind = "machines" if led else "lifted" if exact.lifted else "pure"
    roster = members or _roster(threads, kind)
    main = main or start_tree(roster)
    searches = roster.get("neighborhood", 0)

    def start_scip(i):
        launch(
            "scip", scip.compete, p, board, ident=i, seed=o.seed, deadline=deadline,
            relative_gap=o.relative_gap,
        )  # fmt: skip

    if len(roster) > 1:
        if o.engine != "portfolio":
            wait(min(_SCOUT, max(0.0, deadline - perf_counter())))
            if searches and main.is_alive() and not board.stop.is_set():
                launch("neighborhood", _neighbourhood, p, o, lp, board, deadline, searches)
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
            for i in range(roster.get("scip", 0)):
                start_scip(i)
            for i in range(searches):
                launch("neighborhood", _neighbourhood, p, o, lp, board, deadline, i)
    while any(t.is_alive() for t in launched) and not board.stop.is_set():
        if (cancel is not None and cancel.is_set()) or perf_counter() >= deadline:
            break
        # HiGHS may give up on numerics or memory while other members still make progress.
        if not main.is_alive() and "highs" in outcome and _terminal(outcome["highs"][0]):
            break
        board.stop.wait(0.02)
    board.finish()
    for thread, name in zip(launched, names, strict=True):
        # cuOpt cannot be interrupted. Its current slice ends in the background.
        thread.join(timeout=0.2 if name == "cuopt" else 10)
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


def _roster(threads: int, kind=None) -> dict[str, int]:
    """Divide the threads between the proof trees, CP-SAT and neighbourhood searches.

    kind describes the CP-SAT translation: machines, lifted, pure, or None without one.
    Neighbourhood searches are extra: they back off when they stop paying for themselves.
    Shares were chosen on the development instances listed in benchmarks/README.md.
    """
    if threads == 1:
        return {"highs": 1}
    if kind == "machines" and threads > 2:
        # Schedules and routes: relaxations say little, constraint propagation a lot.
        return {"highs": 1, "cpsat": threads - 1, "neighborhood": 1}
    second = int(threads > 8 and scip.available())  # no gain on the 8 cores we measured
    if kind == "pure" and threads > 2:
        share = max(1, threads // 2)
        extra = max(1, threads // 8)
        return {
            "highs": threads - share - second, "cpsat": share, "scip": second,
            "neighborhood": extra,
        }  # fmt: skip
    if kind == "lifted" and threads > 2:
        # Flows with fixed charges: cuts matter most, CP-SAT mainly finds solutions.
        share = max(1, threads // 4)
        return {
            "highs": threads - share - second, "cpsat": share, "scip": second,
            "neighborhood": max(1, threads // 4),
        }  # fmt: skip
    helpers = max(1, 3 * threads // 8)
    tree = max(1, threads - helpers + threads // 8 - second)
    return {"highs": tree, "scip": second, "neighborhood": helpers}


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
    done = board.proof == "optimal"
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
