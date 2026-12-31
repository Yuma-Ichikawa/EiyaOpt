"""Sums, variables and arrays of variables, with the attributes gurobipy gives them."""

from __future__ import annotations

import itertools
from collections.abc import Iterable
from typing import TYPE_CHECKING

import numpy as np

from ... import model as modelling
from ...arrays import Array
from ...arrays import value as value_of
from ...expressions import Expr, _scalar
from ...expressions import quicksum as _sum
from .attributes import read_attribute, write_attribute

if TYPE_CHECKING:
    from .model import Model


class LinExpr(Expr):
    """A sum that can also grow in place."""

    def __init__(self, first=0.0, second=None, *more):
        if more or second is not None and (first is None or isinstance(first, modelling.Model)):
            super().__init__(first, second, *more)  # as the operators of Expr create it
            return
        if second is None:
            x = _sum([first])
        elif isinstance(second, Expr):
            x = second * first
        else:
            x = _sum(c * v for c, v in zip(first, second, strict=True))
        super().__init__(x.owner, dict(x.terms), x.constant, dict(x.quad), dict(x.squares))

    @classmethod
    def of(cls, x: Expr) -> LinExpr:
        return cls(x.owner, x.terms, x.constant, x.quad, x.squares)

    def _become(self, x: Expr):
        self.owner = x.owner
        self.terms, self.constant, self.quad, self.squares = (
            x.terms,
            x.constant,
            x.quad,
            x.squares,
        )

    def add(self, other, factor: float = 1.0):
        self += other * factor

    def addTerms(self, coefficients, variables, second=None):
        if isinstance(variables, Expr):
            coefficients, variables = [coefficients], [variables]
            second = None if second is None else [second]
        others = second or itertools.repeat(1.0)
        for c, x, y in zip(coefficients, variables, others, strict=False):
            self += c * x * y

    def addConstant(self, c: float):
        self += c

    def __iadd__(self, other):
        if not isinstance(other, Expr):
            self.constant += _scalar(other)
            return self
        if self.owner is None or not (self.is_linear and other.is_linear):
            self._become(_sum([self, other]))
            return self
        for k, c in other.terms.items():
            self.terms[k] = self.terms.get(k, 0.0) + c
        self.constant += other.constant
        return self

    def getValue(self) -> float:
        if self.owner is None:
            return self.constant
        return value_of(self, self.owner.front._known())

    def size(self) -> int:
        return len(self.terms) + len(self.quad)

    def getConstant(self) -> float:
        return self.constant

    def getVar(self, i: int) -> Var:
        return self.owner.front._by_name[list(self.terms)[i]]

    def getCoeff(self, i: int) -> float:
        return list(self.terms.values())[i]


def _keeping(name: str):
    """An operator of Expr whose answer has the methods of LinExpr."""
    original = getattr(Expr, name)

    def operator(self, *others):
        x = original(self, *map(_unwrapped, others))
        return x if x is NotImplemented else LinExpr.of(x)

    operator.__name__ = name
    return operator


def _unwrapped(x):
    return x.item() if isinstance(x, np.generic) else x


for _name in (
    "add", "radd", "sub", "rsub", "mul", "rmul", "neg", "pow", "rpow", "truediv", "rtruediv", "abs",
):  # fmt: skip
    setattr(LinExpr, f"__{_name}__", _keeping(f"__{_name}__"))


class QuadExpr(LinExpr):
    """The same class: products are allowed everywhere."""


class Var(LinExpr):
    def __init__(self, front: Model, name: str, label: str, kind: str, lb, ub, obj: float):
        Expr.__init__(self, front._m, {name: 1.0})
        self.name, self.VarName, self.VType = name, label, kind
        self.LB, self.UB, self.Obj, self.Start = lb, ub, obj, None
        self._front = front

    __iadd__ = None  # x += y must not change the variable itself

    lb = property(lambda self: self.LB, lambda self, b: setattr(self, "LB", b))
    ub = property(lambda self: self.UB, lambda self, b: setattr(self, "UB", b))
    varName = property(lambda self: self.VarName)
    vtype = property(lambda self: self.VType)

    @property
    def X(self) -> float:
        return self._front._known()[self.name]

    x = X
    Xn = X

    @property
    def RC(self) -> float:
        """Reduced cost, from the prices of the limits."""
        front = self._front
        prices = front._prices()
        c = front._objective_terms().get(self.name, 0.0)
        return c - sum(prices[r.name] * r.terms.get(self.name, 0.0) for r in front._rows)

    @property
    def index(self) -> int:
        return self._front._vars.index(self)

    def getAttr(self, name: str):
        return read_attribute(self, name)

    def setAttr(self, name: str, value):
        write_attribute(self, name, value)

    def __iter__(self):
        raise TypeError("A variable cannot be iterated")

    def __repr__(self) -> str:
        known = self._front._result
        value = f" (value {self.X:g})" if known is not None and known.values else ""
        return f"<Var {self.VarName}{value}>"

    def __hash__(self) -> int:
        return hash((id(self._front), self.name))


del Var.__iadd__


class MVar(Array):
    """An array of variables with array attributes."""

    @property
    def X(self) -> np.ndarray:
        return _shaped(self, lambda v: v.X)

    x = X


def _shaped(array: Array, read) -> np.ndarray:
    out = np.empty(array.shape)
    for i in np.ndindex(array.shape):
        out[i] = read(array.items[i])
    return out


def _of_all(name: str) -> property:
    def write(self, value):
        for v, b in np.broadcast(self.items, np.asarray(value, dtype=object)):
            setattr(v, name, b)

    return property(lambda self: _shaped(self, lambda v: getattr(v, name)), write)


for _name in ("LB", "UB", "Obj", "Start", "RC"):
    setattr(MVar, _name, _of_all(_name))


def quicksum(items: Iterable) -> LinExpr:
    return LinExpr.of(_sum(map(_unwrapped, items)))
