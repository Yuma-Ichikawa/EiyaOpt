"""Model Context Protocol server: the solver as tools for Claude, ChatGPT, Cursor and others.

Hosts that support MCP Apps also show results in an interactive view. All others get the same
content as text and structured data.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.apps import Apps
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, Field

from . import __version__, jobs
from .insights import number
from .insights.pictures import drawing, words
from .schema import Problem, Result
from .templates import catalog
from .workers import Busy, WorkerFailed, Workers

VIEW = "ui://eiyaopt/result.html"
PICTURE = "eiyaopt/picture"
_HERE = Path(__file__).parent
_READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)

Text = Annotated[
    str,
    Field(
        description="Plain-text model. Example: 'max: 45 chair + 70 desk\\nwood: 2 chair + 5 desk"
        " <= 100\\nlabor: 3 chair + 2 desk <= 90\\nint chair, desk'. Labels name constraints,"
        " 'x <= 40' without a label is a bound, 'int', 'bin' and 'free' declare variables that"
        " otherwise are continuous and nonnegative."
    ),
]
Lang = Annotated[Literal["ja", "en"], Field(description="Language of the explanation")]


class Solution(BaseModel):
    """A verified answer with everything needed to explain it."""

    status: str = Field(description="optimal, feasible, infeasible, unbounded, limit or error")
    objective: float | None = None
    values: dict[str, float] = Field(default_factory=dict, description="Nonzero variables")
    zero_variables: int = 0
    bound: float | None = None
    gap: float | None = None
    plan: list[str] = Field(
        default_factory=list,
        description="The plan in words: routes, machines, boxes or deliveries",
    )
    explanation: dict[str, Any] = Field(default_factory=dict)
    constraints: list[dict[str, Any]] = Field(default_factory=list)
    shadow_prices: dict[str, float] = Field(default_factory=dict)
    engine: str = ""
    elapsed: float = 0
    model_name: str = ""
    sense: str = ""


def link(model: dict, base: str = "http://127.0.0.1:8000/") -> str:
    """Address that opens a model in a running Studio. The fragment stays in the browser."""
    slim = {k: v for k, v in model.items() if v or k in ("objective", "constraints")}
    data = json.dumps(slim, ensure_ascii=False, separators=(",", ":")).encode()
    return f"{base}#model={base64.urlsafe_b64encode(data).decode().rstrip('=')}"


def _view() -> str:
    """One self-contained document, since hosts block requests from the sandboxed frame."""
    page = (_HERE / "studio" / "result-view.html").read_text(encoding="utf8")
    tokens = (_HERE / "studio" / "assets" / "tokens.css").read_text(encoding="utf8")
    seal = (_HERE / "studio" / "assets" / "seal.svg").read_text(encoding="utf8")
    page = page.replace("/*TOKENS*/", tokens + drawing.STYLE)
    return page.replace("<!--SEAL-->", seal.strip())


class _Desk:
    """What every tool needs: reading models and asking a worker."""

    def __init__(self, workers: Workers | None, max_seconds: float):
        self.pool, self.max_seconds = workers or Workers(limit=4), max_seconds

    async def ask(self, request: dict, **options) -> Any:
        """Tell the assistant what was wrong, so that it can correct the model itself."""
        try:
            return await self.pool.call(request, **options)
        except TimeoutError as exc:
            raise ToolError("The solver exceeded its time limit") from exc
        except (ValueError, Busy, WorkerFailed) as exc:
            raise ToolError(str(exc)) from exc

    async def read(self, model: str) -> dict:
        stripped = model.lstrip()
        form = "json" if stripped.startswith("{") else "text"
        if stripped[:9].lower().startswith(("maximize", "minimize")) and "subject to" in (
            stripped.lower()
        ):
            form = "lp"
        return await self.ask({"op": "convert", "content": model, "from": form}, timeout=60)

    def budget(self, seconds: float) -> float:
        return max(0.1, min(seconds, self.max_seconds))


def _solving(apps: Apps, desk: _Desk):
    @apps.tool(
        resource_uri=VIEW,
        name="solve_optimization",
        title="Solve an optimization model",
        annotations=_READ,
        description="Find the best plan under limits (linear, integer, quadratic and nonlinear models). Returns a verified"
        " solution, the binding constraints and a plain-language explanation. Ask the user for"
        " missing numbers before calling. For solves over a minute use submit_job.",
    )
    async def solve_optimization(
        model: Text,
        ctx: Context,
        time_limit: Annotated[float, Field(gt=0, le=600, description="Seconds")] = 20,
        relative_gap: Annotated[float, Field(ge=0, le=1)] = 0,
        language: Lang = "en",
    ) -> Annotated[CallToolResult, Solution]:
        problem = (await desk.read(model))["model"]
        limit = desk.budget(time_limit)

        async def progress(point):
            text = f"best {number(point['objective'])}, bound {number(point['bound'])}"
            await ctx.report_progress(min(point["t"], limit), limit, text)

        job = {"model": problem, "time_limit": limit, "relative_gap": relative_gap}
        request = {"op": "solve", "job": job, "lang": language}
        r = await desk.ask(request, timeout=limit + 30, on_progress=progress)
        values = {k: v for k, v in r["values"].items() if abs(v) > 1e-9}
        shown = dict(sorted(values.items(), key=lambda kv: -abs(kv[1]))[:500])
        rows = sorted(r["constraints"], key=lambda q: not q["binding"])[:80]
        answer = Solution(
            status=r["status"],
            objective=r["objective"],
            values={k: v for k, v in values.items() if k in shown},
            zero_variables=len(r["values"]) - len(values),
            bound=r["bound"],
            gap=r["gap"],
            plan=words.describe(r["picture"])[:200],
            explanation=r["explanation"],
            constraints=rows,
            shadow_prices={
                k: v for k, v in r["details"].get("shadow_prices", {}).items() if abs(v) > 1e-9
            },
            engine=r["engine"],
            elapsed=r["elapsed"],
            model_name=problem["name"],
            sense=problem["sense"],
        )
        # The card in the chat shows the picture. The assistant has the same facts as numbers.
        picture = drawing.draw(r["picture"], language)
        return CallToolResult(
            content=[TextContent(type="text", text=answer.model_dump_json())],
            structured_content=answer.model_dump(),
            _meta={PICTURE: picture} if picture else None,
        )


def _helping(server: MCPServer, desk: _Desk):
    @server.tool(title="Check a model without solving", annotations=_READ)
    async def check_model(model: Text) -> dict[str, Any]:
        """Parse a model and report its size, class and variables. Use it to catch mistakes and
        to show the user what was understood. Also returns a link that opens it in the Studio."""
        out = await desk.read(model)
        problem = out["model"]
        content = await desk.ask({"op": "export", "model": problem, "to": "text"}, timeout=30)
        return {
            "summary": out["summary"],
            "normalized": content["content"][:20000],
            "studio_link": link(problem) if len(json.dumps(problem)) < 20000 else None,
        }

    @server.tool(title="Suggest which limits to relax", annotations=_READ)
    async def suggest_relaxation(model: Text) -> dict[str, Any]:
        """For an infeasible model, find the smallest change of the constraint limits that makes
        a plan possible. Present the changes as options for the user to approve."""
        problem = (await desk.read(model))["model"]
        return await desk.ask({"op": "relax", "model": problem}, timeout=40)

    @server.tool(title="Suggest different plans of similar value", annotations=_READ)
    async def suggest_alternatives(
        model: Text,
        within: Annotated[
            float, Field(ge=0, le=1, description="Allowed loss, 0.05 is 5%")
        ] = 0.05,
        count: Annotated[int, Field(ge=1, le=10)] = 3,
    ) -> list[dict[str, Any]]:
        """Find clearly different plans that are nearly as good as the best one. Use it when
        the best plan has drawbacks that the model does not know about."""
        problem = (await desk.read(model))["model"]
        job = {"model": problem, "time_limit": desk.budget(20)}
        r = await desk.ask({"op": "solve", "job": job}, timeout=60)
        if not r["values"]:
            raise ToolError(f"There is no plan to vary: {r['status']}")
        r = {k: r[k] for k in Result.model_fields}
        request = {"op": "alternatives", "model": problem, "result": r}
        return await desk.ask(request | {"within": within, "count": count}, timeout=90)

    @server.tool(title="Compare scenarios", annotations=_READ)
    async def compare_scenarios(
        model: Text,
        scenarios: Annotated[
            list[dict[str, Any]],
            Field(
                description="Each item: {'name': 'More wood', 'rhs': {'wood': 120}}. Allowed keys"
                " besides name: rhs, objective, lb, ub, each mapping a name to its new number."
            ),
        ],
        time_limit: Annotated[float, Field(gt=0, le=60, description="Seconds each")] = 10,
    ) -> list[dict[str, Any]]:
        """Answer what-if questions by solving named variations of one model."""
        if not 1 <= len(scenarios) <= 50:
            raise ToolError("Pass between 1 and 50 scenarios")
        problem = (await desk.read(model))["model"]
        limit = desk.budget(time_limit)
        request = {"op": "compare", "model": problem, "scenarios": scenarios, "time_limit": limit}
        return await desk.ask(request, timeout=limit * len(scenarios) + 30)

    @server.tool(title="Convert a model", annotations=_READ)
    async def convert_model(
        content: str,
        source: Literal["text", "json", "lp", "mps", "nl"],
        target: Literal["text", "json", "lp", "mps", "python"],
    ) -> str:
        """Convert between the text format, JSON, LP, MPS and Python code."""
        request = {"op": "convert", "content": content, "from": source, "to": target}
        return (await desk.ask(request, timeout=60))["content"]

    @server.tool(title="Example models", annotations=_READ)
    async def list_examples(language: Lang = "en") -> list[dict[str, str]]:
        """Small working models for common decisions, in the text format."""
        from .text import dump

        return [
            {
                "id": t["id"],
                "title": t["title"],
                "use_for": t["summary"],
                "model": dump(Problem.model_validate(t["model"])),
            }
            for t in catalog(language)
        ]


def _asking(server: MCPServer, desk: _Desk):
    """Questions that come up once there is a plan."""

    async def solved(problem: dict, seconds: float) -> dict:
        job = {"model": problem, "time_limit": seconds}
        r = await desk.ask({"op": "solve", "job": job}, timeout=seconds + 30)
        if not r["values"]:
            raise ToolError(f"There is no plan to ask about: {r['status']}")
        return {k: r[k] for k in Result.model_fields}

    @server.tool(title="Balance two goals", annotations=_READ)
    async def balance_goals(
        model: Text,
        second: Annotated[
            str | None,
            Field(
                description="Name of a further goal of the model (a line 'then min: overtime ="
                " ...'), or of a limit whose use should shrink. Empty: the first further goal."
            ),
        ] = None,
        points: Annotated[int, Field(ge=2, le=25)] = 7,
        time_limit: Annotated[float, Field(gt=0, le=300, description="Seconds in total")] = 20,
    ) -> dict[str, Any]:
        """Show what one goal costs the other: plans from the best first goal to the best second
        goal. `balance` is the index of the bend of the curve, a good suggestion. Let the user
        choose the point."""
        problem = (await desk.read(model))["model"]
        limit = desk.budget(time_limit)
        request = {"op": "tradeoff", "model": problem, "goal": second, "points": points}
        out = await desk.ask(request | {"time_limit": limit}, timeout=limit + 30)
        for q in out["points"]:
            q["values"] = {k: v for k, v in q["values"].items() if abs(v) > 1e-9}
        return out

    @server.tool(title="Plan again with few changes", annotations=_READ)
    async def replan(
        model: Text,
        old: Annotated[dict[str, float], Field(description="Decisions of the plan in use")],
        within: Annotated[
            float, Field(ge=0, le=1, description="Share of the best value to give up")
        ] = 0.02,
        language: Lang = "en",
    ) -> dict[str, Any]:
        """The model has changed, but people already know a plan. Find a plan for the new model
        that keeps as many of the old decisions as possible."""
        problem = (await desk.read(model))["model"]
        decisions = {v["name"] for v in problem["variables"]}
        known = dict.fromkeys(decisions, 0.0) | {k: v for k, v in old.items() if k in decisions}
        request = {"op": "replan", "model": problem, "old": known, "within": within}
        r = await desk.ask(
            request | {"lang": language, "time_limit": desk.budget(20)}, timeout=60
        )
        keys = ("status", "objective", "values", "explanation")
        return {k: r[k] for k in keys} | {k: r["details"].get(k) for k in ("changes", "best")}

    @server.tool(title="Check a plan against wrong numbers", annotations=_READ)
    async def price_of_safety(
        model: Text,
        spread: Annotated[
            float, Field(gt=0, le=1, description="0.1: numbers may be 10% off")
        ] = 0.1,
    ) -> dict[str, Any]:
        """Show how often plans survive if the numbers of the model are a little wrong, and how
        much of the goal more certainty costs. Use it when demands or durations are estimates."""
        problem = (await desk.read(model))["model"]
        request = {"op": "safety", "model": problem, "spread": spread}
        return await desk.ask(request | {"time_limit": desk.budget(20)}, timeout=60)

    @server.tool(title="Explain why something is not in the plan", annotations=_READ)
    async def why_not(
        model: Text,
        decision: Annotated[str, Field(description="Name of the decision")],
        value: Annotated[
            float | None, Field(description="The value the user has in mind")
        ] = None,
        language: Lang = "en",
    ) -> dict[str, Any]:
        """Force one decision to another value and report what it costs, what else changes, or
        which limits make it impossible. Use it for questions such as 'why not Anna on Monday?'"""
        problem = (await desk.read(model))["model"]
        limit = desk.budget(10)
        request = {"op": "why", "model": problem, "result": await solved(problem, limit)}
        request |= {"name": decision, "value": value, "lang": language, "time_limit": limit}
        out = await desk.ask(request, timeout=limit + 30)
        return {k: v for k, v in out.items() if k != "values"}


def _queueing(server: MCPServer, desk: _Desk):
    """Queued jobs write to this computer, so only a personal deployment offers them."""

    @server.tool(
        title="Queue a long solve",
        annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False),
    )
    async def submit_job(
        model: Text,
        name: str = "mcp",
        time_limit: Annotated[float, Field(gt=0, le=604800, description="Seconds")] = 600,
        threads: Annotated[int, Field(ge=1, le=256)] = 4,
    ) -> dict[str, Any]:
        """Queue a solve that may take minutes or hours. Poll it with job_status."""
        problem = Problem.model_validate((await desk.read(model))["model"])
        threads = min(threads, os.cpu_count() or 1)
        ident = jobs.submit_model(problem, name=name, seconds=time_limit, cpus=threads)
        return {"job_id": ident, "state": "PENDING"}

    @server.tool(title="Status of a queued solve", annotations=_READ)
    def job_status(job_id: int) -> dict[str, Any]:
        """State of a queued solve, with its result once it has finished."""
        try:
            job = jobs.show(job_id)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        return {k: job[k] for k in ("id", "name", "state", "elapsed", "reason")} | {
            "result": jobs.result(job_id)
        }

    @server.tool(
        title="Cancel a queued solve",
        annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True),
    )
    def cancel_job(job_id: int) -> dict[str, Any]:
        """Cancel a pending or running job."""
        try:
            return {"cancelled": jobs.cancel([str(job_id)])}
        except ValueError as exc:
            raise ToolError(str(exc)) from exc


def _guiding(server: MCPServer):
    @server.resource("eiyaopt://guide", mime_type="text/markdown", title="Modelling guide")
    def guide() -> str:
        return (_HERE / "assistant.md").read_text(encoding="utf8")

    @server.resource("eiyaopt://schema", mime_type="application/json", title="Model JSON Schema")
    def schema() -> str:
        return json.dumps(Problem.model_json_schema(), ensure_ascii=False)

    @server.prompt(title="Turn a decision into a model")
    def formulate(situation: str) -> str:
        """Guide the assistant from a description to a solved, explained model."""
        return (
            "Help me decide with EiyaOpt.\n\n"
            f"Situation:\n{situation}\n\n"
            "1. List the decisions, the goal and every limit you found. Ask me for any number"
            " that is missing. Do not guess.\n"
            "2. Write the model in the EiyaOpt text format and run check_model.\n"
            "3. Run solve_optimization, then explain the plan and the bottlenecks in my"
            " language.\n"
            "4. Offer one or two useful what-if comparisons."
        )


def create_server(workers: Workers | None = None, max_seconds: float = 86400) -> MCPServer:
    desk, apps = _Desk(workers, max_seconds), Apps()
    apps.add_html_resource(
        VIEW,
        _view(),
        title="EiyaOpt",
        description="Interactive view of an optimization result",
        prefers_border=True,
    )
    _solving(apps, desk)
    server = MCPServer(
        "eiyaopt",
        title="EiyaOpt",
        version=__version__,
        description="Optimization solver with verified answers",
        website_url="https://github.com/Yuma-Ichikawa/EiyaOpt",
        instructions=(_HERE / "assistant.md").read_text(encoding="utf8"),
        extensions=[apps],
        log_level="WARNING",
    )
    _helping(server, desk)
    _asking(server, desk)
    if max_seconds > 60:
        _queueing(server, desk)
    _guiding(server)
    return server


def main():
    """Serve over stdio."""
    create_server().run()
