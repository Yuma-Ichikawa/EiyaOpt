"""Problems on graphs that are usually written with one row per edge.

stable: the most valuable set of items without a conflict between any two, and vertex cover.

    maximize  sum w_i x_i   subject to  x_i + x_j <= 1  (or one row per clique)

coloring: the fewest groups such that conflicting items are apart, as in timetables,
frequencies and registers.

    minimize  sum y_c   subject to  sum_c x_vc = 1,   x_uc + x_vc <= y_c

In both, the relaxation is nearly useless: x = 1/2 satisfies every edge, and the groups are
interchangeable. The bounds here come from the graph instead. They use only rows that are
present, so further rows can never make a bound wrong. They can only reject the plan, and then
the general route takes over.
"""

from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter

import numpy as np

from ...matrix import common_step
from ...schema import Problem, Result
from ...verify import dot, verify
from ..solvers import cpsat
from .knapsack import Unsupported
from .packing import _rank

try:
    from eiyaopt import _graph
except ImportError:
    _graph = None

_MAX_VERTICES = 3000
_MAX_ENTRIES = 4_000_000
_SHARE = 0.25  # of the time limit before the general route gets its turn


def _at_most_one(weights, limit) -> bool | None:
    """Whether the row allows one positive entry at most. None if it is some other limit."""
    if len(weights) == 1:
        return True
    low = sorted(weights)
    if low[0] + low[1] > limit:
        return True
    return False if low[-1] + low[-2] <= limit else None


