<p align="center"><img src="packaging/icon.png" width="112" alt=""></p>

# EiyaOpt

Enter your limits, such as budget, time and materials. EiyaOpt finds the best plan and explains why. Use it as a Mac or Windows app, in the browser, from Python or the command line, or through Claude and other AI assistants. Solving happens on your computer.

[日本語](README.md)

![The Studio after solving a production plan](docs/images/studio-en.png)

## Get started

**App.** Download the `.dmg` for Mac or `-setup.exe` for Windows from [Releases](https://github.com/Yuma-Ichikawa/EiyaOpt/releases). Until there is a release, take the app from the latest successful CI run under [Actions](https://github.com/Yuma-Ichikawa/EiyaOpt/actions) (GitHub login required). These evaluation builds are unsigned. On a Mac, open the app once, then choose “Open Anyway” in System Settings, Privacy & Security. On Windows, choose “More info”, then “Run anyway”.

**Python 3.11 or later.**

```bash
python -m pip install "eiyaopt[studio] @ git+https://github.com/Yuma-Ichikawa/EiyaOpt"
eiyaopt serve --open
```

## What it does

- Start from eight templates: production, budgets, assignment, transport, blending, locations, bookings and portfolios.
- Edit a table and see the answer change. Paste from Excel, or write formulas or JSON.
- Read which limits matter, what raising them is worth, and how much improvement is possible.
- If no plan fits, see the smallest change of limits that makes one possible.
- Drag a slider to see what a limit is worth, and ask for different plans of similar value.
- Compare scenarios, or move one number and see the effect as a chart.
- Read and write Excel, share an HTML report, or call it from Jupyter, PuLP and HTTP.
- Ask from Claude, Cursor, VS Code and others over MCP ([setup, in Japanese](docs/ai.md); the app's “Connect AI” page is in English).

Every answer is checked against the original model. “Optimal” means proven best. “Feasible” means valid, with the proof unfinished.

## Write a model

```
# Weekly production
max: 45 chair + 70 desk
wood: 2 chair + 5 desk <= 100
labor: 3 chair + 2 desk <= 90
int chair, desk
```

```python
from eiyaopt import parse, solve

r = solve(parse(open("plan.eiya").read()), time_limit=10)
print(r.status, r.objective, r.values)
```

It handles linear, mixed-integer and convex quadratic objectives, conditional constraints, absolute values, maxima and piecewise-linear functions. Existing PuLP programs can call `problem.solve(EiyaOptSolver())` from `eiyaopt.pulp_solver`.

## Performance

**Textbook formulations.** Scheduling, packing, tours and cuts are hard for general solvers when written the usual way. EiyaOpt reads the structure from the rows and switches to a suitable method by itself.

<!-- STRUCTURED-EN -->

**General integer programs.**

<!-- BENCHMARK-EN -->

Measured on an Apple M2. [benchmarks/README.md](benchmarks/README.md) has the conditions and all results (in Japanese). There is no comparison with Gurobi, because its evaluation license restricts publishing results. The same scripts support it if you have a license.

## License

Not decided yet. All rights are reserved until then. `THIRD_PARTY_NOTICES.txt` in the app lists the terms of the bundled software.
