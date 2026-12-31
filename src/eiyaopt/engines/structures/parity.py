"""Exact binary equalities with optional, row-local integer multiples of two.

Modulo two is a necessary relaxation. Every candidate must still satisfy each
original equality over the integers, including the bounds of its unique slack.
"""

from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter

from ...schema import Problem, Result, Variable

# Recognition has no deadline argument. Bound both elimination work and storage
# before selecting this kernel, leaving larger systems to the general solver.
_MAX_ROWS = 4096
_MAX_BINARY = 2048
_MAX_TERMS = 50_000
_MAX_XORS = 100_000
_MAX_FREE = 16
_MAX_VISITS = 5_000_000


@dataclass(frozen=True)
class _Row:
    terms: list[tuple[str, int]]
    rhs: int
    slack: Variable | None
    multiplier: int


@dataclass(frozen=True)
class _System:
    names: list[str]
    rows: list[_Row]
    pivots: list[tuple[int, int]] | None
    free: list[int]


def recognize(p: Problem) -> _System | None:
    if not 0 < len(p.constraints) <= _MAX_ROWS or len(p.variables) > _MAX_ROWS + _MAX_BINARY:
        return None
    if any(v.kind == "continuous" for v in p.variables):
        return None
    if not p.offset.is_integer() or any(not c.is_integer() for c in p.objective.values()):
        return None
    terms = sum(len(r.terms) for r in p.constraints)
    if terms > _MAX_TERMS:
        return None
    names = [v.name for v in p.variables if v.kind == "binary"]
    if not 0 < len(names) <= _MAX_BINARY:
        return None

    # Store the right-hand side in bit zero. Binary columns start at bit one.
    columns = {k: i for i, k in enumerate(names, 1)}
    unused = {v.name: v for v in p.variables if v.kind == "integer"}
    # A fixed binary bound is itself an exact equation in this domain.
    masks = [
        (1 << columns[v.name]) | int(v.lb)
        for v in p.variables
        if v.kind == "binary" and v.lb == v.ub
    ]
    rows = []
    for r in p.constraints:
        if r.op != "==" or not r.rhs.is_integer():
            return None
        mask = int(r.rhs) & 1
        slack = None
        multiplier = 0
        binary_terms = []
        for k, c in r.terms.items():
            if not c:
                continue
            if k in columns:
                if not c.is_integer():
                    return None
                binary_terms.append((k, int(c)))
                if int(c) & 1:
                    mask |= 1 << columns[k]
            elif slack is None and abs(c) == 2 and k in unused:
                slack, multiplier = unused.pop(k), int(c)
            else:
                return None
        rows.append(_Row(binary_terms, int(r.rhs), slack, multiplier))
        masks.append(mask)
    if unused:
        return None

    # Highest nonzero column as pivot yields a triangular basis. A remaining
    # constant one means the original integer equalities are inconsistent.
    basis = [0] * (len(names) + 1)
    work = 0
    for mask in masks:
        while mask > 1:
            i = mask.bit_length() - 1
            if not basis[i]:
                basis[i] = mask
                break
            work += 1
            if work > _MAX_XORS:
                return None
            mask ^= basis[i]
        if mask == 1:
            return _System(names, rows, None, [])
    free = [i for i in range(1, len(basis)) if not basis[i]]
    visits = terms + len(p.variables) + len(rows)
    if len(free) > _MAX_FREE or visits * (1 << len(free)) > _MAX_VISITS:
        return None
    pivots = [(i, mask) for i, mask in enumerate(basis) if mask]
    return _System(names, rows, pivots, free)


def _candidate(data: _System, pattern: int) -> dict[str, int] | None:
    assert data.pivots is not None
    bits = 1
    for j, column in enumerate(data.free):
        bits |= ((pattern >> j) & 1) << column
    # A pivot only depends on lower columns, which are now known.
    for i, row in data.pivots:
        if (bits & row).bit_count() & 1:
            bits |= 1 << i
    x = {name: (bits >> i) & 1 for i, name in enumerate(data.names, 1)}
    for r in data.rows:
        residual = r.rhs - sum(c * x[k] for k, c in r.terms)
        v = r.slack
        if v is None:
            if residual:
                return None
        else:
            y, rem = divmod(residual, r.multiplier)
            if rem or (v.lb is not None and y < v.lb) or (v.ub is not None and y > v.ub):
                return None
            x[v.name] = y
    return x


def run(p: Problem, data: _System, deadline: float) -> Result:
    details = {"method": "parity-elimination", "checked": 0}
    if perf_counter() >= deadline:
        return Result(
            status="limit", engine="parity", message="The time limit was reached", details=details
        )
    if data.pivots is None:
        return Result(
            status="infeasible",
            engine="parity",
            message="The parity conditions of the equations contradict each other",
            details=details,
        )
    details.update(rank=len(data.pivots), free=len(data.free))
    sign = 1 if p.sense == "max" else -1
    costs = [(k, int(c)) for k, c in p.objective.items()]
    best, score = None, 0
    for pattern in range(1 << len(data.free)):
        if perf_counter() >= deadline:
            if best is None:
                return Result(
                    status="limit",
                    engine="parity",
                    message="The time limit was reached",
                    details=details,
                )
            return Result(
                status="feasible",
                engine="parity",
                values=best,
                objective=score,
                message="Found a feasible solution within the time limit",
                details=details,
            )
        x = _candidate(data, pattern)
        details["checked"] = pattern + 1
        if x is not None:
            value = int(p.offset) + sum(c * x[k] for k, c in costs)
            if best is None or sign * value > sign * score:
                best, score = x, value
    if best is None:
        return Result(
            status="infeasible",
            engine="parity",
            message="No integer solution satisfies the equations and the bounds",
            details=details,
        )
    return Result(
        status="optimal",
        engine="parity",
        objective=score,
        values=best,
        bound=score,
        gap=0,
        message="Found the optimal solution by eliminating candidates with parity conditions",
        details=details,
    )
