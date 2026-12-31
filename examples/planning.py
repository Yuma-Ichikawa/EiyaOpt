"""Run from the repository root after installation."""

from eiyaopt import Model, verify

plan = Model("Weekly production")
chairs = plan.integer("chair")
desks = plan.integer("desk")
plan.add(2 * chairs + 5 * desks <= 100, "wood")
plan.add(3 * chairs + 2 * desks <= 90, "labor")
plan.maximize(45 * chairs + 70 * desks)
r = plan.solve(time_limit=5)
if r.values and verify(plan.problem(), r.values).valid:
    print(f"Make {r[chairs]} chairs and {r[desks]} desks for {r.objective} ({r.status})")
else:
    print(r.status, r.message)
