"""Questions about a plan, compared with exhaustive search."""

import itertools
import json
import random
from datetime import date

import pytest

from eiyaopt import (
    Goal,
    Model,
    advise,
    dump,
    export,
    parse,
    protect,
    quicksum,
    replan,
    solve,
    stress,
    tradeoff,
    verify,
    why_not,
)
from eiyaopt.calendars import ics
from eiyaopt.cli import main
from eiyaopt.insights import closeness, differences, modify, price_of_safety
from eiyaopt.verify import evaluate

PLAN = """# Workshop
max: 45 chair + 70 desk
then min: overtime = 2 chair + desk
wood: 2 chair + 5 desk <= 100
labor: 3 chair + 2 desk <= 90
int chair, desk
"""


def small(seed: int, goals: int = 1):
    """A random model with few plans, so that all of them can be listed."""
    rng = random.Random(seed)
    m = Model("small")
    x = [
        m.binary(f"b{i}") if rng.random() < 0.5 else m.integer(f"n{i}", ub=rng.randint(1, 4))
        for i in range(rng.randint(3, 5))
    ]
    for _ in range(rng.randint(1, 3)):
        weights = [rng.randint(1, 9) for _ in x]
        m.add(quicksum(c * v for c, v in zip(weights, x, strict=True)) <= rng.randint(5, 25))

    def value():
        return quicksum(rng.randint(-4, 9) * v for v in x) + rng.randint(-2, 2)

    (m.maximize if rng.random() < 0.6 else m.minimize)(value())
    for _ in range(goals):
        then = m.then_maximize if rng.random() < 0.5 else m.then_minimize
        then(value(), within=rng.choice([0, 0, 0.1, 0.3]))
    p = m.problem()
    spans = [range(int(v.lb), int(v.ub) + 1) for v in p.variables]
    names = [v.name for v in p.variables]
    plans = [dict(zip(names, map(float, t), strict=True)) for t in itertools.product(*spans)]
    return p, [t for t in plans if verify(p, t).valid]


def worth(goal, plan):
    return goal.offset + sum(c * plan[k] for k, c in goal.objective.items())


@pytest.mark.parametrize("seed", range(40))
def test_goals_in_order(seed):
    p, plans = small(seed, goals=1 + seed % 3)
    r = solve(p, time_limit=10)
    left, goals = plans, [p, *p.goals]
    for goal, after in itertools.pairwise([*goals, None]):
        better = max if goal.sense == "max" else min
        best = better(worth(goal, t) for t in left)
        if after is None:
            break
        room = after.within * abs(best) + 1e-9
        left = [t for t in left if abs(worth(goal, t) - best) <= room]
    assert r.status == "optimal"
    assert worth(goals[-1], r.values) == pytest.approx(best)
    assert any(t == r.values for t in left)
    assert [s["proven"] for s in r.details["goals"]] == [True] * len(goals)


@pytest.mark.parametrize("seed", range(25))
def test_tradeoff_is_the_frontier(seed):
    p, plans = small(seed + 100)
    goal = p.goals[0]
    out = tradeoff(p, points=12)
    a, b = (1 if s == "min" else -1 for s in (p.sense, goal.sense))
    pairs = {(evaluate(p, t), worth(goal, t)) for t in plans}
    front = {
        (x, y)
        for x, y in pairs
        if not any(a * u <= a * x and b * v <= b * y and (u, v) != (x, y) for u, v in pairs)
    }
    found = {(q["value"], q["other"]) for q in out["points"]}
    assert found <= front and out["proven"]
    assert {min(front, key=lambda q: a * q[0]), min(front, key=lambda q: b * q[1])} <= found


@pytest.mark.parametrize("seed", range(25))
def test_replan_changes_as_little_as_possible(seed):
    p, plans = small(seed + 200, goals=0)
    rng = random.Random(seed)
    old = {v.name: float(rng.randint(int(v.lb), int(v.ub) + 1)) for v in p.variables}
    r = replan(p, old, within=0.2)
    best = (max if p.sense == "max" else min)(evaluate(p, t) for t in plans)
    good = [t for t in plans if abs(evaluate(p, t) - best) <= 0.2 * abs(best) + 1e-9]
    fewest = min(sum(t[k] != old[k] for k in t) for t in good)
    assert r.values in good and len(r.details["changes"]) == fewest
    curve = closeness(p, old, points=4)["points"]
    assert curve[0]["value"] == best and "changed" not in " ".join(curve[0]["values"])


def test_replanning_without_limits():
    p = parse("min: x + 2 y\nneed: x + y >= 10")
    r = replan(p, {"x": 4, "y": 6}, within=1)
    assert r.values == pytest.approx({"x": 4, "y": 6}) and not r.details["changes"]
    assert differences(p, {"x": 4}, {"x": 5, "y": 0})[0]["to"] == 5


