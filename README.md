<p align="center">
  <img src="https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/banner.svg" alt="EiyaOpt. Make the leap. Keep the proof." width="100%">
</p>

<p align="center">
  <b>Find the best plan under your limits, and know that it is the best.</b><br>
  Production, budgets, shifts, routes, timetables. In an app, in Python, or in a chat with your AI.
</p>

<p align="center">
  <a href="#get-started"><img src="https://img.shields.io/badge/Python-3.11%2B-4548ef" alt="Python 3.11 or later"></a>
  <a href="#get-started"><img src="https://img.shields.io/badge/macOS%20%7C%20Windows%20%7C%20Linux-4548ef" alt="macOS, Windows and Linux"></a>
  <a href="https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/ai.md"><img src="https://img.shields.io/badge/MCP-ready-4548ef" alt="MCP ready"></a>
  <a href="https://github.com/Yuma-Ichikawa/EiyaOpt/actions/workflows/ci.yml"><img src="https://github.com/Yuma-Ichikawa/EiyaOpt/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
</p>

<p align="center">
  <a href="#get-started">Get started</a> ·
  <a href="#write-a-model">Write a model</a> ·
  <a href="#ask-your-ai">Ask your AI</a> ·
  <a href="#performance">Performance</a> ·
  <a href="#documentation">Documentation</a>
</p>

![Opening a template, changing a limit and dragging a what-if slider in the Studio](https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/hero.gif)

## What does “eiya” mean?

<img align="right" width="112" alt="The Eiya seal" src="https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/seal.svg">

**Eiya!** (えいや！, *ay-yah*) is what people in Japan shout when they stop hesitating and go for it: jumping into cold water, lifting something heavy, signing the contract. To decide something “by *eiya*” means to trust your gut and leap.

Leaping is good. Leaping blind is expensive. EiyaOpt keeps the boldness and adds the missing part: it finds the best place to land and proves that there is no better one. When the proof is complete, the plan gets the red seal. No proof, no seal.

## Why EiyaOpt

- **Anyone can use it.** Answer three questions, fill in a table, or start from a template. Read the answer in plain words: what to do, which limit holds you back, and what one more unit of it is worth.
- **It proves its answers.** Every plan is checked against your original numbers. You always see whether it is *proven best* or *the best found so far*, and how far it can be from perfect.
- **It recognizes your problem.** Schedules, packing, routes, timetables and more are hard for general solvers in their usual form. EiyaOpt spots the structure and switches to a method made for it. You change nothing.
- **It says what to change.** If no plan fits, it finds the smallest change that makes one possible.
- **It works where you work.** Mac and Windows apps, browser, Python, command line, Excel, PuLP, HTTP, and AI assistants through MCP.
- **It stays with you.** Solving happens on your computer.

## Get started

```bash
pip install "eiyaopt[studio]"
eiyaopt serve --open
```

The Studio opens in your browser. For Python only, `pip install eiyaopt` is enough.

> [!NOTE]
> Version 0.2.0 is being prepared for PyPI. Until it is there, install it with
> `pip install "eiyaopt[studio] @ git+https://github.com/Yuma-Ichikawa/EiyaOpt"`.

