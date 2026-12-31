"""CP-SAT as a member of the race."""

from __future__ import annotations

import contextlib
import threading
from fractions import Fraction
from time import perf_counter

from ....matrix import Matrix
from .translate import Exact

try:
    from ortools.sat.python import cp_model
except ImportError:
    cp_model = None


@contextlib.contextmanager
def stopping(solver, cancel):
    """Stop the search once the event is set."""
    done = threading.Event()

    def watch():
        while not done.wait(0.05):
            if cancel.is_set():
                solver.stop_search()

    if cancel is not None:
        threading.Thread(target=watch, daemon=True).start()
    try:
        yield
    finally:
        done.set()


def compete(m: Matrix, exact: Exact, board, *, threads: int, seed: int, deadline: float):
    """Search until the board is settled. Every solution and bound is reported to it."""
    model = cp_model.CpModel()
    x = [model.new_int_var(a, b, "") for a, b in zip(exact.lo, exact.hi)]
    expression = cp_model.LinearExpr.weighted_sum
    for index, coef, low, high in exact.rows:
        if not index:
            if (low or 0) > 0 or (high is not None and high < 0):
                return board.infeasible("cpsat")
            continue
        model.add_linear_constraint(
            expression([x[j] for j in index], coef),
            cp_model.INT_MIN if low is None else low,
            cp_model.INT_MAX if high is None else high,
        )
    for tasks in exact.machines:
        model.add_no_overlap(
            [model.new_fixed_size_interval_var(x[j], length, "") for j, length in tasks]
        )
    if exact.routes:
        model.add_multiple_circuit([(i, j, x[k]) for k, (i, j) in exact.routes.arcs.items()])
        for k, before, after, pause in exact.routes.orders:
            model.add(x[after] - x[before] >= pause).only_enforce_if(x[k])
    used = [j for j, c in enumerate(exact.cost) if c]
    if used:
        model.minimize(expression([x[j] for j in used], [exact.cost[j] for j in used]))
    start = board.incumbent()
    if start is not None:
        for var, value in zip(x, start):
            model.add_hint(var, round(value))
    unit = Fraction(exact.gcd, exact.scale)
    base = m.sign * m.offset
    if exact.lifted and not m.step:
        # Some optimal solution is integral, so the optimal value lies on this grid.
        m.step = float(unit)

    def in_user_units(value: float) -> float:
        return float(Fraction(value) * unit) + base

    class Watch(cp_model.CpSolverSolutionCallback):
        def on_solution_callback(self):
            board.offer([self.value(v) for v in x], "cpsat")
            if board.stop.is_set():
                self.stop_search()

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = threads
    solver.parameters.random_seed = seed
    solver.parameters.max_time_in_seconds = max(0.01, deadline - perf_counter())
    if used:
        solver.best_bound_callback = lambda v: board.push_bound(in_user_units(v), "cpsat")
    release = board.on_stop(solver.stop_search)
    try:
        status = solver.solve(model, Watch())
    finally:
        release()
    if status == cp_model.INFEASIBLE:
        board.infeasible("cpsat")
    elif status == cp_model.OPTIMAL:
        board.offer([solver.value(v) for v in x], "cpsat")
        board.push_bound(in_user_units(solver.objective_value) if used else base, "cpsat")
