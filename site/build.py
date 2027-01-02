"""Build the website: python site/build.py OUTPUT. It needs nothing but EiyaOpt itself.

Every example is solved here, so the pages show what the current version really answers. The pages
have no scripts, no cookies and load nothing from other servers.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(Path(__file__).parent), str(ROOT / "src")]
from texts import EXAMPLES, WORDS

from eiyaopt import Problem, __version__, solve
from eiyaopt.export import export
from eiyaopt.insights import explain, number, picture
from eiyaopt.insights.pictures import drawing
from eiyaopt.templates import catalog

BASE = "https://yuma-ichikawa.github.io/EiyaOpt/"
HUB = "https://github.com/Yuma-Ichikawa/EiyaOpt"
FILES = f"{HUB}/releases/latest/download/"
COLAB = "https://colab.research.google.com/github/Yuma-Ichikawa/EiyaOpt/blob/main/examples/first-steps.ipynb"
STUDIO = ROOT / "src/eiyaopt/studio/assets"
TINTS = {"routes": 4, "schedule": 7, "shifts": 3, "packing": 2, "production": 2, "budget": 5,
         "assignment": 4, "transport": 3, "blend": 6, "facility": 7, "portfolio": 8, "pricing": 1}  # fmt: skip
SYMBOLS = dict(
    re.findall(r'^  (\w+): "(M[^"]+)"', (STUDIO / "dom.js").read_text("utf8"), re.MULTILINE)
)
LOGO = (
    '<svg viewBox="0 0 36 36" aria-hidden="true"><path fill="#7276ff" d="M10 3H35L29 10H5Z"/>'
    '<path fill="#4548ef" d="M8 14H29L23 21H3Z"/><path fill="#2427ae" d="M6 25H27L21 32H1Z"/></svg>'
)


def symbol(name: str, tint: int) -> str:
    return (
        f'<span class="symbol" style="background:var(--tint-{tint})">'
        f'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="{SYMBOLS[name]}"/></svg></span>'
    )


def address(lang: str, page: str = "") -> str:
    return BASE + ("ja/" if lang == "ja" else "") + page


class Page:
    """One page in one language. `page` is its path below the language, such as routes/."""

    def __init__(self, lang: str, page: str = ""):
        self.lang, self.page, self.w = lang, page, WORDS[lang]
        depth = page.count("/") + (lang == "ja")
        self.root = "../" * depth or "./"
        self.home = "../" * page.count("/") or "./"

    def write(self, out: Path, title: str, description: str, body: str, data: dict):
        w, other = self.w, "en" if self.lang == "ja" else "ja"
        here = address(self.lang, self.page)
        swap = self.root + ("ja/" if other == "ja" else "") + self.page
        links = "".join(
            f'<a class="section" href="{self.home}#{k}">{escape(w[k])}</a>'
            for k in ("examples", "proof", "developers", "questions")
        )
        alternates = "".join(
            f'<link rel="alternate" hreflang="{code}" href="{address(lang, self.page)}">'
            for code, lang in (("en", "en"), ("ja", "ja"), ("x-default", "en"))
        )
        facts = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
        text = f"""<!doctype html>
