import random

import pytest

from eiyaopt import Model, dump, export, parse, quicksum, read_problem, solve
from eiyaopt.templates import catalog


def test_grammar():
    p = parse(
        """
# 週次生産
最大化: 45 椅子 + 70 机 − 5（x[1,2] ＋ 1）
木材: 2 椅子 + 5 机
      ≤ 100 ; 作業: 3椅子+2*机 <= 90
0 <= 椅子 <= 40
幅: -3 <= 椅子 - 机 <= 8
`max` >= -2
整数: 椅子、机
free w
"""
    )
    assert (p.name, p.sense, p.offset) == ("週次生産", "max", -5)
    assert p.objective == {"椅子": 45, "机": 70, "x[1,2]": -5}
    rows = {r.name: (r.terms, r.op, r.rhs) for r in p.constraints}
    assert rows["木材"] == ({"椅子": 2, "机": 5}, "<=", 100)
    assert rows["幅#1"] == ({"椅子": 1, "机": -1}, ">=", -3)
    assert rows["幅#2"] == ({"椅子": 1, "机": -1}, "<=", 8)
    bounds = {v.name: (v.kind, v.lb, v.ub) for v in p.variables}
    assert bounds["椅子"] == ("integer", 0, 40) and bounds["max"] == ("continuous", -2, None)
    assert bounds["w"] == ("continuous", None, None)


@pytest.mark.parametrize(
    "text,message",
    [
        ("x + y <= 3", "objective"),
        ("max: x +", "Line 1"),
        ("max: x\n\nc: x + y", "Line 3"),
        ("max: x\nmin: x", "two objectives"),
        ("max: x / (y - y)", "divide"),
        ("max: x ? 3", "cannot read"),
        ("max: (x + 1", "parenthesis"),
        ("max: x\nc: x + y <= 1\nc: y <= 2", "duplicate"),
        ("max: x\nint 3", "variable name"),
        ("", "objective"),
    ],
)
def test_errors_name_the_problem(text, message):
    with pytest.raises(ValueError, match=message):
        parse(text)


def odd_model(seed):
    rng = random.Random(seed)
    m = Model("奇妙な 名前: #1")
    names = ["a", "int", "max", "2 kg", "x-y", "棚・上", "f(1)", "e5", "inf", "x[1,2]"]
    xs = []
    for i, k in enumerate(names):
        kind = ("continuous", "integer", "binary")[i % 3]
        lb = rng.choice([None, 0, -3.5, 2]) if kind != "binary" else 0
        ub = rng.choice([None, 4, 7.25]) if kind != "binary" else 1
        xs.append(m.var(k, kind, lb=lb, ub=ub))
    for i in range(6):
        e = quicksum(rng.choice([0, 1, -1, 2.5, 1e-3]) * x for x in xs) + 0.5 * xs[i]
        m.add([e <= 9.5, e >= -20, e == 3][i % 3], f"行 {i}" if i % 2 else f"r{i}")
    m.maximize(quicksum(rng.choice([1, -2, 0.25]) * x for x in xs) - 4)
    return m


def test_text_round_trip():
    for seed in range(20):
        p = odd_model(seed).problem()
        assert parse(dump(p)).model_dump() == p.model_dump() or _same(parse(dump(p)), p)
    p = parse("min: x^2 - 2 x*y + 3 y^2 - 4\nc: x + y >= 1")
    assert _same(parse(dump(p)), p)


def _same(a, b):
    def canonical(p):
        return (
            p.name, p.sense, p.offset, {k: v for k, v in p.objective.items() if v},
            {(q.a, q.b): q.c for q in p.quadratic},
            {v.name: (v.kind, v.lb, v.ub) for v in p.variables},
            {r.name: ({k: v for k, v in r.terms.items() if v}, r.op, r.rhs) for r in p.constraints},
        )  # fmt: skip

    return canonical(a) == canonical(b)


def test_exports_solve_to_the_same_value(tmp_path):
    for seed in range(8):
        p = odd_model(seed).problem()
        expected = solve(p, engine="highs")
        for form in ("lp", "mps", "json"):
            path = tmp_path / f"m.{form}"
            path.write_text(export(p, form), encoding="utf8")
            q = read_problem(path)
            assert len(q.variables) == len(p.variables)
            r = solve(q, engine="highs")
            assert r.status == expected.status
            if expected.objective is not None:
                assert r.objective == pytest.approx(expected.objective, abs=1e-6)
        scope = {}
        exec(export(p, "python"), scope)  # noqa: S102 - generated from the model above
        assert scope["result"].status == expected.status
        if expected.objective is not None:
            assert scope["result"].objective == pytest.approx(expected.objective, abs=1e-6)
    with pytest.raises(ValueError, match="MPS"):
        export(parse("min: x^2"), "mps")


def test_python_export_cannot_inject_code():
    hostile = "x'] = __import__('os').system('false') #"
    m = Model(hostile)
    m.maximize(m.var(hostile, ub=1))
    scope = {}
    exec(export(m.problem(), "python"), scope)  # noqa: S102
    assert scope["result"].values == {hostile: 1}


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_templates_have_known_optima(lang):
    optima = {"production": 4610, "budget": 125, "assignment": 12}
    optima |= {"transport": 1010, "facility": 1830}
    found = {t["id"]: solve(t["model"]) for t in catalog(lang)}
    assert all(r.status == "optimal" and r.details["verified"] for r in found.values())
    for t in catalog(lang):
        single = solve(
            t["model"], engine="spatial" if t["id"] == "pricing" else "highs"
        ).objective
        assert found[t["id"]].objective == pytest.approx(single, abs=1e-6)
    for key, value in optima.items():
        assert found[key].objective == pytest.approx(value), key


@pytest.mark.parametrize("package", ["highspy", "pyscipopt"])
def test_other_solvers_read_our_quadratic_files(package, tmp_path):
    """SCIP accepts `x ^2` only, as in the CPLEX format, and not `x ^ 2`."""
    solver = pytest.importorskip(package)
    p = parse("min: 2 x^2 + 3 x*y + 4 y^2 - 10 x - 12 y\nc: x + y <= 3")
    path = tmp_path / "model.lp"
    path.write_text(export(p, "lp"), encoding="utf8")
    if package == "highspy":
        m = solver.Highs()
        m.setOptionValue("output_flag", False)
        m.readModel(str(path))
        m.run()
        value = m.getInfo().objective_function_value
    else:
        m = solver.Model()
        m.hideOutput()
        m.readProblem(str(path))
        m.optimize()
        value = m.getObjVal()
    assert value == pytest.approx(solve(p).objective, abs=1e-5)
