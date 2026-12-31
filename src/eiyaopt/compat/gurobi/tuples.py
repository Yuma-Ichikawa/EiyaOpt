"""Lists and dictionaries whose keys are tuples, with selection by pattern."""

from __future__ import annotations

import itertools
from collections.abc import Mapping

from .expressions import LinExpr, quicksum


def _fits(key, pattern) -> bool:
    key = key if isinstance(key, tuple) else (key,)
    for k, wanted in itertools.zip_longest(key, pattern, fillvalue="*"):
        if isinstance(wanted, (list, tuple, set)):
            if k not in wanted:
                return False
        elif wanted != "*" and k != wanted:
            return False
    return True


class tuplelist(list):
    def select(self, *pattern) -> tuplelist:
        return tuplelist(k for k in self if _fits(k, pattern))


class tupledict(dict):
    def select(self, *pattern) -> list:
        return [v for k, v in self.items() if _fits(k, pattern)]

    def sum(self, *pattern) -> LinExpr:
        return quicksum(self.select(*pattern))

    def prod(self, factors: Mapping, *pattern) -> LinExpr:
        return quicksum(
            factors[k] * v for k, v in self.items() if k in factors and _fits(k, pattern)
        )

    def keys(self) -> tuplelist:
        return tuplelist(super().keys())


def multidict(data: Mapping):
    """The keys, and one dictionary per column of values."""
    keys = tuplelist(data)
    rows = [v if isinstance(v, (list, tuple)) else [v] for v in data.values()]
    columns = [tupledict(zip(keys, column, strict=True)) for column in zip(*rows, strict=True)]
    return [keys, *columns]
