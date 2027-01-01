"""One recognizer and one method per known structure.

A recognizer returns what its method needs, or None. It rejects near misses.
"""

from __future__ import annotations

from ...schema import Problem
from . import (
    assignment,
    balance,
    graphs,
    interval,
    knapsack,
    location,
    makespan,
    packing,
    parity,
    qubo,
    routes,
    tour,
)

# In the order in which auto tries them.
SPECIAL = {
    "knapsack": (knapsack.recognize, knapsack.run),
    "assignment": (assignment.recognize, assignment.run),
    "interval": (interval.recognize, interval.run),
    "balance": (balance.recognize, balance.run),
    "parity": (parity.recognize, parity.run),
    "packing": (packing.recognize, packing.run),
    "tour": (tour.recognize, tour.run),
    "routes": (routes.recognize, routes.run),
    "location": (location.recognize, location.run),
    "coloring": (graphs.recognize_coloring, graphs.run_coloring),
    "makespan": (makespan.recognize, makespan.run),
    "stable": (graphs.recognize_stable, graphs.run_stable),
}


def recognize(p: Problem) -> str | None:
    """Name of the special structure that auto would use, if any."""
    if p.definitions:
        return None
    if p.quadratic:
        return "qubo" if qubo.recognize(p) else None
    return next((k for k, (find, _) in SPECIAL.items() if find(p) is not None), None)
