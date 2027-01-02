"""Browser acceptance test. Start a local, token-free Studio before running this file."""

import json
import os
import random
import re
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from fake_ai import Fake, reading

URL = os.getenv("STUDIO_URL", "http://127.0.0.1:8000/")
AXE = os.getenv("AXE_PATH")  # axe.min.js from the axe-core package, for accessibility rules
problems: list[str] = []


def open_page(browser, *, width=1366, height=900, language=None, picture=None, **options):
    context = browser.new_context(
        viewport={"width": width, "height": height},
        locale="ja-JP",  # the interface stays English until the person chooses otherwise
        bypass_csp=bool(AXE),
        **options,
    )
    page = context.new_page()
    page.on("pageerror", lambda exc: problems.append(str(exc)))

    def console(message):
        # A rejected input is part of the test. The browser logs its status code.
        if message.type == "error" and "422" not in message.text:
            problems.append(message.text)

    page.on("console", console)
    if language or picture:
        chosen = {"lang": language, "picture": picture}
        saved = json.dumps({"settings": {k: v for k, v in chosen.items() if v}})
        page.add_init_script(f"localStorage.setItem('eiyaopt-studio', {json.dumps(saved)})")
    page.goto(URL)
    expect(page.locator(".span-tile .tile")).to_have_count(12, timeout=15000)
    return page


def audit(page, where):
    """No sideways scrolling, and no violations of the axe rules if they are available."""
    page.wait_for_timeout(300)  # let entry animations end before contrast is measured
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), where
    if AXE:
        page.evaluate(Path(AXE).read_text(encoding="utf8"))
        result = page.evaluate("axe.run(document, {resultTypes: ['violations']})")
        problems.extend(
            f"{where}: {v['id']} {v['nodes'][0]['html'][:160]}" for v in result["violations"]
        )


def value(page):
    return page.locator(".hero-value")


def editing(browser):
    page = open_page(browser)
    page.locator(".tile", has_text="Production plan").click()
    expect(value(page)).to_have_text("4,610", timeout=15000)
    # Each edit is solved again without pressing anything.
    page.get_by_label("chair: Effect per unit").fill("60")
    page.keyboard.press("Tab")
    expect(value(page)).not_to_have_text("4,610", timeout=15000)
    page.keyboard.press("ControlOrMeta+z")
    expect(value(page)).to_have_text("4,610", timeout=15000)

    limit = page.get_by_label("wood: Limit")
    limit.fill("１,０００")  # full-width digits with a separator
    page.keyboard.press("Tab")
    expect(limit).to_have_value("1000")
    limit.fill("abc")
    page.keyboard.press("Tab")
    expect(limit).to_have_attribute("aria-invalid", "true")

    page.get_by_role("button", name="Formula", exact=True).click()
    source = page.locator("textarea.source")
    expect(source).to_have_value(re.compile("max: 45 chair"), timeout=15000)
    source.fill("max: 3 <b>x</b>")
    expect(page.locator("#source-message .notice")).to_contain_text("Line 1", timeout=15000)
    source.fill("# <img src=x onerror=alert(1)>\nmax: 3 x + y\n`<b>note</b>`: x + y <= 7\nx <= 5")
    expect(value(page)).to_have_text("17", timeout=15000)
    page.get_by_role("button", name="Table", exact=True).click()
    page.get_by_role("button", name="Limits", exact=True).click()
    expect(page.locator("table").last).to_contain_text("<b>note</b>")
    page.get_by_role("button", name="Chart", exact=True).click()
    expect(page.locator(".plot .area")).to_have_count(1)
    audit(page, "region")

    with page.expect_download() as download:
        page.get_by_role("button", name="Export and share").first.click()
        page.get_by_role("menuitem", name="LP format").click()
    assert "Maximize" in Path(download.value.path()).read_text(encoding="utf8")


