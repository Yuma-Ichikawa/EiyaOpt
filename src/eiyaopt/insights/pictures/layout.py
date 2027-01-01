"""Positions on paper from distances alone (classical multidimensional scaling)."""

from __future__ import annotations

import numpy as np
from scipy.sparse.csgraph import shortest_path


def positions(distance: np.ndarray) -> list[list[float]]:
    """Two coordinates per place, the longer extent first. Unknown distances are infinite."""
    d = np.minimum(distance, distance.T)
    d = np.where(np.isfinite(d), np.maximum(d, 0.0), np.inf)
    np.fill_diagonal(d, 0.0)
    if not np.isfinite(d).all():
        # Ways over other places. Distances of zero are real ones here, not missing.
        d = shortest_path(np.where(np.isfinite(d), d + 1e-9, np.inf), directed=False)
        top = d[np.isfinite(d)].max()
        d = np.where(np.isfinite(d), d, 1.5 * top)
    n = len(d)
    center = np.eye(n) - 1.0 / n
    values, vectors = np.linalg.eigh(-0.5 * center @ (d * d) @ center)
    at = vectors[:, -2:][:, ::-1] * np.sqrt(np.maximum(values[-2:][::-1], 0.0))
    if at.shape[1] < 2:
        at = np.column_stack([at, np.zeros(n)])
    # The same picture every time: the first place that is off center lies to the top left.
    for axis in range(2):
        off = np.flatnonzero(np.abs(at[:, axis]) > 1e-6 * (np.abs(at).max() + 1e-12))
        if len(off) and at[off[0], axis] > 0:
            at[:, axis] *= -1
    return [[round(float(x), 4), round(float(y), 4)] for x, y in at]
