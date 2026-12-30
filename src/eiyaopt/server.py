"""Single-tenant Studio service. Default to local-only, isolate every solver job."""

import asyncio
import contextlib
import os
import secrets
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError

from . import __version__
from .schema import Request as Job
from .schema import Result, loads

STUDIO = Path(__file__).parent / "studio"
MAX_BYTES = 1024 * 1024
LOCAL = {"127.0.0.1", "::1", "localhost"}


def token_from_env():
    token = os.getenv("EIYAOPT_TOKEN", "")
    if token and (
        not token.isascii() or len(token) < 32 or not token.isprintable() or " " in token
    ):
        raise ValueError("EIYAOPT_TOKEN は空白なしの ASCII 文字で 32 文字以上にしてください")
    return token


async def isolated(job: Job):
    env = {k: v for k, v in os.environ.items() if k != "EIYAOPT_TOKEN"}
    env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    child = await asyncio.create_subprocess_exec(
        sys.executable,
        "-P",
        "-m",
        "eiyaopt._worker",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=env,
    )
    try:
        out, _ = await asyncio.wait_for(
            child.communicate(job.model_dump_json().encode()), timeout=job.time_limit + 5
        )
    except TimeoutError as exc:
        raise HTTPException(504, "求解プロセスが制限時間を超えました") from exc
    finally:
        if child.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                child.kill()
            await child.wait()
    if child.returncode == 2:
        raise HTTPException(422, loads(out)["detail"])
    if child.returncode:
        raise HTTPException(500, "求解プロセスを完了できませんでした")
    return Result.model_validate_json(out)


def create_app():
    token = token_from_env()
    app = FastAPI(title="EiyaOpt", version=__version__, docs_url=None, redoc_url=None)
    slots = asyncio.Semaphore(2)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(
            {
                "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-store",
            }
        )
        return response

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(STUDIO / "index.html")

    @app.get("/app.js", include_in_schema=False)
    async def script():
        return FileResponse(STUDIO / "app.js", media_type="application/javascript")

    @app.get("/styles.css", include_in_schema=False)
    async def styles():
        return FileResponse(STUDIO / "styles.css")

    @app.get("/healthz")
    async def health():
        return {"status": "ok", "version": __version__, "auth_required": bool(token)}

    @app.get("/api/schema")
    async def schema():
        return JSONResponse(Job.model_json_schema())

    @app.post(
        "/api/solve",
        response_model=Result,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": {"$ref": "/api/schema"}}},
            }
        },
    )
    async def execute(request: Request):
        if token:
            expected = f"Bearer {token}".encode()
            if not secrets.compare_digest(
                request.headers.get("authorization", "").encode(), expected
            ):
                raise HTTPException(
                    401, "API トークンが必要です", headers={"WWW-Authenticate": "Bearer"}
                )
        elif (
            not request.client
            or request.client.host not in LOCAL
            or request.url.hostname not in LOCAL
        ):
            raise HTTPException(403, "外部アクセスには EIYAOPT_TOKEN が必要です")
        if (
            request.headers.get("content-type", "").partition(";")[0].strip().lower()
            != "application/json"
        ):
            raise HTTPException(415, "application/json を指定してください")
        if slots.locked():
            raise HTTPException(
                429, "求解中です。後でもう一度お試しください", headers={"Retry-After": "2"}
            )
        async with slots:
            body = bytearray()
            try:
                async with asyncio.timeout(10):
                    async for chunk in request.stream():
                        if len(body) + len(chunk) > MAX_BYTES:
                            raise HTTPException(413, "入力は 1 MiB 以下にしてください")
                        body.extend(chunk)
            except TimeoutError as exc:
                raise HTTPException(408, "入力の受信がタイムアウトしました") from exc
            try:
                job = Job.model_validate(loads(body))
            except ValidationError as exc:
                err = exc.errors(include_url=False, include_input=False)[0]
                loc = ".".join(map(str, err["loc"]))
                msg = f"{loc} {err['msg']}"[:500].encode("utf8", "replace").decode()
                raise HTTPException(422, msg) from None
            except (ValueError, RecursionError, UnicodeError):
                raise HTTPException(
                    422, "JSON の構文、数値、重複キーを確認してください"
                ) from None
            if job.time_limit > 60:
                raise HTTPException(
                    422,
                    "Studio の制限時間は最大 60 秒です。長時間の計算には CLI を利用してください",
                )
            if (
                len(job.model.variables) > 5000
                or len(job.model.constraints) > 5000
                or sum(len(r.terms) for r in job.model.constraints) > 50000
            ):
                raise HTTPException(413, "API 上限を超えました。CLI を利用してください")
            return await isolated(job)

    return app
