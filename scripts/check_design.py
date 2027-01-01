"""Check the Studio against docs/design-system.md. Exits with 1 and lists every deviation."""

import re
import sys
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[1] / "src/eiyaopt/studio"
ASSETS = STUDIO / "assets"
SPACE = (4, 8, 12, 16, 24, 32, 48, 64)
BREAKPOINTS = {600, 840, 1200}
# Foreground, background and minimum contrast. 4.5 for text, 3 for controls and marks.
PAIRS = [
    *((text, base, 4.5) for text in ("text", "text-2") for base in
      ("bg", "surface", "surface-2", "sidebar-bg", "fill")),
    *(("accent-text", base, 4.5) for base in ("bg", "surface", "accent-soft")),
    ("on-accent", "accent", 4.5),
    ("on-accent", "accent-hover", 3.0),
    *((tone, f"{tone}-soft", 4.5) for tone in ("good", "warn", "bad")),
    ("bad", "fill", 4.5),
    ("control-line", "surface", 3.0),
    ("chart-1", "surface", 3.0),
    ("on-stage", "stage-2", 4.5),
    ("on-stage-2", "stage-2", 4.5),
    *((mark, "stage-2", 3.0) for mark in ("stage-plan", "stage-limit", "stage-open", "stage-branch")),
]  # fmt: skip


def without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m[0]), css, flags=re.DOTALL)


def luminance(color: str) -> float:
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


def blocks(css: str) -> list[dict[str, str]]:
    return [
        dict(re.findall(r"--([\w-]+):\s*([^;]+);", body))
        for body in re.findall(r"\{([^{}]*)\}", css)
    ]


def check_tokens(errors: list[str]):
    css = without_comments((ASSETS / "tokens.css").read_text(encoding="utf8"))
    parts = [b for b in blocks(css) if "bg" in b]
    if len(parts) != 3:
        errors.append("tokens.css: expected one light and two dark definitions")
        return
    light, system_dark, chosen_dark = parts
    if system_dark != chosen_dark:
        errors.append("tokens.css: the two dark definitions differ")
    spaces = [
        float(light[f"space-{i}"].removesuffix("rem")) * 16 for i in range(1, len(SPACE) + 1)
    ]
    if tuple(spaces) != SPACE:
        errors.append(f"tokens.css: spacing scale is {spaces}, expected {SPACE}")
    for name, value in light.items():
        if name.startswith("text-") and (m := re.search(r"([\d.]+)rem/([\d.]+)rem", value)):
            if float(m[2]) * 16 % 4:
                errors.append(f"tokens.css: line height of --{name} is off the 4 px grid")
            if float(m[1]) * 16 < 12:
                errors.append(f"tokens.css: --{name} is smaller than 12 px")
    for label, theme in (("light", light), ("dark", light | chosen_dark)):
        for front, back, minimum in PAIRS:
            ratio = contrast(theme[front], theme[back])
            if ratio < minimum:
                errors.append(f"{label}: --{front} on --{back} is {ratio:.2f}, needs {minimum}")


def check_css(name: str, css: str, defined: set[str], errors: list[str]):
    css = without_comments(css)
    # Two components with one class name override each other.
    owners = re.findall(r"^(\.[\w-]+) \{", css, re.MULTILINE)
    for owner in {x for x in owners if owners.count(x) > 1}:
        errors.append(f"{name}: {owner} is defined twice")
    for number, line in enumerate(css.splitlines(), 1):
        where = f"{name}:{number}"
        if query := re.search(r"@media[^{]*?(\d+)px", line):
            if int(query[1]) not in BREAKPOINTS:
                errors.append(f"{where}: breakpoint {query[1]} px")
            continue
        for value in re.findall(r"(?<![\w.#-])\d*\.?\d+(?:px|rem|em|pt|ms)\b", line):
            errors.append(f"{where}: raw length or duration {value}")
        for value in re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(|oklch\(", line):
            errors.append(f"{where}: raw color {value}")
        for token in re.findall(r"var\(--([\w-]+)", line):
            if token not in defined:
                errors.append(f"{where}: unknown token --{token}")


def check_scripts(errors: list[str]):
    source = (ASSETS / "i18n.js").read_text(encoding="utf8")
    tables = {}
    for code in ("JA", "EN"):
        body = re.search(rf"const {code} = \{{(.*?)\n\}};", source, re.DOTALL)[1]
        body = re.sub(r'"(?:\\.|[^"\\])*"', '""', body)
        keys = re.findall(r"(\w+):", body)
        tables[code] = set(keys)
        for key in {k for k in keys if keys.count(k) > 1}:
            errors.append(f"i18n.js: {key} is defined twice in {code}, and the last one wins")
    for key in tables["JA"] ^ tables["EN"]:
        errors.append(f"i18n.js: {key} is missing in one language")
    used = set()
    for path in ASSETS.glob("*.js"):
        text = path.read_text(encoding="utf8")
        used |= set(re.findall(r'\bt\("(\w+)"', text))
        for bad in re.findall(r"\.(?:innerHTML|outerHTML|insertAdjacentHTML)\b|\beval\(", text):
            errors.append(f"{path.name}: {bad} can turn data into markup")
        for color in re.findall(r'"#[0-9a-f]{6}"', text):
            if path.name != "dom.js":  # the logo keeps its own colors
                errors.append(f"{path.name}: raw color {color}")
    for key in used - tables["JA"]:
        errors.append(f"i18n.js: no text for {key}")


def check_messages(errors: list[str]):
    """Every translated message must still exist in the library."""
    source = "".join(p.read_text(encoding="utf8") for p in STUDIO.parent.rglob("*.py"))
    source = re.sub(r'"\s*\n\s*f?"', "", source)  # adjacent literals form one message
    entries = re.findall(
        r'^  \["((?:[^"\\]|\\.)*)", "', (ASSETS / "messages.js").read_text("utf8"), re.MULTILINE
    )
    for entry in entries:
        for piece in re.split(r"\{\d\}", entry):
            words = piece.strip(" .:,()“”")
            if len(words) > 8 and words not in source:
                errors.append(f"messages.js: no message contains {words!r}")


def main() -> int:
    errors: list[str] = []
    check_tokens(errors)
    tokens = (ASSETS / "tokens.css").read_text(encoding="utf8")
    defined = set(re.findall(r"--([\w-]+):", tokens))
    check_css("app.css", (ASSETS / "app.css").read_text(encoding="utf8"), defined, errors)
    view = (STUDIO / "result-view.html").read_text(encoding="utf8")
    style = re.search(r"<style>(.*?)</style>", view, re.DOTALL)[1]
    check_css("result-view.html", style, defined, errors)
    check_scripts(errors)
    check_messages(errors)
    print("\n".join(errors) or "The Studio follows the design system.")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
