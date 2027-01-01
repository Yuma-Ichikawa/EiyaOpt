"""Is there a newer version? Asks GitHub for its number, and only when a person wants to know."""

from __future__ import annotations

import json
import re
import urllib.request

from . import __version__

LATEST = "https://api.github.com/repos/Yuma-Ichikawa/EiyaOpt/releases/latest"
PAGE = "https://github.com/Yuma-Ichikawa/EiyaOpt/releases/latest"


def _order(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version)[:3])


def look(timeout: float = 8) -> dict:
    request = urllib.request.Request(LATEST, headers={"User-Agent": "EiyaOpt"})
    with urllib.request.urlopen(request, timeout=timeout) as answer:
        try:
            latest = str(json.load(answer)["tag_name"]).removeprefix("v")
        except (ValueError, KeyError, TypeError) as exc:
            raise OSError("The answer could not be read") from exc
    newer = _order(latest) > _order(__version__)
    return {"current": __version__, "latest": latest, "newer": newer, "url": PAGE}
