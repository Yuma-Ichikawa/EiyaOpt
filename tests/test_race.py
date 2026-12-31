"""The cooperative engines must agree with exhaustive search and with each other."""

import itertools
import math
import random
import threading
import time

import pytest

from eiyaopt import Model, parse, quicksum, solve, verify
from eiyaopt.engines import race
from eiyaopt.engines.solvers import cpsat
from eiyaopt.matrix import Matrix, common_step
from eiyaopt.schema import Options


@pytest.fixture(autouse=True)
def no_silent_failures(monkeypatch):
    """The race survives a broken member, so the tests must notice one."""
    original = race.conclude

    def strict(p, board, *args, **kwargs):
        assert not board.errors, board.errors
        return original(p, board, *args, **kwargs)

    monkeypatch.setattr(race, "conclude", strict)


def random_mip(rng, *, continuous=False, n=8, m=5):
    model = Model("random")
    x = []
    for i in range(n):
        if continuous and i % 3 == 0:
            x.append(model.var(f"x{i}", ub=rng.randint(1, 5)))
        else:
            x.append(model.integer(f"x{i}", lb=rng.randint(-2, 0), ub=rng.randint(1, 2)))
    for _ in range(m):
        row = quicksum(rng.randint(-9, 9) * v for v in x)
        rhs = rng.randint(-6, 14)
        model.add(row <= rhs if rng.random() < 0.7 else row >= -rhs)
    goal = quicksum(rng.randint(-9, 9) * v for v in x) + rng.randint(-3, 3)
    (model.maximize if rng.random() < 0.5 else model.minimize)(goal)
    return model.problem()


def brute(p):
    best = None
    ranges = [range(int(v.lb), int(v.ub) + 1) for v in p.variables]
    for point in itertools.product(*ranges):
        check = verify(p, dict(zip((v.name for v in p.variables), point, strict=True)))
        if check.valid:
            better = max if p.sense == "max" else min
            best = check.objective if best is None else better(best, check.objective)
    return best


@pytest.mark.parametrize("engine", ["portfolio", "cpsat"])
def test_exhaustive(engine):
    rng = random.Random(5)
    for _ in range(12):
        p = random_mip(rng, n=6)
        expected = brute(p)
        r = solve(p, engine=engine, threads=3, time_limit=20)
        if expected is None:
            assert r.status == "infeasible"
        else:
            assert (r.status, r.objective) == ("optimal", expected)
            assert r.bound == expected and verify(p, r.values).valid


def test_mixed_models_match_single_highs():
    rng = random.Random(17)
    for _ in range(12):
        p = random_mip(rng, continuous=True, n=10, m=6)
        a = solve(p, engine="portfolio", threads=4, time_limit=20)
        b = solve(p, engine="highs", threads=1, time_limit=20)
        assert a.status == b.status
        if b.values:
            assert a.objective == pytest.approx(b.objective, rel=1e-6, abs=1e-6)


def test_exact_translation_is_refused_when_rounding_would_be_needed():
    def build(text):
        return cpsat.build(Matrix(parse(text)), time.perf_counter() + 5)

    assert build("max: x\nc: 0.1 x <= 0.35\nx <= 9\nint x").rows == [([0], [1], None, 3)]
    assert build("max: x + y\nc: x <= 3.5\nint x\ny <= 1.5") is None  # y may be fractional
    assert build("max: x\nc: 0.12345678901 x <= 1\nint x\nx<=9") is None
    assert build("max: x\nc: -x <= 0\nint x") is None  # unbounded domain
    assert build("max: x\nc: 2 x = 3\nx <= 9\nint x") == "infeasible"
    with pytest.raises(ValueError, match="cpsat"):
        solve(parse("max: x\nc: x <= 1.5"), engine="cpsat")


def test_bound_propagation_never_cuts_solutions():
    rng = random.Random(23)
    for _ in range(60):
        lo = [rng.randint(-4, 0) for _ in range(4)]
        hi = [v + rng.randint(0, 5) for v in lo]
        rows = [
            (list(range(4)), [rng.choice([-3, -2, -1, 1, 2, 3]) for _ in range(4)],
             rng.choice([None, rng.randint(-9, 2)]), rng.choice([None, rng.randint(2, 9)]))
            for _ in range(3)
        ]  # fmt: skip

        def fits(x, rows=rows):
            return all(
                (low is None or low <= sum(a * b for a, b in zip(coef, x, strict=True)))
                and (high is None or sum(a * b for a, b in zip(coef, x, strict=True)) <= high)
                for _, coef, low, high in rows
            )

        points = [
            x
            for x in itertools.product(*(range(a, b + 1) for a, b in zip(lo, hi, strict=True)))
            if fits(x)
        ]
        new_lo, new_hi = list(lo), list(hi)
        feasible = cpsat.tighten(rows, new_lo, new_hi, math.inf)
        if not feasible:
            assert not points
        for x in points:
            assert all(a <= v <= b for a, v, b in zip(new_lo, x, new_hi, strict=True))


