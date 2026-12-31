import asyncio
import os
import sys
from pathlib import Path

import pytest

mcp = pytest.importorskip("mcp")

from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

MODEL = "max: 45 chair + 70 desk\nwood: 2 chair + 5 desk <= 100\nlabor: 3 chair + 2 desk <= 90\nint chair, desk"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def env(tmp_path):
    return os.environ | {"EIYAOPT_HOME": str(tmp_path), "PYTHONPATH": str(ROOT / "src")}


def connect(env):
    parameters = StdioServerParameters(
        command=sys.executable, args=["-m", "eiyaopt", "mcp"], env=env
    )
    return Client(stdio_client(parameters))


def test_tools(env):
    async def scenario():
        async with connect(env) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            assert {
                "solve_optimization",
                "check_model",
                "suggest_relaxation",
                "submit_job",
            } <= set(tools)
            solver = tools["solve_optimization"]
            assert solver.annotations.read_only_hint
            uri = solver.meta["ui"]["resourceUri"]
            view = (await client.read_resource(uri)).contents[0]
            assert view.mime_type == "text/html;profile=mcp-app"
            assert "--space-4" in view.text and "https://" not in view.text

            async def call(name, **arguments):
                return await client.call_tool(name, arguments)

            r = await call("solve_optimization", model=MODEL)
            data = r.structured_content
            assert (data["status"], data["objective"]) == ("optimal", 1760)
            assert data["values"] == {"chair": 22, "desk": 11}
            assert "1,760" in data["explanation"]["headline"] and r.content[0].text

            r = await call("balance_goals", model=MODEL, second="wood", points=4)
            assert r.structured_content["points"][0]["value"] == 1760
            r = await call("why_not", model=MODEL, decision="desk", value=25)
            assert r.structured_content["possible"] is False
            r = await call("suggest_alternatives", model=MODEL)
            assert not r.is_error, r.content[0].text
            r = await call("price_of_safety", model=MODEL, spread=0.05)
            assert r.structured_content["levels"][0]["value"] == 1760
            r = await call("replan", model=MODEL, old={"chair": 20, "desk": 11}, within=0.06)
            assert r.structured_content["changes"] == []

            r = await call("solve_optimization", model="max: x\nc: x + <= 3")
            assert r.is_error and "Line 2" in r.content[0].text  # enough to repair the model

            r = await call("check_model", model=MODEL)
            assert r.structured_content["summary"]["class"] == "MILP"
            r = await call(
                "compare_scenarios",
                model=MODEL,
                scenarios=[{"name": "wood", "rhs": {"wood": 120}}],
            )
            assert r.structured_content["result"][0]["objective"] == 1975
            r = await call("compare_scenarios", model=MODEL, scenarios=[{"rhs": {"steel": 1}}])
            assert r.is_error and "steel" in r.content[0].text
            r = await call("convert_model", content=MODEL, source="text", target="python")
            assert "m.maximize" in r.content[0].text
            r = await call("job_status", job_id=999)
            assert r.is_error and "999" in r.content[0].text
            prompts = await client.list_prompts()
            assert [p.name for p in prompts.prompts] == ["formulate"]

    asyncio.run(asyncio.wait_for(scenario(), 60))


def test_examples_in_the_guide_are_valid():
    import re

    from eiyaopt import parse, solve

    guide = (ROOT / "src/eiyaopt/assistant.md").read_text(encoding="utf8")
    blocks = [b for b in re.findall(r"```\n(.*?)```", guide, re.DOTALL) if "max:" in b]
    assert blocks and all(solve(parse(b)).status == "optimal" for b in blocks)
