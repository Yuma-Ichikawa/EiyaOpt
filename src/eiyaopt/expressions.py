"""Sums, products and functions of decisions, as people write them in Python."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from functools import wraps
from math import isfinite, log
from numbers import Real

from .schema import Definition, Problem, Variable


def _scalar(value) -> float:
    if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value):
        raise TypeError("Expressions accept finite real numbers only")
    return float(value)


def _binary(method):
    """An operator that leaves arrays of expressions, and other classes like them, to themselves."""

    @wraps(method)
    def operator(self, other):
        if getattr(other, "__array_ufunc__", 0) is None:
            return NotImplemented
        return method(self, other)

    return operator


@dataclass(frozen=True)
class Relation:
    expr: Expr
    op: str

    def __bool__(self):
        raise TypeError(
            "Comparisons cannot be chained. Add the two limits as separate constraints"
        )


class Expr:
    """constant + sum of c x + sum of c x y + sum of c (a x + b y + ... + d)^2.

    Squares of sums stay together. Multiplied out, they would hide that they are never negative.
    """

    def __init__(self, owner, terms, constant=0.0, quad=None, squares=None):
        self.owner = owner
        self.terms = terms
        self.constant = constant
        self.quad = quad or {}  # {(x, y): c}
        self.squares = squares or {}  # {(((x, a), (y, b), ...), d): c}

    @property
    def is_linear(self) -> bool:
        return not self.quad and not self.squares

    @property
    def is_number(self) -> bool:
        return not self.terms and self.is_linear

    def names(self):
        """Every variable that appears."""
        yield from self.terms
        for pair in self.quad:
            yield from pair
        for terms, _ in self.squares:
            yield from (k for k, _ in terms)

    def expanded(self) -> Expr:
        """The same expression with all squares multiplied out."""
        parts = [Expr(self.owner, self.terms, self.constant, self.quad)]
        for (terms, constant), c in self.squares.items():
            x = Expr(self.owner, dict(terms), constant)
            parts.append(_multiplied(x, x) * c)
        return quicksum(parts)

    def __bool__(self):
        raise TypeError("An expression has no truth value")

    @_binary
    def __add__(self, other):
        return quicksum((self, other))

    __radd__ = __add__

    def __neg__(self):
        return self * -1

    def __pos__(self):
        return self

    @_binary
    def __sub__(self, other):
        return self + (-other if isinstance(other, Expr) else -_scalar(other))

    @_binary
    def __rsub__(self, other):
        return -self + other

    @_binary
    def __mul__(self, other):
        if isinstance(other, Expr):
            return _product(self, other)
        c = _scalar(other)
        return Expr(
            self.owner,
            {k: c * v for k, v in self.terms.items()},
            self.constant * c,
            {k: c * v for k, v in self.quad.items()},
            {k: c * v for k, v in self.squares.items()},
        )

    __rmul__ = __mul__

    @_binary
    def __pow__(self, power):
        if isinstance(power, Expr) and self.is_number:
            return power.__rpow__(self.constant)
        if isinstance(power, Expr):  # x^y = exp(y log x)
            owner = _owner(self, power)
            return owner.define("exp", power * owner.define("log", self))
        power = _scalar(power)
        if power in (0, 1):
            return self * power + (1 - power)
        if self.is_number:
            return Expr(self.owner, {}, self.constant**power)
        if power == 2 and not _curved(self):
            if _single(self):
                return _multiplied(self, self)
            return Expr(
                self.owner, {}, 0.0, None, {(tuple(self.terms.items()), self.constant): 1.0}
            )
        return _owner(self).define("power", self, power)

    def __rpow__(self, base):
        if not _scalar(base) > 0:
            raise TypeError("Only a positive number can have a decision as its exponent")
        return _owner(self).define("exp", self * log(base))

    @_binary
    def __truediv__(self, other):
        if isinstance(other, Expr):
            return self * _owner(self, other).define("power", other, -1.0)
        return self * (1 / _scalar(other))

    def __rtruediv__(self, other):
        return _owner(self).define("power", self, -1.0) * _scalar(other)

    def __abs__(self):
        return _owner(self).define("abs", self)

    # NumPy looks for these names, so np.exp(x) works on decisions.

    def exp(self):
        return _owner(self).define("exp", self)

    def log(self):
        return _owner(self).define("log", self)

    def sqrt(self):
        return _owner(self).define("power", self, 0.5)

    def sin(self):
        return _owner(self).define("sin", self)

    def cos(self):
        return _owner(self).define("cos", self)

    def tan(self):
        return self.sin() / self.cos()

    def tanh(self):
        return _owner(self).define("tanh", self)

    @_binary
    def __le__(self, other):
        return Relation(self - other, "<=")

    @_binary
    def __ge__(self, other):
        return Relation(self - other, ">=")

    @_binary
    def __eq__(self, other):
        return Relation(self - other, "==")

    def __ne__(self, other):
        raise TypeError("!= is not a linear constraint")

    __hash__ = None


class Var(Expr):
    def __init__(self, owner, name):
        super().__init__(owner, {name: 1.0})
        self.name = name


def _owner(*items):
    """The model that keeps the definitions of nonlinear functions."""
    owner = next((x.owner for x in items if x.owner is not None), None)
    if owner is None:
        raise TypeError("A function needs an expression that contains decisions of a model")
    return owner


def _curved(x: Expr) -> bool:
    """Whether an expression contains a product or a function."""
    return not x.is_linear or x.owner is not None and any(map(x.owner.defined, x.terms))


def _single(x: Expr) -> bool:
    return len(x.terms) == 1 and not x.constant


def _product(a: Expr, b: Expr) -> Expr:
    for value, other in ((a, b), (b, a)):
        if value.is_number:
            return other * value.constant
    if a.owner is not None and b.owner is not None and a.owner is not b.owner:
        raise ValueError("Variables of different models cannot be combined")
    if _curved(a) or _curved(b):
        # Multiplying out would hide what belongs together, and bounds would suffer.
        owner = _owner(a, b)
        a, b = owner.lower(a), owner.lower(b)
        if (a.terms, a.constant) == (b.terms, b.constant):
            return owner.define("power", a, 2.0)
        if not (_single(a) and _single(b)):
            return owner.define("product", a, by=b)
    elif (a.terms, a.constant) == (b.terms, b.constant):
        return a**2
    return _multiplied(a, b)


def _multiplied(a: Expr, b: Expr) -> Expr:
    """The product of two sums, term by term."""
    quad = {}
    for i, c in a.terms.items():
        for j, d in b.terms.items():
            key = (i, j) if i <= j else (j, i)
            quad[key] = quad.get(key, 0.0) + c * d
    linear = quicksum([Expr(a.owner, a.terms) * b.constant, Expr(b.owner, b.terms) * a.constant])
    return Expr(a.owner or b.owner, linear.terms, a.constant * b.constant, quad)


def quicksum(terms: Iterable[Expr | Real]) -> Expr:
    owner = None
    coefficients, quad, squares = {}, {}, {}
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
        for k, c in t.squares.items():
            squares[k] = squares.get(k, 0.0) + c
        constant += t.constant
    return Expr(
        owner,
        {k: c for k, c in coefficients.items() if c},
        constant,
        {k: c for k, c in quad.items() if c},
        {k: c for k, c in squares.items() if c},
    )


class Definitions:
    """Variables that stand for functions. Equal functions share one variable."""

    def __init__(self):
        self.made: dict[tuple, Definition] = {}
        self.names: set[str] = set()
        self.count: dict[str, int] = {}

    @classmethod
    def of(cls, p: Problem) -> Definitions:
        """The definitions of a finished model, ready for more."""
        out = cls()
        for d in p.definitions:
            out.made.setdefault(
                out._key(d.function, d.terms, d.constant, d.exponent, d.by, d.by_constant), d
            )
            out.names.add(d.variable)
        return out

    @staticmethod
    def _key(function, terms, constant, exponent, by, by_constant):
        return (function, tuple(sorted(terms.items())), constant, exponent,
                tuple(sorted(by.items())), by_constant)  # fmt: skip

    def find(self, function: str, terms, exponent=None) -> str | None:
        """The variable of a function that exists already."""
        d = self.made.get(self._key(function, terms, 0.0, exponent, {}, 0.0))
        return d and d.variable

    def taken(self, name: str) -> bool:
        return False

    def defined(self, name: str) -> bool:
        return name in self.names

    def define(self, function: str, x: Expr, exponent: float | None = None, by=None) -> Expr:
        """An expression for function(x), or for x times by."""
        x = self.lower(quicksum([x]))
        by = self.lower(quicksum([by])) if by is not None else Expr(None, {})
        if not x.terms and not by.terms:
            raise TypeError("A function of numbers only needs no definition")
        key = self._key(function, x.terms, x.constant, exponent, by.terms, by.constant)
        if key not in self.made:
            name = self._name(function)
            self.names.add(name)
            self.made[key] = Definition(
                variable=name, function=function, terms=x.terms, constant=x.constant,
                by=by.terms, by_constant=by.constant,
                exponent=None if exponent is None else float(exponent),
            )  # fmt: skip
        return Expr(self, {self.made[key].variable: 1.0})

    def _name(self, function: str) -> str:
        while True:
            self.count[function] = self.count.get(function, 0) + 1
            name = f"{function}#{self.count[function]}"
            if not self.taken(name):
                return name

    def lower(self, x: Expr) -> Expr:
        """Replace products by variables, so that the expression becomes linear."""
        if x.is_linear:
            return x
        mixed = {k for a, b in x.quad if a != b for k in (a, b)}
        terms, constant, parts = dict(x.terms), x.constant, []
        for (a, b), c in x.quad.items():
            one = Expr(self, {a: 1.0})
            if a != b:
                parts.append(self.define("product", one, by=Expr(self, {b: 1.0})) * c)
                continue
            if a not in mixed and a in terms:  # c x^2 + t x = c (x + t / 2c)^2 - t^2 / 4c
                shift = terms.pop(a) / (2 * c)
                constant -= c * shift * shift
                one = one + shift
            parts.append(self.define("power", one, 2.0) * c)
        return quicksum([Expr(self, terms, constant), *parts, *self._squares(x)])

    def _squares(self, x: Expr):
        for (terms, constant), c in x.squares.items():
            yield self.define("power", Expr(self, dict(terms), constant), 2.0) * c

    def finish(self, goal: Expr) -> Expr:
        """An objective without squares of sums: multiplied out if nothing else is nonlinear."""
        if not self.made:
            return goal.expanded()
        plain = Expr(self, goal.terms, goal.constant, goal.quad)
        return quicksum([plain, *self._squares(goal)])

    def variables(self) -> list[Variable]:
        return [Variable(name=d.variable, lb=None) for d in self.made.values()]
