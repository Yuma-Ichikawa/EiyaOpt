"""Exact translation of bounded pure-integer models to OR-Tools CP-SAT.

Coefficients are read as the decimals the user typed and scaled to integers. A model that
cannot be translated without rounding is rejected, so a CP-SAT proof is a proof for the
original model.
"""

from __future__ import annotations

import contextlib
import math
import threading
from fractions import Fraction
from time import perf_counter

from ...matrix import Matrix, rational
from ..rewrite import implied

try:
    from ortools.sat.python import cp_model
except ImportError:
    cp_model = None

HAS_CPSAT = cp_model is not None
_MAX_SCALE = 10**9
_MAX_ACTIVITY = 2**60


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


def _integers(values) -> tuple[list[int], int] | None:
    fractions = [rational(v) for v in values]
    den = math.lcm(*(f.denominator for f in fractions)) if fractions else 1
    if den > _MAX_SCALE:
        return None
    return [int(f * den) for f in fractions], den


class Exact:
    """Integer rows, finite domains and an integer objective, or None from build()."""

    def __init__(self, rows, lo, hi, cost, scale, objective_gcd, *, lifted=False):
        self.rows, self.lo, self.hi = rows, lo, hi
        self.cost, self.scale, self.gcd = cost, scale, objective_gcd
        self.lifted = lifted  # some columns are continuous in the user's model
        self.machines = _machines(rows, lo, hi)
        self.routes = _routes(rows, lo, hi)


def _machines(rows, lo, hi) -> list[list[tuple[int, int]]]:
    """Groups of tasks that never overlap, read from pairs of big-M rows.

        s_i - s_j - M y <= -p_i        (y = 0: i ends before j starts)
        s_j - s_i + M y <= M - p_j     (y = 1: j ends before i starts)

    Each pair is a disjunction for either value of y. Pairs that form a clique share a machine.
    The result is only used to add constraints that these rows already imply.
    """
    # (y, before, after) -> pause that is enforced for y = 0 and for y = 1
    half: dict[tuple[int, int, int], dict[int, int]] = {}
    for index, coef, low, high in rows:
        if len(index) != 3:
            continue
        for sign, limit in ((1, high), (-1, None if low is None else -low)):
            if limit is None:
                continue
            terms = {j: c * sign for j, c in zip(index, coef)}
            binary = [j for j in terms if (lo[j], hi[j]) == (0, 1)]
            if len(binary) != 1:
                continue
            y = binary[0]
            big = terms.pop(y)
            if sorted(terms.values()) != [-1, 1]:
                continue
            before = next(j for j, c in terms.items() if c == 1)
            after = next(j for j, c in terms.items() if c == -1)
            for value in (0, 1):
                pause = big * value - limit  # after >= before + pause
                if pause > 0:
                    sides = half.setdefault((y, before, after), {})
                    sides[value] = max(pause, sides.get(value, 0))
    pairs: dict[tuple[int, int], tuple[int, int]] = {}
    for (y, i, j), first in half.items():
        second = half.get((y, j, i))
        # Whatever y is, one of the two orders must be enforced.
        if i < j and second and set(first) | set(second) == {0, 1}:
            pairs[i, j] = min(first.values()), min(second.values())
    near: dict[int, set[int]] = {}
    for i, j in pairs:
        near.setdefault(i, set()).add(j)
        near.setdefault(j, set()).add(i)
    machines, covered = [], set()
    for i, j in sorted(pairs, key=lambda e: -len(near[e[0]] & near[e[1]])):
        if (i, j) in covered:
            continue
        clique = [i, j]
        for k in sorted(near[i] & near[j], key=lambda v: -len(near[v])):
            if all(k in near[c] for c in clique):
                clique.append(k)
        covered.update((a, b) for a in clique for b in clique)
        lengths = []
        for a in clique:
            pauses = [pairs[a, b][0] if a < b else pairs[b, a][1] for b in clique if b != a]
            lengths.append((a, min(pauses)))
        machines.append(lengths)
    return machines


