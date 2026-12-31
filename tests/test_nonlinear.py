"""Nonlinear functions: known optima, comparisons with sampling, forms and limits."""

import math
import random
from itertools import pairwise

import pytest

import eiyaopt
from eiyaopt import (
    Model,
    absolute,
    cos,
    dump,
    exp,
    insights,
    log,
    maximum,
    minimum,
    parse,
    quicksum,
    sin,
    solve,
    sqrt,
    tanh,
)
from eiyaopt.definitions import complete
from eiyaopt.engines.rewrite import blocks, functions, squares
from eiyaopt.engines.rewrite.nested import simplify
from eiyaopt.engines.solvers import spatial
from eiyaopt.export import export
from eiyaopt.landscape import survey
from eiyaopt.schema import Definition, Problem, Variable
from eiyaopt.verify import evaluate, verify

pytestmark = pytest.mark.skipif(not spatial.available(), reason="needs the native kernels")


def box(n, low, high):
    m = Model()
    return m, [m.var(f"x{i}", lb=low, ub=high) for i in range(n)]


def rosenbrock(n):
    m, x = box(n, -5, 5)
    return m.minimize(quicksum(100 * (b - a**2) ** 2 + (1 - a) ** 2 for a, b in pairwise(x)))


def rastrigin(n):
    m, x = box(n, -5.12, 5.12)
    return m.minimize(quicksum(10 + v * v - 10 * cos(2 * math.pi * v) for v in x))


def ackley(n):
    m, x = box(n, -32, 30)
    waves = quicksum(cos(2 * math.pi * v) for v in x) / n
    return m.minimize(
        20 + math.e - 20 * exp(-0.2 * sqrt(quicksum(v * v for v in x) / n)) - exp(waves)
    )


def griewank(n):
    m, x = box(n, -100, 90)
    waves = 1.0
    for i, v in enumerate(x):
        waves = cos(v / math.sqrt(i + 1)) * waves
    return m.minimize(quicksum(v * v for v in x) / 4000 - waves + 1)


def styblinski(n):
    m, x = box(n, -5, 5)
    return m.minimize(quicksum(v**4 - 16 * v**2 + 5 * v for v in x) / 2)


def goldstein():
    m, (x, y) = box(2, -2, 2)
    one = 1 + (x + y + 1) ** 2 * (19 - 14 * x + 3 * x * x - 14 * y + 6 * x * y + 3 * y * y)
    two = 18 - 32 * x + 12 * x * x + 48 * y - 36 * x * y + 27 * y * y
    return m.minimize(one * (30 + (2 * x - 3 * y) ** 2 * two))


def camel():
    m, (x, y) = box(2, -3, 3)
    return m.minimize((4 - 2.1 * x**2 + x**4 / 3) * x**2 + x * y + (4 * y**2 - 4) * y**2)


@pytest.mark.parametrize(
    "model, best",
    [
        (rosenbrock(2), 0),
        (rosenbrock(60), 0),
        (rastrigin(10), 0),
        (ackley(4), 0),
        (griewank(4), 0),
        (styblinski(30), -39.16616570377142 * 30),
        (goldstein(), 3),
        (camel(), -1.0316284534898774),
    ],
    ids=str,
)
def test_global_minimum_is_proven(model, best):
    r = model.solve(time_limit=20)
    assert r.status == "optimal"
    assert r.objective == pytest.approx(best, abs=2e-6 * max(1, abs(best)))


