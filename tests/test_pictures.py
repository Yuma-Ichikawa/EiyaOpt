"""Plans as pictures: what is recognized, what is left alone, and that names stay harmless."""

import math
import random
import re

import numpy as np
import pytest

from eiyaopt import Model, quicksum, solve
from eiyaopt.insights import picture
from eiyaopt.insights.pictures import drawing, layout, names, words
from eiyaopt.report import page
from eiyaopt.schema import Problem
from eiyaopt.templates import catalog


def example(ident, lang="en"):
    t = next(t for t in catalog(lang, large=True) if t["id"] == ident)
    p = Problem.model_validate(t["model"])
    r = solve(p, time_limit=20)
    assert r.status == "optimal"
    return p, r, picture(p, r.values)


@pytest.mark.parametrize("lang", ["en", "ja"])
def test_deliveries(lang):
    _p, r, q = example("routes", lang)
    assert (q["kind"], q["what"]) == ("map", "routes")
    assert q["places"][0]["role"] == "depot"
    assert q["places"][0]["name"] == ("倉庫" if lang == "ja" else "Depot")
    stops = [i for way in q["ways"] for i in way["places"][1:-1]]
    assert sorted(stops) == list(range(1, 13))
    assert sum(way["cost"] for way in q["ways"]) == r.objective
    crates = [
        max(dict(q["places"][i]["notes"]).popitem()[1] for i in w["places"][1:-1])
        for w in q["ways"]
    ]
    assert all(c > 0 for c in crates)
    lines = words.describe(q)
    assert len(lines) == len(q["ways"]) and all(
        line.startswith(q["places"][0]["name"]) for line in lines
    )


def test_schedule():
    _p, r, q = example("schedule")
    assert q["kind"] == "timeline" and q["by"] == "machine" and q["end"] == r.objective == 300
    assert {row["name"] for row in q["rows"]} == {"Cutting", "Welding", "Painting"}
    for row in q["rows"]:
        assert len(row["bars"]) == 5
        for a, b in zip(row["bars"], row["bars"][1:], strict=False):
            assert a["end"] <= b["start"] + 1e-6
    assert words.describe(q)[0].count("–") == 5


def test_boxes():
    _p, r, q = example("packing")
    assert q["kind"] == "boxes" and len(q["boxes"]) == r.objective and q["unused"] == 1
    assert sum(len(b["items"]) for b in q["boxes"]) == 12
    assert all(sum(x["size"] for x in b["items"]) <= b["room"] == 250 for b in q["boxes"])


def test_flows():
    _p, r, q = example("transport")
    assert q["kind"] == "flows"
    assert sum(x["value"] for x in q["lines"]) == pytest.approx(sum(r.values.values()))
    used = {s["name"]: s["used"] for s in q["sources"]}
    assert used == pytest.approx({"East": 110, "West": 100})


@pytest.mark.parametrize(
    "ident", ["production", "budget", "assignment", "shifts", "blend", "portfolio", "pricing"]
)
def test_lists_and_grids_say_more(ident):
    assert example(ident)[2] is None


def test_round_trip():
    cities = ["Oslo", "Rome", "Paris", "Berlin", "Madrid", "Vienna"]
    rng = random.Random(4)
    at = [(rng.random(), rng.random()) for _ in cities]
    m, n = Model("trip"), len(cities)
    x = {
        (i, j): m.binary(f"go[{cities[i]},{cities[j]}]")
        for i in range(n)
        for j in range(n)
        if i != j
    }
    u = [None, *(m.var(f"u{i}", lb=1, ub=n - 1) for i in range(1, n))]
    for i in range(n):
        m.add(quicksum(x[i, j] for j in range(n) if j != i) == 1)
        m.add(quicksum(x[j, i] for j in range(n) if j != i) == 1)
    for (i, j), use in x.items():
        if i and j:
            m.add(u[i] - u[j] + n * use <= n - 1)
    far = {k: round(100 * math.dist(at[k[0]], at[k[1]])) for k in x}
    p = m.minimize(quicksum(far[k] * v for k, v in x.items())).problem()
    r = solve(p, time_limit=20)
    q = picture(p, r.values)
    assert q["what"] == "trip" and {c["name"] for c in q["places"]} == set(cities)
    way = q["ways"][0]["places"]
    assert way[0] == way[-1] and sorted(way[:-1]) == list(range(n))
    assert q["ways"][0]["cost"] == r.objective


def test_time_slots():
    m, length = Model("project"), {"dig": 3, "build": 5, "paint": 2}
    x = {(k, t): m.binary(f"x[{k},{t}]") for k in length for t in range(12)}
    end = m.var("end")
    for k, d in length.items():
        m.add(quicksum(x[k, t] for t in range(12)) == 1)
        m.add(quicksum((t + d) * x[k, t] for t in range(12)) <= end)
    for a, b in (("dig", "build"), ("build", "paint")):
        m.add(quicksum((t + length[a]) * x[a, t] for t in range(12)) <= quicksum(t * x[b, t] for t in range(12)))  # fmt: skip
    p = m.minimize(end).problem()
    r = solve(p, time_limit=10)
    q = picture(p, r.values)
    assert q["kind"] == "timeline" and q["by"] == "task" and q["end"] == r.objective == 10
    spans = {row["name"]: (row["bars"][0]["start"], row["bars"][0]["end"]) for row in q["rows"]}
    assert spans == {"dig": (0, 3), "build": (3, 8), "paint": (8, 10)}


