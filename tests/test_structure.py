"""Recognizers must accept textbook models, reject near misses, and keep the true optimum."""

import importlib.util
import itertools
import random
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from eiyaopt import Model, Problem, parse, quicksum, solve, verify
from eiyaopt.engines.rewrite import implied, tighten
from eiyaopt.engines.solvers import cpsat
from eiyaopt.engines.structures import graphs, makespan, packing, qubo, tour
from eiyaopt.matrix import Matrix

SOURCE = Path(__file__).resolve().parents[1] / "benchmarks" / "structured.py"
spec = importlib.util.spec_from_file_location("structured", SOURCE)
structured = importlib.util.module_from_spec(spec)
sys.modules["structured"] = structured
spec.loader.exec_module(structured)


def edited(p: Problem, change) -> Problem:
    data = p.model_dump()
    change(data)
    return Problem.model_validate(data)


# Implied integrality


def test_unimodular_test_agrees_with_determinants():
    rng = random.Random(1)
    accepted = 0
    for _ in range(300):
        rows, columns = rng.randint(2, 4), rng.randint(2, 4)
        a = np.array([[rng.choice([0, 0, 1, -1]) for _ in range(columns)] for _ in range(rows)])
        lines = [[(j, int(v)) for j, v in enumerate(row) if v] for row in a]
        if not implied._unimodular([line for line in lines if line]):
            continue
        accepted += 1
        for k in range(1, min(rows, columns) + 1):
            for r in itertools.combinations(range(rows), k):
                for c in itertools.combinations(range(columns), k):
                    assert round(np.linalg.det(a[np.ix_(r, c)])) in (-1, 0, 1)
    assert accepted > 60


def test_mixed_models_solved_as_integers_keep_their_optimum():
    """Fixed-charge flows and precedence models with random data, against plain HiGHS."""
    rng = random.Random(8)
    exact = 0
    for case in range(24):
        m = Model()
        flow = [m.var(f"f{i}", ub=rng.choice([None, rng.randint(2, 9)])) for i in range(6)]
        switch = [m.binary(f"b{i}") for i in range(6)]
        for f, b in zip(flow, switch, strict=True):
            m.add(f <= rng.randint(3, 9) * b)
        ends = [rng.sample(range(4), 2) for _ in flow]
        need = [rng.randint(-3, 3) for _ in range(3)]
        for node in range(4):
            terms = [f if a == node else -1 * f for f, (a, b) in zip(flow, ends, strict=True)
                     if node in (a, b)]  # fmt: skip
            if terms:
                m.add(quicksum(terms) <= [*need, -sum(need)][node] + rng.randint(0, 3))
        m.minimize(
            quicksum(rng.randint(1, 9) * b for b in switch)
            + quicksum((rng.random() if case % 2 else rng.randint(0, 5)) * f for f in flow)
            - quicksum(rng.randint(0, 6) * b for b in switch)
        )
        p = m.problem()
        built = cpsat.build(Matrix(p), time.perf_counter() + 5)
        single = solve(p, engine="highs", threads=1)
        if built is None:
            continue
        exact += 1
        r = solve(p, engine="cpsat", threads=2)
        assert r.status == single.status
        if r.values:
            assert r.objective == pytest.approx(single.objective, abs=1e-6)
    assert exact >= 8


@pytest.mark.parametrize(
    "text",
    [
        "min: x + b\nc: x + 0.5 b >= 1\nbin b",  # a fractional coefficient
        "min: x + b\nc: 2 x + b >= 3\nbin b",  # x = (3 - b) / 2
        "min: x + b\nc: x >= 1.5 \nd: x + b >= 1\nbin b",  # a fractional limit
        "max: b\nc: x + y + b <= 2\nd: x + z + b >= 1\ne: y + z + b = 1\nbin b",  # odd cycle
        "min: b - x\nc: x - 5 b >= 0\nbin b",  # unbounded
    ],
)
def test_near_misses_stay_mixed(text):
    assert cpsat.build(Matrix(parse(text)), time.perf_counter() + 5) is None


# Scheduling


