"""Which GPU is present and which optional packages can use it."""

from __future__ import annotations

import importlib.util
import os
from functools import cache


def _installed(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


@cache
def device() -> str | None:
    """'cuda', 'mps' or None. Importing PyTorch is slow, so ask only when it can pay off."""
    if os.getenv("EIYAOPT_GPU", "auto").lower() in ("0", "off", "none", "cpu"):
        return None
    if not _installed("torch"):
        return None
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return None


def describe() -> dict:
    """What the user sees in `eiyaopt gpu` and the Studio."""
    from .engines.solvers import cuopt
    from .engines.structures import qubo

    out = {"device": device(), "name": None, "qqa": qubo.available(), "cuopt": False}
    if out["device"]:
        import torch

        cuda = out["device"] == "cuda"
        out["name"] = torch.cuda.get_device_name(0) if cuda else "Apple GPU"
        out["cuopt"] = cuda and cuopt.available()
    return out
