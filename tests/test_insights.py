import subprocess
import sys
from pathlib import Path

import pytest

from eiyaopt import compare, explain, parse, relax, solve, sweep
from eiyaopt.insights import modify

ROOT = Path(__file__).resolve().parents[1]
PLAN = "max: 45 a + 70 b\nwood: 2 a + 5 b <= 100\nlabor: 3 a + 2 b <= 90\nspare: a + b <= 900"


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_explanations(lang):
    p = parse(PLAN)
    r = solve(p)
    story = explain(p, r, lang)
    kinds = [q["kind"] for q in story["points"]]
    assert {"drivers", "price", "spare"} <= set(kinds)
    assert any("wood" in q["text"] for q in story["points"])
    for text, status, kind in (
        ("min: x\na: x >= 5\nb: x <= 3", "infeasible", "conflict"),
        ("max: x + y\na: x - y <= 5", "unbounded", "open"),
    ):
        p = parse(text)
        r = solve(p)
        assert r.status == status
        assert kind in [q["kind"] for q in explain(p, r, lang)["points"]]


def test_shadow_price_predicts_the_change():
    p = parse(PLAN)
    r = solve(p)
    for name in ("wood", "labor"):
        limit = next(c.rhs for c in p.constraints if c.name == name)
        moved = solve(modify(p, {"rhs": {name: limit + 1}})).objective
        assert moved - r.objective == pytest.approx(r.details["shadow_prices"][name], abs=1e-6)
    tiny = parse("max: x\nc: 0.0001 x <= 0.0005")  # row scaling must not leak into prices
    assert solve(tiny).details["shadow_prices"]["c"] == pytest.approx(1e4)


def test_relax():
    p = parse("min: x\na: x >= 100\nb: x <= 40\nc: x = 50")
    out = relax(p)
    assert out["possible"] and out["changes"]
    fixed = modify(p, {"rhs": {c["constraint"]: c["to"] for c in out["changes"]}})
    assert solve(fixed).status == "optimal"
    assert relax(parse("min: x\na: x >= 1"))["changes"] == []


def test_scenarios():
    p = parse(PLAN)
    base, more = compare(p, [{"name": "base"}, {"name": "more", "rhs": {"wood": 120}}])
    assert more["objective"] > base["objective"]
    assert [q["at"] for q in sweep(p, "rhs", "wood", 0, 10, 3)] == [0, 5, 10]
    for change in ({"rhs": {"none": 1}}, {"objective": {"none": 1}}, {"cost": {}}):
        with pytest.raises(ValueError):
            modify(p, change)
    assert modify(p, {"ub": {"a": 5}, "objective": {"b": 1}}).variables[0].ub == 5


def test_design_system():
    out = subprocess.run(
        [sys.executable, ROOT / "scripts/check_design.py"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.returncode == 0, out.stdout
