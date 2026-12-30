"""Command line entry point. Without arguments it opens the Studio."""

from __future__ import annotations

import argparse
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
from .insights import explain, relax
from .schema import Engine, Request, loads

_SLURM = ("sbatch", "srun", "squeue", "scancel", "sacct", "scontrol")


def _batch_parser(prog: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=f"eiyaopt {prog}", description="Slurm 互換のジョブ投入")
    p.add_argument("-J", "--job-name")
    p.add_argument("-c", "--cpus-per-task", type=int, default=None)
    p.add_argument("-t", "--time", help="分、MM:SS、HH:MM:SS、D-HH:MM:SS")
    p.add_argument("-o", "--output", default=None, help="%%j ID、%%x 名前、%%A 配列、%%a 番号")
    p.add_argument("-e", "--error")
    p.add_argument("-D", "--chdir")
    p.add_argument("-d", "--dependency", help="afterok:ID、afterany:ID、singleton")
    p.add_argument("-a", "--array", help="0-9%%2 のように指定")
    p.add_argument("--gres", help="gpu:T4:1 のように指定すると Google Colab の GPU で計算")
    p.add_argument("--wrap", help="スクリプトの代わりに実行するコマンド")
    p.add_argument("--parsable", action="store_true", help="ジョブ ID だけを表示")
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
        raise ValueError("--gres は gpu:T4:1 のように、GPU 1 台で指定してください")
    return (rest or ["T4"])[0].upper()


def _sbatch(argv: list[str]) -> int:
    parser = _batch_parser("sbatch")
    parser.add_argument("script", nargs="?", help="モデル、または #SBATCH 行を含むスクリプト")
    parser.add_argument("args", nargs=argparse.REMAINDER)
    given = parser.parse_args(argv)
    script = Path(given.script) if given.script else None
    model = script is not None and script.name.lower().endswith(jobs.MODELS)
    body = ""
    if script and not model:
        body = script.read_text(encoding="utf8")
        if not body.startswith("#!"):
            raise ValueError("スクリプトの 1 行目に #!/bin/bash などを書いてください")
        # The command line wins over the directives in the file, as in Slurm.
        merged = parser.parse_args([*jobs.directives(body), *argv])
        given = merged
    if given.gres and not model:
        raise ValueError("--gres はモデルのファイルにだけ使えます")
    if (script is None) == (given.wrap is None):
        raise ValueError("モデル、スクリプト、--wrap のいずれかを 1 つ指定してください")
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
        raise ValueError("実行するコマンドを指定してください")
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
        print("時間制限に達しました", file=sys.stderr)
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
        description="EiyaOpt えいやopt | 数理最適化",
        epilog="ジョブ管理: eiyaopt " + " / ".join(_SLURM),
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="action")
    run = sub.add_parser("solve", help="モデルを解く (.eiya / .json / .lp / .mps)")
    run.add_argument("file", type=Path)
    run.add_argument("--engine", choices=get_args(Engine), default="auto")
    run.add_argument("--time-limit", type=float, default=30)
    run.add_argument("--relative-gap", type=float, default=0)
    run.add_argument("--seed", type=int, default=0)
    run.add_argument(
        "--threads", type=int, default=int(os.getenv("SLURM_CPUS_PER_TASK", "0") or 0)
    )
    run.add_argument("--on", choices=["here", "colab"], default="here", help="計算する場所")
    run.add_argument("--gpu", default="T4", help="Colab の GPU (T4、L4、G4、A100、H100)")
    run.add_argument("--json", action="store_true")
    run.add_argument("--progress", action="store_true", help="途中経過を標準エラーに表示")
    run.add_argument("-o", "--output", type=Path, help="結果を JSON に保存")
    fix = sub.add_parser("relax", help="実行不可能なモデルで、緩めるべき制約を調べる")
    fix.add_argument("file", type=Path)
    check = sub.add_parser("check", help="元のモデルで解を検算")
    check.add_argument("file", type=Path)
    check.add_argument("result", type=Path)
    convert = sub.add_parser("convert", help="モデルの形式を変換")
    convert.add_argument("file", type=Path)
    convert.add_argument("--to", choices=FORMATS, default="json")
    sub.add_parser("schema", help="API リクエストの JSON Schema")
    server = sub.add_parser("serve", help="Studio と HTTP API を起動")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8000)
    server.add_argument("--open", action="store_true", help="ブラウザで開く")
    sub.add_parser("app", help="デスクトップアプリを開く").add_argument("file", nargs="?")
    sub.add_parser("gpu", help="使える GPU とライブラリを表示")
    sub.add_parser("mcp", help="AI アシスタント用の MCP サーバー (stdio)")
    return parser


def _serve(parser, args) -> int:
    try:
        import uvicorn

        from .server import LOCAL, create_app, token_from_env
    except ImportError:
        parser.error("Studio をインストールしてください (pip install 'eiyaopt[studio]')")
    if args.host not in LOCAL and not token_from_env():
        parser.error("外部での待ち受けには EIYAOPT_TOKEN が必要です")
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


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["_worker"]:
        from ._worker import main as work

        return work()
    if argv[:1] == ["_scheduler"]:
        return jobs.schedule()
    try:
        if argv and argv[0] in _SLURM:
            return _slurm(argv[0], argv[1:])
        parser = _parser()
        args = parser.parse_args(argv)
        if args.action is None:
            parser.print_help()
            return 0
        if args.action == "serve":
            return _serve(parser, args)
        if args.action == "app":
            from .desktop import main as desktop

            return desktop(args.file)
        if args.action == "mcp":
            try:
                from .mcp_server import main as mcp
            except ImportError:
                parser.error("MCP をインストールしてください (pip install 'eiyaopt[mcp]')")
            mcp()
            return 0
        if args.action == "gpu":
            from . import gpu

            print(json.dumps(gpu.describe(), indent=2))
            return 0
        if args.action == "schema":
            print(json.dumps(Request.model_json_schema(), ensure_ascii=False, indent=2))
            return 0
        problem = read_problem(args.file)
        if args.action == "convert":
            print(export(problem, args.to).rstrip("\n"))
            return 0
        if args.action == "relax":
            print(json.dumps(relax(problem), ensure_ascii=False, indent=2))
            return 0
        if args.action == "check":
            return _check(problem, args.result)
        return _solve(problem, args)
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
        raise ValueError("結果 JSON に values がありません")  # noqa: TRY004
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
        raise ValueError("出力先が入力ファイルと同じです")

    def report(point):
        print(
            f"{point['t']:8.2f}s  {point['objective']}  界 {point['bound']}  {point['source']}",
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
        story = explain(problem, r)
        print(f"{problem.name}   {r.status}   {r.engine}   {r.elapsed:.4f} s")
        print(story["headline"])
        for point in story["points"]:
            print(f"  ・{point['text']}")
        if r.values:
            print(f"目的値 {r.objective}   界 {r.bound}   相対ギャップ {r.gap}")
            if hint := r.details.get("hint"):
                print(hint)
            for k, v in list(r.values.items())[:30]:
                print(f"  {k} = {v}")
            if len(r.values) > 30:
                print("続きは --json で表示できます")
    return 0 if r.values else (1 if r.status == "error" else 3)
