import hashlib
import io
import json
import math
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import ClassVar

import pytest
from fake_ai import FACTORY as FACTORY_RECIPE
from fake_ai import Fake, reading, review

from eiyaopt import solve, verify
from eiyaopt._worker import handle
from eiyaopt.autopilot import brains, documents, impact, local, material, recipe
from eiyaopt.autopilot.agent import Autopilot, Task
from eiyaopt.autopilot.brains import BrainError, Server
from eiyaopt.autopilot.checks import present
from eiyaopt.autopilot.forms import Reading
from eiyaopt.autopilot.material import Table

PRODUCTS = b'product,profit,demand\nChair,45,40\nDesk,"70",\nShelf,30,25\n'
USE = b"product,resource,hours\nChair,wood,2\nChair,labour,3\nDesk,wood,5\nDesk,labour,2\nShelf,wood,1\n"
STOCK = b"resource;available\nwood;100\nlabour;1,000\n"
FACTORY = """
make = {p["product"]: integer("make", p["product"], max=p["demand"]) for p in products}
for r in stock:
    limit(f"{r['resource']} stock", total(u["hours"] * make[u["product"]] for u in use if u["resource"] == r["resource"]) <= r["available"])
maximize(total(p["profit"] * make[p["product"]] for p in products))
"""


@pytest.fixture
def factory():
    return documents.read([("products.csv", PRODUCTS), ("Use.csv", USE), ("stock.csv", STOCK)])


def test_tables_are_read_as_people_write_them(factory):
    products, use, stock = factory.tables
    assert (products.name, use.name, stock.name) == ("products", "use", "stock")
    assert products.rows[1] == ["Desk", 70, None]
    assert stock.rows[1] == ["labour", 1000]
    text = material.describe(factory)
    assert "numbers from 30 to 70" in text and "1 empty cells" in text


@pytest.mark.parametrize(
    "text,number",
    [("¥1,200", 1200), ("12.5%", 0.125), ("(300)", -300), ("−4", -4), ("007", "007"),
     ("2026-01-05", "2026-01-05"), ("3人", "3人"), ("", None), ("1,200円", 1200), ("1e3", 1000)],
)  # fmt: skip
def test_cells(text, number):
    assert material.value(text) == number


def test_titles_and_several_tables_on_one_sheet():
    grid = [["Shift plan", None, None], ["name", "wage", "max"], ["Ann", 12, 5], ["Bob", 11, 4],
            [None, None, None], ["day", "need", None], ["Mon", 2, None]]  # fmt: skip
    found = material.tabulate("sheet", grid, "a.xlsx")
    assert [t.columns for t in found if t.columns] == [["name", "wage", "max"], ["day", "need"]]
    assert [t.rows for t in found if not t.columns] == [[["Shift plan"]]]


def test_word_document():
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    cell = lambda x: f"<w:tc><w:p><w:r><w:t>{x}</w:t></w:r></w:p></w:tc>"
    table = "".join(f"<w:tr>{cell(a)}{cell(b)}</w:tr>" for a, b in [("shop", "need"), ("A", 30)])
    xml = f"<w:document {w}><w:body><w:p><w:r><w:t>Two trucks.</w:t></w:r></w:p><w:tbl>{table}</w:tbl></w:body></w:document>"
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("word/document.xml", xml)
    out = documents.read([("notes.docx", data.getvalue())])
    assert out.texts == [("notes.docx", "Two trucks.")] and out.tables[0].rows == [["A", 30]]


def test_pasted_cells_become_a_table():
    prose, tables = material.pasted("Send goods.\nshop\tneed\nA\t30\nB\t20\nCheaply.")
    assert prose == "Send goods.\nCheaply." and tables[0].rows == [["A", 30], ["B", 20]]


def test_recipe_uses_every_row(factory):
    built = recipe.build(FACTORY, factory.tables, "Factory")
    r = solve(built.problem)
    assert r.status == "optimal" and verify(built.problem, r.values).valid
    assert r.objective == max(
        45 * c + 70 * d + 30 * s
        for c in range(41) for d in range(21) for s in range(26)
        if 2 * c + 5 * d + s <= 100
    )  # fmt: skip
    assert built.groups[0]["keys"] == [["Chair"], ["Desk"], ["Shelf"]]
    assert recipe.unfounded(FACTORY.replace('p["demand"]', "38"), "", factory.tables) == ["38"]