**Prefer an app?** Get the `.dmg` for Mac or the `-setup.exe` for Windows from the [releases](https://github.com/Yuma-Ichikawa/EiyaOpt/releases). Before the first release, the latest successful run under [Actions](https://github.com/Yuma-Ichikawa/EiyaOpt/actions) has them too (sign in to GitHub first). The apps are not signed yet, so your system asks once whether to open them: on a Mac under System Settings, Privacy & Security, “Open Anyway”; on Windows under “More info”, “Run anyway”.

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
print(
    plan.status, plan.objective, plan.values
)  # optimal 1760 {'chair': 22, 'desk': 11, 'rush': 0}
```

Conditions, absolute values, maxima, piecewise-linear costs and products of decisions work too. If you already use PuLP, change one line:

```python
from eiyaopt.pulp_solver import EiyaOptSolver  # pip install "eiyaopt[pulp]"

problem.solve(EiyaOptSolver(timeLimit=60))
```

## Ask your AI

Language models are good at understanding your situation and unreliable at finding the best combination. Let each do its part. EiyaOpt is an [MCP](https://modelcontextprotocol.io) server for Claude, Cursor, VS Code, Codex, Gemini CLI, ChatGPT and others:

```bash
claude mcp add --scope user eiyaopt -- eiyaopt mcp
```

> “A chair earns 45 and a desk 70. I have 100 wood and 90 hours. A chair takes 2 wood and 3 hours, a desk 5 and 2. How many of each should I make? Use EiyaOpt.”

The assistant writes the model, and EiyaOpt solves it on your computer and returns a checked plan. The page **Connect AI** in the Studio has the setting for each client, and [the guide](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/ai.md) has the details.

## Performance

![A job shop schedule is solved and proven optimal while the chart shows the bound closing in](https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/race.gif)

### Models written the textbook way

Many everyday problems look harmless and are hard for general solvers in their usual formulation. EiyaOpt reads the structure from the rows and solves the same file with a method that fits.

![Number of problems proven optimal over time for EiyaOpt, HiGHS and SCIP](https://raw.githubusercontent.com/Yuma-Ichikawa/EiyaOpt/main/docs/images/proofs.svg)

<!-- STRUCTURED -->
| Problem | EiyaOpt | HiGHS | SCIP (1 thread) |
| --- | ---: | ---: | ---: |
| Job shop scheduling | **3 of 3 in 7.1 s** | 1 of 3 in 40.7 s | 1 of 3 in 42.4 s |
| Bin packing | **3 of 3 in 0.6 s** | 1 of 3 in 42.1 s | 1 of 3 in 40.0 s |
| Traveling salesman | **3 of 3 in 2.1 s** | 2 of 3 in 43.7 s | 0 of 3 in 60.0 s |
| Delivery routes | 2 of 3 in 21.7 s | 2 of 3 in 41.9 s | 1 of 3 in 47.1 s |
| Timetables (graph coloring) | 2 of 3 in 20.9 s | 1 of 3 in 43.9 s | 1 of 3 in 40.7 s |
| Balancing identical machines | **3 of 3 in 0.0 s** | 1 of 3 in 40.1 s | 1 of 3 in 40.0 s |
| Choices that exclude each other | **3 of 3 in 0.3 s** | 2 of 3 in 28.8 s | 2 of 3 in 33.1 s |
| Facility location | **3 of 3 in 3.4 s** | **3 of 3 in 10.0 s** | **3 of 3 in 21.3 s** |
| Maximum cut | 1 of 3 in 42.6 s | 1 of 3 in 40.6 s | 1 of 3 in 40.4 s |
| All | 23 of 27 in 98.7 s | 14 of 27 in 331.8 s | 11 of 27 in 365.0 s |
<!-- /STRUCTURED -->

Number proven optimal within 20 seconds each, and the total time. We chose problems that suit the specialized methods, so this does not describe the speed on arbitrary models.

### General integer programs

Eighteen instances of [MIPLIB 2017](https://miplib.zib.de/), set aside before any tuning, 20 seconds each:

<!-- BENCHMARK -->
| | Proven | Valid solution | Mean gap to best known | Primal integral | Mean time |
| --- | ---: | ---: | ---: | ---: | ---: |
| EiyaOpt | 7 of 18 | 17 of 18 | 5.8% | 0.049 | 13.7 s |
| HiGHS | 6 of 18 | 17 of 18 | 8.4% | 0.083 | 13.0 s |
| SCIP (1 thread) | 5 of 18 | 16 of 18 | 14.3% | 0.105 | 15.9 s |
<!-- /BENCHMARK -->

For everything without a known structure, HiGHS, CP-SAT and a neighborhood search race on your cores and share what they find. The primal integral rewards good solutions that come early. Lower is better.

Measured once on an Apple M2. All results, the conditions and the scripts are in [benchmarks](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/benchmarks/README.md).

**What about Gurobi?** On general models, commercial solvers such as Gurobi are ahead of every open solver, and EiyaOpt builds on open ones. Where it recognizes the structure, it can win by a wide margin. We cannot publish a comparison, because Gurobi's evaluation license restricts it. If you have a license, `--solvers eiyaopt,gurobi` runs it on your machine.

## Works with

| | |
| --- | --- |
| **Spreadsheets** | Open and save Excel files. Paste cells from Excel, Numbers or Google Sheets |
| **Solvers** | Read and write LP and MPS. Use it from PuLP |
| **Notebooks** | Results show as tables in Jupyter and convert to pandas |
| **AI assistants** | MCP over stdio and HTTP, with an interactive result inside the chat |
| **Automation** | HTTP API with OpenAPI, command line with JSON output |
| **Clusters** | A job queue with the commands of Slurm: `eiyaopt sbatch`, `squeue`, `scancel` |
| **GPUs** | [QQA](https://github.com/Yuma-Ichikawa/QQA4CO) for quadratic binary models, NVIDIA cuOpt, and Google Colab machines |

## Documentation

| I want to | Read |
| --- | --- |
| use it from an AI assistant | [AI assistants](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/ai.md) |
| connect Excel, PuLP or HTTP | [Working with other apps](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/integrations.md) |
| understand the methods and their limits | [How EiyaOpt works](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/architecture.md) |
| solve on a GPU or on Colab | [Using a GPU](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/gpu.md) |
| run a server, queue jobs, publish a release | [Running EiyaOpt as a service](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/operations.md) |
| see the measurements | [Benchmarks](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/benchmarks/README.md) |
| know the rules of the interface | [Studio design system](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/docs/design-system.md) |
| contribute | [Contributing](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/CONTRIBUTING.md), [Changelog](https://github.com/Yuma-Ichikawa/EiyaOpt/blob/main/CHANGELOG.md) |

## License

Not decided yet. Until then, all rights are reserved. The bundled software in the apps is listed in `THIRD_PARTY_NOTICES.txt`.
