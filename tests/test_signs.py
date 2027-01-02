"""Quadratic yes/no models: semidefinite bounds against all points, and how methods share work."""

import itertools
import math
import random
import threading
from time import perf_counter

import numpy as np
import pytest

from eiyaopt import Model, parse, quicksum, solve, verify
from eiyaopt.engines import binary
from eiyaopt.engines.structures import signs
from eiyaopt.schema import Result

pytestmark = pytest.mark.skipif(not signs.available(), reason="needs the native extension")


def row(g, x):
    """A limit that can be written as a penalty."""
    a, b = x[:2]
    weights = [g.randint(1, 5) for _ in x]
    total = quicksum(w * v for w, v in zip(weights, x, strict=True))
    some = g.randint(0, sum(weights))
    return g.choice([
        quicksum(x) == g.randint(0, len(x)), total == some, a + b <= 1, a <= b, a + b >= 1,
        quicksum(x) <= 1, total <= some, total >= some,
    ])  # fmt: skip


def model(seed: int):
    g = random.Random(seed)
    n, m = g.randint(3, 9), Model("signs")
    x = [m.binary(f"x{i}") for i in range(n)]
    whole = g.random() < 0.8

    def number():
        return g.randint(-9, 9) if whole else round(g.uniform(-5, 5), 3)

    goal = quicksum(
        number() * x[i] * x[j] for i in range(n) for j in range(i) if g.random() < 0.7
    )
    goal = goal + quicksum(number() * v for v in x) + g.choice([0, 7])
    goal = goal + number() * x[0] * x[1]  # at least one product
    for _ in range(seed % 4):
        m.add(row(g, g.sample(x, g.randint(2, n))))
    return (m.maximize(goal) if g.random() < 0.5 else m.minimize(goal)).problem()


def best(p):
    sign = 1 if p.sense == "max" else -1
    top = -math.inf
    for point in itertools.product((0, 1), repeat=len(p.variables)):
        check = verify(p, {v.name: b for v, b in zip(p.variables, point, strict=True)})
        if check.valid:
            top = max(top, sign * check.objective)
    return sign * top


@pytest.mark.parametrize("seed", range(80))
def test_against_all_points(seed):
    p = model(seed)
    if signs.recognize(p) is None:
        pytest.skip("a budget is too large")
    r = solve(p, engine="semidefinite", time_limit=20, threads=1 + seed % 3)
    expected = best(p)
    if math.isinf(expected):
        assert r.status == "infeasible"
    else:
        assert r.status == "optimal" and r.bound == r.objective
        assert r.objective == pytest.approx(expected, abs=1e-6)


def cut(n, density, seed, weights=(1,)):
    g, m = random.Random(seed), Model("cut")
    x = [m.binary(f"x{i}") for i in range(n)]
    edges = [
        (i, j, g.choice(weights)) for i in range(n) for j in range(i) if g.random() < density
    ]
    return m.maximize(
        quicksum(w * (x[i] + x[j] - 2 * x[i] * x[j]) for i, j, w in edges)
    ).problem()


@pytest.mark.parametrize(
    "n, density, weights", [(50, 0.5, (1,)), (60, 0.99, (1, -1)), (70, 0.1, (1, 2, 3))]
)
def test_maximum_cut(n, density, weights):
    p = cut(n, density, 3, weights)
    r = solve(p, time_limit=60)
    assert (r.engine, r.status) == ("semidefinite", "optimal")
    # A cut that no single change improves, and no better one among many of them.
    c, k = signs._matrix(signs.recognize(p), 0.0, 0.0)
    g = np.random.default_rng(1)
    for _ in range(100):
        s = g.choice([-1.0, 1.0], len(c))
        while (gain := -s * (c @ s)).max() > 1e-9:
            s[gain.argmax()] *= -1
        assert k + s @ c @ s <= r.objective + 1e-6