def test_jobshop():
    p = structured.jobshop(structured.random_jobshop(5, 4, 3))
    r = solve(p, engine="portfolio", threads=4, time_limit=30)
    assert r.status == "optimal"
    assert r.objective == pytest.approx(solve(p, engine="highs", time_limit=60).objective)
    exact = cpsat.build(Matrix(p), time.perf_counter() + 5)
    assert exact.lifted and sorted(len(g) for g in exact.machines) == [5] * 4


def test_disjunctions_never_remove_solutions():
    """Random big-M pairs, some of them broken, compared with HiGHS."""
    rng = random.Random(6)
    for _ in range(20):
        m = Model()
        s = [m.integer(f"s{i}", ub=12) for i in range(4)]
        end = m.integer("end", ub=20)
        for i, j in itertools.combinations(range(4), 2):
            y = m.binary(f"y{i}{j}")
            big = rng.choice([5, 14, 30])
            m.add(s[i] + rng.randint(1, 4) <= s[j] + big * y)
            flip = y if rng.random() < 0.25 else 1 - y
            m.add(s[j] + rng.randint(1, 4) <= s[i] + big * flip)
        for v in s:
            m.add(end >= v + 1)
        m.minimize(end + quicksum(rng.randint(0, 2) * v for v in s))
        p = m.problem()
        a, b = solve(p, engine="cpsat", threads=2), solve(p, engine="highs")
        assert (a.status, a.objective) == (b.status, b.objective)


# Vehicle routes


def small_routes(rng, case):
    """Loads, sometimes with times, on a depot and five stops."""
    n, room = 5, 10
    need = [0, *(rng.randint(1, 5) for _ in range(n))]
    m = Model()
    x = {(i, j): m.binary(f"x{i}{j}") for i in range(n + 1) for j in range(n + 1) if i != j}
    load = [None, *(m.var(f"u{i}", lb=need[i], ub=room) for i in range(1, n + 1))]
    late = [None, *(m.var(f"t{i}", lb=rng.randint(0, 6), ub=20) for i in range(1, n + 1))]
    for i in range(1, n + 1):
        m.add(quicksum(x[i, j] for j in range(n + 1) if j != i) == 1, f"out{i}")
        m.add(quicksum(x[j, i] for j in range(n + 1) if j != i) == 1, f"in{i}")
    for i, j in itertools.permutations(range(1, n + 1), 2):
        m.add(load[i] - load[j] + room * x[i, j] <= room - need[j], f"load{i}{j}")
        if case % 2:
            m.add(late[i] + 3 <= late[j] + 23 * (1 - x[i, j]), f"time{i}{j}")
    if case % 3 == 0:
        m.add(quicksum(x[0, j] for j in range(1, n + 1)) <= 3)
    return m.minimize(quicksum(rng.randint(1, 30) * v for v in x.values())).problem()


def test_routes_match_plain_branch_and_bound():
    rng = random.Random(7)
    for case in range(12):
        p = small_routes(rng, case)
        found = cpsat.build(Matrix(p), time.perf_counter() + 5).routes
        assert found is not None and len(found.arcs) == 30
        assert len(found.orders) == (40 if case % 2 else 20)
        a, b = solve(p, engine="cpsat", threads=2), solve(p, engine="highs")
        assert (a.status, a.objective) == (b.status, b.objective)


def test_routes_need_every_row():
    p = small_routes(random.Random(1), 0)

    def routes(change):
        built = cpsat.build(Matrix(edited(p, change)), time.perf_counter() + 5)
        return built.routes

    def without(name):
        def change(data):
            data["constraints"] = [r for r in data["constraints"] if r["name"] != name]

        return change

    def slack(data):  # j may come at the same load as i, so a closed tour is possible
        next(r for r in data["constraints"] if r["name"] == "load12")["rhs"] = 10

    assert routes(lambda data: None) is not None
    assert routes(without("load12")) is None
    assert routes(without("out3")) is None
    assert routes(without("in5")) is None
    assert routes(slack) is None
    for change in (without("load12"), without("out3"), slack):
        q = edited(p, change)
        a, b = solve(q, engine="cpsat", threads=2), solve(q, engine="highs")
        assert (a.status, a.objective) == (b.status, b.objective)


