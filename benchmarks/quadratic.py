"""Maximum cut and quadratic yes/no problems of the Biq Mac Library.

    python benchmarks/quadratic.py --data ~/biqmac --out r.json

The instances (Wiegele, 2007) are downloaded from https://biqmac.aau.at once. The values that count
as correct are the optimal ones listed there, see quadratic.json.
"""

from __future__ import annotations

import argparse
import json
import os
import tarfile
import urllib.request
from pathlib import Path
from time import perf_counter

from eiyaopt import Model, Problem, quicksum, solve, verify

SOURCE = "https://biqmac.aau.at/library/tar_files/"
ARCHIVES = {
    "rudy": "rudy_all.tar.gz",
    "beasley": "beasley_all.tar.gz",
    "be": "be_sparse_all.tar.gz",
}
VALUES = json.loads(Path(__file__).with_name("quadratic.json").read_text(encoding="utf8"))


def fetch(data: Path):
    """Archives that are in the folder already are not downloaded again."""
    data.mkdir(parents=True, exist_ok=True)
    for name in ARCHIVES.values():
        path = data / name
        if not path.exists():
            with urllib.request.urlopen(SOURCE + name, timeout=120) as answer:
                path.write_bytes(answer.read())
        with tarfile.open(path) as archive:
            archive.extractall(data, filter="data")


def read(data: Path, name: str) -> Problem:
    """A cut is a list of weighted edges. The others are symmetric matrices, upper half only."""
    cut = (data / name).exists()
    path = data / name if cut else data / f"{name}.sparse"
    lines = path.read_text().split("\n")
    n = int(lines[0].split()[0])
    entries = [
        (int(a) - 1, int(b) - 1, int(float(c)))
        for a, b, c in map(str.split, filter(str.strip, lines[1:]))
    ]
    m = Model(name)
    x = [m.binary(f"x{i}") for i in range(n)]
    if cut:
        return m.maximize(
            quicksum(w * (x[i] + x[j] - 2 * x[i] * x[j]) for i, j, w in entries)
        ).problem()
    return m.minimize(
        quicksum(w * x[i] * (1 if i == j else 2 * x[j]) for i, j, w in entries)
    ).problem()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path.home() / "biqmac")
    parser.add_argument("--groups", default="", help="such as g05_100,be100. All if empty")
    parser.add_argument("--time-limit", type=float, default=60)
    parser.add_argument("--threads", type=int, default=min(8, os.cpu_count() or 1))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    fetch(args.data)
    solve({"sense": "max", "variables": [{"name": "x", "ub": 1}], "objective": {"x": 1}})
    runs = []
    for group, values in VALUES.items():
        if args.groups and group not in args.groups.split(","):
            continue
        for name, best in values.items():
            p = read(args.data, name)
            began = perf_counter()
            r = solve(p, time_limit=args.time_limit, threads=args.threads)
            wall = perf_counter() - began
            assert not r.values or verify(p, r.values).valid
            if r.status == "optimal":
                assert r.objective == best, (name, r.objective, best)
            runs.append({"group": group, "case": name, "status": r.status, "objective": r.objective,
                         "best": best, "bound": r.bound, "wall": round(wall, 3)})  # fmt: skip
        mine = [q for q in runs if q["group"] == group]
        proven = [q["wall"] for q in mine if q["status"] == "optimal"]
        found = sum(q["objective"] == q["best"] for q in mine)
        mean = sum(proven) / max(1, len(proven))
        print(f"{group:10} proven {len(proven):2} of {len(mine)}  best value {found:2}  "
              f"mean {mean:6.2f} s  longest {max(proven, default=0):6.2f} s", flush=True)  # fmt: skip
    if args.out:
        report = {"time_limit": args.time_limit, "threads": args.threads, "runs": runs}
        args.out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
