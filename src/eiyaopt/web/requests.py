"""The shape of every request."""

from __future__ import annotations

from typing import Literal

from pydantic import ConfigDict, Field

from ..schema import Problem, Result, Strict
from ..schema import Request as Job


class Given(Result):
    """A result that comes back. What the server told about it, such as its picture, is ignored."""

    model_config = ConfigDict(extra="ignore")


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
    lang: Literal["ja", "en"] = "en"


class DocumentRequest(Strict):
    model: Problem
    result: Given | None = None
    target: Literal["xlsx", "html", "ics"]
    lang: Literal["ja", "en"] = "en"


class AlternativesRequest(Strict):
    model: Problem
    result: Given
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


class CheckRequest(Strict):
    model: Problem
    values: dict[str, float]
    bound: float | None = Field(default=None, description="Best value that is still possible")
    lang: Literal["ja", "en"] = "en"


class TradeoffRequest(Strict):
    model: Problem
    goal: str | None = Field(
        default=None, description="Name of a further goal, or of a limit whose use should shrink"
    )
    points: int = Field(default=9, ge=2, le=50)
    time_limit: float = Field(default=20, gt=0, le=300)


class ReplanRequest(Strict):
    model: Problem
    old: dict[str, float] = Field(description="Decisions of the plan that people already know")
    within: float = Field(default=0.02, ge=0, le=1)
    curve: bool = Field(default=False, description="Return value against number of changes")
    points: int = Field(default=7, ge=2, le=50)
    time_limit: float = Field(default=20, gt=0, le=300)
    lang: Literal["ja", "en"] = "en"


class SafetyRequest(Strict):
    model: Problem
    values: dict[str, float] | None = None
    spread: float | dict[str, float] = 0.05
    time_limit: float = Field(default=20, gt=0, le=300)


class WhyRequest(Strict):
    model: Problem
    result: Given
    name: str
    value: float | None = None
    time_limit: float = Field(default=10, gt=0, le=60)
    lang: Literal["ja", "en"] = "en"


class LandscapeRequest(Strict):
    model: Problem
    values: dict[str, float]
    axes: list[str] | None = Field(default=None, min_length=2, max_length=2)


class SaveRequest(Strict):
    name: str = Field(min_length=1, max_length=300)
    content: str
    base64: bool = False


class StateRequest(Strict):
    content: str


class LinkRequest(Strict):
    url: str = Field(max_length=20_000)


class AnswerRequest(Strict):
    value: str | bool | float | None