@pytest.mark.parametrize(
    "text, best",
    [
        ("max: x + y\nx^2 + y^2 <= 1\nfree x, y", math.sqrt(2)),
        ("max: x*y*z\nx + 2 y + 2 z <= 72", 3456),
        ("min: x/y + y/x\n1 <= x <= 4\n1 <= y <= 5", 2),
        ("max: sin(x)/x\n1 <= x <= 20", math.sin(1)),
        ("min: exp(x) + exp(-x) + y^2 - 2 y\nfree x, y", 1),
        ("min: log(exp(x) + exp(y) + exp(-x-y))\nfree x, y", math.log(3)),
        ("max: -(x log(x) + y log(y) + z log(z))\nx + y + z = 1", math.log(3)),
        ("min: x^x\nx >= 0.01", math.exp(-1 / math.e)),
        ("min: 2^x + 2^(-x)\nfree x", 2),
        ("min: sqrt((x-3)^2 + (y+2)^2) + abs(x)\nfree x, y", 3),
        ("min: max(3 x + 2, 10 - x, 2 y)\nx + y >= 4", 8),
        ("max: min(x, 6 - x) + tanh(0)", 3),
        ("max: x*y - x^2/4\nx + y <= 10", 20),
        ("min: x*y\n-1 <= x <= 1\n-1 <= y <= 1", -1),
        ("min: (x-1.3)^2 + (y-2.2)^2 + z*x\nint x, y\nx + z >= 3", 1.73),
        ("max: sqrt(a) + 2 sqrt(b) + 3 sqrt(c)\n2a + 3b + c <= 20\nint a, b, c", 3 + 3 * 15**0.5),
        ("max: b*x - x^2\nbin b", 0.25),
        ("max: abs(x-3) + y\nx + y <= 10\nx <= 9", 13),
        ("min: x\nx >= y^2 + 1\ny >= 2", 5),
        ("min: (x - y)^2 + 0.1 x\nx >= 1\ny >= 1", 0.1),
    ],
)
def test_small_models(text, best):
    p = parse(text)
    r = solve(p, time_limit=10)
    assert r.status == "optimal", r.message
    assert r.objective == pytest.approx(best, abs=2e-6 * max(1, abs(best)))
    assert set(r.values) == {v.name for v in p.decisions}
    assert verify(p, r.values).valid


def test_quotient_models_need_exact_domains():
    assert solve(parse("min: x\nx^2 + y^2 <= 1\nx*y >= 0.6")).status == "infeasible"
    assert solve(parse("min: exp(x)\nexp(x) <= -1")).status == "infeasible"
    assert solve(parse("min: log(x)\nx <= -1\nfree x")).status == "infeasible"
    assert solve(parse("min: x^3\nfree x")).status == "unbounded"


def _tree(r, n, depth):
    if depth == 0:
        return ("v", r.randrange(n))
    kind = r.choice(["add", "times", "square", "exp", "log", "root", "sin", "abs", "max", "over"])
    return (kind, _tree(r, n, depth - 1), _tree(r, n, depth - 1))


def _value(t, x, f):
    if t[0] == "v":
        return x[t[1]]
    a, b = _value(t[1], x, f), _value(t[2], x, f)
    return {
        "add": lambda: a - 0.5 * b, "times": lambda: a * b, "square": lambda: a * a,
        "exp": lambda: f.exp(a / 3), "log": lambda: f.log(a * a + 0.5),
        "root": lambda: f.sqrt(a * a + 0.1), "sin": lambda: f.sin(a), "abs": lambda: abs(a),
        "max": lambda: f.maximum(a, b), "over": lambda: a / (b * b + 1),
    }[t[0]]()  # fmt: skip


@pytest.mark.parametrize("seed", range(60))
def test_no_sample_beats_a_proven_optimum(seed):
    r = random.Random(seed)
    n = r.randint(1, 3)
    whole = [r.random() < 0.3 for _ in range(n)]
    m = Model()
    x = [
        m.var(f"x{i}", "integer" if w else "continuous", lb=-3, ub=4) for i, w in enumerate(whole)
    ]
    goal, limit = _tree(r, n, 3), _tree(r, n, 2)

    def point():
        return [r.randint(-3, 4) if w else r.uniform(-3, 4) for w in whole]

    def loss(v):
        return _value(goal, v, eiyaopt.functions) + 0.1 * v[0]

    def used(v):
        return _value(limit, v, eiyaopt.functions) + 0.2 * v[-1]

    most = sorted(used(point()) for _ in range(20))[8]
    m.add(used(x) <= most, "limit").minimize(loss(x))
    p = m.problem()
    result = solve(p, time_limit=10)
    assert result.status == "optimal", result.message
    samples = [v for v in (point() for _ in range(400)) if used(v) <= most]
    slack = 1e-5 * max(1, abs(result.objective))
    assert all(loss(v) >= result.objective - slack for v in samples)
    # The text describes the same functions.
    q = parse(dump(p))
    for v in samples[:5]:
        values = {f"x{i}": c for i, c in enumerate(v)}
        assert evaluate(q, values) == pytest.approx(evaluate(p, values), rel=1e-9, abs=1e-9)
        assert verify(q, values).valid


