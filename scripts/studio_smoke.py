"""Browser acceptance test. Start a local, token-free Studio before running this file."""

import json
import os
import random
import re
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
URL = os.getenv("STUDIO_URL", "http://127.0.0.1:8000/")
AXE = os.getenv("AXE_PATH")  # axe.min.js from the axe-core package, for accessibility rules
problems: list[str] = []


def open_page(browser, *, width=1366, height=900, language=None, **options):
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
    if language:
        saved = json.dumps({"settings": {"lang": language}})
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

    page.get_by_role("button", name="Find other plans").click()
    expect(page.locator("dialog .notice").first).to_be_visible(timeout=20000)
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
    page.keyboard.press("ControlOrMeta+3")
    page.get_by_role("button", name="Run", exact=True).click()
    expect(page.locator(".plot svg")).to_be_visible(timeout=20000)
    page.locator(".plot svg").focus()
    expect(page.locator(".tooltip")).to_be_visible()
    audit(page, "compare")


def picture(browser):
    """The 3D stage shows the real search, can be enlarged, replayed and exchanged for a chart."""
    page = open_page(browser)
    rng = random.Random(4)
    # Market split: small, and hard for every known method.
    rows = []
    for k in range(4):
        weights = [rng.randint(0, 99) for _ in range(34)]
        left = " + ".join(f"{w} x{i}" for i, w in enumerate(weights))
        rows.append(f"{left} + s{k} - t{k} = {sum(weights) // 2}")
    names = ", ".join(f"x{i}" for i in range(34))
    text = "min: " + " + ".join(f"s{k} + t{k}" for k in range(4))
    text += "\n" + "\n".join(rows) + f"\nbin {names}"
    page.evaluate("text => window.eiyaopt.openContent('hard.eiya', text)", text)
    page.locator("#solve").click()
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
        page.locator(".toolbar #solve").click()  # stop here
        expect(page.locator(".segmented", has_text="Plan")).to_be_visible(timeout=20000)
        page.get_by_role("button", name="Replay").first.click()
        page.get_by_role("button", name="Show as a chart").first.click()
        expect(page.locator(".stage")).to_have_count(0)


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
    page.locator(".tile", has_text="Create with AI").click()
    page.locator("#ai-reply").fill("Here you go:\n```\nmax: 2 x\nlimit: x <= 4\n```\nEnjoy!")
    page.get_by_role("button", name="Create model").click()
    expect(value(page)).to_have_text("8", timeout=15000)
    page.locator(".sidebar button", has_text="Connect AI").click()
    page.locator("#client").select_option("claude-code")
    expect(page.locator("pre.code")).to_contain_text("claude mcp add")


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
        for route in ("compare", "connect", "settings"):
            page.evaluate(f"location.hash = '{route}'")
            expect(page.locator("main h1")).to_be_visible()
            audit(page, f"{route} {width}")
        page.context.close()


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for test in (
            editing,
            files,
            explore,
            repair_and_compare,
            picture,
            guided,
            assistant,
            every_page,
        ):
            test(browser)
            print("ok", test.__name__, flush=True)
        browser.close()
    assert not problems, "\n".join(problems)


if __name__ == "__main__":
    main()
