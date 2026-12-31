"""eiyaopt plan: the autopilot on the command line."""

from __future__ import annotations

import json
import sys
import threading

from .. import _worker
from ..schema import Problem, Result
from ..text import number
from . import brains, documents, material
from .agent import Autopilot, Task


def _choice(args) -> brains.Choice:
    if not args.ai:
        choice = brains.load_choice()
        if choice.kind == "none" and brains.claude_ready():
            choice = brains.Choice("claude", "claude-opus-5-6")
        return choice
    if args.ai == "claude":
        return brains.Choice("claude", args.model or "claude-opus-5-6")
    if args.ai.endswith(".gguf"):
        return brains.Choice("local", args.ai)
    return brains.Choice("server", args.model, args.ai)


def plan(args) -> int:
    say = lambda text: print(text, file=sys.stderr)

    def emit(kind, data):
        if kind == "read":
            for t in data["tables"]:
                say(f"  Table {t['name']}: {t['rows']} rows, {', '.join(t['columns'])}")
        elif kind == "thinking":
            steps = {
                "read": "Reading the task",
                "model": "Writing the model",
                "review": "Checking",
            }
            say(f"{steps[data['step']]} ...")
        elif kind == "understood":
            say(f"  {data['understanding']}")
            for i, rule in enumerate(data["rules"], 1):
                say(f"  {i}. {rule}")
        elif kind == "repair":
            say(f"  Correcting: {data['reason']}")
        elif kind == "draft":
            say(f"Draft {data['number']}, to compare the results")
        elif kind == "built":
            s = data["summary"]
            say(f"Solving: {s['variables']} decisions, {s['constraints']} limits ...")

    def run(request, on_progress=None):
        return _worker.handle(request, on_progress, threading.Event())

    goal, tables = material.pasted(args.goal)
    dossier = documents.read([(f.name, f.read_bytes()) for f in args.files])
    dossier.tables += tables
    choice, answers = _choice(args), []
    try:
        brain = brains.connect(choice, lambda s: say(f"Loading {choice.label} ..."))
        while True:
            task = Task(goal, dossier, args.lang, answers=answers, time_limit=args.time_limit)
            task.assume = bool(answers) or not sys.stdin.isatty()
            out = Autopilot(brain, run, emit).solve(task)
            if "questions" not in out:
                break
            for q in out["questions"]:
                answers.append({"question": q, "answer": input(f"{q}\n> ")})
    except brains.BrainError as exc:
        say(str(exc))
        return 1
    if args.output and args.output.suffix == ".xlsx":
        from .. import workbook

        result = Result(**{k: out["result"][k] for k in Result.model_fields})
        problem = Problem.model_validate(out["model"])
        args.output.write_bytes(workbook.write(problem, result, args.lang))
    elif args.output:
        args.output.write_text(
            json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    if args.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        _show(out)
    return 0 if out["result"]["values"] else 3


def _show(out: dict):
    r, impact, unit = out["result"], out["impact"], out["unit"]
    print(f"\n{out['title']}\n{r['explanation']['headline']}")
    if impact and impact["kind"]:
        who = "today's plan" if impact["kind"] == "today" else "a plan made step by step by hand"
        share = f" ({impact['percent']:+.1f}%)" if impact["percent"] is not None else ""
        print(f"Better than {who} by {number(round(impact['gain'], 4))} {unit}{share}")
    print()
    shown = [(k, x) for k, x in r["values"].items() if abs(x) > 1e-9 and "#" not in k]
    for k, x in shown[:60]:
        print(f"  {k} = {number(x)}")
    if len(shown) > 60:
        print(f"  and {len(shown) - 60} more")
    if out["agreed"] is False:
        print("\nIndependent drafts of the model gave different results. Check the rules.")
    if out["summary"]:
        print(f"\n{out['summary']}")
    for title, lines in (
        ("Assumed", out["assumptions"]),
        ("Not reflected in the plan", out["missed"]),
        ("Numbers that are not in your material", out["unfounded"]),
        ("Columns that play no part", out["unused"]),
        ("Please check", out["cautions"]),
    ):
        if lines:
            print(f"\n{title}:")
            print("\n".join(f"  - {x}" for x in lines))