def _packed(adjacency: np.ndarray) -> bytes:
    n = len(adjacency)
    out = np.zeros((n, (n + 63) // 64 * 8), np.uint8)
    bits = np.packbits(adjacency, axis=1, bitorder="little")
    out[:, : bits.shape[1]] = bits
    return out.tobytes()


def _clique(adjacency, weights, seconds):
    weights = np.asarray(weights, np.int64)
    return _graph.clique(len(adjacency), _packed(adjacency), weights.tobytes(), seconds)


@dataclass(frozen=True)
class _Stable:
    names: list[str]
    weights: list[int]
    unit: float
    adjacency: np.ndarray
    flipped: bool


def recognize_stable(p: Problem) -> _Stable | None:
    """Binary variables, and nothing but rows that forbid pairs (or demand one of each pair)."""
    n = len(p.variables)
    if _graph is None or not p.constraints or not 2 <= n <= _MAX_VERTICES:
        return None
    if any(v.kind == "continuous" or (v.lb, v.ub) != (0, 1) for v in p.variables):
        return None
    if sum(len(r.terms) for r in p.constraints) > _MAX_ENTRIES:
        return None
    flipped = p.constraints[0].op == ">="
    names = [v.name for v in p.variables]
    at = {k: i for i, k in enumerate(names)}
    adjacency = np.zeros((n, n), bool)
    for r in p.constraints:
        terms = {k: c for k, c in r.terms.items() if c}
        if r.op != (">=" if flipped else "<=") or not terms or min(terms.values()) <= 0:
            return None
        if flipped:
            # x_u + x_v >= 1 says that at most one of the two is left out.
            if len(terms) != 2 or not 0 < r.rhs <= min(terms.values()):
                return None
        elif r.rhs < max(terms.values()) or not _at_most_one(terms.values(), r.rhs):
            return None
        members = [at[k] for k in terms]
        adjacency[np.ix_(members, members)] = True
    np.fill_diagonal(adjacency, False)
    sign = (1 if p.sense == "max" else -1) * (-1 if flipped else 1)
    values = [sign * p.objective.get(k, 0.0) for k in names]
    step = common_step(values)
    if step is None or max(map(abs, values)) / float(step) * n > 2**53:
        return None
    unit = float(step)
    return _Stable(names, [max(0, round(v / unit)) for v in values], unit, adjacency, flipped)


def run_stable(p: Problem, data: _Stable, deadline: float) -> Result:
    left = deadline - perf_counter()
    other = ~data.adjacency
    np.fill_diagonal(other, False)
    _, members, done = _clique(other, data.weights, max(0.01, _SHARE * left))
    chosen = set(members)
    x = {k: int((i in chosen) != data.flipped) for i, k in enumerate(data.names)}
    if not done:
        raise Unsupported("the search for an independent set used up its time", start=x)
    objective = dot(p.objective, x, p.offset)
    return Result(
        status="optimal",
        engine="stable",
        values=x,
        objective=objective,
        bound=objective,
        gap=0.0,
        message="Found the best independent set",
        details={"method": "clique-search", "vertices": len(data.names)},
    )


@dataclass(frozen=True)
class _Coloring:
    vertices: list[dict[str, str]]  # vertex -> {color: variable}
    colors: list[str]
    adjacency: np.ndarray
    cost: float


def recognize_coloring(p: Problem) -> _Coloring | None:
    """Every vertex picks a color, and the same pairs are apart in every color."""
    if _graph is None or p.sense != "min" or len(p.constraints) < 4:
        return None
    opened = [k for k, c in p.objective.items() if c]
    if len(opened) < 2 or len({p.objective[k] for k in opened}) != 1:
        return None
    cost = p.objective[opened[0]]
    if cost <= 0 or any(v.kind == "continuous" or (v.lb, v.ub) != (0, 1) for v in p.variables):
        return None
    if sum(len(r.terms) for r in p.constraints) > _MAX_ENTRIES:
        return None
    is_color = set(opened)
    picks, conflicts, order = [], [], []
    home: dict[str, str] = {}
    for r in p.constraints:
        sign = -1 if r.op == ">=" else 1
        terms = {k: sign * c for k, c in r.terms.items() if c}
        used = [k for k in terms if k in is_color]
        if not used and r.op != "<=" and r.rhs == 1 and all(c == sign for c in terms.values()):
            picks.append(list(terms))
        elif len(used) == 1 and r.op != "==" and r.rhs == 0 and terms[used[0]] < 0:
            limit = -terms.pop(used[0])
            if not terms or min(terms.values()) <= 0:
                return None
            for k in terms:
                if home.setdefault(k, used[0]) != used[0]:
                    return None
            conflicts.append((terms, limit))
        elif not used and r.op != "==" and terms and min(terms.values()) > 0:
            conflicts.append((terms, sign * r.rhs))
        elif len(used) == 2 and len(terms) == 2 and r.rhs == 0 and r.op != "==":
            if sorted(terms.values()) != [-1, 1]:
                return None
            order.append(tuple(sorted(terms, key=terms.__getitem__)))
        # Any other row can only shrink the set of plans, so the bound remains valid.
    if len(picks) < 2 or len(home) != len(p.variables) - len(opened):
        return None
    vertices, at = [], {}
    for i, group in enumerate(picks):
        places = {}
        for k in group:
            if k not in home or k in at or home[k] in places:
                return None
            places[home[k]] = k
            at[k] = i
        if len(places) != len(opened):
            return None
        vertices.append(places)
    n = len(vertices)
    if len(at) != len(home) or n > _MAX_VERTICES or n * n * len(opened) > 2**28:
        return None
    apart = {c: np.zeros((n, n), bool) for c in opened}
    for terms, limit in conflicts:
        single = _at_most_one(terms.values(), limit)
        if single is None or max(terms.values()) > limit:
            return None
        if single:
            color = {home[k] for k in terms}
            if len(color) != 1:
                return None
            members = [at[k] for k in terms]
            apart[color.pop()][np.ix_(members, members)] = True
    adjacency = apart[opened[0]]
    if not adjacency.any() or any((a != adjacency).any() for a in apart.values()):
        return None
    np.fill_diagonal(adjacency, False)
    ranked = _rank(opened, order)
    return ranked and _Coloring(vertices, ranked, adjacency, cost)


def run_coloring(p: Problem, data: _Coloring, deadline: float, *, threads=0, cancel=None):
    n, a = len(data.vertices), data.adjacency
    now = perf_counter()
    _, clique, _ = _clique(a, np.ones(n), max(0.01, 0.15 * (deadline - now)))
    lower = len(clique)
    seconds = max(0.01, min(0.25 * (deadline - perf_counter()), 0.05 + n * n / 5000))
    used, color = _graph.color(n, _packed(a), lower, seconds, 1)
    if lower > len(data.colors):
        return _no_coloring()
    if used > lower and cpsat.HAS_CPSAT:
        lower, color = _prove(a, clique, color, lower, used, deadline, threads, cancel)
        used = max(color) + 1
    if lower > len(data.colors):
        return _no_coloring()
    if used > len(data.colors):
        raise Unsupported("coloring found no plan within the available colors")
    values = {v.name: 0 for v in p.variables}
    # Rows that rank the colors are usual. Fill the largest groups first in case sizes matter.
    size = np.bincount(color, minlength=used)
    place = {int(c): i for i, c in enumerate(np.argsort(-size, kind="stable"))}
    for v, c in enumerate(color):
        values[data.vertices[v][data.colors[place[c]]]] = 1
        values[data.colors[place[c]]] = 1
    if not verify(p, values).valid:
        raise Unsupported("the model has further rows that the coloring does not satisfy")
    done = used == lower
    # The same arithmetic as the final check, so that both agree to the last digit.
    objective = dot(p.objective, values, p.offset)
    fewer = {name: int(i < lower) for i, name in enumerate(data.colors)}
    bound = dot(p.objective, values | fewer, p.offset)
    return Result(
        status="optimal" if done else "feasible",
        engine="coloring",
        values=values,
        objective=objective,
        bound=bound,
        gap=0.0 if done else abs(objective - bound) / max(1e-10, abs(objective)),
        message="Found a grouping with the fewest groups"
        if done
        else "Found a feasible solution. Optimality is not proven",
        details={"method": "clique-and-tabu", "vertices": n, "clique": len(clique)},
    )


def _no_coloring():
    return Result(status="infeasible", engine="coloring", message="There are too few groups")


def _prove(a, clique, color, lower, used, deadline, threads, cancel):
    """Close the gap with CP-SAT. The clique gets the first colors, which breaks the symmetry."""
    cp_model = cpsat.cp_model
    n = len(a)
    model = cp_model.CpModel()
    fixed = {v: c for c, v in enumerate(clique)}
    k = used - 1  # one color fewer than the best known grouping
    x = [
        [
            model.new_bool_var("")
            if v not in fixed and not any(a[v, u] and d == c for u, d in fixed.items())
            else model.new_constant(int(fixed.get(v) == c))
            for c in range(k)
        ]
        for v in range(n)
    ]
    y = [model.new_constant(1) if c < lower else model.new_bool_var("") for c in range(k)]
    for row in x:
        model.add_exactly_one(row)
    for group in _cover(a):
        for c in range(k):
            model.add_at_most_one([x[v][c] for v in group])
    for c in range(lower, k):
        for v in range(n):
            model.add_implication(x[v][c], y[c])
        if c > lower:
            model.add_implication(y[c], y[c - 1])
    model.minimize(sum(y))
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = threads
    solver.parameters.max_time_in_seconds = max(0.05, deadline - perf_counter())
    with cpsat.stopping(solver, cancel):
        status = solver.solve(model)
    if status == cp_model.INFEASIBLE:
        return used, color
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        color = [next(c for c in range(k) if solver.boolean_value(x[v][c])) for v in range(n)]
        color = np.unique(color, return_inverse=True)[1].tolist()
        lower = max(lower, max(color) + 1 if status == cp_model.OPTIMAL else 0)
    if status != cp_model.OPTIMAL:
        lower = max(lower, min(used, int(np.ceil(solver.best_objective_bound - 1e-6))))
    return lower, color


def _cover(a) -> list[list[int]]:
    """Cliques that contain every edge. One row per clique propagates better than per edge."""
    left = a.copy()
    out = []
    for u in range(len(a)):
        while left[u].any():
            group = [u, int(np.argmax(left[u]))]
            common = a[group[0]] & a[group[1]]
            while common.any():
                gain = (left[group].sum(0) + 1) * common
                w = int(np.argmax(gain))
                group.append(w)
                common &= a[w]
            left[np.ix_(group, group)] = False
            out.append(group)
    return out
