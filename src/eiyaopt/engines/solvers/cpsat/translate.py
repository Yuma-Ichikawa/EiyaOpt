"""Exact translation of bounded models to integers.

Coefficients are read as the decimals the user typed and scaled to integers. A model that
cannot be translated without rounding is rejected, so a CP-SAT proof is a proof for the
original model.
"""

from __future__ import annotations

import math
from time import perf_counter

from ....matrix import Matrix, rational
from ...rewrite import implied
from . import patterns

_MAX_SCALE = 10**9
_MAX_ACTIVITY = 2**60


def _integers(values) -> tuple[list[int], int] | None:
    fractions = [rational(v) for v in values]
    den = math.lcm(*(f.denominator for f in fractions)) if fractions else 1
    if den > _MAX_SCALE:
        return None
    return [int(f * den) for f in fractions], den


class Exact:
    """Integer rows, finite domains and an integer objective, or None from build()."""

    def __init__(self, rows, lo, hi, cost, scale, objective_gcd, *, lifted=False):
        self.rows, self.lo, self.hi = rows, lo, hi
        self.cost, self.scale, self.gcd = cost, scale, objective_gcd
        self.lifted = lifted  # some columns are continuous in the user's model
        self.machines = patterns.machines(rows, lo, hi)
        self.routes = patterns.routes(rows, lo, hi)


def tighten(rows, lo, hi, deadline):
    """Bound propagation. Return False once a row is provably infeasible."""
    for _ in range(12):
        changed = False
        for index, coef, low, high in rows:
            if perf_counter() >= deadline:
                return True
            for sign, limit in ((1, high), (-1, None if low is None else -low)):
                if limit is None:
                    continue
                # sum(sign * a * x) <= limit
                total, open_at = 0, -1
                for j, a in zip(index, coef):
                    end = lo[j] if a * sign > 0 else hi[j]
                    if end is None:
                        if open_at != -1:
                            open_at = -2
                            break
                        open_at = j
                    else:
                        total += a * sign * end
                if open_at == -2:
                    continue
                if open_at == -1 and total > limit:
                    return False
                for j, a in zip(index, coef):
                    if open_at not in (-1, j):
                        continue
                    c = a * sign
                    end = lo[j] if c > 0 else hi[j]
                    rest = limit - (total if open_at == j else total - c * end)
                    if c > 0:
                        bound = rest // c
                        if hi[j] is None or bound < hi[j]:
                            hi[j], changed = bound, True
                    else:
                        bound = -(rest // -c)
                        if lo[j] is None or bound > lo[j]:
                            lo[j], changed = bound, True
                    if lo[j] is not None and hi[j] is not None and lo[j] > hi[j]:
                        return False
                    if open_at == -1 and changed:
                        # The row activity is stale after any update of its own bounds.
                        total = sum(
                            (b * sign) * (lo[k] if b * sign > 0 else hi[k])
                            for k, b in zip(index, coef)
                        )
        if not changed:
            break
    return True


def build(m: Matrix, deadline: float) -> Exact | str | None:
    """Return the exact model, 'infeasible', or None if it does not apply."""
    if m.a.nnz > 3_000_000:
        return None
    box = implied.detect(m)
    if box is None:
        return None
    lo = [None if math.isinf(v) else math.ceil(v) for v in box[0]]
    hi = [None if math.isinf(v) else math.floor(v) for v in box[1]]
    rows = []
    a = m.a
    for i in range(a.shape[0]):
        if i % 512 == 0 and perf_counter() >= deadline:
            return None
        s, e = a.indptr[i], a.indptr[i + 1]
        sides = [v for v in (m.lower[i], m.upper[i]) if math.isfinite(v)]
        scaled = _integers([*a.data[s:e].tolist(), *map(float, sides)])
        if scaled is None:
            return None
        numbers, _ = scaled
        coef, limits = numbers[: e - s], numbers[e - s :]
        g = math.gcd(*coef) or 1
        low = high = None
        if math.isfinite(m.lower[i]):
            low = -(-limits[0] // g)
        if math.isfinite(m.upper[i]):
            high = limits[-1] // g
        if low is not None and high is not None and low > high:
            return "infeasible"
        rows.append((a.indices[s:e].tolist(), [c // g for c in coef], low, high))
    if any(a is None or b is None for a, b in zip(lo, hi)) and not tighten(
        rows, lo, hi, deadline
    ):
        return "infeasible"
    if any(v is None or abs(v) > 2**45 for v in (*lo, *hi)):
        return None
    if any(a > b for a, b in zip(lo, hi)):
        return "infeasible"
    size = [max(abs(a), abs(b)) for a, b in zip(lo, hi)]
    for index, coef, low, high in rows:
        if sum(abs(c) * size[j] for j, c in zip(index, coef)) > _MAX_ACTIVITY:
            return None
        if any(v is not None and abs(v) > _MAX_ACTIVITY for v in (low, high)):
            return None
    scaled = _integers((m.cost * m.sign).tolist())
    if scaled is None:
        return None
    cost, den = scaled
    g = math.gcd(*cost) or 1
    if sum(abs(c // g) * s for c, s in zip(cost, size)) > _MAX_ACTIVITY:
        return None
    return Exact(rows, lo, hi, [c // g for c in cost], den, g, lifted=not m.integral.all())
