"""Make the pictures of the README from the real Studio, so they never show something else.

    eiyaopt serve &
    python scripts/record_demo.py            # needs playwright, ffmpeg and a token-free Studio

Writes docs/images/{hero,race}.gif and studio-{light,dark}.png.
"""

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "docs" / "images"
URL = os.getenv("STUDIO_URL", "http://127.0.0.1:8000/")
FPS = 20
# A visible pointer. Browsers do not draw one into screenshots.
POINTER = """
const dot = document.createElement('div');
dot.id = 'pointer';
document.documentElement.append(dot);
const sheet = new CSSStyleSheet();
sheet.replaceSync(`#pointer{position:fixed;z-index:99;width:22px;height:22px;margin:-11px;
border-radius:99px;background:rgb(29 29 31/.32);border:2px solid #fff;pointer-events:none;
box-shadow:0 2px 8px rgb(0 0 0/.3);left:-60px;top:0;transition:scale .15s}#pointer.down{scale:.7}`);
document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
document.addEventListener('mousemove', e => {
  dot.style.left = e.clientX + 'px'; dot.style.top = e.clientY + 'px'; }, true);
document.addEventListener('mousedown', () => dot.classList.add('down'), true);
document.addEventListener('mouseup', () => dot.classList.remove('down'), true);
"""


class Film:
    """Screenshots in real time. Frames keep the moment they were taken."""

    def __init__(self, browser, width, height, scheme="light"):
        self.context = browser.new_context(
            viewport={"width": width, "height": height}, color_scheme=scheme, locale="en-US"
        )
        self.page = self.context.new_page()
        self.at = (width * 0.55, height * 0.6)
        self.folder = Path(tempfile.mkdtemp())
        self.frames: list[tuple[Path, float]] = []

    def open(self):
        self.page.goto(URL)
        self.page.wait_for_selector(".span-tile .tile")
        self.page.evaluate(POINTER)

    def shoot(self, seconds, frozen=False):
        """Record for a while. A frozen stretch is one picture that stays on screen."""
        path = self.folder / f"{len(self.frames):05}.png"
        if frozen:
            self.page.screenshot(path=path)
            self.frames.append((path, seconds))
            return
        clock = "performance.now()"
        begin = last = self.page.evaluate(clock)
        while last - begin < 1000 * seconds:
            path = self.folder / f"{len(self.frames):05}.png"
            self.page.screenshot(path=path)
            now = self.page.evaluate(clock)
            self.frames.append((path, max(1 / FPS, (now - last) / 1000)))
            last = now

    def move(self, locator, seconds=0.5):
        box = locator.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + min(box["height"] / 2, 60)
        steps = max(2, round(seconds * 14))
        for i in range(1, steps + 1):
            p = i / steps
            p = p * p * (3 - 2 * p)
            self.page.mouse.move(
                self.at[0] + (x - self.at[0]) * p, self.at[1] + (y - self.at[1]) * p
            )
            path = self.folder / f"{len(self.frames):05}.png"
            self.page.screenshot(path=path)
            self.frames.append((path, seconds / steps))
        self.at = (x, y)

    def click(self, locator, seconds=0.5):
        self.move(locator, seconds)
        self.page.mouse.down()
        self.shoot(0.05)
        self.page.mouse.up()

    def type(self, text, pause=0.06):
        for letter in text:
            self.page.keyboard.type(letter)
            path = self.folder / f"{len(self.frames):05}.png"
            self.page.screenshot(path=path)
            self.frames.append((path, pause))

    def save(self, name, width, colors=160):
        listing = self.folder / "frames.txt"
        lines = [f"file '{path}'\nduration {seconds:.3f}" for path, seconds in self.frames]
        lines.append(f"file '{self.frames[-1][0]}'")
        listing.write_text("\n".join(lines))
        target = IMAGES / name
        graph = (
            f"fps={FPS},scale={width}:-1:flags=lanczos,split[a][b];"
            f"[a]palettegen=max_colors={colors}:stats_mode=diff[p];"
            "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle"
        )
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", listing,
             "-filter_complex", graph, "-loop", "0", target], check=True,
        )  # fmt: skip
        self.context.close()
        length = sum(seconds for _, seconds in self.frames)
        print(f"{target.relative_to(ROOT)}  {length:.1f} s  {target.stat().st_size / 1e6:.1f} MB")


def hero(browser):
    """From the first screen to a proven plan, then a changed limit."""
    film = Film(browser, 1440, 900)
    film.open()
    page = film.page
    film.shoot(3.0)
    film.click(page.locator(".tile", has_text="Production plan"))
    page.wait_for_selector(".hero-value")
    film.shoot(1.6)
    limit = page.get_by_label("wood: Limit")
    film.click(limit, 0.6)
    page.keyboard.press("ControlOrMeta+a")
    film.type("260")
    page.keyboard.press("Tab")
    film.shoot(1.8)
    film.click(page.locator(".what-if summary"), 0.6)
    film.shoot(0.3)
    slider = page.locator(".what-if input[type=range]").first
    film.move(slider, 0.4)
    slider.focus()
    for _ in range(14):
        page.keyboard.press("ArrowRight")
        film.shoot(0.06)
    film.shoot(0.8)
    film.shoot(1.6, frozen=True)
    film.save("hero.gif", 1200)


def hard(browser):
    """A model that needs a real search: progress, certainty and the seal."""
    import eiyaopt

    path = ROOT / "benchmarks" / "structured.py"
    scope = {"__name__": "structured"}
    exec(compile(path.read_text(encoding="utf8"), str(path), "exec"), scope)  # noqa: S102
    problem = scope["suite"]()["jobshop-ft10"][1]()
    problem = problem.model_copy(update={"name": "Ten jobs on ten machines (1963)"})
    film = Film(browser, 1080, 760, "dark")
    film.open()
    page = film.page
    page.evaluate("localStorage.clear()")
    source = eiyaopt.export(problem, "json")
    page.evaluate("text => window.eiyaopt.openContent('jobs.json', text)", source)
    page.wait_for_selector(".toolbar #solve")
    film.shoot(0.6)
    film.click(page.locator("#solve"), 0.4)
    for _ in range(80):
        film.shoot(0.2)
        if page.locator(".seal").count():
            break
    film.shoot(1.2)
    chart = page.get_by_role("button", name="Chart", exact=True)
    film.click(chart, 0.6)
    film.shoot(0.8)
    film.shoot(2.0, frozen=True)
    film.save("race.gif", 1080)


def stills(browser):
    for scheme in ("light", "dark"):
        context = browser.new_context(
            viewport={"width": 1440, "height": 900}, color_scheme=scheme, locale="en-US",
            device_scale_factor=2,
        )  # fmt: skip
        page = context.new_page()
        page.goto(URL)
        page.locator(".tile", has_text="Production plan").click()
        page.wait_for_selector(".seal")
        page.wait_for_timeout(1200)
        page.screenshot(path=IMAGES / f"studio-{scheme}.png")
        context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("only", nargs="*", default=["hero", "hard", "stills"])
    wanted = parser.parse_args().only
    IMAGES.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for scene in (hero, hard, stills):
            if scene.__name__ in wanted:
                scene(browser)
        browser.close()


if __name__ == "__main__":
    main()
