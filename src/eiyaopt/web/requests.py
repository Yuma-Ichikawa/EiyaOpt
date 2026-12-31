"""The shape of every request."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from ..schema import Problem, Result, Strict
from ..schema import Request as Job


class SolveRequest(Job):
    lang: Literal["ja", "en"] = "en"
    watch: bool = False  # also send what a picture of the search needs


class ConvertRequest(Strict):
    content: str
    source: Literal["text", "json", "lp", "mps", "nl", "xlsx"] = "text"
    target: Literal["text", "json", "lp", "mps", "python"] | None = None
    name: str | None = None


class ExportRequest(Strict):
    model: Problem
    target: Literal["text", "json", "lp", "mps", "python"]


class ModelRequest(Strict):
    model: Problem


class DocumentRequest(Strict):
    model: Problem
    result: Result | None = None
    target: Literal["xlsx", "html"]
    lang: Literal["ja", "en"] = "en"


class AlternativesRequest(Strict):
    model: Problem
    result: Result
    count: int = Field(default=3, ge=1, le=10)
    within: float = Field(default=0.05, ge=0, le=1)
    time_limit: float = Field(default=5, gt=0, le=60)


class SweepRequest(Strict):
    model: Problem
    kind: Literal["rhs", "objective", "lb", "ub"]
    name: str
    start: float
    stop: float
    steps: int = Field(default=11, ge=2, le=51)
    time_limit: float = Field(default=5, gt=0, le=60)


class LandscapeRequest(Strict):
    model: Problem
    values: dict[str, float]
    axes: list[str] | None = Field(default=None, min_length=2, max_length=2)


class SaveRequest(Strict):
    name: str = Field(min_length=1, max_length=300)
    content: str
    base64: bool = False


class LinkRequest(Strict):
    url: str = Field(max_length=20_000)


class AnswerRequest(Strict):
    value: str | bool | float | None
