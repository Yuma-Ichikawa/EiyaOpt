"""Absolute values and functions of binary variables, replaced by equivalent linear rows.

A model without any other function then runs on the solvers for integer programs, which handle
far more variables than the search over boxes.
"""

from __future__ import annotations

import math

from ...definitions import value_of
from ...schema import Constraint, Definition, Problem, Variable

_LARGEST = 1e5  # beyond this, rounding in a switch would show


class _Unsuitable(Exception):
    """A function has no small and exact linear form."""


class _Rows:
    def __init__(self, p: Problem):
        self.p = p
        self.variables = {v.name: v for v in p.variables}
        self.taken = {*self.variables, *(r.name for r in p.constraints)}
        self.rows = list(p.constraints)
        self.sinking = _sinking(p)

    def fresh(self, name: str) -> str:
        while name in self.taken:
            name += "'"
        self.taken.add(name)
        return name

    def range(self, terms, constant) -> tuple[float, float]:
        low = high = constant
        for k, c in terms.items():
            v = self.variables[k]
            a = -math.inf if v.lb is None else v.lb
            b = math.inf if v.ub is None else v.ub
            low += min(c * a, c * b) if c else 0.0
            high += max(c * a, c * b) if c else 0.0
        return low, high

    def limit(self, name: str, low: float, high: float):
        v = self.variables[name]
        low = low if v.lb is None else max(low, v.lb)
        high = high if v.ub is None else min(high, v.ub)
        if low > high:
            raise _Unsuitable
        low, high = (x if math.isfinite(x) else None for x in (low, high))
        self.variables[name] = v.model_copy(update={"lb": low, "ub": high})

    def row(self, name, op, *sums):
        """The sum of (factor, terms, constant) compared with zero."""
        total, constant = {}, 0.0
        for factor, terms, c in sums:
            constant += factor * c
            for k, x in terms.items():
                total[k] = total.get(k, 0.0) + factor * x
        terms = {k: x for k, x in total.items() if x}
        self.rows.append(
            Constraint(name=self.fresh(name), terms=terms, op=op, rhs=0.0 - constant)
        )

    def binary(self, terms) -> str | None:
        """The only variable of a sum, if it is binary."""
        lone = next(iter(terms)) if len(terms) == 1 else None
        return lone if lone is not None and self.variables[lone].kind == "binary" else None

    def replace(self, d: Definition):
        out, x = d.variable, (d.terms, d.constant)
        me = (1.0, {out: 1.0}, 0.0)
        if d.function != "product" and (switch := self.binary(d.terms)):
            self.lookup(d, switch, me)
        elif d.function == "abs":
            self.absolute(d, me, x)
        elif d.function == "max":
            self.larger(d, me, x, (d.by, d.by_constant))
        elif d.function == "product" and self.binary(d.by):
            self.switched(d, me, x, (d.by, d.by_constant))
        elif d.function == "product" and self.binary(d.terms):
            self.switched(d, me, (d.by, d.by_constant), x)
        else:
            raise _Unsuitable

    def lookup(self, d, switch, me):
        """A function of one binary variable has two values."""
        try:
            off, on = (value_of(d, {switch: x}) for x in (0, 1))
        except (ValueError, OverflowError):
            raise _Unsuitable from None
        if max(abs(off), abs(on)) > _LARGEST:
            raise _Unsuitable
        self.row(d.variable, "==", me, (-1.0, {switch: on - off}, off))
        self.limit(d.variable, min(off, on), max(off, on))

    def absolute(self, d, me, x):
        name, (low, high) = d.variable, self.range(*x)
        if low >= 0 or high <= 0:
            self.row(name, "==", me, (-1.0 if low >= 0 else 1.0, *x))
        else:
            self.row(f"{name}+", ">=", me, (-1.0, *x))
            self.row(f"{name}-", ">=", me, (1.0, *x))
            if name not in self.sinking:  # nothing else keeps the value small
                if max(-low, high) > _LARGEST:
                    raise _Unsuitable
                z = self.fresh(f"{name}?")
                self.variables[z] = Variable(name=z, kind="binary")
                self.row(f"{name}<", "<=", me, (-1.0, *x), (2 * low, {z: -1.0}, 1.0))
                self.row(f"{name}>", "<=", me, (1.0, *x), (-2 * high, {z: 1.0}, 0.0))
        self.limit(name, max(0.0, low, -high), max(-low, high))

    def larger(self, d, me, x, y):
        name, difference = d.variable, dict(x[0])
        for k, c in y[0].items():
            difference[k] = difference.get(k, 0.0) - c
        low, high = self.range(difference, x[1] - y[1])
        if low >= 0 or high <= 0:
            self.row(name, "==", me, (-1.0, *(x if low >= 0 else y)))
        else:
            self.row(f"{name}+", ">=", me, (-1.0, *x))
            self.row(f"{name}-", ">=", me, (-1.0, *y))
            if name not in self.sinking:
                if max(-low, high) > _LARGEST:
                    raise _Unsuitable
                z = self.fresh(f"{name}?")
                self.variables[z] = Variable(name=z, kind="binary")
                self.row(f"{name}<", "<=", me, (-1.0, *x), (low, {z: -1.0}, 1.0))
                self.row(f"{name}>", "<=", me, (-1.0, *y), (-high, {z: 1.0}, 0.0))
        ends = zip(self.range(*x), self.range(*y), strict=True)
        self.limit(name, *(max(pair) for pair in ends))

    def switched(self, d, me, x, factor):
        """x times (a + c z) for a binary z: x lies between its limits and is a x or (a + c) x."""
        (terms, a), (low, high) = factor, self.range(*x)
        ((z, c),) = terms.items()
        if not max(-low, high) <= _LARGEST:
            raise _Unsuitable
        one, name = (-a, *x), d.variable
        # w = z x is out / c - a x / c, and w lies between low z and high z.
        rest = (1.0, *me[1:]), one
        for op, edge, other in (("<=", high, low), (">=", low, high)):
            if c < 0:
                op = "<=" if op == ">=" else ">="
            self.row(f"{name}{op}", op, *rest, (-edge * c, {z: 1.0}, 0.0))
            self.row(f"{name}{op}1", op, *rest, (-c, *x), (other * c, {z: -1.0}, 1.0))
        ends = [f * v for f in (a, a + c) for v in (low, high)]
        self.limit(name, min(ends), max(ends))


def _sinking(p: Problem) -> set[str]:
    """Variables that every row and the objective only want to be smaller."""
    sign = 1 if p.sense == "min" else -1
    out = {d.variable for d in p.definitions if sign * p.objective.get(d.variable, 0.0) >= 0}
    out -= {v.name for v in p.variables if v.lb is not None and v.lb > 0}
    for r in p.constraints:
        out -= {
            k for k, c in r.terms.items() if c * (1 if r.op == "<=" else -1) < 0 or r.op == "=="
        }
    for q in p.quadratic:
        out.difference_update((q.a, q.b))
    for d in reversed(p.definitions):  # last, since it asks what happens to the result
        rising = d.function == "max" and d.variable in out  # in both of its arguments
        for k, c in (*d.terms.items(), *d.by.items()):
            if not (rising and c >= 0):
                out.discard(k)
    return out


def linearize(p: Problem) -> Problem | None:
    """An equivalent model without functions, or None if one of them has no such form."""
    work = _Rows(p)
    try:
        for d in p.definitions:
            work.replace(d)
    except _Unsuitable:
        return None
    return p.model_copy(
        update={
            "variables": list(work.variables.values()), "constraints": work.rows,
            "definitions": [],
        }
    )  # fmt: skip