@pytest.mark.parametrize(
    "code,said",
    [
        ("x = products[0]['prize']", "no column 'prize'"),
        ("x = integer('a')\nif x >= 1:\n    pass", "Line 2: A decision is not known yet"),
        ("x = number('a')\nlimit('b', 0 <= x <= 3)", "two limits"),
        ("x = number('a')\nlimit('b', x < 3)", "Use <= or >="),
        ("x = integer('a', max=2)\nlimit('b', 3 <= 2)", "can never hold"),
        ("def f():\n    pass", "FunctionDef is not available"),
        ("maximize(3)", "no decision"),
        ("x = integer('a')", "Set an objective"),
        ("x = total(p['demand'] for p in products)", "empty cell"),
        ("x = 3 +", "Line 1"),
        ("x = prodcts", "Tables: products"),
        ("products = [{'product': 'Chair', 'profit': 9}]", "never type them again"),
        ("x = choice('a')\nx = integer('a')", "another type"),
        ("limit('a', choice('b', p) <= 1 for p in products)", "inside a for loop"),
        ("x = choice('a')\nwhen(x, 1)", "Write when"),
        ("x = choice('a')\ny = number('b')\nwhen(x, y > 0)", "smallest amount"),
        (
            "x = choice('a')\ny = number('b')\nwhen(x, y >= 2)\nwhen(x, y <= 9)\nmaximize(x)",
            "Line 4",
        ),
    ],
)
def test_mistakes_are_explained(factory, code, said):
    with pytest.raises(recipe.RecipeError, match=said.replace("(", r"\(")):
        recipe.build(code, factory.tables)


@pytest.mark.parametrize(
    "code",
    [
        "import os",
        "from os import system",
        "x = __import__('os')",
        "x = open('/etc/passwd')",
        "x = eval('1')",
        "x = ().__class__.__bases__[0].__subclasses__()",
        "x = products[0].__class__",
        "x = total.__globals__",
        "x = products[0].get.__self__",
        "x = f'{products.__class__}'",
        "x = '{0.__class__}'.format(1)",
        "x = f'{1:>9999999999}'",
        "x = 'a' * 10**9",
        "x = [0] * 10**9",
        "x = 9 ** 9 ** 9",
        "x = 7\nfor i in range(99):\n    x = x * x",
        "x = 'ab'\nfor i in range(99):\n    x = x + x",
        "x = list(range(10**12))",
        "x = [i for i in range(10**6) for j in range(10**6)]",
        "x = product(range(10**5), range(10**5))",
        "x = [1]\nfor i in range(99):\n    x = [x, x]\ny = str(x)",
        "x = 'aa'.replace('', 'b' * 5)",
        "(lambda f: f(f))(lambda f: f(f))",
        "global x",
        "while True: pass",
        "with products: pass",
        "x = products\nx.clear()",
        "products[0]['profit'] = 1",
        "del products",
    ],
)
def test_recipes_cannot_escape(factory, code, monkeypatch):
    monkeypatch.setattr(recipe.interpreter, "MAX_STEPS", 300_000)
    with pytest.raises(recipe.RecipeError):
        recipe.build(code, factory.tables)


def test_impact_against_a_plan_made_by_hand(factory):
    p = recipe.build(FACTORY, factory.tables).problem
    best = solve(p)
    out = impact.compare(p, best.values)
    # Desks earn most, so a person fills the wood with 20 desks: 1,400.
    assert (out["kind"], out["before"], out["best"]) == ("by_hand", 1400, best.objective)
    assert out["gain"] == best.objective - 1400 > 0
    assert verify(p, out["plan"]).valid
    today = impact.compare(p, best.values, {"make[Chair]": 60})
    assert today["kind"] == "today" and today["before"] == 2700 and today["broken"]


def test_a_person_can_open_a_site():
    sites = material.Table("sites", ["site", "size", "fixed"], [["A", 50, 90], ["B", 60, 20]])
    code = """
x = {s["site"]: integer("send", s["site"], max=s["size"]) for s in sites}
y = {s["site"]: choice("open", s["site"]) for s in sites}
limit("need", total(x[k] for k in x) == 70)
for s in sites:
    when(y[s["site"]], x[s["site"]] > 0)
    when(not y[s["site"]], x[s["site"]] == 0)
minimize(total(s["fixed"] * y[s["site"]] for s in sites) + 2 * x["A"] + 3 * x["B"])
"""
    p = recipe.build(code, [sites]).problem
    out = impact.compare(p, solve(p).values)
    assert out["kind"] == "by_hand" and out["before"] == 110 + 100 + 60 and out["gain"] >= 0


def test_plans_by_hand_are_valid_and_never_better():
    import random

    rng, found = random.Random(3), 0
    for _ in range(60):
        shops, sites = rng.randint(2, 6), rng.randint(2, 4)
        rows = [
            {"site": f"S{i}", "shop": f"T{j}", "cost": rng.randint(2, 30)}
            for i in range(sites) for j in range(shops)
        ]  # fmt: skip
        lanes = material.Table(
            "lanes", ["site", "shop", "cost"], [list(r.values()) for r in rows]
        )
        size = material.Table(
            "sites",
            ["site", "size", "fixed"],
            [[f"S{i}", 60, rng.randint(10, 200)] for i in range(sites)],
        )
        need = material.Table(
            "shops", ["shop", "need"], [[f"T{j}", rng.randint(5, 20)] for j in range(shops)]
        )
        p = recipe.build(
            """
ship = {(r["site"], r["shop"]): integer("ship", r["site"], r["shop"]) for r in lanes}
use = {s["site"]: choice("open", s["site"]) for s in sites}
for t in shops:
    limit(f"need {t['shop']}", total(ship[s["site"], t["shop"]] for s in sites) >= t["need"])
for s in sites:
    limit(f"size {s['site']}", total(ship[s["site"], t["shop"]] for t in shops) <= s["size"] * use[s["site"]])
minimize(total(r["cost"] * ship[r["site"], r["shop"]] for r in lanes) + total(s["fixed"] * use[s["site"]] for s in sites))
""",
            [lanes, size, need],
        ).problem
        best = solve(p)
        out = impact.compare(p, best.values or {})
        if out["kind"]:
            found += 1
            assert verify(p, out["plan"]).valid and out["gain"] >= -1e-6
    assert found > 40


