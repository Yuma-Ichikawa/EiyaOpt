"""Start the Studio and the HTTP API."""

from __future__ import annotations

import os
import socket
import sys

from .._extras import install

USUAL = 8000


def _free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET) as probe:
        if os.name != "nt":  # there it would allow to share a port that is in use
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError:
            return False
    return True


def choose_port(host: str, wanted: int | None) -> int:
    """The port a person asked for, or the first free one from the usual one on."""
    if wanted is not None:
        if wanted and not _free(host, wanted):
            raise ValueError(
                f"Port {wanted} is in use. Choose another one, such as --port {wanted + 1}"
            )
        return wanted
    return next((p for p in range(USUAL, USUAL + 20) if _free(host, p)), USUAL)


def serve(parser, args) -> int:
    try:
        import uvicorn

        from ..server import LOCAL, create_app, token_from_env
    except ImportError:
        parser.error(f"Install the Studio first: {install('studio')}")
    if args.host not in LOCAL and not token_from_env():
        parser.error("Listening on other addresses needs EIYAOPT_TOKEN")
    args.port = choose_port(args.host, args.port)
    app = create_app()
    if args.open:
        import threading
        import webbrowser

        threading.Timer(1, webbrowser.open, [f"http://{args.host}:{args.port}/"]).start()
    print(
        f"EiyaOpt Studio  http://{args.host}:{args.port}/\nPress Ctrl+C to stop", file=sys.stderr
    )
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        proxy_headers=False,
        access_log=False,
        log_level="warning",
        limit_concurrency=256,  # a browser opens about six for every tab
        timeout_keep_alive=5,
        timeout_graceful_shutdown=3,
    )
    return 0
