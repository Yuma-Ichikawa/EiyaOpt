# Working with other apps

| You use | How to connect |
| --- | --- |
| Excel, Numbers, Google Sheets | Export to Excel, edit the sheets, and drop the file on EiyaOpt. You can also paste a range of cells straight into a table of the Studio. “Copy result as a table” takes the answer back. |
| Google, Apple or Outlook calendar | “Calendar (.ics)” in the export menu, if the decisions name days: `shift[Anna,Mon]`, `Anna_2027-01-04`. In a terminal: `eiyaopt solve shifts.eiya -o shifts.ics`. |
| Email or a wiki | Export a report. It is one HTML file that loads nothing from the network. Print it to get a PDF. |
| Claude, Cursor, VS Code, Codex | [Use EiyaOpt from an AI assistant](ai.md) |
| VS Code | Install the `.vsix` file of the [latest release](https://github.com/Yuma-Ichikawa/EiyaOpt/releases/latest). ⌘↩ or Ctrl+Enter shows the plan next to an `.eiya` file and keeps it up to date. |
| Jupyter, pandas | [A cell magic](#notebooks). A result shows itself as a table, and `result.to_frame()` returns a DataFrame. |
| gurobipy | `from eiyaopt.compat import gurobi as gp` ([what is covered](#models-from-other-libraries)) |
| SciPy | `from eiyaopt.compat.scipy import milp, linprog` |
| CVXPY | `problem.solve(solver=EIYAOPT())` |
| PuLP | `problem.solve(EiyaOptSolver())` |
| Pyomo | `SolverFactory("asl:eiyaopt").solve(model)` |
| AMPL, JuMP | Choose the solver `eiyaopt`. They exchange nl and sol files with it. |
| NumPy | `minimize(f, bounds)` reads a formula from your function and proves the answer. |
| Gurobi, CPLEX, HiGHS, SCIP, CBC | Read and write LP and MPS files. |
| QQA | Install the extra `qqa` or `pip install qqa`. Matching models are passed on automatically ([details](gpu.md)). |
| n8n, Zapier, Make, Power Automate | Call `POST /api/solve`. `/openapi.json` describes it. A cloud service needs a [shared server](operations.md). |
| Shortcuts, Raycast, cron | Run `eiyaopt solve plan.xlsx --json`. |
| Any editor | `eiyaopt watch plan.eiya -o plan.html` solves the file again whenever it is saved. |
| GitHub Actions | [Solve a model in a workflow](#github-actions) |
| Slurm | The same commands and options: `eiyaopt sbatch`, `squeue`, `scancel`, `sacct` ([guide](operations.md#queue-long-runs)). |
| Google Colab | [Solve on a Colab GPU](gpu.md#solving-on-a-google-colab-gpu) |

## The Excel layout

Two sheets hold the model. Their columns mean the same as in the Studio. The easiest start is to export a template and change its numbers.

**Decisions**

| Name | Type | Minimum | Maximum | Effect per unit |
| --- | --- | ---: | ---: | ---: |
| chair | Whole number | 0 | | 45 |
| desk | Whole number | 0 | | 70 |

**Limits**

| Name | Relation | Limit | chair | desk |
| --- | --- | ---: | ---: | ---: |
| wood | ≤ | 300 | 2 | 5 |

The sheet “Model” sets the goal to Maximize or Minimize. Japanese headings work too.

## Models from other libraries

**gurobipy.** Change the import, and the model runs with EiyaOpt:

```python
from eiyaopt.compat import gurobi as gp
from eiyaopt.compat.gurobi import GRB

m = gp.Model("plan")
x = m.addVars(3, vtype=GRB.INTEGER, name="x")
m.addConstr(x.sum() <= 10, "total")
m.setObjective(gp.quicksum((i + 1) * x[i] for i in range(3)), GRB.MAXIMIZE)
m.optimize()
print(m.ObjVal, [v.X for v in m.getVars()])
```

Covered: `addVar`, `addVars`, `addMVar`, `addConstr(s)`, quadratic and nonlinear limits, general constraints (max, min, abs, and, or, indicator, piecewise linear, exp, log, power, sin, cos), several goals with `setObjectiveN`, `tupledict`, `tuplelist`, `multidict`, `Pi`, `RC`, `Slack`, `Start`, `computeIIS`, `read`, `write`, and the parameters `TimeLimit`, `MIPGap`, `Threads` and `Seed`. Other parameters are accepted with a warning. Lazy constraints work: the model is solved again until the callback adds nothing. Other callbacks, SOS constraints and semicontinuous variables are not covered. The default gap is 0.01%, as you are used to. This is an independent implementation of the interface. Gurobi is a trademark of Gurobi Optimization, LLC, which is not involved.

**SciPy.** `milp` and `linprog` take the arguments of `scipy.optimize`. The answer has the same fields, plus `result` with everything EiyaOpt knows.

**CVXPY.** Linear and mixed-integer problems:

```python
from eiyaopt.compat.cvxpy import EIYAOPT

problem.solve(solver=EIYAOPT(), time_limit=30)
```

**NumPy.** `model.array((3, 4), "binary")` creates decisions in a grid. `A @ x <= b`, `x.sum(axis=0) == 1` and `c @ x` work as expected, also with sparse matrices, and `result[x]` returns a NumPy array.

## Notebooks

```
%load_ext eiyaopt
```

```
%%eiya plan --time-limit 10
max: 45 chair + 70 desk
wood: 2 chair + 5 desk <= 100
```

The answer appears below the cell, and `plan` holds the result.

## GitHub Actions

```yaml
- uses: Yuma-Ichikawa/EiyaOpt@v0.4.1
  id: plan
  with:
    model: plans/week.eiya
    output: week.html     # optional: .json, .xlsx, .html or .ics
    require: optimal      # fail without a proof. Default: feasible
- run: echo "The value is ${{ steps.plan.outputs.objective }}"
```

The plan appears in the summary of the run. Together with a schedule, this is a planner without a server.

## PuLP

```python
from eiyaopt.pulp_solver import EiyaOptSolver

problem.solve(EiyaOptSolver(timeLimit=60))
```

## Pyomo and AMPL

Pyomo finds the command `eiyaopt` on your path. Nothing else is needed, and nonlinear models work too:

```python
from pyomo.environ import SolverFactory

SolverFactory("asl:eiyaopt").solve(model, options={"time_limit": 60})
```

Options are `time_limit`, `relative_gap`, `threads`, `seed` and `engine`. In AMPL, write `option solver eiyaopt; option eiyaopt_options "time_limit=60";`. A single file is solved by `eiyaopt solve model.nl`.

## HTTP

Start the service with `eiyaopt serve`, then:

```bash
curl -s http://127.0.0.1:8000/api/convert -H 'Content-Type: application/json' \
  -d '{"content": "max: 45 a + 70 b\nwood: 2 a + 5 b <= 100\nint a, b"}' | jq '{model}' \
  | curl -s http://127.0.0.1:8000/api/solve -H 'Content-Type: application/json' -d @- | jq .values
```

Questions about a plan have routes of their own: `/api/tradeoff`, `/api/safety`, `/api/replan`, `/api/why`, `/api/alternatives` and `/api/relax`. `/api/check` judges a plan that was made elsewhere.

## For editors and other programs

`eiyaopt worker` reads one JSON request per line and answers with one JSON event per line, without a network port. The VS Code extension uses it:

```bash
echo '{"op": "solve", "job": {"model": {"sense": "max", "variables": [{"name": "x", "ub": 3}], "objective": {"x": 1}}}}' | eiyaopt worker
```

It sends `ready` first, then `progress` events and one `result` or `error` per request. It ends when its input closes.