def _run(*replies, files, goal="Best production", drafts=False, **options):
    events = []
    fake = Fake(*replies)
    try:
        pilot = Autopilot(
            Server(fake.url, "fake", reviews=not drafts),
            lambda request, on_progress=None: handle(request, on_progress, threading.Event()),
            lambda kind, data: events.append(kind),
        )
        return pilot.solve(Task(goal, files, **options)), events, fake.requests
    finally:
        fake.close()


def test_documents_become_a_plan(factory):
    out, events, requests = _run(files=factory)
    assert out["result"]["status"] == "optimal" and out["impact"]["kind"] == "by_hand"
    assert out["summary"].startswith("Make") and not out["unfounded"] and not out["missed"]
    assert events[0] == "read" and events.count("built") == 1 and len(requests) == 3
    first = requests[0]["messages"][1]["content"]
    assert "[1] Best production" in first and "Desk" in first


def line(sentence, kind="rule", meaning=""):
    return {"sentence": sentence, "kind": kind, "meaning": meaning}


def test_every_sentence_is_accounted_for(factory):
    goal = "Earn the most. Wood is limited! At most five desks."
    loose = reading(lines=[line(1, "goal"), line(2, meaning="Wood is limited")])
    out, _, requests = _run(loose, files=factory, goal=goal)
    assert "[3] At most five desks." in requests[1]["messages"][-1]["content"]
    assert not out["missed"]
    out, _, _ = _run(loose, {"lines": []}, files=factory, goal=goal)
    assert out["missed"] == ["At most five desks."]


def test_numbers_of_the_text_must_reach_a_rule(factory):
    goal = "Earn the most. We have 100 wood and 90 hours."
    half = reading(lines=[line(1, "goal"), line(2, meaning="At most 100 wood")])
    rest = {"lines": [line(2, meaning="At most 90 hours")]}
    out, _, requests = _run(half, rest, files=factory, goal=goal)
    assert "no rule mentions 90" in requests[1]["messages"][-1]["content"]
    assert out["rules"] == ["At most 100 wood", "At most 90 hours"]


def test_invented_numbers_and_forgotten_tables_are_sent_back(factory):
    invented = FACTORY_RECIPE.replace('r["available"]', "137")
    out, events, requests = _run(reading(), invented, files=factory)
    assert "nowhere in the material: 137" in requests[2]["messages"][-1]["content"]
    assert events.count("repair") == 1 and not out["unfounded"] and not out["unused"]
    blind = 'x = {p["product"]: integer("make", p["product"], max=p["demand"]) for p in products}  # rule 1\nmaximize(total(p["profit"] * x[p["product"]] for p in products))'
    out, _, requests = _run(reading(), blind, files=factory)
    assert "does not use the table use and stock" in requests[2]["messages"][-1]["content"]


def test_drafts_that_agree_win(factory):
    wrong = FACTORY_RECIPE + '\nlimit("no shelves", make["Shelf"] <= 0)'
    out, events, requests = _run(reading(), files=factory, drafts=True)
    assert out["agreed"] and events.count("draft") == 1
    assert len(requests[-1]["messages"]) == len(requests[1]["messages"])  # a fresh start
    right = out["result"]["objective"]
    out, events, _ = _run(
        reading(), wrong, FACTORY_RECIPE, FACTORY_RECIPE, files=factory, drafts=True
    )
    assert out["agreed"] and out["result"]["objective"] == right and events.count("draft") == 2
    third = FACTORY_RECIPE + '\nlimit("no chairs", make["Chair"] <= 0)'
    out, _, _ = _run(reading(), wrong, FACTORY_RECIPE, third, files=factory, drafts=True)
    assert out["agreed"] is False


def test_the_plan_in_use_now_is_no_rule(factory):
    goal = "Earn the most. The table shows the plan we use now."
    read = reading(lines=[line(1, "goal"), line(2, meaning="Keep the plan of the table")])
    today = FACTORY_RECIPE + '\ntoday(make["Chair"], 10)'
    out, _, _ = _run(read, today, files=factory, goal=goal)
    assert out["rules"] == [] and out["impact"]["kind"] == "today"
    assert present("「現在」の表が、今の勤務表。") and present("Today Ann has this roster.")
    assert not present("Keep the current plan on Monday.") and not present("現在の在庫は 100。")
    assert not present("今のシフトは変えない。")


