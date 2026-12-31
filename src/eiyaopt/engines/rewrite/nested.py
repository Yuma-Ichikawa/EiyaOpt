"""Functions of functions in a simpler form, above all logarithms of products and quotients.

x log(x / (x + y)) becomes x log x - x log(x + y). Terms with the same logarithm are then
collected, so that s log s with s = x + y appears wherever it can. Such terms are convex or
concave as a whole, while their parts are neither.
"""

from __future__ import annotations

import math

from ...expressions import Definitions, Expr, quicksum
from ...schema import Constraint, Definition, Problem, Product
from .convexify import needed


class _Work:
    def __init__(self, p: Problem):
        self.p = p
        self.limits = {v.name: v for v in p.decisions}
        self.made = Definitions()
        names = {*(v.name for v in p.variables), *(r.name for r in p.constraints)}
        self.made.taken = names.__contains__
        self.value = {k: Expr(self.made, {k: 1.0}) for k in self.limits}
        self.origin: dict[str, Definition] = {}  # new variable -> its definition
        self.logged: dict[str, tuple[Expr, str]] = {}  # variable of a * log -> a, the log

    def define(self, function, x, exponent=None, by=None) -> Expr:
        out = self.made.define(function, x, exponent, by)
        self.refresh()
        return out

    def sum(self, terms, constant=0.0) -> Expr:
        return quicksum([*(self.value[k] * c for k, c in terms.items()), constant])

    def least(self, x: Expr) -> float:
        """A lower bound, or minus infinity."""
        if not x.is_linear:
            return -math.inf
        total = x.constant
        for k, c in x.terms.items():
            v = self.limits.get(k)
            if v is not None:
                edge = v.lb if c > 0 else v.ub
                total += -math.inf if edge is None else c * edge
            else:
                total += 0.0 if c > 0 and self.positive(self.origin[k]) else -math.inf
        return total

    def positive(self, d: Definition) -> bool:
        """Whether a function is never negative."""
        x, y = Expr(self.made, d.terms, d.constant), Expr(self.made, d.by, d.by_constant)
        if d.function == "product":
            return self.least(x) >= 0 and self.least(y) >= 0
        if d.function == "max":
            return max(self.least(x), self.least(y)) >= 0
        if d.function == "power":
            return d.exponent % 2 != 1 or self.least(x) >= 0
        return d.function in ("exp", "abs")

    def log(self, x: Expr) -> Expr:
        lone = next(iter(x.terms)) if len(x.terms) == 1 and not x.constant else None
        d = self.origin.get(lone)
        scale = x.terms.get(lone, 0.0)
        if d is None or scale <= 0:
            return self.define("log", x)
        a, b = Expr(self.made, d.terms, d.constant), Expr(self.made, d.by, d.by_constant)
        if d.function == "product" and self.least(a) >= 0 and self.least(b) >= 0:
            return self.log(a) + self.log(b) + math.log(scale)
        if d.function == "power" and self.least(a) >= 0:
            return self.log(a) * d.exponent + math.log(scale)
        if d.function == "exp":
            return a + math.log(scale)
        return self.define("log", x)

    def power(self, x: Expr, exponent: float) -> Expr | None:
        """sqrt(a)^2 is a, and |a|^2 is a^2."""
        lone = next(iter(x.terms)) if len(x.terms) == 1 and not x.constant else None
        d = self.origin.get(lone)
        if d is None or x.terms[lone] <= 0:
            return None
        a, scale = Expr(self.made, d.terms, d.constant), x.terms[lone] ** exponent
        if d.function == "abs" and exponent % 2 == 0:
            return self.define("power", a, exponent) * scale
        if d.function == "power" and self.least(a) >= 0:
            both = d.exponent * exponent
            return (a if both == 1 else self.define("power", a, both)) * scale
        return None

    def is_log(self, k: str) -> bool:
        return k in self.origin and self.origin[k].function == "log"

    def product(self, x: Expr, y: Expr) -> Expr:
        for a, b in ((x, y), (y, x)):
            if not b.is_linear or not a.is_linear or not any(map(self.is_log, b.terms)):
                continue
            if any(map(self.is_log, a.terms)):
                break  # a product of logarithms stays as it is
            parts = [a * b.constant]
            other = Expr(self.made, {k: c for k, c in b.terms.items() if not self.is_log(k)})
            if other.terms:
                parts.append(self.product(a, other))
            for k in b.terms.keys() - other.terms.keys():
                out = self.define("product", a, by=Expr(self.made, {k: 1.0}))
                self.logged[next(iter(out.terms))] = a, k
                parts.append(out * b.terms[k])
            return quicksum(parts)
        return x * y

    def rebuild(self, d: Definition) -> Expr:
        x = self.made.lower(self.sum(d.terms, d.constant))
        self.refresh()
        if d.function == "log" and x.terms:
            return self.log(x)
        if d.function == "product":
            out = self.product(x, self.sum(d.by, d.by_constant))
            self.refresh()
            return out
        if d.function == "power" and (simple := self.power(x, d.exponent)) is not None:
            return simple
        by = self.sum(d.by, d.by_constant) if d.function == "max" else None
        return self.define(d.function, x, d.exponent, by)

    def refresh(self):
        for d in reversed(self.made.made.values()):
            if d.variable in self.origin:
                break
            self.origin[d.variable] = d

    def collect(self, x: Expr) -> Expr:
        """Bring terms with the same logarithm together, and split off the part s log s."""
        shares: dict[str, list[Expr]] = {}
        for k, c in x.terms.items():
            if k in self.logged:
                a, which = self.logged[k]
                shares.setdefault(which, []).append(a * c)
        if not shares:
            return x
        rest = {k: c for k, c in x.terms.items() if k not in self.logged}
        parts = [Expr(self.made, rest, x.constant, x.quad, x.squares)]
        for which, items in shares.items():
            total, d = quicksum(items), self.origin[which]
            s, by = Expr(self.made, d.terms, d.constant), Expr(self.made, {which: 1.0})
            ratios = [total.terms.get(k, 0.0) / c for k, c in s.terms.items()]
            best = max(
                ratios, key=lambda r: sum(math.isclose(r, q, rel_tol=1e-9) for q in ratios)
            )
            left = total - s * best if best else total
            size = max(map(abs, [*total.terms.values(), total.constant, 1e-300]))
            left = Expr(
                self.made,
                {k: c for k, c in left.terms.items() if abs(c) > 1e-12 * size},
                left.constant if abs(left.constant) > 1e-12 * size else 0.0,
            )
            if best:
                parts.append(self.define("product", s, by=by) * best)
            if left.terms:
                parts.append(self.define("product", left, by=by))
            elif left.constant:
                parts.append(by * left.constant)
        return quicksum(parts)


