import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from eiyaopt.server import MAX_BYTES, create_app

ROOT = Path(__file__).resolve().parents[1]
MODEL = json.loads((ROOT / "examples/cargo.json").read_text())
JOB = {"model": MODEL, "time_limit": 5}
TOKEN = "testtoken" * 5


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("EIYAOPT_TOKEN", TOKEN)
    monkeypatch.setenv("PYTHONPATH", str(ROOT / "src") + os.pathsep + os.getenv("PYTHONPATH", ""))
    with TestClient(create_app(), headers={"Authorization": "Bearer " + TOKEN}) as client:
        yield client


def test_contract(client):
    for path in ("/", "/styles.css", "/app.js", "/healthz", "/api/schema", "/openapi.json"):
        r = client.get(path)
        assert r.status_code == 200 and r.headers["X-Content-Type-Options"] == "nosniff"
    assert client.get("/healthz").json()["auth_required"]
    assert client.get("/../server.py").status_code == 404
    assert (
        client.post("/api/solve", json=JOB, headers={"Authorization": "Bearer no"}).status_code
        == 401
    )
    r = client.post("/api/solve", json=JOB)
    assert r.status_code == 200
    assert r.json()["objective"] == 22 and r.json()["details"]["verified"]
    assert TOKEN not in r.text


def test_limits(client):
    for data in (
        JOB | {"engine": "xyz"},
        JOB | {"time_limit": 61},
        JOB | {"extra": 3},
        JOB | {"engine": "assignment"},
        {"model": {}},
        JOB | {"seed": True},
    ):
        r = client.post("/api/solve", json=data)
        assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    assert client.post("/api/solve", content="{}").status_code == 415
    for content, expected in (
        (b'{"model": {}, "model":{}}', 422),
        (b"[" * 2000, 422),
        (b"not json", 422),
        (b"a" * (MAX_BYTES + 1), 413),
    ):
        assert (
            client.post(
                "/api/solve", content=content, headers={"Content-Type": "application/json"}
            ).status_code
            == expected
        )


def test_token(monkeypatch):
    monkeypatch.setenv("EIYAOPT_TOKEN", "short")
    with pytest.raises(ValueError):
        create_app()
    monkeypatch.delenv("EIYAOPT_TOKEN")
    with TestClient(create_app()) as client:
        assert client.post("/api/solve", json=JOB).status_code == 403


def test_failure(monkeypatch, client):
    from eiyaopt import server

    class Process:
        returncode = None

        def kill(self):
            self.returncode = -9

        async def wait(self):
            return self.returncode

        async def communicate(self, payload):
            raise TimeoutError

    proc = Process()

    async def create(*args, **kwargs):
        assert "EIYAOPT_TOKEN" not in kwargs["env"]
        return proc

    monkeypatch.setattr(server.asyncio, "create_subprocess_exec", create)
    assert client.post("/api/solve", json=JOB).status_code == 504
    assert proc.returncode == -9
