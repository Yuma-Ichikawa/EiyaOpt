"""Check an installed wheel: compiled kernels, bundled files and one proof per kind of model."""

from importlib import resources

import eiyaopt
from eiyaopt import (
    _core,
    _graph,
    _knapsack,
    _routes,
    _search,
    _selection,
    _spatial,
    _spins,
    _tour,
)

assert all((_core, _graph, _knapsack, _routes, _search, _selection, _spatial, _spins, _tour)), (
    "the native kernels are missing"
)
files = resources.files("eiyaopt")
for path in ("assistant.md", "py.typed", "studio/index.html", "studio/assets/main.js"):
    assert (files / path).is_file(), path

plan = eiyaopt.parse("max: 45 a + 70 b\nw: 2 a + 5 b <= 100\nl: 3 a + 2 b <= 90\nint a, b")
for engine in ("auto", "eiya", "highs", "portfolio", "cpsat"):
    r = eiyaopt.solve(plan, engine=engine, time_limit=20)
    assert (r.status, r.objective) == ("optimal", 1760), (engine, r)
bag = eiyaopt.parse("max: 6 a + 5 b + 4 c\nw: 5 a + 4 b + 3 c <= 7\nbin a, b, c")
r = eiyaopt.solve(bag)
assert (r.status, r.objective, r.engine) == ("optimal", 9, "knapsack"), r
print("eiyaopt", eiyaopt.__version__, "ok")
