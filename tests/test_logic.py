"""Logic helpers compared with direct evaluation of what they promise."""

import random

import pytest

from eiyaopt import Model


def pinned(value, build):
    m = Model()
    x = m.var("x", lb=-5, ub=5)
    m.add(x == value)
    return m, x, build(m, x)


@pytest.mark.parametrize("value", [-5, -1.5, 0, 2, 5])
def test_abs_max_min(value):
    for goal in ("maximize", "minimize"):
        m, _, y = pinned(value, lambda m, x: m.abs_of(x - 1))
        getattr(m, goal)(y)
        assert m.solve().objective == pytest.approx(abs(value - 1))
        m, _, y = pinned(value, lambda m, x: m.max_of([x, 2 - x, 1]))
        getattr(m, goal)(y)
        assert m.solve().objective == pytest.approx(max(value, 2 - value, 1))
        m, _, y = pinned(value, lambda m, x: m.min_of([x, 2 - x, 1]))
        getattr(m, goal)(y)
        assert m.solve().objective == pytest.approx(min(value, 2 - value, 1))


def test_piecewise():
    points = [(-5, 3), (-1, 0), (2, 4), (5, 4.5)]
    rng = random.Random(4)
    for _ in range(12):
        value = rng.uniform(-5, 5)
        left = max(i for i in range(3) if points[i][0] <= value)
        (a, fa), (b, fb) = points[left], points[left + 1]
        expected = fa + (value - a) / (b - a) * (fb - fa)
        for goal in ("maximize", "minimize"):
            m, _, y = pinned(value, lambda m, x: m.piecewise(x, points))
            getattr(m, goal)(y)
            assert m.solve().objective == pytest.approx(expected, abs=1e-5)
    with pytest.raises(ValueError):
        Model().piecewise(1, [(0, 0), (0, 1)])


@pytest.mark.parametrize("active", [0, 1])
def test_indicator(active):
    for op, worst in (("<=", 5), (">=", -5), ("==", None)):
        for state in (0, 1):
            m = Model()
            x, on = m.var("x", lb=-5, ub=5), m.binary("on")
            rel = {"<=": x <= 2, ">=": x >= 2, "==": x == 2}[op]
            m.indicator(on, rel, active=active).add(on == state)
            bound = 2 if state == active else worst
            if op != ">=":
                assert m.maximize(x).solve().objective == pytest.approx(bound or 5)
            if op != "<=":
                assert m.minimize(x).solve().objective == pytest.approx(bound or -5)
    m = Model()
    with pytest.raises(ValueError, match="finite bounds"):
        m.indicator(m.binary("on"), m.var("free") <= 1)
    with pytest.raises(TypeError):
        m.indicator(m.var("notbinary"), m.var("z", ub=1) <= 1)


def test_vars_and_powers():
    m = Model()
    x = m.vars([(i, j) for i in range(2) for j in range(2)], "binary")
    assert x[1, 0].name == "x[1,0]"
    m.maximize(sum(x.values()) - (x[0, 0] + x[0, 1]) ** 2)
    assert m.solve().objective == 2
    assert m.maximize(3 * x[0, 0] ** 3 - x[0, 1]).solve().objective == 3


def test_pulp_plugin():
    pulp = pytest.importorskip("pulp")
    from eiyaopt.pulp_solver import EiyaOptSolver

    def plan(category, extra=None):
        p = pulp.LpProblem("plan", pulp.LpMaximize)
        x, y = (p.add_variable(k, 0, None, category) for k in "xy")
        p += 45 * x + 70 * y + 3
        p += 2 * x + 5 * y <= 100, "wood"
        p += 3 * x + 2 * y <= 90, "labor"
        if extra:
            p += x >= extra
        return p, x, y

    p, x, y = plan("Integer")
    p.solve(EiyaOptSolver())
    assert (x.varValue, y.varValue, pulp.value(p.objective)) == (22, 11, 1763)
    p, x, y = plan("Continuous")
    p.solve(EiyaOptSolver(timeLimit=10))
    prices = {c.name: c.pi for c in p.constraints()}
    assert 100 * prices["wood"] + 90 * prices["labor"] + 3 == pytest.approx(
        pulp.value(p.objective)
    )
    p, *_ = plan("Integer", extra=99)
    assert p.solve(EiyaOptSolver()).status == pulp.constants.LpSolveStatus.Infeasible