def test_protection():
    p = parse(PLAN).model_copy(update={"goals": []})
    plain = solve(p)
    assert stress(p, plain.values, spread=0.05)["safe"] < 0.9
    r = protect(p, spread=0.05, sure=1)
    assert r.status == "optimal" and set(r.values) == {"chair", "desk"}
    for wood, labor in itertools.product((-1, 1), repeat=2):  # the corners are the worst cases
        x, y = r.values["chair"], r.values["desk"]
        assert 2 * 1.05 * x + 5 * 1.05 * y <= 100 * 0.95 + 1e-6 or wood < 0
        assert 3 * 1.05 * x + 2 * 1.05 * y <= 90 * 0.95 + 1e-6 or labor < 0
    levels = price_of_safety(p, spread=0.1)
    values = [q["value"] for q in levels]
    assert values == sorted(values, reverse=True) and values[0] == plain.objective
    for q in levels[1:]:
        assert all(1 - k["fails"] >= q["sure"] - 0.03 for k in q["limits"])
    named = stress(p, plain.values, spread={"wood": 0.05})
    assert {q["name"] for q in named["limits"]} == {"wood"} and named["exact"] == 1
    with pytest.raises(ValueError):
        stress(p, plain.values, spread=5)


def test_protection_of_negative_and_free_decisions():
    p = parse("max: x - y\na: 3 x - 2 y <= 12\nb: 2 x + 3 y >= -6\nfree y\ny >= -4\nx <= 9")
    r = protect(p, spread=0.1, sure=1)
    x, y = r.values["x"], r.values["y"]
    assert 3 * x - 2 * y + 0.3 * abs(x) + 0.2 * abs(y) <= 12 - 1.2 + 1e-6
    assert 2 * x + 3 * y - 0.2 * abs(x) - 0.3 * abs(y) >= -6 + 0.6 - 1e-6
    assert stress(p, r.values, spread=0.1)["safe"] == 1


def test_counting_limits_are_exact():
    p = parse("max: a + b\none: a + b <= 1\nsame: a - b >= 0\nbin a, b")
    assert stress(p, {"a": 1, "b": 0}, spread=0.2) == {
        "safe": 1.0, "limits": [], "trials": 2000, "exact": 2,
    }  # fmt: skip


@pytest.mark.parametrize("lang", ["en", "ja"])
def test_why_not(lang):
    p = parse(PLAN).model_copy(update={"goals": []})
    r = solve(p)
    out = why_not(p, r, "desk", 12, lang=lang)
    forced = solve(modify(p, {"lb": {"desk": 12}, "ub": {"desk": 12}}))
    assert out["possible"] and out["objective"] == forced.objective
    assert out["cost"] == r.objective - forced.objective and out["changes"]
    out = why_not(p, r, "desk", 25, lang=lang)
    assert out["possible"] is False and out["conflict"] == ["wood"] and "wood" in out["text"]
    with pytest.raises(ValueError):
        why_not(p, r, "table")


def test_goals_in_text_and_exports():
    p = parse(PLAN)
    assert p.goals == [Goal(name="overtime", sense="min", objective={"chair": 2, "desk": 1})]
    assert parse(dump(p)) == p
    japanese = parse("最大化: x + y\n次に 最小化 許容 5%: 残業 = x\na: x + y <= 4")
    assert japanese.goals[0].within == 0.05 and japanese.goals[0].name == "残業"
    scope = {}
    exec(export(p, "python").split("result =")[0], scope)  # noqa: S102
    assert scope["m"].problem().goals == p.goals
    for form in ("lp", "mps"):
        with pytest.raises(ValueError, match="single goal"):
            export(p, form)
    with pytest.raises(ValueError, match="Line 1"):
        parse("then min: x\nmax: x")


def test_goals_after_a_product():
    m = Model()
    x, y = m.var("x", ub=4), m.var("y", ub=4)
    m.minimize((x - 1) * (x - 1) + (y - 3) * (y - 3) - x * y)
    m.then_maximize(x, within=0.5)
    r = m.solve(time_limit=10)
    first = r.details["goals"][0]
    assert r.status == "optimal" and first["best"] < 0
    assert first["value"] <= 0.5 * first["best"] + 1e-5


def test_start():
    p = parse(PLAN).model_copy(update={"goals": []})
    r = solve(p, start={"chair": 1, "desk": 1})
    assert (r.status, r.objective) == ("optimal", 1760)
    with pytest.raises(ValueError, match="labor"):
        solve(p, start={"chair": 50, "desk": 0})
    with pytest.raises(ValueError, match="desk"):
        solve(p, start={"chair": 0})


