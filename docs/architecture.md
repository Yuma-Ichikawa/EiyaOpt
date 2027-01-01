# How EiyaOpt works

EiyaOpt reads a model, looks for structure it can exploit, and runs the methods that suit it. Whatever comes back is checked against your original model before you see it.

```mermaid
flowchart LR
  A[Formula, Excel,<br>LP, MPS, Python] --> B[One validated model]
  B --> C{Known structure?}
  C -- yes --> D[Specialized method]
  C -- linear --> E[Race of solvers<br>sharing one board]
  C -- curved --> H[Search over boxes]
  H --> F
  D --> F[Check against<br>the original model]
  E --> F
  F --> G[Plan, bound<br>and explanation]
```

## The model

Formula text (`.eiya`), Excel, JSON, LP and MPS files all become the same `Problem`, and all pass the same validation. The HTTP API solves JSON; `/api/convert` turns the other formats into it. `eiyaopt schema` prints the JSON Schema of a full API request.

```json
{
  "model": {
    "name": "Shipping",
    "sense": "max",
    "variables": [
      {"name": "A", "kind": "integer", "lb": 0, "ub": 12},
      {"name": "B", "kind": "continuous", "lb": 0}
    ],
    "objective": {"A": 8, "B": 5},
    "offset": -2,
    "constraints": [
      {"name": "volume", "terms": {"A": 3, "B": 2}, "op": "<=", "rhs": 24}
    ]
  },
  "engine": "auto",
  "time_limit": 10,
  "relative_gap": 0,
  "seed": 0,
  "threads": 0
}
```

The same model as formula text:

```
# Shipping
max: 8 A + 5 B - 2
volume: 3 A + 2 B <= 24
A <= 12
int A
```

- Names are unique, 1 to 256 characters long, in any language. A variable is continuous, at least 0 and unbounded above unless you say otherwise. An explicit `null` removes a bound.
- `sense` is `min` or `max`. `op` is `<=`, `>=` or `==`. Terms are sparse: a variable that is not listed has coefficient 0. `quadratic` entries such as `{"a": "x", "b": "y", "c": 3}` add 3xy to the objective. Repeat a name to square it.
- `definitions` hold nonlinear functions. Each one is a variable that equals a function of the others, such as `{"variable": "exp#1", "function": "exp", "terms": {"x": 2}, "constant": 1}` for exp(2x + 1). You rarely write them yourself: formulas such as `min: exp(2 x + 1) / y` and expressions in Python create them. Functions are `product`, `max`, `power`, `exp`, `log`, `sin`, `cos`, `tanh` and `abs`. The others are built from these.
- `goals` lists further goals in order of importance, such as `{"name": "overtime", "sense": "min", "objective": {"A": 2}, "within": 0.05}`. Each one decides among the plans that keep the goals before it at their best value, or within the share that `within` gives up. As text: `then min within 5%: overtime = 2 A`.
- Infinite numbers, unknown fields, undefined variables, duplicate keys and crossed bounds are rejected with the place and the reason.

## Choosing a method

`auto` tries these in order. A recognizer reads rows and coefficients only. It never looks at names, file names or known answers, and a model that fails any condition falls through to the general route.

