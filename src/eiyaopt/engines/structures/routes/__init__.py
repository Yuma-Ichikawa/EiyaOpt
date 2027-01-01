"""Deliveries: vehicles leave a depot, visit every stop once and respect loads and times.

The textbook form has a very weak relaxation. Here the decisions are whole routes. Ruin and
recreate finds a good plan, column generation a bound close to it, and then all routes are listed
that a better plan could contain. A small model chooses among them, which proves the best plan.

`model` reads the deliveries from a model with one decision per arc, `columns` holds the linear
program over routes, `choice` the small model at the end, and `search` the steps between them.
"""

from ....schema import Problem
from .model import Deliveries
from .model import recognize as _read
from .search import run

try:
    from eiyaopt import _routes
except ImportError:
    _routes = None


def recognize(p: Problem) -> Deliveries | None:
    return None if _routes is None else _read(p)


__all__ = ["recognize", "run"]
