"""One strict representation shared by the client, engines, CLI and server."""

from __future__ import annotations

import json
import math
from html import escape
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


def _name(s: str) -> str:
    if not s.strip() or not s.isprintable() or s != s.strip():
        raise ValueError("名前に空白だけの文字列、前後の空白、制御文字は使えません")
    return s


def _coefficient(x: float) -> float:
    if x and abs(x) <= 1e-12:
        raise ValueError("係数の絶対値が小さすぎます。単位を変更してください")
    return x


Name = Annotated[str, Field(min_length=1, max_length=256), AfterValidator(_name)]
Number = Annotated[float, Field(allow_inf_nan=False, ge=-1e12, le=1e12)]
Coefficient = Annotated[Number, AfterValidator(_coefficient)]
Kind = Literal["binary", "integer", "continuous"]
Engine = Literal[
    "auto",
    "portfolio",
    "highs",
    "cpsat",
    "knapsack",
    "assignment",
    "interval",
    "balance",
    "parity",
    "packing",
    "tour",
    "qubo",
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
                raise ValueError("binary の上下限には 0 または 1 を指定してください")
            if self.ub is None:
                object.__setattr__(self, "ub", 1.0)
        if self.lb is not None and self.ub is not None and self.lb > self.ub:
            raise ValueError(f"{self.name}: 下限が上限を超えています")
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


class Problem(Strict):
    name: Name = "EiyaOpt"
    sense: Literal["max", "min"]
    variables: list[Variable] = Field(min_length=1)
    constraints: list[Constraint] = Field(default_factory=list)
    objective: dict[Name, Coefficient] = Field(default_factory=dict)
    quadratic: list[Product] = Field(default_factory=list)
    offset: Number = 0.0

    @model_validator(mode="after")
    def check_symbols(self) -> Self:
        variables = {v.name for v in self.variables}
        if len(variables) != len(self.variables):
            raise ValueError("変数名が重複しています")
        rows: set[str] = set()
        for r in self.constraints:
            if r.name in rows:
                raise ValueError(f"制約名が重複しています ({r.name})")
            rows.add(r.name)
            for k in r.terms:
                if k not in variables:
                    raise ValueError(f"制約 {r.name} に未定義の変数 {k} があります")
        for k in self.objective:
            if k not in variables:
                raise ValueError(f"目的関数に未定義の変数 {k} があります")
        for q in self.quadratic:
            for k in (q.a, q.b):
                if k not in variables:
                    raise ValueError(f"目的関数の二次項に未定義の変数 {k} があります")
        return self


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
        return self.values[key if isinstance(key, str) else key.name]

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
                raise ValueError(f"JSON キーが重複しています ({k[:64]})")
            result[k] = v
        return result

    def number(s):
        x = float(s)
        if not math.isfinite(x):
            raise ValueError("有限の数値を指定してください")
        return x

    return json.loads(data, object_pairs_hook=unique, parse_constant=number, parse_float=number)
