# Changelog

## Next

- A [website](https://yuma-ichikawa.github.io/EiyaOpt/) in English and Japanese. Twelve everyday questions are solved there with EiyaOpt, explained, and ready to download.
- A [notebook for the first steps](https://colab.research.google.com/github/Yuma-Ichikawa/EiyaOpt/blob/main/examples/first-steps.ipynb) that runs in Google Colab.
- EiyaOpt is listed in the [registry of MCP servers](https://registry.modelcontextprotocol.io), where AI apps look for tools.
- The commands with `uvx` also work where the usual Python is older than 3.11.
- Quadratic yes/no models return a plan and a limit even if the search is stopped at once. On a slow computer there could be none.
- Reports and the summaries of the GitHub Action link to the website. Pictures in reports have a description for screen readers.

## 0.4.1

- EiyaOpt is on [PyPI](https://pypi.org/project/eiyaopt/): `pip install "eiyaopt[studio]"`. Packages are ready for macOS, Windows and Linux, so nothing has to be compiled.
- The plugin for Claude Code, the hints for missing parts and the documents use it.

## 0.4.0

**Corrected**

- Curved models: a convex quadratic goal whose matrix has dependent columns, together with a linear part, could be rewritten with a huge constant. The tolerance then counted against that constant, and a plan that was not the best could be called `optimal`. **This concerns all earlier versions.** If you solved such models, for example portfolios with a covariance from few observations, please solve them again.

**Solving**

- Deliveries with loads and time windows have a method of their own (engine `routes`). Plans with 50 stops are proven in about a second, and many with 100 in less than a minute. Earlier, 25 stops could stay open. It recognizes the usual ways to write such models.
- Quadratic yes/no models are proven with semidefinite bounds (engine `semidefinite`): maximum cut, equal halves, dense groups, group assignment, quadratic assignment. All 190 problems with up to 150 decisions that we took from the Biq Mac Library are proven within a minute each. Before, dense models with 40 decisions stayed open.
- Portfolios with few positions and regressions with few variables (engine `selection`): hundreds of candidates in about a second.
- Opening sites without capacities (engine `location`): 1,000 customers and 250 sites in about five seconds.
- Round trips are proven with a linear program over edges, for 250 cities in seconds.
- Curved costs behind a yes/no decision have a stronger relaxation.
- LP files with squares can be read by SCIP.
- Values come without the noise of sums and tolerances: 20 instead of 19.999999999999993, and 300 instead of 299.9999999.

**Pictures of plans**

- The Studio draws what a plan is about: routes and round trips on a map, schedules as bars over time, full boxes, who supplies whom, flows in a network. Press a route to see its stops, or open the picture in a large window.
- The same pictures are part of reports, notebooks and the card in AI chats. In a terminal and for assistants, the plan is written out: `Depot → School → Bakery → Depot`.
- Deliveries can be planned from documents: hand over a table of stops and a table of driving times. The plan is compared with the usual way of always driving to the nearest stop.
- `m.draw(plan)` shows the picture in a notebook and saves it as a page.
- Four new examples: delivery routes, a workshop schedule, a shift plan, moving house.
- Large models show their plan first and wide. Opening a model solves it.
- Remarks about many similar limits are one line.

**First steps, and every step after**

- **The cursor stays where you type.** Solving in the background could end an edit, so that “1234567” became “123”. This concerns all earlier versions of the Studio.
- The examples on the home page run without an AI: one press to fill them in, one to get the proven plan.
- Work is kept. Plans and models wait on the home page with their value and time, on phones too. Opening an example again no longer replaces the copy you changed.
- The Mac and Windows apps keep your work, language and settings. Before, they forgot them at every start.
- Enter and the arrows move through a table as in a spreadsheet, and a new row is ready for its name.
- A formula with an error no longer shows the old answer with a seal. One press leads to the line, and a list shows what can be written.
- ⌘K or Ctrl+K finds your models and the examples as well. ⌘S or Ctrl+S saves the model as a file.
- If you go on with something else while an AI reads your documents, you are told when the plan is ready.
- Large models are summed up by kind instead of being cut off.
- “Check for updates” in the settings. It asks GitHub for the version number, and only if you want it to.
- The command line solves a file without further words (`eiya plan.lp`), suggests the command you meant, and says so if a file is missing. `eiya serve` takes the next port if the usual one is in use.

## 0.3.0

EiyaOpt is now free software under the [BSD 3-Clause Clear License](LICENSE).

**After the answer**

- Balance two goals: every point of the curve is a plan that cannot improve in one goal without losing in the other.
- Play it safe: how often a plan survives wrong numbers, and what more certainty costs.
- Change less: a plan for changed numbers that keeps as much as possible of the one in use.
- Why not? What another decision would cost, or which limits forbid it.
- Further goals in a model, in order of importance: `then min within 5%: overtime = 2 a + b`, `then_minimize` in Python, and columns in the Studio.
- Hints about limits that can never hold or never matter, unused decisions and mixed units.
- All of this in the Studio, in Python, on the command line (`tradeoff`, `safety`, `replan`, `why`), over HTTP and for AI assistants.

**Working with other tools**

- Models written for gurobipy run after changing the import to `eiyaopt.compat.gurobi`, including general constraints, several goals, matrix variables and lazy constraints.
- `milp` and `linprog` with the arguments of SciPy, and a solver object for CVXPY.
- Decisions as NumPy arrays: `m.add(A @ x <= b)`, also with sparse matrices.
- A VS Code extension with colors, checks while typing and a live plan.
- A GitHub Action, a Homebrew cask, `%%eiya` cells in notebooks, `eiya watch`, and `eiyaopt worker` for other editors.
- Plans over days can be saved as calendar files.
- The Studio shows plans over two keys as a grid, copies them as one, and can notify you when a long search ends.

**Solving**

- Our branch and cut takes models with up to 20,000 rows, on a sparse factorization of the basis. It joins the race on larger models whose decisions are all whole numbers.
- It returns to the node with the weakest bound regularly, wherever that waits, so that bounds improve sooner.
- `solve(model, start=plan)` starts from a plan that you have and never returns a worse one.

**Changed**

- `eiyaopt.insights` and `eiyaopt.cli` are packages now. Their public names are the same.
- `eiyaopt solve -o` writes `.xlsx`, `.html` and `.ics` files, depending on the name.
- Nothing is uploaded to PyPI automatically.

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
