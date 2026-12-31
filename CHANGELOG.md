# Changelog

## 0.2.0

**From documents to a plan**

- Drop spreadsheets, Word or PDF files, say what you want, and get a proven plan with its gain over today's plan. In the Studio, with `eiya plan`, and over HTTP ([guide](docs/autopilot.md)).
- The AI can be Claude, any server with the OpenAI protocol, or a GGUF model that EiyaOpt downloads and runs on your computer.
- Models written by the AI run in an interpreter without access to files or the network. Sentences, rules and numbers are checked mechanically.
- A finished plan can be repeated on new files without an AI.

**Solving**

- Added a branch and cut of our own in C++ (engine `eiya`): dual simplex with exact steepest edge, mixed-integer rounding and flow cover cuts, strong branching, parallel search, and bounds that hold in spite of rounding. It runs alone or in the race.
- Added global optimization of nonlinear and nonconvex models (engine `spatial`), our own spatial branch and bound in C++. Products, quotients, powers, `exp`, `log`, `sqrt`, `sin`, `cos`, `tan`, `tanh`, `abs`, `max` and `min` work in the objective and in constraints, with continuous and whole numbers.
- Added `minimize(f, bounds)` and `maximize(f, bounds)` for Python functions. NumPy formulas are read and proven, everything else is sampled.
- Added `portfolio`: HiGHS, CP-SAT and neighborhood search run together and share solutions and bounds. SCIP can join on larger machines (`eiyaopt[scip]`).
- Added recognizers that find scheduling, bin packing, cutting stock, traveling salesman, graph coloring, machine balancing, independent sets, vertex cover and maximum cut inside textbook formulations and switch to a method made for them.
- Vehicle routes with loads or time windows are recognized, and CP-SAT gets a routing constraint for them.
- Linking rows of location models are split into stronger ones.
- Added a test for implied integers, which gives CP-SAT exact proofs on some mixed models.
- Added a weighted local search in C++ that finds first solutions early.
- Added `eiyaopt[qqa]`, which passes unconstrained quadratic binary models to QQA.
- Large LPs now run simplex and interior point methods at the same time.
- Added a route to NVIDIA cuOpt (not yet tested on hardware) and solving on Google Colab GPUs with `--on colab` and `--gres=gpu:T4:1`.
- Models with independent parts are split. Convex quadratic objectives and products with binary variables are supported.
- Added exact linear forms of conditions, absolute values, maxima and piecewise-linear functions.
- Added progress reports, stopping with the best solution so far, and a thread limit.
- Added shadow prices, conflicting constraints, suggested relaxations, scenario comparison and parameter sweeps.

**Studio and apps**

- The search is shown live in 3D: branch and cut as a growing tree, QQA as a cloud that decides. Computers without a graphics processor get a chart.
- Rebuilt the Studio on one [design system](docs/design-system.md), in English and Japanese, with dark mode and phone layouts. A red えいや！ seal marks proven answers.
- Models with two or more curved decisions show their landscape in 3D, with contour lines, limits and the best point.
- Added desktop apps for macOS and Windows.
- Added the `.eiya` text format and export to LP, MPS and Python.
- Added what-if sliders, other plans of similar value, Excel files and HTML reports.
- Added `EiyaOptSolver` for PuLP.
- Added nl files, in text and binary form, and the AMPL calling convention, so Pyomo, JuMP and AMPL can use EiyaOpt as a solver.
- Added `CITATION.cff`, `cite()` and `eiya cite`.
- Added a job queue with the commands of Slurm: `sbatch`, `squeue`, `scancel`, `sacct`, `srun`, `scontrol`.

**AI**

- Added an MCP server over stdio and HTTP, a result view inside chats, a Claude Code plugin, a Claude desktop extension and `/llms.txt`.

**Packaging**

- Prepared the release on PyPI. One wheel per platform contains the native kernels for Python 3.11 and later.

**Changed**

- Messages, documentation and the Studio start in English. The sidebar switches the Studio to Japanese.
- Several cores are used by default. Pass `threads=1` for the behavior of 0.1.0.
- `Problem` has a new field `quadratic`, and `Options` a new field `threads`.
- Studio files moved to `/assets/`.

## 0.1.0

- Five specialized methods, HiGHS, an independent check of every solution, Python API, command line, HTTP API and Studio.
