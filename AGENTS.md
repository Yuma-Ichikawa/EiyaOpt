# Working on EiyaOpt

EiyaOpt is a Python package (`src/eiyaopt`) with a small C++ extension, a browser Studio written in
plain ES modules, desktop packaging and an MCP server.

## Commands

```bash
python -m pip install -e ".[studio,desktop,pulp,dev]"
python -m pytest -q                    # about half a minute
ruff check . && ruff format --check .
python scripts/check_design.py         # Studio against docs/design-system.md
eiyaopt serve                          # Studio on http://127.0.0.1:8000
python scripts/studio_smoke.py         # needs playwright and a running Studio
```

## Rules that keep results trustworthy

- Every solution passes `verify()` on the original model before it is returned. Never bypass it.
- `optimal` needs a proof: matching bounds or an exhausted search. Otherwise return `feasible`.
- A new special engine needs a recognizer that rejects near misses and a test against exhaustive
  search. Never select a method by names, file names or known optima.
- CP-SAT may only receive models that translate to integers without rounding (`engines/cpsat.py`).
- Tune on the `development` list of `benchmarks/instances.json`. The `holdout` list is for reports.
- QUBO heuristics and quasi-quantum annealing live in QQA4CO. Use the `qqa` package from PyPI and
  improve it there. Do not copy its algorithms into this repository.
- Do not publish Gurobi timings without a license that permits it.

## Studio

- Raw colors, sizes and durations live only in `assets/tokens.css`.
- Text goes through `t()` with Japanese and English entries. Build nodes with `h()`, never
  `innerHTML`: model names are untrusted.
- The content security policy has no `unsafe-*`. Keep it that way.

## Map

| Path | Role |
| --- | --- |
| `solver.py` | Dispatch: special structure, independent blocks, products, race |
| `engines/race.py` | HiGHS, CP-SAT and neighbourhood search on one board |
| `text.py`, `export.py`, `io.py` | Formats |
| `insights.py` | Explanations, relaxation, scenarios |
| `_worker.py`, `workers.py`, `server.py` | Solver processes and HTTP |
| `mcp_server.py`, `assistant.md` | AI integration |
| `jobs.py` | Slurm-style queue |
| `desktop.py`, `packaging/` | Applications |
