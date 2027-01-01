"""Quadratic forms as sums of squares, which show at once that they are never negative."""

from __future__ import annotations

import numpy as np

_LARGEST = 400  # variables of one connected group
_FARTHEST = 1e4  # the center of a square


def complete(quadratic: dict[tuple[str, str], float], linear: dict[str, float], sizes=None):
    """Split sum q x y + sum t x into sum d (a x + s)^2 + products + linear + constant.

    Returns the squares as (d, {x: a}, s), the products and linear terms that remain, and the
    constant. Every connected group of variables whose form is convex becomes squares.

    sizes names variables that a switch turns off, with their largest absolute value. As much of
    the form as possible goes into squares of these alone, which the search bounds much better.
    """
    squares, products, rest, constant = [], {}, dict(linear), 0.0
    for names, terms in _groups(quadratic):
        if sizes and 2 <= len(names) <= _LARGEST and not sizes.keys().isdisjoint(names):
            for k, d in _alone(names, terms, sizes).items():
                squares.append((d, {k: 1.0}, 0.0))
                terms[k, k] = terms.get((k, k), 0.0) - d
        found = _factor(names, terms) if len(names) <= _LARGEST else None
        if found is None:
            products.update(terms)
            continue
        # A linear term moves into a square only if the square stays near its size. Divided by a
        # tiny d it would become a huge number whose rounding drowns the goal itself.
        largest = max(d for _, d, _ in found) if found else 0.0
        for pivot, d, form in found:
            shift = rest.get(pivot, 0.0) / (2 * d)
            if d < 1e-5 * largest or abs(shift) > _FARTHEST:
                shift = 0.0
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


def _matrix(names: list[str], terms) -> np.ndarray:
    at = {k: i for i, k in enumerate(names)}
    out = np.zeros((len(names), len(names)))
    for (a, b), c in terms.items():
        out[at[a], at[b]] += c / 2
        out[at[b], at[a]] += c / 2
    return out


def _alone(names: list[str], terms, sizes: dict[str, float]) -> dict[str, float]:
    """The largest squares of single variables that leave a convex rest."""
    chosen = [i for i, k in enumerate(names) if k in sizes]
    weight = np.array([sizes[names[i]] ** 2 for i in chosen])
    return {names[i]: d for i, d in separable(_matrix(names, terms), chosen, weight).items()}


def separable(q: np.ndarray, chosen: list[int], weight=None) -> dict[int, float]:
    """Maximize sum w d over d >= 0 with Q - diag(d) positive semidefinite.

    Newton's method on a barrier. (Frangioni and Gentile, 2007, solve the same problem.)
    """
    low, high = np.linalg.eigvalsh(q)[[0, -1]]
    if not chosen or low <= 1e-9 * max(high, 1e-300):
        return {}
    at = np.array(chosen)
    weight = np.ones(len(at)) if weight is None else weight / weight.max()

    def height(d, mu):
        rest = q.copy()
        rest[at, at] -= d
        try:
            half = np.linalg.cholesky(rest)
        except np.linalg.LinAlgError:
            return -np.inf, None
        return weight @ d + mu * (2 * np.log(np.diag(half)).sum() + np.log(d).sum()), rest

    d = np.full(len(at), 0.5 * low)
    mu = float(weight @ d) / len(at)
    for _ in range(60):
        value, rest = height(d, mu)
        inverse = np.linalg.inv(rest)[np.ix_(at, at)]
        gradient = weight - mu * np.diag(inverse) + mu / d
        step = np.linalg.solve(mu * (inverse**2 + np.diag(1 / d**2)), gradient)
        size = 1.0
        while size > 1e-6:
            there = d + size * step
            if (there > 0).all() and height(there, mu)[0] > value:
                d = there
                break
            size /= 2
        if gradient @ step < 1e-3 * mu or size <= 1e-6:
            if mu * 2 * len(at) < 1e-4 * (weight @ d):
                break
            mu /= 4
    # A little less than possible, so that rounding leaves the rest convex.
    return {int(i): float(v) * (1 - 1e-6) for i, v in zip(at, d, strict=True)}


def _factor(names: list[str], terms):
    """Eliminate one variable after another. None if the form is not convex."""
    left = _matrix(names, terms)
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
