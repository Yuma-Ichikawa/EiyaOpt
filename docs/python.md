# Using EiyaOpt from Python

```python
from eiyaopt import Model

m = Model("Weekly production")
chair = m.integer("chair", ub=40)
desk = m.integer("desk", ub=40)
m.add(2 * chair + 5 * desk <= 100, "wood")
m.add(3 * chair + 2 * desk <= 90, "labor")
m.maximize(45 * chair + 70 * desk)

plan = m.solve(time_limit=10)
print(plan.status, plan.objective, plan[chair])  # optimal 1760 22
```

## Decisions

| | |
| --- | --- |
| `m.var("x", lb=0, ub=None)` | Any amount. `lb=None` allows negative values |
| `m.integer("n", ub=10)` | A whole number |
| `m.binary("open")` | Yes or no |
| `m.vars(["Anna", "Ben"], "binary", prefix="works")` | One per key, as a dictionary |
| `m.array((3, 4), "binary")` | A grid that works like a NumPy array |

## Limits and goals

Sums, products, quotients, powers and `exp`, `log`, `sqrt`, `sin`, `cos`, `tan`, `tanh`, `absolute`, `maximum`, `minimum` work in limits and in the goal. `quicksum` adds long lists quickly.

```python
m.add(quicksum(cost[k] * x[k] for k in x) <= budget, "budget")
m.add(A @ x <= b)  # one limit per row, also for sparse A
m.add(x.sum(axis=0) == 1)  # one per column
m.minimize(quicksum(x) + 0.5 * y**2)
m.then_minimize(overtime, "overtime", within=0.05)  # a further goal
```

Some rules need yes/no decisions behind the scenes. These helpers write them exactly, without a guessed “big M”:

| | |
| --- | --- |
| `m.indicator(open, amount <= 50)` | If `open` is 1, the limit holds. `active=0` turns it around |
| `m.max_of([a, b])`, `m.min_of([a, b])`, `m.abs_of(a - b)` | A decision that equals the largest, the smallest or the distance |
| `m.piecewise(x, [(0, 0), (10, 5), (20, 7)])` | A value on straight lines between points, for discounts and tariffs |

They need finite limits for the decisions involved.

## Solving

`m.solve()` and `solve(problem)` take the same options:

| Option | Meaning |
| --- | --- |
| `time_limit=30` | Seconds |
| `relative_gap=0` | Stop when the plan is this close to the theoretical limit. 0.01 is 1% |
| `threads=0` | 0 uses the cores of the computer. 1 repeats the same steps every time |
| `start=plan.values` | A plan that you have. The answer is never worse |
| `on_progress=print` | Called with each better plan or bound |
| `cancel=event` | A `threading.Event`. Set it to stop with the best plan so far |
| `engine="auto"` | [A certain method](architecture.md#choosing-a-method) |

The result has `status`, `objective`, `values`, `bound`, `gap`, `elapsed` and `details`. Index it with a decision, an expression, an array or a dictionary of decisions: `plan[x]`, `plan[cost @ x]`. `plan.to_frame()` returns a pandas DataFrame.

`m.draw(plan)` shows the plan in a notebook: routes on a map, schedules over time, full boxes, or the numbers if nothing can be drawn. `m.draw(plan).save("plan.html")` writes a page to mail or print. Names with keys, such as `drive[Depot,Bakery]` or `start[Gate,Welding]`, appear in the picture.

A model comes from other places too: `read_problem("plan.xlsx")` reads `.eiya`, `.xlsx`, `.json`, `.lp`, `.mps` and `.nl` files, `parse(text)` reads formulas, and `m.problem()` gives the data behind a model.

## Questions about a plan

```python
from eiyaopt import (
    advise,
    alternatives,
    explain,
    protect,
    relax,
    replan,
    stress,
    tradeoff,
    why_not,
)

p = m.problem()
explain(p, plan)["headline"]  # The maximum is 1,760. No better plan exists.
advise(p)  # what looks odd about the model
tradeoff(p, "wood", points=9)  # value against wood, and the best balance
stress(p, plan.values, spread=0.1)  # the share of cases in which the plan still works
protect(p, spread=0.1, sure=0.95)  # the best plan with a reserve in every limit
replan(new, plan.values, within=0.02)  # few changes for at most 2% of the value
why_not(p, plan, "desk", 13)["text"]  # With desk = 13 the value is ..., worse by ...
alternatives(p, plan)  # different plans of similar value
relax(p)  # the smallest change that makes a plan possible
```

`stress`, `protect` and `tradeoff` accept details. `spread={"demand": 0.2}` limits the doubt to one limit. `Goal(name="overtime", sense="min", objective={"chair": 2, "desk": 1})` can be the second goal of `tradeoff`.

## Python functions as goals

```python
from eiyaopt import minimize

minimize(lambda x: (x[0] - 1) ** 2 + np.sin(3 * x[1]), [(-5, 5), (-5, 5)])
```

If the function only calculates, its formula is read and the answer is proven. If it runs a simulation, it is sampled, and the result says so.

## Models from other libraries

gurobipy, SciPy, CVXPY, PuLP and Pyomo: see [Working with other apps](integrations.md#models-from-other-libraries).
