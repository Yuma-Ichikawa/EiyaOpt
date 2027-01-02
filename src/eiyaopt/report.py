"""A result as one HTML file that can be mailed, printed or shown in a notebook."""

from __future__ import annotations

from datetime import datetime
from functools import cache
from html import escape
from pathlib import Path

from .insights import explain, number, picture, rows
from .insights.pictures import drawing
from .schema import Problem, Result
from .text import dump

SITE = "https://yuma-ichikawa.github.io/EiyaOpt/"
_WORDS = {
    "ja": {"plan": "答え", "limits": "条件", "name": "名前", "value": "値", "used": "使用量",
           "limit": "限度", "room": "余裕", "model": "モデル", "made": "作成",
           "optimal": "最適", "feasible": "実行可能", "infeasible": "条件が矛盾",
           "more": "ほか {0} 件", "checked": "元のモデルで検算済み"},
    "en": {"plan": "Plan", "limits": "Limits", "name": "Name", "value": "Value", "used": "Used",
           "limit": "Limit", "room": "Room left", "model": "Model", "made": "Created",
           "optimal": "Optimal", "feasible": "Feasible", "infeasible": "Limits conflict",
           "more": "{0} more", "checked": "Checked against the original model"},
}  # fmt: skip
_STYLE = """
.eiyaopt{font:var(--text-body);color:var(--text);max-width:var(--measure);margin:0 auto;
 padding:var(--space-5);display:grid;gap:var(--space-5)}
.eiyaopt h1{font:var(--text-title1);margin:0}.eiyaopt h2{font:var(--text-headline);margin:0}
.eiyaopt p,.eiyaopt ul{margin:0}.eiyaopt .hero{font:var(--text-hero)}
.eiyaopt .verdict{display:flex;justify-content:space-between;align-items:center;
 gap:var(--space-4)}
.eiyaopt section{display:grid;gap:var(--space-2)}
.eiyaopt table{border-collapse:collapse;width:100%;font:var(--text-footnote)}
.eiyaopt th,.eiyaopt td{padding:var(--space-2);text-align:start;font-weight:inherit;
 border-block-end:var(--hairline) solid var(--line)}
.eiyaopt thead th{font-weight:var(--strong);color:var(--text-2)}
.eiyaopt .n{text-align:end;font-variant-numeric:tabular-nums}
.eiyaopt .chip{font:var(--text-caption);font-weight:var(--strong);justify-self:start;
 padding:var(--space-1) var(--space-2);border-radius:var(--radius-full);
 background:var(--accent-soft);color:var(--accent-text)}
.eiyaopt pre{font:var(--text-code);background:var(--surface-2);padding:var(--space-3);
 border-radius:var(--radius-m);overflow:auto;margin:0}
.eiyaopt footer{font:var(--text-caption);color:var(--text-2)}.eiyaopt footer a{color:inherit}
"""


def _table(heads, body, limit, words):
    cells = "".join(
        f'<th class="{"n" if i else ""}">{escape(h)}</th>' for i, h in enumerate(heads)
    )
    lines = [
        "<tr>"
        + "".join(f'<td class="{"n" if i else ""}">{escape(x)}</td>' for i, x in enumerate(row))
        + "</tr>"
        for row in body[:limit]
    ]
    rest = ""
    if len(body) > limit:
        rest = f"<p>{escape(words['more'].format(len(body) - limit))}</p>"
    return f"<table><thead><tr>{cells}</tr></thead><tbody>{''.join(lines)}</tbody></table>{rest}"


@cache
def _seal() -> str:
    path = Path(__file__).parent / "studio" / "assets" / "seal.svg"
    # Inside HTML the namespace is implied.
    name = 'xmlns="http://www.w3.org/2000/svg"'
    return path.read_text(encoding="utf8").strip().replace(name, 'width="56"', 1)


def fragment(p: Problem, r: Result, lang: str = "en", *, limit: int = 1000, model=True) -> str:
    w = _WORDS["ja" if lang == "ja" else "en"]
    story = explain(p, r, lang)
    parts = [
        f"<h1>{escape(p.name)}</h1>",
        f'<span class="chip">{escape(w.get(r.status, r.status))}</span>',
    ]
    if r.objective is not None:
        seal = _seal() if r.status == "optimal" else ""  # it marks a finished proof only
        value = escape(number(r.objective))
        parts.append(f'<div class="verdict"><p class="hero">{value}</p>{seal}</div>')
    points = "".join(f"<li>{escape(q['text'])}</li>" for q in story["points"])
    parts.append(f"<section><h2>{escape(story['headline'])}</h2><ul>{points}</ul></section>")
    if r.values:
        parts.append(drawing.draw(picture(p, r.values), lang))
        shown = [(k, number(x)) for k, x in r.values.items() if abs(x) > 1e-9]
        parts.append(
            f"<section><h2>{w['plan']}</h2>{_table([w['name'], w['value']], shown, limit, w)}</section>"
        )
        used = [
            (
                q["name"],
                number(q["activity"]),
                f"{q['op']} {number(q['rhs'])}",
                number(q["slack"]),
            )
            for q in rows(p, r.values)
        ]
        if used:
            heads = [w["name"], w["used"], w["limit"], w["room"]]
            parts.append(
                f"<section><h2>{w['limits']}</h2>{_table(heads, used, limit, w)}</section>"
            )
    if model and len(p.variables) * len(p.constraints) <= 20_000:
        parts.append(f"<section><h2>{w['model']}</h2><pre>{escape(dump(p))}</pre></section>")
    made = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    note = f" · {w['checked']}" if r.details.get("verified") else ""
    link = f'<a href="{SITE}" target="_blank" rel="noopener">EiyaOpt</a>'
    parts.append(f"<footer>{link} · {w['made']} {made}{note}</footer>")
    return f'<div class="eiyaopt">{"".join(parts)}</div>'


def page(p: Problem, r: Result, lang: str = "en", *, model: bool = True) -> str:
    """A complete document that loads nothing from the network."""
    tokens = (Path(__file__).parent / "studio" / "assets" / "tokens.css").read_text(
        encoding="utf8"
    )
    return (
        f'<!doctype html><html lang="{"ja" if lang == "ja" else "en"}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "style-src 'unsafe-inline'\">"
        f"<title>{escape(p.name)}</title><style>{tokens}"
        "body{margin:0;background:var(--surface)}"
        f"{_STYLE}{drawing.STYLE}</style></head><body>{fragment(p, r, lang, model=model)}</body></html>"
    )


html = page