def test_network():
    m = Model("pipes")
    supply = {"Lake": 10, "Hill": 0, "Mill": 0, "Town": -7, "Farm": -3}
    pipes = [
        ("Lake", "Hill", 1),
        ("Lake", "Mill", 2),
        ("Hill", "Town", 3),
        ("Mill", "Town", 1),
        ("Mill", "Farm", 1),
    ]
    f = {(a, b): m.var(f"f[{a},{b}]", ub=8) for a, b, _ in pipes}
    for k, s in supply.items():
        m.add(quicksum(v for e, v in f.items() if e[0] == k) - quicksum(v for e, v in f.items() if e[1] == k) == s, k)  # fmt: skip
    p = m.minimize(quicksum(c * f[a, b] for a, b, c in pipes)).problem()
    r = solve(p)
    q = picture(p, r.values)
    assert q["what"] == "network" and [c["name"] for c in q["places"]] == list(supply)
    assert {line["name"]: line["value"] for line in q["lines"]} == pytest.approx(r.values)
    assert "Mill → Farm: 3" in words.describe(q)


def test_sites_on_a_map():
    rng = random.Random(1)
    at = [(rng.random() * 100, rng.random() * 100) for _ in range(50)]
    m = Model("sites")
    y = [m.binary(f"open[{j}]") for j in range(50)]
    x = [[m.binary(f"x[{i},{j}]") for j in range(50)] for i in range(50)]
    for i in range(50):
        m.add(quicksum(x[i]) == 1)
        for j in range(50):
            m.add(x[i][j] <= y[j])
    m.add(quicksum(y) == 4)
    p = m.minimize(quicksum(round(math.dist(at[i], at[j])) * x[i][j] for i in range(50) for j in range(50))).problem()  # fmt: skip
    r = solve(p, time_limit=20)
    q = picture(p, r.values)
    assert q["what"] == "sites" and len(q["ways"]) == 4
    assert sum(len(w["to"]) for w in q["ways"]) == 50
    assert sum(w["cost"] for w in q["ways"]) == r.objective


def test_positions_keep_distances():
    rng = np.random.default_rng(0)
    at = rng.random((12, 2)) * 50
    d = np.linalg.norm(at[:, None] - at[None], axis=2)
    found = np.array(layout.positions(d))
    again = np.linalg.norm(found[:, None] - found[None], axis=2)
    assert np.abs(again - d).max() < 1e-2
    gaps = d.copy()
    gaps[0, 1:6] = gaps[1:6, 0] = np.inf
    assert np.isfinite(layout.positions(gaps)).all()
    assert layout.positions(np.zeros((3, 3))) == [[0, 0]] * 3


def test_names():
    assert names.keys("x[Anna, Mon]") == ["Anna", "Mon"]
    assert names.keys("x3_12") == ["3", "12"] and names.keys("ship_Oslo_Rome") == [
        "ship",
        "Oslo",
        "Rome",
    ]
    assert names.keys("青木・月") == ["青木", "月"]
    assert names.labels([["x[a,1]", "x[a,2]"], ["x[b,1]", "x[b,2]"]]) == ["a", "b"]
    assert names.labels([["x[a,1]", "x[b,1]"], ["x[a,2]", "x[b,2]"]]) == ["1", "2"]
    assert names.labels([["p"], ["q"], ["p"]]) == ["1", "2", "3"]
    assert names.base("load[Oslo]") == "load" and names.base("t12") == "t"


@pytest.mark.parametrize("lang", ["en", "ja"])
@pytest.mark.parametrize("ident", ["routes", "schedule", "packing", "transport"])
def test_reports_contain_the_picture(ident, lang):
    p, r, _q = example(ident, lang)
    html = page(p, r, lang)
    assert 'class="picture"' in html
    section = re.search(r'<section class="picture">.*?</section>', html, re.DOTALL)[0]
    assert "nan" not in section and "http" not in section


def test_names_stay_text():
    bad = '<img src=x onerror="alert(1)">'
    m = Model("x")
    x = {(a, b): m.var(f"{bad}[{a}{bad},{b}]") for a in "AB" for b in "CDE"}
    for b in "CDE":
        m.add(quicksum(x[a, b] for a in "AB") >= 5)
    for a in "AB":
        m.add(quicksum(x[a, b] for b in "CDE") <= 9)
    p = m.minimize(quicksum((i + 1) * v for i, v in enumerate(x.values()))).problem()
    r = solve(p)
    q = picture(p, r.values)
    assert q["kind"] == "flows"
    for lang in ("en", "ja"):
        assert "<img" not in drawing.draw(q, lang) and "&lt;img" in drawing.draw(q, lang)


def test_nothing_to_draw():
    assert drawing.draw(None) == "" and words.describe(None) == []
    p = Model("x")
    v = p.var("v", ub=3)
    assert picture(p.maximize(v).problem(), {}) is None


def test_draw(tmp_path):
    m = Model("transport")
    send = {(a, b): m.var(f"send[{a},{b}]") for a in ("East", "West") for b in ("Oslo", "Rome")}
    for b in ("Oslo", "Rome"):
        m.add(quicksum(send[a, b] for a in ("East", "West")) >= 30)
    for a in ("East", "West"):
        m.add(quicksum(send[a, b] for b in ("Oslo", "Rome")) <= 40)
    m.minimize(quicksum((i + 1) * v for i, v in enumerate(send.values())))
    drawn = m.draw(m.solve())
    assert "East" in drawn._repr_html_() and "iframe" in drawn._repr_html_()
    path = drawn.save(tmp_path / "plan.html")
    assert 'class="picture"' in path.read_text(encoding="utf8")
