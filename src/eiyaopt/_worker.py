"""One input, one process, one JSON response."""

import json
import sys

from .schema import Request
from .solver import solve


def main():
    req = Request.model_validate_json(sys.stdin.buffer.read())
    try:
        r = solve(
            req.model,
            engine=req.engine,
            time_limit=req.time_limit,
            relative_gap=req.relative_gap,
            seed=req.seed,
        )
        sys.stdout.buffer.write(r.model_dump_json().encode())
    except ValueError as exc:
        sys.stdout.buffer.write(json.dumps({"detail": str(exc)[:400]}).encode())
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
