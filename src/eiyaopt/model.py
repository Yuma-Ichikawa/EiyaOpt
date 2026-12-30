"""A small linear algebra DSL with ownership and chained-comparison checks."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from math import isfinite
from numbers import Real

from .schema import Constraint, Kind, Problem, Variable
from .solver import solve


def _scalar(value) -> float:
    if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value):
        raise TypeError("線形式には有限の実数を指定してください。変数同士の積は扱えません")
    return float(value)


@dataclass(frozen=True)
class Relation:
    expr: Expr
    op: str

    def __bool__(self):
        raise TypeError("比較の連結はできません。上下限を別々の制約にしてください")


class Expr:
    def __init__(self, owner, terms, constant=0.0):
        self.owner = owner
        self.terms = terms
        self.constant = constant

    def __bool__(self):
        raise TypeError("式を真偽値に変換できません")

    def __add__(self, other):
        return quicksum((self, other))

    __radd__ = __add__

    def __neg__(self):
        return self * -1

    def __sub__(self, other):
        return self + (-other if isinstance(other, Expr) else -_scalar(other))

    def __rsub__(self, other):
        return -self + other

    def __mul__(self, scalar):
        c = _scalar(scalar)
        return Expr(self.owner, {k: c * v for k, v in self.terms.items()}, self.constant * c)

    __rmul__ = __mul__

    def __truediv__(self, scalar):
        return self * (1 / _scalar(scalar))

    def __le__(self, other):
        return Relation(self - other, "<=")

    def __ge__(self, other):
        return Relation(self - other, ">=")

    def __eq__(self, other):
        return Relation(self - other, "==")

    def __ne__(self, other):
        raise TypeError("!= は線形制約ではありません")


class Var(Expr):
    def __init__(self, owner, name):
        super().__init__(owner, {name: 1.0})
        self.name = name


def quicksum(terms: Iterable[Expr | Real]) -> Expr:
    owner = None
    coefficients = {}
    constant = 0.0
    for t in terms:
        if not isinstance(t, Expr):
            constant += _scalar(t)
            continue
        if owner is not None and t.owner is not None and owner is not t.owner:
            raise ValueError("異なるモデルの変数は混在できません")
        if t.owner is not None:
            owner = t.owner
        for k, c in t.terms.items():
            coefficients[k] = coefficients.get(k, 0.0) + c
        constant += t.constant
    return Expr(owner, {k: c for k, c in coefficients.items() if c}, constant)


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
            raise ValueError(f"変数 {name} は既にあります")
        self._vars[name] = Variable(name=name, kind=kind, lb=lb, ub=ub)
        return Var(self, name)

    def binary(self, name: str) -> Var:
        return self.var(name, "binary")

    def integer(self, name: str, *, lb=0, ub=None) -> Var:
        return self.var(name, "integer", lb=lb, ub=ub)

    def _own(self, expr):
        if expr.owner is not None and expr.owner is not self:
            raise ValueError("異なるモデルの式です")
        return expr

    def add(self, rel: Relation, name: str | None = None):
        if not isinstance(rel, Relation):
            raise TypeError("制約は x + y <= 3 のように指定してください")
        expr = self._own(rel.expr)
        if name is None:
            name = f"c{len(self._rows) + 1}"
        if name in self._rows:
            raise ValueError(f"制約 {name} は既にあります")
        self._rows[name] = Constraint(name=name, terms=expr.terms, op=rel.op, rhs=-expr.constant)
        return self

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
            raise ValueError("maximize または minimize で目的関数を設定してください")
        return Problem(
            name=self.name,
            sense=self._sense,
            variables=list(self._vars.values()),
            objective=self._objective.terms,
            offset=self._objective.constant,
            constraints=list(self._rows.values()),
        )

    def solve(self, **options):
        return solve(self.problem(), **options)
