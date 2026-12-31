"""What the assistant fills in. The order matters: small models think while they write."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sentence: int = Field(description="Number of the sentence")
    kind: Literal["rule", "goal", "today", "background"] = Field(
        description="rule: the new plan must keep it. goal: what should be low or high. today: "
        "it tells or names the plan in use now. background: anything else"
    )
    meaning: str = Field(
        description="For a rule: what exactly must hold, in plain words without code. Otherwise empty"
    )


class Reading(BaseModel):
    """The task, sentence by sentence and in order, so that nothing is lost silently."""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(description="Heading for the plan, two to four words, such as: Shift plan")
    understanding: str = Field(
        description="One sentence about the plan itself, such as: Who works on which day, at the "
        "lowest wages"
    )
    lines: list[Line] = Field(
        description="Every numbered sentence in order. Two entries if it contains two rules"
    )
    table_rules: list[str] = Field(
        description="Rules that stand in the tables and in no sentence. Never repeat one. No formulas"
    )
    assumptions: list[str] = Field(
        description="At most three things you assumed that would change the plan if wrong"
    )
    questions: list[str] = Field(
        description="Only what is missing and changes the plan. Usually empty"
    )
    unit: str = Field(description="Unit of the goal, such as yen, USD, hours or km, or empty")

    @property
    def stated(self) -> list[str]:
        """Rules that the person wrote down. The recipe has to carry each of them."""
        found = [x.meaning.strip() for x in self.lines if x.kind == "rule"]
        return list(dict.fromkeys(x for x in found if x))

    @property
    def rules(self) -> list[str]:
        found = self.stated + [
            x for x in self.table_rules if not re.search(r"\n|\w\(|\w\[", x)
        ]  # no code
        return list(dict.fromkeys(x.strip() for x in found if x.strip()))

    @property
    def today(self) -> bool:
        return any(x.kind == "today" for x in self.lines)


class Addition(BaseModel):
    """What a first reading left out."""

    model_config = ConfigDict(extra="forbid")
    lines: list[Line]


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    problem: str = Field(description="What the recipe got wrong. Empty if it is right")
    verdict: Literal["right", "wrong"]
    recipe: str = Field(description="The corrected recipe if it is wrong, otherwise empty")
    summary: str = Field(description="At most three short sentences for a busy person")
    actions: list[str] = Field(description="Up to four concrete next steps")
    cautions: list[str] = Field(description="Up to three things to check before relying on it")
