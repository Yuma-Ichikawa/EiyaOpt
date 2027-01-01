"""One strict representation shared by the client, engines, CLI and server."""

from __future__ import annotations

import json
import math
from html import escape
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


def _name(s: str) -> str:
    if not s.strip() or not s.isprintable() or s != s.strip():
        raise ValueError(
            "Names cannot be blank, start or end with spaces, or contain control characters"
        )
    return s


def _coefficient(x: float) -> float:
    if x and abs(x) <= 1e-12:
        raise ValueError("A coefficient is too close to 0. Change the unit")
    return x


Name = Annotated[str, Field(min_length=1, max_length=256), AfterValidator(_name)]
Number = Annotated[float, Field(allow_inf_nan=False, ge=-1e12, le=1e12)]
Coefficient = Annotated[Number, AfterValidator(_coefficient)]
Kind = Literal["binary", "integer", "continuous"]
Engine = Literal[
    "auto",
    "portfolio",
    "eiya",
    "highs",
    "cpsat",
    "spatial",
    "selection",
    "knapsack",
    "assignment",
    "interval",
    "balance",
    "parity",
    "packing",
    "tour",
    "location",
    "routes",
    "coloring",
    "makespan",
    "stable",
    "qubo",
    "semidefinite",
    "cuopt",
]


class Strict(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
        allow_inf_nan=False,
        revalidate_instances="always",
    )


class Variable(Strict):
    name: Name
    kind: Kind = "continuous"
    lb: Number | None = 0.0
    ub: Number | None = None

    @model_validator(mode="after")
    def bounds(self) -> Self:
        if self.kind == "binary":
            if self.lb not in (0, 1) or self.ub not in (0, 1, None):
                raise ValueError("Bounds of a binary variable must be 0 or 1")
            if self.ub is None:
                object.__setattr__(self, "ub", 1.0)
        if self.lb is not None and self.ub is not None and self.lb > self.ub:
            raise ValueError(f"{self.name}: the lower bound exceeds the upper bound")
        return self


class Constraint(Strict):
    name: Name
    terms: dict[Name, Coefficient]
    op: Literal["<=", ">=", "=="]
    rhs: Number


class Product(Strict):
    """One quadratic objective term: c * a * b. A square repeats the same name."""

    a: Name
    b: Name
    c: Coefficient


class Definition(Strict):
    """A variable that equals a function: variable = function(terms + constant).

    A product and a max have a second argument in `by`. A power needs an `exponent`.
    """

    variable: Name
    function: Literal["product", "max", "power", "exp", "log", "sin", "cos", "tanh", "abs"]
    terms: dict[Name, Coefficient]
    constant: Number = 0.0
    by: dict[Name, Coefficient] = Field(default_factory=dict)
    by_constant: Number = 0.0
    exponent: Annotated[float, Field(allow_inf_nan=False, ge=-64, le=64)] | None = None

    @model_validator(mode="after")
    def arguments(self) -> Self:
        if (self.function == "power") != (self.exponent is not None):
            raise ValueError(f"{self.variable}: only a power has an exponent, and it needs one")
        if self.function not in ("product", "max") and (self.by or self.by_constant):
            raise ValueError(f"{self.variable}: {self.function} has only one argument")
        return self


class Goal(Strict):
    """A further goal. It decides among the plans that are good enough for the goals before it."""

    name: Name = "second goal"
    sense: Literal["max", "min"]
    objective: dict[Name, Coefficient]
    offset: Number = 0.0
    within: float = Field(
        default=0.0, ge=0, le=1, description="Share of the goal before it that may be given up"
    )


