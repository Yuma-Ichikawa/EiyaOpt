"""Who may come in, and what may come in: tokens, hosts, sizes and shapes."""

from __future__ import annotations

import asyncio
import contextlib
import os
import secrets
from typing import Any

from fastapi import Depends, HTTPException, Request
from pydantic import ValidationError

from ..schema import Problem, loads
from ..workers import Busy, WorkerFailed

LOCAL = {"127.0.0.1", "::1", "localhost"}
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; font-src 'self'; manifest-src 'self'; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'none'"
)


class Limits:
    """A shared deployment gets tighter limits than a person's own computer."""

    def __init__(self, shared: bool):
        self.shared = shared
        self.bytes = 2**20 if shared else 2**26
        self.seconds = 60 if shared else 86400
        self.variables = 5000 if shared else 1_000_000
        self.constraints = 5000 if shared else 1_000_000
        self.nonzeros = 50_000 if shared else 10_000_000


def token_from_env() -> str:
    token = os.getenv("EIYAOPT_TOKEN", "")
    if token and (
        not token.isascii() or len(token) < 32 or not token.isprintable() or " " in token
    ):
        raise ValueError("EIYAOPT_TOKEN needs at least 32 ASCII characters without spaces")
    return token


def refusal(headers, client, hostname, token) -> tuple[int, str] | None:
    if token:
        given = headers.get("authorization", "").encode()
        if not secrets.compare_digest(given, f"Bearer {token}".encode()):
            return 401, "An API token is required"
    elif client not in LOCAL or hostname not in LOCAL:
        # The host check also stops web pages that rebind their own domain to this machine.
        return 403, "Access from other computers needs EIYAOPT_TOKEN"
    return None


class Gate:
    """Authenticates, bounds, parses and validates requests before any work begins."""

    def __init__(self, token: str, limits: Limits):
        self.token, self.limits = token, limits

    async def guard(self, request: Request):
        refused = refusal(
            request.headers,
            request.client.host if request.client else None,
            request.url.hostname,
            self.token,
        )
        if refused:
            headers = {"WWW-Authenticate": "Bearer"} if refused[0] == 401 else None
            raise HTTPException(*refused, headers=headers)

    async def body(self, request: Request) -> Any:
        kind = request.headers.get("content-type", "").partition(";")[0].strip().lower()
        if kind != "application/json":
            raise HTTPException(415, "Send application/json")
        data = bytearray()
        try:
            async with asyncio.timeout(30):
                async for chunk in request.stream():
                    if len(data) + len(chunk) > self.limits.bytes:
                        size = self.limits.bytes // 2**20
                        raise HTTPException(413, f"The input must not exceed {size} MiB")
                    data.extend(chunk)
        except TimeoutError as exc:
            raise HTTPException(408, "Receiving the input timed out") from exc
        try:
            return loads(bytes(data))
        except (ValueError, RecursionError):
            raise HTTPException(
                422, "Invalid JSON. Check the syntax, the numbers and duplicate keys"
            ) from None

    def check(self, value):
        """Sizes and times that a request may ask for."""
        model, limits = getattr(value, "model", None), self.limits
        if isinstance(model, Problem) and (
            len(model.variables) > limits.variables
            or len(model.constraints) > limits.constraints
            or sum(len(r.terms) for r in model.constraints) > limits.nonzeros
        ):
            raise HTTPException(
                413, "The model is too large for this server. Use the command line"
            )
        if getattr(value, "time_limit", 0) > limits.seconds:
            raise HTTPException(422, f"The time limit must not exceed {limits.seconds} seconds")

    def accept(self, schema):
        """A dependency that hands a valid request to its route."""

        async def dependency(request: Request, _: None = Depends(self.guard)):
            data = await self.body(request)
            try:
                value = schema.model_validate(data)
            except RecursionError:
                raise HTTPException(422, "The JSON is nested too deeply") from None
            except ValidationError as exc:
                first = exc.errors(include_url=False, include_input=False)[0]
                where = ".".join(map(str, first["loc"]))
                message = f"{where} {first['msg']}"[:500].encode("utf8", "replace").decode()
                raise HTTPException(422, message) from None
            self.check(value)
            return value

        return dependency


def documented(schema) -> dict:
    """OpenAPI for a body that a gate reads by itself."""
    content = {"application/json": {"schema": schema.model_json_schema()}}
    return {"requestBody": {"required": True, "content": content}}


@contextlib.contextmanager
def failures():
    """Problems of the solver processes as HTTP answers."""
    try:
        yield
    except Busy as exc:
        raise HTTPException(429, str(exc), headers={"Retry-After": "2"}) from exc
    except TimeoutError as exc:
        raise HTTPException(504, "The calculation exceeded its time limit") from exc
    except WorkerFailed as exc:
        raise HTTPException(500, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
