"""A model for the search over boxes that says more about its products.

Products of decisions become sums of squares where that shows convexity, and linear rows are
multiplied by variables where the products are known already. Every plan keeps its value.
"""

from __future__ import annotations

from ...expressions import Definitions, Expr
from ...schema import Constraint, Problem
from . import squares

_MOST_ROWS = 400  # rows that multiplication may add
_LONGEST = 40  # terms of a row that is worth multiplying


def _lone(terms: dict[str, float]) -> str | None:
    """The variable of a sum that is nothing else."""
    return next(iter(terms)) if len(terms) == 1 and 1 in terms.values() else None


def _switched(p: Problem) -> dict[str, float]:
    """Variables that are zero unless a yes/no decision is taken, and their largest size."""
    kinds = {v.name: v for v in p.variables}
    sides: dict[tuple[str, str], dict[int, float]] = {}
    for r in p.constraints:
        if r.rhs or len(r.terms) != 2 or r.op == "==":
            continue
        for x, z in (r.terms, reversed(r.terms)):
            if kinds[z].kind != "binary" or kinds[x].kind == "binary" or not r.terms[x]:
                continue
            upper = (r.terms[x] > 0) == (r.op == "<=")
            sides.setdefault((x, z), {})[1 if upper else -1] = -r.terms[z] / r.terms[x]
    out: dict[str, float] = {}
    for (x, _), limit in sides.items():
        low = limit.get(-1, 0.0 if kinds[x].lb == 0 else None)
        high = limit.get(1, 0.0 if kinds[x].ub == 0 else None)
        if low is not None and high is not None:
            size = max(abs(low), abs(high))
            out[x] = min(size, out.get(x, size))
    return {k: size for k, size in out.items() if size}


