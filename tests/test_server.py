import base64
import contextlib
import json
import os
import random
import time
from pathlib import Path

import pytest
from fake_ai import Fake
from fastapi.testclient import TestClient

from eiyaopt import dump, parse
from eiyaopt.server import create_app

ROOT = Path(__file__).resolve().parents[1]
MODEL = json.loads((ROOT / "examples/cargo.json").read_text(encoding="utf8"))
JOB = {"model": MODEL, "time_limit": 5}
TOKEN = "testtoken" * 5
LOCAL = {"base_url": "http://127.0.0.1:8000", "client": ("127.0.0.1", 5000)}


@pytest.fixture(autouse=True)
def source_path(monkeypatch, tmp_path):
    path = str(ROOT / "src") + os.pathsep + os.getenv("PYTHONPATH", "")
    monkeypatch.setenv("PYTHONPATH", path)
    monkeypatch.setenv("EIYAOPT_HOME", str(tmp_path))
    monkeypatch.delenv("EIYAOPT_TOKEN", raising=False)


@pytest.fixture
def shared(monkeypatch):
    monkeypatch.setenv("EIYAOPT_TOKEN", TOKEN)
    with TestClient(create_app(), headers={"Authorization": "Bearer " + TOKEN}) as client:
        yield client


@pytest.fixture
def local():
    with TestClient(create_app(), **LOCAL) as client:
        yield client


def events(response):
    return [json.loads(part[6:]) for part in response.text.split("\n\n") if part]


def test_contract(shared):
    for path in ("/", "/assets/app.css", "/assets/main.js", "/healthz", "/api/schema",
                 "/openapi.json", "/llms.txt", "/api/templates?lang=en"):  # fmt: skip
        r = shared.get(path)
        assert r.status_code == 200 and r.headers["X-Content-Type-Options"] == "nosniff"
        assert "unsafe" not in r.headers["Content-Security-Policy"]
    assert shared.get("/healthz").json()["auth_required"]
    for path in ("/../server.py", "/assets/../../server.py", "/assets/%2e%2e/%2e%2e/server.py"):
        assert shared.get(path).status_code == 404
    r = shared.post("/api/solve", json=JOB)
    assert r.status_code == 200
    assert r.json()["objective"] == 22 and r.json()["details"]["verified"]
    assert TOKEN not in r.text


def test_a_whole_answer_can_be_sent_back(local):
    """Clients may return exactly what they received, with the explanation and the picture."""
    model = next(t for t in local.get("/api/templates").json() if t["id"] == "routes")["model"]
    answer = events(local.post("/api/solve/stream", json={"model": model}))[-1]["data"]
    assert answer["picture"]["kind"] == "map"
    body = {"model": model, "result": answer, "target": "html"}
    r = local.post("/api/document", json=body)
    assert r.status_code == 200 and 'class="picture"' in r.json()["content"]


@pytest.mark.parametrize(
    "path", ["/api/solve", "/api/solve/stream", "/api/convert", "/api/export", "/api/analyze",
             "/api/relax", "/api/sweep", "/api/stop/x", "/api/tradeoff", "/api/replan",
             "/api/safety", "/api/why", "/api/check", "/mcp"]
)  # fmt: skip
def test_every_endpoint_needs_the_token(shared, path):
    headers = {"Authorization": "Bearer no"}
    assert shared.post(path, json={}, headers=headers).status_code == 401
    assert shared.get("/api/info", headers=headers).status_code == 401


def test_limits(shared):
    for data in (
        JOB | {"engine": "xyz"},
        JOB | {"time_limit": 61},
        JOB | {"extra": 3},
        JOB | {"engine": "assignment"},
        {"model": {}},
        JOB | {"seed": True},
    ):
        r = shared.post("/api/solve", json=data)
        assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    assert shared.post("/api/solve", content="{}").status_code == 415
    kind = {"Content-Type": "application/json"}
    for content, expected in (
        (b'{"model": {}, "model":{}}', 422),
        (b"[" * 2000, 422),
        (b"not json", 422),
        (b"a" * (2**20 + 1), 413),
    ):
        assert shared.post("/api/solve", content=content, headers=kind).status_code == expected
    many = {"sense": "max", "variables": [{"name": f"x{i}"} for i in range(5001)]}
    assert shared.post("/api/solve", json={"model": many}).status_code == 413