<html lang="{self.lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self'; style-src 'self' 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{escape(title)}</title>
<meta name="description" content="{escape(description)}">
<link rel="canonical" href="{here}">{alternates}
<meta property="og:type" content="website"><meta property="og:site_name" content="EiyaOpt">
<meta property="og:title" content="{escape(title)}"><meta property="og:description" content="{escape(description)}">
<meta property="og:url" content="{here}"><meta property="og:image" content="{BASE}images/social.png">
<meta property="og:image:width" content="1280"><meta property="og:image:height" content="640">
<meta property="og:locale" content="{"ja_JP" if self.lang == "ja" else "en_US"}">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="{self.root}icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="{self.root}tokens.css"><link rel="stylesheet" href="{self.root}style.css">
<script type="application/ld+json">{facts}</script>
</head>
<body>
<a class="skip" href="#content">{escape(w["skip"])}</a>
<header class="top"><div class="wide"><a class="brand" href="{self.home}">{LOGO}EiyaOpt</a>{links}
<a href="{HUB}">GitHub</a><a href="{swap}" lang="{other}" hreflang="{other}">{w["switch"]}</a></div></header>
<main class="wide" id="content">{body}</main>
<footer><div class="wide"><span>© Yuma Ichikawa</span><a href="{HUB}">{escape(w["source"])}</a>
<a href="{HUB}/releases">{escape(w["release"])}</a><a href="{HUB}/blob/main/LICENSE">{escape(w["license"])}</a>
<a href="{HUB}#cite">{escape(w["papers"])}</a><a href="{HUB}/issues/new/choose">{escape(w["problem"])}</a></div></footer>
</body>
</html>
"""
        path = out / ("ja" if self.lang == "ja" else "") / self.page / "index.html"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf8")


def section(ident: str, title: str, lead: str, body: str) -> str:
    return (
        f'<section id="{ident}"><div class="section-head"><h2>{escape(title)}</h2>'
        f'<p class="lead">{escape(lead)}</p></div>{body}</section>'
    )


def measured(lang: str) -> str:
    """The overview of the README, which is made from the reports of the benchmarks."""
    readme = (ROOT / "README.md").read_text(encoding="utf8")
    lines = re.search(r"<!-- OVERVIEW -->\n(.*?)\n<!-- /OVERVIEW -->", readme, re.DOTALL)[
        1
    ].splitlines()
    ja = {
        "Everyday problems in textbook form, 20 s": "身近な問題（教科書どおりの式）、20 秒",
        "Products of yes/no decisions": "「する / しない」の積",
        "Curved goals and limits": "曲がった目標と条件",
        "General integer programs": "一般的な整数計画",
        "not supported": "非対応", "not run": "未測定",
    }  # fmt: skip

    def cell(text: str) -> str:
        text = escape(re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", text.strip()))
        if lang == "ja":
            for a, b in ja.items():
                text = text.replace(a, b)
            text = re.sub(r"(\d+) of (\d+)", r"\2 問中 \1 問", text)
            text = re.sub(r"(\d+) s$", r"\1 秒", text)
        return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)

    rows = [[cell(x) for x in line.strip("|").split("|")] for line in lines if "---" not in line]
    rows[0][0] = escape(WORDS[lang]["measure"])
    if len(rows) != 5 or any(len(r) != 4 for r in rows):
        raise SystemExit("The overview in the README has another shape now")
    head = "".join(
        f'<th{" class=n" if i else ""} scope="col">{x}</th>' for i, x in enumerate(rows[0])
    )
    body = "".join(
        f'<tr><th scope="row">{r[0]}</th>'
        + "".join(f'<td class="n">{x}</td>' for x in r[1:])
        + "</tr>"
        for r in rows[1:]
    )
    return f'<div class="scroll" tabindex="0" role="region" aria-label="{escape(WORDS[lang]["proof_title"])}"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def tiles(page: Page, items: list[dict], skip: str = "") -> str:
    up = page.home
    return '<div class="grid three">' + "".join(
        f'<a class="card" href="{up}{x["id"]}/">{symbol(x["symbol"], TINTS[x["id"]])}'
        f'<h3>{escape(EXAMPLES[page.lang][x["id"]]["title"])}</h3>'
        f'<p class="footnote secondary">{escape(x["summary"])}</p></a>'
        for x in items if x["id"] != skip
    ) + "</div>"  # fmt: skip


def front(out: Path, lang: str, items: list[dict]):
    page, w = Page(lang), WORDS[lang]
    get = (
        f'<a class="button primary" href="{FILES}EiyaOpt-mac-apple-silicon.dmg">{escape(w["mac"])}</a>'
        f'<a class="button primary" href="{FILES}EiyaOpt-windows-setup.exe">{escape(w["windows"])}</a>'
        f'<a class="button" href="{FILES}EiyaOpt-mac-intel.dmg">{escape(w["intel"])}</a>'
    )
    film = (
        f'<picture><source media="(prefers-reduced-motion: reduce)" srcset="{page.root}images/hero-still.png">'
        f'<img class="film" src="{page.root}images/hero.gif" width="1100" height="688" alt="{escape(w["film"])}"></picture>'
    )
    steps = "".join(
        f'<li class="card"><span class="step" aria-hidden="true">{i}</span><h2 class="small">{escape(a)}</h2><p class="secondary">{escape(b)}</p></li>'
        for i, (a, b) in enumerate(w["steps"], 1)
    )
    code = (
        'from eiyaopt import Model\n\nm = Model("Weekly production")\n'
        'chair, desk = m.integer("chair", ub=100), m.integer("desk", ub=100)\n'
        'm.add(2 * chair + 5 * desk <= 100, "wood")\nm.add(3 * chair + 2 * desk <= 90, "labor")\n'
        "m.maximize(45 * chair + 70 * desk)\n\nplan = m.solve()\n"
        "print(plan.status, plan.objective)  # optimal 1760"
    )
    questions = "".join(
        f"<details><summary>{escape(q)}</summary><p>{escape(a)}</p></details>"
        for q, a in w["faq"]
    )
    body = (
        f'<section class="hero"><h1>{escape(w["tagline"])}</h1><p class="lead">{escape(w["lead"])}</p>'
        f'<div class="row" id="download">{get}</div><pre><code>pip install "eiyaopt[studio]"</code></pre>'
        f'<p class="footnote secondary">{escape(w["unsigned"])}</p>{film}</section>'
        f'<ol class="grid three">{steps}</ol>'
        + section("examples", w["examples_title"], w["examples_lead"], tiles(page, items))
        + section("proof", w["proof_title"], w["proof_lead"], measured(lang)
                  + f'<p class="secondary">{escape(w["proof_honest"])} <a href="{HUB}/blob/main/benchmarks/README.md">{escape(w["proof_more"])}</a></p>')
        + section("developers", w["dev_title"], w["dev_lead"], f'<pre tabindex="0"><code>{escape(code)}</code></pre>'
                  f'<div class="row"><a class="button" href="{HUB}#documentation">{escape(w["dev_more"])}</a><a class="button" href="{COLAB}">{escape(w["colab"])}</a></div>')
        + f'<section id="questions"><div class="section-head"><h2>{escape(w["questions"])}</h2></div>{questions}</section>'
    )  # fmt: skip
    data = {
        "@context": "https://schema.org", "@type": "SoftwareApplication", "name": "EiyaOpt",
        "description": w["description"], "url": address(lang), "image": f"{BASE}images/social.png",
        "applicationCategory": "BusinessApplication", "operatingSystem": "macOS, Windows, Linux",
        "softwareVersion": __version__, "downloadUrl": f"{HUB}/releases/latest",
        "license": f"{HUB}/blob/main/LICENSE", "inLanguage": ["en", "ja"],
        "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
        "author": {"@type": "Person", "name": "Yuma Ichikawa", "url": "https://github.com/Yuma-Ichikawa"},
    }  # fmt: skip
    page.write(out, w["home"], w["description"], body, data)


def table(p: Problem, values: dict, w: dict) -> str:
    """The plan as people read it: a grid for two keys, a list for everything else."""
    kinds = {v.name: v.kind for v in p.variables}
    cells = {k: m.groups() for k in values if (m := re.fullmatch(r"\w+\[([^,]+),([^,]+)\]", k))}
    if len(cells) == len(values) and all(kinds[k] == "binary" for k in cells):
        rows, columns = (list(dict.fromkeys(c[i] for c in cells.values())) for i in (0, 1))
        on = {c for k, c in cells.items() if values[k] > 0.5}
        head = "".join(f'<th scope="col">{escape(c)}</th>' for c in columns)
        lines = "".join(
            f'<tr><th scope="row">{escape(r)}</th>'
            + "".join(f'<td class="on">✓<span hidden>{w["yes"]}</span></td>' if (r, c) in on else "<td></td>" for c in columns)
            + "</tr>"
            for r in rows
        )  # fmt: skip
        return f'<div class="scroll" tabindex="0" role="region" aria-label="{escape(w["plan"])}"><table class="grid-plan"><thead><tr><td></td>{head}</tr></thead><tbody>{lines}</tbody></table></div>'
    hidden = {d.variable for d in p.definitions}
    lines = "".join(
        f'<tr><th scope="row">{escape(k)}</th><td class="n">{w["yes"] if kinds[k] == "binary" else number(round(x, 4))}</td></tr>'
        for k, x in values.items()
        if abs(x) > 1e-9 and k not in hidden
    )
    return (
        f'<div class="scroll" tabindex="0" role="region" aria-label="{escape(w["plan"])}"><table><thead><tr><th scope="col">{w["name"]}</th><th scope="col" class="n">{w["value"]}</th></tr></thead>'
        f"<tbody>{lines}</tbody></table></div>"
    )


def example(out: Path, lang: str, item: dict, items: list[dict]):
    ident = item["id"]
    page, w, x = Page(lang, f"{ident}/"), WORDS[lang], EXAMPLES[lang][ident]
    p = Problem.model_validate(item["model"])
    r = solve(p, time_limit=30)
    if r.status != "optimal":
        raise SystemExit(f"{ident} was not proven: {r.status}")
    text = export(p, "text").strip()
    name = f"{ident}-ja.eiya" if lang == "ja" else f"{ident}.eiya"
    (out / "models").mkdir(exist_ok=True)
    (out / "models" / name).write_text(text + "\n", encoding="utf8")
    lines = [
        line if len(line) <= 150 else line[:150].rsplit(" + ", 1)[0] + " + …"
        for line in text.splitlines()
    ]
    short = lines if len(lines) <= 18 else [*lines[:12], "…"]
    whole = ""
    if short is not lines:
        whole = w["whole"].format(len(p.variables), len(p.constraints))
        whole = f'<p class="footnote secondary">{escape(whole)}</p>'
    drawn = drawing.draw(picture(p, r.values), lang)
    plan = drawn or f"<h2>{escape(w['plan'])}</h2>{table(p, r.values, w)}"
    title, story = x["title"], explain(p, r, lang)
    body = (
        f'<section class="section-head"><h1>{escape(title)}</h1><p class="lead">{escape(x["about"])}</p></section>'
        '<div class="article"><div class="grid">'
        f'<section class="card"><h2>{escape(w["answer"])}</h2><div class="answer"><p class="value">{escape(number(round(r.objective, 2)))}</p>'
        f'<img class="seal" src="{page.root}seal.svg" width="56" height="56" alt="{escape(w["proven"])}"></div>'
        f"<p><b>{escape(story['headline'])}</b></p>{plan}</section>"
        f'<section class="card"><h2>{escape(w["written"])}</h2><pre tabindex="0"><code>{escape(chr(10).join(short))}</code></pre>'
        f"{whole}</section></div>"
        f'<div class="grid"><section class="card"><h2>{escape(w["hard"])}</h2><p>{escape(x["hard"])}</p></section>'
        f'<section class="card"><h2>{escape(w["change"])}</h2><ul class="bullets">{"".join(f"<li><span>{escape(c)}</span></li>" for c in x["change"])}</ul></section>'
        f'<section class="card"><h2>{escape(w["try"])}</h2><p>{escape(w["try_app"].format(item["title"]))}</p>'
        f'<div class="row"><a class="button primary" href="{page.home}#download">{escape(w["start"])}</a><a class="button" href="{page.root}models/{name}" download>{escape(w["file"])}</a></div>'
        f'<p>{escape(w["try_terminal"])}</p><pre tabindex="0"><code>pip install eiyaopt\neiya {name}</code></pre></section>'
        f'<p class="footnote secondary">{escape(w["also"].format(x["terms"]))} {escape(w["made"].format(__version__))}</p></div></div>'
        f'<section><div class="section-head"><h2>{escape(w["others"])}</h2></div>{tiles(page, items, ident)}</section>'
    )  # fmt: skip
    data = {
        "@context": "https://schema.org", "@type": "TechArticle", "headline": title,
        "description": x["about"], "inLanguage": lang, "url": address(lang, page.page),
        "image": f"{BASE}images/social.png", "keywords": x["terms"],
        "author": {"@type": "Person", "name": "Yuma Ichikawa"},
        "isPartOf": {"@type": "WebSite", "name": "EiyaOpt", "url": BASE},
    }  # fmt: skip
    about = x["about"]
    page.write(
        out,
        f"{title} | EiyaOpt",
        about if len(about) < 170 else about[:165].rsplit(" ", 1)[0] + " …",
        body,
        data,
    )


def build(out: Path):
    shutil.rmtree(out, ignore_errors=True)
    (out / "images").mkdir(parents=True)
    shutil.copy(Path(__file__).with_name("style.css"), out)
    for name in ("tokens.css", "seal.svg", "icon.svg"):
        shutil.copy(STUDIO / name, out)
    for name in ("social.png", "hero.gif", "hero-still.png"):
        shutil.copy(ROOT / "docs/images" / name, out / "images")
    pages = []
    for lang in ("en", "ja"):
        items = catalog(lang, large=True)
        if {x["id"] for x in items} != EXAMPLES[lang].keys():
            raise SystemExit("site/texts.py and the examples of the Studio differ")
        front(out, lang, items)
        for item in items:
            example(out, lang, item, items)
        pages += [address(lang), *(address(lang, f"{x['id']}/") for x in items)]
    listed = "".join(f"<url><loc>{x}</loc></url>" for x in pages)
    (out / "sitemap.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{listed}</urlset>',
        encoding="utf8",
    )
    shutil.copy(ROOT / "src/eiyaopt/assistant.md", out / "llms.txt")
    (out / ".nojekyll").touch()
    print(f"{len(pages)} pages in {out}")


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "_site").resolve())
