"""What to cite, as BibTeX. ``eiya cite`` prints it."""

from __future__ import annotations

from ._version import __version__
from .schema import Result

SOFTWARE = f"""@software{{ichikawa2026eiyaopt,
  author  = {{Ichikawa, Yuma}},
  title   = {{{{EiyaOpt}}: Optimization with proofs}},
  year    = {{2026}},
  version = {{{__version__}}},
  url     = {{https://github.com/Yuma-Ichikawa/EiyaOpt}}
}}"""

# Quasi-quantum annealing, which EiyaOpt runs through the package qqa.
QQA = """@inproceedings{ichikawa2025optimization,
  title     = {Optimization by Parallel Quasi-Quantum Annealing with Gradient-Based Sampling},
  author    = {Ichikawa, Yuma and Arai, Yamato},
  booktitle = {The Thirteenth International Conference on Learning Representations},
  year      = {2025},
  url       = {https://openreview.net/forum?id=9EfBeXaXf0}
}"""

CRA = """@inproceedings{ichikawa2024controlling,
  title     = {Controlling Continuous Relaxation for Combinatorial Optimization},
  author    = {Ichikawa, Yuma},
  booktitle = {Advances in Neural Information Processing Systems},
  volume    = {37},
  pages     = {47189--47216},
  year      = {2024},
  doi       = {10.52202/079017-1495}
}"""

CPRA = """@article{ichikawa2025continuous,
  title   = {Continuous Parallel Relaxation for Finding Diverse Solutions in Combinatorial Optimization Problems},
  author  = {Ichikawa, Yuma and Iwashita, Hiroaki},
  journal = {Transactions on Machine Learning Research},
  issn    = {2835-8856},
  year    = {2025},
  url     = {https://openreview.net/forum?id=ix33zd5zCw}
}"""


def cite(result: Result | None = None) -> str:
    """BibTeX for EiyaOpt and the methods behind it, or only for those a result has used."""
    if result is None:
        return f"{SOFTWARE}\n\n{QQA}\n\n{CRA}\n\n{CPRA}\n"
    annealed = result.engine == "qubo" or "qubo" in result.details.get("engines", {})
    return "\n\n".join((SOFTWARE, QQA) if annealed else (SOFTWARE,)) + "\n"
