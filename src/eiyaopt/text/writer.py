"""Write models in the text format."""

from __future__ import annotations

import re

from ..schema import Problem
from .line import FUNCTIONS, GOALS, KINDS, NAME, SYMBOLS, TITLES


def number(x: float) -> str:
    return str(int(x)) if float(x).is_integer() and abs(x) < 1e15 else repr(float(x))


def _quote(k: str) -> str:
    plain = re.fullmatch(NAME, k) and k.lower() not in {*GOALS, *KINDS, *TITLES, *FUNCTIONS}
    return k if plain and k == k.translate(SYMBOLS) else f"`{k}`"


class _Writer:
    """Writes sums, with functions in place of the variables that stand for them."""

    def __init__(self, definitions):
        self.written: dict[str, str] = {}
        self.below: dict[str, str] = {}  # what a quotient divides by
        self.least: dict[str, str] = {}  # min(x, y) for -max(-x, -y)
        for d in definitions:
            self.written[d.variable] = self.function(d)
            if d.function == "power" and d.exponent == -1:
                self.below[d.variable] = self.inside(d.terms, d.constant)
            if d.function == "max":
                sides = ((d.terms, d.constant), (d.by, d.by_constant))
                if all(x <= 0 for terms, c in sides for x in (*terms.values(), c)):
                    flipped = (self.sum({k: -x for k, x in t.items()}, (), -c) for t, c in sides)
                    self.least[d.variable] = f"min({', '.join(flipped)})"

    def name(self, k: str) -> str:
        return self.written.get(k) or _quote(k)

    def inside(self, terms, constant) -> str:
        """An argument, in parentheses unless it is a single variable or a function."""
        if len(terms) == 1 and not constant and 1 in terms.values():
            return self.factor(next(iter(terms)))
        return f"({self.sum(terms, (), constant)})"

    def function(self, d) -> str:
        if d.function == "product":
            return f"{self.inside(d.terms, d.constant)} * {self.inside(d.by, d.by_constant)}"
        if d.function == "power" and d.exponent == -1:
            return f"1 / {self.inside(d.terms, d.constant)}"
        if d.function == "power" and d.exponent != 0.5:
            return f"{self.inside(d.terms, d.constant)}^{number(d.exponent)}"
        if d.function == "max":
            return (
                f"max({self.sum(d.terms, (), d.constant)}, {self.sum(d.by, (), d.by_constant)})"
            )
        name = "sqrt" if d.function == "power" else d.function
        return f"{name}({self.sum(d.terms, (), d.constant)})"

    def factor(self, k: str) -> str:
        """A name, or a function that stays together when it is multiplied."""
        text = self.name(k)
        return (
            text
            if k not in self.written or text.endswith(")") and " " not in text
            else f"({text})"
        )

    def product(self, q) -> str:
        if q.a == q.b:
            return f"{self.factor(q.a)}^2"
        for over, under in ((q.a, q.b), (q.b, q.a)):
            if under in self.below:
                return f"{self.factor(over)} / {self.below[under]}"
        return f"{self.factor(q.a)} * {self.factor(q.b)}"

    def sum(self, terms, products=(), offset=0.0) -> str:
        out = []
        parts = []
        for k, c in terms.items():
            if c < 0 and k in self.least:
                parts.append((-c, self.least[k]))
            elif c:
                parts.append((c, self.name(k) if abs(c) == 1 else self.factor(k)))
        parts += [(q.c, self.product(q)) for q in products]
        if offset or not parts:
            parts.append((offset, ""))
        for c, body in parts:
            sign = "-" if c < 0 else "+"
            size = "" if abs(c) == 1 and body else number(abs(c))
            piece = f"{size} {body}".strip()
            out.append((f"{sign} " if out else "-" if c < 0 else "") + piece)
        return " ".join(out)


def dump(p: Problem) -> str:
    """Write a problem in the text format. parse(dump(p)) describes the same model."""
    write, defined = _Writer(p.definitions), {d.variable for d in p.definitions}
    lines = [f"# {p.name}", f"{p.sense}: {write.sum(p.objective, p.quadratic, p.offset)}"]
    for goal in p.goals:
        share = f" within {number(100 * goal.within)}%" if goal.within else ""
        value = write.sum(goal.objective, (), goal.offset)
        lines.append(f"then {goal.sense}{share}: {_quote(goal.name)} = {value}")
    lines.append("")
    for r in p.constraints:
        op = "=" if r.op == "==" else r.op
        lines.append(f"{_quote(r.name)}: {write.sum(r.terms)} {op} {number(r.rhs)}")
    lines.append("")
    objective = {*p.objective, *(k for q in p.quadratic for k in (q.a, q.b))}
    mentioned = objective.union(
        *(r.terms for r in p.constraints), *(goal.objective for goal in p.goals)
    )
    for v in p.variables:
        k = _quote(v.name)
        if v.name in defined:
            continue
        if v.kind == "binary" and (v.lb, v.ub) == (0, 1):
            continue
        if v.lb is None and v.ub is None:
            lines.append(f"free {k}")
        elif v.lb is None:
            lines += [f"free {k}", f"{k} <= {number(v.ub)}"]
        elif v.lb == v.ub:
            lines.append(f"{k} = {number(v.lb)}")
        elif v.ub is not None:
            lines.append(f"{number(v.lb)} <= {k} <= {number(v.ub)}")
        elif v.lb or v.name not in mentioned:
            lines.append(f"{k} >= {number(v.lb)}")
    for keyword, kind in (("int", "integer"), ("bin", "binary")):
        names = [_quote(v.name) for v in p.variables if v.kind == kind]
        for i in range(0, len(names), 12):
            lines.append(f"{keyword} {', '.join(names[i : i + 12])}")
    return "\n".join(lines).replace("\n\n\n", "\n\n").strip() + "\n"