def test_numbers_that_are_never_read_are_questioned(factory):
    flat = FACTORY_RECIPE.replace('p["profit"] *', "1 *")
    out, _, requests = _run(reading(), flat, files=factory)
    assert "columns of numbers: products: profit" in requests[2]["messages"][-1]["content"]
    assert not out["unused"]


def test_conditions_mean_what_they_say(factory):
    base = "x = choice('a')\ny = integer('b', max=9)\n"
    for text, best in [
        ("when(x, y > 0)\nminimize(y - 5 * x)", -4),
        ("when(not x, y >= 4)\nminimize(y + 3 * x)", 3),
        ("when(not x, y <= 0)\nmaximize(y - 2 * x)", 7),
        ("limit('c', y <= 6)\nwhen(x, y >= 2)\nmaximize(x - y)", 0),
        ("when(x, 3 <= 2)\nmaximize(x + 0 * y)", 0),
    ]:
        assert solve(recipe.build(base + text, factory.tables).problem).objective == best


def test_an_impossible_model_is_looked_at_again(factory):
    percent = FACTORY_RECIPE + '\nlimit("at least", total(make.values()) >= 90)'
    out, events, requests = _run(
        reading(understanding="At least 90"),
        percent,
        FACTORY_RECIPE,
        files=factory,
        goal="At least 90",
    )
    assert "No plan keeps all of these limits" in requests[2]["messages"][-1]["content"]
    assert out["result"]["status"] == "optimal" and events.count("repair") == 1


def test_the_present_plan_is_not_a_rule(factory):
    fixed = (
        FACTORY_RECIPE
        + '\nfor p in products:\n    limit("as now", make[p["product"]] == 0)\n    today(make[p["product"]], 0)'
    )
    free = FACTORY_RECIPE + '\nfor p in products:\n    today(make[p["product"]], 0)'
    out, events, _ = _run(reading(), fixed, free, files=factory)
    assert events.count("repair") == 1 and out["impact"]["gain"] > 0


def test_rows_are_not_crossed(factory):
    code = "x = {p['product']: integer('a', p['product'], max=3) for p in products}\nmaximize(total(p['profit'] * x[q['product']] for p in products for q in products))"
    with pytest.raises(recipe.RecipeError, match="Two loops over products"):
        recipe.build(code, factory.tables)


def test_doubts_that_remain_are_shown(factory):
    odd = """x = {p["product"]: integer("make", p["product"], max=p["demand"]) for p in products}
y = {p["product"]: choice("open", p["product"]) for p in products}
for r in stock:
    limit(r["resource"], total(u["hours"] * x[u["product"]] for u in use if u["resource"] == r["resource"]) <= r["available"])  # rule 1
for p in products:
    limit("link", y[p["product"]] <= x[p["product"]])
maximize(total(p["profit"] * x[p["product"]] - 30 * y[p["product"]] for p in products))"""
    out, _, _ = _run(reading(), odd, odd, files=factory)
    assert out["doubt"] == {"kind": "idle", "names": ["open"]}
    out, _, _ = _run(reading(), *[odd] * 6, files=factory, drafts=True)
    assert out["agreed"] is False and out["doubt"]  # agreeing on an odd plan proves nothing


def test_fixed_costs_are_tied_exactly():
    sites = material.Table(
        "sites", ["site", "size", "fixed"], [["A", 50, 90], ["B", 60, 20], ["C", 40, 70]]
    )
    shops = material.Table(
        "shops", ["shop", "need", "A", "B", "C"], [["x", 30, 1, 4, 2], ["y", 25, 3, 3, 1]]
    )
    code = """
send = {(s["site"], r["shop"]): number("send", s["site"], r["shop"]) for s in sites for r in shops}
for r in shops:
    limit(r["shop"], total(send[s["site"], r["shop"]] for s in sites) == r["need"])
for s in sites:
    limit(s["site"], total(send[s["site"], r["shop"]] for r in shops) <= s["size"])
minimize(total(r[s["site"]] * send[s["site"], r["shop"]] for s in sites for r in shops)
         + total(s["fixed"] * used("open", s["site"], total(send[s["site"], r["shop"]] for r in shops)) for s in sites))
"""
    p = recipe.build(code, [sites, shops]).problem
    out = solve(p)
    # Every way to send whole units, by exhaustion.
    best = min(
        90 * (a + b > 0) + 20 * (c + d > 0) + 70 * (e + f > 0) + a + 4 * c + 2 * e + 3 * b + 3 * d + f
        for a in range(31) for c in range(31 - a) for b in range(26) for d in range(26 - b)
        for e in [30 - a - c] for f in [25 - b - d]
        if a + b <= 50 and c + d <= 60 and e + f <= 40
    )  # fmt: skip
    assert out.status == "optimal" and out.objective == pytest.approx(best)
    amount = 'total(send[s["site"], r["shop"]] for r in shops)'
    natural = [
        code.replace(f'used("open", s["site"], {amount})', 'opened[s["site"]]').replace(
            "minimize(", start + "\nminimize("
        )
        for start in (
            f'opened = {{s["site"]: integer("open", s["site"], max=1) for s in sites}}\nfor s in sites:\n    when(not opened[s["site"]], {amount} <= 0)',
            f'opened = {{s["site"]: used("open", s["site"], {amount} > 0) for s in sites}}',
            f'used = {{s["site"]: used("open", s["site"], amount={amount} >= 1) for s in sites}}\nopened = used',
        )
    ]
    for way in natural:
        assert solve(recipe.build(way, [sites, shops]).problem).objective == pytest.approx(best)
    with pytest.raises(recipe.RecipeError, match="such as >= 1"):
        recipe.build('x = number("a", max=3)\nlimit("b", x > 0)\nminimize(x)', [sites])
    with pytest.raises(recipe.RecipeError, match="needs a limit on the amount"):
        recipe.build('x = number("a")\nminimize(used("open", x) - 2 * x)', [sites])