class Problem(Strict):
    name: Name = "EiyaOpt"
    sense: Literal["max", "min"]
    variables: list[Variable] = Field(min_length=1)
    constraints: list[Constraint] = Field(default_factory=list)
    objective: dict[Name, Coefficient] = Field(default_factory=dict)
    quadratic: list[Product] = Field(default_factory=list)
    offset: Number = 0.0
    definitions: list[Definition] = Field(default_factory=list)
    goals: list[Goal] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def check_symbols(self) -> Self:
        variables = {v.name for v in self.variables}
        if len(variables) != len(self.variables):
            raise ValueError("Duplicate variable name")
        rows: set[str] = set()
        for r in self.constraints:
            if r.name in rows:
                raise ValueError(f"Duplicate constraint name: {r.name}")
            rows.add(r.name)
            for k in r.terms:
                if k not in variables:
                    raise ValueError(f"Constraint {r.name} uses the undefined variable {k}")
        for k in self.objective:
            if k not in variables:
                raise ValueError(f"The objective uses the undefined variable {k}")
        for q in self.quadratic:
            for k in (q.a, q.b):
                if k not in variables:
                    raise ValueError(f"A quadratic term uses the undefined variable {k}")
        for goal in self.goals:
            for k in goal.objective:
                if k not in variables:
                    raise ValueError(f"The goal {goal.name} uses the undefined variable {k}")
        if len({goal.name for goal in self.goals}) != len(self.goals):
            raise ValueError("Two goals have the same name")
        self._check_definitions(variables)
        return self

    @property
    def decisions(self) -> list[Variable]:
        """The variables that a person decides, without those that stand for functions."""
        defined = {d.variable for d in self.definitions}
        return [v for v in self.variables if v.name not in defined]

    def _check_definitions(self, variables: set[str]):
        kinds = {v.name: v.kind for v in self.variables}
        later = {d.variable for d in self.definitions}
        if len(later) != len(self.definitions):
            raise ValueError("A variable has two definitions")
        for d in self.definitions:
            if kinds.get(d.variable) != "continuous":
                raise ValueError(f"The definition of {d.variable} needs a continuous variable")
            for k in (*d.terms, *d.by):
                if k not in variables:
                    raise ValueError(f"The definition of {d.variable} uses the undefined {k}")
                if k in later:
                    raise ValueError(f"{d.variable} is defined before {k}, which it needs")
            later.discard(d.variable)


class Options(Strict):
    engine: Engine = "auto"
    time_limit: float = Field(default=30.0, gt=0, le=86400)
    relative_gap: float = Field(default=0.0, ge=0, le=1)
    seed: int = Field(default=0, ge=0, le=2147483647)
    threads: int = Field(
        default=0, ge=0, le=256, description="0 uses the available cores, 1 is reproducible"
    )


class Request(Options):
    model: Problem


class Result(Strict):
    status: Literal[
        "optimal",
        "feasible",
        "infeasible",
        "unbounded",
        "infeasible_or_unbounded",
        "limit",
        "error",
    ]
    engine: str
    objective: int | float | None = None
    values: dict[str, int | float] = Field(default_factory=dict)
    bound: int | float | None = None
    gap: float | None = None
    elapsed: float = 0.0
    message: str = ""
    details: dict[str, Any] = Field(default_factory=dict)

    def __getitem__(self, key: Any):
        """The value of a decision, by name. Expressions, arrays and dictionaries work too."""
        if isinstance(key, str):
            return self.values[key]
        if hasattr(key, "name"):
            return self.values[key.name]
        from .arrays import value

        return value(key, self.values)

    def to_frame(self):
        """Variables and values as a pandas data frame."""
        import pandas as pd

        return pd.DataFrame({"variable": list(self.values), "value": list(self.values.values())})

    def _repr_html_(self) -> str:
        rows = "".join(
            f"<tr><td>{escape(k)}</td><td style='text-align:right'>{x:,.6g}</td></tr>"
            for k, x in list(self.values.items())[:50]
        )
        more = f"<p>+{len(self.values) - 50}</p>" if len(self.values) > 50 else ""
        value = "" if self.objective is None else f" · {self.objective:,.10g}"
        head = (
            f"<b>{escape(self.status)}</b>{value} · {escape(self.engine)} · {self.elapsed:.3f} s"
        )
        return f"<div>{head}<table>{rows}</table>{more}</div>"


def loads(data: str | bytes):
    """Reject duplicate keys, NaN and infinities before validation."""

    def unique(pairs):
        result = {}
        for k, v in pairs:
            if k in result:
                raise ValueError(f"Duplicate JSON key: {k[:64]}")
            result[k] = v
        return result

    def number(s):
        x = float(s)
        if not math.isfinite(x):
            raise ValueError("Numbers must be finite")
        return x

    return json.loads(data, object_pairs_hook=unique, parse_constant=number, parse_float=number)
