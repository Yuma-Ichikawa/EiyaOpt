"""A small modelling DSL with ownership checks and exact logic linearizations."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from itertools import pairwise
from math import inf, isfinite
from numbers import Real

from .schema import Constraint, Kind, Problem, Product, Variable
from .solver import solve


def _scalar(value) -> float:
    if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value):
        raise TypeError("Expressions accept finite real numbers only")
    return float(value)


@dataclass(frozen=True)
class Relation:
    expr: Expr
    op: str

    def __bool__(self):
        raise TypeError(
            "Comparisons cannot be chained. Add the two limits as separate constraints"
        )


class Expr:
    def __init__(self, owner, terms, constant=0.0, quad=None):
        self.owner = owner
        self.terms = terms
        self.constant = constant
        self.quad = quad or {}

    def __bool__(self):
        raise TypeError("An expression has no truth value")

    def __add__(self, other):
        return quicksum((self, other))

    __radd__ = __add__

    def __neg__(self):
        return self * -1

    def __pos__(self):
        return self

    def __sub__(self, other):
        return self + (-other if isinstance(other, Expr) else -_scalar(other))

    def __rsub__(self, other):
        return -self + other

    def __mul__(self, other):
        if isinstance(other, Expr):
            return _product(self, other)
        c = _scalar(other)
        return Expr(
            self.owner,
            {k: c * v for k, v in self.terms.items()},
            self.constant * c,
            {k: c * v for k, v in self.quad.items()},
        )

    __rmul__ = __mul__

    def __pow__(self, power):
        if power != 2:
            raise TypeError("The only supported power is 2")
        return _product(self, self)

    def __truediv__(self, scalar):
        return self * (1 / _scalar(scalar))

    def __le__(self, other):
        return Relation(self - other, "<=")

    def __ge__(self, other):
        return Relation(self - other, ">=")

    def __eq__(self, other):
        return Relation(self - other, "==")

    def __ne__(self, other):
        raise TypeError("!= is not a linear constraint")

    __hash__ = None


class Var(Expr):
    def __init__(self, owner, name):
        super().__init__(owner, {name: 1.0})
        self.name = name


def _product(a: Expr, b: Expr) -> Expr:
    for value, other in ((a, b), (b, a)):
        if not value.terms and not value.quad:
            return other * value.constant
    if a.quad or b.quad:
        raise TypeError("Terms of degree three or more are not supported")
    if a.owner is not None and b.owner is not None and a.owner is not b.owner:
        raise ValueError("Variables of different models cannot be combined")
    quad = {}
    for i, c in a.terms.items():
        for j, d in b.terms.items():
            key = (i, j) if i <= j else (j, i)
            quad[key] = quad.get(key, 0.0) + c * d
    linear = quicksum([Expr(a.owner, a.terms) * b.constant, Expr(b.owner, b.terms) * a.constant])
    return Expr(a.owner or b.owner, linear.terms, a.constant * b.constant, quad)


def quicksum(terms: Iterable[Expr | Real]) -> Expr:
    owner = None
    coefficients, quad = {}, {}
    constant = 0.0
    for t in terms:
        if not isinstance(t, Expr):
            constant += _scalar(t)
            continue
        if owner is not None and t.owner is not None and owner is not t.owner:
            raise ValueError("Variables of different models cannot be combined")
        if t.owner is not None:
            owner = t.owner
        for k, c in t.terms.items():
            coefficients[k] = coefficients.get(k, 0.0) + c
        for k, c in t.quad.items():
            quad[k] = quad.get(k, 0.0) + c
        constant += t.constant
    return Expr(
        owner,
        {k: c for k, c in coefficients.items() if c},
        constant,
        {k: c for k, c in quad.items() if c},
    )


class Model:
    def __init__(self, name: str = "EiyaOpt"):
        self.name = name
        self._vars: dict[str, Variable] = {}
        self._rows: dict[str, Constraint] = {}
        self._objective = None
        self._sense = None

    def var(
        self,
        name: str,
        kind: Kind = "continuous",
        *,
        lb: float | None = 0,
        ub: float | None = None,
    ) -> Var:
        if name in self._vars:
            raise ValueError(f"Variable {name} already exists")
        self._vars[name] = Variable(name=name, kind=kind, lb=lb, ub=ub)
        return Var(self, name)

    def binary(self, name: str) -> Var:
        return self.var(name, "binary")

    def integer(self, name: str, *, lb=0, ub=None) -> Var:
        return self.var(name, "integer", lb=lb, ub=ub)

    def vars(self, names: Iterable, kind: Kind = "continuous", *, lb=0, ub=None, prefix="x"):
        """Create one variable per key and return them as a dictionary."""
        out = {}
        for key in names:
            label = ",".join(map(str, key)) if isinstance(key, tuple) else str(key)
            out[key] = self.var(f"{prefix}[{label}]", kind, lb=lb, ub=ub)
        return out

    @staticmethod
    def _fresh(prefix, used):
        i = len(used) + 1
        while f"{prefix}{i}" in used:
            i += 1
        return f"{prefix}{i}"

    def _own(self, expr):
        if expr.owner is not None and expr.owner is not self:
            raise ValueError("This expression belongs to another model")
        return expr

    def add(self, rel: Relation, name: str | None = None):
        if not isinstance(rel, Relation):
            raise TypeError("Write a constraint like x + y <= 3")
        expr = self._own(rel.expr)
        if expr.quad:
            raise ValueError("Products of variables are allowed in the objective only")
        if name is None:
            name = self._fresh("c", self._rows)
        if name in self._rows:
            raise ValueError(f"Constraint {name} already exists")
        self._rows[name] = Constraint(name=name, terms=expr.terms, op=rel.op, rhs=-expr.constant)
        return self

    # Logic helpers. Each one is exact and needs finite bounds, never a guessed big-M.

    def bounds(self, expr) -> tuple[float, float]:
        """Smallest interval implied by the variable bounds. Ends may be infinite."""
        expr = self._own(quicksum([expr]))
        if expr.quad:
            raise ValueError("The range of a product of variables is unknown")
        lo = hi = expr.constant
        for k, c in expr.terms.items():
            v = self._vars[k]
            a = -inf if v.lb is None else v.lb
            b = inf if v.ub is None else v.ub
            lo += c * (a if c > 0 else b)
            hi += c * (b if c > 0 else a)
        return lo, hi

    def indicator(self, switch: Var, rel: Relation, name: str | None = None, *, active=1):
        """Enforce rel whenever the binary switch equals active."""
        if not isinstance(switch, Var) or self._vars[switch.name].kind != "binary":
            raise TypeError("The condition of indicator must be a binary variable")
        off = 1 - switch if active else 1 * switch
        name = name or self._fresh("indicator", self._rows)
        lo, hi = self.bounds(rel.expr)
        if (rel.op != ">=" and hi == inf) or (rel.op != "<=" and lo == -inf):
            raise ValueError(f"{name}: every variable in the expression needs finite bounds")
        both = rel.op == "=="
        if rel.op != ">=":
            self.add(rel.expr <= max(hi, 0) * off, name + "#ub" if both else name)
        if rel.op != "<=":
            self.add(rel.expr >= min(lo, 0) * off, name + "#lb" if both else name)
        return self

    def max_of(self, exprs, name: str | None = None) -> Var:
        """A new variable equal to the largest expression."""
        exprs = [self._own(quicksum([e])) for e in exprs]
        if not exprs:
            raise ValueError("Give at least one expression")
        name = name or self._fresh("max", self._vars)
        ranges = [self.bounds(e) for e in exprs]
        if any(not (isfinite(a) and isfinite(b)) for a, b in ranges):
            raise ValueError(f"{name}: every variable in the expression needs finite bounds")
        top = max(b for _, b in ranges)
        y = self.var(name, lb=max(a for a, _ in ranges), ub=top)
        picks = [self.binary(f"{name}#{i}") for i in range(len(exprs))]
        self.add(quicksum(picks) == 1, name + "#pick")
        for i, (e, b, (lo, _)) in enumerate(zip(exprs, picks, ranges, strict=True)):
            self.add(y >= e, f"{name}#ge{i}")
            self.add(y <= e + (top - lo) * (1 - b), f"{name}#le{i}")
        return y

    def min_of(self, exprs, name: str | None = None) -> Expr:
        return -self.max_of([-quicksum([e]) for e in exprs], name)

    def abs_of(self, expr, name: str | None = None) -> Var:
        expr = quicksum([expr])
        return self.max_of([expr, -expr], name or self._fresh("abs", self._vars))

    def piecewise(self, x, points, name: str | None = None) -> Var:
        """A new variable y = f(x) through the given (x, y) breakpoints."""
        points = [(_scalar(a), _scalar(b)) for a, b in points]
        if len(points) < 2 or any(p[0] >= q[0] for p, q in pairwise(points)):
            raise ValueError("A piecewise function needs at least two points with increasing x")
        name = name or self._fresh("pwl", self._vars)
        ys = [b for _, b in points]
        y = self.var(name, lb=min(ys), ub=max(ys))
        w = [self.var(f"{name}#w{i}", ub=1) for i in range(len(points))]
        s = [self.binary(f"{name}#s{i}") for i in range(len(points) - 1)]
        self.add(quicksum(w) == 1, name + "#convex").add(quicksum(s) == 1, name + "#segment")
        for i, v in enumerate(w):
            self.add(v <= quicksum(s[max(0, i - 1) : i + 1]), f"{name}#adjacent{i}")
        self.add(quicksum(p[0] * v for p, v in zip(points, w)) == x, name + "#x")
        self.add(quicksum(p[1] * v for p, v in zip(points, w)) == y, name + "#y")
        return y

    def minimize(self, expr):
        self._objective = self._own(quicksum([expr]))
        self._sense = "min"
        return self

    def maximize(self, expr):
        self._objective = self._own(quicksum([expr]))
        self._sense = "max"
        return self

    def problem(self) -> Problem:
        if self._objective is None:
            raise ValueError("Set an objective with maximize or minimize")
        return Problem(
            name=self.name,
            sense=self._sense,
            variables=list(self._vars.values()),
            objective=self._objective.terms,
            offset=self._objective.constant,
            quadratic=[Product(a=a, b=b, c=c) for (a, b), c in self._objective.quad.items()],
            constraints=list(self._rows.values()),
        )

    def solve(self, **options):
        return solve(self.problem(), **options)
