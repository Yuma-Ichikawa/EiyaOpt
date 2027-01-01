"""Choose a few, and how much of each: convex quadratic goals with on/off decisions.

Portfolios with a limited number of positions, regression on a few variables and index tracking
have this form. The native search bounds such models far better than a general relaxation. This
module finds the pairs of an amount and its switch, and scales the data.
"""

from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass
from time import perf_counter

import numpy as np

from ...schema import Options, Problem, Result
from ...verify import evaluate, verify
from .. import view
from ..rewrite import squares

try:
    from eiyaopt import _selection
except ImportError:
    _selection = None

_MOST_PAIRS = 1500
_MOST_ROWS = 1500
TOLERANCE = 1e-6


@dataclass
class Selection:
    """Pairs (amount, switch). Either may be missing: None stands for always on, or no amount."""

    pairs: list[tuple[str | None, str | None]]
    low: np.ndarray
    high: np.ndarray
    state: np.ndarray  # 1: on, 0: off, -1: open
    form: np.ndarray  # the quadratic form over the amounts
    rows: list


def _switches(p: Problem) -> tuple[dict, set[str]]:
    """Per amount: {switch: (low, high)} while it is on, and the rows that say so."""
    kinds = {v.name: v for v in p.variables}
    sides: dict[str, dict[str, dict[int, float]]] = {}
    used: dict[tuple[str, str], list[str]] = {}
    for r in p.constraints:
        terms = {k: c for k, c in r.terms.items() if c}
        if r.rhs or len(terms) != 2 or r.op == "==":
            continue
        for x, z in (terms, reversed(terms)):
            if kinds[z].kind == "binary" and kinds[x].kind == "continuous":
                side = 1 if (terms[x] > 0) == (r.op == "<=") else -1
                limits = sides.setdefault(x, {}).setdefault(z, {})
                value = -terms[z] / terms[x]
                known = limits.get(side)
                limits[side] = value if known is None else side * min(side * known, side * value)
                used.setdefault((x, z), []).append(r.name)
    out: dict[str, dict[str, tuple[float, float]]] = {}
    for x, switches in sides.items():
        for z, limits in switches.items():
            low = limits.get(-1, 0.0 if kinds[x].lb == 0 else None)
            high = limits.get(1, 0.0 if kinds[x].ub == 0 else None)
            if low is not None and high is not None and low <= high:
                out.setdefault(x, {})[z] = low, high
    return out, used


def _ranges(p: Problem) -> dict[str, tuple[float, float]]:
    """Limits of the variables, with what the rows imply for them."""
    box = {
        v.name: [-math.inf if v.lb is None else v.lb, math.inf if v.ub is None else v.ub]
        for v in p.variables
    }
    for _ in range(4):
        for r in p.constraints:
            for sign in ((1,), (-1,), (1, -1))[("<=", ">=", "==").index(r.op)]:
                least = {}
                for k, c in r.terms.items():
                    c *= sign
                    if c:
                        least[k] = c * (box[k][0] if c > 0 else box[k][1])
                open_ = [k for k, v in least.items() if not math.isfinite(v)]
                if len(open_) > 1:
                    continue
                total = math.fsum(v for v in least.values() if math.isfinite(v))
                for k in open_ or least:
                    c = r.terms[k] * sign
                    rest = total if open_ else total - least[k]
                    limit = (r.rhs * sign - rest) / c
                    if c > 0:
                        box[k][1] = min(box[k][1], limit)
                    else:
                        box[k][0] = max(box[k][0], limit)
    return {k: (a, b) for k, (a, b) in box.items()}


def _decided(limits: tuple[float, float]) -> int:
    """1 or 0 if the limits of a yes/no decision leave one value, otherwise -1."""
    low, high = limits
    return 1 if low > 1e-6 else 0 if high < 1 - 1e-6 else -1


