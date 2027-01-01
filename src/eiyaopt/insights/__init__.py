"""What people ask once they have a plan.

`story` says what a plan means. The others answer one question each: what would make an
impossible plan possible (`relaxation`), what else is almost as good (`others`), what if a
number changes (`scenarios`), what does one goal cost the other (`tradeoff`), how can a plan
stay close to the old one (`replanning`), does it survive wrong numbers (`safety`), and why is
something not part of it (`reasons`). `pictures` draws a plan as a map, a timeline or full boxes. `advice` looks for mistakes before anybody solves.
"""

from .advice import advise
from .others import alternatives
from .pictures import picture
from .reasons import why_not
from .relaxation import relax
from .replanning import closeness, differences, replan
from .safety import price_of_safety, protect, stress
from .scenarios import compare, modify, sweep
from .story import explain, number, rows
from .tradeoff import tradeoff

__all__ = [
    "advise",
    "alternatives",
    "closeness",
    "compare",
    "differences",
    "explain",
    "modify",
    "number",
    "picture",
    "price_of_safety",
    "protect",
    "relax",
    "replan",
    "rows",
    "stress",
    "sweep",
    "tradeoff",
    "why_not",
]