def test_blocks_report_progress_for_the_whole_model():
    rng = random.Random(3)
    m = Model()
    small = [m.integer(f"s{i}", ub=5) for i in range(2)]
    m.add(2 * small[0] + 3 * small[1] <= 7)
    x = [m.integer(f"x{i}", ub=3) for i in range(30)]
    for _ in range(12):
        m.add(quicksum(rng.randint(1, 40) * v for v in x) <= 300)
    m.maximize(quicksum(rng.randint(5, 60) * v for v in x) + 4 * small[0] + 5 * small[1] + 100)
    p, seen = m.problem(), []
    r = solve(p, time_limit=3, on_progress=seen.append)
    assert r.engine == "decomposition"
    assert seen and seen == r.details["trace"]
    known = [q for q in seen if q["objective"] is not None]
    assert known[-1]["objective"] == pytest.approx(r.objective)
    assert all(q["bound"] is None or q["bound"] >= r.objective - 1e-6 for q in seen)


def test_blocks():
    m = Model()
    x = [m.integer(f"x{i}", ub=5) for i in range(4)]
    y = [m.var(f"y{i}", ub=2.5) for i in range(2)]
    free = m.integer("free", ub=7)
    m.add(3 * x[0] + 2 * x[1] <= 11).add(x[0] - x[1] >= -2)
    m.add(5 * x[2] + 3 * x[3] + y[0] <= 17).add(x[2] + y[1] <= 4)
    m.maximize(quicksum([2 * x[0], 3 * x[1], 4 * x[2], x[3], y[0], y[1], free, 10]))
    r = m.solve()
    assert r.engine == "decomposition" and r.details["blocks"] == 3
    assert r.objective == pytest.approx(m.solve(engine="highs").objective)
    assert r.status == "optimal" and r.bound == r.objective
    m.add(x[0] + x[1] >= 11)
    assert m.solve().status == "infeasible"


def test_products():
    rng = random.Random(3)
    for _ in range(15):
        m = Model()
        a, b, c = (m.binary(k) for k in "abc")
        z = m.integer("z", lb=-2, ub=3)
        goal = quicksum(
            rng.randint(-5, 5) * t for t in (a * b, b * c, a * z, c * z, a * a, z, b, c)
        )
        m.add(a + b + c + z >= rng.randint(-1, 2))
        (m.maximize if rng.random() < 0.5 else m.minimize)(goal)
        assert m.solve().objective == brute(m.problem())
    assert solve(parse("max: a * z\nbin a\nc: z <= 4")).objective == 4  # no limit for z itself


def test_convex_quadratic():
    r = solve(parse("min: (x - 3)^2 + 2 y^2 - x*y\nc: x + y >= 1"))
    assert r.objective == pytest.approx(-9 / 7, abs=1e-5)
    r = solve(parse("max: 4 x - x^2 - y^2 + 7\nc: x + y >= 3"))
    assert r.objective == pytest.approx(10.5, abs=1e-5) and r["x"] == pytest.approx(2.5, abs=1e-4)
    for text, best in (("max: x^2\nx <= 1", 1), ("min: x*y - x\nx <= 1\ny <= 1", -1)):
        assert solve(parse(text)).objective == pytest.approx(best)
        with pytest.raises(ValueError, match="convex"):
            solve(parse(text), engine="highs")
    mixed = parse("min: x^2 + n\nc: x + n >= 1\nint n")
    assert solve(mixed).objective == pytest.approx(1)
    with pytest.raises(ValueError, match="integer variables"):
        solve(mixed, engine="highs")


