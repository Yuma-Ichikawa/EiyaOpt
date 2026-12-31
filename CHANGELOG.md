# Changelog

## 0.2.0

**Solving**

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

- Rebuilt the Studio on one [design system](docs/design-system.md), in English and Japanese, with dark mode and phone layouts. A red えいや！ seal marks proven answers.
- Added desktop apps for macOS and Windows.
- Added the `.eiya` text format and export to LP, MPS and Python.
- Added what-if sliders, other plans of similar value, Excel files and HTML reports.
- Added `EiyaOptSolver` for PuLP.
- Added a job queue with the commands of Slurm: `sbatch`, `squeue`, `scancel`, `sacct`, `srun`, `scontrol`.

**AI**

- Added an MCP server over stdio and HTTP, a result view inside chats, a Claude Code plugin, a Claude desktop extension and `/llms.txt`.

**Packaging**

- Prepared the release on PyPI. One wheel per platform contains the native kernels for Python 3.11 and later.

**Changed**

- Messages and documentation are now in English. The Studio still speaks Japanese.
- Several cores are used by default. Pass `threads=1` for the behavior of 0.1.0.
- `Problem` has a new field `quadratic`, and `Options` a new field `threads`.
- Studio files moved to `/assets/`.

## 0.1.0

- Five specialized methods, HiGHS, an independent check of every solution, Python API, command line, HTTP API and Studio.