def typing(browser):
    """At the pace of a person. Solving in the background must never take the cursor away."""
    page = open_page(browser)
    cell = lambda key: page.locator(f'[data-cell="{key}"]')
    page.locator(".tile", has_text="Production plan").click()
    expect(value(page)).to_have_text("4,610", timeout=15000)
    cell("c:0:2").click()
    page.keyboard.type("310")
    page.keyboard.press("Tab")
    page.keyboard.type("1234567", delay=120)
    expect(cell("c:0:3")).to_have_value("1234567")
    page.keyboard.press("Enter")  # down, as in a spreadsheet
    expect(cell("c:1:3")).to_be_focused()
    page.keyboard.press("ArrowUp")
    expect(cell("c:0:3")).to_be_focused()
    page.keyboard.type("2")
    page.keyboard.press("Enter")
    cell("v:0:0").click()
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type("stool")
    page.keyboard.press("Tab")  # a new name draws the table again
    expect(cell("v:0:1")).to_be_focused()
    page.get_by_role("button", name="Add decision").click()
    page.keyboard.type("lamp")  # the cursor waits in the new row
    page.keyboard.press("Enter")
    expect(cell("v:3:0")).to_have_value("lamp")

    page.get_by_role("button", name="Formula", exact=True).click()
    source = page.locator("textarea.source")
    expect(source).to_have_value(re.compile("max: 45 stool"), timeout=15000)
    source.fill("max: 3 x + 2 y\nhours: x + y <= 4")
    expect(value(page)).to_have_text("12", timeout=15000)
    page.keyboard.type("\nmore: x <= 3", delay=30)
    expect(value(page)).to_have_text("11", timeout=15000)
    page.keyboard.type("\nlast: y <=", delay=30)
    expect(page.locator("#source-message .notice")).to_be_visible(timeout=15000)
    # An answer that no longer belongs to the text carries no seal.
    expect(page.locator(".seal")).to_have_count(0)
    expect(page.get_by_text("This is the result from before it.")).to_be_visible()
    audit(page, "formula with an error")
    page.get_by_role("button", name="Go to line 4").click()
    chosen = "a => a.value.slice(a.selectionStart, a.selectionEnd)"
    assert source.evaluate(chosen) == "last: y <="
    with page.expect_download() as download:  # also what is not finished yet
        page.keyboard.press("ControlOrMeta+s")
    assert Path(download.value.path()).read_text(encoding="utf8").endswith("last: y <=")
    page.get_by_role("button", name="Table", exact=True).click()
    page.locator(".toast button", has_text="Undo").click()
    expect(source).to_have_value(re.compile("last: y <=$"))


def first_steps(browser):
    """Every example runs without an AI, and work is still there after a reload."""
    for language, names in (
        (None, ("Shift plan", "Deliveries", "Budget", "Routes")),
        ("ja", ("シフト表", "配送", "予算配分", "配送ルート")),
    ):
        page = open_page(browser, language=language)
        for name in names:
            page.locator(".composer ~ .row").get_by_role("button", name=name, exact=True).click()
            page.locator("#plan").click()
            expect(page.locator(".impact .seal")).to_be_visible(timeout=20000)
            expect(page.locator("main h1")).to_have_text(name)
            audit(page, f"example {name}")
            page.locator(".sidebar button", has_text="ホーム" if language else "Home").click()
        expect(page.locator(".entry")).to_have_count(4)
        page.context.close()

    page = open_page(browser)
    page.locator(".tile", has_text="Production plan").click()
    expect(value(page)).to_have_text("4,610", timeout=15000)
    page.get_by_label("chair: Effect per unit").fill("60")
    page.keyboard.press("Tab")
    expect(value(page)).to_have_text("5,450", timeout=15000)
    edited = "5,450"
    page.locator(".sidebar button", has_text="Home").click()
    page.locator(".tile", has_text="Start blank").click()
    page.keyboard.type("lamp")  # the cursor is in the first cell
    page.wait_for_timeout(700)
    page.keyboard.type("s")
    page.keyboard.press("Enter")
    expect(page.locator('[data-cell="v:0:0"]')).to_have_value("lamps")
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type("lanterns")
    with page.expect_download() as download:
        page.keyboard.press("ControlOrMeta+s")
    assert "lanterns" in Path(download.value.path()).read_text(encoding="utf8")
    page.keyboard.press("ControlOrMeta+1")
    page.locator(".tile", has_text="Production plan").click()  # fresh, beside the edited one
    expect(value(page)).to_have_text("4,610", timeout=15000)
    page.locator(".sidebar button", has_text="Home").click()
    expect(page.locator(".entry")).to_have_count(3)
    page.reload()
    page.locator(".entry button", has_text=edited).click()
    expect(value(page)).to_have_text(edited, timeout=15000)
    page.locator(".sidebar button", has_text="Home").click()
    page.get_by_role("button", name="Delete: Production plan").first.click()
    expect(page.locator(".entry")).to_have_count(2)
    page.locator(".toast button", has_text="Undo").click()
    expect(page.locator(".entry")).to_have_count(3)
    audit(page, "home with work")
    page.keyboard.press("ControlOrMeta+k")
    page.keyboard.type("routes")
    expect(page.locator(".palette-list li")).to_have_count(1)
    page.keyboard.press("Enter")
    expect(value(page)).to_have_text("182", timeout=30000)


