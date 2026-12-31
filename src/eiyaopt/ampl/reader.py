"""Models in the nl format, which AMPL, Pyomo and JuMP write."""

from __future__ import annotations

import math
import re
from pathlib import Path

from .. import functions as f
from ..expressions import Relation, quicksum
from ..model import Model
from ..schema import Problem
from .binary import unpack

_MOST = 1_000_000  # variables or rows
_FAR = 1e12  # larger limits mean none
_LOG10 = math.log(10)


def _hyperbolic(x, sign):
    return (f.exp(x) + sign * f.exp(-x)) / 2


_UNARY = {
    15: abs, 16: lambda x: -x, 37: f.tanh, 38: f.tan, 39: f.sqrt,
    40: lambda x: _hyperbolic(x, -1), 41: f.sin, 42: lambda x: f.log(x) / _LOG10, 43: f.log,
    44: f.exp, 45: lambda x: _hyperbolic(x, 1), 46: f.cos, 77: lambda x: x**2,
}  # fmt: skip
_BINARY = {
    0: lambda a, b: a + b, 1: lambda a, b: a - b, 2: lambda a, b: a * b,
    3: lambda a, b: a / b, 5: lambda a, b: a**b, 76: lambda a, b: a**b, 78: lambda a, b: a**b,
}  # fmt: skip
_LISTS = {11: f.minimum, 12: f.maximum, 54: quicksum}


class _Reader:
    def __init__(self, text: str):
        self.lines = [line.split("#", 1)[0].strip() for line in text.splitlines()]
        self.at = 0
        self.known: list = []  # variables, then defined ones

    def next(self) -> str:
        if self.at >= len(self.lines):
            raise ValueError("The nl file ends too early")
        self.at += 1
        return self.lines[self.at - 1]

    def numbers(self) -> list[float]:
        return [float(x) for x in self.next().split()]

    def integers(self) -> list[int]:
        return [int(x) for x in self.next().split()]

    def expression(self):
        token = self.next()
        kind, rest = token[:1], token[1:]
        if kind in "nsl":
            return float(rest)
        if kind == "v":
            return self.known[int(rest)]
        if kind != "o":
            raise ValueError(f"The nl file uses “{token}”, which is not supported")
        code = int(rest)
        if code in _LISTS:
            return _LISTS[code]([self.expression() for _ in range(int(self.next()))])
        if code in _BINARY:
            a = self.expression()
            return _BINARY[code](a, self.expression())
        if code in _UNARY:
            return _UNARY[code](self.expression())
        raise ValueError(f"Operator {code} of the nl file is not supported")

    def linear(self, count: int):
        terms = []
        for _ in range(count):
            j, c = self.next().split()
            if float(c):
                terms.append(self.known[int(j)] * float(c))
        return quicksum(terms)

    def limits(self) -> tuple[float | None, float | None]:
        kind, *values = self.numbers()
        low, high = {
            0: lambda: values, 1: lambda: (None, values[0]), 2: lambda: (values[0], None),
            3: lambda: (None, None), 4: lambda: values * 2,
        }.get(int(kind), lambda: self.unknown("complementarity"))()  # fmt: skip
        return None if low is None or low <= -_FAR else low, None if (
            high is None or high >= _FAR
        ) else high

    @staticmethod
    def unknown(what):
        raise ValueError(f"The nl file uses {what}, which is not supported")


class _Header:
    """Ten lines of counts at the top of the file."""

    def __init__(self, lines: list[str]):
        rows = [[int(x) for x in line.split() if re.fullmatch(r"-?\d+", x)] for line in lines]
        self.columns, self.rows, *rest = rows[0]
        self.logical = len(rest) > 3 and rest[3] > 0
        self.curved, self.discrete = rows[3], rows[5]
        if not (0 < self.columns <= _MOST and 0 <= self.rows <= _MOST):
            raise ValueError("The size of the nl file is not supported")

    def whole(self) -> set[int]:
        """Positions of the integer variables. They close each group of variables."""
        in_rows, in_goals, in_both = (*self.curved, 0, 0)[:3]
        binaries, integers, both, rows, goals = (*self.discrete, 0, 0, 0, 0, 0)[:5]
        last = max(in_rows, in_goals)
        out: set[int] = set()
        for end, count in ((self.columns, binaries + integers), (in_both, both),
                           (in_rows, rows), (last, goals)):  # fmt: skip
            out.update(range(end - count, end))
        return out


