import gzip
import itertools
import math
import random
from pathlib import Path

import pytest
from pydantic import ValidationError

import eiyaopt
from eiyaopt import Model, Problem, check_prices, from_pulp, quicksum, read_problem, solve, verify
from eiyaopt.cli import main
from eiyaopt.schema import loads
from eiyaopt.solver import _plain

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.mark.parametrize(
    "name,engine,obj",
    [
        ("cargo.json", "knapsack", 22),
        ("assignment.json", "assignment", 5),
        ("production.lp", "highs portfolio", 1760),
        ("interval.json", "interval", 16),
        ("resource.json", "balance", 1),
    ],
)
def test_examples(name, engine, obj):
    p = read_problem(EXAMPLES / name)
    r = solve(p)
    assert r.engine in engine.split() and (r.status, r.objective) == ("optimal", obj)
    assert verify(p, r.values).valid and r.details["verified"]
    assert solve(p, engine="highs").objective == obj


def test_interval_certificate():
    p = read_problem(EXAMPLES / "interval.json")
    r = solve(p)
    assert check_prices(p, r.details["row_prices"], r.objective)
    assert not check_prices(p, [0] * 3, r.objective)
    assert not check_prices(p, [-1] * 3, r.objective)
    assert not check_prices(p, [], r.objective)


def test_dsl():
    m = Model()
    x, y = m.integer("x"), m.var("y", lb=None, ub=6)
    m.add(x <= 5).add(y == 2).maximize(quicksum([x * 4, 2 + y, 3 - x]) / 2)
    r = m.solve()
    assert r[x] == 5 and r["y"] == 2 and r.objective == 11
    with pytest.raises(ValueError):
        m.add(Model().var("x") <= 3)
    with pytest.raises(ValueError):
        m.integer("x")
    with pytest.raises(TypeError):
        m.add(0 <= x <= 3)


def test_regression_signed_and_independent_rows():
    rng = random.Random(902)
    for _ in range(80):
        m = Model()
        v = [m.binary(f"x{i}") for i in range(7)]
        for group in (v[:3], v[3:-1]):
            e = quicksum(x * rng.randint(-7, 7) for x in group)
            rhs = rng.randint(-5, 8)
            m.add(e >= rhs if rng.randrange(2) else e <= rhs)
        (m.maximize if rng.randrange(2) else m.minimize)(
            7 + quicksum(rng.randint(-7, 7) * x for x in v)
        )
        p = m.problem()
        r = m.solve()
        opt = []
        for bits in itertools.product((0, 1), repeat=len(v)):
            q = verify(p, dict(zip((x.name for x in v), bits)))
            if q.valid:
                opt.append(q.objective)
        assert r.engine == "knapsack"
        if opt:
            assert r.objective == (max(opt) if p.sense == "max" else min(opt)) == r.bound
        else:
            assert r.status == "infeasible"


def test_resource_random_vs_mip():
    rng = random.Random(71)
    for _ in range(32):
        m = Model()
        v = [m.binary(f"x{i}") for i in range(9)]
        residual = []
        for i in range(3):
            residual.append(m.var(f"r{i}"))
            m.add(
                quicksum(rng.randrange(6) * x for x in v) + residual[-1] == rng.randrange(8, 17)
            )
        m.minimize(quicksum(residual) + 4)
        r = m.solve()
        assert r.objective == pytest.approx(m.solve(engine="highs").objective, abs=1e-6)


def test_unsupported_and_fallback():
    p = read_problem(EXAMPLES / "cargo.json")
    with pytest.raises(ValueError):
        solve(p, engine="assignment")
    m = Model()
    x = m.binary("x")
    m.add(x <= 1).add(x <= 1)
    m.maximize(x * 0.25)
    assert m.solve().engine in ("highs", "portfolio")
    m.maximize(x)
    m.add(x <= 2)
    assert m.solve().engine in ("highs", "portfolio")


def test_missing_arc_and_duplicate_assignment():
    m = Model()
    a, b, c, d = [m.binary(k) for k in "abcd"]
    m.add(a + b == 1).add(a + b + c == 1).add(c + d == 1).add(d == 1)
    m.maximize(a + 3 * b + 9 * c + d)
    assert m.solve(engine="assignment").objective == 4
    n = Model()
    x, y, z = [n.binary(k) for k in "xyz"]
    n.add(x + y + z == 1).add(x == 1).add(y == 1).add(z == 1)
    n.maximize(x)
    assert n.solve().status == "infeasible"


def test_tiny_units():
    m = Model()
    x = m.var("x", ub=1e12)
    m.maximize(1e-8 * x)
    assert m.solve().objective == 10000
    m = Model()
    x = m.var("y")
    m.maximize(1e-8 * x)
    assert m.solve().status == "unbounded"
    m = Model()
    x = m.integer("x", ub=1e9)
    m.minimize(x).add(1e-10 * x >= 1e-8)
    for engine in ("auto", "eiya", "highs"):
        assert m.solve(engine=engine)[x] == 100