def test_table_names_do_not_hide_functions():
    data = b"name,Mon\nAnn,x\n"
    names = [
        t.name
        for t in documents.read(
            [("today.csv", data), ("for.csv", data), ("2 a.csv", data)]
        ).tables
    ]
    assert names == ["today_table", "for_table", "t_2_a"]


def test_typical_slips_are_caught(factory):
    with pytest.raises(recipe.RecipeError, match="'demand' in row 2 of products is empty"):
        recipe.build("x = [p['demand'] * 2 for p in products]", factory.tables)
    with pytest.raises(recipe.RecipeError, match="was never created"):
        recipe.build("x = {('a', 1): 2}\ny = x['a', 2]", factory.tables)
    extra = "x = integer('a', max=5)\nmaximize(2 * x))"
    assert solve(recipe.build(extra, factory.tables).problem).objective == 10
    leak = "for p in products:\n    price = p['profit']\nx = integer('a', max=5)\nmaximize(price * x)"
    with pytest.raises(recipe.RecipeError, match="set in the loop at line 1"):
        recipe.build(leak, factory.tables)
    open_end = "x = integer('a', max=5)\nlimit('b', total([x, 1]) <= (4)  # rule 1\nmaximize(x)"
    assert solve(recipe.build(open_end, factory.tables).problem).objective == 3
    weak = "x = integer('a', max=5)\nlimit('b', x <= 7)\nlimit('c', x <= 3)\nmaximize(x)"
    assert recipe.build(weak, factory.tables).hollow == ["b"]
    same = "x = integer('a', max=5)\nlimit('b', 2 * x <= 2 * x)\nlimit('c', x <= 3)\nmaximize(x)"
    assert recipe.build(same, factory.tables).hollow == ["b"]


def test_a_reversed_link_is_questioned(factory):
    ship = """x = {p["product"]: integer("make", p["product"], max=100) for p in products}
y = {p["product"]: choice("open", p["product"]) for p in products}
for r in stock:
    limit(r["resource"], total(u["hours"] * x[u["product"]] for u in use if u["resource"] == r["resource"]) <= r["available"])  # rule 1
for p in products:
    limit("link", LINK)
maximize(total(p["profit"] * x[p["product"]] - 7 * y[p["product"]] for p in products))"""
    wrong = ship.replace("LINK", 'y[p["product"]] <= x[p["product"]]').replace("- 7", "- 30")
    right = ship.replace("LINK", 'x[p["product"]] <= 100 * y[p["product"]]').replace(
        "- 7", "- 30"
    )
    out, events, _ = _run(reading(), wrong, right, files=factory)
    assert events.count("repair") == 1
    assert any(out["result"]["values"][f"open[{x}]"] for x in ("Chair", "Desk", "Shelf"))


def test_a_decision_can_be_named_again(factory):
    code = """
for r in stock:
    limit(r["resource"], total(u["hours"] * integer("make", u["product"]) for u in use if u["resource"] == r["resource"]) <= r["available"])
maximize(total(p["profit"] * integer("make", p["product"]) for p in products))
"""
    p = recipe.build(code, factory.tables).problem
    assert [v.name for v in p.variables] == ["make[Chair]", "make[Desk]", "make[Shelf]"]


def test_a_negative_cost_is_turned_around(factory):
    code = "x = number('a', max=9)\nlimit('b', x >= 2)\nmaximize(-3 * x)"
    p = recipe.build(code, factory.tables).problem
    assert p.sense == "min" and solve(p).objective == 6
    code = "x = number('a', max=9)\ny = number('b', max=2)\nmaximize(x - y)"
    assert recipe.build(code, factory.tables).problem.sense == "max"


def test_rules_that_stay_unmarked_are_shown(factory):
    japanese = FACTORY_RECIPE.replace("# rule 1", "# 条件1: 木材")
    out, events, _ = _run(reading(table_rules=["Demand is a maximum"]), japanese, files=factory)
    assert not out["missed"] and "repair" not in events
    read = reading(lines=[line(1, meaning="Wood is limited"), line(1, meaning="Few desks")])
    out, events, _ = _run(read, *[FACTORY_RECIPE] * 3, files=factory)
    assert out["missed"] == ["Few desks"] and events.count("repair") == 2


