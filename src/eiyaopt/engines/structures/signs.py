"""Yes/no decisions with products in the goal, proven by semidefinite bounds.

Linear programs are weak for such models: they need a variable per product. Here the decisions
are signs, and the limit of a whole matrix of products is a semidefinite program with triangle
inequalities. A few branches usually finish the proof. Maximum cut is the best known case.

Rows that are equations, conflicts or small budgets become penalties. For any penalty the search
gives a limit for the original model as well, since plans pay nothing. If the best point pays
nothing either, it is the best plan. Otherwise the penalty was too small, and grows.
"""

from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass
from time import perf_counter

import numpy as np

from ...matrix import common_step
from ...schema import Options, Problem, Result
from ...verify import evaluate, verify
from .. import view

try:
    from eiyaopt import _spins
except ImportError:
    _spins = None

MOST = 400  # decisions, with the slack of budgets
_CLOSE = 1e-7  # relative distance that counts as proven, without a common unit
_SLACK = 31  # the largest room of a budget that gets slack decisions


@dataclass
class Signs:
    """Maximize constant + linear x + x'Qx - penalty * (p0 + p1 x + x'P x), where the last part
    is zero for plans and at least one for everything else."""

    n: int  # decisions of the model. The others are slack
    linear: np.ndarray
    products: np.ndarray  # symmetric, zeros on the diagonal
    rows: int
    p0: float
    p1: np.ndarray
    p2: np.ndarray
    unit: float


def available() -> bool:
    return _spins is not None


def recognize(p: Problem) -> Signs | None:
    """Products of binary variables, and rows that penalties can express exactly."""
    if _spins is None or not p.quadratic or p.definitions or len(p.variables) > MOST:
        return None
    if any(v.kind != "binary" or v.lb != 0 or v.ub != 1 for v in p.variables):
        return None
    index = {v.name: i for i, v in enumerate(p.variables)}
    n, sign = len(index), 1.0 if p.sense == "max" else -1.0
    penalties = []
    size = n
    for r in p.constraints:
        found = _penalty({index[k]: c for k, c in r.terms.items() if c}, r.op, r.rhs, size)
        if found is None:
            return None
        size += found[1]
        penalties.append(found[0])
    if size > MOST:
        return None
    linear, products = np.zeros(size), np.zeros((size, size))
    for k, c in p.objective.items():
        linear[index[k]] += sign * c
    for q in p.quadratic:
        i, j = index[q.a], index[q.b]
        if i == j:
            linear[i] += sign * q.c
        else:
            products[i, j] += 0.5 * sign * q.c
            products[j, i] += 0.5 * sign * q.c
    step = common_step([c for c in (*linear.tolist(), *(2 * products).ravel().tolist()) if c])
    p0, p1, p2 = 0.0, np.zeros(size), np.zeros((size, size))
    for constant, ones, pairs in penalties:
        p0 += constant
        for i, c in ones.items():
            p1[i] += c
        for (i, j), c in pairs.items():
            p2[i, j] += 0.5 * c
            p2[j, i] += 0.5 * c
    return Signs(n, linear, products, len(penalties), p0, p1, p2, float(step) if step else 0.0)