def test_linear_forms_are_exact():
    m = Model()
    x, y = m.var("x", lb=-3, ub=5), m.var("y", lb=-2, ub=2)
    b, c = m.binary("b"), m.binary("c")
    m.add(maximum(x, y, 1) <= 4).add(absolute(x) >= 1).add(b * x + c * (y + 1) <= 3)
    m.maximize(2 * b * x + absolute(x - y) - exp(b) + minimum(x, 2 * y) + (b * (3 - y)))
    p = m.problem()
    q = functions.linearize(p)
    assert q is not None and not q.definitions
    fast, proof = solve(p), solve(p, engine="spatial")
    assert fast.engine != "spatial" and proof.engine == "spatial"
    assert fast.objective == pytest.approx(proof.objective, abs=1e-5)
    assert functions.linearize(parse("min: exp(x)")) is None


def test_a_maximum_that_should_be_large_needs_a_switch():
    m = Model()
    x = m.var("x", lb=-4, ub=4)
    top = maximum(absolute(x), x + 2)
    r = m.add(x <= -1.5).maximize(0.1 * x + top * top).solve()
    assert r.status == "optimal" and r.objective == pytest.approx(15.6)


def test_least_maximum_is_a_linear_program():
    p = parse("min: max(3 x + y, 10 - x, 2 y) + abs(x - 1)\nx + y >= 4")
    q = functions.linearize(p)
    assert all(v.kind == "continuous" for v in q.variables)
    assert solve(p).objective == pytest.approx(solve(p, engine="spatial").objective, abs=1e-5)


def test_quadratic_forms_become_squares():
    quadratic = {("x", "x"): 1.0, ("x", "y"): -2.0, ("y", "y"): 1.0, ("u", "v"): 1.0}
    found, products, linear, constant = squares.complete(quadratic, {"x": -2.0, "y": 1.0})
    assert products == {("u", "v"): 1.0}
    r = random.Random(1)
    for _ in range(20):
        at = {k: r.uniform(-3, 3) for k in "xyuv"}
        total = constant + sum(c * at[k] for k, c in linear.items()) + at["u"] * at["v"]
        total += sum(d * (sum(a * at[k] for k, a in f.items()) + s) ** 2 for d, f, s in found)
        x, y = at["x"], at["y"]
        assert total == pytest.approx((x - y) ** 2 - 2 * x + y + at["u"] * at["v"])


def test_nested_functions_become_simpler():
    p = parse(
        "min: x log(x / (x + y)) + y log(y / (x + y)) + sqrt(x^2 + 1)^2 - x^2 + abs(x - y)^2"
        "\nx + y >= 1\nx <= 4\ny <= 4"
    )
    q = simplify(p)
    assert {d.function for d in q.definitions} == {"power", "product", "log"}
    assert all(len(d.by) == 1 for d in q.definitions if d.function == "product")
    for x, y in ((0.5, 0.7), (3, 1)):
        at = {"x": x, "y": y}
        assert evaluate(q, at) == pytest.approx(evaluate(p, at))
    r = solve(p)
    assert r.status == "optimal"
    assert solve(parse("max: x^2 - sqrt(x^2 + 0.1)^2\n-5 <= x <= 5")).objective == pytest.approx(
        -0.1
    )


def test_independent_functions_are_solved_apart():
    p = styblinski(40).problem()
    assert len(blocks.split(p)) == 40
    r = solve(p)
    assert r.engine == "decomposition" and r.status == "optimal"


