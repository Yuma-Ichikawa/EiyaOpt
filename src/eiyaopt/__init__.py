"""EiyaOpt (えいや): find the best plan under your limits, and prove it."""

from ._version import __version__
from .engines.structures.interval import check_prices
from .export import export
from .insights import alternatives, compare, explain, relax, sweep
from .io import from_pulp, read_problem
from .model import Model, quicksum
from .schema import Constraint, Options, Problem, Product, Result, Variable
from .solver import solve
from .text import dump, parse
from .verify import verify

__all__ = [
    "Constraint",
    "Model",
    "Options",
    "Problem",
    "Product",
    "Result",
    "Variable",
    "__version__",
    "alternatives",
    "check_prices",
    "compare",
    "dump",
    "explain",
    "export",
    "from_pulp",
    "parse",
    "quicksum",
    "read_problem",
    "relax",
    "solve",
    "sweep",
    "verify",
]
