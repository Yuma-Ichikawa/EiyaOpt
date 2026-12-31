"""`milp` and `linprog` with the arguments of scipy.optimize."""

from __future__ import annotations

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, OptimizeResult

from ..model import Model
from ..schema import Result

_STATUS = {"optimal": 0, "feasible": 1, "limit": 1, "infeasible": 2, "unbounded": 3}


def _answer(r: Result, x, n: int) -> OptimizeResult:
    point = r[x] if r.values else None
    return OptimizeResult(
        x=point,
        fun=r.objective,
        success=r.status == "optimal",
        status=_STATUS.get(r.status, 4),
        message=r.message or r.status,
        mip_gap=r.gap,
        mip_dual_bound=r.bound,
        mip_node_count=r.details.get("nodes"),
        result=r,
    )


def _add(m: Model, matrix, low, high, x, label: str):
    count = matrix.shape[0]
    low = np.broadcast_to(np.asarray(low, dtype=float), (count,))
    high = np.broadcast_to(np.asarray(high, dtype=float), (count,))
    for i, side in enumerate(matrix @ x):
        if side.is_number:
            if not low[i] <= side.constant <= high[i]:
                m.add(0 * x[0] >= 1, f"{label}[{i}]")
        elif low[i] == high[i]:
            m.add(side == float(low[i]), f"{label}[{i}]")
        else:
            if np.isfinite(high[i]):
                m.add(side <= float(high[i]), f"{label}[{i}]")
            if np.isfinite(low[i]):
                m.add(side >= float(low[i]), f"{label}[{i}]" + "#lb" * bool(np.isfinite(high[i])))


def _matrix(a, n: int):
    a = a if hasattr(a, "tocsr") else np.atleast_2d(np.asarray(a, dtype=float))
    if a.shape[1] != n:
        raise ValueError(f"The matrix has {a.shape[1]} columns for {n} decisions")
    return a


def _decide(m: Model, c, integrality, low, high):
    n = len(c)
    whole = np.broadcast_to(np.asarray(0 if integrality is None else integrality), (n,))
    if not np.isin(whole, (0, 1)).all():
        raise ValueError("Only continuous (0) and integer (1) decisions are supported")
    low = np.broadcast_to(np.asarray(low, dtype=float), (n,))
    high = np.broadcast_to(np.asarray(high, dtype=float), (n,))
    from ..arrays import Array

    items = np.empty(n, dtype=object)
    for j in range(n):
        ends = [float(b) if np.isfinite(b) else None for b in (low[j], high[j])]
        kind = "integer" if whole[j] else "continuous"
        if whole[j]:
            ends = [None if ends[0] is None else float(np.ceil(ends[0])),
                    None if ends[1] is None else float(np.floor(ends[1]))]  # fmt: skip
        items[j] = m.var(f"x[{j}]", kind, lb=ends[0], ub=ends[1])
    return Array(items)


def milp(
    c, *, integrality=None, bounds=None, constraints=None, options=None, **more
) -> OptimizeResult:
    """scipy.optimize.milp, solved by EiyaOpt. The complete answer is in `.result`."""
    options = dict(options or {})
    c = np.atleast_1d(np.asarray(c, dtype=float))
    m = Model("milp")
    if bounds is not None and not isinstance(bounds, Bounds):
        bounds = Bounds(*bounds)
    low, high = (0, np.inf) if bounds is None else (bounds.lb, bounds.ub)
    x = _decide(m, c, integrality, low, high)
    if constraints is None:
        constraints = []
    elif isinstance(constraints, LinearConstraint) or not isinstance(constraints[0], (
        LinearConstraint, tuple, list
    )):  # fmt: skip
        constraints = [constraints]
    for i, rule in enumerate(constraints):
        rule = rule if isinstance(rule, LinearConstraint) else LinearConstraint(*rule)
        _add(m, _matrix(rule.A, len(c)), rule.lb, rule.ub, x, f"row{i}")
    m.minimize(c @ x)
    more.setdefault("time_limit", options.get("time_limit", 30))
    more.setdefault("relative_gap", options.get("mip_rel_gap", 0))
    return _answer(m.solve(**more), x, len(c))


def linprog(
    c, A_ub=None, b_ub=None, A_eq=None, b_eq=None, bounds=(0, None), method=None,
    integrality=None, **more,
) -> OptimizeResult:  # fmt: skip
    """scipy.optimize.linprog, solved by EiyaOpt. method is ignored."""
    c = np.atleast_1d(np.asarray(c, dtype=float))
    m = Model("linprog")
    pairs = np.array(bounds, dtype=object).reshape(-1, 2) if bounds is not None else [(0, None)]
    low = [-np.inf if a is None else a for a, _ in pairs]
    high = [np.inf if b is None else b for _, b in pairs]
    x = _decide(m, c, integrality, low, high)
    if A_ub is not None:
        _add(m, _matrix(A_ub, len(c)), -np.inf, b_ub, x, "ub")
    if A_eq is not None:
        _add(m, _matrix(A_eq, len(c)), b_eq, b_eq, x, "eq")
    m.minimize(c @ x)
    return _answer(m.solve(**more), x, len(c))