def _penalty(terms: dict[int, float], op: str, rhs: float, size: int):
    """A quadratic form that is 0 if the row holds and at least 1 otherwise, and the number of
    slack decisions it needs, which are numbered from `size`."""
    if op == ">=":
        terms, rhs = {i: -c for i, c in terms.items()}, -rhs
    step = common_step([*terms.values(), *([rhs] if op == "==" and rhs else [])])
    if not terms or not step:
        return None
    a = {i: round(c / float(step)) for i, c in terms.items()}
    b = rhs / float(step)
    if op == "==":
        b = round(b)
        slack = []
    else:
        b = math.floor(b + 1e-9)
        low, high = sum(min(c, 0) for c in a.values()), sum(max(c, 0) for c in a.values())
        if high <= b:
            return (0.0, {}, {}), 0
        if b < low:
            return None
        if high - b == 1 and len(a) == 2:
            # Only one combination of two decisions is ruled out: a product says so.
            (i, c), (j, d) = a.items()
            x, y = (1, 0) if c > 0 else (-1, 1), (1, 0) if d > 0 else (-1, 1)
            ones = {i: x[0] * y[1], j: y[0] * x[1]}
            return (x[1] * y[1], ones, {(min(i, j), max(i, j)): x[0] * y[0]}), 0
        if b == 1 and low == 0 and set(a.values()) == {1}:  # at most one
            order = sorted(a)
            return (
                0.0,
                {},
                {(i, j): 1.0 for q, i in enumerate(order) for j in order[q + 1 :]},
            ), 0
        room = b - low
        if room > _SLACK:
            return None
        slack, part = [], 1
        while room > 0:
            slack.append(min(part, room))
            room -= slack[-1]
            part *= 2
        a |= {size + q: c for q, c in enumerate(slack)}
    if max(map(abs, a.values())) > 1000:
        return None
    order = sorted(a)
    ones = {i: float(a[i] ** 2 - 2 * b * a[i]) for i in order}
    pairs = {(i, j): 2.0 * a[i] * a[j] for q, i in enumerate(order) for j in order[q + 1 :]}
    return (float(b * b), ones, pairs), len(slack)


def _matrix(s: Signs, penalty: float, constant: float):
    """The same function of signs, where the first one stands for yes."""
    l, q = s.linear - penalty * s.p1, s.products - penalty * s.p2
    n = len(l)
    c = np.zeros((n + 1, n + 1))
    c[1:, 1:] = q / 4
    c[0, 1:] = c[1:, 0] = (l / 2 + q.sum(axis=1) / 2) / 2
    return c, constant - penalty * s.p0 + l.sum() / 2 + q.sum() / 4


def _first(s: Signs) -> float:
    """A penalty that outweighs what a single decision can gain."""
    if not s.rows:
        return 0.0
    most = float((np.abs(s.linear) + 2 * np.abs(s.products).sum(axis=1)).max())
    return max(s.unit, _up(0.7 * most, s.unit))


def _up(x: float, unit: float) -> float:
    return math.ceil(x / unit - 1e-9) * unit if unit else x


