"""Models from AMPL, Pyomo and JuMP.

``eiyaopt model.nl -AMPL`` follows the convention for AMPL solvers: it solves the model and leaves
the answer in ``model.sol``, so these tools can use EiyaOpt without a plugin.
"""

from .driver import run
from .reader import load, loads

__all__ = ["load", "loads", "run"]
