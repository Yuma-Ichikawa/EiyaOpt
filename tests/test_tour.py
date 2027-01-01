"""Round trips, compared with dynamic programming over all subsets of cities."""

import itertools
import random

import numpy as np
import pytest

from eiyaopt import Model, quicksum, solve, verify
from eiyaopt.engines.structures import circuit

_tour = pytest.importorskip("eiyaopt._tour")


def shortest(cost) -> int:
    """Held and Karp (1962)."""
    n = len(cost)
    best = {(1 << j, j): cost[0][j] for j in range(1, n)}
    for size in range(2, n):
        for group in itertools.combinations(range(1, n), size):
            bits = sum(1 << j for j in group)
            for j in group:
                rest = bits ^ (1 << j)
                best[bits, j] = min(best[rest, k] + cost[k][j] for k in group if k != j)
    full = (1 << n) - 2
    return min(best[full, j] + cost[j][0] for j in range(1, n))


def costs(seed: int, n: int):
    rng = random.Random(seed)
    kind = rng.choice(["plane", "any", "few", "clusters"])
    at = [(rng.random() * 100, rng.random() * 100) for _ in range(n)]
    if kind == "clusters":
        at = [(x % 10 + 50 * (i % 3), y % 10) for i, (x, y) in enumerate(at)]
    out = [[0] * n for _ in range(n)]
    for i, j in itertools.combinations(range(n), 2):
        d = round(((at[i][0] - at[j][0]) ** 2 + (at[i][1] - at[j][1]) ** 2) ** 0.5)
        out[i][j] = out[j][i] = {"any": rng.randint(0, 99), "few": rng.randint(0, 3)}.get(kind, d)
    return out


def model(cost):
    n, m = len(cost), Model("trip")
    x = {(i, j): m.binary(f"x{i}_{j}") for i in range(n) for j in range(n) if i != j}
    u = [None, *(m.var(f"u{i}", lb=1, ub=n - 1) for i in range(1, n))]
    for i in range(n):
        m.add(quicksum(x[i, j] for j in range(n) if j != i) == 1)
        m.add(quicksum(x[j, i] for j in range(n) if j != i) == 1)
    for i, j in itertools.permutations(range(1, n), 2):
        m.add(u[i] - u[j] + n * x[i, j] <= n - 1)
    return m.minimize(quicksum(cost[i][j] * v for (i, j), v in x.items())).problem()


@pytest.mark.parametrize("seed", range(40))
def test_shortest(seed):
    cost = costs(seed, 8 + seed % 4)
    p = model(cost)
    r = solve(p, time_limit=10, threads=1 + seed % 3)
    assert r.engine == "tour" and r.status == "optimal" and verify(p, r.values).valid
    assert r.objective == shortest(cost)


def test_bound_and_branching_without_a_good_start():
    """Start from a poor trip, so that the search has to find the best one itself."""
    for seed in range(60):
        cost = np.array(costs(seed + 100, 9 + seed % 3))
        n, expected = len(cost), shortest(cost.tolist())
        best = [float(cost[np.arange(n), np.roll(np.arange(n), -1)].sum())]
        bound, through, lp = circuit.tighten(cost.astype(float), np.arange(n), best[0], 1e18)
        assert bound <= expected + 1e-6
        found = []
        circuit.branch(
            lp, through, lambda b=best: b[0], 1e18, lambda low: None,
            lambda t, b=best, c=cost, f=found: (f.append(t), b.__setitem__(0, min(b[0], float(c[t, np.roll(t, -1)].sum())))),
        )  # fmt: skip
        assert best[0] == expected
        assert all(sorted(t.tolist()) == list(range(n)) for t in found)


def test_two_hundred_cities():
    rng = np.random.default_rng(8)
    at = rng.random((200, 2)) * 1000
    cost = np.rint(np.sqrt(((at[:, None] - at[None]) ** 2).sum(-1))).astype(int)
    r = solve(model(cost.tolist()), time_limit=40)
    assert r.status == "optimal" and len(r.details["picture"]["order"]) == 200


def test_heuristic_keeps_every_city():
    rng = np.random.default_rng(1)
    for n in (5, 8, 13, 60):
        c = rng.integers(0, 50, (n, n))
        c = np.ascontiguousarray((c + c.T).astype(np.int64))
        near = np.argsort(c + np.eye(n, dtype=np.int64) * 10**6, axis=1)[:, : min(6, n - 1)]
        near = np.ascontiguousarray(near.astype(np.int32))
        length, raw = _tour.improve(
            n, near.shape[1], c, near, np.arange(n, dtype=np.int32), 0.05, 3
        )
        order = np.frombuffer(raw, np.int32)
        assert sorted(order.tolist()) == list(range(n))
        assert (
            length
            == c[order, np.roll(order, -1)].sum()
            <= c[np.arange(n), np.roll(np.arange(n), -1)].sum()
        )