class Routes:
    """Stops that vehicles visit from a common depot, which is number 0."""

    def __init__(self, arcs, orders):
        self.arcs = arcs  # variable -> (from, to)
        self.orders = orders  # (arc variable, u, v, pause): the arc forces v >= u + pause


def _routes(rows, lo, hi) -> Routes | None:
    """Vehicle routes, read from rows of the Miller, Tucker and Zemlin kind.

        u_i - u_j + M x_ij <= M - p      (x_ij = 1: j comes at least p after i)
        sum_j x_ij = 1,  sum_i x_ij = 1  for every stop

    u may be a load, a time or a position. If p > 0 for every arc between two stops, no closed
    tour can avoid the depot, so the arcs form routes through it. CP-SAT gets this as a routing
    constraint. The rows above already imply it.
    """

    def binary(j):
        return lo[j] == 0 and hi[j] == 1

    found: dict[tuple[int, int, int], int] = {}  # (arc, u, v) -> pause
    degree = []
    for index, coef, low, high in rows:
        if low == high == 1 and len(index) > 1 and all(c == 1 for c in coef):
            if all(map(binary, index)):
                degree.append(index)
            continue
        if not 3 <= len(index) <= 4:
            continue
        for sign, limit in ((1, high), (-1, None if low is None else -low)):
            if limit is None:
                continue
            terms = {j: c * sign for j, c in zip(index, coef, strict=True)}
            ends = [j for j in terms if not binary(j)]
            if len(ends) != 2 or terms[ends[0]] != -terms[ends[1]]:
                continue
            first, second = sorted(ends, key=lambda j: -terms[j])
            scale = terms[first]
            for x in terms.keys() - set(ends):
                others = sum(min(0, c) for j, c in terms.items() if j not in (*ends, x))
                pause = terms[x] + others - limit  # scale * (second - first) >= pause
                if pause > 0:
                    key = x, first, second
                    found[key] = max(-(-pause // scale), found.get(key, 0))
    # Loads and times are separate chains of variables. Any of them can number the stops.
    parent: dict[int, int] = {}

    def root(v):
        while parent.setdefault(v, v) != v:
            v = parent[v]
        return v

    for _, first, second in found:
        parent[root(first)] = root(second)
    orders = [(*key, pause) for key, pause in found.items()]
    for chain in sorted({root(first) for _, first, _ in found}):
        order = {x: (u, v) for x, u, v, _ in orders if root(u) == chain}
        if len(order) == sum(root(u) == chain for _, u, _, _ in orders) >= 6:
            arcs = _circuits(order, degree)
            if arcs:
                return Routes(arcs, orders)
    return None


def _circuits(order, degree) -> dict[int, tuple[int, int]] | None:
    """Name the stops and check that every one is entered and left exactly once."""
    leaves: dict[int, int] = {}  # row -> the stop that all its arcs leave
    enters: dict[int, int] = {}
    for r, index in enumerate(degree):
        arcs = [order[x] for x in index if x in order]
        tails, heads = {a[0] for a in arcs}, {a[1] for a in arcs}
        if len(tails) == 1 and len(heads) > 1:
            leaves[r] = tails.pop()
        elif len(heads) == 1 and len(tails) > 1:
            enters[r] = heads.pop()
    stops = sorted({s for a in order.values() for s in a[:2]})
    if sorted(leaves.values()) != stops or sorted(enters.values()) != stops:
        return None
    number = {s: i + 1 for i, s in enumerate(stops)}
    start: dict[int, int] = {}
    end: dict[int, int] = {}
    for table, role in ((leaves, start), (enters, end)):
        for r, stop in table.items():
            for x in degree[r]:
                if x in role:
                    return None
                role[x] = number[stop]
    arcs = {}
    for x in start.keys() | end.keys():
        arc = start.get(x, 0), end.get(x, 0)
        if 0 not in arc and (x not in order or arc != (number[order[x][0]], number[order[x][1]])):
            return None  # two stops without an order between them could close a tour
        arcs[x] = arc
    if len(set(arcs.values())) != len(arcs):
        return None
    return arcs


def _tighten(rows, lo, hi, deadline):
    """Bound propagation. Return False once a row is provably infeasible."""
    for _ in range(12):
        changed = False
        for index, coef, low, high in rows:
            if perf_counter() >= deadline:
                return True
            for sign, limit in ((1, high), (-1, None if low is None else -low)):
                if limit is None:
                    continue
                # sum(sign * a * x) <= limit
                total, open_at = 0, -1
                for j, a in zip(index, coef):
                    end = lo[j] if a * sign > 0 else hi[j]
                    if end is None:
                        if open_at != -1:
                            open_at = -2
                            break
                        open_at = j
                    else:
                        total += a * sign * end
                if open_at == -2:
                    continue
                if open_at == -1 and total > limit:
                    return False
                for j, a in zip(index, coef):
                    if open_at not in (-1, j):
                        continue
                    c = a * sign
                    end = lo[j] if c > 0 else hi[j]
                    rest = limit - (total if open_at == j else total - c * end)
                    if c > 0:
                        bound = rest // c
                        if hi[j] is None or bound < hi[j]:
                            hi[j], changed = bound, True
                    else:
                        bound = -(rest // -c)
                        if lo[j] is None or bound > lo[j]:
                            lo[j], changed = bound, True
                    if lo[j] is not None and hi[j] is not None and lo[j] > hi[j]:
                        return False
                    if open_at == -1 and changed:
                        # The row activity is stale after any update of its own bounds.
                        total = sum(
                            (b * sign) * (lo[k] if b * sign > 0 else hi[k])
                            for k, b in zip(index, coef)
                        )
        if not changed:
            break
    return True


def build(m: Matrix, deadline: float) -> Exact | str | None:
    """Return the exact model, 'infeasible', or None if it does not apply."""
    if not HAS_CPSAT or m.a.nnz > 3_000_000:
        return None
    box = implied.detect(m)
    if box is None:
        return None
    lo = [None if math.isinf(v) else math.ceil(v) for v in box[0]]
    hi = [None if math.isinf(v) else math.floor(v) for v in box[1]]
    rows = []
    a = m.a
    for i in range(a.shape[0]):
        if i % 512 == 0 and perf_counter() >= deadline:
            return None
        s, e = a.indptr[i], a.indptr[i + 1]
        sides = [v for v in (m.lower[i], m.upper[i]) if math.isfinite(v)]
        scaled = _integers([*a.data[s:e].tolist(), *map(float, sides)])
        if scaled is None:
            return None
        numbers, _ = scaled
        coef, limits = numbers[: e - s], numbers[e - s :]
        g = math.gcd(*coef) or 1
        low = high = None
        if math.isfinite(m.lower[i]):
            low = -(-limits[0] // g)
        if math.isfinite(m.upper[i]):
            high = limits[-1] // g
        if low is not None and high is not None and low > high:
            return "infeasible"
        rows.append((a.indices[s:e].tolist(), [c // g for c in coef], low, high))
    if any(a is None or b is None for a, b in zip(lo, hi)) and not _tighten(
        rows, lo, hi, deadline
    ):
        return "infeasible"
    if any(v is None or abs(v) > 2**45 for v in (*lo, *hi)):
        return None
    if any(a > b for a, b in zip(lo, hi)):
        return "infeasible"
    size = [max(abs(a), abs(b)) for a, b in zip(lo, hi)]
    for index, coef, low, high in rows:
        if sum(abs(c) * size[j] for j, c in zip(index, coef)) > _MAX_ACTIVITY:
            return None
        if any(v is not None and abs(v) > _MAX_ACTIVITY for v in (low, high)):
            return None
    scaled = _integers((m.cost * m.sign).tolist())
    if scaled is None:
        return None
    cost, den = scaled
    g = math.gcd(*cost) or 1
    if sum(abs(c // g) * s for c, s in zip(cost, size)) > _MAX_ACTIVITY:
        return None
    return Exact(rows, lo, hi, [c // g for c in cost], den, g, lifted=not m.integral.all())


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
