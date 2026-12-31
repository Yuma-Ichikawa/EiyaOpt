# Working with other apps

| You use | How to connect |
| --- | --- |
| Excel, Numbers, Google Sheets | Export to Excel, edit the sheets, and drop the file on EiyaOpt. You can also paste a range of cells straight into a table of the Studio. “Copy result as a table” takes the answer back. |
| Email or a wiki | Export a report. It is one HTML file that loads nothing from the network. Print it to get a PDF. |
| Claude, Cursor, VS Code, Codex | [Use EiyaOpt from an AI assistant](ai.md) |
| Jupyter, pandas | A result shows itself as a table. `result.to_frame()` returns a DataFrame. |
| PuLP | `problem.solve(EiyaOptSolver())` |
| Pyomo | `SolverFactory("asl:eiyaopt").solve(model)` |
| AMPL, JuMP | Choose the solver `eiyaopt`. They exchange nl and sol files with it. |
| NumPy | `minimize(f, bounds)` reads a formula from your function and proves the answer. |
| Gurobi, CPLEX, HiGHS, SCIP, CBC | Read and write LP and MPS files. |
| QQA | `pip install "eiyaopt[qqa]"`. Matching models are passed on automatically ([details](gpu.md)). |
| n8n, Zapier, Make, Power Automate | Call `POST /api/solve`. `/openapi.json` describes it. A cloud service needs a [shared server](operations.md). |
| Shortcuts, Raycast, cron | Run `eiyaopt solve plan.xlsx --json`. |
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

## PuLP

```python
from eiyaopt.pulp_solver import EiyaOptSolver  # pip install "eiyaopt[pulp]"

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
