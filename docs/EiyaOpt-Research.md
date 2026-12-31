# EiyaOpt 0.1.0: design decisions and benchmarks

**December 31, 2026 | Version 0.1.0 | Research, implementation and verification report**

> [!NOTE]
> This report describes version 0.1.0 and is kept as a record. For the current methods see [How EiyaOpt works](architecture.md), and for current measurements see [Benchmarks](../benchmarks/README.md).

## 1. Where can EiyaOpt compete?

We recommend starting with work that solves the same structure again and again: choosing a load, assigning complete shifts, booking rooms and equipment. In our comparison, specialized methods had a large effect on small problems whose structure they match. For general LPs and MILPs the automatic choice also uses HiGHS, so the difference is small. **We have not measured a win over Gurobi.**

We separated what the product should be judged by:

| What users want to know | What we measure | Status in 0.1.0 |
| --- | --- | --- |
| Can I use this plan? | Original constraints, integrality, bounds, objective | Recomputed before every return. On MIPLIB also checked with the external checker |
| Is it known to be optimal in time? | Optimal, infeasible, feasible and unsolved, counted separately | 10 small MIPLIB instances: 3 optimal, 1 infeasible, 6 feasible |
| Does everyday work get faster? | Median of repeated runs on the same problem | On 54 synthetic problems that both finished, the median ratio of fixed HiGHS time to automatic time was 4.49 |
| Is it easy to use? | From input to result, recalculation and saving | Studio, Python, command line and HTTP. Tested automatically, not yet with users |