def test_start_is_kept_when_time_is_short():
    rng = random.Random(3)
    m = Model()
    x = [m.binary(f"x{i}") for i in range(60)]
    for _ in range(30):
        m.add(quicksum(rng.randint(10, 99) * v for v in x) == 1500, None)
    m.minimize(quicksum(x))
    p = m.problem()
    plan = {v.name: float(rng.random() < 0.5) for v in p.variables}
    rows = [
        r.model_copy(update={"rhs": sum(c * plan[k] for k, c in r.terms.items())})
        for r in p.constraints
    ]
    p = p.model_copy(update={"constraints": rows})
    r = solve(p, start=plan, time_limit=0.3)
    assert r.status in ("optimal", "feasible") and verify(p, r.values).valid


def test_command_line(tmp_path, capsys):
    model, old = tmp_path / "plan.eiya", tmp_path / "old.json"
    model.write_text(PLAN, encoding="utf8")
    assert main(["solve", str(model), "-o", str(old)]) == 0
    assert "overtime" in capsys.readouterr().out

    def ask(*argv):
        assert main([argv[0], str(model), *argv[1:], "--json"]) == 0
        return json.loads(capsys.readouterr().out)

    assert ask("tradeoff", "--points", "5")["second"]["name"] == "overtime"
    assert ask("tradeoff", "--goal", "wood")["points"][0]["value"] == 1760
    assert ask("replan", "--from", str(old))["details"]["changes"] == []
    assert ask("safety")[0]["value"] == 1760
    assert ask("why", "desk", "12")["possible"]
    for argv in (["tradeoff"], ["replan", "--from", str(old)], ["safety"], ["why", "desk"]):
        assert main([argv[0], str(model), *argv[1:]]) == 0
        assert capsys.readouterr().out.strip()
    page = tmp_path / "plan.html"
    assert main(["watch", str(model), "--once", "-o", str(page)]) == 0
    assert "Workshop" in page.read_text(encoding="utf8")


def test_advice():
    p = parse(
        "max: 3 a + 2 b + c\nidle: a <= 10\nunits: 1000000000 a + 0.5 b <= 4\nnever: a >= 20\n"
        "c <= 3\na <= 9\nint d"
    )
    found = {(q["kind"], q["name"]) for q in advise(p, most=20)}
    assert found == {
        ("impossible", "never"), ("idle", "idle"), ("units", "units"), ("unused", "d"),
    }  # fmt: skip
    assert advise(p)[0]["kind"] == "impossible"
    assert [q["name"] for q in advise(parse("max: x + y\na: x - y <= 5\nb: y >= 1"))] == ["y"]
    for text in (PLAN, "min: 3 x + 2 y\na: x + y >= 4", "min: x\na: x + y = 3\ny <= 2"):
        assert advise(parse(text)) == []
    assert "単位" in next(q["text"] for q in advise(p, "ja", most=20) if q["kind"] == "units")


def test_calendar(tmp_path):
    p = parse(
        "max: s[Anna,Mon] + 2 s[Ben,1/6]\na: s[Anna,Mon] + s[Ben,1/6] <= 3\nint s[Ben,1/6]"
        "\nbin s[Anna,Mon]"
    )
    r = solve(p)
    text = ics(p, r.values, date(2027, 1, 4))
    assert "DTSTART;VALUE=DATE:20270106" in text and "SUMMARY:Ben × 3" in text
    long = ics(p.model_copy(update={"name": "計画" * 60}), r.values, date(2027, 1, 4))
    assert all(len(line.encode()) <= 75 for line in long.split("\r\n"))
    with pytest.raises(ValueError, match="days"):
        ics(parse(PLAN), {"chair": 1, "desk": 1})
    model = tmp_path / "week.eiya"
    week = "max: 青木_月 + 青木_火\na: 青木_月 + 青木_火 <= 1\nbin 青木_月, 青木_火"
    model.write_text(week, encoding="utf8")
    assert main(["solve", str(model), "-o", str(tmp_path / "week.ics")]) == 0
    assert "SUMMARY:青木" in (tmp_path / "week.ics").read_text(encoding="utf8")


def test_notebook():
    pytest.importorskip("IPython")
    from IPython.testing.globalipapp import start_ipython
    from IPython.utils.capture import capture_output

    shell = start_ipython()
    shell.display_formatter.active_types = ["text/plain", "text/html"]
    shell.run_line_magic("load_ext", "eiyaopt")
    with capture_output() as shown:
        shell.run_cell_magic("eiya", "plan --time-limit 5", PLAN)
    assert shell.user_ns["plan"].status == "optimal"
    assert "srcdoc" in shown.outputs[0].data["text/html"]