# Packing


def test_packing():
    for seed in range(12):
        p = structured.packing(9, seed, capacity=100, low=20, high=70)
        r = solve(p)
        assert r.engine == "packing" and r.status == "optimal" and verify(p, r.values).valid
        assert r.objective == solve(p, engine="highs").objective


def test_cutting_stock_with_order_rows():
    rng = random.Random(2)
    m = Model()
    bins = range(8)
    y = [m.binary(f"y{j}") for j in bins]
    x = [[m.integer(f"x{i}_{j}") for j in bins] for i in range(4)]
    for row in x:
        m.add(quicksum(row) >= rng.randint(3, 6))
    for j in bins:
        m.add(quicksum(w * x[i][j] for i, w in enumerate((4.5, 3.5, 2.5, 6))) <= 10 * y[j])
        if j:
            m.add(y[j] <= y[j - 1])
    p = m.minimize(3 * quicksum(y) + 1).problem()
    r = solve(p)
    assert r.engine == "packing" and r.status == "optimal"
    assert r.objective == solve(p, engine="highs").objective


def test_packing_rejects_near_misses():
    p = structured.packing(8, 1, capacity=100, low=20, high=60)
    assert packing.recognize(p) is not None
    changes = [
        lambda d: d["objective"].update(y0=2),  # one bin costs more
        lambda d: d["objective"].update(x0_0=1),  # an assignment cost
        lambda d: d["constraints"][-1]["terms"].update(y0=-1),  # two bins in one row
        lambda d: d["constraints"][-1]["terms"].update(x0_0=5),  # foreign item
        lambda d: d["variables"][1].update(ub=0),  # a closed bin
        lambda d: d["constraints"][0].update(rhs=0),
        lambda d: d["constraints"][0]["terms"].pop("x0_1"),  # a forbidden place
        lambda d: d["constraints"].append(
            {"name": "extra", "terms": {"x0_0": 1, "x1_0": 1}, "op": "<=", "rhs": 1}
        ),
        lambda d: d.update(sense="max"),
    ]
    for change in changes:
        q = edited(p, change)
        assert packing.recognize(q) is None
    q = edited(p, lambda d: d["constraints"][-1]["terms"].update(x0_2=99))
    assert packing.recognize(q) is None


def test_packing_infeasible():
    p = structured.packing(6, 1, capacity=100, low=60, high=70)
    few = edited(p, lambda d: d["constraints"].pop(0))
    assert packing.recognize(few) is None
    m = Model()
    y = [m.binary(f"y{j}") for j in range(2)]
    x = [[m.binary(f"x{i}{j}") for j in range(2)] for i in range(3)]
    for row in x:
        m.add(quicksum(row) == 1)
    for j in range(2):
        m.add(quicksum(6 * x[i][j] for i in range(3)) <= 10 * y[j])
    r = m.minimize(quicksum(y)).solve()
    assert (r.engine, r.status) == ("packing", "infeasible")


# Tours


def test_tours():
    for seed in range(4):
        p = structured.tour(7, seed)
        r = solve(p)
        assert r.engine == "tour" and r.status == "optimal" and verify(p, r.values).valid
        assert r.objective == solve(p, engine="highs", time_limit=60).objective


def test_tour_rejects_near_misses():
    p = structured.tour(6, 1)
    found = tour.recognize(p)
    assert found is not None and len(found.arcs) == 30
    link = next(i for i, r in enumerate(p.constraints) if r.op == "<=")
    changes = [
        lambda d: d["constraints"].pop(link),  # one subtour would be allowed
        lambda d: d["constraints"][link].update(rhs=4),  # stricter than an order
        lambda d: d["constraints"][0].update(rhs=2),
        lambda d: d["objective"].update(u1=1),  # positions have a cost
        lambda d: next(v for v in d["variables"] if v["name"] == "u1").update(ub=2),
        lambda d: d["constraints"][0]["terms"].pop("x0_1"),
    ]
    for change in changes:
        assert tour.recognize(edited(p, change)) is None