def recognize(p: Problem) -> Selection | None:
    if _selection is None or not p.quadratic or p.definitions:
        return None
    kinds = {v.name: v.kind for v in p.variables}
    if any(k == "integer" for k in kinds.values()) or "binary" not in kinds.values():
        return None
    if len(kinds) > 2 * _MOST_PAIRS or any(
        kinds[k] == "binary" for q in p.quadratic for k in (q.a, q.b)
    ):
        return None
    sign = 1.0 if p.sense == "min" else -1.0
    switches, used = _switches(p)
    square = {q.a: sign * q.c for q in p.quadratic if q.a == q.b}
    amounts = [k for k, kind in kinds.items() if kind == "continuous"]
    taken: dict[str, str] = {}
    for x in sorted(switches, key=lambda k: -square.get(k, 0.0)):  # large squares gain most
        z = next((z for z in switches[x] if z not in taken), None)
        if z is not None:
            taken[z] = x
    of = {x: z for z, x in taken.items()}
    if not of:
        return None
    pairs: list[tuple[str | None, str | None]] = [(x, of.get(x)) for x in amounts]
    pairs += [(None, k) for k, kind in kinds.items() if kind == "binary" and k not in taken]
    gone = {name for z, x in taken.items() for name in used[x, z]}
    rows = [r for r in p.constraints if r.name not in gone]
    if len(pairs) > _MOST_PAIRS or len(rows) > _MOST_ROWS:
        return None
    box = _ranges(p)
    low, high = np.zeros(len(pairs)), np.zeros(len(pairs))
    for i, (x, z) in enumerate(pairs):
        if x is None:
            continue
        low[i], high[i] = box[x]
        if z is not None:
            a, b = switches[x][z]
            low[i], high[i] = (
                max(a, low[i] if low[i] > 0 else a),
                min(b, high[i] if high[i] < 0 else b),
            )
            # Limits of the amount itself hold as well while it is on.
            low[i], high[i] = max(low[i], box[x][0]), min(high[i], box[x][1])
    if not (np.isfinite(low).all() and np.isfinite(high).all()):
        return None
    state = np.array([1 if z is None else _decided(box[z]) for _, z in pairs], np.int8)
    for i in np.flatnonzero(low > high + 1e-12):  # being on would break a limit
        if state[i] == 1:
            return None
        state[i] = low[i] = high[i] = 0
    high = np.maximum(low, high)
    at = {x: i for i, (x, _) in enumerate(pairs) if x is not None}
    form = np.zeros((len(pairs), len(pairs)))
    for q in p.quadratic:
        form[at[q.a], at[q.b]] += sign * q.c / 2
        form[at[q.b], at[q.a]] += sign * q.c / 2
    spectrum = np.linalg.eigvalsh(form[np.ix_(list(at.values()), list(at.values()))])
    if spectrum[0] < -1e-9 * max(1e-300, spectrum[-1]):
        return None
    return Selection(pairs, low, high, state, form, rows)


class _Scaled:
    """The arrays of the native search, in units in which amounts and costs are near one."""

    def __init__(self, p: Problem, s: Selection):
        self.p, self.s = p, s
        n, m = len(s.pairs), len(s.rows)
        sign = self.sign = 1.0 if p.sense == "min" else -1.0
        self.size = size = np.maximum(np.abs(s.low), np.abs(s.high))
        size[size == 0] = 1.0
        q = s.form * np.outer(size, size)
        cx = np.array([sign * p.objective.get(x, 0.0) for x, _ in s.pairs]) * size
        cz = np.array([sign * p.objective.get(z, 0.0) for _, z in s.pairs])
        self.unit = unit = max(1e-300, float(np.diag(q).mean() + np.abs(cx).mean()))
        self.q, self.cx, self.cz = q / unit, cx / unit, cz / unit
        self.low, self.high = s.low / size, s.high / size
        self.state = s.state
        switched = [i for i, (x, z) in enumerate(s.pairs) if x is not None and z is not None]
        self.alone = np.zeros(n)
        for i, d in squares.separable(self.q, switched).items():
            self.alone[i] = d
        x_at = {x: i for i, (x, _) in enumerate(s.pairs) if x is not None}
        z_at = {z: n + i for i, (_, z) in enumerate(s.pairs) if z is not None}
        self.rows = np.zeros((m, 2 * n))
        self.lo, self.hi = np.full(m, -math.inf), np.full(m, math.inf)
        for i, r in enumerate(s.rows):
            for k, c in r.terms.items():
                j = x_at.get(k, z_at.get(k))
                self.rows[i, j] = c * (size[j] if j < n else 1.0)
            scale = np.abs(self.rows[i]).max(initial=0.0) or 1.0
            self.rows[i] /= scale
            if r.op != ">=":
                self.hi[i] = r.rhs / scale
            if r.op != "<=":
                self.lo[i] = r.rhs / scale

    def start(self, threads, seed, seconds, gap, draw):
        rest = self.q - np.diag(self.alone)
        return _selection.start(
            len(self.size), len(self.lo), np.ascontiguousarray(rest), self.alone, self.cx, self.cz,
            self.low, self.high, self.state, np.ascontiguousarray(self.rows), self.lo, self.hi,
            threads, seed % 2**63, max(0.01, seconds), gap,
            self.sign * self.p.offset / self.unit, draw,
        )  # fmt: skip

    def values(self, x, z) -> dict[str, int | float]:
        out: dict[str, int | float] = {}
        for i, (amount, switch) in enumerate(self.s.pairs):
            if switch is not None:
                out[switch] = int(z[i])
            if amount is not None:
                v = float(x[i] * self.size[i])
                out[amount] = min(max(v, self.s.low[i]), self.s.high[i]) if z[i] else 0.0
        return {v.name: out[v.name] for v in self.p.variables}

    def value(self, inner: float) -> float:
        """The goal in the units of the model."""
        return self.sign * inner * self.unit + self.p.offset


