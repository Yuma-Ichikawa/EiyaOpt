"""The same pictures as lines of text, for the terminal and for assistants."""

from __future__ import annotations

import math

from ..story import number


def describe(picture: dict | None) -> list[str]:
    """One line per route, machine, box or delivery."""
    if not picture:
        return []
    return {"map": _map, "timeline": _timeline, "boxes": _boxes, "flows": _flows}[
        picture["kind"]
    ](picture)


def _map(picture: dict) -> list[str]:
    names = [p["name"] for p in picture["places"]]
    if "lines" in picture:
        return [
            f"{names[q['from']]} → {names[q['to']]}: {number(q['value'])}"
            for q in picture["lines"]
            if q["value"] > 1e-7
        ]
    return [
        (
            " → ".join(names[i] for i in way["places"])
            if "places" in way
            else f"{names[way['site']]}: " + ", ".join(names[i] for i in way["to"])
        )
        + f" ({number(way['cost'])})"
        for way in picture["ways"]
    ]


def _timeline(picture: dict) -> list[str]:
    def span(bar):
        return f"{number(bar['start'])}–{number(bar['end'])}"

    if picture["by"] == "task":
        return [f"{row['name']}: {span(row['bars'][0])}" for row in picture["rows"]]
    return [
        f"{row['name'] or i + 1}: " + ", ".join(f"{b['name']} {span(b)}" for b in row["bars"])
        for i, row in enumerate(picture["rows"])
    ]


def _boxes(picture: dict) -> list[str]:
    return [
        f"{box['name']}: "
        + ", ".join(x["name"] for x in box["items"])
        + f" ({number(math.fsum(x['size'] for x in box['items']))} / {number(box['room'])})"
        for box in picture["boxes"]
    ]


def _flows(picture: dict) -> list[str]:
    return [
        f"{picture['sources'][q['from']]['name']} → {picture['targets'][q['to']]['name']}: "
        + number(round(q["value"], 6))
        for q in picture["lines"]
    ]