def halves(n=30):
    g, m = random.Random(5), Model("halves")
    x = [m.binary(f"x{i}") for i in range(n)]
    m.add(quicksum(x) == n // 2)
    edges = [(i, j) for i in range(n) for j in range(i) if g.random() < 0.5]
    return m.minimize(quicksum(x[i] + x[j] - 2 * x[i] * x[j] for i, j in edges)).problem()


def test_equal_halves():
    p = halves()
    r = solve(p, time_limit=60)
    assert (r.engine, r.status) == ("semidefinite", "optimal")
    assert sum(r.values.values()) == 15
    assert solve(p, time_limit=60, threads=1).objective == r.objective


def test_both_methods_together(monkeypatch):
    """Without a head start the general solvers run at the same time. The answer stays the same."""
    p = halves(16)
    expected = solve(p, time_limit=60).objective
    monkeypatch.setattr(binary, "_HEAD_START", 0.0)
    points = []
    r = solve(p, time_limit=60, on_progress=points.append)
    assert r.status == "optimal" and r.objective == expected
    values = [q["objective"] for q in points]
    bounds = [q["bound"] for q in points if q["bound"] is not None]
    assert values == sorted(values, reverse=True) and bounds == sorted(bounds)


def test_an_error_ends_both(monkeypatch):
    monkeypatch.setattr(binary, "_HEAD_START", 0.0)

    def fail(*_):
        raise RuntimeError("no")

    p = cut(140, 0.5, 1)
    context = {"start": perf_counter(), "cancel": None, "emit": None, "on_view": None}
    from eiyaopt.schema import Options

    began = perf_counter()
    with pytest.raises(RuntimeError, match="no"):
        binary.beside(p, signs.recognize(p), Options(), began + 30, context, fail)
    assert perf_counter() - began < 10


def test_joined():
    p = parse("max: x*y\nbin x, y")
    a = Result(status="feasible", engine="a", values={"x": 1}, objective=5, bound=9, gap=0.8)
    b = Result(status="feasible", engine="b", values={"x": 1}, objective=6, bound=10, gap=0.7)
    both = binary._joined(p, a, b)
    assert (both.engine, both.objective, both.bound) == ("b", 6, 9)
    c = Result(status="limit", engine="c", bound=5)
    done = binary._joined(p, a, c)
    assert done.status == "optimal" and done.bound == 5
    assert binary._joined(p, a, None) is a


def test_near_misses():
    good = "min: 3 x*y - 2 y*z + x\na: x + y + z = 2\nbin x, y, z"
    assert signs.recognize(parse(good)) is not None
    for bad in (
        "min: 3 x + y\na: x + y = 1\nbin x, y",  # no products
        "min: 3 x*y\na: 100 x + 55 y + 21 z <= 120\nbin x, y, z",  # a large budget
        "min: 3 x*y - z\nz <= 5\nbin x, y",
        "min: 3 x*y\na: 1.234567 x + 2.7654321 y <= 3.1\nbin x, y",
    ):
        assert signs.recognize(parse(bad)) is None, bad
        with pytest.raises(ValueError, match="semidefinite"):
            solve(parse(bad), engine="semidefinite")


def test_stops_when_asked():
    cancel = threading.Event()
    threading.Timer(0.4, cancel.set).start()
    began = perf_counter()
    r = solve(cut(120, 0.5, 2), time_limit=60, cancel=cancel)
    assert perf_counter() - began < 10
    assert r.status in ("feasible", "optimal") and r.bound >= r.objective


class Silent:
    """A search that is stopped before it has found anything, as on a very slow computer."""

    start = staticmethod(lambda *_: 0)
    stop = staticmethod(lambda _: None)
    poll = staticmethod(lambda _: {"found": [], "bound": math.inf, "drawn": [], "nodes": 0,
                                   "open": 1, "finished": True, "exhausted": False})  # fmt: skip


def test_always_has_a_plan(monkeypatch):
    models = [cut(40, 0.5, 3), *(model(seed) for seed in range(60))]
    exact = [solve(p) for p in models]
    monkeypatch.setattr(signs, "_spins", Silent)
    plans = 0
    for p, best in zip(models, exact, strict=True):
        s = signs.recognize(p)
        if s is None:
            continue
        r = solve(p, engine="semidefinite")
        if r.status == "limit":  # only rows can rule out the simplest plan
            assert p.constraints
            continue
        plans += 1
        assert verify(p, r.values).valid
        sign = 1 if p.sense == "max" else -1
        assert sign * r.objective <= sign * best.objective + 1e-6
        assert sign * r.bound >= sign * best.objective - 1e-6
    assert plans > 20


@pytest.mark.parametrize("n", [1, 2, 3, 17, 64, 130])
def test_positive_part(n):
    from eiyaopt import _spins

    g = np.random.default_rng(n)
    few = g.integers(-1, 2, (n, 2)).astype(float)
    for a in (g.normal(size=(n, n)), few @ few.T, np.eye(n), -np.eye(n), np.zeros((n, n)),
              np.diag(g.integers(-2, 3, n).astype(float))):  # fmt: skip
        a = np.ascontiguousarray((a + a.T) / 2)
        raw, vectors = _spins.positive(n, a)
        d = np.frombuffer(raw)
        v = np.frombuffer(vectors).reshape(len(d), n)
        values, basis = np.linalg.eigh(a)
        expected = (basis * np.maximum(values, 0)) @ basis.T
        assert np.abs((v.T * d) @ v - expected).max() < 1e-11 * max(1.0, np.abs(a).max() * n)