def test_numbers_in_the_recipe_are_not_missed(factory):
    goal = "Make 3 products worth 41 or more."
    capped = FACTORY_RECIPE + '\nlimit("worth", total(make.values()) * 3 >= 41)'
    nothing = {"lines": []}
    out, _, _ = _run(reading(lines=[line(1, "goal")]), nothing, capped, files=factory, goal=goal)
    assert not out["missed"]


def test_forms_filled_with_nothing_are_emptied(factory):
    empty = reading(unit="plain", title="Rules", understanding="We read the task and list rules.")
    out, _, _ = _run(empty, files=factory, goal="Plan next week. Earn the most.")
    assert (out["title"], out["unit"], out["understanding"]) == ("Plan next week", "", "")
    out, _, _ = _run(reading(unit="crates"), files=factory, goal="Count crates.")
    assert out["unit"] == "crates"


def test_changed_units_are_questioned(factory):
    goal = "利益を最大にする。調理時間は 20 時間まで。"
    read = reading(lines=[line(1, "goal"), line(2, meaning="調理時間は 20 分以内")])
    fixed = {"lines": [line(2, meaning="調理時間は 20 時間（1,200 分）以内")]}
    out, _, requests = _run(read, fixed, files=factory, goal=goal)
    assert "it says 20 hours, your rule says 20 minutes" in requests[1]["messages"][-1]["content"]
    assert out["rules"] == ["調理時間は 20 時間（1,200 分）以内"] and not out["missed"]


def test_every_rule_is_carried(factory):
    read = reading(lines=[line(1, meaning="Wood is limited"), line(1, meaning="Few desks")])
    capped = FACTORY_RECIPE + '\nlimit("desks", make["Desk"] <= 5)  # Rule 2'
    out, events, requests = _run(read, FACTORY_RECIPE, capped, files=factory)
    assert "Rule 2: Few desks" in requests[2]["messages"][-1]["content"]
    assert out["result"]["values"]["make[Desk]"] <= 5 and events.count("repair") == 1
    today = FACTORY_RECIPE + '\ntoday(make["Chair"], 10)'
    out, _, _ = _run(reading(lines=[line(1, "today")]), FACTORY_RECIPE, today, files=factory)
    assert out["impact"]["kind"] == "today" and out["impact"]["before"] == 450


def test_mistakes_are_repaired_and_questions_are_passed_on(factory):
    wrong = FACTORY_RECIPE.replace('p["profit"]', 'p["margin"]')
    out, events, requests = _run(reading(), wrong, files=factory)
    assert out["result"]["status"] == "optimal" and "repair" in events
    assert "no column 'margin'" in requests[2]["messages"][-1]["content"]
    asking = reading(questions=["How much wood?"])
    assert _run(asking, files=factory)[0]["questions"] == ["How much wood?"]
    assert _run(asking, files=factory, assume=True)[0]["result"]["values"]
    with pytest.raises(BrainError, match="could not write"):
        _run(reading(), *[wrong] * 13, files=factory)


def test_review_may_correct_the_model_but_not_invent_numbers(factory):
    capped = FACTORY_RECIPE + '\nlimit("at most 5 desks", make["Desk"] <= 5)'
    replies = [
        reading(),
        FACTORY_RECIPE,
        review(verdict="wrong", problem="Desks are limited", recipe=capped),
        review(summary="You earn 987,654 more.", actions=["Make 5 desks"]),
    ]
    out, _, _ = _run(*replies, files=factory)
    assert out["result"]["values"]["make[Desk]"] <= 5
    assert out["summary"] == "" and out["actions"] == ["Make 5 desks"]


def test_finished_recipes_run_on_new_data_without_an_ai(factory):
    run = lambda r, on_progress=None: handle(r, None, threading.Event())
    out = Autopilot(None, run, lambda *_: None).solve(
        Task("", factory, recipe=FACTORY_RECIPE, title="Again")
    )
    assert out["title"] == "Again" and out["result"]["status"] == "optimal"


def test_impossible_tasks_say_what_to_change(factory):
    more = FACTORY_RECIPE + '\nlimit("at least 90", make["Chair"] + make["Desk"] >= 90)'
    out, _, _ = _run(
        reading(understanding="Make at least 90 pieces"),
        more,
        more,
        files=factory,
        goal="At least 90",
    )
    assert out["result"]["status"] == "infeasible" and out["result"]["changes"]
    assert not out["impact"]


