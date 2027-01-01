"""Checks of the text of a recipe, without running it."""

from __future__ import annotations

import ast
import re

from ..material import Table


def closed(code: str) -> str:
    """Add brackets that are missing at the end of a line. Small models lose count of them."""
    lines = code.splitlines()
    for _ in range(6):
        try:
            ast.parse("\n".join(lines))
            break
        except SyntaxError as exc:
            if re.match(r"unmatched '[)\]}]'", exc.msg or "") and exc.lineno and exc.offset:
                text = lines[exc.lineno - 1]
                lines[exc.lineno - 1] = text[: exc.offset - 1] + text[exc.offset :]
                continue
            found = re.match(r"'([(\[{])' was never closed", exc.msg or "")
            if not found or not exc.lineno:
                return code
            i = exc.lineno - 1
            # The statement ends where the next one begins.
            while (
                i + 1 < len(lines)
                and lines[i + 1][:1] in (" ", ")", "]", "}")
                and lines[i].rstrip().endswith((",", "(", "[", "{", "+"))
            ):
                i += 1
            text, mark, note = (
                lines[i].partition("  #") if "  #" in lines[i] else (lines[i], "", "")
            )
            lines[i] = text.rstrip() + {"(": ")", "[": "]", "{": "}"}[found[1]] + mark + note
        except (ValueError, RecursionError, MemoryError):
            return code
    else:
        return code
    return "\n".join(lines)


_COMMON = {0, 1, 2, 7, 10, 12, 24, 30, 52, 60, 100, 365, 1000, 1440, 3600}


def unfounded(code: str, sources: str, tables: list[Table]) -> list[str]:
    """Numbers in a recipe that appear nowhere in the material."""
    known = set(_COMMON)
    for x in re.findall(r"\d[\d,]*\.?\d*", sources):
        try:
            v = float(x.replace(",", "").rstrip("."))
        except ValueError:
            continue
        # Units are often converted: kg to g, hours to minutes, 万円 to 円.
        known |= {v, v / 100, v / 1000, v / 60, v * 60, v * 100, v * 1000, v * 10_000}
    for t in tables:
        for r in t.rows:
            known |= {x for x in r if isinstance(x, (int, float))}
    close = {round(float(v), 9) for v in known}
    out = []
    for node in ast.walk(ast.parse(closed(code))):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            v = round(abs(float(node.value)), 9)
            text = f"{node.value:g}"
            if v not in close and text not in out:
                out.append(text)
    return out


# Functions that read every column of a table they are given.
_WHOLE = ("columns", "clock", "distance", "dict")


def idle(code: str, tables: list[Table]) -> tuple[list[str], list[str]]:
    """Tables that a recipe never touches, and columns that play no part."""
    names, words, looped, dynamic = set(), set(), set(), False
    for node in ast.walk(ast.parse(closed(code))):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            words.add(node.value)
        elif isinstance(node, ast.Subscript):
            dynamic |= not isinstance(node.slice, (ast.Constant, ast.Tuple, ast.Slice))
        elif isinstance(node, ast.Call) and getattr(node.func, "id", "") in _WHOLE:
            looped |= {a.id for a in node.args if isinstance(a, ast.Name)}
    unused = [t.name for t in tables if t.name not in names]
    if dynamic:  # row[site] reaches the columns whose names are values of another table
        words |= {x for t in tables for r in t.rows for x in r if isinstance(x, str)}
    columns = [
        f"{t.name}: {c}"
        for t in tables
        if t.name in names and t.name not in looped
        for c in t.columns if c not in words
    ]  # fmt: skip
    return unused, columns
