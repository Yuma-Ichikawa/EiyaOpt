"""Numbers and letters that gurobipy uses for options and states."""

from __future__ import annotations

from types import SimpleNamespace


class GRB:
    BINARY, CONTINUOUS, INTEGER = "B", "C", "I"
    MINIMIZE, MAXIMIZE = 1, -1
    LESS_EQUAL, GREATER_EQUAL, EQUAL = "<", ">", "="
    INFINITY = 1e100
    LOADED, OPTIMAL, INFEASIBLE, INF_OR_UNBD, UNBOUNDED = 1, 2, 3, 4, 5
    TIME_LIMIT, NUMERIC, SUBOPTIMAL = 9, 12, 13
    Status = SimpleNamespace(
        LOADED=1, OPTIMAL=2, INFEASIBLE=3, INF_OR_UNBD=4, UNBOUNDED=5, TIME_LIMIT=9, NUMERIC=12,
        SUBOPTIMAL=13,
    )  # fmt: skip
    Callback = SimpleNamespace(
        POLLING=0, PRESOLVE=1, SIMPLEX=2, MIP=3, MIPSOL=4, MIPNODE=5, MESSAGE=6, BARRIER=7,
        MIPSOL_OBJ=4001, MIPSOL_OBJBST=4002, MIPSOL_OBJBND=4003, RUNTIME=6001,
    )  # fmt: skip


class GurobiError(Exception):
    pass


KINDS = {"B": "binary", "C": "continuous", "I": "integer"}
OPS = {"<": "<=", "<=": "<=", ">": ">=", ">=": ">=", "=": "==", "==": "=="}
SIGNS = {"<=": "<", ">=": ">", "==": "="}
CODES = {
    "optimal": 2, "infeasible": 3, "infeasible_or_unbounded": 4, "unbounded": 5, "error": 12,
}  # fmt: skip


def finite(bound) -> float | None:
    return None if bound is None or abs(bound) >= 1e20 else float(bound)
