"""Models as notebook cells:

    %load_ext eiyaopt

    %%eiya plan
    max: 45 chair + 70 desk
    wood: 2 chair + 5 desk <= 100

The answer appears below the cell, and the variable `plan` holds the result.
"""

from __future__ import annotations

import argparse
import shlex
from html import escape
from pathlib import Path

from .report import page
from .solver import solve
from .text import parse


def _options(line: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="%%eiya", add_help=False)
    parser.add_argument("name", nargs="?")
    parser.add_argument("--time-limit", type=float, default=30)
    parser.add_argument("--lang", choices=["en", "ja"], default="en")
    try:
        return parser.parse_args(shlex.split(line))
    except SystemExit:
        raise ValueError("Use %%eiya [name] [--time-limit seconds] [--lang en|ja]") from None


class Page:
    """A report in a frame of its own, which keeps its styles apart from the notebook's."""

    def __init__(self, page: str):
        self.page = page

    def save(self, path) -> Path:
        """Write the page to a file that any browser opens."""
        path = Path(path)
        path.write_text(self.page, encoding="utf8")
        return path

    def _repr_html_(self) -> str:
        style = "width:100%;height:30rem;border:0"
        return f'<iframe srcdoc="{escape(self.page, quote=True)}" style="{style}"></iframe>'


def register(shell):
    from IPython.display import display

    def eiya(line: str, cell: str):
        given = _options(line)
        problem = parse(cell)
        result = solve(problem, time_limit=given.time_limit)
        display(Page(page(problem, result, given.lang, model=False)))
        if given.name:
            shell.user_ns[given.name] = result

    shell.register_magic_function(eiya, magic_kind="cell", magic_name="eiya")