def app_window(browser):
    """The address of the app changes with every start. The work and the language must not."""
    from eiyaopt.desktop import Host, _serve

    os.environ["EIYAOPT_HOME"] = tempfile.mkdtemp()
    token = "t" * 40
    for start in range(2):
        server, port = _serve(token, Host())
        page = browser.new_context(viewport={"width": 1280, "height": 860}).new_page()
        page.goto(f"http://127.0.0.1:{port}/#token={token}&desktop=1")
        if start == 0:
            page.locator(".tile", has_text="Production plan").click()
            expect(value(page)).to_have_text("4,610", timeout=20000)
            page.locator(".sidebar-foot button").click()
            expect(page.locator("#solve")).to_contain_text("計算する")
            page.wait_for_timeout(500)
        else:
            expect(page.locator("h1").first).to_contain_text("何を決めますか")
            page.locator(".entry button", has_text="4,610").click()
            expect(value(page)).to_have_text("4,610", timeout=20000)
        page.context.close()
        server.should_exit = True


def files(browser):
    page = open_page(browser)
    names = {"cargo.json": "22", "assignment.json": "5", "interval.json": "16"}
    names |= {"resource.json": "1", "production.lp": "1,760", "bakery.eiya": "2,920"}
    for name, expected in names.items():
        page.locator("input[type=file]").set_input_files(ROOT / "examples" / name)
        expect(value(page)).to_have_text(expected, timeout=15000)
    page.reload()
    page.locator(".sidebar button", has_text="Choose the cargo").click()
    expect(value(page)).to_have_text("22", timeout=15000)


def explore(browser):
    """What-if sliders, other plans, and the documents that go to other programs."""
    page = open_page(browser)
    page.locator(".tile", has_text="Production plan").click()
    expect(value(page)).to_have_text("4,610", timeout=15000)
    page.locator(".what-if summary").click()
    slider = page.get_by_label("limit of “paint”")
    slider.focus()
    for _ in range(10):
        page.keyboard.press("ArrowRight")
    expect(page.locator(".what-if output").last).to_contain_text("+", timeout=15000)
    audit(page, "what-if")
    page.get_by_role("button", name="Use this limit").click()
    expect(value(page)).not_to_have_text("4,610", timeout=15000)
    page.keyboard.press("ControlOrMeta+z")
    expect(value(page)).to_have_text("4,610", timeout=15000)

    page.locator(".list button", has_text="Find other plans").click()
    expect(page.locator("dialog .notice").first).to_contain_text("Plan 1", timeout=20000)
    audit(page, "alternatives")
    page.keyboard.press("Escape")

    folder = Path(tempfile.mkdtemp())
    for item, name in (("Excel (.xlsx)", "plan.xlsx"), ("Report (HTML)", "report.html")):
        with page.expect_download() as download:
            page.get_by_role("button", name="Export and share").first.click()
            page.get_by_role("menuitem", name=item).click()
        download.value.save_as(folder / name)
    page.locator("input[type=file]").set_input_files(folder / "plan.xlsx")
    expect(value(page)).to_have_text("4,610", timeout=15000)
    report = page.context.new_page()
    report.goto((folder / "report.html").as_uri())
    expect(report.locator(".hero")).to_have_text("4,610")


