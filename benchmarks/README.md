# Benchmarks

Four scripts measure four different things. [structured.py](structured.py) uses combinatorial problems written the way a textbook would. [compare.py](compare.py) uses general mixed-integer programs from MIPLIB. Both compare EiyaOpt with HiGHS and SCIP, and with Gurobi if you have a license. [nonlinear.py](nonlinear.py) uses nonlinear and nonconvex problems from MINLPLib. [run.py](run.py) measures what the specialized methods gain on small synthetic problems.

**Conditions.** Apple M2 with 8 cores and 24 GB of memory. 20 seconds per problem, one run each, target gap 0. EiyaOpt and HiGHS use 8 threads. SCIP uses one, because the packaged version searches a single tree. Every returned point is checked against the original rows.

## Textbook formulations

Every solver gets the same linear model. For maximum cut, EiyaOpt gets the quadratic form and the others the standard linearization. EiyaOpt recognizes the structure from rows and coefficients alone.

<!-- STRUCTURED-DETAIL -->
| Problem | EiyaOpt, s | value | HiGHS, s | value | SCIP (1 thread), s | value |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| jobshop-ft10 | **5.42** | 930 | > 20 | 1,020 | > 20 | 969 |
| jobshop-8x8 | **0.65** | 691 | **0.74** | 691 | **2.44** | 691 |
| jobshop-15x5 | **1.28** | 857 | > 20 | 894 | > 20 | 857 |
| packing-60 | **0.01** | 20 | **2.06** | 20 | **0.02** | 20 |
| packing-120 | **0.09** | 42 | > 20 | 44 | > 20 | 43 |
| packing-250 | **0.56** | 85 | > 20 | 90 | > 20 | 89 |
| tour-25 | **0.13** | 4,691 | **8.36** | 4,691 | > 20 | 4,691 |
| tour-50 | **0.30** | 5,659 | **15.34** | 5,659 | > 20 | 6,288 |
| tour-100 | **1.71** | 7,744 | > 20 | 10,094 | > 20 | 53,725 |
| routes-12 | **0.44** | 476 | **2.23** | 476 | **7.13** | 476 |
| routes-20 | **0.85** | 517 | > 20 | 521 | > 20 | 517 |
| routes-25-windows | > 20 | 747 | **19.65** | 747 | > 20 | 747 |
| coloring-30 | **0.25** | 6 | **3.92** | 6 | **0.68** | 6 |
| coloring-50 | **0.65** | 8 | > 20 | 8 | > 20 | 8 |
| coloring-70 | > 20 | 12 | > 20 | 12 | > 20 | 16 |
| balance-20x4 | **0.00** | 294 | **0.08** | 294 | **0.04** | 294 |
| balance-40x12 | **0.00** | 196 | > 20 | 197 | > 20 | 197 |
| balance-100x30 | **0.01** | 213 | > 20 | 217 | > 20 | 216 |
| independent-80 | **0.01** | 459 | **0.31** | 459 | **0.31** | 459 |
| independent-150 | **0.03** | 443 | **8.46** | 443 | **12.78** | 443 |
| independent-300 | **0.23** | 438 | > 20 | 438 | > 20 | 312 |
| location-80 | **0.10** | 7,564 | **0.34** | 7,564 | **0.22** | 7,564 |
| location-200 | **0.52** | 14,735 | **2.12** | 14,735 | **2.94** | 14,735 |
| location-400 | **3.40** | 23,144 | **7.53** | 23,144 | **18.10** | 23,144 |
| budgets-100x5 | **0.22** | 44,441 | **1.15** | 44,441 | **1.80** | 44,441 |
| budgets-250x5 | **0.49** | 110,166 | **1.02** | 110,166 | **0.76** | 110,166 |
| budgets-150x10 | **16.43** | 64,951 | > 20 | 64,951 | > 20 | 64,951 |
| cut-60 | **2.17** | 135 | **0.62** | 135 | **0.36** | 135 |
| cut-200 | > 20 | 463 | > 20 | 457 | > 20 | 462 |
| cut-1000 | > 20 | 3,565 | > 20 | 3,523 | > 20 | 2,237 |
<!-- /STRUCTURED-DETAIL -->

