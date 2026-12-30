"""Browser acceptance test. Start a local, token-free Studio before running this file."""

import os
import re
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
URL = os.getenv("STUDIO_URL", "http://127.0.0.1:8000/")
AXE = os.getenv("AXE_PATH")  # axe.min.js from the axe-core package, for accessibility rules
problems: list[str] = []


def open_page(browser, *, width=1366, height=900, locale="ja-JP", **options):
    context = browser.new_context(
        viewport={"width": width, "height": height},
        locale=locale,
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
    page.locator(".tile", has_text="生産計画").click()
    expect(value(page)).to_have_text("4,610", timeout=15000)
    # Each edit is solved again without pressing anything.
    page.get_by_label("椅子 の1 あたりの効果").fill("60")
    page.keyboard.press("Tab")
    expect(value(page)).not_to_have_text("4,610", timeout=15000)
    page.keyboard.press("ControlOrMeta+z")
    expect(value(page)).to_have_text("4,610", timeout=15000)

    limit = page.get_by_label("木材 の限度")
    limit.fill("１,０００")  # full-width digits with a separator
    page.keyboard.press("Tab")
    expect(limit).to_have_value("1000")
    limit.fill("abc")
    page.keyboard.press("Tab")
    expect(limit).to_have_attribute("aria-invalid", "true")

    page.get_by_role("button", name="数式", exact=True).click()
    source = page.locator("textarea.source")
    expect(source).to_have_value(re.compile("max: 45 椅子"), timeout=15000)
    source.fill("max: 3 <b>x</b>")
    expect(page.locator("#source-message .notice")).to_contain_text("1 行目", timeout=15000)
    source.fill("# <img src=x onerror=alert(1)>\nmax: 3 x + y\n`<b>注意</b>`: x + y <= 7\nx <= 5")
    expect(value(page)).to_have_text("17", timeout=15000)
    page.get_by_role("button", name="表", exact=True).click()
    page.get_by_role("button", name="条件", exact=True).click()
    expect(page.locator("table").last).to_contain_text("<b>注意</b>")
    page.get_by_role("button", name="図", exact=True).click()
    expect(page.locator(".plot .area")).to_have_count(1)
    audit(page, "region")

    with page.expect_download() as download:
        page.get_by_role("button", name="書き出しと共有").first.click()
        page.get_by_role("menuitem", name="LP 形式").click()
    assert "Maximize" in Path(download.value.path()).read_text(encoding="utf8")


def files(browser):
    page = open_page(browser)
    names = {"cargo.json": "22", "assignment.json": "5", "interval.json": "16"}
    names |= {"resource.json": "1", "production.lp": "1,760", "bakery.eiya": "2,920"}
    for name, expected in names.items():
        page.locator("input[type=file]").set_input_files(ROOT / "examples" / name)
        expect(value(page)).to_have_text(expected, timeout=15000)
    page.reload()
    page.locator(".sidebar button", has_text="積荷").click()
    expect(value(page)).to_have_text("22", timeout=15000)


def explore(browser):
    """What-if sliders, other plans, and the documents that go to other programs."""
    page = open_page(browser)
    page.locator(".tile", has_text="生産計画").click()
    expect(value(page)).to_have_text("4,610", timeout=15000)
    page.locator(".what-if summary").click()
    slider = page.get_by_label("条件「塗装」の限度")
    slider.focus()
    for _ in range(10):
        page.keyboard.press("ArrowRight")
    expect(page.locator(".what-if output").last).to_contain_text("+", timeout=15000)
    audit(page, "what-if")
    page.get_by_role("button", name="この限度にする").click()
    expect(value(page)).not_to_have_text("4,610", timeout=15000)
    page.keyboard.press("ControlOrMeta+z")
    expect(value(page)).to_have_text("4,610", timeout=15000)

    page.get_by_role("button", name="別の案を探す").click()
    expect(page.locator("dialog .notice").first).to_be_visible(timeout=20000)
    audit(page, "alternatives")
    page.keyboard.press("Escape")

    folder = Path(tempfile.mkdtemp())
    for item, name in (("Excel (.xlsx)", "plan.xlsx"), ("レポート (HTML)", "report.html")):
        with page.expect_download() as download:
            page.get_by_role("button", name="書き出しと共有").first.click()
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
        "eiyaopt.openContent('a.eiya', 'min: x + y\\n需要: x + y >= 10\\n在庫: x <= 3\\n生産: y <= 4')"
    )
    expect(page.locator(".chip.bad")).to_be_visible(timeout=15000)
    page.get_by_role("button", name="緩める案を調べる").click()
    page.get_by_role("button", name="すべて適用").click()
    expect(value(page)).to_have_text("7", timeout=15000)
    page.get_by_role("button", name="比較に追加").click()
    page.keyboard.press("ControlOrMeta+3")
    page.get_by_role("button", name="調べる", exact=True).click()
    expect(page.locator(".plot svg")).to_be_visible(timeout=20000)
    page.locator(".plot svg").focus()
    expect(page.locator(".tooltip")).to_be_visible()
    audit(page, "compare")


def guided(browser):
    page = open_page(browser)
    page.locator(".tile", has_text="質問に答えて作る").click()
    page.get_by_role("button", name="次へ").click()
    expect(page.locator("dialog .bad")).to_be_visible()
    page.locator("#guide-items").fill("椅子 45円\n机: ７０")
    audit(page, "guide")
    page.get_by_role("button", name="次へ").click()
    page.locator("#guide-limits").fill("木材 100\n作業時間 90")
    page.get_by_role("button", name="次へ").click()
    for label, amount in (("木材 の 椅子", 2), ("木材 の 机", 5), ("作業時間 の 椅子", 3),
                          ("作業時間 の 机", 2)):  # fmt: skip
        page.get_by_label(f"{label} の係数").fill(str(amount))
    audit(page, "guide table")
    page.locator("dialog").get_by_role("button", name="計算する").click()
    expect(value(page)).to_have_text("1,760", timeout=15000)


def assistant(browser):
    page = open_page(browser, locale="en-US")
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
        page = open_page(browser, width=width, color_scheme=scheme, has_touch=touch)
        audit(page, f"home {width}")
        page.locator(".tile", has_text="配送計画").click()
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
        for test in (editing, files, explore, repair_and_compare, guided, assistant, every_page):
            test(browser)
            print("ok", test.__name__, flush=True)
        browser.close()
    assert not problems, "\n".join(problems)


if __name__ == "__main__":
    main()