def questions(browser):
    """Trade-offs, safety, reasons, a plan in use, a second goal, grids and calendars."""
    page = open_page(browser)
    page.locator(".tile", has_text="Production plan").click()
    expect(value(page)).to_have_text("4,610", timeout=15000)

    page.locator(".list button", has_text="Balance two goals").click()
    expect(page.locator("dialog .plot svg")).to_be_visible(timeout=30000)
    expect(page.locator("dialog")).to_contain_text("A good balance.")
    audit(page, "tradeoff")
    page.locator("dialog input[type=range]").focus()
    page.keyboard.press("End")  # to the right on the curve: all the wood, the best value
    expect(page.locator("dialog")).to_contain_text("4,610 (0)")
    page.locator("dialog").get_by_label("Second goal").select_option("paint")
    expect(page.locator("dialog figcaption")).to_contain_text("paint", timeout=30000)
    page.keyboard.press("Escape")

    page.locator(".list button", has_text="Play it safe").click()
    expect(page.locator("dialog .plot svg")).to_be_visible(timeout=30000)
    audit(page, "safety")
    page.locator("dialog").get_by_role("button", name="5%", exact=True).click()
    expect(page.locator("dialog .plot svg")).to_be_visible(timeout=30000)
    page.locator("dialog").get_by_role("button", name="Take this plan").click()
    expect(value(page)).not_to_have_text("4,610", timeout=15000)
    expect(page.locator(".seal")).to_have_count(0)  # a plan with reserves is not proven best
    page.locator("#solve").click()
    expect(value(page)).to_have_text("4,610", timeout=15000)

    page.get_by_role("button", name="Use this plan").click()
    expect(page.get_by_text("Same as the plan in use.")).to_be_visible()
    page.get_by_role("button", name="shelf", exact=True).click()
    page.locator("dialog").get_by_label("What do you have in mind").fill("0")
    page.locator("dialog").get_by_role("button", name="Find out").click()
    expect(page.locator("dialog .notice")).to_contain_text("worse by", timeout=20000)
    audit(page, "why not")
    page.locator("dialog").get_by_role("button", name="Take this plan").click()
    expect(page.locator(".notice", has_text="differ from the plan in use")).to_be_visible(
        timeout=15000
    )
    page.get_by_role("button", name="Change less").click()
    expect(page.locator("dialog .plot svg")).to_be_visible(timeout=30000)
    audit(page, "few changes")
    page.keyboard.press("Escape")

    page.get_by_role("button", name="Add a second goal").click()
    page.locator("[data-cell='v:0:5']").fill("1")
    page.keyboard.press("Tab")
    expect(page.locator(".points", has_text="goal1")).to_be_visible(timeout=20000)
    audit(page, "second goal")
    page.get_by_role("button", name="Formula").click()
    expect(page.locator("textarea.source")).to_have_value(re.compile("then min within 5%: goal1"))

    page = open_page(browser)
    page.locator(".tile", has_text="Assign people to tasks").click()
    expect(page.locator(".matrix")).to_be_visible(timeout=15000)
    audit(page, "grid")
    page.locator(".matrix .cell").nth(1).click()
    expect(page.locator("dialog .notice")).to_be_visible(timeout=20000)
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Show as a list").click()
    expect(page.locator(".matrix")).to_have_count(0)

    page.evaluate(
        "eiyaopt.openContent('a.eiya', 'max: Anna_Mon + 2 Ben_Tue + Anna_Tue\\nmon: Anna_Mon + Anna_Tue <= 1"
        "\\ntue: Ben_Tue + Anna_Tue <= 1\\nloose: Anna_Mon <= 9\\nbin Anna_Mon, Ben_Tue, Anna_Tue')"
    )
    expect(page.locator(".points", has_text="holds for every plan")).to_be_visible(timeout=15000)
    page.get_by_role("button", name="Show as a grid").click()
    expect(page.locator(".matrix .on")).to_have_count(2)
    with page.expect_download() as download:
        page.get_by_role("button", name="Export and share").first.click()
        page.get_by_role("menuitem", name="Calendar (.ics)").click()
    assert "SUMMARY:Ben" in Path(download.value.path()).read_text(encoding="utf8")


