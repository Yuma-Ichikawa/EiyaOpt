"""Public command line entry point."""

import argparse
import json
import sys
from pathlib import Path
from typing import get_args

from pydantic import ValidationError

from . import __version__, check_prices, read_problem, solve, verify
from .schema import Engine, Request, loads


def main(argv=None):
    parser = argparse.ArgumentParser(prog="eiyaopt", description="EiyaOpt えいやopt | 数理最適化")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="action", required=True)
    run = sub.add_parser("solve", help="JSON / LP / MPS を解く")
    run.add_argument("file", type=Path)
    run.add_argument("--engine", choices=get_args(Engine), default="auto")
    run.add_argument("--time-limit", type=float, default=30)
    run.add_argument("--relative-gap", type=float, default=0)
    run.add_argument("--seed", type=int, default=0)
    run.add_argument("--json", action="store_true")
    run.add_argument("-o", "--output", type=Path, help="結果を JSON に保存")
    check = sub.add_parser("check", help="元のモデルで解を検算")
    check.add_argument("file", type=Path)
    check.add_argument("result", type=Path)
    convert = sub.add_parser("convert", help="標準 JSON へ変換")
    convert.add_argument("file", type=Path)
    sub.add_parser("schema", help="API リクエストの JSON Schema")
    server = sub.add_parser("serve", help="Studio と HTTP API を起動")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    try:
        if args.action == "serve":
            try:
                import uvicorn

                from .server import LOCAL, create_app, token_from_env
            except ImportError:
                parser.error("Studio をインストールしてください (pip install '.[studio]')")
            if args.host not in LOCAL and not token_from_env():
                parser.error("外部での待ち受けには EIYAOPT_TOKEN が必要です")
            uvicorn.run(
                create_app(),
                host=args.host,
                port=args.port,
                proxy_headers=False,
                access_log=False,
                limit_concurrency=32,
                timeout_keep_alive=5,
            )
            return 0
        if args.action == "schema":
            print(json.dumps(Request.model_json_schema(), ensure_ascii=False, indent=2))
            return 0
        problem = read_problem(args.file)
        if args.action == "convert":
            print(problem.model_dump_json(indent=2))
            return 0
        if args.action == "check":
            data = loads(args.result.read_bytes())
            if not isinstance(data, dict) or not isinstance(data.get("values"), dict):
                raise ValueError("結果 JSON に values がありません")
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
        if args.output and args.output.resolve() == args.file.resolve():
            raise ValueError("出力先が入力ファイルと同じです")
        r = solve(
            problem,
            engine=args.engine,
            time_limit=args.time_limit,
            relative_gap=args.relative_gap,
            seed=args.seed,
        )
        if args.output:
            args.output.write_text(r.model_dump_json(indent=2) + "\n", encoding="utf8")
        if args.json:
            print(r.model_dump_json())
        else:
            print(f"{problem.name}   {r.status}   {r.engine}   {r.elapsed:.4f} s")
            print(r.message)
            if r.values:
                print(f"目的値 {r.objective}   界 {r.bound}   相対ギャップ {r.gap}")
                for k, v in list(r.values.items())[:30]:
                    print(f"  {k} = {v}")
                if len(r.values) > 30:
                    print("続きは --json で表示できます")
        return 0 if r.values else (1 if r.status == "error" else 3)
    except ValidationError as exc:
        print(str(exc)[:1600], file=sys.stderr)
    except (ValueError, TypeError, OSError, RecursionError) as exc:
        print(str(exc)[:800], file=sys.stderr)
    return 2