def test_asymmetric_tour_with_missing_arcs():
    p = structured.tour(6, 2)

    def change(d):
        rng = random.Random(0)
        for k in d["objective"]:
            d["objective"][k] = rng.randint(1, 50)
        for v in d["variables"]:
            if v["name"] in ("x1_2", "x0_3"):
                v["ub"] = 0  # a forbidden arc is a different model

    assert (
        solve(edited(p, change)).objective
        == solve(edited(p, change), engine="highs", time_limit=60).objective
    )


# Large linear programs


def large_lp(limit=60):
    rng = random.Random(1)
    m = Model()
    x = [m.var(f"x{i}", ub=50) for i in range(2500)]
    for _ in range(1200):
        m.add(quicksum(rng.randint(1, 9) * v for v in rng.sample(x, 20)) <= rng.randint(50, 200))
    m.add(quicksum(x[:9]) >= limit)
    return m.maximize(quicksum(rng.randint(1, 30) * v for v in x)).problem()


def test_concurrent_lp():
    import threading

    p = large_lp()
    r = solve(p)
    assert r.status == "optimal" and "-" in r.details["method"]
    assert r.objective == pytest.approx(solve(p, engine="highs").objective, rel=1e-8)
    assert len(r.details["shadow_prices"]) == len(p.constraints)
    assert solve(large_lp(limit=1000)).status == "infeasible"
    stop = threading.Event()
    stop.set()
    assert solve(p, cancel=stop).status in ("limit", "optimal")


# Quadratic binaries


def random_quadratic(rng, sense, n=9):
    m = Model()
    x = [m.binary(f"x{i}") for i in range(n)]
    goal = quicksum(
        rng.randint(-9, 9) * a * b for a, b in itertools.combinations(x, 2)
    ) + quicksum(rng.randint(-9, 9) * a for a in x)
    return (m.maximize if sense == "max" else m.minimize)(goal + 2).problem()


@pytest.mark.parametrize("package", [True, False])
def test_quadratic_binaries_against_enumeration(package, monkeypatch):
    """The optimum is proved with QQA and without it."""
    if package and not qubo.available():
        pytest.skip("QQA is not installed")
    monkeypatch.setattr(qubo, "available", lambda: package)
    rng = random.Random(12)
    for sense in ("max", "min"):
        for _ in range(3):
            p = random_quadratic(rng, sense)
            values = [
                verify(p, {f"x{i}": b for i, b in enumerate(bits)}).objective
                for bits in itertools.product((0, 1), repeat=9)
            ]
            r = solve(p, time_limit=10)
            assert r.status == "optimal"
            assert r.objective == (max if sense == "max" else min)(values) == r.bound


@pytest.mark.skipif(not qubo.available(), reason="needs QQA")
def test_large_cut_reports_a_valid_unproven_solution():
    p = structured.cut(400, 8, 1)
    seen = []
    r = solve(p, time_limit=3, on_progress=seen.append)
    assert r.engine == "qubo" and r.status == "feasible" and r.bound is None
    assert r.details["method"] == "qqa" and verify(p, r.values).objective == r.objective
    assert r.objective >= 0.6 * len(p.quadratic)
    assert [q["objective"] for q in seen] == sorted(q["objective"] for q in seen)


def test_annealing_can_be_watched():
    """The picture gets relaxed variables, and watching does not change what is returned."""
    if not qubo.available():
        pytest.skip("qqa is not installed")
    p, seen = structured.cut(140, 4, 4), []  # smaller models are proven without a search
    r = solve(p, time_limit=10, on_view=seen.append)
    assert r.objective == solve(p, time_limit=20).objective
    shown = [v for v in seen if v["kind"] == "population"]
    assert shown and {v["kind"] for v in seen} <= {"population", "tree"}  # then comes the proof
    for v in shown:
        assert len(v["x"]) == len(v["index"]) == 140 and all(0 <= x <= 1 for x in v["x"])