def run(p: Problem, s: Signs, o: Options, deadline: float, *, start, cancel=None, emit=None,
        on_view=None, begin=None) -> Result:  # fmt: skip
    sign = 1.0 if p.sense == "max" else -1.0
    constant = sign * p.offset
    threads = o.threads or min(8, os.cpu_count() or 1)
    tree = view.Tree(on_view, start) if on_view else None
    names = [v.name for v in p.variables]
    lowest = constant + float(np.minimum(s.linear, 0).sum() + np.minimum(s.products, 0).sum())
    penalty, trace, nodes = _first(s), [], 0
    best, value, limit = None, -math.inf, math.inf
    if begin is not None:
        best = {k: round(begin[k]) for k in names}
        value = sign * evaluate(p, best)
    last = (None, None)
    handle = None
    status = "open"

    def tell():
        nonlocal last
        known = math.isfinite(value) and math.isfinite(limit)
        now = (
            sign * value if math.isfinite(value) else None,
            sign * limit if math.isfinite(limit) else None,
        )
        if now == last or now[0] is None:
            return
        last = now
        point = {"t": round(perf_counter() - start, 4), "objective": now[0], "bound": now[1],
                 "gap": abs(value - limit) / max(1e-10, abs(value)) if known else None,
                 "source": "semidefinite"}  # fmt: skip
        trace.append(point)
        if emit:
            emit(point)

    try:
        while status == "open":
            c, k = _matrix(s, penalty, constant)
            handle = _spins.start(
                len(c), np.ascontiguousarray(c), k, _signs(s, best, names), threads, o.seed,
                max(0.01, deadline - perf_counter()), s.unit, max(_CLOSE, o.relative_gap),
                bool(s.rows), on_view is not None,
            )  # fmt: skip
            if tree is not None and nodes:
                tree.restart()
            status, pause, broken = "running", 0.001, False
            while status == "running":
                news = _spins.poll(handle)
                for v, raw in news["found"]:
                    x = np.frombuffer(raw, np.int8)
                    x = (x[1:] * x[0] > 0)[: s.n]
                    values = {k: int(b) for k, b in zip(names, x, strict=True)}
                    broken = bool(s.rows) and not verify(p, values).valid
                    if broken:
                        broken = v > value + 1e-9 * max(1.0, abs(v))
                    elif v > value + 1e-12 * max(1.0, abs(v)):
                        best, value = values, sign * evaluate(p, values)
                limit = min(limit, max(news["bound"], value))
                tell()
                if tree is not None:
                    for number, parent, depth, high, state in news["drawn"]:
                        tree.node(number, parent, depth, sign * min(high, 1e300), state)
                    tree.stats = {"total": nodes + news["nodes"], "open": news["open"], "cuts": 0}
                    tree.flush(news["finished"])
                if broken and (news["nodes"] or news["finished"]):
                    # Breaking a row pays, so the penalty is too small.
                    status, penalty = "open", _up(3 * penalty, s.unit)
                    if limit < lowest - 1e-6 * max(1.0, abs(lowest)):
                        status = "impossible"
                    break
                if news["finished"]:
                    status = "done" if news["exhausted"] else "late"
                    if limit < lowest - 1e-6 * max(1.0, abs(lowest)):
                        status = "impossible"
                elif cancel is not None and cancel.is_set() or perf_counter() > deadline + 1:
                    _spins.stop(handle)
                time.sleep(pause)
                pause = min(0.02, 1.3 * pause)
            _spins.stop(handle)
            nodes += news["nodes"]
            if perf_counter() > deadline or cancel is not None and cancel.is_set():
                status = "late" if status == "open" else status
    finally:
        if handle is not None:
            _spins.stop(handle)
    details = {"trace": trace[:200] + trace[200:][-200:], "nodes": nodes, "products": len(p.quadratic),
               "method": "branch and bound"}  # fmt: skip
    if status == "impossible":
        return Result(status="infeasible", engine="semidefinite", details=details,
                      message="No feasible solution exists")  # fmt: skip
    # A search that is stopped at once may have nothing yet. There still is a plan, and a limit.
    highest = constant + float(np.maximum(s.linear, 0).sum() + np.maximum(s.products, 0).sum())
    limit = min(limit, highest)
    if best is None and (best := _simple(p, s, names)) is not None:
        value, status = sign * evaluate(p, best), "late"
    if best is None:
        return Result(status="limit", engine="semidefinite", details=details,
                      message="No feasible solution was found within the time limit")  # fmt: skip
    objective = evaluate(p, best)
    done = status == "done" or limit <= value + 1e-9 * max(1.0, abs(value))
    return Result(
        status="optimal" if done else "feasible", engine="semidefinite", values=best,
        objective=objective, bound=objective if done else sign * limit if math.isfinite(limit) else None,
        gap=0.0 if done else abs(value - limit) / max(1e-10, abs(value)) if math.isfinite(limit) else None,
        details=details,
        message="Found the optimal solution" if done
        else "Found a feasible solution. Optimality is not proven",
    )  # fmt: skip


def _simple(p: Problem, s: Signs, names) -> dict[str, int] | None:
    """A plan by the simplest means. It starts with no everywhere and, if there are no rows,
    changes the decision that helps most until none does."""
    x = np.zeros(s.n, bool)
    if s.rows:
        nothing = dict.fromkeys(names, 0)
        return nothing if verify(p, nothing).valid else None
    gain = s.linear.copy()  # of a yes, given all others
    for _ in range(4 * s.n):
        change = np.where(x, -gain, gain)
        i = int(change.argmax())
        if change[i] <= 1e-12:
            break
        gain += (-2 if x[i] else 2) * s.products[:, i]
        x[i] = not x[i]
    return {k: int(b) for k, b in zip(names, x, strict=True)}


def _signs(s: Signs, best, names) -> bytes:
    """A known plan as signs. Slack decisions are left to the search."""
    if best is None or len(s.linear) > s.n:
        return b""
    return bytes(np.array([1, *(1 if best[k] else -1 for k in names)], np.int8))
