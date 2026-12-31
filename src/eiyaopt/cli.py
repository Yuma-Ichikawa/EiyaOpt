"""Command line entry point."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import get_args

from pydantic import ValidationError

from . import __version__, check_prices, jobs, read_problem, solve, verify
from .export import FORMATS, export
from .insights import explain, number, relax
from .schema import Engine, Request, loads

_SLURM = ("sbatch", "srun", "squeue", "scancel", "sacct", "scontrol")


def _batch_parser(prog: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=f"eiyaopt {prog}", description="Submit a job, in the manner of Slurm"
    )
    p.add_argument("-J", "--job-name")
    p.add_argument("-c", "--cpus-per-task", type=int, default=None)
    p.add_argument("-t", "--time", help="minutes, MM:SS, HH:MM:SS or D-HH:MM:SS")
    p.add_argument(
        "-o", "--output", default=None, help="%%j job ID, %%x name, %%A array ID, %%a index"
    )
    p.add_argument("-e", "--error")
    p.add_argument("-D", "--chdir")
    p.add_argument("-d", "--dependency", help="afterok:ID、afterany:ID、singleton")
    p.add_argument("-a", "--array", help="for example 0-9%%2")
    p.add_argument("--gres", help="gpu:T4:1 runs the job on a Google Colab GPU")
    p.add_argument("--wrap", help="command to run instead of a script")
    p.add_argument("--parsable", action="store_true", help="print only the job ID")
    p.add_argument("--engine", choices=get_args(Engine), default="auto")
    p.add_argument("--relative-gap", type=float, default=0)
    return p


def _gres(spec: str | None) -> str | None:
    """GPU type from --gres=gpu, gpu:1, gpu:T4 or gpu:T4:1."""
    if not spec:
        return None
    kind, *rest = spec.split(":")
    count = rest.pop() if rest and rest[-1].isdigit() else "1"
    if kind != "gpu" or len(rest) > 1 or count != "1":
        raise ValueError("--gres takes one GPU, for example gpu:T4:1")
    return (rest or ["T4"])[0].upper()


def _sbatch(argv: list[str]) -> int:
    parser = _batch_parser("sbatch")
    parser.add_argument("script", nargs="?", help="a model, or a script with #SBATCH lines")
    parser.add_argument("args", nargs=argparse.REMAINDER)
    given = parser.parse_args(argv)
    script = Path(given.script) if given.script else None
    model = script is not None and script.name.lower().endswith(jobs.MODELS)
    body = ""
    if script and not model:
        body = script.read_text(encoding="utf8")
        if not body.startswith("#!"):
            raise ValueError("The script must start with a line such as #!/bin/bash")
        # The command line wins over the directives in the file, as in Slurm.
        merged = parser.parse_args([*jobs.directives(body), *argv])
        given = merged
    if given.gres and not model:
        raise ValueError("--gres works with model files only")
    if (script is None) == (given.wrap is None):
        raise ValueError("Give exactly one of a model, a script or --wrap")
    options = {
        "name": given.job_name or (script.name if script else "wrap"),
        "cpus": given.cpus_per_task or 1,
        "seconds": jobs.duration(given.time) if given.time else None,
        "dependency": given.dependency,
        "tasks": jobs.array(given.array) if given.array else None,
        "output": given.output or "slurm-%j.out",
        "error": given.error,
        "workdir": given.chdir,
    }
    if model:
        options["seconds"] = options["seconds"] or 3600
        problem = read_problem(script)
        cpus = given.cpus_per_task or min(4, os.cpu_count() or 1)
        gpu = _gres(given.gres)
        if gpu:
            cpus = 1  # this computer only waits for the answer
        ident = jobs.submit_model(problem, **options | {"cpus": cpus}, gpu=gpu)
    elif given.wrap:
        shell = ["cmd", "/c"] if os.name == "nt" else ["/bin/sh", "-c"]
        ident = jobs.submit([*shell, given.wrap], **options)
    else:
        spool = jobs.home() / "spool"
        spool.mkdir(exist_ok=True)
        copy = spool / f"{time.time_ns()}.sh"
        copy.write_text(body, encoding="utf8")
        interpreter = body.splitlines()[0][2:].split()
        ident = jobs.submit([*interpreter, str(copy), *given.args], **options)
    print(ident if given.parsable else f"Submitted batch job {ident}")
    return 0


def _srun(argv: list[str]) -> int:
    parser = _batch_parser("srun")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    given = parser.parse_args(argv)
    if not given.command:
        raise ValueError("Give a command to run")
    cpus = given.cpus_per_task or 1
    env = os.environ | {"SLURM_CPUS_PER_TASK": str(cpus)}
    limit = jobs.duration(given.time) if given.time else None
    run = given.command
    if run[0].lower().endswith(jobs.MODELS):
        run = [*jobs.command("solve"), *run, "--threads", str(cpus)]
        if limit:
            run += ["--time-limit", str(limit)]
            limit += 30
    try:
        return subprocess.run(
            run, env=env, cwd=given.chdir, timeout=limit, check=False
        ).returncode
    except subprocess.TimeoutExpired:
        print("The time limit was reached", file=sys.stderr)
        return 124


def _table(rows: list[tuple], heads: tuple[str, ...], rights=()):
    widths = [max(len(str(x)) for x in column) for column in zip(heads, *rows, strict=True)]
    for row in [heads, *rows]:
        cells = [
            str(x).rjust(w) if i in rights else str(x).ljust(w)
            for i, (x, w) in enumerate(zip(row, widths, strict=True))
        ]
        print("  ".join(cells).rstrip())


def _slurm(action: str, argv: list[str]) -> int:
    if action == "sbatch":
        return _sbatch(argv)
    if action == "srun":
        return _srun(argv)
    parser = argparse.ArgumentParser(prog=f"eiyaopt {action}")
    if action == "scancel":
        parser.add_argument("jobs", nargs="+")
        jobs.cancel(parser.parse_args(argv).jobs)
        return 0
    if action == "scontrol":
        parser.add_argument("verb", choices=["show"])
        parser.add_argument("entity", choices=["job"])
        parser.add_argument("job")
        for ident in jobs.find(parser.parse_args(argv).job):
            job = jobs.show(ident)
            print(f"JobId={job['label']} JobName={job['name']}")
            print(
                f"   JobState={job['state']} Reason={job['reason']} Dependency={job['dependency']}"
            )
            limit = jobs.clock(job["seconds"]) if job["seconds"] else "UNLIMITED"
            print(f"   RunTime={jobs.clock(job['elapsed'])} TimeLimit={limit}")
            print(f"   CPUs/Task={job['cpus']} ExitCode={job['exit_code']}")
            print(f"   WorkDir={job['workdir']}")
            print(f"   StdOut={jobs._expand(job['output'], job)}")
        return 0
    parser.add_argument("-j", "--jobs")
    parser.add_argument("--json", action="store_true")
    given = parser.parse_args(argv)
    ids = [i for k in given.jobs.split(",") for i in jobs.find(k)] if given.jobs else None
    rows = jobs.listing(active=action == "squeue", ids=ids, limit=1000 if ids else 50)
    if given.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    elif action == "squeue":
        short = {"PENDING": "PD", "RUNNING": "R"}
        _table(
            [
                (r["label"], r["name"][:24], short[r["state"]], jobs.clock(r["elapsed"]),
                 r["cpus"], f"({r['reason']})" if r["state"] == "PENDING" else "localhost")
                for r in rows
            ],
            ("JOBID", "NAME", "ST", "TIME", "CPUS", "NODELIST(REASON)"),
            rights=(0, 3, 4),
        )  # fmt: skip
    else:
        _table(
            [
                (r["label"], r["name"][:24], r["cpus"], r["state"], jobs.clock(r["elapsed"]),
                 "" if r["exit_code"] is None else f"{r['exit_code']}:0")
                for r in rows
            ],
            ("JobID", "JobName", "AllocCPUS", "State", "Elapsed", "ExitCode"),
            rights=(2, 4),
        )  # fmt: skip
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eiyaopt",
        description="EiyaOpt えいや | Make the leap. Keep the proof.",
        epilog="Job queue: eiyaopt " + " / ".join(_SLURM),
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
    run.add_argument("-o", "--output", type=Path, help="save the result as JSON")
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
    server.add_argument("--port", type=int, default=8000)
    server.add_argument("--open", action="store_true", help="open the browser")
    sub.add_parser("app", help="open the desktop app").add_argument("file", nargs="?")
    sub.add_parser("gpu", help="show usable GPUs and libraries")
    sub.add_parser("mcp", help="MCP server for AI assistants (stdio)")
    return parser


def _serve(parser, args) -> int:
    try:
        import uvicorn

        from .server import LOCAL, create_app, token_from_env
    except ImportError:
        parser.error("Install the Studio first: pip install 'eiyaopt[studio]'")
    if args.host not in LOCAL and not token_from_env():
        parser.error("Listening on other addresses needs EIYAOPT_TOKEN")
    app = create_app()
    if args.open:
        import threading
        import webbrowser

        threading.Timer(1, webbrowser.open, [f"http://{args.host}:{args.port}/"]).start()
    print(f"EiyaOpt Studio  http://{args.host}:{args.port}/", file=sys.stderr)
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        proxy_headers=False,
        access_log=False,
        log_level="warning",
        limit_concurrency=64,
        timeout_keep_alive=5,
        timeout_graceful_shutdown=3,
    )
    return 0


def _app(parser, args) -> int:
    from .desktop import main as desktop

    return desktop(args.file)


def _mcp(parser, args) -> int:
    try:
        from .mcp_server import main as mcp
    except ImportError:
        parser.error("Install MCP support first: pip install 'eiyaopt[mcp]'")
    mcp()
    return 0


def _gpu(parser, args) -> int:
    from . import gpu

    print(json.dumps(gpu.describe(), indent=2))
    return 0


def _schema(parser, args) -> int:
    print(json.dumps(Request.model_json_schema(), ensure_ascii=False, indent=2))
    return 0


def _plan(parser, args) -> int:
    from .autopilot.terminal import plan

    return plan(args)


def _cite(parser, args) -> int:
    from .citations import cite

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
    "serve": lambda parser, args: _serve(parser, args),
    "solve": lambda parser, args: _solve(read_problem(args.file), args),
}


def _internal(argv: list[str]) -> int | None:
    """Processes that this program starts for itself."""
    if argv[:1] == ["_worker"]:
        from ._worker import main as work

        return work()
    if argv[:1] == ["_keep"]:
        from .autopilot.local import keep

        return keep(argv[1:])
    return jobs.schedule() if argv[:1] == ["_scheduler"] else None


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
        if argv and argv[0] in _SLURM:
            return _slurm(argv[0], argv[1:])
        if "-AMPL" in argv[1:]:
            from .ampl import run as ampl

            return ampl(argv)
        parser = _parser()
        args = parser.parse_args(argv)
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


def _show(problem, r):
    """The answer for a person. Color and bars appear in a terminal only."""
    tty = sys.stdout.isatty() and not os.getenv("NO_COLOR")

    def paint(code, text):
        return f"\033[{code}m{text}\033[0m" if tty else text

    story = explain(problem, r)
    print(paint("1", problem.name))
    if r.objective is not None:
        tone = {"optimal": "1;97;48;5;160", "feasible": "1;30;43"}.get(r.status, "1")
        label = {"optimal": "Eiya! Proven optimal", "feasible": "Feasible, not proven"}
        seal = " えいや！ " if tty and r.status == "optimal" else ""
        mark = paint(tone, seal) + " Proven optimal" if seal else label.get(r.status, r.status)
        print(f"\n  {paint('1', number(r.objective))}   {mark}")
    print(f"  {story['headline']}\n")
    shown = [(k, x) for k, x in r.values.items() if abs(x) > 1e-9] or list(r.values.items())
    if shown:
        width = min(40, max(len(k) for k, _ in shown[:40]))
        figures = [number(x) for _, x in shown[:40]]
        right = max(map(len, figures))
        top = max(abs(x) for _, x in shown) or 1
        for (k, x), figure in zip(shown, figures, strict=False):
            bar = paint("34", "█" * max(1, round(24 * abs(x) / top))) if tty else ""
            print(f"  {k:<{width}}  {figure:>{right}}  {bar}".rstrip())
        if len(shown) > 40:
            print(f"  and {len(shown) - 40} more. Use --json to see all")
        print()
    for point in story["points"]:
        print(f"  · {point['text']}")
    if hint := r.details.get("hint"):
        print(f"  · {hint}")
    bound = "" if r.bound is None or r.status == "optimal" else f" · bound {number(r.bound)}"
    print(paint("2", f"  {r.status} · {r.engine} · {r.elapsed:.3f} s{bound}"))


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
        from . import colab

        r = colab.solve(
            problem, gpu=args.gpu, on_note=lambda line: print(line, file=sys.stderr), **options
        )
    else:
        r = solve(problem, threads=args.threads, **options)
    if args.output:
        args.output.write_text(r.model_dump_json(indent=2) + "\n", encoding="utf8")
    if args.json:
        print(r.model_dump_json())
    else:
        _show(problem, r)
    return 0 if r.values else (1 if r.status == "error" else 3)