def simplify(p: Problem) -> Problem:
    kinds = {d.variable: d.function for d in p.definitions}
    nested = any(
        d.function == "power" and any(kinds.get(k) in ("power", "abs") for k in d.terms)
        for d in p.definitions
    )
    if "log" not in kinds.values() and not nested:
        return p
    work = _Work(p)
    for d in p.definitions:
        work.value[d.variable] = work.rebuild(d)
        work.refresh()
    goal = work.sum(p.objective, p.offset)
    goal = quicksum(
        [goal, *(work.product(work.value[q.a], work.value[q.b]) * q.c for q in p.quadratic)]
    )
    work.refresh()
    goal = work.made.finish(work.collect(goal))
    rows = []
    for r in p.constraints:
        x = work.made.lower(work.collect(work.sum(r.terms, -r.rhs)))
        rows.append(Constraint(name=r.name, terms=x.terms, op=r.op, rhs=0.0 - x.constant))
    # A limit on the value of a function becomes a row.
    for v in p.variables:
        if v.name in work.limits:
            continue
        for op, edge in ((">=", v.lb), ("<=", v.ub)):
            if edge is not None:
                x = work.made.lower(work.value[v.name] - edge)
                name = f"{v.name} {op}"
                rows.append(Constraint(name=name, terms=x.terms, op=op, rhs=0.0 - x.constant))
    terms, quadratic = dict(goal.terms), []
    for (a, b), c in goal.quad.items():
        same = work.made.find("power", {a: 1.0}, 2.0) if a == b else None
        if same is None:
            quadratic.append(Product(a=a, b=b, c=c))
        else:  # x^2 may cancel with an x^2 that came out of another function
            terms[same] = terms.get(same, 0.0) + c
    terms = {k: c for k, c in terms.items() if c}
    names = [*terms, *(k for q in quadratic for k in (q.a, q.b))]
    definitions = needed(work.made.made.values(), rows, names)
    kept = {d.variable for d in definitions}
    variables = [*p.decisions, *(v for v in work.made.variables() if v.name in kept)]
    return Problem(
        name=p.name, sense=p.sense, variables=variables, constraints=rows, objective=terms,
        offset=goal.constant, quadratic=quadratic, definitions=definitions,
    )  # fmt: skip
