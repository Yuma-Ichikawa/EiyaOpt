"""Names of people, places and things, read from the names of decisions such as x[Anna,Mon]."""

from __future__ import annotations

import re


def keys(name: str) -> list[str]:
    inside = re.fullmatch(r".+?\[(.+)\]", name)
    if inside:
        return [k.strip() for k in inside[1].split(",")]
    parts = re.split(r"[・·]", name)
    if len(parts) > 1:
        return parts
    parts = name.split("_")
    number = re.fullmatch(r"[^\d]+(\d+)", parts[0])
    return [number[1], *parts[1:]] if number else parts


def base(name: str) -> str:
    """The name without its keys: load for load[Osaka] and load3."""
    return re.split(r"\[", name)[0].rstrip("0123456789").rstrip("_") or name


def labels(groups: list[list[str]]) -> list[str]:
    """One name for every group of decisions, from a key that all its members share."""
    split = [[keys(k) for k in group] for group in groups]
    width = min((len(k) for group in split for k in group), default=0)
    for place in range(width):
        common = [{k[place] for k in group} for group in split]
        if all(len(c) == 1 for c in common):
            found = [next(iter(c)) for c in common]
            if len(set(found)) == len(found):
                return found
    return [str(i + 1) for i in range(len(groups))]
