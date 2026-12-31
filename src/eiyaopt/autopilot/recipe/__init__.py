"""Run a model that an assistant wrote, without trusting it.

A recipe is a small part of Python: assignments, loops, comprehensions, arithmetic and the
functions below. It is interpreted here node by node. Nothing is passed to exec, there is no way
to reach files, modules or attributes, and time and memory are bounded. Every row of every table
is available, so the assistant writes rules and never copies data.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ...schema import Problem
from ..material import Table
from .interpreter import Cook
from .kitchen import Kitchen, RecipeError
from .lint import idle, unfounded


@dataclass
class Built:
    problem: Problem
    groups: list[dict] = field(default_factory=list)
    today: dict[str, float] = field(default_factory=dict)
    hollow: list[str] = field(default_factory=list)  # limits that can never be violated


def build(code: str, tables: list[Table], title: str = "Plan") -> Built:
    """Run a recipe on tables and return the model."""
    kitchen = Kitchen(title, tables)
    Cook(kitchen).run(code)
    if not kitchen.groups:
        raise RecipeError("The recipe creates no decision. Use number, integer or choice")
    kitchen.connect()
    try:
        problem = kitchen.model.problem()
    except ValueError as exc:
        raise RecipeError(str(exc)) from None
    hollow = [rows[0][0] for rows in kitchen.effect.values() if all(x for _, x in rows)]
    return Built(problem, list(kitchen.groups.values()), kitchen.today, hollow)


__all__ = ["Built", "RecipeError", "Row", "build", "idle", "unfounded"]
