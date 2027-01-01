"""Opening sites, compared with a general solver on models of every variation."""

import random

import pytest

from eiyaopt import Model, quicksum, solve, verify
from eiyaopt.engines.structures import location


@pytest.fixture(autouse=True)
def any_size(monkeypatch):
    monkeypatch.setattr(location, "_SMALL", 0)


def model(seed: int):
    rng = random.Random(seed)
    people, sites = rng.randint(2, 14), rng.randint(2, 8)
    m, strong = Model("sites"), rng.random() < 0.5
    y = [m.binary(f"open{j}") for j in range(sites)]
    pairs = {(i, j) for i in range(people) for j in range(sites) if j == 0 or rng.random() < 0.85}
    make = m.binary if rng.random() < 0.5 else m.var
    x = {(i, j): make(f"x{i}_{j}") for i, j in sorted(pairs)}
    cost = {k: rng.randint(0, 60) for k in x}
    exact = rng.random() < 0.5
    for i in range(people):
        served = quicksum(v for (a, _), v in x.items() if a == i)
        m.add(served == 1) if exact else m.add(served >= 1)
    for j in range(sites):
        mine = [v for (_, b), v in x.items() if b == j]
        if strong:
            for v in mine:
                m.add(v <= y[j])
        elif mine:
            m.add(quicksum(mine) <= (len(mine) + rng.randint(0, 3)) * y[j])
    kind = rng.choice(["free", "free", "exact", "most", "least"])
    count = rng.randint(1, sites)
    if kind == "exact":
        m.add(quicksum(y) == count)
    if kind == "most":
        m.add(quicksum(y) <= count)
    if kind == "least":
        m.add(count <= quicksum(y))
    total = quicksum(rng.randint(-10, 90) * v for v in y) + quicksum(
        c * x[k] for k, c in cost.items()
    )
    return (m.minimize(total + 7) if rng.random() < 0.7 else m.maximize(-1 * total + 3)).problem()


@pytest.mark.parametrize("seed", range(60))
def test_agrees_with_a_general_solver(seed):
    p = model(seed)
    if location.recognize(p) is None:
        pytest.skip("some site serves nobody")
    r, s = solve(p, engine="location", time_limit=10), solve(p, engine="highs", time_limit=10)
    assert r.engine == "location" and (r.status, r.objective) == (s.status, s.objective)
    assert not r.values or verify(p, r.values).valid and r.bound == r.objective


def test_near_misses():
    m = Model()
    y, x = (
        m.vars(range(3), "binary", prefix="y"),
        m.vars([(i, j) for i in range(4) for j in range(3)]),
    )
    for i in range(4):
        m.add(quicksum(x[i, j] for j in range(3)) == 1)
    for j in range(3):
        m.add(quicksum(x[i, j] for i in range(4)) <= 2 * y[j])  # a capacity
    m.minimize(quicksum(y.values()) + quicksum((i + j) * v for (i, j), v in x.items()))
    assert location.recognize(m.problem()) is None


def test_prices_bound_the_best_plan():
    """The bound of the relaxation must stay below every plan."""
    for seed in range(20):
        p = model(seed + 500)
        d = location.recognize(p)
        if d is None:
            continue
        local = location._Local(d, float("inf"))
        for chosen in range(1, 1 << len(d.sites)):
            bits = [bool(chosen >> j & 1) for j in range(len(d.sites))]
            if not d.least <= sum(bits) <= d.most:
                continue
            import numpy as np

            start = np.array(bits)
            value = local.value(start)
            if np.isfinite(value):
                low, *_ = location._bound(d, local, start, value, float("inf"))
                best = solve(p, engine="highs").objective
                best = (best - p.offset) * (1 if p.sense == "min" else -1)
                assert low <= best + 1e-6
                break
