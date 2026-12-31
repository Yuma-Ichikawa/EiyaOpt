"""Start the Studio and the HTTP API."""

from __future__ import annotations

import sys


def serve(parser, args) -> int:
    try:
        import uvicorn

        from ..server import LOCAL, create_app, token_from_env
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
