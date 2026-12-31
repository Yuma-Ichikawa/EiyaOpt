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
        }.get(int(kind), lambda: self._unknown("complementarity"))()  # fmt: skip
        return None if low is None or low <= -_FAR else low, None if (
            high is None or high >= _FAR
        ) else high

    @staticmethod
    def _unknown(what):
        raise ValueError(f"The nl file uses {what}, which is not supported")


def _whole(n: int, header: list[list[int]]) -> set[int]:
    """Positions of the integer variables, which follow from counts in the header."""
    in_rows, in_goals, in_both = (*header[4], 0, 0)[:3]
    binaries, integers, both, rows, goals = (*header[6], 0, 0, 0, 0, 0)[:5]
    out = set(range(n - binaries - integers, n))
    out.update(range(in_both - both, in_both))
    out.update(range(in_rows - rows, in_rows))
    last = max(in_rows, in_goals)
    out.update(range(last - goals, last))
    return out


def loads(text: str, name: str = "model", columns=None, rows=None) -> Problem:
    """Read the text form of an nl file. Names of variables and rows are optional."""
    if text[:1] != "g":
        raise ValueError("This is not an nl file")
    read = _Reader(text)
    read.next()
    header = [[], *(
        [int(x) for x in read.next().split() if re.fullmatch(r"-?\d+", x)] for _ in range(9)
    )]  # fmt: skip
    n, m = header[1][:2]
    if n < 1 or n > 1_000_000 or m > 1_000_000:
        raise ValueError("The size of the nl file is not supported")
    if len(header[1]) > 5 and header[1][5]:
        read._unknown("logical constraints")
    whole = _whole(n, header)
    model = Model(name)
    names = columns if columns and len(columns) == n else [f"x{i}" for i in range(n)]
    labels = rows if rows and len(rows) >= m else [f"c{i}" for i in range(m)]
    # Variables come first, since expressions need them. Their limits stand further below.
    read.known = [model.var(k, "integer" if i in whole else "continuous", lb=None)
                  for i, k in enumerate(names)]  # fmt: skip
    curved, straight = [0.0] * m, [0.0] * m
    goal, sense, gradient = 0.0, 0, 0.0
    limits: list = [(None, None)] * m
    bounds: list = [(None, None)] * n
    while read.at < len(read.lines):
        line = read.next()
        if not line:
            continue
        kind, arguments = line[0], line[1:].split()
        first = int(arguments[0]) if arguments and re.fullmatch(r"-?\d+", arguments[0]) else 0
        if kind == "C":
            curved[first] = read.expression()
        elif kind == "O":
            value = read.expression()
            if first == 0:
                goal, sense = value, int(arguments[1])
        elif kind == "V":
            while len(read.known) <= first:
                read.known.append(0.0)
            part = read.linear(int(arguments[1]))
            read.known[first] = part + read.expression()
        elif kind == "J":
            straight[first] = read.linear(int(arguments[1]))
        elif kind == "G":
            part = read.linear(int(arguments[1]))
            gradient = part if first == 0 else gradient
        elif kind == "r":
            limits = [read.limits() for _ in range(m)]
        elif kind == "b":
            bounds = [read.limits() for _ in range(n)]
        elif kind in "xdk":
            read.at += first
        elif kind == "S":
            read.at += int(arguments[1])
        else:
            read._unknown(f"the segment “{kind}”")
    for k, (low, high) in zip(names, bounds, strict=True):
        v = model._vars[k]
        if v.kind == "integer" and (low, high) == (0, 1):
            v = v.model_copy(update={"kind": "binary"})
        model._vars[k] = v.model_copy(update={"lb": low, "ub": high})
    for i, (low, high) in enumerate(limits):
        body = quicksum([curved[i], straight[i]])
        if body.is_number:
            if (low is not None and body.constant < low - 1e-9) or (
                high is not None and body.constant > high + 1e-9
            ):
                raise ValueError(f"The constraint {labels[i]} can never hold")
            continue
        if low is not None and low == high:
            model.add(Relation(body - low, "=="), labels[i])
            continue
        for limit, op, mark in ((high, "<=", ""), (low, ">=", "'" if high is not None else "")):
            if limit is not None:
                model.add(Relation(body - limit, op), labels[i] + mark)
    total = quicksum([goal, gradient])
    return (model.maximize if sense else model.minimize)(total).problem()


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
