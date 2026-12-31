"""Parameters and environments."""

from __future__ import annotations

import math
import warnings


class Parameters:
    _USED = {  # noqa: RUF012
        "timelimit": ("time_limit", float), "mipgap": ("relative_gap", float),
        "seed": ("seed", int), "threads": ("threads", int),
    }  # fmt: skip
    _QUIET = ("outputflag", "logtoconsole", "logfile", "nonconvex", "lazyconstraints")

    def __init__(self):
        self.__dict__["values"] = {}

    def __setattr__(self, name: str, value):
        known = name.lower() in (*self._USED, *self._QUIET)
        if not known:
            warnings.warn(f"The parameter {name} has no effect in EiyaOpt", stacklevel=3)
        self.values[name.lower()] = value

    def __getattr__(self, name: str):
        try:
            return self.__dict__["values"][name.lower()]
        except KeyError:
            raise AttributeError(name) from None

    def options(self) -> dict:
        out = {"time_limit": 86400.0, "relative_gap": 1e-4}
        for key, value in self.values.items():
            if key in self._USED and math.isfinite(value) and value < 1e20:
                name, kind = self._USED[key]
                out[name] = kind(value)
        out["time_limit"] = min(86400.0, max(1e-3, out["time_limit"]))
        return out

    @property
    def loud(self) -> bool:
        return bool(self.values.get("outputflag", 1)) and bool(self.values.get("logtoconsole", 1))


class Env:
    """Accepted for compatibility. There is no license to look for."""

    def __init__(self, *_, empty: bool = False, params: dict | None = None, **__):
        self.params = dict(params or {})

    def setParam(self, name: str, value):
        self.params[name] = value

    def start(self):
        """Nothing to start."""

    dispose = close = start

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def setParam(name: str, value):
    warnings.warn("Set parameters on the model: model.Params.TimeLimit = 60", stacklevel=2)
