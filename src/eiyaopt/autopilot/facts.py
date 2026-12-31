"""The result in words, and the numbers a text may contain."""

from __future__ import annotations

import math
import re


def numbers(text: str) -> set[float]:
    """Numbers in a text. Small ones are left out: they count things."""
    out = set()
    for x in re.findall(r"\d[\d,]*(?:\.\d+)?", text):
        v = float(x.replace(",", ""))
        if v > 12 or v != int(v):
            out |= {v}
    return out


def _show(x) -> str:
    if x is None:
        return "unknown"
    x = 0.0 if abs(x) < 1e-9 else x
    return f"{x:,.0f}" if abs(x - round(x)) < 1e-6 else f"{x:,.2f}"


def report(built: dict, result: dict, impact: dict | None, unit: str) -> str:
    """The facts for the review, in words."""
    lines = [f"Status: {result['status']}"]
    if result["values"]:
        lines.append(f"Value of the goal: {_show(result['objective'])} {unit}".rstrip())
        shown = [(k, x) for k, x in result["values"].items() if abs(x) > 1e-6 and "#" not in k]
        lines.append(f"Plan ({len(shown)} entries that are not zero):")
        lines += [f"- {k} = {_show(x)}" for k, x in shown[:80]]
        if len(shown) > 80:
            lines.append(f"- and {len(shown) - 80} more")
        tight = [c["name"] for c in result["constraints"] if c["binding"]]
        if tight:
            lines.append("Used up completely: " + ", ".join(tight[:12]))
    else:
        for c in result.get("changes", [])[:8]:
            lines.append(
                f"Possible if {c['constraint']} changes from {_show(c['from'])} to {_show(c['to'])}"
            )
    if impact and impact["kind"]:
        who = "Today's plan" if impact["kind"] == "today" else "A plan made step by step by hand"
        lines.append(f"{who}: {_show(impact['before'])} {unit}".rstrip())
        lines.append(f"Improvement: {_show(impact['gain'])}")
        if impact["percent"] is not None and math.isfinite(impact["percent"]):
            lines.append(
                f"Improvement in percent: {impact['percent']:.1f} or {impact['percent']:.0f}"
            )
    return "\n".join(lines)
