"""A plan as an iCalendar file, for the calendars of Google, Apple and Microsoft.

It works for decisions over a day and something else, such as Anna on Monday. Days may be dates
(2027-01-04, 1/4, Jan 4) or weekdays, which then belong to one week.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta

from .schema import Problem

_WEEK = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_WEEK_JA = "月火水木金土日"
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def keys_of(name: str) -> list[str]:
    """The keys inside a name such as x[Anna,Mon], Anna·Mon or Anna_Mon."""
    if call := re.fullmatch(r".+?\[(.+)\]", name):
        return [k.strip() for k in call[1].split(",")]
    for sign in "・·_":
        if sign in name:
            return name.split(sign)
    return [name]


def _day(text: str, monday: date) -> date | None:
    text = text.strip().lower()
    if match := re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text):
        parts = map(int, match.groups())
    elif match := re.fullmatch(r"(\d{1,2})[/月](\d{1,2})日?(?:\s*\(.+\))?", text):
        parts = (_year(int(match[1]), monday), int(match[1]), int(match[2]))
    elif (match := re.fullmatch(r"([a-z]{3})[a-z]*\.? (\d{1,2})", text)) and match[1] in _MONTHS:
        month = _MONTHS.index(match[1]) + 1
        parts = (_year(month, monday), month, int(match[2]))
    elif text[:3] in _WEEK and re.fullmatch(r"(mon|tues?|wed(nes)?|thu(rs)?|fri|sat(ur)?|sun)(day)?", text):  # fmt: skip
        return monday + timedelta(days=_WEEK.index(text[:3]))
    elif re.fullmatch(rf"[{_WEEK_JA}](曜日?)?", text):
        return monday + timedelta(days=_WEEK_JA.index(text[0]))
    else:
        return None
    try:
        return date(*parts)
    except ValueError:
        return None


def _year(month: int, monday: date) -> int:
    """The next time this month comes, seen from the week of the plan."""
    return monday.year + (month < monday.month - 1)


def events(p: Problem, values: Mapping, monday: date) -> list[tuple[date, str]]:
    """What happens on which day. Empty if the plan has no days."""
    out, days = [], 0
    for v in p.decisions:
        keys = keys_of(v.name)
        found = [(i, day) for i, k in enumerate(keys) if (day := _day(k, monday))]
        if len(keys) < 2 or len(found) != 1:
            continue
        days += 1
        x = values.get(v.name, 0)
        if abs(x) < 1e-6:
            continue
        at, day = found[0]
        others = [k for i, k in enumerate(keys) if i != at]
        amount = "" if v.kind == "binary" else f" × {x:.6g}"
        out.append((day, " · ".join(others) + amount))
    # A few names that happen to look like days do not make a calendar.
    return sorted(out) if days >= 0.5 * len(p.decisions) else []


def _escape(text: str) -> str:
    return re.sub(r"([\\;,])", r"\\\1", text).replace("\n", "\\n")


def _fold(line: str) -> str:
    """Lines end after 75 bytes at the latest and go on after a space (RFC 5545)."""
    out, size = "", 0
    for ch in line:
        width = len(ch.encode())
        if size + width > 73:
            out, size = out + "\r\n ", 1
        out, size = out + ch, size + width
    return out


def next_monday() -> date:
    today = date.today()
    return today + timedelta(days=(7 - today.weekday()) % 7)


def ics(p: Problem, values: Mapping, monday: date | None = None) -> str:
    """The text of an .ics file with one all-day entry per choice. monday starts the week."""
    monday = monday or next_monday()
    found = events(p, values, monday - timedelta(days=monday.weekday()))
    if not found:
        raise ValueError(
            "A calendar needs decisions over days, such as shift[Anna,Mon] or Anna_2027-01-04"
        )
    now = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//EiyaOpt//EN", "CALSCALE:GREGORIAN",
             f"X-WR-CALNAME:{_escape(p.name)}"]  # fmt: skip
    for i, (day, title) in enumerate(found):
        lines += [
            "BEGIN:VEVENT", f"UID:{now}-{i}@eiyaopt", f"DTSTAMP:{now}",
            f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
            f"SUMMARY:{_escape(title)}", f"DESCRIPTION:{_escape(p.name)}", "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ]  # fmt: skip
    return "\r\n".join(map(_fold, [*lines, "END:VCALENDAR"])) + "\r\n"
