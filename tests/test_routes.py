"""Deliveries with loads and times against exhaustive search and a published optimum."""

import math
import random
import threading
from itertools import permutations
from time import perf_counter

import pytest

from eiyaopt import Model, quicksum, solve, verify
from eiyaopt.engines.structures import routes

pytestmark = pytest.mark.skipif(routes._routes is None, reason="needs the native extension")

# Augerat's instance A-n32-k5, with a published optimum of 784.
PLACES = [
    (82, 76), (96, 44), (50, 5), (49, 8), (13, 7), (29, 89), (58, 30), (84, 39), (14, 24), (2, 39), (3, 82),
    (5, 10), (98, 52), (84, 25), (61, 59), (1, 65), (88, 51), (91, 2), (19, 32), (93, 3), (50, 93), (98, 14),
    (5, 42), (42, 9), (61, 62), (9, 97), (80, 55), (57, 69), (23, 15), (20, 70), (85, 60), (98, 5),
]  # fmt: skip
LOADS = [
    0, 19, 21, 6, 19, 7, 12, 16, 6, 16, 8, 14, 21, 16, 3, 22,
    18, 19, 1, 24, 8, 12, 4, 8, 24, 24, 2, 20, 15, 2, 14, 9,
]  # fmt: skip


def instance(seed, n=6, digits=0):
    g = random.Random(seed)
    at = [(g.uniform(0, 50), g.uniform(0, 50)) for _ in range(n + 1)]
    far = [[round(math.dist(a, b), digits) for b in at] for a in at]
    load = [0, *(g.randint(1, 9) for _ in range(n))]
    opens = [0, *(g.randint(0, 80) for _ in range(n))]
    closes = [0, *(a + g.randint(10, 80) for a in opens[1:])]
    return {"far": far, "load": load, "room": g.randint(12, 30), "most": g.randint(2, n),
            "opens": opens, "closes": closes, "service": 3}  # fmt: skip


def build(d, *, loads=True, times=False, form="rows", sense="min", whole=False):
    m, far = Model("deliveries"), d["far"]
    n = len(far) - 1
    stops, nodes = range(1, n + 1), range(n + 1)
    x = {(i, j): m.binary(f"x{i}_{j}") for i in nodes for j in nodes if i != j}
    out = [quicksum(x[i, j] for j in nodes if j != i) for i in nodes]
    into = [quicksum(x[j, i] for j in nodes if j != i) for i in nodes]
    for i in stops:
        m.add(out[i] == 1)
        m.add(into[i] == 1 if form != "balance" else into[i] - out[i] == 0)
    if form == "balance":
        m.add(into[0] == out[0])
    m.add(out[0] <= d["most"])
    if loads:
        kind, q, room = m.integer if whole else m.var, d["load"], d["room"]
        u = [None, *(kind(f"u{i}", lb=q[i], ub=room) for i in stops)]
        for (i, j), use in x.items():
            if i and j:
                m.add(u[j] >= u[i] + q[j] - room * (1 - use))
    if times:
        a, b, s = d["opens"], d["closes"], d["service"]
        t = [m.var("t0", lb=0, ub=0 if form == "rows" else 40)]
        t += [m.var(f"t{i}", lb=a[i], ub=b[i]) for i in stops]
        for (i, j), use in x.items():
            if j:
                take = far[i][j] + (s if i else 0)
                m.add(t[i] + take - t[j] <= (b[i] + 40 + take) * (1 - use))
    total = quicksum(far[i][j] * v for (i, j), v in x.items())
    return (m.minimize(total + 5) if sense == "min" else m.maximize(5 - total)).problem()


def best(d, *, loads, times):
    """The shortest plan by trying all orders of all groups of stops."""
    far, n = d["far"], len(d["far"]) - 1

    def allowed(route):
        if loads and sum(d["load"][i] for i in route) > d["room"]:
            return False
        now, before = 0.0, 0
        for i in route if times else ():
            now = max(now + far[before][i] + (d["service"] if before else 0), d["opens"][i])
            if now > d["closes"][i] + 1e-9:
                return False
            before = i
        return True

    single = {}
    for mask in range(1, 1 << n):
        group = [i + 1 for i in range(n) if mask >> i & 1]
        ways = (
            sum(far[a][b] for a, b in zip((0, *r), (*r, 0), strict=True))
            for r in permutations(group)
            if allowed(r)
        )
        single[mask] = min(ways, default=math.inf)
    plans = {0: 0.0}
    for _ in range(d["most"]):
        after = dict(plans)
        for done, cost in plans.items():
            for mask, more in single.items():
                if not mask & done and cost + more < after.get(mask | done, math.inf):
                    after[mask | done] = cost + more
        plans = after
    return plans.get((1 << n) - 1, math.inf)


