"""Command line entry point."""

from __future__ import annotations

import argparse
import contextlib
import difflib
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import get_args

from pydantic import ValidationError

from .. import __version__, check_prices, jobs, read_problem, solve, verify
from .._extras import install
from ..export import FORMATS, export
from ..insights import relax
from ..schema import Engine, Request, loads
from . import questions, slurm
from .show import show

WELCOME = f"""EiyaOpt {__version__}  えいや | Make the leap. Keep the proof.

  eiyaopt app                      open the Studio in a window of its own
  eiyaopt serve --open             open the Studio in the browser
  eiyaopt model.lp                 solve a model (.eiya, .xlsx, .json, .lp, .mps, .nl)
  eiyaopt plan FILES -g "GOAL"     let an AI turn documents into a proven plan

All commands: eiyaopt --help
More about one: eiyaopt COMMAND --help"""
MODELS = (".eiya", ".xlsx", ".json", ".lp", ".mps", ".nl", ".gz")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eiyaopt",
        description="EiyaOpt えいや | Make the leap. Keep the proof.",
        epilog="Job queue: eiyaopt " + " / ".join(slurm.COMMANDS),
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="action")
    run = sub.add_parser("solve", help="solve a model (.eiya, .xlsx, .json, .lp, .mps)")
    run.add_argument("file", type=Path)
    run.add_argument("--engine", choices=get_args(Engine), default="auto")
    run.add_argument("--time-limit", type=float, default=30)
    run.add_argument("--relative-gap", type=float, default=0)
    run.add_argument("--seed", type=int, default=0)
    run.add_argument(
        "--threads", type=int, default=int(os.getenv("SLURM_CPUS_PER_TASK", "0") or 0)
    )
    run.add_argument("--on", choices=["here", "colab"], default="here", help="where to run")
    run.add_argument("--gpu", default="T4", help="Colab GPU (T4, L4, G4, A100, H100)")
    run.add_argument("--json", action="store_true")
    run.add_argument("--progress", action="store_true", help="print progress to standard error")
    run.add_argument(
        "-o", "--output", type=Path, help="save the result (.json, .xlsx, .html, .ics)"
    )
    plan = sub.add_parser("plan", help="let an AI turn documents into a proven plan")
    plan.add_argument("files", type=Path, nargs="*", help="Excel, CSV, Word, PDF, text or images")
    plan.add_argument("-g", "--goal", default="", help="what you want to decide, in your words")
    plan.add_argument("--ai", help="claude, a GGUF file or the URL of an AI server")
    plan.add_argument("--model", default="", help="model of Claude or of the server")
    plan.add_argument("--time-limit", type=float, default=30)
    plan.add_argument("--lang", choices=["en", "ja"], default="en")
    plan.add_argument("--json", action="store_true")
    plan.add_argument("-o", "--output", type=Path, help="save the plan as .xlsx or .json")
    fix = sub.add_parser(
        "relax", help="find the smallest changes that make an infeasible model feasible"
    )
    fix.add_argument("file", type=Path)
    questions.add_parsers(sub)
    check = sub.add_parser("check", help="verify a solution against the original model")
    check.add_argument("file", type=Path)
    check.add_argument("result", type=Path)
    convert = sub.add_parser("convert", help="convert between model formats")
    convert.add_argument("file", type=Path)
    convert.add_argument("--to", choices=FORMATS, default="json")
    sub.add_parser("cite", help="BibTeX for EiyaOpt and its methods")
    sub.add_parser("schema", help="JSON Schema of an API request")
    server = sub.add_parser("serve", help="start the Studio and the HTTP API")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, help="8000, or the next free one")
    server.add_argument("--open", action="store_true", help="open the browser")
    sub.add_parser("app", help="open the desktop app").add_argument("file", nargs="?")
    sub.add_parser("gpu", help="show usable GPUs and libraries")
    sub.add_parser("mcp", help="MCP server for AI assistants (stdio)")
    return parser


def _serve(parser, args) -> int:
    from .serve import serve

    return serve(parser, args)


def _app(parser, args) -> int:
    if importlib.util.find_spec("webview") is None:
        print(
            f"The window needs: {install('desktop')}\nOpening the browser instead.",
            file=sys.stderr,
        )
        return _serve(parser, argparse.Namespace(host="127.0.0.1", port=None, open=True))
    from ..desktop import main as desktop

    return desktop(args.file)


def _mcp(parser, args) -> int:
    try:
        from ..mcp_server import main as mcp
    except ImportError:
        parser.error(f"Install MCP support first: {install('mcp')}")
    mcp()
    return 0


def _gpu(parser, args) -> int:
    from .. import gpu

    print(json.dumps(gpu.describe(), indent=2))
    return 0