class _File:
    """The segments of an nl file, collected until the model can be built."""

    def __init__(self, text: str, name: str, columns, rows):
        self.read = read = _Reader(text)
        read.next()
        head = _Header([read.next() for _ in range(9)])
        if head.logical:
            read.unknown("logical constraints")
        n, m, whole = head.columns, head.rows, head.whole()
        self.model = Model(name)
        self.columns = columns if columns and len(columns) == n else [f"x{i}" for i in range(n)]
        self.rows = rows if rows and len(rows) >= m else [f"c{i}" for i in range(m)]
        # Variables come first, since expressions need them. Their limits stand further below.
        read.known = [
            self.model.var(k, "integer" if i in whole else "continuous", lb=None)
            for i, k in enumerate(self.columns)
        ]
        self.curved, self.straight = [0.0] * m, [0.0] * m
        self.goal, self.sense, self.gradient = 0.0, 0, 0.0
        self.sides: list = [(None, None)] * m
        self.bounds: list = [(None, None)] * n

    def segment(self, line: str):
        read, kind, arguments = self.read, line[0], line[1:].split()
        first = int(arguments[0]) if arguments and re.fullmatch(r"-?\d+", arguments[0]) else 0
        if kind == "C":
            self.curved[first] = read.expression()
        elif kind == "O":
            value = read.expression()
            if first == 0:
                self.goal, self.sense = value, int(arguments[1])
        elif kind == "V":
            read.known += [0.0] * (first + 1 - len(read.known))
            part = read.linear(int(arguments[1]))
            read.known[first] = part + read.expression()
        elif kind == "J":
            self.straight[first] = read.linear(int(arguments[1]))
        elif kind == "G":
            part = read.linear(int(arguments[1]))
            self.gradient = part if first == 0 else self.gradient
        elif kind == "r":
            self.sides = [read.limits() for _ in self.sides]
        elif kind == "b":
            self.bounds = [read.limits() for _ in self.bounds]
        elif kind in "xdk":  # starting points and column lengths
            read.at += first
        elif kind == "S":
            read.at += int(arguments[1])
        else:
            read.unknown(f"the segment “{kind}”")

    def limit(self, name: str, body, low: float | None, high: float | None):
        if body.is_number:
            x = body.constant
            if (low is not None and x < low - 1e-9) or (high is not None and x > high + 1e-9):
                raise ValueError(f"The constraint {name} can never hold")
        elif low is not None and low == high:
            self.model.add(Relation(body - low, "=="), name)
        else:
            if high is not None:
                self.model.add(Relation(body - high, "<="), name)
            if low is not None:
                self.model.add(Relation(body - low, ">="), name if high is None else name + "'")

    def problem(self) -> Problem:
        model = self.model
        for k, (low, high) in zip(self.columns, self.bounds, strict=True):
            model.limit(k, low, high)
        for name, curved, straight, (low, high) in zip(
            self.rows, self.curved, self.straight, self.sides, strict=False
        ):
            self.limit(name, quicksum([curved, straight]), low, high)
        total = quicksum([self.goal, self.gradient])
        return (model.maximize if self.sense else model.minimize)(total).problem()


def loads(text: str, name: str = "model", columns=None, rows=None) -> Problem:
    """Read the text form of an nl file. Names of variables and rows are optional."""
    if text[:1] != "g":
        raise ValueError("This is not an nl file")
    file = _File(text, name, columns, rows)
    while file.read.at < len(file.read.lines):
        if line := file.read.next():
            file.segment(line)
    return file.problem()


def _names(path: Path) -> list[str] | None:
    if not path.exists():
        return None
    names = path.read_text(encoding="utf8").split("\n")
    names = [k.strip() for k in names if k.strip()]
    return names if len(set(names)) == len(names) else None


def load(path: str | Path) -> Problem:
    path = Path(path)
    data = path.read_bytes()
    text = unpack(data) if data[:1] == b"b" else data.decode("utf8", "replace")
    columns, rows = _names(path.with_suffix(".col")), _names(path.with_suffix(".row"))
    return loads(text, path.stem, columns, rows)
