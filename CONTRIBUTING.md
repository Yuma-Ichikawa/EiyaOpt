# Contributing to EiyaOpt

Thank you for your interest. Every kind of help counts:

- **Report** what does not work, or a plan that looks wrong. A small model that shows it is worth a lot.
- **Tell us** about a decision from your work that EiyaOpt should handle.
- **Improve** the code or the texts. For larger changes, please [open an issue](https://github.com/Yuma-Ichikawa/EiyaOpt/issues/new/choose) first, so that no work is wasted.

Please be kind and patient with each other. By contributing you agree that your work is published under the [license of EiyaOpt](LICENSE).

The project is a Python package (`src/eiyaopt`) with a C++ extension, a browser Studio written in
plain ES modules, desktop packaging and an MCP server.

## Commands

```bash
python -m pip install -e ".[studio,desktop,pulp,dev]"
python -m pytest -q                    # about half a minute
ruff check . && ruff format --check .
python scripts/check_design.py         # Studio against docs/design-system.md
eiyaopt serve                          # Studio on http://127.0.0.1:8000
python scripts/studio_smoke.py         # needs playwright and a running Studio
python scripts/record_demo.py          # README pictures and animations, same needs plus ffmpeg
python scripts/render_benchmark.py     # tables and charts from benchmarks/reports
python site/build.py _site             # the website, with every example solved anew
```

After changing `native/*.cpp`, install again. The kernels use only the stable ABI of Python 3.11.

## Rules that keep results trustworthy

- Every solution passes `verify()` on the original model before it is returned. Never bypass it.
- `optimal` needs a proof: matching bounds or an exhausted search. Otherwise return `feasible`.
- A new special engine needs a recognizer that rejects near misses and a test against exhaustive
  search. Never select a method by names, file names or known optima.
- CP-SAT may only receive models that translate to integers without rounding (`engines/solvers/cpsat/`).
- Tune on the `development` list of `benchmarks/instances.json`. The `holdout` list is for reports.
- QUBO heuristics and quasi-quantum annealing live in QQA4CO. Use the `qqa` package from PyPI and
  improve it there. Do not copy its algorithms into this repository.
- Do not publish Gurobi timings without a license that permits it.

- What an AI writes is never executed by Python. It goes through `autopilot/recipe/`, whose tests include attempts to escape.
- Text of an AI is shown as text. Its numbers are checked, and gains are calculated.

## Language

- Code, messages and documents are in English. The Studio translates messages with
  `assets/messages.js`. Add the Japanese there when you add a message.
- えいや appears in Japanese only as the seal and where the name is explained.

## Studio

- Raw colors, sizes and durations live only in `assets/tokens.css`.
- Text goes through `t()` with English and Japanese entries. Build nodes with `h()`, never
  `innerHTML`: model names are untrusted.
- The えいや！ seal marks proven answers only.
- Work in the background never moves the cursor, and never throws away what was typed.
- The content security policy has no `unsafe-*`. Keep it that way.

## Map

| Path | Role |
| --- | --- |
| `native/core/` | Our solvers in C++. Shared: `model`, `lp` (dual simplex) on `dense` or `factors` (the two forms of a basis), `rigor` (bounds that hold despite rounding). Branch and cut: `propagate`, `cuts`, `search`. Curved models: `curves` (lines), `switches` (perspectives), `composites` and `curvature` (convexity), `landscape`, `climb` and `descent` (local search), `spatial` (boxes). Structures: `deliveries` (routes as labels, ruin and recreate), `selection` and `quadratic` (amounts with switches), `spins` and `spectral` (semidefinite bounds) |
| `solver.py` | Dispatch, one small step after the other, and the final check |
| `engines/goals.py` | Several goals in order of importance |
| `expressions.py`, `functions.py`, `model.py`, `definitions.py` | What people write in Python, and the value of functions |
| `arrays.py` | Decisions and limits in the shape of NumPy arrays |
| `callables.py` | Python functions as objectives |
| `compat/` | Interfaces in the style of gurobipy, SciPy and CVXPY |
| `engines/structures/` | One recognizer and one method per known structure. `routes/` is a package: `model` reads, `columns` prices, `choice` decides, `search` leads |
| `engines/rewrite/` | Reformulations that keep every plan: `blocks`, `products`, `functions`, `nested`, `eliminate`, `convexify`, `squares`, `tighten`, `implied` |
| `engines/solvers/` | Our solvers, HiGHS, CP-SAT, SCIP and cuOpt behind one small interface |
| `engines/parts.py`, `engines/binary.py` | Independent parts, and quadratic models of yes/no decisions |
| `engines/race/` | The board, the line-up, neighbourhood search and the race itself |
| `autopilot/` | Documents to plan: `documents` and `material`, `brains/` (AI connections), `local/` (GGUF models), `recipe/` (safe interpreter), `agent` (the steps), `checks`, `impact` (gain) |
| `engines/view.py`, `landscape.py` | Data for the 3D views |
| `text/`, `export.py`, `io.py`, `workbook.py`, `calendars.py`, `notebook.py`, `ampl/` | Formats |
| `insights/` | One question about a plan per module: `story`, `relaxation`, `others`, `scenarios`, `tradeoff`, `replanning`, `safety`, `reasons`, `advice`. `pictures/` draws plans: one recognizer per kind, then `drawing` (SVG) and `words` (text) |
| `templates.py`, `showcase.py` | Ready-made models, as text and built in Python |
| `cli/` | Command line: `questions` and `watch`, `slurm`, `show`, `serve` |
| `_worker.py`, `workers.py`, `server.py`, `web/` | Solver processes and HTTP |
| `mcp_server.py`, `assistant.md` | AI integration |
| `jobs.py` | Slurm-style queue |
| `desktop.py`, `updates.py`, `packaging/`, `Casks/` | Applications, and the question for a newer version |
| `plugins/` | `vscode` and `eiyaopt` for Claude Code |
| `action.yml`, `scripts/action.py` | The GitHub Action |
| `site/` | The website: `texts` says it in two languages, `build` solves the examples and writes the pages |
| `server.json` | The entry for the registry of MCP servers |
