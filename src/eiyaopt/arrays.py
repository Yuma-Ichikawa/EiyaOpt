"""Many decisions at once, written like NumPy arrays: A @ x <= b."""

from __future__ import annotations

import operator
from collections.abc import Callable, Mapping
from types import SimpleNamespace

import numpy as np

from .definitions import complete
from .expressions import Definitions, Expr, Relation, quicksum
from .verify import dot


def _objects(value) -> np.ndarray:
    if isinstance(value, Array):
        return value.items
    if hasattr(value, "toarray"):  # a sparse matrix of numbers
        value = value.toarray()
    if isinstance(value, Expr):
        out = np.empty((), dtype=object)
        out[()] = value
        return out
    return np.asarray(value)


def _plain(x):
    """Python numbers instead of NumPy ones, which expressions do not need to know."""
    return x.item() if isinstance(x, np.generic) else x


def _each(function: Callable, *arrays) -> np.ndarray:
    """Apply a function to matching entries, repeating rows and columns as NumPy does."""
    grid = np.broadcast(*arrays)
    out = np.empty(grid.shape, dtype=object)
    out.flat = [function(*map(_plain, entries)) for entries in grid]
    if not grid.shape:
        (entries,) = grid
        out[()] = function(*map(_plain, entries))
    return out


def _rows(matrix):
    """The nonzero entries of each row of numbers: (positions, values)."""
    if hasattr(matrix, "tocsr"):
        a = matrix.tocsr()
        for i in range(a.shape[0]):
            part = slice(a.indptr[i], a.indptr[i + 1])
            yield a.indices[part], a.data[part]
    else:
        for row in matrix:
            at = np.flatnonzero(row)
            yield at, row[at]


class Array:
    """Expressions in the shape of a NumPy array."""

    __array_ufunc__ = None  # NumPy and SciPy leave operations with this class to it

    def __init__(self, items):
        self.items = _objects(items)

    def __array__(self, dtype=None, copy=None):
        """One opaque object for NumPy, so that a sparse matrix asks __rmatmul__ instead."""
        out = np.empty((), dtype=object)
        out[()] = self
        return out

    # Shape

    @property
    def shape(self):
        return self.items.shape

    @property
    def ndim(self) -> int:
        return self.items.ndim

    @property
    def size(self) -> int:
        return self.items.size

    @property
    def T(self) -> Array:
        return type(self)(self.items.T)

    def reshape(self, *shape) -> Array:
        return type(self)(self.items.reshape(*shape))

    def __len__(self) -> int:
        return len(self.items)

    def __iter__(self):
        return (self[i] for i in range(len(self)))

    def __getitem__(self, key):
        found = self.items[key]
        return type(self)(found) if isinstance(found, np.ndarray) else found

    def tolist(self) -> list:
        return self.items.tolist()

    def __repr__(self) -> str:
        return f"{type(self).__name__}{self.shape}"

    # Arithmetic

    def _with(self, other, function) -> Array:
        return Array(_each(function, self.items, _objects(other)))

    def __add__(self, other):
        return self._with(other, operator.add)

    __radd__ = __add__

    def __sub__(self, other):
        return self._with(other, operator.sub)

    def __rsub__(self, other):
        return self._with(other, lambda a, b: b - a)

    def __mul__(self, other):
        return self._with(other, operator.mul)

    __rmul__ = __mul__

    def __truediv__(self, other):
        return self._with(other, operator.truediv)

    def __pow__(self, power):
        return self._with(power, operator.pow)

    def __neg__(self):
        return Array(_each(operator.neg, self.items))

    def sum(self, axis: int | None = None):
        if axis is None:
            return quicksum(self.items.flat)
        parts = np.moveaxis(self.items, axis, -1)
        out = np.empty(parts.shape[:-1], dtype=object)
        for i in np.ndindex(out.shape):
            out[i] = quicksum(parts[i])
        return Array(out)

    def __matmul__(self, other):
        if isinstance(other, Array) or _objects(other).dtype == object:
            other = Array(other)
            if self.ndim == other.ndim == 1:
                return (self * other).sum()
            left = self.items.reshape(1, -1) if self.ndim == 1 else self.items
            right = other.items.reshape(-1, 1) if other.ndim == 1 else other.items
            out = np.empty((left.shape[0], right.shape[1]), dtype=object)
            for i, j in np.ndindex(out.shape):
                out[i, j] = (Array(left[i]) * Array(right[:, j])).sum()
            return Array(out.reshape(-1) if 1 in (self.ndim, other.ndim) else out)
        return (_transposed(other) @ self.T).T if np.ndim(other) == 2 else _numbers(other, self.T)

    def __rmatmul__(self, matrix):
        """Numbers times decisions, with one sum per row."""
        return _numbers(matrix, self)

    # Limits

    def _compare(self, other, function) -> Relations:
        return Relations(_each(function, self.items, _objects(other)))

    def __le__(self, other):
        return self._compare(other, operator.le)

    def __ge__(self, other):
        return self._compare(other, operator.ge)

    def __eq__(self, other):
        return self._compare(other, operator.eq)

    __hash__ = None