def test_missing_package_is_explained(monkeypatch):
    monkeypatch.setattr(qubo, "available", lambda: False)
    p = structured.cut(450, 8, 1)
    with pytest.raises(ValueError, match=r"eiyaopt\[qqa\]"):
        solve(p, engine="qubo")
    r = solve(p, time_limit=1)
    assert r.values and "qqa" in r.details["hint"]
    with pytest.raises(ValueError, match="products"):
        solve(parse("max: x\nc: x <= 1"), engine="qubo")


# Graphs


def exhaustive(p: Problem):
    """The best value over all points of a small pure binary model."""
    m = Matrix(p)
    n = len(m.names)
    points = (np.arange(2**n)[:, None] >> np.arange(n) & 1).astype(float)
    activity = (m.a @ points.T).T
    valid = ((activity >= m.lower - 1e-9) & (activity <= m.upper + 1e-9)).all(1)
    values = points[valid] @ m.cost + m.offset
    return None if not len(values) else values.max() if p.sense == "max" else values.min()


def same(a, b):
    return a is None and b is None or a == pytest.approx(b)


def test_clique_kernel_agrees_with_exhaustive_search():
    rng = np.random.default_rng(3)
    for _ in range(60):
        n = int(rng.integers(2, 11))
        a = np.triu(rng.random((n, n)) < rng.random(), 1)
        a |= a.T
        w = rng.integers(0, 9, n)
        value, members, done = graphs._clique(a, w, 5.0)
        best = max(
            sum(w[list(c)])
            for k in range(n + 1)
            for c in itertools.combinations(range(n), k)
            if all(a[i, j] for i, j in itertools.combinations(c, 2))
        )
        assert done and value == best == sum(w[members])
        assert all(a[i, j] for i, j in itertools.combinations(members, 2))


def test_independent_sets_and_vertex_covers():
    rng = random.Random(4)
    recognized = 0
    for case in range(40):
        n, cover = rng.randint(3, 11), case % 3 == 0
        m = Model()
        x = [m.binary(f"x{i}") for i in range(n)]
        for i, j in itertools.combinations(range(n), 2):
            if rng.random() < 0.4:
                m.add(x[i] + x[j] >= 1 if cover else x[i] + x[j] <= 1)
        if case % 4 == 1:
            m.add(3 * x[0] + 4 * x[1] + 5 * x[2] <= 6)  # any two exceed the limit
        if case % 4 == 2:
            m.add(quicksum(x) <= n - 1)  # not a conflict between pairs
        value = quicksum(rng.choice([rng.randint(-3, 9), 0.5]) * v for v in x) + 2
        p = (m.minimize(value) if cover else m.maximize(value)).problem()
        if not p.constraints:
            continue
        r = solve(p, engine="auto", time_limit=10)
        assert r.status == ("optimal" if exhaustive(p) is not None else "infeasible")
        assert same(r.objective, exhaustive(p))
        recognized += r.engine == "stable"
        if case % 4 == 2 and not cover and n > 3:
            assert graphs.recognize_stable(p) is None
    assert recognized > 15


def test_independent_set_hands_its_plan_to_the_race(monkeypatch):
    p = structured.independent(60, 0.3, 5)
    expected = solve(p).objective
    monkeypatch.setattr(graphs._graph, "clique", lambda n, *_: (0, [], False), raising=True)
    r = solve(p, time_limit=20)
    assert r.engine == "portfolio" and r.objective == expected
    assert "independent set" in r.details["fallback"]


def test_coloring():
    rng = random.Random(9)
    recognized = 0
    for case in range(30):
        n, colors = rng.randint(3, 4), 3
        m = Model()
        y = [m.binary(f"y{c}") for c in range(colors)]
        x = [[m.binary(f"x{v}_{c}") for c in range(colors)] for v in range(n)]
        for row in x:
            m.add(quicksum(row) == 1)
        for u, v in itertools.combinations(range(n), 2):
            if rng.random() < 0.7:
                for c in range(colors):
                    m.add(x[u][c] + x[v][c] <= (y[c] if case % 2 else 1))
        for v in range(n):
            for c in range(colors):
                m.add(x[v][c] <= y[c])
        if case % 5 == 0:
            m.add(y[1] <= y[0])
            m.add(y[2] <= y[1])
        if case % 5 == 1:
            m.add(quicksum(row[0] for row in x) <= 1)  # a limit the graph does not know
        if case % 5 == 2:
            m.add(x[0][0] + x[1][1] <= 1)  # a conflict between two colors
        p = m.minimize(rng.choice([2, 0.1, 0.7]) * quicksum(y) + 0.2).problem()
        r = solve(p, time_limit=10, threads=2)
        assert same(r.objective, exhaustive(p))
        assert r.status == ("infeasible" if exhaustive(p) is None else "optimal")
        recognized += r.engine == "coloring"
    assert recognized > 12


