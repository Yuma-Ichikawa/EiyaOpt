"""Quadratic forms as sums of squares, which show at once that they are never negative."""

from __future__ import annotations

import numpy as np

_LARGEST = 400  # variables of one connected group


def complete(quadratic: dict[tuple[str, str], float], linear: dict[str, float]):
    """Split sum q x y + sum t x into sum d (a x + s)^2 + products + linear + constant.

    Returns the squares as (d, {x: a}, s), the products and linear terms that remain, and the
    constant. Every connected group of variables whose form is convex becomes squares.
    """
    squares, products, rest, constant = [], {}, dict(linear), 0.0
    for names, terms in _groups(quadratic):
        found = _factor(names, terms) if len(names) <= _LARGEST else None
        if found is None:
            products.update(terms)
            continue
        for pivot, d, form in found:
            shift = rest.get(pivot, 0.0) / (2 * d)
            for k, a in form.items() if shift else ():
                rest[k] = rest.get(k, 0.0) - 2 * d * shift * a
            if shift:
                rest.pop(pivot, None)  # exactly zero apart from rounding
            constant -= d * shift * shift
            squares.append((d, form, shift))
    return squares, products, {k: c for k, c in rest.items() if c}, constant


def _groups(quadratic):
    near: dict[str, set[str]] = {}
    for a, b in quadratic:
        near.setdefault(a, set()).add(b)
        near.setdefault(b, set()).add(a)
    group: dict[str, int] = {}
    members: list[list[str]] = []
    for first in near:
        if first in group:
            continue
        group[first], stack = len(members), [first]
        members.append([])
        while stack:
            k = stack.pop()
            members[-1].append(k)
            for other in near[k] - group.keys():
                group[other] = group[first]
                stack.append(other)
    terms: list[dict] = [{} for _ in members]
    for (a, b), c in quadratic.items():
        terms[group[a]][a, b] = c
    return zip(members, terms, strict=True)


def _factor(names: list[str], terms):
    """Eliminate one variable after another. None if the form is not convex."""
    at = {k: i for i, k in enumerate(names)}
    left = np.zeros((len(names), len(names)))
    for (a, b), c in terms.items():
        left[at[a], at[b]] += c / 2
        left[at[b], at[a]] += c / 2
    small = 1e-12 * max(1e-300, float(np.abs(left).max()))
    out = []
    for _ in names:
        i = int(np.argmax(np.diag(left)))
        d = float(left[i, i])
        if d <= small:
            break
        column = left[:, i] / d
        column[np.abs(column) < 1e-13] = 0.0
        out.append((names[i], d, {names[j]: float(column[j]) for j in np.flatnonzero(column)}))
        left -= d * np.outer(column, column)
        left[i, :] = left[:, i] = 0.0
    return out if float(np.abs(left).max()) <= 10 * small else None