def test_only_this_computer_without_a_token(monkeypatch):
    monkeypatch.setenv("EIYAOPT_TOKEN", "short")
    with pytest.raises(ValueError):
        create_app()
    monkeypatch.delenv("EIYAOPT_TOKEN")
    for options in (
        {},
        LOCAL | {"client": ("10.0.0.2", 5000)},
        LOCAL | {"base_url": "http://evil.example"},
    ):
        with TestClient(create_app(), **options) as client:
            assert client.post("/api/solve", json=JOB).status_code == 403
            r = client.post("/mcp", json={}, follow_redirects=False)
            assert r.status_code == 403  # answered in place, without a redirect to /mcp/
    with TestClient(create_app(), **LOCAL) as client:
        r = client.post("/mcp", json={}, headers={"Origin": "https://evil.example"})
        assert r.status_code == 403


def test_stream(local):
    seen = events(local.post("/api/solve/stream", json=JOB | {"lang": "en"}))
    assert [e["type"] for e in (seen[0], seen[-1])] == ["job", "result"]
    result = seen[-1]["data"]
    assert result["objective"] == 22 and "maximum" in result["explanation"]["headline"]
    assert result["constraints"][0]["binding"]
    seen = events(local.post("/api/solve/stream", json=JOB | {"engine": "interval"}))
    assert seen[-1]["type"] == "error" and "interval" in seen[-1]["data"]


def test_stop_keeps_the_best_solution(local):
    from test_race import hard

    job = {"model": hard().model_dump(), "time_limit": 60, "threads": 2}
    start = time.perf_counter()
    app = local.app
    # The test client buffers streams, so ask the worker pool itself.
    import asyncio

    from eiyaopt.workers import Workers

    async def scenario():
        pool, last = Workers(limit=1), None
        async for event in pool.stream({"op": "solve", "job": job}, timeout=90, ident="a"):
            last = event
            if event["type"] == "progress" and event["data"]["objective"] is not None:
                assert await pool.stop("a")
        assert not await pool.stop("a")
        # The same process serves the next request.
        worker = pool.idle[0].process.pid
        again = await pool.call({"op": "solve", "job": JOB}, timeout=30)
        assert again["objective"] == 22 and pool.idle[0].process.pid == worker
        await pool.close()
        return last

    last = asyncio.run(scenario())
    assert app and last["type"] == "result" and last["data"]["status"] == "feasible"
    assert time.perf_counter() - start < 40


def test_convert_export_relax_sweep(local):
    text = "max: 45 a + 70 b\nwood: 2 a + 5 b <= 100\nlabor: 3 a + 2 b <= 90"
    r = local.post("/api/convert", json={"content": text, "target": "lp"}).json()
    assert r["summary"]["class"] == "LP" and "Maximize" in r["content"]
    back = local.post("/api/convert", json={"content": r["content"], "source": "lp"}).json()
    assert back["model"]["objective"] == {"a": 45, "b": 70}
    model = parse(text)
    out = local.post("/api/export", json={"model": model.model_dump(), "target": "text"}).json()
    assert out["content"] == dump(model)
    bad = local.post("/api/convert", json={"content": "max: x\nc: x <"})
    assert bad.status_code == 422 and "Line 2" in bad.json()["detail"]

    tight = parse("min: x + y\nneed: x + y >= 10\ncap: x <= 3\ncap2: y <= 4")
    out = local.post("/api/relax", json={"model": tight.model_dump()}).json()
    assert out["possible"] and out["changes"][0] == {
        "constraint": "need", "op": ">=", "from": 10, "to": 7, "change": -3,
    }  # fmt: skip
    sweep = {"model": model.model_dump(), "kind": "rhs", "name": "wood", "start": 0, "stop": 60}
    out = local.post("/api/sweep", json=sweep | {"steps": 3}).json()
    assert [q["objective"] for q in out] == [0, 675, 1350]
    assert local.post("/api/sweep", json=sweep | {"name": "none"}).status_code == 422
    curved = parse("max: x*y - x^2\nx + y <= 4\nz >= 0").model_dump()
    ground = {"model": curved, "values": {"x": 1, "y": 3, "z": 0}}
    out = local.post("/api/landscape", json=ground).json()
    assert out["axes"] == ["x", "y"] and out["best"] == [1, 3, 2] and out["slice"]
    assert len(out["height"]) == len(out["y"]) and any(map(any, out["allowed"]))
    assert local.post("/api/landscape", json=ground | {"values": {"x": 1}}).status_code == 422


def test_busy_and_timeout(monkeypatch, shared):
    from eiyaopt import workers

    async def slow(self, request, **_):
        raise TimeoutError
        yield

    monkeypatch.setattr(workers.Workers, "stream", slow)
    assert shared.post("/api/solve", json=JOB).status_code == 504

    async def busy(self, request, **_):
        raise workers.Busy("busy")
        yield

    monkeypatch.setattr(workers.Workers, "stream", busy)
    r = shared.post("/api/solve", json=JOB)
    assert r.status_code == 429 and r.headers["Retry-After"]


