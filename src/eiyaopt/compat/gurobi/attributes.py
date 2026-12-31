"""Attributes by name. Capital letters do not matter."""

from __future__ import annotations


def _attribute(thing, name: str) -> str:
    """Attribute names are not sensitive to case."""
    for k in dir(thing):
        if not k.startswith("_") and k.lower() == name.lower():
            return k
    raise AttributeError(f"{type(thing).__name__} has no attribute {name}")


def read_attribute(thing, name: str):
    return getattr(thing, _attribute(thing, name))


def write_attribute(thing, name: str, value):
    setattr(thing, _attribute(thing, name), value)
