"""A plan as people would draw it: a map, a timeline, full boxes, or who delivers to whom.

Every module recognizes one kind of plan in the rows of the model and returns plain data, which
the Studio draws. None means that a grid or a list says more. A picture never changes a result.
"""

from __future__ import annotations

from ...schema import Problem
from . import links, maps, timeline

_MOST = 30_000  # variables, so that a picture never keeps anybody waiting


def picture(p: Problem, values: dict[str, int | float]) -> dict | None:
    """What to draw for a plan, as {"kind": "map" | "timeline" | "boxes" | "flows", ...}."""
    if not values or p.quadratic or p.definitions or len(p.variables) > _MOST:
        return None
    for find in (
        maps.trip,
        maps.routes,
        timeline.schedule,
        timeline.slots,
        links.links,
        maps.network,
    ):
        found = find(p, values)
        if found is not None:
            return found
    return None


__all__ = ["picture"]
