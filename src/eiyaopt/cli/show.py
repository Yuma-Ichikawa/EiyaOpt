"""Answers for a person at a terminal. Color and bars appear only there."""

from __future__ import annotations

import os
import sys

from ..insights import explain, number


def painter():
    """A function that adds color, or one that leaves text alone."""
    if sys.stdout.isatty() and not os.getenv("NO_COLOR"):
        return lambda code, text: f"\033[{code}m{text}\033[0m"
    return lambda code, text: text


def show(problem, r):
    """A plan, its proof and what stands out."""
    paint = painter()
    tty = paint("1", "") != ""

    story = explain(problem, r)
    print(paint("1", problem.name))
    if r.objective is not None:
        tone = {"optimal": "1;97;48;5;160", "feasible": "1;30;43"}.get(r.status, "1")
        label = {"optimal": "Eiya! Proven optimal", "feasible": "Feasible, not proven"}
        seal = " えいや！ " if tty and r.status == "optimal" else ""
        mark = paint(tone, seal) + " Proven optimal" if seal else label.get(r.status, r.status)
        print(f"\n  {paint('1', number(r.objective))}   {mark}")
    print(f"  {story['headline']}\n")
    shown = [(k, x) for k, x in r.values.items() if abs(x) > 1e-9] or list(r.values.items())
    if shown:
        width = min(40, max(len(k) for k, _ in shown[:40]))
        figures = [number(x) for _, x in shown[:40]]
        right = max(map(len, figures))
        top = max(abs(x) for _, x in shown) or 1
        for (k, x), figure in zip(shown, figures, strict=False):
            bar = paint("34", "█" * max(1, round(24 * abs(x) / top))) if tty else ""
            print(f"  {k:<{width}}  {figure:>{right}}  {bar}".rstrip())
        if len(shown) > 40:
            print(f"  and {len(shown) - 40} more. Use --json to see all")
        print()
    for point in story["points"]:
        print(f"  · {point['text']}")
    if hint := r.details.get("hint"):
        print(f"  · {hint}")
    bound = "" if r.bound is None or r.status == "optimal" else f" · bound {number(r.bound)}"
    print(paint("2", f"  {r.status} · {r.engine} · {r.elapsed:.3f} s{bound}"))


def changes(items, most: int = 12):
    """What differs from an earlier plan."""
    if not items:
        print("  Nothing changes.")
        return
    width = min(40, max(len(c["name"]) for c in items[:most]))
    for c in items[:most]:
        print(f"  {c['name']:<{width}}  {number(c['from'])} → {number(c['to'])}")
    if len(items) > most:
        print(f"  and {len(items) - most} more")