def repair_and_compare(browser):
    page = open_page(browser)
    page.evaluate(
        "eiyaopt.openContent('a.eiya', 'min: x + y\\nneed: x + y >= 10\\nstock: x <= 3\\nmade: y <= 4')"
    )
    expect(page.locator(".chip.bad")).to_be_visible(timeout=15000)
    page.get_by_role("button", name="Suggest what to relax").click()
    page.get_by_role("button", name="Apply all").click()
    expect(value(page)).to_have_text("7", timeout=15000)
    page.get_by_role("button", name="Add to compare").click()
    page.keyboard.press("ControlOrMeta+4")
    page.get_by_role("button", name="Run", exact=True).click()
    expect(page.locator(".plot svg")).to_be_visible(timeout=20000)
    page.locator(".plot svg").focus()
    expect(page.locator(".tooltip")).to_be_visible()
    audit(page, "compare")


def picture(browser):
    """The 3D stage shows the real search, can be enlarged, replayed and exchanged for a chart."""
    page = open_page(browser, picture="3d")
    rng = random.Random(1)
    # Many projects under ten budgets: small, and long enough to watch.
    needs = [[rng.randint(10, 999) for _ in range(150)] for _ in range(10)]
    gains = [sum(row[i] for row in needs) // 10 + rng.randint(0, 500) for i in range(150)]
    side = lambda row: " + ".join(f"{a} x{i}" for i, a in enumerate(row))
    text = f"max: {side(gains)}\n"
    text += "\n".join(f"b{k}: {side(row)} <= {sum(row) // 2}" for k, row in enumerate(needs))
    text += "\nbin " + ", ".join(f"x{i}" for i in range(150))
    # Opening a model starts the search. Pressing the button now could stop it again.
    page.evaluate("text => window.eiyaopt.openContent('hard.eiya', text)", text)
    state = """async () => {
      const s = (await import('/assets/stage.js')).current();
      return s && [s.nodes.size, s.best, s.bound];
    }"""
    if page.evaluate("Boolean(document.createElement('canvas').getContext('webgl2'))"):
        expect(page.locator(".stage canvas")).to_be_visible(timeout=15000)
        for _ in range(150):
            if page.evaluate(state)[0] > 20:
                break
            page.wait_for_timeout(100)
        nodes, best, bound = page.evaluate(state)
        assert nodes > 20 and bound <= best, (nodes, best, bound)  # in minimization units
        page.locator(".stage canvas").focus()
        page.keyboard.press("ArrowLeft")
        audit(page, "stage")
        page.get_by_role("button", name="Fill the window").click()
        expect(page.locator("dialog.theater .stage-value")).to_be_visible()
        audit(page, "theater")
        page.keyboard.press("Escape")
        expect(page.locator("dialog.theater")).to_have_count(0)
        # Stop here. On a fast computer the proof may be complete already, and the same button
        # would start again.
        page.evaluate("""() => {
          const button = document.querySelector(".toolbar #solve");
          if (button.textContent.includes("Stop")) button.click();
        }""")
        expect(page.locator(".segmented", has_text="Plan")).to_be_visible(timeout=20000)
        page.get_by_role("button", name="Replay").first.click()
        page.get_by_role("button", name="Show as a chart").first.click()
        expect(page.locator(".stage")).to_have_count(0)


def ground(browser):
    """Models with functions are edited as formulas, and two decisions have a landscape."""
    page = open_page(browser)
    page.locator(".tile", has_text="Set prices").click()
    expect(value(page)).to_have_text("10,882.69", timeout=15000)
    expect(page.locator("textarea")).to_have_value(re.compile(r"exp\("))
    expect(page.get_by_role("radio", name="Table")).to_have_count(0)
    drawn = page.locator(".surface canvas")
    if page.evaluate("Boolean(document.createElement('canvas').getContext('webgl2'))"):
        expect(drawn).to_have_attribute("aria-label", re.compile("red 37.6"), timeout=10000)
        drawn.focus()
        page.keyboard.press("ArrowLeft")
    audit(page, "landscape")
    page.locator("textarea").fill("max: x log(y) - x^2\nx <= 9\ny <= 8\nz: x + y >= 3\n1 <= y")
    page.locator("#solve").click()
    expect(value(page)).to_have_text("1.081", timeout=15000)


def plans(browser):
    """Plans that are drawn: routes on a map, tasks over time, full boxes."""
    page = open_page(browser)
    page.locator(".span-tile .tile", has_text="Delivery routes").click()
    drawing = page.locator(".picture").first
    expect(value(page)).to_have_text("182", timeout=20000)
    expect(drawing.locator(".place")).to_have_count(13)
    audit(page, "routes")
    route = drawing.locator(".ways button").first
    route.click()
    expect(route).to_have_attribute("aria-pressed", "true")
    expect(drawing.locator("[aria-live]")).to_contain_text("Depot → ")
    assert drawing.locator("circle.dim").count() > 0
    route.click()
    expect(drawing.locator("circle.dim")).to_have_count(0)
    drawing.get_by_role("button", name="Fill the window").click()
    large = page.locator("dialog .picture")
    expect(large.locator(".place")).to_have_count(13)
    audit(page, "large routes")
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).to_have_count(0)
    page.context.close()

    page = open_page(browser, width=390, height=844, language="ja")
    for name, result, parts in (("工場の予定", "300", 15), ("引っ越し", "4", 12)):
        page.evaluate("location.hash = 'home'")
        page.locator(".span-tile .tile", has_text=name).click()
        expect(value(page)).to_have_text(result, timeout=20000)
        expect(page.locator(".picture .segment")).to_have_count(parts)
        audit(page, name)
    page.context.close()


