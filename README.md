<p align="center">
  <img src="https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/banner.svg" alt="EiyaOpt. Make the leap. Keep the proof." width="100%">
</p>

<p align="center">
  <b>Drop your spreadsheets. Get the best plan, and the proof.</b><br>
  Shifts, deliveries, budgets, prices, production. No mathematics needed.
</p>

<p align="center">
  <a href="https://github.com/Yuma-Ichikawa/EiyaOpt/releases/latest/download/EiyaOpt-mac-apple-silicon.dmg"><img src="https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/download-mac.svg" height="60" alt="Download for Mac with Apple silicon"></a>&nbsp;
  <a href="https://github.com/Yuma-Ichikawa/EiyaOpt/releases/latest/download/EiyaOpt-windows-setup.exe"><img src="https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/download-windows.svg" height="60" alt="Download for Windows"></a>&nbsp;
  <a href="https://github.com/Yuma-Ichikawa/EiyaOpt/releases/latest/download/EiyaOpt-mac-intel.dmg"><img src="https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/download-mac-intel.svg" height="60" alt="Download for Mac with Intel"></a>
</p>

<p align="center">
  or with Homebrew, VS Code or Python: <a href="#get-started">get started</a>
</p>

<p align="center">
  <a href="#get-started"><img src="https://img.shields.io/badge/Python-3.11%2B-4548ef" alt="Python 3.11 or later"></a>
  <a href="#get-started"><img src="https://img.shields.io/badge/macOS%20%7C%20Windows%20%7C%20Linux-4548ef" alt="macOS, Windows and Linux"></a>
  <a href="https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/ai.md"><img src="https://img.shields.io/badge/MCP-ready-4548ef" alt="MCP ready"></a>
  <a href="https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-BSD--3--Clause--Clear-4548ef" alt="License: BSD 3-Clause Clear"></a>
  <a href="https://github.com/Yuma-Ichikawa/EiyaOpt/actions/workflows/ci.yml"><img src="https://github.com/Yuma-Ichikawa/EiyaOpt/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
</p>

<p align="center">
  <a href="#get-started">Get started</a> ·
  <a href="#hand-it-over">Hand it over</a> ·
  <a href="#write-a-model">Write a model</a> ·
  <a href="#after-the-answer">After the answer</a> ·
  <a href="#almost-any-goal">Almost any goal</a> ·
  <a href="#performance">Performance</a> ·
  <a href="#documentation">Documentation</a> ·
  <a href="#cite">Cite</a>
</p>

![Staff lists are dropped into the Studio, an AI on the same computer reads them, and a proven shift plan appears next to today’s plan](https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/hero.gif)

## What does “eiya” mean?

<img align="right" width="112" alt="The Eiya seal" src="https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/seal.svg">

**Eiya!** (えいや！, *ay-yah*) is what people in Japan shout when they stop hesitating and go for it: jumping into cold water, lifting something heavy, signing the contract. To decide something “by *eiya*” means to trust your gut and leap.

Leaping is good. Leaping blind is expensive. EiyaOpt keeps the boldness and adds the missing part: it finds the best place to land and proves that there is no better one. When the proof is complete, the plan gets the red seal. No proof, no seal.

## Hand it over

1. **Drop** your tables and notes: Excel, CSV, Word, PDF.
2. **Say** what you want: “Cover every day at the lowest wages.”
3. **Get** the best plan, what it gains over today’s plan, and the seal that proves it.

An AI reads the material and writes the model. A solver finds the plan. You choose the AI: a free model **on your own computer**, so that nothing leaves it, or **Claude**, or any server you already use. The recording above uses the free one, with the waiting time in fast motion. On a laptop with an M2 chip it needs one to six minutes.

Letting a language model decide would be a gamble. So it never does. Every sentence of yours must become a rule or is shown to you, every rule must be in the model, numbers come straight from your tables, and the gain is calculated. [How this works](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/autopilot.md)

Next week, drop the new files. The same plan runs again in seconds, without an AI.

## Why EiyaOpt

