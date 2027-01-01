# EiyaOpt for AI assistants

EiyaOpt finds the best plan under limits: production, budgets, staffing, routing flows,
blending, scheduling, portfolios, prices. It solves linear, mixed-integer, quadratic and
nonlinear models, also nonconvex ones, and checks every plan against the original model.

## Write the model as text

```
# Weekly production
max: 45 chair + 70 desk
wood: 2 chair + 5 desk <= 100
labor: 3 chair + 2 desk <= 90
0 <= chair <= 40
int chair, desk
```

- First line: `max:` or `min:` and the objective. Constants are allowed there.
- Products, quotients, powers and `exp log sqrt sin cos tan tanh abs max min` work in the
  objective and in constraints. Prefer a linear form if there is one: it is solved much faster.
- One constraint per line as `label: expression <= expression`. Use `<=`, `>=` or `=`.
- Variables start at 0 with no upper limit. `x <= 40` without a label sets a bound.
- `int a, b` whole numbers, `bin a, b` yes/no choices, `free a` allows negative values.
- Names may use any language, digits, `_` and `[1,2]`. Put other names in backticks.
- More than one goal: after the first line, `then min: overtime = 3 a + 2 b`. It decides among
  the plans that are best for the goals before it. `then min within 5%: ...` lets it take up to
  five percent of the goal before it.
- `#` starts a comment. The first comment becomes the title.

## Modelling rules that prevent wrong answers

1. Ask for missing numbers. Never invent capacities, prices or demands.
2. Use `bin` for choices and `int` for things that cannot be split.
3. Fixed cost: `use_a <= 100 open_a` together with `bin open_a`. Take 100 from real capacity.
4. At most one: `a + b + c <= 1`. If a then b: `a <= b`. Exactly one: `a + b + c = 1`.
5. Nonlinear models need lower and upper limits for every variable to be proven quickly.
6. Keep units consistent and give constraints names the person will recognize.
7. Give decisions over people, days or places keys: `works[Anna,Mon]`, `drive[Depot,Bakery]`. The
   plan can then be drawn and read.
8. Deliveries: one `bin drive[a,b]` per road, one departure and one arrival per stop, and a load or
   time per stop that grows: `load[a] + 20 - load[b] <= 80 - 80 drive[a,b]`. This form is
   recognized and proven for up to 100 stops.
9. Write products of yes/no choices as they are: `3 a*b`. Do not replace them by extra variables.

## Read the result

- `optimal`: proven best. `feasible`: valid plan, optimality not proven. Say which one it is.
- `infeasible`: limits contradict each other. Call `suggest_relaxation` before giving up.
- `unbounded`: a limit is missing. Ask for it.
- `plan` is the plan in words, if it is one of routes, tasks, boxes or deliveries. Show it first.
- `explanation` holds ready-to-use sentences. `constraints[].binding` marks the bottlenecks.
- If the best plan has a drawback the model does not know, call `suggest_alternatives`.
- Two goals that pull in different directions: `balance_goals`. Numbers that are estimates:
  `price_of_safety`. A plan is already in use and something changed: `replan`. "Why not X?":
  `why_not`.
- `shadow_prices` (LP only) say how much the objective moves per unit of a limit.

## Ways to call it

- MCP (stdio): `eiyaopt mcp`. MCP (HTTP): `http://127.0.0.1:8000/mcp` while the Studio runs.
- HTTP: `POST /api/convert` with `{"content": "<text>"}` returns the JSON model, and
  `POST /api/solve` with `{"model": {...}}` solves it. OpenAPI is at `/openapi.json`.
- Command line: `eiyaopt solve model.eiya --json`.
- Python: `from eiyaopt import parse, solve; solve(parse(text))`.
