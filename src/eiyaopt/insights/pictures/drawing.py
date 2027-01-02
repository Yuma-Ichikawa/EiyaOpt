"""The pictures as static SVG and HTML, for reports that are printed, mailed or shown in a cell.

Colors and sizes come from the same tokens as in the Studio. All names are escaped.
"""

from __future__ import annotations

import math
from html import escape

from ..story import number
from .words import describe

_WIDTH, _HEIGHT, _TONES = 720, 400, 8
_TITLES = {
    "trip": ("The round trip", "回る順番"),
    "routes": ("The routes", "配送ルート"),
    "sites": ("Who is served from where", "どこから届けるか"),
    "network": ("The flows", "流れ"),
    "timeline": ("The schedule", "予定表"),
    "boxes": ("What goes where", "割り当て"),
    "flows": ("Who supplies whom", "供給のしかた"),
}
STYLE = """
.eiyaopt .picture svg{display:block;width:100%;height:auto;overflow:visible}
.eiyaopt .picture text{font:var(--text-caption);fill:var(--text);stroke:var(--surface);
 stroke-width:3;paint-order:stroke}
.eiyaopt .lane{display:grid;grid-template-columns:20% 1fr;gap:var(--space-2);align-items:center;
 font:var(--text-footnote)}
.eiyaopt .track{position:relative;display:flex;height:var(--lane);background:var(--surface-2);
 border-radius:var(--space-1);print-color-adjust:exact}
.eiyaopt .part{overflow:hidden;white-space:nowrap;text-align:center;font:var(--text-caption);
 line-height:var(--lane);border-radius:var(--space-1);border-inline-end:var(--stroke) solid
 var(--surface);background:color-mix(in srgb,var(--tone) 32%,var(--surface));
 background-clip:padding-box;print-color-adjust:exact}
"""


def draw(picture: dict | None, lang: str = "en") -> str:
    """A section of HTML, or nothing."""
    if not picture:
        return ""
    ja = lang == "ja"
    body = {"map": _map, "timeline": _timeline, "boxes": _boxes, "flows": _flows}[picture["kind"]]
    title = _TITLES[picture.get("what") or picture["kind"]][ja]
    if picture["kind"] in ("map", "flows"):  # the others consist of text already
        spoken = escape(". ".join([title, *describe(picture)]), quote=True)
        drawn = body(picture, ja).replace(
            'aria-hidden="true"', f'role="img" aria-label="{spoken}"', 1
        )
        return f'<section class="picture"><h2>{title}</h2>{drawn}</section>'
    return f'<section class="picture"><h2>{title}</h2>{body(picture, ja)}</section>'


def _tone(i: int, count: int) -> str:
    return f"var(--chart-{i + 1 if count <= _TONES else 1})"


def _svg(height: float, parts: list[str]) -> str:
    return f'<svg viewBox="0 0 {_WIDTH} {height:.0f}" aria-hidden="true">{"".join(parts)}</svg>'


def _text(x: float, y: float, text: str, anchor: str = "start") -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}">{escape(text)}</text>'


def _map(picture: dict, ja: bool) -> str:
    places, ways = picture["places"], picture.get("ways", [])
    xs, ys = [p["x"] for p in places], [p["y"] for p in places]
    wide, high = max(xs) - min(xs) or 1, max(ys) - min(ys) or 1
    pad = 40
    scale = min((_WIDTH - 2 * pad) / wide, (_HEIGHT - 2 * pad) / high)
    height = high * scale + 2 * pad
    left = (_WIDTH - wide * scale) / 2
    at = [(left + (x - min(xs)) * scale, pad + (y - min(ys)) * scale) for x, y in zip(xs, ys, strict=True)]  # fmt: skip

    def path(points, color, width=2.5):
        d = "L".join(f"{at[i][0]:.1f} {at[i][1]:.1f}" for i in points)
        return f'<path d="M{d}" fill="none" stroke="{color}" stroke-width="{width:.1f}" stroke-linejoin="round"/>'

    parts, color_of = [], {}
    largest = max((line["value"] for line in picture.get("lines", [])), default=1) or 1
    for line in picture.get("lines", []):
        on = line["value"] > 1e-7
        width = 1.5 + 4.5 * line["value"] / largest if on else 1
        parts.append(path([line["from"], line["to"]], "var(--chart-1)" if on else "var(--line)", width))  # fmt: skip
    for g, way in enumerate(ways):
        color = _tone(g, len(ways))
        if "places" in way:
            parts.append(path(way["places"], color))
            color_of |= dict.fromkeys(way["places"], color)
        else:
            parts += [path([way["site"], i], color, 1.5) for i in way["to"]]
            color_of |= dict.fromkeys([way["site"], *way["to"]], color)
    size = 5 if len(places) <= 60 else 3.5
    for i, (place, (x, y)) in enumerate(zip(places, at, strict=True)):
        color = color_of.get(i, "var(--chart-1)")
        look = f'fill="{color}" stroke="var(--surface)" stroke-width="2"'
        if place["role"] in ("depot", "site"):
            look = look.replace(color, "var(--text)") if place["role"] == "depot" else look
            parts.append(f'<rect x="{x - 8:.1f}" y="{y - 8:.1f}" width="16" height="16" rx="4" {look}/>')  # fmt: skip
        elif place["role"] == "closed":
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{size}" fill="var(--surface)" stroke="var(--control-line)"/>')  # fmt: skip
        else:
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{size}" {look}/>')
    if len(places) <= 40:
        parts += [_text(x + 10, y - 6, p["name"]) for p, (x, y) in zip(places, at, strict=True)]
    names = [p["name"] for p in places]
    rows = [
        f"<li><span style=\"color:{_tone(g, len(ways))}\">●</span> "
        + escape(" → ".join(names[i] for i in way["places"]) if "places" in way
                 else f"{names[way['site']]}: " + ("、" if ja else ", ").join(names[i] for i in way["to"]))
        + f" ({number(way['cost'])})</li>"
        for g, way in enumerate(ways)
    ]  # fmt: skip
    return _svg(height, parts) + (f"<ul>{''.join(rows)}</ul>" if rows else "")


