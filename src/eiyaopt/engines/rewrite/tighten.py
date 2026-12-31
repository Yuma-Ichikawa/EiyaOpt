"""Rows that a model implies and that make its relaxation stronger.

"No use of a site unless it is open" is usually written with one row per site,

    sum_i a_i x_i <= M y,

which lets the relaxation open a small fraction of every site. Whole numbers of y also imply

    x_i <= u_i y    for every i, where u_i is the largest value x_i can take.

These rows remove no solution. They only cut off fractional points, often most of the gap. They
are added if M is large enough to cover all uses at once. If M is a real capacity, the longer
relaxation costs more time than it saves.
"""

from __future__ import annotations

import numpy as np

_MAX_ROWS = 60_000
_MAX_GROWTH = 4  # times the size of the original matrix


def reaches(m) -> np.ndarray:
    """An upper limit for every variable, from its bound and from rows of nonnegative terms."""
    top = m.ub.copy()
    a = m.a
    for i in np.flatnonzero(np.isfinite(m.upper)):
        s, e = a.indptr[i], a.indptr[i + 1]
        j, c = a.indices[s:e], a.data[s:e]
        if len(j) and c.min() > 0 and m.lb[j].min() >= 0:
            np.minimum.at(top, j, m.upper[i] / c)
    whole = m.integral & np.isfinite(top)
    top[whole] = np.floor(top[whole] + 1e-9)
    return top


def split_links(m) -> list[tuple[int, int, float]]:
    """Triples (i, y, u) for new rows x_i <= u y."""
    a = m.a
    switch = m.integral & (m.lb == 0) & (m.ub == 1)
    top = None
    known, out = set(), []
    links = []
    for i in range(a.shape[0]):
        s, e = a.indptr[i], a.indptr[i + 1]
        if e - s < 2:
            continue
        for sign, limit in ((1, m.upper[i]), (-1, -m.lower[i])):
            if limit != 0:
                continue
            j, c = a.indices[s:e], sign * a.data[s:e]
            down = np.flatnonzero(c < 0)
            if len(down) != 1 or not switch[j[down[0]]]:
                continue
            y = int(j[down[0]])
            rest = np.delete(j, down[0])
            if m.lb[rest].min() < 0:
                continue
            if len(rest) == 1:
                known.add((int(rest[0]), y))
            else:
                links.append((y, rest, np.delete(c, down[0]), -float(c[down[0]])))
    for y, rest, use, limit in links:
        top = reaches(m) if top is None else top
        if not use @ top[rest] <= limit * (1 + 1e-9):
            continue
        for i in rest:
            if (int(i), y) not in known and 0 < top[i] < 1e7:
                known.add((int(i), y))
                out.append((int(i), y, float(top[i])))
    if len(out) > min(_MAX_ROWS, _MAX_GROWTH * max(1, a.nnz)):
        return []
    return out


def add_rows(lp, rows) -> None:
    """Append the rows to a HiGHS model that is stored by rows."""
    if not rows:
        return
    matrix = lp.a_matrix_
    start, index, value = list(matrix.start_), list(matrix.index_), list(matrix.value_)
    lower, upper = list(lp.row_lower_), list(lp.row_upper_)
    for i, y, u in rows:
        index += (i, y)
        value += (1.0, -u)
        start.append(len(index))
        lower.append(-float("inf"))
        upper.append(0.0)
    lp.num_row_ = matrix.num_row_ = len(lower)
    lp.row_lower_, lp.row_upper_ = lower, upper
    matrix.start_, matrix.index_, matrix.value_ = start, index, value
