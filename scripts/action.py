"""The step behind action.yml: solve a model, write the summary of the run and its outputs."""

import os
import sys
from pathlib import Path

from eiyaopt import explain, read_problem, solve
from eiyaopt.cli.questions import save
from eiyaopt.insights import number
from eiyaopt.report import SITE


def cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def summary(p, r) -> str:
    story = explain(p, r)
    lines = [f"### {cell(p.name)}", "", f"**{story['headline']}**", ""]
    lines += [f"- {point['text']}" for point in story["points"]]
    shown = [(k, x) for k, x in r.values.items() if abs(x) > 1e-9]
    if shown:
        lines += ["", "| Decision | Value |", "| --- | ---: |"]
        lines += [f"| {cell(k)} | {number(x)} |" for k, x in shown[:100]]
        if len(shown) > 100:
            lines.append(f"| and {len(shown) - 100} more | |")
    lines += ["", f"<sub>Solved with [EiyaOpt]({SITE})</sub>"]
    return "\n".join(lines) + "\n"


def main() -> int:
    p = read_problem(os.environ["MODEL"])
    r = solve(p, time_limit=float(os.environ.get("LIMIT") or 60))
    text = summary(p, r)
    print(text)
    result = Path(os.environ["RUNNER_TEMP"]) / "eiyaopt-result.json"
    save(p, r, result)
    if os.environ.get("OUTPUT") and r.values:
        save(p, r, Path(os.environ["OUTPUT"]))
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf8") as file:
        file.write(text)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf8") as file:
        value = "" if r.objective is None else r.objective
        file.write(f"status={r.status}\nobjective={value}\nresult={result}\n")
    enough = {"optimal": ("optimal",), "feasible": ("optimal", "feasible")}
    wanted = os.environ.get("REQUIRE") or "feasible"
    if wanted in enough and r.status not in enough[wanted]:
        print(f"::error::The plan is {r.status}, but the workflow asks for {wanted}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