def _lane(name: str, parts: list[str], width: float = 100) -> str:
    inside = "".join(parts)
    return f'<div class="lane"><span>{escape(name)}</span><div class="track" style="width:{width:.2f}%">{inside}</div></div>'


def _part(name: str, width: float, color: str, style: str = "") -> str:
    """A bar with its name, if that fits. Lanes are at least 440 pixels wide."""
    needed = sum(12 if c > "\u2e7f" else 7 for c in name) + 6
    shown = escape(name) if needed <= 4.4 * width else ""
    return f'<div class="part" style="--tone:{color};width:{width:.3f}%;{style}" title="{escape(name)}">{shown}</div>'


def _timeline(picture: dict, ja: bool) -> str:
    end = picture["end"] or 1
    groups = list(dict.fromkeys(b["group"] for row in picture["rows"] for b in row["bars"]))
    out = []
    for i, row in enumerate(picture["rows"]):
        parts = [
            _part(
                b["name"] if picture["by"] == "machine" else number(b["end"] - b["start"]),
                100 * (b["end"] - b["start"]) / end,
                _tone(groups.index(b["group"]), len(groups)),
                f"position:absolute;left:{100 * b['start'] / end:.3f}%",
            )
            for b in row["bars"]
        ]
        out.append(_lane(row["name"] or (f"機械 {i + 1}" if ja else f"Machine {i + 1}"), parts))
    last = "終了" if ja else "End"
    return "".join(out) + f"<p>{last}: {number(end)}</p>"


def _boxes(picture: dict, ja: bool) -> str:
    widest = max(b["room"] for b in picture["boxes"])
    out = []
    for box in picture["boxes"]:
        used = math.fsum(x["size"] for x in box["items"])
        parts = [_part(x["name"], 100 * x["size"] / box["room"], "var(--chart-1)") for x in box["items"]]  # fmt: skip
        name = f"{box['name']} ({100 * used / box['room']:.0f}%)"
        out.append(_lane(name, parts, 100 * box["room"] / widest))
    return "".join(out)


def _flows(picture: dict, ja: bool) -> str:
    sources = [(i, s) for i, s in enumerate(picture["sources"]) if s["used"] > 1e-7]
    targets, lines = picture["targets"], picture["lines"]
    got = [math.fsum(x["value"] for x in lines if x["to"] == i) for i in range(len(targets))]
    total = math.fsum(got) or 1
    height = max(240, 28 * max(len(sources), len(targets)))

    def column(sizes):
        gap = min(12, height / (3 * len(sizes)))
        unit, y, out = (height - gap * (len(sizes) - 1)) / total, 0.0, []
        for size in sizes:
            out.append((y, size * unit))
            y += size * unit + gap
        return out

    left, right = column([s["used"] for _, s in sources]), column(got)
    place = {i: k for k, (i, _) in enumerate(sources)}
    a, b = [y for y, _ in left], [y for y, _ in right]
    x0, x1, parts = 180, _WIDTH - 180, []
    for line in sorted(lines, key=lambda q: (q["from"], q["to"])):
        k, i = place[line["from"]], line["to"]
        out = left[k][1] * line["value"] / sources[k][1]["used"]
        into = right[i][1] * line["value"] / got[i]
        y0, y1, mid = a[k] + out / 2, b[i] + into / 2, (x0 + x1) / 2
        a[k], b[i] = a[k] + out, b[i] + into
        parts.append(
            f'<path d="M{x0} {y0:.1f}C{mid} {y0:.1f} {mid} {y1:.1f} {x1} {y1:.1f}" fill="none" '
            f'stroke="var(--chart-1)" stroke-opacity="0.28" stroke-width="{max(1, (out + into) / 2):.1f}"/>'
        )
    for (y, size), (_, s) in zip(left, sources, strict=True):
        parts.append(f'<rect x="{x0 - 8}" y="{y:.1f}" width="8" height="{size:.1f}" rx="2" fill="var(--chart-1)"/>')  # fmt: skip
        parts.append(_text(x0 - 16, y + size / 2 + 4, f"{s['name']} {number(round(s['used'], 2))}", "end"))  # fmt: skip
    for (y, size), t, amount in zip(right, targets, got, strict=True):
        parts.append(f'<rect x="{x1}" y="{y:.1f}" width="8" height="{size:.1f}" rx="2" fill="var(--chart-1)"/>')  # fmt: skip
        parts.append(_text(x1 + 16, y + size / 2 + 4, f"{t['name']} {number(round(amount, 2))}"))
    return _svg(height, parts)