def guided(browser):
    page = open_page(browser)
    page.locator(".tile", has_text="Answer three questions").click()
    page.get_by_role("button", name="Next").click()
    expect(page.locator("dialog .bad")).to_be_visible()
    page.locator("#guide-items").fill("chair 45 USD\ndesk: ７０")
    audit(page, "guide")
    page.get_by_role("button", name="Next").click()
    page.locator("#guide-limits").fill("wood 100\nhours 90")
    page.get_by_role("button", name="Next").click()
    for label, amount in (("wood: coefficient of chair", 2), ("wood: coefficient of desk", 5), ("hours: coefficient of chair", 3),
                          ("hours: coefficient of desk", 2)):  # fmt: skip
        page.get_by_label(label).fill(str(amount))
    audit(page, "guide table")
    page.locator("dialog").get_by_role("button", name="Solve").click()
    expect(value(page)).to_have_text("1,760", timeout=15000)


def assistant(browser):
    page = open_page(browser)
    page.locator(".composer .plain").click()
    page.get_by_role("button", name="Copy and paste with a chat app").click()
    page.locator("#ai-reply").fill("Here you go:\n```\nmax: 2 x\nlimit: x <= 4\n```\nEnjoy!")
    page.get_by_role("button", name="Create model").click()
    expect(value(page)).to_have_text("8", timeout=15000)
    page.locator(".sidebar button", has_text="Settings").click()
    page.get_by_role("button", name="Show how").click()
    page.locator("#client").select_option("claude-code")
    expect(page.locator("pre.code")).to_contain_text("claude mcp add")


