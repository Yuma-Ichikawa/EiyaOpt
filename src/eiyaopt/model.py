"""A small modelling DSL with ownership checks and exact logic linearizations."""

from __future__ import annotations

from collections.abc import Iterable
from itertools import pairwise
from math import inf, isfinite

import numpy as np

from .arrays import Array, Relations
from .expressions import Definitions, Expr, Relation, Var, _scalar, quicksum
from .schema import Constraint, Goal, Kind, Problem, Product, Variable
from .solver import solve


class Model(Definitions):
    def __init__(self, name: str = "EiyaOpt"):
        super().__init__()
        self.name = name
        self._vars: dict[str, Variable] = {}
        self._rows: dict[str, Constraint] = {}
        self._objective = None
        self._sense = None
        self._goals: list[Goal] = []

    def taken(self, name: str) -> bool:
        return name in self._vars

    def var(
        self,
        name: str,
        kind: Kind = "continuous",
        *,
        lb: float | None = 0,
        ub: float | None = None,
    ) -> Var:
        if name in self._vars:
            raise ValueError(f"Variable {name} already exists")
        self._vars[name] = Variable(name=name, kind=kind, lb=lb, ub=ub)
        return Var(self, name)

    def limit(self, x: Var | str, lb: float | None, ub: float | None):
        """New limits for a variable. A whole number between 0 and 1 becomes binary."""
        name = x if isinstance(x, str) else x.name
        kind = self._vars[name].kind
        if kind == "integer" and (lb, ub) == (0, 1):
            kind = "binary"
        self._vars[name] = Variable(name=name, kind=kind, lb=lb, ub=ub)
        return self

    def binary(self, name: str) -> Var:
        return self.var(name, "binary")

    def integer(self, name: str, *, lb=0, ub=None) -> Var:
        return self.var(name, "integer", lb=lb, ub=ub)

    def vars(self, names: Iterable, kind: Kind = "continuous", *, lb=0, ub=None, prefix="x"):
        """Create one variable per key and return them as a dictionary."""
        out = {}
        for key in names:
            label = ",".join(map(str, key)) if isinstance(key, tuple) else str(key)
            out[key] = self.var(f"{prefix}[{label}]", kind, lb=lb, ub=ub)
        return out

    def array(self, shape, kind: Kind = "continuous", *, lb=0, ub=None, name="x") -> Array:
        """Decisions in the shape of a NumPy array. Limits may be arrays of the same shape."""
        shape = (shape,) if isinstance(shape, int) else tuple(shape)
        low, high = (np.broadcast_to(np.asarray(b, dtype=object), shape) for b in (lb, ub))
        out = np.empty(shape, dtype=object)
        for i in np.ndindex(shape):
            ends = [None if b is None else float(b) for b in (low[i], high[i])]
            ends = [None if b is None or not isfinite(b) else b for b in ends]
            label = f"{name}[{','.join(map(str, i))}]"
            out[i] = self.var(label, kind, lb=ends[0], ub=ends[1])
        return Array(out)

    @staticmethod
    def _fresh(prefix, used):
        i = len(used) + 1
        while f"{prefix}{i}" in used:
            i += 1
        return f"{prefix}{i}"

    def _own(self, expr):
        if expr.owner is not None and expr.owner is not self:
            raise ValueError("This expression belongs to another model")
        return expr

    def add(self, rel: Relation | Relations, name: str | None = None):
        """Add a limit such as x + y <= 3, or an array of them such as A @ x <= b."""
        if isinstance(rel, Relations):
            name = name or self._fresh("c", self._rows)
            for position, one in rel:
                self.add(one, f"{name}[{position}]" if position else name)
            return self
        if not isinstance(rel, Relation):
            raise TypeError("Write a constraint like x + y <= 3")
        expr = self.lower(self._own(rel.expr))
        if name is None:
            name = self._fresh("c", self._rows)
        if name in self._rows:
            raise ValueError(f"Constraint {name} already exists")
        self._rows[name] = Constraint(name=name, terms=expr.terms, op=rel.op, rhs=-expr.constant)
        return self

    # Logic helpers. Each one is exact and needs finite bounds, never a guessed big-M.

    def bounds(self, expr) -> tuple[float, float]:
        """Smallest interval implied by the variable bounds. Ends may be infinite."""
        expr = self._own(quicksum([expr]))
        if not expr.is_linear:
            raise ValueError("The range of a product of variables is unknown")
        lo = hi = expr.constant
        for k, c in expr.terms.items():
            v = self._vars.get(k) or Variable(name=k, lb=None)  # a function may be unbounded
            a = -inf if v.lb is None else v.lb
            b = inf if v.ub is None else v.ub
            lo += c * (a if c > 0 else b)
            hi += c * (b if c > 0 else a)
        return lo, hi

    def indicator(self, switch: Var, rel: Relation, name: str | None = None, *, active=1):
        """Enforce rel whenever the binary switch equals active."""
        if not isinstance(switch, Var) or self._vars[switch.name].kind != "binary":
            raise TypeError("The condition of indicator must be a binary variable")
        off = 1 - switch if active else 1 * switch
        name = name or self._fresh("indicator", self._rows)
        lo, hi = self.bounds(rel.expr)
        if (rel.op != ">=" and hi == inf) or (rel.op != "<=" and lo == -inf):
            raise ValueError(f"{name}: every variable in the expression needs finite bounds")
        both = rel.op == "=="
        if rel.op != ">=":
            self.add(rel.expr <= max(hi, 0) * off, name + "#ub" if both else name)
        if rel.op != "<=":
            self.add(rel.expr >= min(lo, 0) * off, name + "#lb" if both else name)
        return self

    def max_of(self, exprs, name: str | None = None) -> Var:
        """A new variable equal to the largest expression."""
        exprs = [self._own(quicksum([e])) for e in exprs]
        if not exprs:
            raise ValueError("Give at least one expression")
        name = name or self._fresh("max", self._vars)
        ranges = [self.bounds(e) for e in exprs]
        if any(not (isfinite(a) and isfinite(b)) for a, b in ranges):
            raise ValueError(f"{name}: every variable in the expression needs finite bounds")
        top = max(b for _, b in ranges)
        y = self.var(name, lb=max(a for a, _ in ranges), ub=top)
        picks = [self.binary(f"{name}#{i}") for i in range(len(exprs))]
        self.add(quicksum(picks) == 1, name + "#pick")
        for i, (e, b, (lo, _)) in enumerate(zip(exprs, picks, ranges, strict=True)):
            self.add(y >= e, f"{name}#ge{i}")
            self.add(y <= e + (top - lo) * (1 - b), f"{name}#le{i}")
        return y

    def min_of(self, exprs, name: str | None = None) -> Expr:
        return -self.max_of([-quicksum([e]) for e in exprs], name)

    def abs_of(self, expr, name: str | None = None) -> Var:
        expr = quicksum([expr])
        return self.max_of([expr, -expr], name or self._fresh("abs", self._vars))

    def piecewise(self, x, points, name: str | None = None) -> Var:
        """A new variable y = f(x) through the given (x, y) breakpoints."""
        points = [(_scalar(a), _scalar(b)) for a, b in points]
        if len(points) < 2 or any(p[0] >= q[0] for p, q in pairwise(points)):
            raise ValueError("A piecewise function needs at least two points with increasing x")
        name = name or self._fresh("pwl", self._vars)
        ys = [b for _, b in points]
        y = self.var(name, lb=min(ys), ub=max(ys))
        w = [self.var(f"{name}#w{i}", ub=1) for i in range(len(points))]
        s = [self.binary(f"{name}#s{i}") for i in range(len(points) - 1)]
        self.add(quicksum(w) == 1, name + "#convex").add(quicksum(s) == 1, name + "#segment")
        for i, v in enumerate(w):
            self.add(v <= quicksum(s[max(0, i - 1) : i + 1]), f"{name}#adjacent{i}")
        self.add(quicksum(p[0] * v for p, v in zip(points, w)) == x, name + "#x")
        self.add(quicksum(p[1] * v for p, v in zip(points, w)) == y, name + "#y")
        return y

    def minimize(self, expr):
        self._objective = self._own(quicksum([expr]))
        self._sense = "min"
        return self

    def maximize(self, expr):
        self._objective = self._own(quicksum([expr]))
        self._sense = "max"
        return self

    def _then(self, sense: str, expr, name: str | None, within: float):
        if self._objective is None:
            raise ValueError("Set the first goal with maximize or minimize")
        value = self.lower(self._own(quicksum([expr])))
        name = name or f"goal {len(self._goals) + 2}"
        self._goals.append(
            Goal(
                name=name, sense=sense, objective=value.terms, offset=value.constant,
                within=within,
            )
        )  # fmt: skip
        return self

    def then_minimize(self, expr, name: str | None = None, *, within: float = 0):
        """A further goal, for the plans that keep the goal before it at its best value.

        within=0.05 lets it take up to five percent of the goal before it.
        """
        return self._then("min", expr, name, within)

    def then_maximize(self, expr, name: str | None = None, *, within: float = 0):
        """A further goal to maximize. See then_minimize."""
        return self._then("max", expr, name, within)

    def problem(self) -> Problem:
        if self._objective is None:
            raise ValueError("Set an objective with maximize or minimize")
        goal = self.finish(self._objective)
        return Problem(
            name=self.name,
            sense=self._sense,
            variables=[*self._vars.values(), *self.variables()],
            definitions=list(self.made.values()),
            objective=goal.terms,
            offset=goal.constant,
            quadratic=[Product(a=a, b=b, c=c) for (a, b), c in goal.quad.items()],
            constraints=list(self._rows.values()),
            goals=self._goals,
        )

    def draw(self, plan, lang: str = "en"):
        """The plan as a page: routes on a map, schedules over time, full boxes, and the numbers.

        A notebook shows it below the cell. `draw(plan).save("plan.html")` writes a file.
        """
        from .notebook import Page
        from .report import page

        return Page(page(self.problem(), plan, lang, model=False))

    def solve(self, **options):
        return solve(self.problem(), **options)
