"""A model written for gurobipy. Only the import is different."""

from eiyaopt.compat import gurobi as gp

plants, supply = gp.multidict({"Tokyo": 40, "Osaka": 30})
shops, demand = gp.multidict({"Nagoya": 25, "Sendai": 20, "Fukuoka": 15})
cost = {
    ("Tokyo", "Nagoya"): 4, ("Tokyo", "Sendai"): 3, ("Tokyo", "Fukuoka"): 9,
    ("Osaka", "Nagoya"): 2, ("Osaka", "Sendai"): 7, ("Osaka", "Fukuoka"): 5,
}  # fmt: skip

m = gp.Model("Deliveries")
ship = m.addVars(cost, obj=cost, name="ship")
m.addConstrs((ship.sum(p, "*") <= supply[p] for p in plants), "supply")
m.addConstrs((ship.sum("*", s) >= demand[s] for s in shops), "demand")
m.optimize()

for (plant, shop), amount in ship.items():
    if amount.X > 0:
        print(f"{plant} to {shop}: {amount.X:g}")