| Engine | What it recognizes, and how it solves it |
| --- | --- |
| `knapsack` | Binary choices with one capacity row each. Exact dynamic programming in C++ with bounds, variable fixing and dominance. Up to 200,000 variables. |
| `assignment` | Every variable sits in two equations with coefficient 1. Jonker–Volgenant algorithm. Up to 4,096 rows. |
| `interval` | Bookings that occupy consecutive slots. Dynamic programming, plus a dual certificate that is checked separately. |
| `balance` | Up to 34 items over 2 to 8 resources with little slack. Meet in the middle. |
| `parity` | Integer equations whose parity leaves few candidates. Each candidate is checked in the original equations. |
| `packing` | Bin packing and cutting stock. Column generation over the contents of a bin, which removes the symmetry between bins. |
| `tour` | Traveling salesman models with Miller–Tucker–Zemlin rows. 2-opt and Or-opt build a tour, and a linear program over edges proves it. If the two directions of a road differ, a circuit constraint does. See below. |
| `routes` | Deliveries from a depot with loads, time windows or both. Whole routes are generated, priced and combined. Proofs for up to 120 stops. See below. |
| `location` | Which sites to open, and who is served from where, without capacities, also with a fixed number of sites. Prices for every customer (Lagrangian bounds), local search, and a small remaining model. |
| `coloring` | Assign conflicting items to as few groups as possible: timetables, frequencies, registers. The largest clique gives a bound, tabu search a grouping, and CP-SAT closes the gap with the clique fixed. |
| `makespan` | Spread jobs over identical machines so the last one ends early. Each candidate length is a packing question, answered by column generation or by listing all tight loads. |
| `stable` | Independent sets, set packing and vertex cover, with one row per conflict. Weighted clique search on bitsets in C++. If it needs too long, its solution becomes the starting point of the race. |
| `selection` | A convex quadratic goal with decisions that switch amounts on: portfolios with few positions, regressions with few variables. See below. |
| `semidefinite` | Products of yes/no decisions: maximum cut, equal halves, dense groups, quadratic assignment. Up to 400 decisions. With rows, the general solvers run beside it. See below. |
| `qubo` | Unconstrained binary quadratic models with more than 130 decisions. [QQA](https://github.com/Yuma-Ichikawa/QQA4CO) finds the plan ([details](gpu.md)), and up to 400 decisions the methods above try to prove it. |
| `decomposition` | Models that fall into independent parts. Each part is solved on its own and the bounds add up. |
| `highs` | LPs and convex QPs. As an explicit choice it is the baseline for comparisons and uses one thread unless you set `threads`. |
| `spatial` | Everything curved: nonconvex products and nonlinear functions, with or without whole numbers. See below. |
| `eiya` | Mixed-integer models with up to 20,000 rows, best if small and hard. Our own branch and cut, see below. |
| `portfolio` | Every other mixed-integer model. See below. |

## The race

No single solver wins on every model. [`engines/race`](../src/eiyaopt/engines/race/__init__.py) runs several at once. They share the best solution and the best bound on one board, so each profits from what the others find.

| Member | What it contributes |
| --- | --- |
| Eiya | Our branch and cut. On models with up to 300 rows and 2,000 columns it gets half of the threads. On larger ones it joins if all decisions are whole numbers. |
| HiGHS | Full branch and cut on several threads. It picks up better solutions while it runs. If a mixed model takes longer than three seconds, a second tree with another seed joins: how long a proof takes depends on luck, and two trees are lucky more often. |
| CP-SAT | Clause learning and propagation. It joins only if the model translates to integers **without rounding**. |
| SCIP | A second tree with different cuts and branching rules. It joins if `eiyaopt[scip]` is installed and there are more than 8 threads. On 8 cores we measured no gain. |
| Neighborhood search | Keeps part of the best solution and solves the rest again. Before there is a solution, a weighted local search in C++ looks for the first one. It backs off when it stops finding improvements. |
| cuOpt | Primal heuristics on an NVIDIA GPU, if the `cuopt` package is installed. |

The search ends when any member's bound meets any member's solution. If all objective values lie on a known grid, bounds are rounded to the next value that can occur.

The design follows recent evidence that racing differently configured solvers, and sharing solutions between them, pays off more than running more threads on one tree: see [Mexi and Rehfeldt, 2026](https://arxiv.org/abs/2609.05954) and [Perron et al., 2023](https://drops.dagstuhl.de/opus/volltexte/2023/19040).

The bounds of `coloring` and `stable` use only rows that are present in your model. Extra rows can therefore never make a bound wrong. They can only make the plan fail its check, and then the race takes over.

**Stronger rows.** “Only open sites can serve customers” is usually written as one row per site. [`tighten.py`](../src/eiyaopt/engines/rewrite/tighten.py) splits it into one row per customer, which every valid plan satisfies and which closes most of the gap of the relaxation.

Three translations make CP-SAT useful more often:

- **Implied integers.** If the matrix left after fixing the integer variables is totally unimodular and the data are integral, some optimal solution has integral continuous variables too (Hoffman and Kruskal). [`implied.py`](../src/eiyaopt/engines/rewrite/implied.py) checks this. Start times in schedules and flows with fixed charges qualify.
- **Machines.** Pairs of big-M rows that say “one job before the other” become no-overlap constraints. The original rows already imply them, so no solution is lost.

- **Routes.** Rows of the Miller–Tucker–Zemlin kind, for loads, times or positions, together with one arrival and one departure per stop, describe vehicle routes through a depot. CP-SAT then gets a routing constraint, with the loads and times attached. Again the rows already imply it. If a single row is missing, nothing is added.

Products with a binary variable, absolute values and maxima with known limits are replaced by exact inequalities. If nothing curved is left after that, the race takes the model.

With `threads=1`, only HiGHS runs and the same input and seed repeat the same steps. With more threads, the order of arrival can change which of several equally good solutions you get.

## Methods for hard structures

General solvers work with linear relaxations of the rows as they are written. For some everyday problems these relaxations say almost nothing, however long the search runs. A different point of view helps more than speed.

**Deliveries** ([`routes/`](../src/eiyaopt/engines/structures/routes)). The decisions are whole routes instead of roads. Ruin and recreate ([Christiaens and Vanden Berghe, 2020](https://doi.org/10.1287/trsc.2019.0914)) finds a good plan within moments and keeps improving it on other threads. Column generation prices routes with labels that grow from both ends, and allows a route to return only after it forgot a stop ([Baldacci, Mingozzi and Roberti, 2011](https://doi.org/10.1287/opre.1110.0975)). Two kinds of cuts sharpen the bound: enough vehicles for every group of stops, and at most one route through two of three stops ([Jepsen et al., 2008](https://doi.org/10.1287/opre.1070.0449)). Then every route is listed that a better plan could contain, and a small model chooses among them.

**Round trips** ([`circuit.py`](../src/eiyaopt/engines/structures/circuit.py)). A linear program over edges, with cuts for subtours and for odd groups of teeth. Edges that no better trip can contain are removed, and a few branches finish the rest.

**Portfolios and few variables** ([`selection_search.hpp`](../native/core/selection_search.hpp)). If a switch turns an amount on, its square can be divided by the switch: x² ≤ t z. This perspective is the strongest convex description of the pair ([Frangioni and Gentile, 2006](https://doi.org/10.1007/s10107-005-0594-3)). One factorization serves the whole search, and every bound is computed from the prices alone, so it holds even if the iteration stops early.

**Products of yes/no decisions** ([`spins.hpp`](../native/core/spins.hpp)). A linear program needs a variable per product and learns little from it. Here a decision is a sign, and all products together form a matrix without negative eigenvalues. This gives a semidefinite bound, tightened by triangle inequalities and computed with a smooth approximation that is valid at every step ([Krislock, Malick and Roupin, 2014](https://doi.org/10.1007/s10107-012-0594-z)). A branch merges two decisions into one. Equations, conflicts and small budgets become penalties. The bound holds for any penalty, and if the best point breaks no row, it is the best plan.

## Our branch and cut

[`native/core`](../native/core) is at its best on models with a few hundred rows, where the number of nodes per second decides.

- **Linear programs.** A bounded dual simplex method with steepest edge pricing. Up to 150 rows it keeps the inverse of the basis in full, which makes a pivot cheap and the weights exact. Beyond that it factorizes the basis into sparse triangles, with pivots chosen as Markowitz proposed, and passes later exchanges one by one. Trial branches share a factorization instead of repeating it. Moving to another branch exchanges the few columns that differ.
- **Cuts.** Mixed-integer rounding on rows, on rows of the simplex tableau (Gomory cuts) and on paths of rows, with flow covers for fixed costs. Cuts that are not in use leave.
- **Branching.** Both children of the best candidates are tried for a few pivots. A child that is ruled out fixes its variable at once.
- **Threads.** Every worker dives on its own and hands out its oldest nodes, so nobody waits. After a few dives it returns to the open node with the weakest bound, wherever that is.
- **Rounding.** A branch is cut off only if its bound survives a worst-case analysis of the rounding errors ([Neumaier and Shcherbina, 2004](https://doi.org/10.1007/s10107-003-0433-3)). The result then says `rigorous`.
- **Guidance.** Models beyond a few hundred rows start after the presolve of HiGHS. While the search runs, HiGHS collects cuts. If its root bound is clearly better, the search starts again from there.

## Curved models

A curved goal can have many valleys. A local method reports the first one it falls into. [`spatial.hpp`](../native/core/spatial.hpp) looks at all of them, and at the end it knows which one is deepest.

- **Boxes.** The ranges of all decisions form a box. On a box, every function lies between straight lines, so a linear program bounds the goal. Where the bound is not good enough, the box is divided, until no box can hold anything better than the best plan. This is spatial branch and bound, as in BARON, SCIP and others.
- **The best lines.** For a line with slope s, all that matters is the smallest and largest value of f(x) − s x on an interval. Every function here has a closed form for it, so every line is valid by construction, and the best slope at a point is that of the convex envelope.
- **Convexity as a whole.** Norms, softmax and x²/y are convex although their parts are not. They get tangent planes. Quadratic forms are written as sums of squares where that shows convexity. Close to the best plan, second derivatives are bounded with interval arithmetic, and once the goal, together with the limits at their prices, is known to be convex on a box, one plane finishes it.
- **Shorter ranges.** Limits spread through sums and functions in both directions, reduced costs cut off what costs too much, and linear programs shorten ranges for all boxes at once.
- **Rewriting.** log(x/y) becomes log x − log y, terms with the same logarithm are collected, equations with few terms remove decisions, and equations are multiplied by variables where the products exist already ([Sherali and Adams](https://doi.org/10.1137/0403036)).
- **Good plans early.** Sequential linear programs and L-BFGS start from many points, and from the solutions of the relaxations.

The answer is `optimal` if the bound is within a millionth of the value, or within 1e-7 for values near zero. Decisions without limits are fine if the goal itself keeps them from running away. Otherwise EiyaOpt returns the best plan found and asks for limits.

The relaxations use dense linear algebra. Up to a few hundred functions the search is fast. Beyond a few thousand it still improves a plan, but rarely proves it. Models that fall into independent parts are solved part by part, whatever their size.

`minimize(f, bounds)` calls your Python function with decisions instead of numbers. If that yields a formula, all of the above applies. If not, adaptive differential evolution and local searches sample the function, and the result is never called optimal.

Amounts that a yes/no decision switches on get the perspective of their function here as well, so that “pay a fixed price, then a curved one” has a strong relaxation.

## After the answer

[`insights/`](../src/eiyaopt/insights) answers one kind of question per module. All of them solve ordinary models, so the same checks and proofs apply.

- **Balance.** To find the frontier between two goals, the second one is limited step by step and the first one solved at each limit ([Haimes, Lasdon and Wismer, 1971](https://doi.org/10.1109/TSMC.1971.4308298)). A second solve at the value found removes points that only look efficient. The suggested balance is the point farthest from the line between both ends.
- **Few changes.** For every decision with limits, a yes/no variable says whether it differs from the old plan. Their sum is a further goal.
- **Safety.** Every estimate in a limit may be off by a share of its size. A limit keeps a reserve that is large enough for all but the unluckiest combinations ([Bertsimas and Sim, 2004](https://doi.org/10.1287/opre.1030.0065)). The model stays linear, and the promised probability holds for any independent and symmetric errors, so in practice plans do better. Ones that only count, and equations, are taken as exact. A simulation with random numbers then measures how often all limits hold at once.
- **Reasons.** The decision is fixed to the value in question. The difference in the goal is its price, and an infeasible model names the limits in conflict.
- **Advice.** Before anybody solves, limits that can never hold or never matter, decisions without a purpose and mixed units are pointed out.

- **Pictures.** [`pictures/`](../src/eiyaopt/insights/pictures) recognizes what a plan is about: round trips, deliveries, sites, flows, schedules, boxes. The Studio, reports, notebooks, the terminal and the card in AI chats draw the same description. Places are arranged by their distances, since a model contains no map.

A plan that you already have can start the search with `solve(model, start=plan)`. The answer is then never worse.

## Checking the answer

`verify(problem, values)` recomputes every bound, integrality condition, row and the objective in your units, with a default tolerance of 1e-6. If all terms are integers it uses Python's exact integers. Otherwise it uses floating point with compensated sums.

Interval models also come with a certificate. For a maximization with objective c, matrix A and nonnegative row prices y, no feasible plan can be worth more than

$$\sum_i y_i + \sum_j \max\{0, c_j - (A^T y)_j\}.$$

`check_prices` and `eiyaopt check` confirm that this number equals the value of the plan.

| Status | What it means for you |
| --- | --- |
| `optimal` | No better plan exists, within the numerical tolerance of the solver that proved it. The plan passed the check. |
| `feasible` | The plan is valid. The proof is unfinished, so look at `bound` and `gap`. |
| `limit` | Time ran out before a plan was found. |
| `infeasible` | No plan satisfies all constraints. Small models list the rows in conflict, and `relax()` finds the smallest change that helps. |
| `unbounded`, `infeasible_or_unbounded` | A limit is missing, or the model has no solution. |
| `error` | The solver or the check failed. Do not use the values. |

`bound` is an upper bound when you maximize and a lower bound when you minimize.

## Limits

- SOS and semicontinuous variables are out of scope. Conditions and piecewise-linear functions are available through helpers in `Model`, which make them linear exactly.
- LP and MPS files cannot hold nonlinear functions or further goals. Save such models as formula text, JSON or Python.
- Coefficients and bounds up to 1e12 in absolute value, and nonzero coefficients above 1e-12. Mixed units can still cause numerical trouble. Choose units so that typical numbers are neither tiny nor huge.
- LP and MPS files are read by HiGHS. After importing a file with unusual extensions, compare the direction, constant and number of rows. MPS files that maximize should say so with OBJSENSE.
- The time limit is cooperative. Conversion, some native code and the final check can run a little over.