def _transposed(matrix):
    return matrix.T if hasattr(matrix, "T") else np.asarray(matrix).T


def _numbers(matrix, x: Array):
    if not hasattr(matrix, "tocsr"):
        matrix = np.asarray(matrix)
    if matrix.shape[-1] != x.shape[0]:
        raise ValueError(f"The shapes {matrix.shape} and {x.shape} do not match")
    single = matrix.ndim == 1
    rows = list(_rows(matrix.reshape(1, -1) if single else matrix))
    columns = x.items.reshape(len(x), -1)
    out = np.empty((len(rows), columns.shape[1]), dtype=object)
    for i, (at, values) in enumerate(rows):
        for j in range(columns.shape[1]):
            entries = columns[at, j]
            out[i, j] = quicksum(e * float(c) for e, c in zip(entries, values, strict=True))
    shape = (() if single else (len(rows),)) + x.shape[1:]
    out = out.reshape(shape)
    return Array(out) if shape else out[()]


class Relations:
    """Limits in the shape of an array. Model.add accepts them as a whole."""

    def __init__(self, items: np.ndarray):
        self.items = items

    def __bool__(self):
        raise TypeError("Limits have no truth value. Pass them to add")

    def __iter__(self):
        """Pairs of a position such as "0,2" and a limit."""
        for i in np.ndindex(self.items.shape):
            relation = self.items[i]
            if not isinstance(relation, Relation):  # numbers on both sides
                raise TypeError("Every limit needs at least one decision")
            yield ",".join(map(str, i)), relation


def _definitions(x: Expr, values: Mapping) -> Mapping:
    """The values of the functions that an expression uses."""
    owner = x.owner
    if not isinstance(owner, Definitions) or not any(owner.defined(k) for k in x.names()):
        return values

    return complete(SimpleNamespace(definitions=list(owner.made.values())), values)


def value(x, values: Mapping):
    """The number that an expression, or an array or dictionary of them, takes in a plan."""
    if isinstance(x, Mapping):
        return {k: value(e, values) for k, e in x.items()}
    if isinstance(x, (Array, np.ndarray, list, tuple)):
        items = _objects(x) if not isinstance(x, (list, tuple)) else np.array(x, dtype=object)
        out = np.empty(items.shape)
        for i in np.ndindex(items.shape):
            out[i] = value(items[i], values)
        return out
    if not isinstance(x, Expr):
        return float(x)
    values = _definitions(x, values)
    total = float(dot(x.terms, values, x.constant))
    total += sum(c * values[a] * values[b] for (a, b), c in x.quad.items())
    for (terms, constant), c in x.squares.items():
        total += c * dot(dict(terms), values, constant) ** 2
    return total
