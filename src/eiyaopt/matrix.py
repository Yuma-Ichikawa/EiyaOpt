"""Array form of a problem, shared by the engines that race on it."""

from __future__ import annotations

import math
from fractions import Fraction

import numpy as np
from scipy.sparse import csr_matrix

from .schema import Problem

TOLERANCE = 1e-6


def rational(x: float) -> Fraction:
    """The decimal the user typed: 0.1 is one tenth rather than its binary64 neighbour."""
    return Fraction(repr(float(x)))


def common_step(values, limit=10**9) -> Fraction | None:
    """Largest rational dividing every value, or None if the scale is unreasonable."""
    den, num = 1, 0
    fractions = [rational(v) for v in values if v]
    for f in fractions:
        den = math.lcm(den, f.denominator)
        if den > limit:
            return None
    for f in fractions:
        num = math.gcd(num, int(f * den))
    return Fraction(num, den) if num else None


class Matrix:
    def __init__(self, p: Problem):
        self.problem = p
        self.names = [v.name for v in p.variables]
        self.index = {k: i for i, k in enumerate(self.names)}
        n = len(self.names)
        self.sign = 1.0 if p.sense == "min" else -1.0
        self.offset = p.offset
        self.cost = np.zeros(n)
        for k, c in p.objective.items():
            self.cost[self.index[k]] = c
        self.lb = np.array([-math.inf if v.lb is None else v.lb for v in p.variables])
        self.ub = np.array([math.inf if v.ub is None else v.ub for v in p.variables])
        self.integral = np.array([v.kind != "continuous" for v in p.variables])
        starts, columns, data = [0], [], []
        for r in p.constraints:
            for k, c in r.terms.items():
                if c:
                    columns.append(self.index[k])
                    data.append(c)
            starts.append(len(columns))
        self.a = csr_matrix(
            (np.array(data, float), np.array(columns, np.int32), np.array(starts, np.int32)),
            shape=(len(p.constraints), n),
        )
        self.lower = np.array([-math.inf if r.op == "<=" else r.rhs for r in p.constraints])
        self.upper = np.array([math.inf if r.op == ">=" else r.rhs for r in p.constraints])
        # A row in tiny units must not disappear inside the absolute tolerance.
        size = (
            abs(self.a).max(axis=1).toarray().ravel() if self.a.nnz else np.zeros(len(self.lower))
        )
        self.allowed = TOLERANCE * np.where(size > 0, np.minimum(1.0, 1e3 * size), 1.0)
        # Any two attainable objective values differ by a multiple of this step.
        used = np.flatnonzero(self.cost)
        step = common_step(self.cost[used]) if self.integral[used].all() else None
        self.step = float(step) if step else 0.0

    def objective(self, x) -> float:
        return float(self.cost @ x) + self.offset

    def clean(self, x):
        """Round integers and clip bounds. Return None unless the point is feasible."""
        x = np.array(x, float)
        if not np.isfinite(x).all():
            return None
        rounded = np.rint(x[self.integral])
        if np.abs(x[self.integral] - rounded).max(initial=0) > 1e-4:
            return None
        x[self.integral] = rounded
        clipped = np.clip(x, self.lb, self.ub)
        if np.abs(clipped - x).max(initial=0) > TOLERANCE:
            return None
        activity = self.a @ clipped
        # Leave room for the exact summation order used in the final audit.
        room = 0.999 * self.allowed
        fits = (activity >= self.lower - room).all() and (activity <= self.upper + room).all()
        return clipped if fits else None

    def tighten(self, value: float) -> float:
        """Round a dual bound (in minimization units) up to the next attainable value."""
        if not self.step or not math.isfinite(value):
            return value
        base = self.sign * self.offset
        k = (value - base) / self.step
        if abs(k) > 1e12:
            return value
        return max(value, math.ceil(k - 1e-6) * self.step + base)

    def values(self, x) -> dict[str, int | float]:
        return {
            k: int(v) if flag else float(v)
            for k, v, flag in zip(self.names, x, self.integral, strict=True)
        }