class _Messages(BaseHTTPRequestHandler):
    """The streaming shape of the Messages API, with one text block per reply."""

    replies: ClassVar[list] = []
    seen: ClassVar[list] = []

    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.seen.append((self.path, dict(self.headers), body))
        status, stop, text = self.replies.pop(0)
        self.send_response(status)
        kind = "text/event-stream" if status == 200 else "application/json"
        self.send_header("Content-Type", kind)
        self.end_headers()
        if status != 200:
            error = {"type": "error", "error": {"type": "authentication_error", "message": "no"}}
            self.wfile.write(json.dumps(error).encode())
            return
        usage = {"input_tokens": 1, "output_tokens": 1}
        message = {"id": "msg_1", "type": "message", "role": "assistant", "model": body["model"],
                   "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}  # fmt: skip
        parts = [
            {"type": "message_start", "message": message},
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": text},
            },
            {"type": "content_block_stop", "index": 0},
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop, "stop_sequence": None},
                "usage": usage,
            },
            {"type": "message_stop"},
        ]
        for part in parts:
            self.wfile.write(f"event: {part['type']}\ndata: {json.dumps(part)}\n\n".encode())


@pytest.fixture
def claude(monkeypatch, tmp_path):
    pytest.importorskip("anthropic")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Messages)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("EIYAOPT_HOME", str(tmp_path))
    monkeypatch.setitem(brains.settings._session_keys, "claude", "sk-test")
    _Messages.replies, _Messages.seen = [], []
    yield brains.Claude(brains.Choice("claude", "claude-opus-5-6"))
    server.shutdown()


def test_claude_answers_in_shape(claude):
    good = json.dumps(reading())
    # A reply that misses the schema is thrown away and asked for once more.
    _Messages.replies = [
        (200, "schema_enforcement_failed", good[:20]), (200, "end_turn", good),
        (200, "end_turn", "```\nx = 1\n```"),
    ]  # fmt: skip
    claude.start("guide")
    words = claude.ask("task", Reading, step="read", images=[("a.png", "image/png", b"x")])
    assert words.title == "Weekly production"
    assert claude.ask("now write", None, step="model").startswith("```")
    path, headers, body = _Messages.seen[-1]
    headers = {k.lower(): v for k, v in headers.items()}
    assert path.startswith("/v1/messages") and "sk-test" in str(headers)
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]
    assert body["messages"][0]["content"][0]["type"] == "image"
    assert body["thinking"] == {"type": "adaptive"} and "temperature" not in body
    first = _Messages.seen[0][2]
    assert first["output_config"]["format"]["type"] == "json_schema"
    assert "format" not in body["output_config"]


def test_claude_problems_are_explained(claude):
    claude.start("guide")
    _Messages.replies = [(401, "", "")]
    with pytest.raises(BrainError, match="did not accept the API key"):
        claude.ask("task", Reading)
    for stop, said in (("refusal", "declined"), ("max_tokens", "did not finish")):
        _Messages.replies = [(200, stop, "{")]
        with pytest.raises(BrainError, match=said):
            claude.ask("task", Reading)


def test_keys_stay_out_of_files(monkeypatch, tmp_path):
    monkeypatch.setenv("EIYAOPT_HOME", str(tmp_path))
    kept = {}
    fake = SimpleNamespace(
        set_password=lambda s, a, k: kept.update({(s, a): k}),
        get_password=lambda s, a: kept.get((s, a)),
    )
    monkeypatch.setitem(sys.modules, "keyring", fake)
    monkeypatch.setattr(brains.settings, "_session_keys", {})
    choice = brains.Choice("server", "m", "https://ai.example/v1")
    assert brains.save_key(choice, "secret-key") and not choice.private
    brains.save_choice(choice)
    assert brains.load_choice() == choice and brains.load_key(choice) == "secret-key"
    assert not any(b"secret-key" in f.read_bytes() for f in tmp_path.iterdir())


def test_downloads_are_checked_and_resumed(tmp_path):
    data = bytes(range(256)) * 9000
    asked = []

    class Files(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            asked.append(self.headers.get("Range"))
            start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(data) - start))
            self.end_headers()
            self.wfile.write(data[start:])

    server = ThreadingHTTPServer(("127.0.0.1", 0), Files)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url, target = f"http://127.0.0.1:{server.server_port}/m", tmp_path / "m.gguf"
    (tmp_path / "m.gguf.part").write_bytes(data[:5000])
    stop, right = threading.Event(), hashlib.sha256(data).hexdigest()
    assert local.install._fetch(url, target, right, lambda n: None, stop).read_bytes() == data
    assert asked == ["bytes=5000-"]
    with pytest.raises(BrainError, match="damaged"):
        local.install._fetch(url, tmp_path / "n.gguf", "0" * 64, lambda n: None, stop)
    assert not list(tmp_path.glob("n.gguf*"))
    server.shutdown()


def test_an_endless_answer_is_asked_for_again(factory):
    out, _, requests = _run("ENDLESS", reading(), files=factory)
    assert out["result"]["values"] and requests[0]["messages"] == requests[1]["messages"]
    with pytest.raises(BrainError, match="too long"):
        _run("ENDLESS", "ENDLESS", files=factory)


