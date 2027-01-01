"""Schedules as bars over time.

A task is a decision about its start. Its length is the least pause that the rows keep between
this start and everything that follows: the next task on the same machine, or the end.
"""

from __future__ import annotations

from ...engines.solvers.cpsat.patterns import machines
from ...schema import Problem
from .names import keys, labels

_MOST_TASKS = 400


def schedule(p: Problem, values) -> dict | None:
    numbers = [v for v in p.variables if v.kind != "binary"]
    if not 3 <= len(numbers) <= _MOST_TASKS + 1:
        return None
    names = [v.name for v in p.variables]
    groups = [
        [(names[j], length) for j, length in group] for group in machines(*_rows(p))
    ]  # fmt: skip
    pauses = _pauses(p, {v.name for v in numbers})
    starts = {k for group in groups for k, _ in group} | pauses.keys()
    ends = {v.name for v in numbers} - starts
    # Anything else that is decided in numbers would make this more than a schedule.
    if len(starts) < 3 or len(ends) > 1 or ends & pauses.keys():
        return None
    length = {k: min(pauses.get(k, {}).values(), default=None) for k in starts}
    for group in groups:
        for k, pause in group:
            length[k] = pause if length[k] is None else min(pause, length[k])
    if any(x is None or x <= 0 for x in length.values()):
        return None
    split = {k: keys(k) for k in starts}
    jobs = len({v[0] for v in split.values()}) < len(starts) and all(
        len(v) > 1 for v in split.values()
    )

    def bar(k, name):
        begin = float(values[k])
        return {"name": name, "start": begin, "end": begin + float(length[k]),
                "group": split[k][0] if jobs else None}  # fmt: skip

    def title(k) -> str:
        return " · ".join(split[k]) if jobs else split[k][-1] if len(split[k]) > 1 else k

    used = {k for group in groups for k, _ in group}
    if groups and len(groups) <= 40 and used == starts:
        rows = []
        for group in groups:
            members = [k for k, _ in group]
            # A key that all tasks share is the machine, as in start[Gate,Welding].
            last = {split[k][-1] for k in members}
            named = jobs and len(last) == 1 and len(members) > 1
            bars = [bar(k, " · ".join(split[k][:-1]) if named else title(k)) for k in members]
            bars.sort(key=lambda b: b["start"])
            rows.append({"name": next(iter(last)) if named else None, "bars": bars})
        by = "machine"
    elif len(starts) <= 60:
        order = sorted(starts, key=lambda k: (values[k], names.index(k)))
        rows = [{"name": title(k), "bars": [bar(k, title(k))]} for k in order]
        by = "task"
    else:
        return None
    end = max(b["end"] for row in rows for b in row["bars"])
    return {"kind": "timeline", "by": by, "rows": rows, "end": end}


def slots(p: Problem, values) -> dict | None:
    """Tasks that choose one of many starts, such as x[paint,3] for a start at 3.

    The rows that order tasks, or end them, count a start at t as t plus the length.
    """
    binary = {v.name for v in p.variables if v.kind == "binary"}
    tasks, task_of = [], {}
    for r in p.constraints:
        terms = [k for k, c in r.terms.items() if c]
        if r.op == "==" and r.rhs == 1 and len(terms) > 2 and binary.issuperset(terms):
            if any(r.terms[k] != 1 or k in task_of for k in terms):
                return None
            task_of |= dict.fromkeys(terms, len(tasks))
            tasks.append(terms)
    if not 3 <= len(tasks) <= 60 or task_of.keys() != binary:
        return None
    time = {}
    for k in binary:
        last = keys(k)[-1]
        if not last.isdigit():
            return None
        time[k] = int(last)
    length: dict[int, float] = {}
    for r in p.constraints:
        if r.op == "==":
            continue
        sign = 1 if r.op == "<=" else -1
        offsets: dict[int, list] = {}
        for k, c in r.terms.items():
            if k in task_of and c:
                offsets.setdefault(task_of[k], []).append(round(sign * c - time[k], 9))
        for task, found in offsets.items():
            # The whole task is in the row, and a later start counts exactly that much more.
            if len(found) >= len(tasks[task]) - 1 and len(set(found)) == 1 and found[0] > 0:
                length[task] = min(found[0], length.get(task, found[0]))
    if len(length) < len(tasks):
        return None
    names = labels(tasks)
    bars = []
    for i, terms in enumerate(tasks):
        begin = next((time[k] for k in terms if values.get(k, 0) > 0.5), None)
        if begin is None:
            return None
        bars.append({"name": names[i], "start": begin, "end": begin + length[i], "group": None})
    bars.sort(key=lambda b: b["start"])
    rows = [{"name": b["name"], "bars": [b]} for b in bars]
    return {"kind": "timeline", "by": "task", "rows": rows, "end": max(b["end"] for b in bars)}


def _rows(p: Problem):
    """Rows, lower and upper limits by position, in the form that `machines` reads."""
    index = {v.name: j for j, v in enumerate(p.variables)}
    rows = []
    for r in p.constraints:
        terms = {index[k]: c for k, c in r.terms.items() if c}
        if len(terms) == 3:
            low = None if r.op == "<=" else r.rhs
            high = None if r.op == ">=" else r.rhs
            rows.append((list(terms), list(terms.values()), low, high))
    low = [v.lb for v in p.variables]
    high = [v.ub for v in p.variables]
    return rows, low, high


def _pauses(p: Problem, numbers: set[str]) -> dict[str, dict[str, float]]:
    """later >= earlier + pause, by the earlier one."""
    out: dict[str, dict[str, float]] = {}
    for r in p.constraints:
        terms = {k: c for k, c in r.terms.items() if c}
        if len(terms) != 2 or r.op == "==" or not terms.keys() <= numbers:
            continue
        sign = 1 if r.op == "<=" else -1
        (a, x), (b, y) = terms.items()
        if x != -y:
            continue
        pause = -sign * r.rhs / abs(x)  # earlier - later <= -pause
        earlier, later = (a, b) if sign * x > 0 else (b, a)
        if pause > 0:
            out.setdefault(earlier, {})[later] = pause
    return out
