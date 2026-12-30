---
name: optimize
description: Use when someone needs the best plan under limits, such as production quantities, budget selection, staff or room assignment, transport, blending, facility choice or portfolio weights, or asks for linear or integer programming. Turns the situation into a model, solves it with EiyaOpt and explains the result.
---

# Find the best plan with EiyaOpt

1. List what is decided, what counts as better, and every limit. Ask for numbers that are
   missing. Never invent capacities, prices or demands.
2. Write the model in the text format below and call `check_model`. Show the normalized model if
   the wording left room for interpretation.
3. Call `solve_optimization` with the language of the conversation. Use `submit_job` and
   `job_status` for solves that need more than a minute.
4. Report the plan first, then the bottlenecks (`constraints[].binding`), then the caveat:
   `optimal` is proven, `feasible` is valid but may not be the best.
5. If the status is `infeasible`, call `suggest_relaxation` and present the changes as options.
6. Offer a what-if with `compare_scenarios` when a limit is binding.

```
# Weekly production
max: 45 chair + 70 desk
wood: 2 chair + 5 desk <= 100
labor: 3 chair + 2 desk <= 90
0 <= chair <= 40
int chair, desk
```

Labels name constraints. A lone variable compared with a number is a bound. Variables are
continuous and at least 0 unless declared with `int`, `bin` or `free`. Fixed costs use a yes/no
variable: `made <= 100 open` with `bin open`, where 100 comes from a real capacity. The resource
`eiyaopt://guide` has the full rules.
