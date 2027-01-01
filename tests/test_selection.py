"""Convex quadratic goals with on/off decisions, compared with every on/off pattern."""

import itertools
import math
import random

import numpy as np
import pytest

from eiyaopt import Model, parse, quicksum, solve, verify
from eiyaopt.engines.rewrite import squares
from eiyaopt.engines.solvers import selection
from eiyaopt.insights import modify


def model(seed: int):
    """Amounts with switches, minimum quantities, a count and mixed rows. Any rank."""
    r = random.Random(seed)
    n, m = r.randint(1, 6), Model("selection")
    rank = r.choice([1, 2, n, n + 2])
    form = np.array([[round(r.gauss(0, 1), 2) for _ in range(n)] for _ in range(rank)])
    ridge, size = r.choice([0, 0, 0.05, 0.5]), r.choice([1, 3, 10])
    both, least = r.random() < 0.3, r.choice([0, 0, 0.1])
    x, z = [], []
    for i in range(n):
        top = round(r.uniform(0.3, 1) * size, 2)
        v = m.var(f"x{i}", lb=-top if both else 0, ub=top if both else r.choice([None, top]))
        if r.random() < 0.85:
            on = m.binary(f"z{i}")
            m.add(v <= top * on)
            z.append(on)
            if both:
                m.add(v >= -top * on)
            elif least:
                m.add(v >= least * top * on)
        elif not both:
            m.add(v <= top)
        x.append(v)
    z.append(m.binary("y"))
    if r.random() < 0.6:
        m.add(quicksum(z) <= r.randint(1, len(z)))
    if r.random() < 0.6:
        total = round(r.uniform(0.1, 0.6) * size * max(1, n / 3), 2)
        m.add(quicksum(x) == total) if r.random() < 0.5 else m.add(quicksum(x) >= total)
    for _ in range(r.randint(0, 2)):
        row = quicksum(r.randint(-3, 5) * v for v in x) + quicksum(
            r.randint(-2, 3) * v for v in z
        )
        m.add(row <= r.randint(0, 8))
    parts = [quicksum(float(c) * v for c, v in zip(line, x, strict=True)) for line in form]
    value = quicksum(s * s for s in parts) + quicksum(ridge * v * v for v in x)
    value += quicksum(round(r.uniform(-4, 2) * size, 2) * v for v in x) + r.choice([0, 5])
    value += quicksum(round(r.uniform(-1, 2) * r.choice([0, 1, 3]), 2) * v for v in z)
    return (m.maximize(-1 * value) if r.random() < 0.3 else m.minimize(value)).problem()


def best(p) -> float | None:
    """The value of the best plan, by solving for the amounts of every pattern."""
    names = [v.name for v in p.variables if v.kind == "binary"]
    sign = 1 if p.sense == "min" else -1
    values = []
    for bits in itertools.product((0, 1), repeat=len(names)):
        fixed = dict(zip(names, bits, strict=True))
        q = modify(p, {"lb": fixed, "ub": fixed})
        q = q.model_copy(
            update={
                "variables": [
                    v.model_copy(update={"kind": "continuous"}) if v.name in fixed else v
                    for v in q.variables
                ]
            }
        )
        r = solve(q, time_limit=10)
        if r.values:
            values.append(sign * r.objective)
    return sign * min(values) if values else None


@pytest.mark.parametrize("engine", ["auto", "spatial"])
@pytest.mark.parametrize("seed", range(24))
def test_every_pattern(seed, engine):
    p = model(seed)
    r = solve(p, engine=engine, threads=1 + 3 * (seed % 2), time_limit=20)
    expected = best(p)
    if expected is None:
        assert r.status == "infeasible"
        return
    assert r.status == "optimal" and verify(p, r.values).valid
    assert r.objective == pytest.approx(expected, rel=2e-5, abs=2e-5)


def test_forms_without_full_rank_keep_their_size():
    """A linear term outside of the range of the form once became a huge constant.

    Tolerances then counted relative to that constant, and a poor plan was called optimal.
    """
    terms = {("a", "a"): 1.0, ("b", "b"): 1.0 + 1e-10, ("a", "b"): 2.0}
    found, products, linear, constant = squares.complete(terms, {"a": 3.0, "b": -40.0})
    assert abs(constant) < 1e4 and all(abs(shift) < 1e4 for _, _, shift in found)
    for a, b in ((0.3, -0.7), (2.0, 5.0)):
        at = {"a": a, "b": b}
        value = constant + sum(c * at[k] for k, c in linear.items())
        value += sum(c * at[x] * at[y] for (x, y), c in products.items())
        value += sum(d * (sum(c * at[k] for k, c in f.items()) + s) ** 2 for d, f, s in found)
        assert value == pytest.approx((a + b) ** 2 + 3 * a - 40 * b, abs=1e-6)


def test_separable_part():
    rng = np.random.default_rng(4)
    form = rng.normal(size=(6, 9))
    q = form @ form.T
    d = squares.separable(q, [0, 1, 2, 3, 4])
    rest = q - np.diag([d.get(i, 0.0) for i in range(6)])
    assert np.linalg.eigvalsh(rest)[0] > -1e-9 and sum(d.values()) > 5 * np.linalg.eigvalsh(q)[0]
    assert squares.separable(np.ones((3, 3)), [0, 1, 2]) == {}


def test_portfolio_is_proven_quickly():
    rng = np.random.default_rng(1)
    factors = np.hstack([rng.normal(0.16, 0.05, (120, 1)), rng.normal(0, 0.07, (120, 5))])
    risk = factors @ factors.T + np.diag(rng.uniform(0.12, 0.45, 120) ** 2)
    m = Model("portfolio")
    share, use = m.array(120, ub=1, name="share"), m.array(120, "binary", name="use")
    m.add(share <= 0.25 * use).add(share >= 0.01 * use)
    m.add(share.sum() == 1).add(use.sum() <= 10)
    m.minimize(share @ risk @ share)
    r = m.solve(time_limit=20)
    assert (r.status, r.engine) == ("optimal", "selection") and r.elapsed < 10
    assert r[use].sum() <= 10 and math.isclose(r[share].sum(), 1, abs_tol=1e-6)


def test_near_misses_go_elsewhere():
    for text in (
        "min: x^2\na: x >= 1\nint x",  # a whole number
        "min: x^2 - y^2\na: x <= 3 z\nb: y <= 3 z\nx <= 3\ny <= 3\nbin z",  # not convex
        "min: x^2 + x z\na: x <= 3 z\nbin z",  # a product with the switch
        "min: x^2\na: x + z >= 1\nx <= 3\nbin z",  # no switch
    ):
        assert selection.recognize(parse(text)) is None
    assert selection.recognize(parse("min: x^2 - 3 x + z\na: x <= 3 z\nbin z")) is not None