def test_definitions_are_checked():
    x, y, z = Variable(name="x"), Variable(name="y", lb=None), Variable(name="z", lb=None)
    root = Definition(variable="y", function="power", terms={"x": 1.0}, exponent=0.5)
    late = Definition(variable="z", function="exp", terms={"y": 1.0})

    def build(definitions, variables=(x, y, z)):
        return Problem(sense="min", variables=list(variables), definitions=list(definitions))

    p = build([root, late])
    assert complete(p, {"x": 4}) == {"x": 4, "y": 2, "z": math.exp(2)}
    assert [v.name for v in p.decisions] == ["x"]
    assert not verify(p, {"x": -1}).valid
    with pytest.raises(ValueError, match="defined before"):
        build([late, root])
    with pytest.raises(ValueError, match="two definitions"):
        build([root, root])
    with pytest.raises(ValueError, match="continuous"):
        build([root], [x, Variable(name="y", kind="integer")])
    with pytest.raises(ValueError, match="exponent"):
        Definition(variable="y", function="exp", terms={"x": 1.0}, exponent=2)
    with pytest.raises(ValueError, match="one argument"):
        Definition(variable="y", function="exp", terms={"x": 1.0}, by={"x": 1.0})


def test_landscape_agrees_with_the_model():
    p = parse("min: exp(x) * y + max(x, y)^2 - log(y)\nx + y <= 3\n-1 <= x <= 2\n1 <= y <= 4")
    values = solve(p).values
    out = survey(p, values, steps=9)
    for i, y in enumerate(out["y"]):
        for j, x in enumerate(out["x"]):
            at = {"x": x, "y": y}
            assert out["height"][i][j] == pytest.approx(evaluate(p, at))
            assert out["allowed"][i][j] == verify(p, at).valid
    with pytest.raises(ValueError, match="two decisions"):
        survey(parse("min: x^2"), {"x": 0})


@pytest.mark.parametrize("form", ["json", "python", "text"])
def test_exports_keep_functions(form):
    p = parse(
        "max: sqrt(x) + 2 min(x, 5 - x) - x*y^2 / 9 + abs(x - 2)\n"
        "c: exp(x / 3) + 1 / (y + 1) <= 4\nx <= 4\ny <= 3\nint y"
    )
    written = export(p, form)
    if form == "python":
        space = {}
        exec(written.split("result = ")[0], space)  # noqa: S102
        q = space["m"].problem()
    else:
        q = parse(written) if form == "text" else Problem.model_validate_json(written)
    for x, y in ((1, 0), (2.5, 2), (4, 3)):
        at = {"x": x, "y": y}
        assert evaluate(q, at) == pytest.approx(evaluate(p, at))
        assert verify(q, at).valid == verify(p, at).valid


def test_formats_without_functions():
    p = parse("min: abs(x - 3) + y\nc: x + y >= 1")
    assert "Minimize" in export(p, "lp") and "ROWS" in export(p, "mps")
    with pytest.raises(ValueError, match="nonlinear"):
        export(parse("min: exp(x)"), "lp")


def test_explanations_and_scenarios_know_functions():
    p = parse("max: 9 log(x + 1) + y\ntotal: x + y <= 10\nroom: x^2 + y^2 <= 60")
    r = solve(p)
    story = insights.explain(p, r)
    assert "No better plan" in story["headline"]
    rows = {q["name"]: q for q in insights.rows(p, r.values)}
    assert rows["room"]["activity"] == pytest.approx(r["x"] ** 2 + r["y"] ** 2)
    wide = insights.sweep(p, "rhs", "total", 5, 10, steps=2)
    assert wide[0]["objective"] < wide[1]["objective"]
    others = insights.alternatives(p, r, count=1, within=0.2, time_limit=5)
    assert others and others[0]["objective"] < r.objective
    fixed = insights.relax(parse("min: x\na: exp(x) <= 2\nb: x >= 1"))
    assert fixed["possible"] and fixed["changes"]


def test_functions_of_numbers_are_numbers():
    assert exp(0) == 1 and log(1) == 0 and sqrt(9) == 3 and maximum(1, 3, 2) == 3
    assert sin(0) == 0 and cos(0) == 1 and tanh(0) == 0 and absolute(-2) == 2
    with pytest.raises(ValueError, match="different models"):
        Model().var("y") ** Model().var("z")
