# Using a GPU

EiyaOpt does not need a GPU. A GPU pays off for very large LPs and for quadratic binary models (QUBO) with many terms. Smaller problems finish on the CPU before the data would reach the GPU. Dedicated packages do the GPU work:

| Models | Package | Hardware |
| --- | --- | --- |
| QUBO and maximum cut | [QQA](https://github.com/Yuma-Ichikawa/QQA4CO): `pip install "eiyaopt[qqa] @ git+https://github.com/Yuma-Ichikawa/EiyaOpt"` | CPU, NVIDIA GPU, Apple silicon |
| LPs with 200,000 or more coefficients, and first solutions of mixed-integer models | [NVIDIA cuOpt](https://github.com/NVIDIA/cuopt): `pip install cuopt-cu12 --extra-index-url=https://pypi.nvidia.com` (`cuopt-cu13` for CUDA 13) | Linux with an NVIDIA GPU |

> [!NOTE]
> The cuOpt route follows its published interface, but it has not been run on NVIDIA hardware yet.

```bash
eiyaopt gpu            # shows the GPU and the packages that were found
EIYAOPT_GPU=off eiyaopt solve model.mps
```

## What QQA does

QQA is a search library for combinatorial optimization built around parallel quasi-quantum annealing ([Ichikawa and Arai, ICLR 2025](https://openreview.net/forum?id=9EfBeXaXf0)). When EiyaOpt sees a binary quadratic model without constraints and with more than 130 variables, it hands it to QQA and checks what comes back. Up to 400 variables, that solution then becomes the starting point of a proof: QQA finds the plan, and semidefinite bounds show that there is no better one. Smaller models are proven right away.

Without QQA, models up to 400 variables are still solved and mostly proven. Beyond that, EiyaOpt makes the products linear and solves the model with the race, and the solutions are weaker.

## Solving on a Google Colab GPU

With Google's [Colab CLI](https://github.com/googlecolab/google-colab-cli), a model on your computer can be solved on Colab. Only the result comes back.

```bash
uv tool install google-colab-cli
colab sessions                                             # once, to sign in to Google

eiyaopt solve model.mps --on colab --gpu T4 --time-limit 300
eiyaopt sbatch --gres=gpu:A100:1 -t 30 model.mps           # queue it and check later
eiyaopt squeue
```

The machine is released when the run ends, and the returned solution is checked on your computer. The model is uploaded to your own Colab account, so do not use this for data that must stay in-house. Available GPUs and their cost depend on your Colab plan.

[benchmarks/gpu.py](../benchmarks/gpu.py) measures what a GPU gains on your models.
