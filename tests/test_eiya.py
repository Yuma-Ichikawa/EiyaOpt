"""Our own branch and cut: against exhaustive search and HiGHS, with proofs that hold."""

import random
import threading
import time

import numpy as np
import pytest

from eiyaopt import Model, parse, quicksum, solve, verify
from eiyaopt.engines.solvers import eiya
from eiyaopt.matrix import Matrix

pytestmark = pytest.mark.skipif(not eiya.available(), reason="the native kernel is missing")


def random_model(rng, *, decimals, open_ended):
    m = Model()
    n = rng.randint(3, 11)

    def number(low, high):
        return rng.randint(10 * low, 10 * high) / 10 if decimals else rng.randint(low, high)

    x = []
    for i in range(n):
        kind = rng.choice("bbiic") if i else "i"
        if kind == "b":
            x.append(m.binary(f"x{i}"))
        elif kind == "i":
            x.append(m.integer(f"x{i}", lb=rng.choice([0, -4]), ub=rng.randint(1, 9)))
        else:
            top = None if open_ended and rng.random() < 0.6 else 7.5
            x.append(m.var(f"x{i}", lb=rng.choice([0, -3]), ub=top))
    for _ in range(rng.randint(2, 8)):
        some = [v for v in x if rng.random() < 0.6] or x[:1]
        row, side, how = quicksum(number(-6, 9) * v for v in some), number(-5, 30), rng.random()
        m.add(row <= side if how < 0.55 else row >= side - 15 if how < 0.88 else row == side)
    value = quicksum(number(-9, 9) * v for v in x) + number(-5, 5)
    return (m.maximize(value) if rng.random() < 0.5 else m.minimize(value)).problem()


@pytest.mark.parametrize("decimals", [False, True])
@pytest.mark.parametrize("open_ended", [False, True])
def test_random_models(decimals, open_ended):
    rng = random.Random(100 * decimals + open_ended)
    proven = 0
    for case in range(60):
        p = random_model(rng, decimals=decimals, open_ended=open_ended)
        b = solve(p, engine="highs", time_limit=20)
        if b.status not in ("optimal", "infeasible"):
            continue
        a = solve(p, engine="eiya", threads=1 + case % 3, time_limit=20)
        assert a.status == b.status, (case, a.message)
        if a.values:
            assert verify(p, a.values).valid
            assert a.objective == pytest.approx(b.objective, rel=1e-6, abs=1e-6)
            proven += bool(a.details["rigorous"])
    assert proven >= 20


def test_knapsacks_that_need_many_nodes():
    """Equal ratios and several rows. The value is compared with CP-SAT."""
    rng = random.Random(3)
    for _ in range(3):
        m = Model()
        x = [m.binary(f"x{i}") for i in range(28)]
        rows = [[rng.randint(20, 99) for _ in x] for _ in range(4)]
        for row in rows:
            m.add(quicksum(w * v for w, v in zip(row, x, strict=True)) <= sum(row) // 2)
        gain = [sum(row[i] for row in rows) + 10 for i in range(28)]
        p = m.maximize(quicksum(g * v for g, v in zip(gain, x, strict=True))).problem()
        a = solve(p, engine="eiya", threads=4, time_limit=60)
        assert a.status == "optimal" and a.details["rigorous"]
        assert a.objective == solve(p, engine="cpsat", time_limit=60).objective


def test_rows_become_whole_numbers():
    p = parse(
        "max: x + y\na: 0.1 x + 0.2 y <= 0.3\nb: 1.25 x - 0.5 y >= -2\nx <= 9\ny <= 9\nint x, y"
    )
    ready = eiya.Prepared(Matrix(p))
    assert ready.exact
    assert ready.data.tolist() == [1, 2, 5, -2]
    assert (ready.upper[0], ready.lower[1]) == (3, -8)
    assert ready.step == 1


def test_a_tolerance_is_never_mistaken_for_a_proof():
    """x + y = 1/3 of a unit is missed by 1e-7: tolerance based solvers call this feasible."""
    text = "min: x\nc: 3 x + 3 y = 1.0000001\nx <= 5\ny <= 5\nint x, y"
    r = solve(parse(text), engine="eiya")
    assert r.status == "infeasible"


def test_stops_on_request_and_keeps_the_best_plan():
    rng = random.Random(1)
    m = Model()
    x = [m.integer(f"x{i}", ub=9) for i in range(120)]
    for _ in range(60):
        m.add(quicksum(rng.randint(100, 999) * v for v in x) <= 90_000)
    p = m.maximize(quicksum(rng.randint(400, 999) * v for v in x)).problem()
    cancel = threading.Event()
    threading.Timer(0.6, cancel.set).start()
    start = time.perf_counter()
    r = solve(p, engine="eiya", time_limit=60, cancel=cancel)
    assert time.perf_counter() - start < 5
    assert r.status == "feasible" and r.bound >= r.objective


def test_the_tree_can_be_drawn():
    largest = 0
    for seed in range(4):  # some models are finished before a tree begins
        rng = random.Random(seed)
        m = Model()
        x = [m.integer(f"x{i}", ub=9) for i in range(30)]
        for _ in range(8):
            m.add(quicksum(rng.randint(100, 600) * v for v in x) <= 9000)
        p = m.maximize(quicksum(rng.randint(200, 600) * v for v in x)).problem()
        seen = []
        r = solve(p, engine="eiya", time_limit=30, on_view=seen.append)
        assert r.status == "optimal"
        known = {}
        for message in seen:
            assert message["kind"] == "tree"
            for number, parent, depth, bound, state in message["nodes"]:
                assert state in range(4)
                bound = np.inf if bound is None else bound
                if parent:
                    assert known[parent][0] == depth - 1
                    assert bound <= known[parent][1] + 1e-6  # a part never beats the whole
                known[number] = depth, bound
        largest = max(largest, len(known))
    assert largest > 10


def test_refuses_models_it_is_not_made_for():
    with pytest.raises(ValueError, match="1,200"):
        solve(parse("max: x\nc: x <= 3"), engine="eiya")


def test_conflicts_are_minimal():
    p = parse(
        "min: x\na: x + y >= 10\nb: x + y <= 6\nc: x - y <= 3\nd: x <= 9\ne: 2 x + y <= 40\nz: y >= 0"
    )
    r = solve(p, engine="highs")
    assert r.status == "infeasible" and sorted(r.details["conflict_rows"]) == ["a", "b"]
    rng = np.random.default_rng(4)
    for _ in range(40):  # HiGHS's own analysis crashed on models like these
        m = Model()
        x = [m.var(f"x{i}", lb=-3, ub=7.5) for i in range(5)]
        for row in rng.integers(-6, 9, (7, 5)):
            m.add(
                quicksum(int(a) * v for a, v in zip(row, x, strict=True))
                == int(rng.integers(-9, 30))
            )
        r = solve(m.minimize(x[0]).problem(), engine="highs")
        assert r.status in ("optimal", "infeasible")
