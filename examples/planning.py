"""Run from the repo root after installation."""

from eiyaopt import Model, verify

plan = Model("週次生産")
chairs = plan.integer("椅子")
desks = plan.integer("机")
plan.add(2 * chairs + 5 * desks <= 100, "木材")
plan.add(3 * chairs + 2 * desks <= 90, "作業時間")
plan.maximize(45 * chairs + 70 * desks)
r = plan.solve(time_limit=5)
if r.values and verify(plan.problem(), r.values).valid:
    print(f"椅子 {r[chairs]} 脚、机 {r[desks]} 台、利益 {r.objective} ({r.status})")
else:
    print(r.status, r.message)
