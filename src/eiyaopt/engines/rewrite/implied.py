"""Continuous variables that may be treated as integers without changing the optimum.

Fix every integer variable. If the matrix of the remaining columns is totally unimodular and
all remaining data are integers, each vertex of the remaining polyhedron is integral
(Hoffman and Kruskal, 1956). Start times in scheduling and flows with fixed charges have this
structure. An exact integer solver can then prove optima for models that look mixed.
"""

from __future__ import annotations

import math
from fractions import Fraction

import numpy as np

from ...matrix import Matrix, rational

_LARGEST = 2**40


def detect(m: Matrix) -> tuple[np.ndarray, np.ndarray] | None:
    """Integer bounds for all columns if every continuous column is implied integral."""
    lower, upper = m.lb.copy(), m.ub.copy()
    columns = np.flatnonzero(~m.integral)
    if not columns.size:
        return lower, upper
    continuous = ~m.integral
    for v in (*lower[columns], *upper[columns]):
        if math.isfinite(v) and not float(v).is_integer():
            return None
    # With other signs a bound at infinity could hide an unbounded objective.
    cost = m.cost[columns] * m.sign
    if np.any((cost < 0) & np.isinf(upper[columns])):
        return None
    if np.any((cost > 0) & np.isinf(lower[columns])):
        return None
    if np.any(np.isinf(lower[columns]) & np.isinf(upper[columns])):
        return None

    rows: list[list[tuple[int, int]]] = []
    reach = Fraction(0)
    size = np.maximum(
        np.abs(np.nan_to_num(lower, neginf=0)), np.abs(np.nan_to_num(upper, posinf=0))
    )
    a = m.a
    for i in range(a.shape[0]):
        start, end = a.indptr[i], a.indptr[i + 1]
        index, data = a.indices[start:end], a.data[start:end]
        inside = continuous[index]
        if not inside.any():
            continue
        unit = abs(data[inside][0])
        if np.any(np.abs(data[inside]) != unit):
            return None
        scale = rational(unit)
        total = Fraction(0)
        for limit in (m.lower[i], m.upper[i]):
            if math.isfinite(limit):
                value = rational(limit) / scale
                if value.denominator != 1:
                    return None
                total = max(total, abs(value))
        for j, c in zip(index[~inside], data[~inside], strict=True):
            value = rational(c) / scale
            if value.denominator != 1:
                return None
            if math.isinf(m.lb[j]) or math.isinf(m.ub[j]):
                return None
            total += abs(value) * rational(size[j])
        reach += total
        rows.append(
            [
                (int(j), 1 if c > 0 else -1)
                for j, c in zip(index[inside], data[inside], strict=True)
            ]
        )
    if not _unimodular(rows):
        return None
    # By Cramer's rule a vertex is a signed sum of right-hand sides and bounds, because every
    # subdeterminant is 0, 1 or -1. That gives a safe finite box for unbounded columns.
    reach += sum(
        (rational(v) for v in np.abs([*lower[columns], *upper[columns]]) if math.isfinite(v)),
        Fraction(0),
    )
    if reach > _LARGEST:
        return None
    box = float(math.ceil(reach) + 1)
    lower[columns] = np.maximum(lower[columns], -box)
    upper[columns] = np.minimum(upper[columns], box)
    return lower, upper


def _unimodular(rows: list[list[tuple[int, int]]]) -> bool:
    """Network structure in each connected block, read by rows or by columns."""
    # A row with one entry is a multiple of a unit vector and never destroys the property.
    rows = [terms for terms in rows if len(terms) > 1]
    by_column: dict[int, list[tuple[int, int]]] = {}
    for i, terms in enumerate(rows):
        for j, s in terms:
            by_column.setdefault(j, []).append((i, s))
    seen_rows: set[int] = set()
    for first in range(len(rows)):
        if first in seen_rows:
            continue
        block_rows, block_columns, todo = [], set(), [first]
        seen_rows.add(first)
        while todo:
            i = todo.pop()
            block_rows.append(i)
            for j, _ in rows[i]:
                if j not in block_columns:
                    block_columns.add(j)
                    for k, _ in by_column[j]:
                        if k not in seen_rows:
                            seen_rows.add(k)
                            todo.append(k)
        if not _signable([rows[i] for i in block_rows]) and not _signable(
            [by_column[j] for j in block_columns]
        ):
            return False
    return True


def _signable(lines: list[list[tuple[int, int]]]) -> bool:
    """At most two entries per line, and signs that make each pair cancel (Heller, Tompkins)."""
    if any(len(line) > 2 for line in lines):
        return False
    near: dict[int, list[tuple[int, int]]] = {}
    for line in lines:
        if len(line) == 2:
            (a, s), (b, t) = line
            same = -1 if s == t else 1
            near.setdefault(a, []).append((b, same))
            near.setdefault(b, []).append((a, same))
    sign: dict[int, int] = {}
    for root in near:
        if root in sign:
            continue
        sign[root] = 1
        todo = [root]
        while todo:
            a = todo.pop()
            for b, same in near[a]:
                if b not in sign:
                    sign[b] = sign[a] * same
                    todo.append(b)
                elif sign[b] != sign[a] * same:
                    return False
    return True
