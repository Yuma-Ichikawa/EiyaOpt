"""Run models written for gurobipy with EiyaOpt, by changing the import:

    from eiyaopt.compat import gurobi as gp
    from eiyaopt.compat.gurobi import GRB

Covered are linear, quadratic and nonlinear limits, general constraints, several objectives,
matrix variables, conflicting limits and lazy constraints. Parameters without a counterpart are
accepted with a warning. This is an independent implementation of the public interface; Gurobi is
a trademark of Gurobi Optimization, LLC.
"""

from .constants import GRB, GurobiError
from .expressions import LinExpr, MVar, QuadExpr, Var, quicksum
from .limits import Constr, abs_, and_, max_, min_, or_
from .model import Model, read
from .parameters import Env, setParam
from .tuples import multidict, tupledict, tuplelist

__all__ = [
    "GRB",
    "Constr",
    "Env",
    "GurobiError",
    "LinExpr",
    "MVar",
    "Model",
    "QuadExpr",
    "Var",
    "abs_",
    "and_",
    "max_",
    "min_",
    "multidict",
    "or_",
    "quicksum",
    "read",
    "setParam",
    "tupledict",
    "tuplelist",
]
