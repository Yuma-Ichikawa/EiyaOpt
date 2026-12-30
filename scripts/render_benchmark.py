"""Write the measured numbers into the documents, so that nobody copies them by hand."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "benchmarks" / "reports"
NAMES = {"eiyaopt": "EiyaOpt", "highs": "HiGHS", "scip": "SCIP（1 スレッド）", "gurobi": "Gurobi"}


def seconds(row, limit):
    return f"{row['wall']:.1f}" if row["solved"] else f"{limit:.0f} 超"


def percent(row):
    return f"{100 * row['primal_gap']:.2f}%" if row.get("verified") else "—"


def summary_table(report, words):
    head = f"| | {words['solved']} | {words['found']} | {words['gap']} | {words['time']} |"
    lines = [head, "| --- | ---: | ---: | ---: | ---: |"]
    for key, row in report["summary"].items():
        total = row["instances"]
        lines.append(
            f"| {NAMES[key]} | {row['solved']} / {total} | {row['with_solution']} / {total} "
            f"| {100 * row['mean_primal_gap']:.1f}% | {row['shifted_mean_seconds']:.1f} s |"
        )
    return "\n".join(lines)


def detail_table(report):
    solvers = list(report["summary"])
    lines = ["| 問題 | " + " | ".join(f"{NAMES[s]} 秒 | 差" for s in solvers) + " |"]
    lines.append("| --- |" + " ---: | ---: |" * len(solvers))
    for name in dict.fromkeys(r["instance"] for r in report["runs"]):
        cells = []
        for solver in solvers:
            row = next(
                r for r in report["runs"] if (r["instance"], r["solver"]) == (name, solver)
            )
            cells += [seconds(row, report["time_limit"]), percent(row)]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


FAMILIES = {
    "scheduling": ("スケジューリング（ジョブショップ）", "Scheduling (job shop)"),
    "packing": ("詰め込み（ビンパッキング）", "Bin packing"),
    "tour": ("巡回（セールスマン、MTZ 型）", "Tours (TSP, MTZ form)"),
    "cut": ("グラフの分割（最大カット）", "Maximum cut"),
}


def structured_summary(report, column):
    """Proven cases and total time per family. An unproven case counts its full time limit."""
    solvers = list(dict.fromkeys(r["solver"] for r in report["runs"]))
    words = (("問題", "証明", "計"), ("Problem", "proven", "total"))[column]
    lines = [f"| {words[0]} | " + " | ".join(NAMES[s] for s in solvers) + " |"]
    lines.append("| --- |" + " ---: |" * len(solvers))
    for family, names in FAMILIES.items():
        cells = []
        for solver in solvers:
            rows = [r for r in report["runs"] if (r["family"], r["solver"]) == (family, solver)]
            proven = [r for r in rows if r["status"] == "optimal"]
            total = sum(r["wall"] if r in proven else report["time_limit"] for r in rows)
            cells.append(f"{len(proven)} / {len(rows)} {words[1]}（{words[2]} {total:.1f} s）")
        text = f"| {names[column]} | " + " | ".join(cells) + " |"
        lines.append(text.replace("（", " (").replace("）", ")") if column else text)
    return "\n".join(lines)


def structured_detail(report):
    solvers = list(dict.fromkeys(r["solver"] for r in report["runs"]))
    lines = ["| 問題 | " + " | ".join(f"{NAMES[s]} 秒 | 値" for s in solvers) + " |"]
    lines.append("| --- |" + " ---: | ---: |" * len(solvers))
    for case in dict.fromkeys(r["case"] for r in report["runs"]):
        cells = []
        for solver in solvers:
            row = next(r for r in report["runs"] if (r["case"], r["solver"]) == (case, solver))
            done = row["status"] == "optimal"
            value = "—" if row["objective"] is None else f"{row['objective']:,.6g}"
            cells += [
                f"**{row['wall']:.2f}**" if done else f"{report['time_limit']:.0f} 超",
                value,
            ]
        lines.append(f"| {case} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def insert(path: Path, marker: str, text: str):
    source = path.read_text(encoding="utf8")
    block = f"<!-- {marker} -->\n{text}\n<!-- /{marker} -->"
    pattern = rf"<!-- {marker} -->(?:.*?<!-- /{marker} -->)?"
    path.write_text(
        re.sub(pattern, lambda _: block, source, count=1, flags=re.DOTALL), encoding="utf8"
    )


def main():
    holdout = json.loads((REPORTS / "holdout.json").read_text(encoding="utf8"))
    ja = {"solved": "最適性まで証明", "found": "正しい解を取得", "gap": "公式の最良値との差（平均）",
          "time": "時間の平均"}  # fmt: skip
    en = {"solved": "Proven", "found": "Valid solution", "gap": "Mean gap to best known",
          "time": "Mean time"}  # fmt: skip
    structured = json.loads((REPORTS / "structured.json").read_text(encoding="utf8"))
    insert(ROOT / "README.md", "STRUCTURED", structured_summary(structured, 0))
    insert(ROOT / "README.en.md", "STRUCTURED-EN", structured_summary(structured, 1))
    insert(ROOT / "benchmarks/README.md", "STRUCTURED-DETAIL", structured_detail(structured))
    insert(ROOT / "README.md", "BENCHMARK", summary_table(holdout, ja))
    insert(ROOT / "README.en.md", "BENCHMARK-EN", summary_table(holdout, en))
    insert(ROOT / "benchmarks/README.md", "SUMMARY", summary_table(holdout, ja))
    insert(ROOT / "benchmarks/README.md", "DETAIL", detail_table(holdout))


if __name__ == "__main__":
    main()
