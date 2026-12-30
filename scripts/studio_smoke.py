"""Browser acceptance test. Start a local, token-free Studio before running this file."""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def exercise(page):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("dialog", lambda d: d.accept())
    page.goto(os.getenv("STUDIO_URL", "http://127.0.0.1:8000/"))
    expect(page.locator("#metrics")).to_contain_text("4,900", timeout=15000)
    page.locator("[data-tab=constraints]").click()
    expect(page.locator("#output")).to_contain_text("原材料")
    page.locator("#editor [name=objective]").first.fill("50")
    page.keyboard.press("Control+Enter")
    expect(page.locator("#metrics")).to_contain_text("5,200", timeout=15000)
    page.locator("#history").click()
    page.locator(".choice").last.click()
    expect(page.locator("#metrics")).to_contain_text("4,900")
    page.locator("#add-var").click()
    expect(page.locator("#variables tr")).to_have_count(3)
    for name, expected in [("cargo", 22), ("assignment", 5), ("interval", 16), ("resource", 1)]:
        page.locator("#file").set_input_files(ROOT / "examples" / (name + ".json"))
        expect(page.locator("#title")).not_to_have_text("生産計画の最適化")
        page.locator("#json-view").click()
        with page.expect_response("**/api/solve", timeout=15000) as job:
            page.locator("#run").click()
        assert job.value.json()["objective"] == expected, job.value.text()
        expect(page.locator("#status")).to_contain_text("最適解")
        with page.expect_download() as download:
            page.locator("#download-result").click()
        assert download.value.suggested_filename.endswith(".json")
    page.locator("#source").fill('{"sense":"min","sense":"max"}')
    page.locator("#run").click()
    expect(page.locator("#alert")).to_contain_text("重複")
    page.set_viewport_size({"width": 390, "height": 830})
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    assert not errors, errors


if __name__ == "__main__":
    with sync_playwright() as p:
        browser = p.chromium.launch()
        exercise(browser.new_page(viewport={"width": 1366, "height": 920}))
        browser.close()
