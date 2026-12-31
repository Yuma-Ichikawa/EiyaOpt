"""Constraints, and the functions for general constraints: y == max_(a, b, constant=3)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from ...arrays import value as value_of
from ...expressions import Expr, Relation
from ...expressions import quicksum as _sum
from .attributes import read_attribute, write_attribute
from .constants import OPS, SIGNS
from .expressions import LinExpr

if TYPE_CHECKING:
    from .model import Model


class Constr:
    def __init__(self, front: Model, relation: Relation, label: str):
        self._front, self.expr, self._op, self.ConstrName = (
            front,
            relation.expr,
            relation.op,
            label,
        )
        self.Lazy = 0

    @property
    def Sense(self) -> str:
        return SIGNS[self._op]

    @Sense.setter
    def Sense(self, sign: str):
        self._op = OPS[sign]

    @property
    def RHS(self) -> float:
        return -self.expr.constant

    @RHS.setter
    def RHS(self, value: float):
        self.expr = LinExpr.of(_sum([self.expr, -self.expr.constant, -float(value)]))

    @property
    def Slack(self) -> float:
        return -value_of(self.expr, self._front._known())

    @property
    def Pi(self) -> float:
        return self._front._prices()[self._front._row_of(self)]

    @property
    def IISConstr(self) -> bool:
        return self in self._front._conflict

    def getAttr(self, name: str):
        return read_attribute(self, name)

    def setAttr(self, name: str, value):
        write_attribute(self, name, value)

    def __repr__(self) -> str:
        return f"<Constr {self.ConstrName}>"


class General:
    __array_ufunc__ = None  # y == max_(...) asks this class first

    def __init__(self, function, arguments):
        self.function, self.arguments = function, arguments

    def __eq__(self, y):
        return Tie(y, self)

    __hash__ = None


class Tie:
    """y == function(arguments), before the model turns it into limits."""

    def __init__(self, y, general: General):
        self.y, self.general = y, general


def _several(items) -> list:
    if len(items) == 1 and not isinstance(items[0], Expr):
        first = items[0]
        items = first.values() if isinstance(first, Mapping) else first
    return [LinExpr(x) for x in items]


def max_(*items, constant: float | None = None) -> General:
    more = [] if constant is None else [constant]
    return General("max", [*_several(items), *more])


def min_(*items, constant: float | None = None) -> General:
    more = [] if constant is None else [constant]
    return General("min", [*_several(items), *more])


def abs_(x) -> General:
    return General("abs", [x])


def and_(*items) -> General:
    return General("and", _several(items))


def or_(*items) -> General:
    return General("or", _several(items))