def test_a_model_in_use_stays_in_memory(factory):
    fake, touched = Fake(), []
    brain = Server(fake.url, "fake", reviews=False)
    brain.touch = lambda: touched.append(1)
    brain.start("guide")
    brain.ask("task", None)
    fake.close()
    assert len(touched) > 3


DELIVERIES = """
drive = trips("drive", "Depot", [s["stop"] for s in shops], vehicles=2)  # rule 1
carry(drive, "load", {s["stop"]: s["crates"] for s in shops}, max=10)  # rule 2
clock(drive, "arrive", distances, stay=5, closes={s["stop"]: s["closes"] for s in shops}, latest=200)  # rule 3
minimize(distance(drive, distances))
"""


def delivery_tables():
    names = ["Depot", "Mill", "Port", "Inn", "Farm", "School"]
    at = [(0, 0), (20, 5), (25, 0), (-15, 10), (-18, 4), (3, -20)]
    far = [[round(math.dist(a, b)) for b in at] for a in at]
    shops = [
        ["Mill", 4, 60],
        ["Port", 5, 100],
        ["Inn", 3, 90],
        ["Farm", 4, None],
        ["School", 2, 25],
    ]
    return [
        Table("shops", ["stop", "crates", "closes"], shops),
        Table("distances", ["from", *names], [[a, *r] for a, r in zip(names, far, strict=True)]),
    ]


def test_routes_from_tables():
    from eiyaopt.insights import picture

    built = recipe.build(DELIVERIES, delivery_tables(), "Rounds")
    r = solve(built.problem, time_limit=20)
    assert (r.engine, r.status) == ("routes", "optimal")
    assert r.objective == pytest.approx(
        solve(built.problem, engine="highs", time_limit=20).objective
    )
    ways = picture(built.problem, r.values)["ways"]
    assert len(ways) == 2 and sum(w["cost"] for w in ways) == r.objective
    first = next(w for w in ways if 5 in w["places"])["places"][1]
    assert r.values["arrive[School]"] <= 25 and first >= 1
    assert not built.hollow
    assert recipe.idle(DELIVERIES, delivery_tables()) == ([], [])
    without = DELIVERIES.replace(', closes={s["stop"]: s["closes"] for s in shops}', "")
    assert recipe.idle(without, delivery_tables()) == ([], ["shops: closes"])


@pytest.mark.parametrize(
    "change, message",
    [
        (("max=10", "max=4"), "Port needs 5, and a vehicle holds 4"),
        ((", max=10", ""), "carry\\(\\) needs max"),
        (
            ("for s in shops}, max", 'for s in shops if s["stop"] != "Inn"}, max'),
            "no number for Inn",
        ),
        (("for s in shops], vehicles", "for s in shops][:1], vehicles"), "at least two stops"),
        (
            ("stay=5, closes", "stay=5, opens=70, closes"),
            "Mill cannot be reached before it closes",
        ),
        (('carry(drive, "load"', 'carry(shops, "load"'), "what trips\\(\\) returned"),
    ],
)
def test_mistakes_in_routes_are_explained(change, message):
    code = DELIVERIES.replace(*change)
    assert code != DELIVERIES
    with pytest.raises(recipe.RecipeError, match=message):
        recipe.build(code, delivery_tables())


def test_distances_in_other_forms():
    """A table with one row per road, a dictionary of dictionaries, and pairs as keys."""
    tables = delivery_tables()
    square = tables[1]
    roads = [
        [r[0], c, r[i]]
        for r in square.rows
        for i, c in enumerate(square.columns)
        if i and r[0] < c
    ]
    expected = solve(recipe.build(DELIVERIES, tables).problem, time_limit=20).objective
    lists = [tables[0], Table("distances", ["from", "to", "minutes"], roads)]
    assert solve(recipe.build(DELIVERIES, lists).problem, time_limit=20).objective == expected
    for way in (
        'far = {r["from"]: {c: r[c] for c in columns(distances)[1:]} for r in distances}',
        'far = {(r["from"], c): r[c] for r in distances for c in columns(distances)[1:]}',
        "far = dict(distances)",
        'far = {r["from"]: {c: r[c] for c in columns(r)[1:]} for r in distances}',
    ):
        code = way + DELIVERIES.replace(", distances", ", far")
        p = recipe.build(code, tables).problem
        assert solve(p, time_limit=20).objective == expected
    same = "distances = {r['from']: r for r in distances}" + DELIVERIES
    assert solve(recipe.build(same, tables).problem, time_limit=20).objective == expected
    with pytest.raises(recipe.RecipeError, match="table of distances"):
        recipe.build(DELIVERIES.replace("(drive, distances)", "(drive, 'km')"), tables)


def test_routes_are_compared_with_the_nearest_stop_first():
    p = recipe.build(DELIVERIES.replace("max=10", "max=14"), delivery_tables()).problem
    r = solve(p, time_limit=20)
    found = impact.compare(p, r.values)
    assert found["kind"] == "by_hand" and verify(p, found["plan"]).valid
    assert found["before"] >= found["best"] == r.objective
    assert found["gain"] == pytest.approx(found["before"] - found["best"])
