"""OR-Tools CP-SAT for models that translate to integers without rounding."""

from __future__ import annotations

from ....matrix import Matrix
from . import translate
from .search import compete, cp_model, stopping
from .translate import Exact, tighten

HAS_CPSAT = cp_model is not None


def build(m: Matrix, deadline: float) -> Exact | str | None:
    """The exact model, "infeasible", or None if there is none or CP-SAT is missing."""
    return translate.build(m, deadline) if HAS_CPSAT else None


__all__ = ["HAS_CPSAT", "Exact", "build", "compete", "cp_model", "stopping", "tighten"]