`jobshop-ft10` is the 10 × 10 job shop of Fisher and Thompson (1963). It stayed open for 26 years. Its optimal value is 930.

These problems were chosen because they suit the specialized methods. They do not describe the speed on arbitrary models.

The EiyaOpt rows were measured again after its last change. HiGHS and SCIP keep their earlier runs on the same machine.

## Curved goals and limits

160 solved nonlinear problems of [MINLPLib](https://www.minlplib.org) with at most 100 variables and 100 rows, chosen by the hash of their names and split into a development and a holdout half ([list](nonlinear.json)). This is the holdout half, with 10 seconds per problem. SCIP searches a single tree here. A proof counts only if its value agrees with the best known one.

<!-- NONLINEAR -->
| | Proven optimal | Best known value found | Total time |
| --- | ---: | ---: | ---: |
| EiyaOpt | 68 of 80 | 75 of 80 | 127 s |
| EiyaOpt (1 thread) | 68 of 80 | 75 of 80 | 148 s |
| SCIP (1 thread) | 69 of 80 | 76 of 80 | 153 s |
<!-- /NONLINEAR -->

Six problems ran at the same time on one thread each, and one at a time with eight threads. The rows of single problems are in [reports/nonlinear.json](reports/nonlinear.json). Repeat it with `python benchmarks/nonlinear.py --set holdout`.

## Small and hard

Four classics with 4 to 212 rows, 60 seconds each. They were used while building the branch and cut, so they show its strong side. EiyaOpt solves `markshare_4_0` with a method of its own for few and tight rows.

<!-- SMALL -->
| | EiyaOpt | HiGHS | SCIP (1 thread) |
| --- | ---: | ---: | ---: |
| markshare_4_0 | **0.01 s** | 25.5 s | not in 60 s |
| mas76 | **7.39 s** | 19.1 s | 50.6 s |
| misc07 | 4.6 s | 9.3 s | **4.02 s** |
| pk1 | **7.32 s** | 30.0 s | not in 60 s |
<!-- /SMALL -->

## General integer programs

From the small and medium instances of [MIPLIB 2017](https://miplib.zib.de/) we set aside 17 for tuning and 18 for reporting before we started ([instances.json](instances.json)). Decisions such as how to divide the threads used the first list only. This table shows the second.

<!-- SUMMARY -->
| | Proven | Valid solution | Mean gap to best known | Primal integral | Mean time |
| --- | ---: | ---: | ---: | ---: | ---: |
| EiyaOpt | 7 of 18 | 17 of 18 | 6.1% | 0.048 | 13.7 s |
| HiGHS | 6 of 18 | 17 of 18 | 8.4% | 0.086 | 13.0 s |
| SCIP (1 thread) | 4 of 18 | 16 of 18 | 14.3% | 0.104 | 15.9 s |
<!-- /SUMMARY -->

- **Proven**: finished the proof within the limit, and the value agrees with the published one.
- **Valid solution**: returned a point that satisfies all original rows and integrality conditions.
- **Mean gap to best known**: distance to the published value, divided by the larger of the two. No solution counts as 100%.
- **Primal integral**: the average of that gap over the 20 seconds, with 200% before the first solution, as in the [MIPfeas benchmark](https://www.gams.com/blog/2026/03/expanding-the-focus-introducing-the-mipfeas-benchmark/). Lower means good solutions came earlier.
- **Mean time**: geometric mean with a shift of one second. An unproven instance counts as 20 seconds.

<!-- DETAIL -->
| Instance | EiyaOpt, s | gap | HiGHS, s | gap | SCIP (1 thread), s | gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| binkar10_1 | **9.7** | 0.00% | **7.6** | 0.00% | **17.9** | 0.00% |
| cvs16r128-89 | > 20 | 2.06% | > 20 | 10.31% | > 20 | 30.93% |
| eil33-2 | > 20 | 5.48% | > 20 | 6.98% | > 20 | 6.62% |
| gen-ip054 | > 20 | 0.34% | > 20 | 0.18% | > 20 | 0.00% |
| graphdraw-domain | > 20 | 5.29% | > 20 | 2.89% | > 20 | 5.70% |
| ic97_potential | > 20 | 0.50% | > 20 | 0.23% | > 20 | 0.76% |
| icir97_tension | > 20 | 0.30% | > 20 | 0.30% | > 20 | — |
| markshare2 | > 20 | 95.45% | > 20 | 95.24% | > 20 | 97.56% |
| mas74 | > 20 | 0.00% | > 20 | 1.98% | > 20 | 0.00% |
| mik-250-20-75-4 | **7.4** | 0.00% | **3.9** | 0.00% | > 20 | 0.00% |
| n5-3 | **16.2** | 0.00% | **16.6** | 0.00% | > 20 | 0.00% |
| neos-1445765 | > 20 | 0.00% | > 20 | 0.00% | > 20 | 0.00% |
| neos17 | **6.7** | 0.00% | **4.6** | 0.00% | **4.8** | 0.00% |
| neos859080 | **0.0** | — | **0.1** | — | **1.0** | — |
| qap10 | **13.3** | 0.00% | > 20 | 29.46% | > 20 | 3.95% |
| rococoC10-001000 | > 20 | 0.04% | > 20 | 3.27% | > 20 | 12.10% |
| swath1 | **16.3** | 0.00% | **12.0** | 0.00% | **16.9** | 0.00% |
| swath3 | > 20 | 0.00% | > 20 | 0.00% | > 20 | 0.00% |
<!-- /DETAIL -->

All three ran on the same evening. The EiyaOpt rows were measured last, with the final version of this release.

### Before you draw conclusions

- Eighteen instances do not represent all of MIPLIB, and each was run once. Parallel searches vary from run to run. Do not read anything into small differences.
- The first run on the reporting list exposed a bug: `neos859080` never returned, because HiGHS ignored its time limit while explaining an infeasible model. We fixed it and measured everything again.
- The official list (v38) gives 6741.38 for `binkar10_1`, a value that uses the integrality tolerance. We use the exact value 6742.2 from the [page of the instance](https://miplib.zib.de/instance_details_binkar10_1.html).
- There is no comparison with Gurobi here. Its [evaluation license](https://pypi.org/project/gurobipy/14.0.0/) restricts publishing results. If your license allows it, the same scripts include Gurobi with one more option.

```bash
pip install . gurobipy  # in a copy of this repository
python benchmarks/structured.py --out benchmarks/reports/structured.json
python benchmarks/compare.py --set holdout --data ~/miplib --out benchmarks/reports/holdout.json
python scripts/render_benchmark.py
# with a license: --solvers eiyaopt,highs,scip,gurobi
```

## Specialized methods on synthetic problems

This script solves the same linear model with `auto`, which recognizes structure, and with `highs`, which always uses HiGHS. Both go through the Python API, so the difference is the gain of the specialized method minus the cost of recognition. The default set is small and meant for finding regressions.

```sh
python benchmarks/run.py --out benchmarks/results.json
```

By default it measures 7 groups × 2 problems × 3 runs × 2 engines, 84 runs of at most one second. The output file is overwritten if it exists.

| Group | Model | What it shows |
| --- | --- | --- |
| `uncorrelated` | Knapsack with 128 items, weights and profits from 1 to 100 | No relation between weight and profit |
| `correlated` | The same weights, profit is weight + 10 | Profit follows weight |
| `subset_sum` | The same weights, profit equals weight | How well the capacity can be filled |
| `assignment` | 28 people and 28 tasks, costs from 1 to 1000 | One-to-one matching |
| `interval` | 240 jobs in 80 slots, each up to 12 consecutive slots | Bookings without overlap |
| `milp` | 8 binary, 8 integer and 8 continuous variables, 12 resources | General mixed-integer problems |
| `lp` | The relaxation of the same model | General linear problems |

The capacity of a knapsack is half the total weight. Five groups contain a structure that suits a specialized method, so the overall ranking says nothing about general MIP. `versions.native_knapsack` in the JSON tells whether the C++ extension was used.

### Your own models

```sh
python benchmarks/run.py --glob 'data/**/*.mps' --glob 'data/*.lp' \
  --time-limit 60 --repeats 5 --out benchmarks/results-local.json
```

Quote the patterns. Each file is read once, in order of its path. Supported are `.mps`, `.lp`, both with `.gz`, and `.json`. Nothing is downloaded. For a public comparison use the [240 instances of MIPLIB 2017](https://miplib.zib.de/set_benchmark.html), and fix the instances, computer, limits and measures before you start. This script checks the model as EiyaOpt read it. To check the reading of an MPS file as well, use the [official checker and reference values](https://miplib.zib.de/download).

### Adding Gurobi

```sh
python benchmarks/run.py --gurobi --instances 5 --repeats 6 \
  --time-limit 10 --seed 20261231 --out benchmarks/results-gurobi.json
```

Install `gurobipy` yourself and check the terms and the size limits of your license first. Variables and constraints are added one by one from Python. The command ends if the license cannot be initialized. Errors on single problems stay in the results. This code has not been run with this version.

### How to read the output

- `--seed` defaults to 20261231. The number of the problem within its group is added to it, and the number of the run is added to the seed given to every solver. Problem and run also rotate which solver goes first. Use a number of runs that is a multiple of the number of solvers, so each goes first equally often.
- Solvers use one thread and a relative gap of 0. The threads of BLAS and similar libraries depend on your environment. Measure on an idle machine.
- `wall_s` covers converting the shared model, solving, extracting the solution and EiyaOpt's own check. It leaves out reading files, imports, starting Gurobi and the shared check afterwards. The limit includes conversion. A run can exceed it slightly, and nothing is killed.
- `solver_s` is the time HiGHS or Gurobi reports, if any. `reported_s` is what each API returns. They measure different spans, so tables use `wall_s`.
- `optimal` counts problems where every run returned a verified optimal solution without contradictions. `runs` counts single runs. `median ms` is the median within a problem, then over the group. `pairs` is the number of problems that both this engine and `auto` solved, and `time/auto` the median ratio on them: 2.0 means `auto` took half the time. Always read the ratio together with the number of pairs.
- Every solution is checked with a tolerance of 1e-6, and objective values with 1e-6 absolute and 1e-8 relative. Two optimal values that differ, or a feasible value better than an optimal one, are recorded under `conflict` and remove the problem from all timings. Feasibility checks do not prove optimality, and claims of infeasibility depend on the solver.
- The JSON keeps the SHA-256 of every input, the settings, the order, versions, all runs and the summary. It contains file names and parts of error messages, so look through it before sharing.
- Exit codes: 0 for a clean measurement, 1 for a failed input, solver, check or contradiction, 2 for wrong arguments or a problem starting Gurobi. Reaching the time limit is a normal result.

### Reproducing the published files

[synthetic.json](reports/synthetic.json) was measured with version 0.1.0 on Linux x86-64 with Python 3.12, the locked dependencies and the native extension.

```bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python benchmarks/run.py --instances 8 --repeats 4 --time-limit 2 --out benchmarks/results-replay.json
```

`miplib-small.json` and `miplib-holdout.json` cover the ten instances with the fewest nonzeros in Benchmark Set v2. They were checked with the official tool 1.0.4, built from the [MIPLIB download](https://miplib.zib.de/download):

```bash
python benchmarks/check_miplib.py --data private/mps --checker private/checker/solchecker \
  --solu private/miplib2017-v38.solu --out benchmarks/results-small.json
python benchmarks/check_miplib.py --data private/mps --checker private/checker/solchecker \
  --solu private/miplib2017-v38.solu --holdout --out benchmarks/results-holdout.json
```

The names of the instances are in `CASES` and `HOLDOUT` in the script. The tool confirms that solutions are valid. Proofs of optimality and infeasibility would need a separate check.