According to its [documentation](https://coin-or.github.io/pulp/), PuLP 4.4 is a modeler for LPs and MILPs that calls various engines. The competition with PuLP is therefore about modeling, moving data, diagnosing errors and fixing them. EiyaOpt reads existing PuLP objects so that models need not be rewritten. We have not compared the time it takes to write a model.

## 2. What we took from recent research

### A baseline for competing with Gurobi 14

The [Gurobi 14.0 release notes](https://docs.gurobi.com/projects/optimizer/en/current/reference/releasenotes/changes.html) and [FAQ](https://www.gurobi.com/resources/faq/gurobi-14-0) describe a MIP heuristic based on PDHG for difficult LP relaxations, NoRel inside the search tree, and a parallel dual simplex. The gain of about 26% on hard MIPs above 100 seconds is the vendor's comparison between its own versions. One timing of a small model cannot be set against that number.

The comparison script of 0.1.0 uses one thread, identical input, a time limit, zero relative and absolute MIP gaps, a rotating order of solvers and one shared check of the solutions. The Gurobi adapter adds variables and constraints one by one from Python, which may put it at a disadvantage while building. A public comparison should also measure construction through the matrix API and the pure solve of a finished model.

### RIFT and LEAP, December 2026

The [RIFT paper by Bai, Hu and Chen, version 2](https://arxiv.org/html/2612.10892v2), was revised on December 27. On the 240 instances of MIPLIB 2017 Benchmark v2, with one hour each, a relative gap of 0.01% and 8 local cores, it reports 236 solved by RIFT and 231 by Gurobi. RIFT uses a remote language model and checks proofs in Lean, and counts the time of both. The total compute and cost are not the same.

In Table 3 and Figure 4 of that paper, Gurobi is faster on **190 of the 228 instances** that both solved. The geometric mean with a one-second shift is 43.12 seconds for Gurobi and 144.23 for RIFT. PAR-2, which penalizes timeouts heavily, reverses the order. This is why we report the number of finished problems next to the speed on problems that both finished.

EiyaOpt chooses a method by structure and checks the result on the original model. Interval models get a dual bound that can be verified independently. Version 0.1.0 has no code generation by a language model while solving, and no general formal proofs in Lean.

[LEAP by Liu et al.](https://arxiv.org/abs/2612.43510), also published on December 27 as a preprint, explores configurations in advance and picks one with a graph neural network at run time. Its best reported improvement does not transfer to unseen families of problems without evidence. We started with deterministic rules whose choice can be explained. If we add a learned selection later, data from one customer, one generator or adjacent periods must not appear in both training and evaluation.

### First solutions and proofs are different goals

- [CHAP, May 2026](https://arxiv.org/abs/2605.05086) exchanges candidates between CPU and GPU. Under competition rules, with 50 instances and 5 minutes, CHAP found feasible solutions for 47 and default Gurobi for 44. This is not the number of proofs.
- A [September 2026 study of presolve heuristics in HiGHS](https://arxiv.org/abs/2609.22938) covers 233 instances with 600 seconds each and reports a primal integral 12.9% better on the part that was not used for tuning. Integrating the quality of the solution over time also values improvements before the deadline. We do not assume that this change is part of released HiGHS.
- [MIPfeas by GAMS](https://www.gams.com/blog/2026/03/expanding-the-focus-introducing-the-mipfeas-benchmark/) concentrates on feasibility. If your operation needs an assignment 30 seconds before a deadline, track the time to the first solution, the quality over time and the share of runs without a solution. Version 0.1.0 records only the final state and gap.
- The [SCIP 10.0 report](https://arxiv.org/abs/2511.18580) improves exact rational MILP, implied integrality and conflict analysis. For ordinary floating-point MIP, small residuals alone do not prove exact optimality, so EiyaOpt keeps checking feasibility and proving optimality apart.

### Claims on X

We could not read the [post by @claudeai](https://x.com/claudeai/status/2119899477855379913) directly on X. We compared [section 1.1 of the paper of November 27](https://arxiv.org/html/2611.38194v1) with [Gurobi's analysis](https://www.gurobi.com/resources/blog/recent-advances-in-the-use-of-large-language-models-to-solve-mixed-integer-programming-models). Improving the best known solution of an open problem and proving optimality quickly on standard benchmarks are separate abilities and need separate measurements. We did not use numbers from the post to evaluate EiyaOpt.

## 3. Methods in 0.1.0

| Problem | Method | If it does not apply |
| --- | --- | --- |
| Independent capacity constraints | C++17, after [Pisinger's core algorithm](https://doi.org/10.1287/opre.45.5.758): fixing variables with the fractional relaxation, dominance between states, integer upper bounds and reconstruction | Python without the native extension, general route above the state limit |
| Complete assignment | Recognition of a bipartite graph and [SciPy's modified Jonker–Volgenant algorithm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.linear_sum_assignment.html) | General route if a condition, the number of rows or the range of costs does not fit |
| Interval selection | Dynamic programming over end times, checked against a bound built from the increments | General route if a column has gaps |
| Slack over several resources | Two halves of subset sums, indexed and searched in order of increasing slack, without omissions | 2 to 8 resources, up to 34 items, general route at the search limit |
| Integer equations with parity | Candidates reduced by parity and put back into the original equations | General route above the limits on free variables and work |
| General LP and MILP | [HiGHS 1.16.1](https://github.com/ERGO-Code/HiGHS/releases), sparse matrices, unit scaling, check on the original model | Nonlinear, quadratic, SOS and multiple objectives are not supported |

Each result names the method that produced it: the general search of HiGHS, SciPy's assignment, or a method of EiyaOpt. C++ is used for the knapsack. This version has no GPU code, no branch and cut of its own and no cluster search.

## 4. Measurement A: the effect of automatic selection

Linux x86-64, Python 3.12.16, NumPy 2.6.0, SciPy 1.18.1, HiGHS 1.16.1, native extension enabled. Eight problems per group from seed 20261231, four runs each, one thread, 2 seconds, target gap 0, alternating order: 448 runs. Times include converting the validated model, solving, extracting the result and the internal check. They exclude reading files, importing libraries and network traffic.

| Group | Automatic, finished | Fixed, finished | Automatic ms | Fixed ms | Fixed ÷ automatic |
| --- | ---: | ---: | ---: | ---: | ---: |
| Uncorrelated knapsack | 8/8 | 8/8 | 0.854 | 18.176 | 20.61 |
| Strongly correlated knapsack | 8/8 | 6/8 | 0.771 | 19.670 | 24.98 |
| Subset sum | 8/8 | 8/8 | 0.877 | 8.210 | 9.57 |
| Complete assignment | 8/8 | 8/8 | 5.783 | 26.825 | 4.49 |
| Interval selection | 8/8 | 8/8 | 3.015 | 13.845 | 4.35 |
| Mixed-integer programs | 8/8 | 8/8 | 11.935 | 12.162 | 1.02 |
| Linear programs | 8/8 | 8/8 | 0.923 | 0.895 | 0.99 |

A problem counts as finished if all four runs returned an optimal solution that passed the check. Times are medians within a problem, then medians over finished problems. The ratio is the median of the ratios on problems that both finished, so it differs from dividing the two columns. In the strongly correlated group, 2 of the 32 runs with fixed HiGHS ended with a feasible solution only.

**Reading the result.** Forty of the 56 synthetic problems belong to groups that suit a specialized method, and the factor of 4.49 depends on that mix. On small LPs the cost of recognition is visible. These are timings of milliseconds in a shared environment, so small differences are uncertain. They are not a speed comparison with Gurobi or with the plain HiGHS binary.

## 5. Measurement B: verification on MIPLIB

From the 240 instances of [MIPLIB 2017 Benchmark Set v2](https://miplib.zib.de/set_benchmark.html) we took those with the fewest nonzeros. The first five were used during development, the next five for additional evaluation. One run each, one thread, 10 seconds, target gap 0. The [official checker 1.0.4 and reference values v38](https://miplib.zib.de/download) compared the original MPS file with our solution, with a tolerance of 1e-6. Values are rounded for display.

| Use | Instance | Engine | Outcome | Our value | Reference |
| --- | --- | --- | --- | ---: | ---: |
| Development | markshare_4_0 | balance | Optimal | 1 | 1 |
| Development | markshare2 | highs | Feasible | 86 | 1 |
| Development | gen-ip054 | highs | Feasible | 6,871.7101 | 6,840.9656 |
| Development | enlight_hard | parity | Optimal | 37 | 37 |
| Development | timtab1 | highs | Feasible | 814,679 | 764,772 |
| Evaluation | pk1 | highs | Feasible | 18 | 11 |
| Evaluation | gen-ip002 | highs | Feasible | −4,763.2730 | −4,783.7334 |
| Evaluation | sp150x300d | highs | Optimal | 69 | 69 |
| Evaluation | neos-3046615-murg | highs | Feasible | 1,600 | 1,600 |
| Evaluation | neos859080 | highs | Infeasible | — | Infeasible |

All nine returned solutions passed the official checks of integrality, constraints and objective. The infeasible instance agrees with the official classification. The checker does not examine proofs of optimality or infeasibility. On neos-3046615-murg we reached the best known value while the lower bound was still 1,558, so it is recorded as feasible.

In the first run, HiGHS returned a feasible solution on all five development instances. We studied their structure and added general rules for slack over several resources and for parity. After that, markshare_4_0 and enlight_hard finished with proofs. These instances were used in development, so they say nothing about unseen problems. All five evaluation instances used HiGHS. **The largest remaining task is general MILP outside the specialized routes.**

## 6. Next checks and release criteria

1. **Fix the conditions.** Evaluate unused customer instances and the 240 public ones separately, on a Gurobi installation whose license permits publication. Record fingerprints of the data, CPU, memory, power settings, versions, threads, limits, tolerances and parameters. [Section 2.2 of the evaluation license](https://pypi.org/project/gurobipy/14.0.0/) restricts publishing results, so this report contains no Gurobi timings of our own.
2. **Correctness first.** A single wrong infeasibility, an optimality claim that contradicts a reference, or a failed check on the original data must be explained. Regression tests also fix variables, change units, reorder rows and flip the direction of the objective.
3. **Speed next to quality.** Follow the share of runs with a solution and the gap at 1, 10, 60 and 600 seconds. Report finished problems, PAR-2, shifted geometric means, confidence intervals of pairwise ratios and peak memory together. Similar problems of one customer are not independent samples.
4. **Separate experiments for general MILP.** Where solutions are poor, try repair heuristics and partial fixing. Where solutions are good and bounds are weak, try bound tightening and cuts. Compare each change on its own and leave out what does not help.
5. **Measure usability.** Time to solve a first example, time to recover from an input error, the share of people who find a violated constraint, how often a feasible plan is mistaken for an optimal one, and how many PuLP models migrate. Keep automated tests apart from studies with people.

`benchmarks/README.md` has the commands to reproduce these results, and `benchmarks/reports/` has every run as JSON. Until license terms, scope of publication, load tests and rollback are settled, we recommend a test environment within one organization.
