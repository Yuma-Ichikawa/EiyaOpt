"""Render the application icons from the logo. Needs Pillow, and iconutil for macOS."""

import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).parent
BARS = [
    ("#a3a6ff", [(10, 3), (35, 3), (29, 10), (5, 10)]),
    ("#ffffff", [(8, 14), (29, 14), (23, 21), (3, 21)]),
    ("#c9cbff", [(6, 25), (27, 25), (21, 32), (1, 32)]),
]


def draw(size: int = 1024) -> Image.Image:
    scale = 4
    n = size * scale
    image = Image.new("RGBA", (n, n))
    pen = ImageDraw.Draw(image)
    margin = round(n * 0.098)  # the macOS icon grid leaves this much air
    pen.rounded_rectangle([margin, margin, n - margin, n - margin], round(n * 0.18), "#4548ef")
    unit = n * 0.46 / 36
    left, top = (n - 36 * unit) / 2, (n - 35 * unit) / 2
    for color, points in BARS:
        pen.polygon([(left + x * unit, top + y * unit) for x, y in points], color)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def main():
    image = draw()
    image.resize((256, 256), Image.Resampling.LANCZOS).save(HERE / "icon.png")
    image.save(HERE / "icon.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    if sys.platform == "darwin":
        folder = HERE / "icon.iconset"
        folder.mkdir(exist_ok=True)
        for s in (16, 32, 128, 256, 512):
            for factor, suffix in ((1, ""), (2, "@2x")):
                resized = image.resize((s * factor, s * factor), Image.Resampling.LANCZOS)
                resized.save(folder / f"icon_{s}x{s}{suffix}.png")
        subprocess.run(["iconutil", "-c", "icns", folder, "-o", HERE / "icon.icns"], check=True)
        shutil.rmtree(folder)


if __name__ == "__main__":
    main()