def _schema(parser, args) -> int:
    print(json.dumps(Request.model_json_schema(), ensure_ascii=False, indent=2))
    return 0


def _plan(parser, args) -> int:
    from ..autopilot.terminal import plan

    return plan(args)


def _cite(parser, args) -> int:
    from ..citations import cite

    print(cite(), end="")
    return 0


def _convert(parser, args) -> int:
    print(export(read_problem(args.file), args.to).rstrip("\n"))
    return 0


def _relax(parser, args) -> int:
    print(json.dumps(relax(read_problem(args.file)), ensure_ascii=False, indent=2))
    return 0


_COMMANDS = {
    "app": _app,
    "check": lambda parser, args: _check(read_problem(args.file), args.result),
    "cite": _cite,
    "convert": _convert,
    "gpu": _gpu,
    "mcp": _mcp,
    "plan": _plan,
    "relax": _relax,
    "schema": _schema,
    "serve": _serve,
    "solve": lambda parser, args: _solve(read_problem(args.file), args),
    **questions.COMMANDS,
}


def _internal(argv: list[str]) -> int | None:
    """Processes that this program starts for itself."""
    if argv[:1] in (["worker"], ["_worker"]):
        from .._worker import main as work

        return work()
    if argv[:1] == ["_keep"]:
        from ..autopilot.local import keep

        return keep(argv[1:])
    return jobs.schedule() if argv[:1] == ["_scheduler"] else None


def _understood(argv: list[str]) -> list[str]:
    """A model alone means: solve it. A mistyped command gets a suggestion."""
    if not argv or argv[0].startswith("-") or argv[0] in _COMMANDS:
        return argv
    first = Path(argv[0])
    if first.suffix.lower() in MODELS:
        return ["solve", *argv]
    close = difflib.get_close_matches(argv[0], [*_COMMANDS, *slurm.COMMANDS], 1)
    hint = f"Did you mean “{close[0]}”?" if close else "See all commands with: eiyaopt --help"
    raise ValueError(f"There is no command “{argv[0]}”. {hint}")


def _encode_output():
    """Files and pipes get UTF-8 on every system. A console keeps its own encoding, which may
    not know every character of a name."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            if stream.isatty():
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    _encode_output()
    code = _internal(argv)
    if code is not None:
        return code
    try:
        if argv and argv[0] in slurm.COMMANDS:
            return slurm.run(argv[0], argv[1:])
        if "-AMPL" in argv[1:]:
            from ..ampl import run as ampl

            return ampl(argv)
        if not argv:
            print(WELCOME)
            return 0
        parser = _parser()
        args = parser.parse_args(_understood(argv))
        if args.action is None:
            parser.print_help()
            return 0
        return _COMMANDS[args.action](parser, args)
    except ValidationError as exc:
        print(str(exc)[:1600], file=sys.stderr)
    except (ValueError, TypeError, OSError, RecursionError) as exc:
        print(str(exc)[:800], file=sys.stderr)
    except KeyboardInterrupt:
        return 130
    return 2


def _check(problem, path: Path) -> int:
    data = loads(path.read_bytes())
    if not isinstance(data, dict) or not isinstance(data.get("values"), dict):
        raise ValueError("The result JSON has no values")  # noqa: TRY004
    audit = verify(problem, data["values"])
    out = audit.model_dump()
    out["objective_matches"] = audit.valid and audit.objective == data.get("objective")
    ok = out["objective_matches"]
    if data.get("engine") == "interval" and data.get("status") == "optimal":
        prices = data.get("details", {}).get("row_prices")
        out["bound_verified"] = isinstance(prices, list) and check_prices(
            problem, prices, audit.objective
        )
        ok &= out["bound_verified"]
    print(json.dumps(out, ensure_ascii=False))
    return 0 if ok else 1


def _solve(problem, args) -> int:
    if args.output and args.output.resolve() == args.file.resolve():
        raise ValueError("The output would overwrite the input file")

    def report(point):
        print(
            f"{point['t']:8.2f}s  {point['objective']}  bound {point['bound']}  {point['source']}",
            file=sys.stderr,
        )

    options = {
        "engine": args.engine,
        "time_limit": args.time_limit,
        "relative_gap": args.relative_gap,
        "seed": args.seed,
        "on_progress": report if args.progress else None,
    }
    if args.on == "colab":
        from .. import colab

        r = colab.solve(
            problem, gpu=args.gpu, on_note=lambda line: print(line, file=sys.stderr), **options
        )
    else:
        r = solve(problem, threads=args.threads, **options)
    if args.output:
        questions.save(problem, r, args.output)
    if args.json:
        print(r.model_dump_json())
    else:
        show(problem, r)
    return 0 if r.values else (1 if r.status == "error" else 3)
