"""EiyaOpt (えいや): find the best plan under your limits, and prove it."""

from ._version import __version__
from .callables import maximize, minimize
from .citations import cite
from .engines.structures.interval import check_prices
from .export import export
from .functions import absolute, cos, exp, log, maximum, minimum, sin, sqrt, tan, tanh
from .insights import (
    advise,
    alternatives,
    compare,
    explain,
    protect,
    relax,
    replan,
    stress,
    sweep,
    tradeoff,
    why_not,
)
from .io import from_pulp, read_problem
from .model import Model, quicksum
from .schema import Constraint, Definition, Goal, Options, Problem, Product, Result, Variable
from .solver import solve
from .text import dump, parse
from .verify import verify

__all__ = [
    "Constraint",
    "Definition",
    "Goal",
    "Model",
    "Options",
    "Problem",
    "Product",
    "Result",
    "Variable",
    "__version__",
    "absolute",
    "advise",
    "alternatives",
    "check_prices",
    "cite",
    "compare",
    "cos",
    "dump",
    "exp",
    "explain",
    "export",
    "from_pulp",
    "log",
    "maximize",
    "maximum",
    "minimize",
    "minimum",
    "parse",
    "protect",
    "quicksum",
    "read_problem",
    "relax",
    "replan",
    "sin",
    "solve",
    "sqrt",
    "stress",
    "sweep",
    "tan",
    "tanh",
    "tradeoff",
    "verify",
    "why_not",
]


def load_ipython_extension(shell):
    """Called by %load_ext eiyaopt in a notebook."""
    from .notebook import register

    register(shell)
