"""Plain-text algebra that people type and language models write.

    # Weekly production
    max: 45 chair + 70 desk
    wood: 2 chair + 5 desk <= 100
    labor: 3 chair + 2 desk <= 90
    0 <= chair <= 40
    int chair, desk

Nonlinear functions work in the objective and in constraints: exp, log, sqrt, sin, cos, tan,
tanh, abs, max, min, products, quotients and powers, as in ``min: (x - y)^2 + 3 exp(-x) / y``.

Variables exist once they are mentioned and start at zero. A lone variable compared with a
number is a bound unless the line has a label. Unusual names go in backticks.
"""

from .reader import parse
from .writer import dump, number

__all__ = ["dump", "number", "parse"]