DATA = {
    "products.csv": "product,profit,demand\nChair,45,40\nDesk,70,15\nShelf,30,25\n",
    "use.csv": "product,resource,hours\nChair,wood,2\nChair,labour,3\nDesk,wood,5\n"
    "Desk,labour,2\nShelf,wood,1\nShelf,labour,1\n",
    "stock.csv": "resource,available\nwood,100\nlabour,90\n",
}


def autopilot(browser):
    """Files and a sentence in, a proven plan out, with a scripted AI."""
    fake = Fake(reading(questions=["How much wood is there?"]), delay=0.01)
    page = open_page(browser)
    data = [{"name": k, "mimeType": "text/csv", "buffer": v.encode()} for k, v in DATA.items()]
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Add files").click()
    chooser.value.set_files(data)
    expect(page.locator(".file")).to_have_count(3)
    page.locator("#goal").fill("Earn the most. Wood is limited.")
    page.locator(".composer .plain").click()
    dialog = page.locator("dialog")
    dialog.locator("details").evaluate("node => { node.open = true; }")
    dialog.locator("#server-url").fill(fake.url)
    dialog.locator("#server-model").fill("fake")
    audit(page, "choose an AI")
    dialog.locator("details").get_by_role("button", name="Use").click()
    expect(dialog).to_have_count(0)
    audit(page, "composer")
    page.locator("#plan").click()
    page.get_by_label("How much wood is there?").fill("100")
    audit(page, "question")
    page.get_by_role("button", name="Continue").click()
    expect(value(page)).to_have_text("+27%", timeout=30000)
    expect(page.locator(".impact .seal")).to_be_visible()
    page.locator("#by-hand").fill("60")
    expect(page.get_by_text("Saves 52 hours a year.")).to_be_visible()
    audit(page, "plan")
    page.locator("#change").fill("No desks")
    page.get_by_role("button", name="Plan again").click()
    expect(page.locator(".steps")).to_be_visible()
    page.locator(".sidebar button", has_text="Home").click()  # meanwhile, something else
    expect(page.locator(".toast")).to_contain_text("“Weekly production” is ready", timeout=30000)
    page.locator(".toast button", has_text="View").click()
    expect(value(page)).to_have_text("+27%", timeout=30000)
    assert "No desks" in fake.requests[-3]["messages"][1]["content"]
    page.get_by_role("button", name="Open model").click()
    expect(value(page)).to_have_text("2,055")
    page.locator(".sidebar button", has_text="Home").click()
    asked = len(fake.requests)
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Use new data: Weekly production").first.click()
    data[2]["buffer"] = data[2]["buffer"].replace(b"100", b"200")
    chooser.value.set_files(data)
    expect(page.locator(".impact")).to_be_visible(timeout=30000)
    assert len(fake.requests) == asked  # the same recipe, without an AI
    page.set_viewport_size({"width": 375, "height": 800})
    audit(page, "plan 375")
    fake.close()


def every_page(browser):
    for width, scheme in ((375, "light"), (700, "dark"), (1000, "light"), (1440, "dark")):
        touch = width < 840
        language, tile = ("ja", "配送計画") if width in (375, 1440) else (None, "Transport plan")
        page = open_page(
            browser, width=width, color_scheme=scheme, has_touch=touch, language=language
        )
        audit(page, f"home {width}")
        page.locator(".tile", has_text=tile).click()
        expect(value(page)).to_have_text("1,010", timeout=15000)
        audit(page, f"model {width}")
        for route in ("plan", "compare", "connect", "settings"):
            page.evaluate(f"location.hash = '{route}'")
            expect(page.locator("main h1")).to_be_visible()
            audit(page, f"{route} {width}")
        page.context.close()


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for test in (
            editing,
            typing,
            first_steps,
            app_window,
            files,
            explore,
            questions,
            repair_and_compare,
            picture,
            ground,
            plans,
            guided,
            assistant,
            autopilot,
            every_page,
        ):
            test(browser)
            print("ok", test.__name__, flush=True)
        browser.close()
    assert not problems, "\n".join(problems)


if __name__ == "__main__":
    main()
