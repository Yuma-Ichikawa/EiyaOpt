"""EiyaOpt (えいや): find the best plan under your limits, and prove it."""

from ._version import __version__
from .callables import maximize, minimize
from .citations import cite
from .engines.structures.interval import check_prices
from .export import export
from .functions import absolute, cos, exp, log, maximum, minimum, sin, sqrt, tan, tanh
from .insights import alternatives, compare, explain, relax, sweep
from .io import from_pulp, read_problem
from .model import Model, quicksum
from .schema import Constraint, Definition, Options, Problem, Product, Result, Variable
from .solver import solve
from .text import dump, parse
from .verify import verify

__all__ = [
    "Constraint",
    "Definition",
    "Model",
    "Options",
    "Problem",
    "Product",
    "Result",
    "Variable",
    "__version__",
    "absolute",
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
    "quicksum",
    "read_problem",
    "relax",
    "sin",
    "solve",
    "sqrt",
    "sweep",
    "tan",
    "tanh",
    "verify",
]