@pytest.mark.parametrize("seed", range(12))
@pytest.mark.parametrize("loads, times", [(True, False), (False, True), (True, True)])
def test_against_all_plans(seed, loads, times):
    d = instance(seed, n=4 + seed % 3, digits=seed % 3)
    form = ("rows", "balance")[seed % 2]
    p = build(d, loads=loads, times=times, form=form, whole=seed % 4 == 1)
    r = solve(p, engine="routes", time_limit=20)
    expected = best(d, loads=loads, times=times)
    if expected == math.inf:
        assert r.status == "infeasible"
    else:
        assert r.status == "optimal"
        assert r.objective == pytest.approx(expected + 5, abs=1e-6)
        assert verify(p, r.values).valid


def test_largest_objective_is_the_same_plan():
    d = instance(3)
    shortest = solve(build(d), time_limit=20)
    r = solve(build(d, sense="max"), time_limit=20)
    assert r.engine == "routes" and r.status == "optimal"
    assert r.objective == pytest.approx(10 - shortest.objective)
    assert r.bound == pytest.approx(r.objective)


def test_published_optimum():
    far = [[int(math.dist(a, b) + 0.5) for b in PLACES] for a in PLACES]
    r = solve(build({"far": far, "load": LOADS, "room": 100, "most": 5}), time_limit=60)
    assert (r.engine, r.status) == ("routes", "optimal")
    assert r.objective == 784 + 5
    plan = r.details["picture"]["routes"]
    assert sorted(i for route in plan for i in route) == list(range(1, 32))
    assert all(sum(LOADS[i] for i in route) <= 100 for route in plan)


def test_one_vehicle_with_times():
    d = instance(1, n=5) | {"most": 1, "opens": [0] * 6, "closes": [0, *[400] * 5]}
    r = solve(build(d, loads=False, times=True), engine="routes", time_limit=20)
    assert r.objective == pytest.approx(best(d, loads=False, times=True) + 5)


def _changed(change):
    d = instance(5)
    m, n = Model("other"), 6
    x = {(i, j): m.binary(f"x{i}_{j}") for i in range(n + 1) for j in range(n + 1) if i != j}
    for i in range(1, n + 1):
        m.add(quicksum(x[i, j] for j in range(n + 1) if j != i) == 1)
        m.add(quicksum(x[j, i] for j in range(n + 1) if j != i) == 1)
    u = [None, *(m.var(f"u{i}", lb=d["load"][i], ub=30) for i in range(1, n + 1))]
    for (i, j), use in x.items():
        if i and j:
            m.add(u[j] >= u[i] + d["load"][j] - 30 * (1 - use))
    cost = quicksum(d["far"][i][j] * v for (i, j), v in x.items())
    more = change(m, x, u)
    return m.minimize(cost if more is None else cost + more).problem()


@pytest.mark.parametrize(
    "change",
    [
        lambda m, x, u: m.add(x[1, 2] + x[3, 4] <= 1) and None,
        lambda m, x, u: m.add(u[1] + u[2] <= 40) and None,
        lambda m, x, u: 0.1 * u[3],
        lambda m, x, u: 3 * m.binary("extra"),
        lambda m, x, u: m.add(u[1] >= u[2] - 10 * x[1, 2]) and None,
        lambda m, x, u: m.add(2 * x[0, 1] + quicksum(x[0, j] for j in range(2, 7)) <= 3) and None,
    ],
)
def test_near_misses_are_left_to_others(change):
    assert routes.recognize(_changed(lambda *a: None)) is not None
    p = _changed(change)
    assert routes.recognize(p) is None
    assert solve(p, time_limit=20).objective == pytest.approx(
        solve(p, engine="highs", time_limit=20).objective
    )


def test_stops_when_asked():
    d = instance(8, n=60, digits=3) | {"room": 120, "most": 20}
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    began = perf_counter()
    r = solve(build(d), time_limit=60, cancel=cancel)
    assert perf_counter() - began < 20
    assert r.status in ("feasible", "optimal")


def test_many_stops_still_get_a_plan(monkeypatch):
    monkeypatch.setattr("eiyaopt.engines.structures.routes.search._MOST_STOPS", 5)
    r = solve(build(instance(2, n=7)), time_limit=3)
    assert r.engine != "routes"
    assert r.objective == pytest.approx(best(instance(2, n=7), loads=True, times=False) + 5)
