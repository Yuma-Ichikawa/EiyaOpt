"""Who takes part in the race, and with how many threads."""

from __future__ import annotations

from ..solvers import scip


def divide(threads: int, kind=None, *, small: bool = False, own: bool = False) -> dict[str, int]:
    """Divide the threads between the proof trees, CP-SAT and neighbourhood searches.

    kind describes the CP-SAT translation: machines, lifted, pure, or None without one. own says
    that our branch and cut can take the model, small that it is made for it. On larger models it
    helped where all decisions are whole numbers, and cost time elsewhere.
    Neighbourhood searches are extra: they back off when they stop paying for themselves.
    Shares were chosen on the development instances listed in benchmarks/README.md.
    """
    if threads == 1:
        return {"highs": 1}
    if kind == "machines" and threads > 2:
        # Schedules and routes: relaxations say little, constraint propagation a lot.
        return {"highs": 1, "cpsat": threads - 1, "neighborhood": 1}
    if small and threads > 2:
        # Our own branch and cut visits far more nodes per second on a few hundred rows.
        share = threads // 2
        extra = int(kind is not None and threads > 3)
        return {
            "highs": threads - share - extra, "cpsat": extra, "eiya": share,
            "neighborhood": max(1, threads // 8),
        }  # fmt: skip
    second = int(threads > 8 and scip.available())  # no gain on the 8 cores we measured
    if kind == "pure" and threads > 2:
        exact, helpers = max(1, threads // 2), max(1, threads // 8)
    elif kind == "lifted" and threads > 2:
        # Flows with fixed charges: cuts matter most, CP-SAT mainly finds solutions.
        exact = helpers = max(1, threads // 4)
    else:
        exact, helpers = 0, max(1, 3 * threads // 8)
    trees = max(1, threads - max(exact, helpers - threads // 8) - second)
    mine = trees // 2 if own and kind == "pure" and threads > 3 else 0
    # HiGHS gains little beyond four threads. A second tree with another seed gains more.
    rivals = 0 if kind == "pure" else min(4, max(0, trees - 4) // 2)
    return {
        "highs": trees - mine - rivals, "rivals": rivals, "eiya": mine, "cpsat": exact,
        "scip": second, "neighborhood": helpers,
    }  # fmt: skip