- **It proves its answers.** You always see whether a plan is *proven best* or *the best found so far*, and how far it can be from perfect.
- **It has a solver of its own.** Small, hard integer programs go to a branch and cut written for speed, whose bounds hold in spite of rounding errors. HiGHS, CP-SAT and a neighborhood search race beside it.
- **It takes almost any goal.** Linear or curved, smooth or not, with whole numbers or without. If a formula exists, it looks for the global optimum and a proof.
- **It recognizes your problem.** Schedules, packing, routes and timetables are hard for general solvers in their usual form. EiyaOpt spots the structure and switches to a method made for it.
- **It goes on after the answer.** What does one goal cost the other? Does the plan survive wrong numbers? How few changes are enough? If no plan fits, what has to give?
- **It works where you work.** Mac and Windows apps, browser, VS Code, notebooks, command line, Excel, GitHub Actions, HTTP, and AI assistants through MCP. Models for gurobipy, PuLP, Pyomo, CVXPY and SciPy run almost unchanged.

## Get started

**As an app.** Download it with the buttons at the top, or pick a file from the [latest release](https://github.com/Yuma-Ichikawa/EiyaOpt/releases/latest). Everything is included. The apps are not signed yet, so your system asks once whether to open them: on a Mac under System Settings, Privacy & Security, “Open Anyway”; on Windows under “More info”, “Run anyway”.

On a Mac with [Homebrew](https://brew.sh):

```bash
brew tap yuma-ichikawa/eiyaopt https://github.com/Yuma-Ichikawa/EiyaOpt
brew install --cask eiyaopt
```

**With Python 3.11 or later:**

```bash
pip install "eiyaopt[studio] @ git+https://github.com/Yuma-Ichikawa/EiyaOpt"
eiyaopt serve --open
```

> [!NOTE]
> EiyaOpt is not on PyPI yet, so install it from here and nowhere else. This needs a C++ compiler. Without one, download the wheel for your system from the [latest release](https://github.com/Yuma-Ichikawa/EiyaOpt/releases/latest) and pass its file name to `pip install`.

The Studio opens in your browser. Press **Choose an AI** once, then drop your files. In a terminal:

```bash
eiya plan staff.csv need.csv -g "Cover every day at the lowest wages" -o plan.xlsx
```

For Python only, leave out `[studio]`.

**In VS Code.** The `.vsix` file of the [latest release](https://github.com/Yuma-Ichikawa/EiyaOpt/releases/latest) adds colors, checks while you type, and the plan next to the model. Install it with “Install from VSIX…” in the extensions view.

## Write a model

Write it the way you would on paper:

```
# Weekly production
max: 45 chair + 70 desk
wood: 2 chair + 5 desk <= 100
labor: 3 chair + 2 desk <= 90
int chair, desk
```

```console
$ eiya solve plan.eiya
Weekly production

  1,760   Eiya! Proven optimal
  The maximum is 1,760. No better plan exists.

  chair  22
  desk   11

  · Main drivers: chair = 22, desk = 11.
  optimal · highs · 0.009 s
```

`eiya` is short for `eiyaopt`.

Or in Python:

```python
from eiyaopt import Model

m = Model("Weekly production")
chair, desk = m.integer("chair", ub=100), m.integer("desk", ub=100)
m.add(2 * chair + 5 * desk <= 100, "wood")
m.add(3 * chair + 2 * desk <= 90, "labor")

rush = m.binary("rush")
m.indicator(rush, chair + desk <= 20)  # a rush order leaves time for 20 pieces
m.maximize(45 * chair + 70 * desk + 100 * rush)

plan = m.solve(time_limit=10)
print(plan.status, plan.objective)  # optimal 1760
print(plan.values)  # {'chair': 22, 'desk': 11, 'rush': 0}
```

With NumPy and SciPy matrices:

```python
x = m.array(5000, "binary")
m.add(A @ x <= b)  # A may be sparse
m.maximize(c @ x)
```

**Already have a model?** Change one line:

```python
from eiyaopt.compat import gurobi as gp  # instead of: import gurobipy as gp

problem.solve(EiyaOptSolver(timeLimit=60))  # PuLP
SolverFactory("asl:eiyaopt").solve(model)  # Pyomo
problem.solve(solver=EIYAOPT())  # CVXPY
```

[What is covered](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/integrations.md#models-from-other-libraries)

## After the answer

The best plan is rarely the end of the conversation. EiyaOpt answers what people ask next:

![The Studio balances profit against wood on a curve, then shows what it costs to be safe against wrong numbers](https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/further.gif)

| You ask | In the Studio | In a terminal |
| --- | --- | --- |
| What does one goal cost the other? | Balance two goals | `eiya tradeoff plan.eiya --goal wood` |
| What if our numbers are a little wrong? | Play it safe | `eiya safety plan.eiya --spread 10` |
| Something changed. How do we keep most of the plan? | Use this plan, Change less | `eiya replan new.eiya --from plan.json` |
| Why not two more desks? | Press the name | `eiya why plan.eiya desk 13` |
| What else is almost as good? | Find other plans | |
| Nothing fits. What has to give? | Suggest what to relax | `eiya relax plan.eiya` |

Every point of every curve is solved with a proof, not interpolated. A second goal can also be part of the model:

```
max: 45 chair + 70 desk
then min within 5%: overtime = 2 chair + desk
```

First the profit. Then, among all plans that give up at most 5% of it, the least overtime.

## Almost any goal

Write `exp`, `log`, `sqrt`, `sin`, `cos`, `tanh`, `abs`, `max`, `min`, products, quotients and powers wherever you like, in the goal and in the limits:

```
# Two prices that influence each other
max: (red - 12) * 900 exp(0.01 blue - 0.05 red) + (blue - 20) * 1400 exp(0.01 red - 0.05 blue)
stock: 900 exp(0.01 blue - 0.05 red) + 1400 exp(0.01 red - 0.05 blue) <= 420
red <= 90
blue <= 90
```

![The Studio solves a pricing model and shows its landscape: a hill in 3D whose dim part breaks the stock limit, with a pin on the best prices](https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/ground.gif)

Such goals have hills and valleys, and most methods stop in the first valley. EiyaOpt divides the whole range into boxes, bounds each of them, and stops when no box can hold anything better.

A Python function works as well. If it only calculates, EiyaOpt reads its formula and proves the answer:

```python
import numpy as np
from eiyaopt import minimize


def valley(x):  # Rosenbrock's function, a classic trap
    return np.sum(100 * (x[1:] - x[:-1] ** 2) ** 2 + (1 - x[:-1]) ** 2)


minimize(valley, [(-5, 5)] * 100)  # optimal 0, at (1, 1, ..., 1)
```

A function that calls a simulation or branches on its arguments cannot be read. It is sampled instead, and the result says that nothing is proven.

## Inside your AI assistant

EiyaOpt is also an [MCP](https://modelcontextprotocol.io) server for Claude, Cursor, VS Code, Codex, Gemini CLI, ChatGPT and others:

```bash
claude mcp add --scope user eiyaopt -- eiyaopt mcp
```

The assistant writes the model, and EiyaOpt solves it on your computer. [Setup for each client](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/ai.md)

## Performance

<p>
  <img src="https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/tree.gif" width="49%" alt="Branch and cut in 3D: a tree grows from the orange plane of the theoretical limit up to the blue plane of the best plan">
  <img src="https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/cloud.gif" width="49%" alt="Quasi-quantum annealing in 3D: a cloud of undecided points splits into two sides of a network">
</p>

The Studio shows the real search while it runs. Left, branch and cut: branches grow from the theoretical limit (orange) towards the best plan (blue), and the proof is complete when both meet. Right, [quasi-quantum annealing](https://github.com/Yuma-Ichikawa/QQA4CO) splitting a network in two.

### Models written the textbook way

Many everyday problems look harmless and are hard for general solvers in their usual formulation. EiyaOpt reads the structure from the rows and solves the same file with a method that fits.

![Number of problems proven optimal over time for EiyaOpt, HiGHS and SCIP](https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/proofs.svg)

<!-- STRUCTURED -->
| Problem | EiyaOpt | HiGHS | SCIP (1 thread) |
| --- | ---: | ---: | ---: |
| Job shop scheduling | **3 of 3 in 7.4 s** | 1 of 3 in 40.7 s | 1 of 3 in 42.4 s |
| Bin packing | **3 of 3 in 0.7 s** | 1 of 3 in 42.1 s | 1 of 3 in 40.0 s |
| Traveling salesman | **3 of 3 in 2.1 s** | 2 of 3 in 43.7 s | 0 of 3 in 60.0 s |
| Delivery routes | 2 of 3 in 21.3 s | 2 of 3 in 41.9 s | 1 of 3 in 47.1 s |
| Timetables (graph coloring) | 2 of 3 in 20.9 s | 1 of 3 in 43.9 s | 1 of 3 in 40.7 s |
| Balancing identical machines | **3 of 3 in 0.0 s** | 1 of 3 in 40.1 s | 1 of 3 in 40.0 s |
| Choices that exclude each other | **3 of 3 in 0.3 s** | 2 of 3 in 28.8 s | 2 of 3 in 33.1 s |
| Facility location | **3 of 3 in 4.0 s** | **3 of 3 in 10.0 s** | **3 of 3 in 21.3 s** |
| Choosing under several budgets | **3 of 3 in 17.1 s** | 2 of 3 in 22.2 s | 2 of 3 in 22.6 s |
| Maximum cut | 1 of 3 in 42.2 s | 1 of 3 in 40.6 s | 1 of 3 in 40.4 s |
| All | 26 of 30 in 116.0 s | 16 of 30 in 353.9 s | 13 of 30 in 387.6 s |
<!-- /STRUCTURED -->

Number proven optimal within 20 seconds each, and the total time. We chose problems that suit the specialized methods, so this does not describe the speed on arbitrary models.

### Small and hard

A few dozen rows can keep a solver busy for a long time. This is what our own branch and cut is made for. Four classics from [MIPLIB](https://miplib.zib.de/), time until the proof:

<!-- SMALL -->
| | EiyaOpt | HiGHS | SCIP (1 thread) |
| --- | ---: | ---: | ---: |
| markshare_4_0 | **0.01 s** | 24.7 s | not in 60 s |
| mas76 | **6.11 s** | 22.6 s | 57.1 s |
| misc07 | 5.7 s | 10.4 s | **5.61 s** |
| pk1 | **7.63 s** | 31.9 s | not in 60 s |
<!-- /SMALL -->

We used these four while building the solver, so read them as its strong side and not as an average.

### Curved goals and limits

Eighty problems with products, powers, logarithms and more from [MINLPLib](https://www.minlplib.org/), set aside before any tuning, 10 seconds each:

<!-- NONLINEAR -->
| | Proven optimal | Best known value found | Total time |
| --- | ---: | ---: | ---: |
| EiyaOpt | 68 of 80 | 75 of 80 | 127 s |
| EiyaOpt (1 thread) | 68 of 80 | 75 of 80 | 148 s |
| SCIP (1 thread) | 69 of 80 | 76 of 80 | 153 s |
<!-- /NONLINEAR -->

SCIP is among the strongest open solvers for this class. On these small problems, with one thread each, the two are level: each proves a few that the other does not.

### General integer programs

Eighteen instances of [MIPLIB 2017](https://miplib.zib.de/), set aside before any tuning, 20 seconds each:

<!-- BENCHMARK -->
| | Proven | Valid solution | Mean gap to best known | Primal integral | Mean time |
| --- | ---: | ---: | ---: | ---: | ---: |
| EiyaOpt | 7 of 18 | 17 of 18 | 6.0% | 0.054 | 13.5 s |
| HiGHS | 6 of 18 | 17 of 18 | 8.4% | 0.083 | 13.0 s |
| SCIP (1 thread) | 5 of 18 | 16 of 18 | 14.3% | 0.105 | 15.9 s |
<!-- /BENCHMARK -->

For everything without a known structure, our branch and cut, HiGHS, CP-SAT and a neighborhood search race on your cores and share what they find. The primal integral rewards good solutions that come early. Lower is better.

Measured once on an Apple M2. All results, the conditions and the scripts are in [benchmarks](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/benchmarks/README.md).

**What about Gurobi?** On general models, commercial solvers such as Gurobi are ahead of every open solver, and EiyaOpt builds on open ones. Where it recognizes the structure, it can win by a wide margin. We cannot publish a comparison, because Gurobi's evaluation license restricts it. If you have a license, `--solvers eiyaopt,gurobi` runs it on your machine.

## Works with

| | |
| --- | --- |
| **Spreadsheets** | Open and save Excel files. Paste cells from Excel, Numbers or Google Sheets, and copy a plan back as a grid |
| **Calendars** | Save a shift plan as `.ics` for Google, Apple or Outlook calendars |
| **Libraries** | Run models written for gurobipy, PuLP, Pyomo, CVXPY and `scipy.optimize.milp`. JuMP and AMPL connect through nl files |
| **Other solvers** | Read and write LP and MPS |
| **Notebooks** | `%load_ext eiyaopt`, then `%%eiya` solves the cell. Results convert to pandas |
| **VS Code** | Colors, checks and a live plan for `.eiya` files |
| **GitHub** | `uses: Yuma-Ichikawa/EiyaOpt@v0.3.0` solves a model in a workflow and writes the plan into its summary |
| **AI assistants** | MCP over stdio and HTTP, with an interactive result inside the chat |
| **Automation** | HTTP API with OpenAPI, command line with JSON output, `eiya watch` solves a file again whenever it is saved |
| **Clusters** | A job queue with the commands of Slurm: `eiyaopt sbatch`, `squeue`, `scancel` |
| **GPUs** | [QQA](https://github.com/Yuma-Ichikawa/QQA4CO) for quadratic binary models, NVIDIA cuOpt, and Google Colab machines |

## Documentation

| I want to | Read |
| --- | --- |
| write models in Python | [Using EiyaOpt from Python](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/python.md) |
| turn documents into a plan | [From documents to a proven plan](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/autopilot.md) |
| use it from an AI assistant | [AI assistants](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/ai.md) |
| connect Excel, Python libraries, VS Code or HTTP | [Working with other apps](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/integrations.md) |
| understand the methods and their limits | [How EiyaOpt works](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/architecture.md) |
| solve on a GPU or on Colab | [Using a GPU](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/gpu.md) |
| run a server, queue jobs, publish a release | [Running EiyaOpt as a service](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/operations.md) |
| see the measurements | [Benchmarks](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/benchmarks/README.md) |
| know the rules of the interface | [Studio design system](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/design-system.md) |
| contribute | [Contributing](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/CONTRIBUTING.md), [Changelog](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/CHANGELOG.md) |

## Cite

If EiyaOpt helps your research, please cite it. `eiya cite` prints the same entries, and GitHub shows them under “Cite this repository”.

```bibtex
@software{ichikawa2026eiyaopt,
  author  = {Ichikawa, Yuma},
  title   = {{EiyaOpt}: Optimization with proofs},
  year    = {2026},
  version = {0.3.0},
  url     = {https://github.com/Yuma-Ichikawa/EiyaOpt}
}
```

Quadratic binary models are searched by quasi-quantum annealing ([QQA](https://github.com/Yuma-Ichikawa/QQA4CO)). If a result names the engine `qubo`, please cite the first paper too. The other two introduce the continuous relaxations that it builds on.

```bibtex
@inproceedings{ichikawa2025optimization,
  title     = {Optimization by Parallel Quasi-Quantum Annealing with Gradient-Based Sampling},
  author    = {Ichikawa, Yuma and Arai, Yamato},
  booktitle = {The Thirteenth International Conference on Learning Representations},
  year      = {2025},
  url       = {https://openreview.net/forum?id=9EfBeXaXf0}
}

@inproceedings{ichikawa2024controlling,
  title     = {Controlling Continuous Relaxation for Combinatorial Optimization},
  author    = {Ichikawa, Yuma},
  booktitle = {Advances in Neural Information Processing Systems},
  volume    = {37},
  pages     = {47189--47216},
  year      = {2024},
  doi       = {10.52202/079017-1495}
}

@article{ichikawa2025continuous,
  title   = {Continuous Parallel Relaxation for Finding Diverse Solutions in Combinatorial Optimization Problems},
  author  = {Ichikawa, Yuma and Iwashita, Hiroaki},
  journal = {Transactions on Machine Learning Research},
  issn    = {2835-8856},
  year    = {2025},
  url     = {https://openreview.net/forum?id=ix33zd5zCw}
}
```

## License

[BSD 3-Clause Clear](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/LICENSE). Use it, change it and ship it, also in commercial products, as long as the notice stays with it. The license grants no patent rights. The apps list the software they bundle in `THIRD_PARTY_NOTICES.txt`.