def test_worker_never_sees_the_token(monkeypatch):
    from eiyaopt.workers import environment

    monkeypatch.setenv("EIYAOPT_TOKEN", TOKEN)
    assert "EIYAOPT_TOKEN" not in environment()


def test_desktop_requests():
    class Host:
        def __init__(self):
            self.calls = []

        def save(self, name, content, encoded):
            assert not encoded
            self.calls.append((name, content))
            return True

        def open_link(self, url):
            return url.startswith("https://")

        def answer(self, value):
            self.calls.append(value)

        recall = lambda self: self.kept
        keep = lambda self, content: setattr(self, "kept", content)
        kept = None

    host = Host()
    with TestClient(create_app(TOKEN, shared=False, desktop=host), **LOCAL) as client:
        assert (
            client.post("/api/desktop/save", json={"name": "a", "content": "b"}).status_code
            == 401
        )
        client.headers["Authorization"] = "Bearer " + TOKEN
        assert client.get("/api/info").json()["desktop"]
        r = client.post("/api/desktop/save", json={"name": "a.csv", "content": "値"})
        assert r.json() == {"saved": True} and host.calls == [("a.csv", "値")]
        assert client.post("/api/desktop/open", json={"url": "file:///etc"}).json() == {
            "opened": False
        }
        assert client.get("/api/desktop/state").json() == {"content": None}
        client.post("/api/desktop/state", json={"content": "{}"})
        assert client.get("/api/desktop/state").json() == {"content": "{}"}
        del client.headers["Authorization"]
        assert client.get("/api/desktop/state").status_code == 401
    with TestClient(create_app(TOKEN), **LOCAL) as client:
        client.headers["Authorization"] = "Bearer " + TOKEN
        r = client.post("/api/desktop/save", json={"name": "a", "content": "b"})
        assert r.status_code == 404


def test_work_of_the_app_survives(tmp_path):
    from eiyaopt.desktop import Store

    store = Store(tmp_path / "state.json")
    assert store.recall() is None and store.setting("lang") is None
    store.keep('{"settings": {"lang": "ja"}, "recents": ["計画"]}')
    assert "計画" in Store(tmp_path / "state.json").recall() and store.setting("lang") == "ja"
    store.keep("damaged")
    assert store.setting("lang") is None
    assert [x.name for x in tmp_path.iterdir()] == ["state.json"]


def test_looking_for_a_new_version(monkeypatch):
    import io

    from eiyaopt import updates

    asked = []

    def answer(text):
        def urlopen(request, timeout):
            asked.append(request)
            if text is None:
                raise OSError("offline")
            return io.BytesIO(text.encode())

        monkeypatch.setattr(updates.urllib.request, "urlopen", urlopen)

    monkeypatch.setattr(updates, "__version__", "0.9.1")
    with TestClient(create_app(""), **LOCAL) as client:
        assert client.get("/api/info").json()["updates"] and not asked  # nobody asked yet
        for tag, newer in (("v0.10.0", True), ("v0.9.1", False), ("v0.8.9", False)):
            answer(f'{{"tag_name": "{tag}"}}')
            assert client.get("/api/update").json()["newer"] is newer
        assert dict(asked[0].header_items()) == {"User-agent": "EiyaOpt"}
        for broken in (None, "<html>", "[]"):
            answer(broken)
            assert client.get("/api/update").status_code == 502
    with TestClient(create_app(TOKEN), **LOCAL) as client:
        client.headers["Authorization"] = "Bearer " + TOKEN
        assert client.get("/api/update").status_code == 403


def test_port_of_the_studio():
    import socket

    from eiyaopt.cli.serve import choose_port

    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        with pytest.raises(ValueError, match=f"Port {port} is in use"):
            choose_port("127.0.0.1", port)
        assert choose_port("127.0.0.1", None) != port


def test_studio_link_round_trip():
    pytest.importorskip("mcp")
    from eiyaopt.mcp_server import link

    model = parse("max: 椅子\nc: 椅子 <= 4\nc2: 椅子 >= 1").model_dump()
    code = link(model).split("#model=")[1]
    data = json.loads(base64.urlsafe_b64decode(code + "=" * (-len(code) % 4)))
    assert parse(dump(type(parse("max: x")).model_validate(data))).model_dump() == model


