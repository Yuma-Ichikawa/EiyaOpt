"""Make the pictures of the README from the real Studio, so they never show something else.

    eiyaopt serve &
    python scripts/record_demo.py            # needs playwright, ffmpeg and a token-free Studio

Writes docs/images/{hero,plans,further,ground,tree,cloud}.gif. hero uses the AI chosen in the running Studio.
"""

import argparse
import math
import os
import subprocess
import sys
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

    def begin_here(self):
        """Forget the way to this point: the first frame is what people see while a page loads."""
        self.frames.clear()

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

    def save(self, name, width, colors=160, fps=FPS):
        listing = self.folder / "frames.txt"
        lines = [f"file '{path}'\nduration {seconds:.3f}" for path, seconds in self.frames]
        lines.append(f"file '{self.frames[-1][0]}'")
        listing.write_text("\n".join(lines))
        target = IMAGES / name
        graph = (
            f"fps={fps},scale={width}:-1:flags=lanczos,split[a][b];"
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
    """Files and a sentence in, a proven plan out. Uses the AI chosen in the running Studio."""
    film = Film(browser, 1360, 850)
    film.open()
    page = film.page
    film.shoot(2.6)
    film.click(page.locator(".composer ~ .row button", has_text="Shift plan"))
    # An example brings its recipe along. Words of one's own are read by the AI.
    page.locator("#goal").press_sequentially(" ")
    film.shoot(1.6, frozen=True)
    film.click(page.locator("#plan"))
    started = page.evaluate("performance.now()")
    # The AI needs a minute or two. Show it in fast motion.
    while not page.locator(".plan-page").count():
        path = film.folder / f"{len(film.frames):05}.png"
        page.screenshot(path=path)
        film.frames.append((path, 0.09))
        page.wait_for_timeout(1500)
        if page.locator(".notice.bad").count():
            raise SystemExit(page.locator(".notice.bad").inner_text())
    print(
        f"thinking and solving took {(page.evaluate('performance.now()') - started) / 1000:.0f} s"
    )
    film.shoot(1.4)
    film.click(page.locator("#by-hand"), 0.6)
    film.type("90", 0.12)
    film.shoot(0.6)
    page.mouse.move(600, 500)
    for _ in range(18):
        page.mouse.wheel(0, 16)
        film.shoot(0.04)
    film.shoot(2.4, frozen=True)
    film.save("hero.gif", 1100)


def ground(browser):
    """Two prices, one goal: the landscape of a nonlinear model, turned by hand."""
    film = Film(browser, 1200, 760)
    film.open()
    page = film.page
    page.get_by_role("button", name="sidebar").first.click()
    page.locator(".tile", has_text="Set prices").scroll_into_view_if_needed()
    film.shoot(0.5)
    film.click(page.locator(".tile", has_text="Set prices"))
    page.locator(".surface canvas").wait_for(timeout=20000)
    film.shoot(1.2)
    film.begin_here()
    film.shoot(1.2)
    box = page.locator(".surface").bounding_box()
    x, y = box["x"] + box["width"] * 0.75, box["y"] + box["height"] * 0.55
    page.mouse.move(x, y)
    page.mouse.down()
    for i in range(70):
        swing = math.sin(i / 70 * math.pi)
        page.mouse.move(x - 260 * swing, y - 50 * swing)
        film.shoot(0.04)
    page.mouse.up()
    film.shoot(1.6, frozen=True)
    film.save("ground.gif", 1000, colors=140, fps=16)


def plans(browser):
    """Plans as pictures: routes on a map, then a schedule."""
    film = Film(browser, 1200, 800)
    film.open()
    page = film.page
    page.get_by_role("button", name="sidebar").first.click()
    tile = page.locator(".span-tile .tile", has_text="Delivery routes")
    tile.scroll_into_view_if_needed()
    film.shoot(0.6)
    film.click(tile)
    page.locator(".picture .ways").wait_for(timeout=20000)
    film.shoot(2)
    film.begin_here()
    film.shoot(1.4)
    film.click(page.locator(".picture .ways button").nth(1))
    film.shoot(1.6)
    film.click(page.locator(".picture .ways button").nth(1))
    film.shoot(0.5)
    page.evaluate("location.hash = 'home'")
    tile = page.locator(".span-tile .tile", has_text="Workshop schedule")
    tile.scroll_into_view_if_needed()
    film.shoot(0.6)
    film.click(tile)
    page.locator(".picture .timeline").wait_for(timeout=20000)
    film.shoot(1.0)
    film.move(page.locator(".segment", has_text="Stairs").nth(1))
    film.shoot(1.6, frozen=True)
    film.save("plans.gif", 1000, colors=140, fps=16)


def further(browser):
    """After the answer: two goals on one curve, then the price of being safe."""
    film = Film(browser, 1200, 760)
    film.open()
    page = film.page
    page.get_by_role("button", name="sidebar").first.click()
    page.locator(".tile", has_text="Production plan").click()
    page.locator(".hero-value", has_text="4,610").wait_for(timeout=20000)
    page.locator(".list").scroll_into_view_if_needed()
    page.mouse.move(*film.at)
    film.shoot(1.0)

    def slide(steps: int):
        slider = page.locator("dialog input[type=range]")
        box = slider.bounding_box()
        film.move(slider)
        slider.focus()
        for _ in range(abs(steps)):
            page.keyboard.press("ArrowRight" if steps > 0 else "ArrowLeft")
            now, last = float(slider.input_value()), float(slider.get_attribute("max"))
            page.mouse.move(box["x"] + 8 + (box["width"] - 16) * now / last, box["y"] + 12)
            film.shoot(0.35)

    film.click(page.locator(".list button").nth(0))
    page.locator("dialog .plot svg").wait_for(timeout=30000)
    film.shoot(1.6)
    slide(3)
    slide(-2)
    film.shoot(0.8)
    film.click(page.locator("dialog").get_by_role("button", name="Close"))
    film.shoot(0.4)
    film.click(page.locator(".list button").nth(1))
    page.locator("dialog .plot svg").wait_for(timeout=30000)
    film.shoot(1.8)
    slide(-2)
    film.shoot(0.6)
    film.click(page.locator("dialog").get_by_role("button", name="Take this plan"))
    film.shoot(1.8)
    film.save("further.gif", 1000, colors=140, fps=14)


def watch(browser, name, model, seconds, limit, proof=True):
    """A running search in the full-window 3D view."""
    import eiyaopt

    film = Film(browser, 1080, 720, "dark")
    film.page.add_init_script(
        "localStorage.setItem('eiyaopt-studio', JSON.stringify("
        f"{{settings: {{picture: '3d', time_limit: {limit}, auto: false}}}}))"
    )
    film.open()
    page = film.page
    source = eiyaopt.export(model, "json")
    page.evaluate("text => window.eiyaopt.openContent('model.json', text)", source)
    page.wait_for_selector(".toolbar #solve")
    page.locator("#solve").click()
    page.locator(".stage canvas").wait_for(timeout=20000)
    page.get_by_role("button", name="Fill the window").first.click()
    page.mouse.move(-50, -50)
    film.shoot(1)
    film.begin_here()
    film.shoot(seconds)
    for _ in range(100 if proof else 0):
        if page.locator(".theater .seal").count():
            break
        film.shoot(0.3)
    film.shoot(2.5 if proof else 0.1)
    film.save(name, 800, colors=96, fps=14)


def tree(browser):
    """Branch and cut: choose among 150 projects under ten budgets."""
    sys.path.insert(0, str(ROOT / "benchmarks"))
    from structured import budgets

    model = budgets(150, 10, 1).model_copy(update={"name": "150 projects, ten budgets"})
    watch(browser, "tree.gif", model, 4.5, 30)


def cloud(browser):
    """QQA cuts a graph in two."""
    import random

    from eiyaopt import Model, quicksum

    rng, m = random.Random(7), Model("Split a network")
    size = 480  # too large for a proof, so QQA searches until the end
    x = [m.binary(f"n{i}") for i in range(size)]
    edges = [(i, j) for i in range(size) for j in range(i) if rng.random() < 0.012]
    m.maximize(quicksum(x[i] + x[j] - 2 * x[i] * x[j] for i, j in edges))
    watch(browser, "cloud.gif", m.problem(), 7, 8, proof=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "only", nargs="*", default=["hero", "plans", "further", "ground", "tree", "cloud"]
    )
    wanted = parser.parse_args().only
    IMAGES.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        # The 3D view needs the graphics processor.
        browser = p.chromium.launch(
            args=["--enable-gpu", "--use-angle=metal"] if sys.platform == "darwin" else []
        )
        for scene in (hero, plans, further, ground, tree, cloud):
            if scene.__name__ in wanted:
                scene(browser)
        browser.close()


if __name__ == "__main__":
    main()
