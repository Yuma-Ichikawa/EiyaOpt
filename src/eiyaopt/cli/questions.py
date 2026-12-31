"""Questions about a plan from the command line, and a file that is solved whenever it changes."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from .. import insights
from ..insights import number
from ..io import read_problem
from ..schema import Result, loads
from ..solver import solve
from .show import changes, painter, show


def add_parsers(sub):
    def add(name, text):
        parser = sub.add_parser(name, help=text)
        parser.add_argument("file", type=Path, help="the model")
        parser.add_argument("--time-limit", type=float, default=20)
        parser.add_argument("--json", action="store_true")
        return parser

    both = add("tradeoff", "show what one goal costs the other")
    both.add_argument("--goal", help="a further goal of the model, or a limit to use less of")
    both.add_argument("--points", type=int, default=9)
    again = add("replan", "plan again, but change as little as possible")
    again.add_argument(
        "--from", dest="old", type=Path, required=True, help="JSON of the old plan"
    )
    again.add_argument(
        "--within", type=float, default=2, help="percent of the best value to give up (2)"
    )
    again.add_argument("-o", "--output", type=Path, help="save the result as JSON")
    safe = add("safety", "show what it costs to be safe against wrong numbers")
    safe.add_argument(
        "--spread", type=float, default=5, help="percent the numbers may be off (5)"
    )
    why = add("why", "show what it costs to decide something else")
    why.add_argument("decision", help="its name")
    why.add_argument("value", type=float, nargs="?", help="the value you have in mind")
    eye = sub.add_parser("watch", help="solve a file again whenever it is saved")
    eye.add_argument("file", type=Path)
    eye.add_argument("--time-limit", type=float, default=10)
    eye.add_argument(
        "-o", "--output", type=Path, help="also save each plan (.json, .xlsx, .html, .ics)"
    )
    eye.add_argument("--once", action="store_true", help="solve once and stop")


def _print(data) -> int:
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def _tradeoff(parser, args) -> int:
    p = read_problem(args.file)
    out = insights.tradeoff(p, args.goal, points=args.points, time_limit=args.time_limit)
    if args.json:
        return _print(out)
    paint = painter()
    print(paint("1", f"{p.name}: value against “{out['second']['name']}”"))
    rows = [(number(q["value"]), number(q["other"])) for q in out["points"]]
    width = max(5, *(len(a) for a, _ in rows))
    print(f"\n  {'value':>{width}}  {out['second']['name']}")
    for i, (a, b) in enumerate(rows):
        note = paint("34", "  ← good balance") if i == out["balance"] else ""
        print(f"  {a:>{width}}  {b}{note}")
    return 0


def _replan(parser, args) -> int:
    p, data = read_problem(args.file), loads(args.old.read_bytes())
    old = data.get("values", data) if isinstance(data, dict) else None
    if not isinstance(old, dict):
        raise ValueError("The old plan must be a result saved with --output")  # noqa: TRY004
    r = insights.replan(p, old, within=args.within / 100, time_limit=args.time_limit)
    if args.output:
        args.output.write_text(r.model_dump_json(indent=2) + "\n", encoding="utf8")
    if args.json:
        print(r.model_dump_json())
        return 0 if r.values else 3
    show(p, r)
    if r.values:
        best = r.details["best"]
        print(f"\n  Changes from the old plan: {len(r.details['changes'])}")
        changes(r.details["changes"])
        print(
            f"  The best plan is worth {number(best['objective'])}"
            f" and needs {best['changes']} changes."
        )
    return 0 if r.values else 3


def _safety(parser, args) -> int:
    p = read_problem(args.file)
    spread = args.spread / 100
    levels = insights.price_of_safety(p, spread=spread, time_limit=args.time_limit)
    if args.json:
        return _print(levels)
    print(painter()("1", f"{p.name}: if numbers are up to {number(args.spread)}% off"))
    print("\n  each limit holds   all limits hold   value")
    for q in levels:
        value = number(q["value"]) if q["value"] is not None else "impossible"
        safe = f"{100 * q['safe']:.0f}%" if q["safe"] is not None else "—"
        print(f"  {100 * q['sure']:>14.0f}%   {safe:>15}   {value}")
    return 0


def _why(parser, args) -> int:
    p = read_problem(args.file)
    r = solve(p, time_limit=args.time_limit)
    out = insights.why_not(p, r, args.decision, args.value, time_limit=args.time_limit)
    if args.json:
        return _print(out)
    print(out["text"])
    if out.get("changes"):
        print("\n  What else would change:")
        changes(out["changes"])
    return 0


def save(p, r: Result, path: Path):
    """Write a plan in the format that the name of the file asks for."""
    kind = path.suffix.lower()
    if kind == ".xlsx":
        from ..workbook import write

        path.write_bytes(write(p, r))
    elif kind in (".html", ".htm"):
        from ..report import html

        path.write_text(html(p, r), encoding="utf8")
    elif kind == ".ics":
        from ..calendars import ics

        path.write_bytes(ics(p, r.values).encode())
    else:
        path.write_text(r.model_dump_json(indent=2) + "\n", encoding="utf8")


def _stamp(path: Path):
    try:
        state = path.stat()
    except FileNotFoundError:  # editors replace files, so one may be gone for a moment
        return None
    return state.st_mtime_ns, state.st_size


def _watch(parser, args) -> int:
    if args.output and args.output.resolve() == args.file.resolve():
        raise ValueError("The output would overwrite the input file")
    seen, old, paint = None, None, painter()
    while True:
        now = _stamp(args.file)
        if now is not None and now != seen:
            seen = now
            if sys.stdout.isatty():
                print("\033[2J\033[H", end="")
            try:
                p = read_problem(args.file)
                r = solve(p, time_limit=args.time_limit)
                show(p, r)
                if r.values:
                    if old:
                        moved = insights.differences(p, old, r.values)
                        print(f"\n  Since the last version: {len(moved)} changes")
                        changes(moved)
                    old = r.values
                    if args.output:
                        save(p, r, args.output)
            except (ValueError, TypeError, OSError) as exc:
                print(paint("31", str(exc)[:800]))
            print(paint("2", f"\n  Watching {args.file.name}. Press Ctrl+C to stop."), flush=True)
        if args.once:
            return 0 if old else 3
        time.sleep(0.3)


COMMANDS = {
    "tradeoff": _tradeoff,
    "replan": _replan,
    "safety": _safety,
    "why": _why,
    "watch": _watch,
}