def test_abandoned_solves_free_their_place():
    """Closing the browser during a solve must not use up the capacity of the server."""
    import asyncio

    from eiyaopt.workers import Workers

    rng = random.Random(4)
    lines = [
        " + ".join(f"{rng.randint(100, 999)} x{i}" for i in range(40)) + " <= 9000"
        for _ in range(30)
    ]
    hard = parse(
        "max: " + " + ".join(f"{rng.randint(100, 999)} x{i}" for i in range(40)) + "\n"
        + "\n".join(lines) + "\nint " + ", ".join(f"x{i}" for i in range(40))
    )  # fmt: skip
    slow = {"op": "solve", "job": {"model": hard.model_dump(), "time_limit": 60}}

    async def abandon(pool):
        async for _ in pool.stream(slow, timeout=90):
            await asyncio.sleep(60)

    async def scene():
        pool = Workers(limit=1)
        for _ in range(3):
            task = asyncio.create_task(abandon(pool))
            await asyncio.sleep(2.5)
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        quick = {"op": "solve", "job": {"model": parse("max: x\nc: x <= 4").model_dump()}}
        r = await asyncio.wait_for(pool.call(quick, timeout=30), 30)
        assert pool.busy == 0
        await pool.close()
        return r["objective"]

    assert asyncio.run(scene()) == 4


def test_autopilot_over_http(local, monkeypatch, tmp_path):
    monkeypatch.setenv("EIYAOPT_HOME", str(tmp_path))
    fake = Fake()
    encode = lambda text: base64.b64encode(text.encode()).decode()
    files = [
        {
            "name": "products.csv",
            "content": encode("product,profit,demand\nChair,45,40\nDesk,70,15\n"),
        },
        {
            "name": "use.csv",
            "content": encode("product,resource,hours\nChair,wood,2\nDesk,wood,5\n"),
        },
        {"name": "stock.csv", "content": encode("resource,available\nwood,100\n")},
    ]
    task = {"goal": "Earn the most. Wood is limited.", "files": files}
    seen = events(local.post("/api/plan", json=task))
    assert seen[-1] == {"type": "error", "data": "Choose an AI in Settings first"}
    r = local.post("/api/ai", json={"kind": "server", "model": "fake", "url": fake.url})
    assert r.json()["ready"] and r.json()["choice"]["private"]
    seen = events(local.post("/api/plan", json=task))
    out = seen[-1]["data"]
    assert seen[-1]["type"] == "result" and out["result"]["status"] == "optimal"
    assert {"read", "understood", "built", "solving"} <= {e["type"] for e in seen}
    asked = len(fake.requests)
    again = {"files": files, "recipe": out["recipe"], "title": "Again"}
    assert events(local.post("/api/plan", json=again))[-1]["data"]["title"] == "Again"
    assert len(fake.requests) == asked
    fake.close()
    assert local.post("/api/plan", json={}).status_code == 422
    broken = {"files": [{"name": "a.csv", "content": "%%"}]}
    assert "damaged" in local.post("/api/plan", json=broken).json()["detail"]
    r = local.post("/api/ai", json={"kind": "local", "model": "/etc/passwd"})
    assert r.status_code == 422


def test_visitors_of_a_shared_server_cannot_choose_the_ai(shared):
    r = shared.post("/api/ai", json={"kind": "server", "model": "x", "url": "http://10.0.0.1/v1"})
    assert r.status_code == 403
    assert shared.post("/api/ai/download", json={"id": "x"}).status_code == 403
    assert "servers" not in shared.get("/api/ai").json()


def test_questions(local):
    text = "max: 45 a + 70 b\nwood: 2 a + 5 b <= 100\nlabor: 3 a + 2 b <= 90\nint a, b"
    model = local.post("/api/convert", json={"content": text}).json()["model"]

    def ask(path, **data):
        r = local.post(f"/api/{path}", json={"model": model} | data)
        assert r.status_code == 200, r.text
        return r.json()

    best = ask("solve")
    out = ask("tradeoff", goal="wood", points=5)
    assert out["points"][0]["value"] == 1760 and out["proven"]
    out = ask("safety", spread=0.1, values=best["values"])
    assert out["now"]["safe"] < 0.9 and out["levels"][0]["value"] == 1760
    out = ask("why", result=best, name="b", value=12, lang="ja")
    assert out["possible"] and "悪くなります" in out["text"]
    old = {"a": 20, "b": 11}
    out = ask("replan", old=old, within=0.06)
    assert out["details"]["changes"] == [] and out["explanation"]["headline"]
    assert ask("replan", old=old, curve=True)["points"][-1]["changes"] == []
    out = ask("check", values=old, bound=1760)
    assert (out["status"], out["objective"]) == ("feasible", 1670) and out["constraints"]
    assert ask("check", values=best["values"], bound=1760)["status"] == "optimal"
    r = local.post("/api/check", json={"model": model, "values": {"a": 99, "b": 0}})
    assert r.status_code == 422 or r.status_code == 400
    r = local.post("/api/tradeoff", json={"model": model, "goal": "nothing"})
    assert "nothing" in r.text and r.status_code in (400, 422)