class _Work:
    def __init__(self, p: Problem):
        self.p = p
        self.made = Definitions.of(p)
        self.names = {*(v.name for v in p.variables), *(r.name for r in p.constraints)}
        self.made.taken = self.names.__contains__
        self.known: dict[tuple[str, str], str] = {}  # pair of decisions -> their product
        self.parts: dict[str, tuple[tuple[str, str], float]] = {}  # variable -> pair, shift
        defined = {d.variable for d in p.definitions}
        for d in p.definitions:
            sides = [_lone(d.terms), _lone(d.by)]
            if d.function == "power" and d.exponent == 2 and sides[0] not in defined:
                if sides[0]:
                    self.parts[d.variable] = (sides[0], sides[0]), d.constant
                continue
            plain = d.function == "product" and not d.constant and not d.by_constant
            if plain and all(sides) and defined.isdisjoint(sides):
                self.parts[d.variable] = tuple(sorted(sides)), 0.0
        self.known = {pair: k for k, (pair, shift) in self.parts.items() if not shift}
        self.switched = _switched(p)

    def variable(self, name: str) -> Expr:
        return Expr(self.made, {name: 1.0})

    def square(self, terms, shift=0.0) -> str:
        found = self.made.define("power", Expr(self.made, dict(terms), shift), 2.0)
        return next(iter(found.terms))

    def product(self, x: str, y: str) -> str:
        pair = (x, y) if x <= y else (y, x)
        if pair not in self.known:
            made = (
                self.square({x: 1.0})
                if x == y
                else next(iter(self.made.define(
                    "product", self.variable(pair[0]), by=self.variable(pair[1])
                ).terms))
            )  # fmt: skip
            self.known[pair] = made
        return self.known[pair]

    def goal(self) -> tuple[dict[str, float], float]:
        """The objective without products."""
        p, sign = self.p, 1.0 if self.p.sense == "min" else -1.0
        quadratic: dict[tuple[str, str], float] = {}
        for q in p.quadratic:
            key = (q.a, q.b) if q.a <= q.b else (q.b, q.a)
            quadratic[key] = quadratic.get(key, 0.0) + sign * q.c
        linear = {k: sign * c for k, c in p.objective.items()}
        found, products, linear, constant = squares.complete(quadratic, linear, self.switched)
        mixed = {k for a, b in products if a != b for k in (a, b)}
        total = dict(linear)

        def add(k, c):
            total[k] = total.get(k, 0.0) + c

        for d, form, shift in found:
            add(self.square(form, shift), d)
        for (a, b), c in products.items():
            if a == b and a not in mixed:  # c x^2 + t x = c (x + t / 2c)^2 - t^2 / 4c is tighter
                shift = total.pop(a, 0.0) / (2 * c)
                constant -= c * shift * shift
                add(self.square({a: 1.0}, shift), c)
            else:
                add(self.product(a, b), c)
        return {k: sign * c for k, c in total.items() if c}, p.offset + sign * constant

    def row(self, r: Constraint) -> Constraint:
        """The row with squares of sums in place of products, if its quadratic part is convex."""
        inside = {k: self.parts[k] for k in r.terms if k in self.parts}
        if r.op == "==" or not any(x != y for (x, y), _ in inside.values()):
            return r
        sign, constant = 1.0 if r.op == "<=" else -1.0, 0.0
        quadratic: dict[tuple[str, str], float] = {}
        linear = {k: sign * c for k, c in r.terms.items() if k not in inside}
        for k, (pair, shift) in inside.items():
            c = sign * r.terms[k]
            quadratic[pair] = quadratic.get(pair, 0.0) + c
            if shift:
                linear[pair[0]] = linear.get(pair[0], 0.0) + 2 * c * shift
                constant += c * shift * shift
        found, products, linear, moved = squares.complete(quadratic, linear, self.switched)
        if not any(len(form) > 1 for _, form, _ in found):
            return r
        total = dict(linear)
        for name, c in (
            *((self.square(form, shift), d) for d, form, shift in found),
            *((self.product(*pair), c) for pair, c in products.items()),
        ):
            total[name] = total.get(name, 0.0) + c
        terms = {k: sign * c for k, c in total.items() if c}
        return Constraint(
            name=r.name, terms=terms, op=r.op, rhs=r.rhs - sign * (constant + moved)
        )

    def multiplied(self, rows: list[Constraint]) -> list[Constraint]:
        """Rows times a variable, after Sherali and Adams, where the products exist already."""
        defined = {d.variable for d in self.p.definitions}
        partners: dict[str, set[str]] = {}
        for x, y in self.known:
            partners.setdefault(x, set()).add(y)
            partners.setdefault(y, set()).add(x)
        out: list[Constraint] = []
        for r in rows:
            if len(r.terms) > _LONGEST or not r.terms.keys().isdisjoint(defined) or r.op != "==":
                continue
            near: dict[str, int] = {}
            for k in r.terms:
                for y in partners.get(k, ()):
                    near[y] = near.get(y, 0) + 1
            for y, count in near.items():
                if 2 * count < len(r.terms) or len(out) >= _MOST_ROWS:
                    continue
                terms = {self.product(k, y): c for k, c in r.terms.items() if c}
                if r.rhs:
                    terms[y] = terms.get(y, 0.0) - r.rhs
                name = f"{r.name} * {y}"[:250]
                while name in self.names:
                    name += "'"
                self.names.add(name)
                out.append(Constraint(name=name, terms=terms, op="==", rhs=0.0))
        return out


def needed(definitions, rows, goal):
    """Definitions that something refers to, or whose variable has limits of its own."""
    used = {k for r in rows for k in r.terms} | set(goal)
    out = []
    for d in reversed(list(definitions)):
        # Functions with a domain say something even if nobody uses their value.
        partial = d.function == "log" or d.function == "power" and d.exponent != 2
        if d.variable in used or partial:
            out.append(d)
            used.update(d.terms, d.by)
    return out[::-1]


def convexify(p: Problem) -> Problem:
    work = _Work(p)
    goal, offset = work.goal()
    rows = [work.row(r) for r in p.constraints]
    rows += work.multiplied(rows)
    limited = {
        v.name for v in p.variables if v.lb is not None or v.ub is not None
    } & {d.variable for d in p.definitions}  # fmt: skip
    definitions = list(work.made.made.values())
    if not limited:
        definitions = needed(definitions, rows, goal)
    kept = {d.variable for d in definitions}
    variables = [*p.decisions, *(v for v in work.made.variables() if v.name in kept)]
    if limited:
        own = {v.name: v for v in p.variables}
        variables = [own.get(v.name, v) for v in variables]
    return Problem(
        name=p.name, sense=p.sense, variables=variables, constraints=rows, objective=goal,
        offset=offset, definitions=definitions,
    )  # fmt: skip