def run(p: Problem, s: Selection, o: Options, deadline: float, *, start, cancel=None, emit=None,
        on_view=None) -> Result:  # fmt: skip
    data = _Scaled(p, s)
    gap = max(TOLERANCE, o.relative_gap)
    threads = o.threads or min(8, os.cpu_count() or 1)
    handle = data.start(threads, o.seed, deadline - perf_counter(), gap, on_view is not None)
    tree = view.Tree(on_view, start) if on_view else None
    best, trace, last = None, [], (None, None)
    pause = 0.001
    try:
        while True:
            news = _selection.poll(handle)
            for _, x, z in news["found"]:
                values = data.values(np.frombuffer(x), np.frombuffer(z, np.int8))
                if verify(p, values).valid:
                    best = values
            bound = data.value(news["bound"]) if abs(news["bound"]) < 1e100 else None
            value = None if best is None else evaluate(p, best)
            if (value, bound) != last:
                last = value, bound
                known = value is not None and bound is not None
                point = {
                    "t": round(perf_counter() - start, 4), "objective": value, "bound": bound,
                    "gap": abs(value - bound) / max(1e-9, abs(value)) if known else None,
                    "source": "eiya",
                }  # fmt: skip
                trace.append(point)
                if emit:
                    emit(point)
            if tree is not None:
                for number, parent, depth, low, state in news["drawn"]:
                    shown = data.value(low) if abs(low) < 1e100 else None
                    tree.node(number, max(0, parent), depth, shown, state)
                tree.stats = {"total": news["nodes"], "open": news["open"], "cuts": 0}
                tree.flush(news["finished"])
            if news["finished"]:
                break
            if cancel is not None and cancel.is_set() or perf_counter() > deadline + 1:
                _selection.stop(handle)
            time.sleep(pause)
            pause = min(0.02, 1.3 * pause)
    finally:
        _selection.stop(handle)
    if len(trace) > 400:
        trace = trace[:200] + trace[-200:]
    details = {
        "trace": trace,
        "nodes": news["nodes"],
        "method": "perspective",
        "pairs": len(s.pairs),
    }
    complete = news["exhausted"] and not news["unproven"]
    if best is None:
        done = complete
        return Result(
            engine="selection", status="infeasible" if done else "limit", details=details,
            message="No feasible solution exists" if done
            else "No feasible solution was found within the time limit",
        )  # fmt: skip
    value = evaluate(p, best)
    # The gap counts in the units of the model, with its constant.
    done = complete or abs(value - bound) <= max(1e-9, gap * abs(value))
    return Result(
        engine="selection", status="optimal" if done else "feasible", values=best, objective=value,
        bound=value if done else bound, details=details,
        gap=0.0 if done else abs(value - bound) / max(1e-9, abs(value)),
        message="Found the optimal solution" if done
        else "Found a feasible solution. Optimality is not proven",
    )  # fmt: skip