def test_coloring_proves_more_than_the_clique():
    p = structured.coloring(30, 0.4, 10, 1)
    r = solve(p, time_limit=30)
    assert r.engine == "coloring" and r.status == "optimal"
    assert r.objective > r.details["clique"]


# Identical machines


def test_makespan():
    rng = random.Random(12)
    for case in range(25):
        n, machines = rng.randint(3, 9), rng.randint(2, 4)
        lengths = [rng.randint(1, 30) * rng.choice([1, 0.5]) for _ in range(n)]
        m = Model()
        x = [[m.binary(f"x{i}_{j}") for j in range(machines)] for i in range(n)]
        end = m.var("end", lb=40 if case % 5 == 0 else 0)
        for row in x:
            m.add(quicksum(row) == 1)
        for j in range(machines):
            m.add(quicksum(p * row[j] for p, row in zip(lengths, x, strict=True)) <= end)
        p = m.minimize(rng.choice([3, 0.1, 1.7]) * end - 0.3).problem()
        r = solve(p, time_limit=10)
        assert r.engine == "makespan" and r.status == "optimal"
        assert r.objective == pytest.approx(solve(p, engine="highs").objective)

        def slower(data):
            row = next(r for r in data["constraints"] if "end" in r["terms"])
            row["terms"]["x0_0"] += 1

        assert makespan.recognize(edited(p, slower)) is None  # one machine is slower
        assert makespan.recognize(edited(p, lambda d: d["objective"].update(x0_0=1.0))) is None


def test_makespan_decides_tight_cases():
    """A bound that no plan reaches: 3 machines, nine jobs, average load 2 below the optimum."""
    lengths = [7, 7, 6, 6, 5, 5, 4, 4, 4]
    plan = makespan._exact([7, 6, 5, 4], [2, 2, 2, 3], 16, 3, time.perf_counter() + 10)
    groups = makespan._balance(lengths, 3, 0, time.perf_counter() + 1)
    best = min(
        max(sum(lengths[i] for i in range(9) if pick[i] == j) for j in range(3))
        for pick in itertools.product(range(3), repeat=9)
    )
    assert best == 16 or plan == []
    assert max(sum(lengths[i] for i in g) for g in groups) >= best
    assert (plan != []) == (best <= 16)


# Implied rows


def test_split_links_keep_every_plan():
    rng = random.Random(2)
    added = 0
    for _ in range(25):
        m = Model()
        y = [m.binary(f"y{j}") for j in range(3)]
        x = [[m.binary(f"x{i}_{j}") for j in range(3)] for i in range(3)]
        for row in x:
            m.add(quicksum(row) == 1 if rng.random() < 0.6 else quicksum(row) <= 2)
        for j in range(3):
            m.add(quicksum(row[j] for row in x) <= rng.choice([2, 3, 5]) * y[j])
        costs = [rng.randint(1, 9) for _ in range(12)]
        p = m.minimize(
            quicksum(c * v for c, v in zip(costs, [*y, *itertools.chain(*x)], strict=True))
        ).problem()
        data = Matrix(p)
        rows = tighten.split_links(data)
        added += len(rows)
        for bits in itertools.product((0, 1), repeat=12):
            point = np.array(bits, float)
            if data.clean(point) is not None:
                assert all(point[i] <= u * point[k] + 1e-9 for i, k, u in rows)
        assert solve(p, engine="portfolio").objective == exhaustive(p)
    assert added > 50
