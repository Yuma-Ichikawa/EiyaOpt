# Contributing to EiyaOpt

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
python scripts/record_demo.py          # README pictures and animations, same needs plus ffmpeg
```

After changing `native/*.cpp`, install again. The kernels use only the stable ABI of Python 3.11.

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

## Language

- Code, messages and documents are in English. The Studio translates messages with
  `assets/messages.js`. Add the Japanese there when you add a message.
- えいや appears in Japanese only as the seal and where the name is explained.

## Studio

- Raw colors, sizes and durations live only in `assets/tokens.css`.
- Text goes through `t()` with English and Japanese entries. Build nodes with `h()`, never
  `innerHTML`: model names are untrusted.
- The えいや！ seal marks proven answers only.
- The content security policy has no `unsafe-*`. Keep it that way.

## Map

| Path | Role |
| --- | --- |
| `solver.py` | Dispatch: special structure, independent blocks, products, race |
| `engines/race.py` | HiGHS, CP-SAT, SCIP and neighbourhood search on one board |
| `engines/graphs.py`, `makespan.py`, `packing.py`, `tour.py` | Recognized structures |
| `text.py`, `export.py`, `io.py` | Formats |
| `insights.py` | Explanations, relaxation, scenarios |
| `_worker.py`, `workers.py`, `server.py` | Solver processes and HTTP |
| `mcp_server.py`, `assistant.md` | AI integration |
| `jobs.py` | Slurm-style queue |
| `desktop.py`, `packaging/` | Applications |