def hard():
    """A market-split model. It has easy bounds and no quick proof."""
    rng = random.Random(1)
    m = Model("split")
    x = [m.binary(f"x{i}") for i in range(40)]
    slack = []
    for i in range(5):
        weights = [rng.randrange(100) for _ in x]
        over, under = m.var(f"o{i}"), m.var(f"u{i}")
        slack += [over, under]
        row = quicksum(w * v for w, v in zip(weights, x, strict=True))
        m.add(row + under - over == sum(weights) // 2)
    m.minimize(quicksum(slack))
    return m.problem()


def test_progress_cancel_and_limit():
    p, stop, seen = hard(), threading.Event(), []

    def watch(point):
        seen.append(point)
        if len(seen) > 3:
            stop.set()

    start = time.perf_counter()
    r = solve(p, time_limit=60, threads=4, on_progress=watch, cancel=stop)
    assert time.perf_counter() - start < 20
    assert r.status == "feasible" and r.details["verified"] and r.engine in ("highs", "portfolio")
    values = [q["objective"] for q in seen if q["objective"] is not None]
    assert values == sorted(values, reverse=True) and values[-1] >= r.objective - 1e-9

    start = time.perf_counter()
    r = solve(p, time_limit=2, threads=4)
    assert time.perf_counter() - start < 6
    assert r.engine == "portfolio" and r.bound <= r.objective
    assert set(r.details["members"]) == {"highs", "cpsat", "eiya", "neighborhood"}
    assert "member_errors" not in r.details


def test_gap_target_is_reported_as_feasible():
    p = random_mip(random.Random(8), n=12, m=6)
    r = solve(p, relative_gap=0.5, engine="portfolio")
    assert r.status in ("optimal", "feasible")
    assert r.status == "optimal" or r.gap <= 0.5


def test_roster_uses_every_thread():
    for threads in range(1, 33):
        for kind in (None, "pure", "lifted", "machines"):
            for small, own in itertools.product((False, True), repeat=2):
                roster = race.divide(threads, kind, small=small, own=own)
                assert roster["highs"] >= 1 and all(v >= 0 for v in roster.values())
                assert threads <= sum(roster.values()) <= threads + max(1, threads // 4)


def test_scip_joins_the_race():
    """SCIP is optional. Its bounds and solutions must agree with the other members."""
    pytest.importorskip("pyscipopt")
    rng = random.Random(5)
    for case in range(6):
        m = Model()
        x = [m.integer(f"x{i}", ub=9) if i % 2 else m.var(f"x{i}", ub=9) for i in range(8)]
        for _ in range(5):
            m.add(quicksum(rng.randint(0, 9) * v for v in x) <= rng.randint(20, 60))
        value = quicksum(rng.randint(1, 20) * v for v in x) + 3
        p = (m.maximize(value) if case % 2 else m.minimize(-1 * value)).problem()
        start = time.perf_counter()
        r = race.run(p, Options(), start + 20, start=start, members={"highs": 1, "scip": 5})
        assert not r.details.get("member_errors")
        assert r.status == "optimal"
        assert r.objective == pytest.approx(solve(p, engine="highs").objective, abs=1e-6)


def test_scip_alone_reports_proof_and_infeasibility():
    pytest.importorskip("pyscipopt")
    from eiyaopt.engines.solvers import scip

    for text, status in (
        ("max: 5 x + 4 y + 3 z\na: 2 x + 3 y + z <= 5\nb: 4 x + y + 2 z <= 11\nint x, y", 1),
        ("max: x\na: 2 x + 4 y = 7\nx <= 9\ny <= 9\nint x, y", 0),
    ):
        p = parse(text)
        for ident in range(len(scip.SETTINGS)):
            board = race.Board(Matrix(p), 0.0, time.perf_counter())
            scip.compete(p, board, ident=ident, seed=1, deadline=time.perf_counter() + 20)
            assert board.proof == ("optimal" if status else "infeasible"), ident
            if status:
                assert -board.value == pytest.approx(solve(p, engine="highs").objective)


def test_objective_step():
    assert common_step([0.5, 1.25]) == 0.25
    assert common_step([6, 9, -12]) == 3
    assert common_step([1 / 3]) is None
    m = Matrix(parse("min: 2 x + 4 y + 1\nint x, y"))
    assert m.tighten(2.2) == 3 and m.tighten(3.0000001) == pytest.approx(3)


def test_options():
    assert Options().threads == 0
    with pytest.raises(ValueError):
        solve(parse("max: x\nx<=1"), threads=-1)


def test_infeasible_only_through_integrality_returns_promptly():
    """HiGHS can spend unlimited time explaining such models, so nobody may ask it to."""
    rng = random.Random(2)
    m = Model()
    x = [m.binary(f"x{i}") for i in range(60)]
    for i in range(30):
        m.add(quicksum(2 * v for v in rng.sample(x, 12)) == 11 + 2 * (i % 2), f"odd{i}")
    m.minimize(quicksum(x))
    start = time.perf_counter()
    for engine in ("highs", "portfolio"):
        r = solve(m.problem(), engine=engine, time_limit=5, threads=2)
        assert r.status == "infeasible" and "conflict_rows" not in r.details
    assert time.perf_counter() - start < 12
