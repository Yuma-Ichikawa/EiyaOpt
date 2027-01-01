"""Draw docs/images/social.png, the picture that chats and social networks show for a link.

    python scripts/make_social.py   # needs playwright

GitHub takes it from Settings, General, Social preview. There is no other way to upload it.
"""

import re
from pathlib import Path

from playwright.sync_api import sync_playwright

IMAGES = Path(__file__).resolve().parents[1] / "docs" / "images"
WIDTH, HEIGHT = 1280, 640

PAGE = """<!doctype html><meta charset="utf8"><style>
  body {{ margin: 0; width: {width}px; height: {height}px; overflow: hidden; position: relative;
    font-family: -apple-system, "SF Pro Display", "Segoe UI", Inter, sans-serif; color: #1d1d1f;
    background: radial-gradient(900px 620px at 92% -12%, #7276ff55, transparent),
      radial-gradient(760px 480px at 4% -18%, #ff846238, transparent), #f5f5f7; }}
  .banner {{ position: absolute; left: 20px; top: 46px; width: 1240px; }}
  .banner .bg, .banner > g:first-of-type {{ display: none; }}
  p {{ position: absolute; left: 100px; margin: 0; }}
  .what {{ top: 448px; font-size: 38px; font-weight: 600; letter-spacing: -.6px; }}
  .how {{ top: 512px; font-size: 27px; color: #5c5c63; }}
</style>
{banner}
<p class="what">Drop your spreadsheets. Get the best plan, and the proof.</p>
<p class="how">Free software · Mac, Windows, Linux · Python · AI assistants</p>
"""


def main():
    banner = (IMAGES / "banner.svg").read_text(encoding="utf8")
    banner = re.sub(r"<svg ", '<svg class="banner" ', banner, count=1)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT}, color_scheme="light")
        page.set_content(PAGE.format(width=WIDTH, height=HEIGHT, banner=banner))
        page.wait_for_timeout(3500)  # the banner draws itself
        page.screenshot(path=IMAGES / "social.png")
        browser.close()


if __name__ == "__main__":
    main()
