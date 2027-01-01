"""Write the measured numbers into the documents, so that nobody copies them by hand.

Reads benchmarks/reports. Writes the tables in README.md and benchmarks/README.md and the chart
docs/images/proofs.svg.
"""

import itertools
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "benchmarks" / "reports"
NAMES = {"eiyaopt": "EiyaOpt", "highs": "HiGHS", "scip": "SCIP (1 thread)", "gurobi": "Gurobi"}
FAMILIES = {
    "scheduling": "Job shop scheduling",
    "packing": "Bin packing",
    "tour": "Traveling salesman",
    "routes": "Delivery routes",
    "coloring": "Timetables (graph coloring)",
    "balance": "Balancing identical machines",
    "independent": "Choices that exclude each other",
    "location": "Facility location",
    "budgets": "Choosing under several budgets",
    "cut": "Maximum cut",
    "halves": "Splitting into equal halves",
    "products": "Gains and losses for every pair (QUBO)",
    "portfolio": "Portfolios with few positions",
    "regression": "Regression with few variables",
}


def solvers_of(report):
    return list(dict.fromkeys(r["solver"] for r in report["runs"]))


def percent(row):
    return f"{100 * row['primal_gap']:.2f}%" if row.get("verified") else "—"


def summary_table(report):
    lines = [
        "| | Proven | Valid solution | Mean gap to best known | Primal integral | Mean time |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for key, row in report["summary"].items():
        total = row["instances"]
        lines.append(
            f"| {NAMES[key]} | {row['solved']} of {total} | {row['with_solution']} of {total} "
            f"| {100 * row['mean_primal_gap']:.1f}% | {row['primal_integral']:.3f} "
            f"| {row['shifted_mean_seconds']:.1f} s |"
        )
    return "\n".join(lines)


def detail_table(report):
    solvers = solvers_of(report)
    lines = ["| Instance | " + " | ".join(f"{NAMES[s]}, s | gap" for s in solvers) + " |"]
    lines.append("| --- |" + " ---: | ---: |" * len(solvers))
    limit = report["time_limit"]
    for name in dict.fromkeys(r["instance"] for r in report["runs"]):
        cells = []
        for solver in solvers:
            row = next(
                r for r in report["runs"] if (r["instance"], r["solver"]) == (name, solver)
            )
            cells += [f"**{row['wall']:.1f}**" if row["solved"] else f"> {limit:.0f}"]
            cells += [percent(row)]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def structured_summary(report):
    """Proven cases and total time per family. An unproven case counts its full time limit."""
    solvers = solvers_of(report)
    lines = ["| Problem | " + " | ".join(NAMES[s] for s in solvers) + " |"]
    lines.append("| --- |" + " ---: |" * len(solvers))
    limit = report["time_limit"]
    everything = {s: [0, 0, 0.0] for s in solvers}

    def cell(proven, count, seconds):
        text = f"{proven} of {count} in {seconds:.1f} s"
        return f"**{text}**" if proven == count else text

    for family, title in FAMILIES.items():
        cells = []
        for solver in solvers:
            rows = [r for r in report["runs"] if (r["family"], r["solver"]) == (family, solver)]
            if all(r["status"] == "unsupported" for r in rows):
                cells.append("not supported")
                continue
            proven = [r for r in rows if r["status"] == "optimal"]
            total = sum(r["wall"] if r in proven else limit for r in rows)
            for i, x in enumerate((len(proven), len(rows), total)):
                everything[solver][i] += x
            cells.append(cell(len(proven), len(rows), total))
        lines.append(f"| {title} | " + " | ".join(cells) + " |")
    lines.append("| All | " + " | ".join(cell(*everything[s]) for s in solvers) + " |")
    return "\n".join(lines)


def structured_detail(report):
    solvers = solvers_of(report)
    lines = ["| Problem | " + " | ".join(f"{NAMES[s]}, s | value" for s in solvers) + " |"]
    lines.append("| --- |" + " ---: | ---: |" * len(solvers))
    for case in dict.fromkeys(r["case"] for r in report["runs"]):
        cells = []
        for solver in solvers:
            row = next(r for r in report["runs"] if (r["case"], r["solver"]) == (case, solver))
            done = row["status"] == "optimal"
            value = "—" if row["objective"] is None else f"{row['objective']:,.6g}"
            limit = f"> {report['time_limit']:.0f}" if row["status"] != "unsupported" else "—"
            cells += [f"**{row['wall']:.2f}**" if done else limit, value]
        lines.append(f"| {case} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def quadratic_detail(report):
    lines = [
        "| Group | Proven | Best value found | Mean time | Longest |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for group in dict.fromkeys(r["group"] for r in report["runs"]):
        rows = [r for r in report["runs"] if r["group"] == group]
        times = [r["wall"] for r in rows if r["status"] == "optimal"]
        found = sum(r["objective"] == r["best"] for r in rows)
        lines.append(
            f"| {group} | {len(times)} of {len(rows)} | {found} of {len(rows)} "
            f"| {sum(times) / len(times):.2f} s | {max(times):.1f} s |"
        )
    return "\n".join(lines)


def proofs_chart(report) -> str:
    """How many problems are proven after how much time, on a logarithmic axis."""
    solvers = solvers_of(report)
    count = len({r["case"] for r in report["runs"]})
    limit = report["time_limit"]
    width, height, left, right, top, bottom = 960, 400, 56, 170, 76, 52
    low = 0.01
    lacking = [
        f"{NAMES[s]} does not support {n} of them"
        for s in solvers
        if (n := sum(r["solver"] == s and r["status"] == "unsupported" for r in report["runs"]))
    ]
    missing = f". {', '.join(lacking)}" if lacking else ""

    def x(seconds):
        share = math.log(max(low, seconds) / low) / math.log(limit / low)
        return left + share * (width - left - right)

    def y(number):
        return height - bottom - number / count * (height - top - bottom)

    out = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" '
            f'aria-label="Problems proven optimal over time. The table below has the numbers.">'
        ),
        (
            "<style>text{font:13px -apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;"
            "fill:#666}.t{font-size:17px;font-weight:600;fill:#191919}.n{font-size:14px;"
            "font-weight:600;fill:#191919}.g{stroke:#e7e7e7}.b{fill:#fff}"
            "path{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}"
            "circle{stroke:#fff;stroke-width:2}"
            ".s0{stroke:#257de0}.s1{stroke:#f47230}.s2{stroke:#00b894}"
            ".d0{fill:#257de0}.d1{fill:#f47230}.d2{fill:#00b894}"
            "@media(prefers-color-scheme:dark){text{fill:#9c9c9c}.t,.n{fill:#efefef}"
            ".g{stroke:#303030}.b{fill:#191919}circle{stroke:#191919}.s0{stroke:#338ced}"
            ".s1{stroke:#e76624}.s2{stroke:#00a888}.d0{fill:#338ced}.d1{fill:#e76624}"
            ".d2{fill:#00a888}}</style>"
        ),
        f'<rect class="b" width="{width}" height="{height}" rx="20"/>',
        f'<text class="t" x="24" y="34">Problems proven optimal, of {count}</text>',
        f'<text x="24" y="54">Textbook formulations, 8 threads (SCIP: 1), Apple M2{missing}</text>',
    ]
    step = 10 if count > 32 else 6 if count > 12 else 3
    for number in range(0, count + 1, step):
        out.append(
            f'<line class="g" x1="{left}" x2="{width - right}" y1="{y(number):.1f}" '
            f'y2="{y(number):.1f}"/><text x="{left - 10}" y="{y(number) + 4:.1f}" '
            f'text-anchor="end">{number}</text>'
        )
    for tick in (0.01, 0.1, 1, 10):
        label = f"{tick:g} s"
        out.append(
            f'<text x="{x(tick):.1f}" y="{height - 28}" text-anchor="middle">{label}</text>'
        )
    out.append(
        f'<text x="{(left + width - right) / 2}" y="{height - 8}" text-anchor="middle">'
        "Time per problem, logarithmic</text>"
    )
    ends = []
    for i, solver in enumerate(solvers):
        times = sorted(
            r["wall"]
            for r in report["runs"]
            if r["solver"] == solver and r["status"] == "optimal"
        )
        d = f"M{x(low):.1f} {y(0):.1f}"
        for number, seconds in enumerate(times, 1):
            d += f"H{x(seconds):.1f}V{y(number):.1f}"
        d += f"H{x(limit):.1f}"
        out.append(f'<path class="s{i}" d="{d}"/>')
        ends.append([y(len(times)), i, solver, len(times)])
    ends.sort()
    for a, b in itertools.pairwise(ends):
        b.append(max(b[0], (a[4] if len(a) > 4 else a[0]) + 20))
    for at, i, solver, number, *moved in ends:
        out.append(f'<circle class="d{i}" cx="{x(limit):.1f}" cy="{at:.1f}" r="5"/>')
        text = (moved or [at])[0] + 5
        out.append(
            f'<text class="n" x="{x(limit) + 14:.1f}" y="{text:.1f}">'
            f"{NAMES[solver].split(' (')[0]} {number}</text>"
        )
    return "\n".join([*out, "</svg>"]) + "\n"


def insert(path: Path, marker: str, text: str):
    source = path.read_text(encoding="utf8")
    block = f"<!-- {marker} -->\n{text}\n<!-- /{marker} -->"
    pattern = rf"<!-- {marker} -->(?:.*?<!-- /{marker} -->)?"
    changed, found = re.subn(pattern, lambda _: block, source, count=1, flags=re.DOTALL)
    if not found:
        raise SystemExit(f"{path.name}: no marker {marker}")
    path.write_text(changed, encoding="utf8")


def small_table(report):
    solvers, limit = solvers_of(report), report["time_limit"]
    lines = ["| | " + " | ".join(NAMES[s] for s in solvers) + " |"]
    lines.append("| --- |" + " ---: |" * len(solvers))
    for name in dict.fromkeys(r["instance"] for r in report["runs"]):
        times = {
            r["solver"]: r["wall"] if r["solved"] else None
            for r in report["runs"]
            if r["instance"] == name
        }
        best = min(t for t in times.values() if t is not None)
        cells = [
            f"not in {limit:.0f} s"
            if t is None
            else f"**{t:.2f} s**"
            if t == best
            else f"{t:.1f} s"
            for t in (times[s] for s in solvers)
        ]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def overview_table(structured, quadratic, nonlinear, holdout):
    """One row per collection: how many problems each solver proves within the limit."""

    def proven(report, solver):
        rows = [
            r
            for r in report["runs"]
            if r["solver"] == solver and r.get("status") != "unsupported"
        ]
        return sum(r.get("solved", r.get("status") == "optimal") for r in rows), len(rows)

    def curved(solver):
        rows = [r for r in nonlinear["rows"] if r["solver"].startswith(solver)]
        rows = [r for r in rows if r["solver"] == rows[0]["solver"]]
        return sum(r["outcome"] == "proven" for r in rows), len(rows)

    exact = sum(
        r["status"] == "optimal" and r["objective"] == r["best"] for r in quadratic["runs"]
    )
    solvers = ("eiyaopt", "highs", "scip")
    biqmac = "[Biq Mac Library](https://biqmac.aau.at/biqmaclib.html)"
    minlplib, miplib = (
        "[MINLPLib](https://www.minlplib.org/)",
        "[MIPLIB 2017](https://miplib.zib.de/)",
    )
    table = [
        (
            f"Everyday problems in textbook form, {structured['time_limit']:.0f} s",
            [proven(structured, s) for s in solvers],
        ),
        (
            f"Products of yes/no decisions ({biqmac}), {quadratic['time_limit']} s",
            [(exact, len(quadratic["runs"])), "not run", "not run"],
        ),
        (
            f"Curved goals and limits ({minlplib}), {nonlinear['time']} s",
            [curved("eiyaopt"), "not supported", curved("scip")],
        ),
        (
            f"General integer programs ({miplib}), {holdout['time_limit']:.0f} s",
            [proven(holdout, s) for s in solvers],
        ),
    ]
    lines = ["| | " + " | ".join(NAMES[s] for s in solvers) + " |", "| --- |" + " ---: |" * 3]
    for title, cells in table:
        best = max(c[0] for c in cells if isinstance(c, tuple))
        shown = [
            c if isinstance(c, str) else f"**{c[0]} of {c[1]}**" if c[0] == best
            else f"{c[0]} of {c[1]}" for c in cells
        ]  # fmt: skip
        lines.append(f"| {title} | " + " | ".join(shown) + " |")
    return "\n".join(lines)


def main():
    structured = json.loads((REPORTS / "structured.json").read_text(encoding="utf8"))
    holdout = json.loads((REPORTS / "holdout.json").read_text(encoding="utf8"))
    small = json.loads((REPORTS / "small.json").read_text(encoding="utf8"))
    quadratic = json.loads((REPORTS / "quadratic.json").read_text(encoding="utf8"))
    nonlinear = json.loads((REPORTS / "nonlinear.json").read_text(encoding="utf8"))
    front, detail = ROOT / "README.md", ROOT / "benchmarks" / "README.md"
    insert(front, "OVERVIEW", overview_table(structured, quadratic, nonlinear, holdout))
    insert(detail, "QUADRATIC", quadratic_detail(quadratic))
    insert(detail, "SMALL", small_table(small))
    insert(front, "STRUCTURED", structured_summary(structured))
    insert(detail, "STRUCTURED-DETAIL", structured_detail(structured))
    insert(detail, "SUMMARY", summary_table(holdout))
    insert(detail, "DETAIL", detail_table(holdout))
    chart = ROOT / "docs" / "images" / "proofs.svg"
    chart.write_text(proofs_chart(structured), encoding="utf8")


if __name__ == "__main__":
    main()