def test_exact_integral_residual():
    k = 10**11
    m = Model()
    x, y = m.integer("x"), m.integer("y")
    m.add((k + 1) * x - k * y == 0).minimize(0)
    audit = verify(m.problem(), {"x": float(k + 1), "y": float(k + 2)})
    assert not audit.valid and audit.max_violation == 1


def test_conflict_and_limit():
    m = Model()
    x = m.var("x", ub=2)
    m.add(x >= 5, "demand").minimize(x)
    r = m.solve()
    assert r.status == "infeasible" and not r.values
    assert "demand" in r.details["conflict_rows"]
    assert m.solve(time_limit=1e-12).status == "limit"


def test_validator_and_verify():
    p = read_problem(EXAMPLES / "cargo.json")
    for bad in (
        {},
        {"camera": True, "tent": 0, "water": 0},
        {"camera": 0, "tent": 0.5, "water": 1},
        {"camera": 1, "tent": 1, "water": 1},
        {"camera": math.nan, "tent": 0, "water": 1},
    ):
        assert not verify(p, bad).valid
    for bad in (
        {"sense": "MAX"},
        {"extra": 1},
        {"objective": {"missing": 1}},
        {"offset": math.inf},
        {"objective": {"camera": True}},
    ):
        with pytest.raises(ValidationError):
            Problem.model_validate(p.model_dump() | bad)
    with pytest.raises(ValueError):
        loads('{"a":0,"a":1}')
    p.objective["missing"] = 1
    with pytest.raises(ValueError):
        solve(p)


def test_helpful_command_line(tmp_path, capsys):
    model = tmp_path / "plan.eiya"
    model.write_text("max: 2 x\nlimit: x <= 4")
    assert main([]) == 0 and "eiyaopt serve --open" in capsys.readouterr().out
    assert main([str(model)]) == 0 and "8" in capsys.readouterr().out  # a model alone is solved
    for given, answer in (
        (["slove", str(model)], "Did you mean “solve”?"),
        (["sbacth"], "Did you mean “sbatch”?"),
        (["zzz"], "eiyaopt --help"),
        (["solve", "missing.lp"], "There is no file missing.lp"),
        (["missing.eiya"], "There is no file missing.eiya"),
    ):
        assert main(given) == 2
        assert answer in capsys.readouterr().err


def test_import_and_cli(tmp_path):
    p = tmp_path / "example.lp.gz"
    p.write_bytes(gzip.compress((EXAMPLES / "production.lp").read_bytes()))
    assert solve(read_problem(p)).objective == 1760
    out = tmp_path / "solution.json"
    assert main(["solve", str(p), "-o", str(out)]) == 0
    assert main(["check", str(p), str(out)]) == 0
    out.write_text('{"values":{}}')
    assert main(["check", str(p), str(out)]) == 1
    assert main(["solve", str(p), "-o", str(p)]) == 2
    assert main(["convert", str(p)]) == 0


def test_pulp():
    pl = pytest.importorskip("pulp")
    m = pl.LpProblem("test", pl.LpMaximize)
    x = m.add_variable("x", cat="Binary")
    m += 2 * x + 5
    m += x <= 1
    assert solve(from_pulp(m)).objective == 7


def test_values_without_the_noise_of_tolerances():
    m = Model("Two steps")
    start, end = m.var("start"), m.var("end")
    m.add(start >= 160)
    m.add(end - start >= 140)
    m.minimize(end)
    p = m.problem()
    # What a solver returns whose limits may be broken by 1e-7.
    noisy = {"start": 160.0, "end": 299.9999999}
    values, check = _plain(p, noisy, verify(p, noisy))
    assert values["end"] == check.objective == 300 and check.max_violation == 0
    # A small number is not noise.
    m = Model("Tiny")
    x = m.var("x")
    m.add(x <= 5e-7)
    m.maximize(x)
    p = m.problem()
    assert _plain(p, {"x": 5e-7}, verify(p, {"x": 5e-7}))[0] == {"x": 5e-7}


def test_name_in_the_registry_of_mcp():
    """The registry looks for this line in the description on PyPI."""
    readme = Path(__file__).resolve().parents[1] / "README.md"
    lines = readme.read_text(encoding="utf8").splitlines()
    assert "<!-- mcp-name: io.github.Yuma-Ichikawa/eiyaopt -->" in lines


def test_versions_agree():
    root = Path(__file__).resolve().parents[1]
    named = {
        "CITATION.cff": f"version: {eiyaopt.__version__}\n",
        "README.md": f"version = {{{eiyaopt.__version__}}}",
        "compose.yaml": f"eiyaopt:{eiyaopt.__version__}\n",
        "plugins/eiyaopt/.claude-plugin/plugin.json": f'"version": "{eiyaopt.__version__}"',
        "plugins/vscode/package.json": f'"version": "{eiyaopt.__version__}"',
        "docs/integrations.md": f"EiyaOpt@v{eiyaopt.__version__}",
    }
    for file, text in named.items():
        assert text in (root / file).read_text(encoding="utf8"), file
