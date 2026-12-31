"""What all assistants have in common."""

from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class BrainError(RuntimeError):
    """Something a person can fix: a missing key, no connection, a model that is too small."""


class Endless(BrainError):
    """The answer did not come to an end. Small models get caught in loops now and then."""


def _parse(text: str, shape: type[T]) -> T:
    try:
        return shape.model_validate_json(text)
    except ValidationError:
        pass
    # Some servers ignore the schema and wrap the object in prose or a code block.
    start, end = text.find("{"), text.rfind("}")
    try:
        return shape.model_validate_json(text[start : end + 1])
    except ValidationError:
        raise BrainError("The AI did not answer in the expected form. Try again") from None
