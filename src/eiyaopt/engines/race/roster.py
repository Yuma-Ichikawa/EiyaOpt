"""Who takes part in the race, and with how many threads."""

from __future__ import annotations

from ..solvers import scip


def divide(threads: int, kind=None, *, small: bool = False) -> dict[str, int]:
    """Divide the threads between the proof trees, CP-SAT and neighbourhood searches.

    kind describes the CP-SAT translation: machines, lifted, pure, or None without one.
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
        share = max(1, threads // 2)
        extra = max(1, threads // 8)
        return {
            "highs": threads - share - second, "cpsat": share, "scip": second,
            "neighborhood": extra,
        }  # fmt: skip
    if kind == "lifted" and threads > 2:
        # Flows with fixed charges: cuts matter most, CP-SAT mainly finds solutions.
        share = max(1, threads // 4)
        return {
            "highs": threads - share - second, "cpsat": share, "scip": second,
            "neighborhood": max(1, threads // 4),
        }  # fmt: skip
    helpers = max(1, 3 * threads // 8)
    tree = max(1, threads - helpers + threads // 8 - second)
    return {"highs": tree, "scip": second, "neighborhood": helpers}
