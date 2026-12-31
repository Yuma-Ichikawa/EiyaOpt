"""From documents to a proven plan.

read -> understand and model -> build on every row -> solve -> review -> compare with today

The assistant only writes a recipe and words. Its recipe runs in an interpreter without access to
anything, the solver decides, and the numbers in its words are checked against the calculation.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .brains import BrainError
from .documents import Dossier, describe
from .recipe import unfounded

GUIDE = Path(__file__).with_name("guide.md")
REPAIRS = 4
_LANGUAGES = {"en": "English", "ja": "Japanese"}


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(description="One rule the plan must keep, as a plain sentence without code")
    sentences: list[int] = Field(description="Numbers of the sentences it comes from")


class Reading(BaseModel):
    """What the task says. Every sentence has to end up somewhere, so nothing is lost silently."""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(description="Name of the task, two to four words")
    understanding: str = Field(
        description="One or two sentences: what is decided and what is best"
    )
    decisions: list[str] = Field(description="What the plan determines, one short line each")
    rules: list[Rule] = Field(description="Every rule, also those that only the tables show")
    goal: list[int] = Field(description="Numbers of the sentences that state the goal")
    today: list[int] = Field(description="Numbers of the sentences that state the present plan")
    background: list[int] = Field(description="Numbers of the sentences that change nothing")
    assumptions: list[str] = Field(description="What you assumed because it was not stated")
    questions: list[str] = Field(
        description="Only what is missing and changes the plan. Usually empty"
    )
    unit: str = Field(description="Unit of the goal, such as yen, USD, hours or km. May be empty")


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    problem: str = Field(description="What the recipe got wrong. Empty if it is right")
    verdict: Literal["right", "wrong"]
    recipe: str = Field(description="The corrected recipe if it is wrong, otherwise empty")
    summary: str = Field(description="At most three short sentences for a busy person")
    actions: list[str] = Field(description="Up to four concrete next steps")
    cautions: list[str] = Field(description="Up to three things to check before relying on it")


@dataclass
class Task:
    goal: str
    dossier: Dossier
    lang: str = "en"
    assume: bool = False  # go on with stated assumptions instead of asking
    answers: list[dict] = field(default_factory=list)  # question and answer
    previous: str = ""  # recipe that the person wants to change
    recipe: str = ""  # a finished recipe for new data: no assistant needed
    title: str = ""
    unit: str = ""
    time_limit: float = 30
    threads: int = 0


class Stopped(Exception):
    pass


class Autopilot:
    """`run` executes an operation of the solver process, `emit` tells what is going on."""

    def __init__(self, brain, run: Callable[..., dict], emit: Callable[[str, dict], None]):
        self.brain, self.run, self.emit = brain, run, emit

    def material(self, task: Task) -> str:
        lines = "\n".join(f"[{i}] {x}" for i, x in enumerate(sentences(task), 1))
        parts = [f"# Task\n{lines or 'Find the best plan for this material.'}"]
        data = describe(task.dossier)
        if data:
            parts.append(f"# Material\n{data}")
        if task.dossier.images:
            parts.append(
                "The pictures belong to the material. Type their numbers as lists of rows."
            )
        for a in task.answers:
            parts.append(
                f"# Answer\nQuestion: {a.get('question', '')}\nAnswer: {a.get('answer', '')}"
            )
        if task.previous:
            parts.append(
                f"# Recipe so far\n```\n{task.previous}\n```\nChange it as the task says."
            )
        if task.assume:
            parts.append("Do not ask questions. Make sensible assumptions and list them.")
        return "\n\n".join(parts)

    def solve(self, task: Task) -> dict:
        began = perf_counter()
        self.emit("read", task.dossier.outline())
        words, missed, recipe = None, [], task.recipe
        if recipe:
            built = self.build(task, recipe)
        else:
            words, missed = self.understand(task)
            if words.questions and not task.assume:
                return {"questions": words.questions, "title": words.title}
            task.title = words.title
            recipe, built = self.write(task, words)
        unit = words.unit if words else task.unit
        result, impact = self.calculate(task, built)
        review = None
        # Small models confuse themselves when they judge their own work.
        if words and self.brain.reviews:
            review = self.check(task, words, built, result, impact)
        if review and review.verdict == "wrong" and review.recipe.strip():
            self.emit("repair", {"reason": review.problem})
            try:
                better = self.build(task, review.recipe)
            except ValueError:
                better = None  # keep the model that worked
            if better:
                recipe, built = clean(review.recipe), better
                result, impact = self.calculate(task, built)
                review = self.check(task, words, built, result, impact, last=True)
        known = f"{self.material(task)}\n{task.previous}"
        return {
            "title": task.title or built["model"]["name"],
            "understanding": words.understanding if words else "",
            "decisions": words.decisions if words else [],
            "rules": [r.text for r in words.rules] if words else [],
            "assumptions": words.assumptions if words else [],
            "missed": missed,
            "unfounded": unfounded(recipe, known, task.dossier.tables) if words else [],
            "unit": unit,
            "recipe": recipe,
            "groups": built["groups"],
            "model": built["model"],
            "size": built["summary"],
            "result": result,
            "impact": impact,
            "summary": review.summary if review else "",
            "actions": review.actions[:4] if review else [],
            "cautions": review.cautions[:3] if review else [],
            "seconds": round(perf_counter() - began, 1),
        }

    # Steps

    def think(self, text, shape, step, **options):
        count = 0

        def tick(piece):
            nonlocal count
            count += len(piece)
            self.emit("writing", {"step": step, "characters": count})

        self.emit("thinking", {"step": step})
        return self.brain.ask(text, shape, step=step, on_text=tick, **options)

    def understand(self, task: Task) -> tuple[Reading, list[str]]:
        """Read the task and account for every sentence of it."""
        request = self.material(task)
        if len(request) > self.brain.limit:
            raise BrainError(
                "The documents are too long for this AI. Remove some or choose a larger model"
            )
        self.brain.start(GUIDE.read_text(encoding="utf8"))
        words = self.think(
            f"{request}\n\nRead the task. Do not write the recipe yet. Every numbered sentence must "
            "appear under rules, goal, today or background. Write in "
            f"{_LANGUAGES[task.lang]}, short and plain.",
            Reading, "read", images=task.dossier.images,
        )  # fmt: skip
        asked = sentences(task)

        def left(w: Reading) -> list[int]:
            seen = {*w.goal, *w.today, *w.background, *(i for r in w.rules for i in r.sentences)}
            return [i for i in range(1, len(asked) + 1) if i not in seen]

        if left(words):
            self.emit("understood", self.outline(words))
            lines = "\n".join(f"[{i}] {asked[i - 1]}" for i in left(words))
            words = self.think(
                f"These sentences are not accounted for:\n{lines}\nAdd the rules they contain and "
                "answer again in full.", Reading, "read",
            )  # fmt: skip
        self.emit("understood", self.outline(words))
        return words, [asked[i - 1] for i in left(words)]

    @staticmethod
    def outline(words: Reading) -> dict:
        keep = {"title", "understanding", "decisions", "assumptions", "questions", "unit"}
        return {**words.model_dump(include=keep), "rules": [r.text for r in words.rules]}

    def write(self, task: Task, words: Reading) -> tuple[str, dict]:
        """Get a recipe that runs and carries every rule."""
        rules = "\n".join(f"Rule {i}: {r.text}" for i, r in enumerate(words.rules, 1))
        recipe = self.think(
            f"Now write the recipe, and nothing else, in one code block. It has to carry\n{rules}\n"
            "Mark each of them with a comment such as `# rule 1`."
            + ("\nRecord the present plan with today(decision, amount)." if words.today else ""),
            None, "model",
        )  # fmt: skip
        error = ""
        for attempt in range(REPAIRS + 1):
            recipe = clean(recipe)
            built = None
            try:
                built = self.build(task, recipe)
                error = lacking(recipe, words)
                if not error or attempt == REPAIRS:
                    return recipe, built
            except ValueError as exc:
                error = str(exc)
            if attempt == REPAIRS:
                break
            self.emit("repair", {"reason": error})
            recipe = self.think(
                f"{error}\nCorrect the cause and write the whole recipe again in one code block.",
                None, "model",
            )  # fmt: skip
        raise BrainError(f"The AI could not write a working model. Last problem: {error}"[:400])

    def build(self, task: Task, recipe: str) -> dict:
        recipe = clean(recipe)
        tables = [
            {"name": t.name, "columns": t.columns, "rows": t.rows, "source": t.source}
            for t in task.dossier.tables
        ]
        built = self.run({"op": "recipe", "code": recipe, "tables": tables, "title": task.title})
        self.emit("built", {"summary": built["summary"]})
        return built

    def calculate(self, task: Task, built: dict) -> tuple[dict, dict | None]:
        self.emit("solving", {})
        job = {"model": built["model"], "time_limit": task.time_limit, "threads": task.threads}
        result = self.run(
            {"op": "solve", "job": job, "lang": task.lang},
            on_progress=lambda x: self.emit("progress", x),
        )
        impact = None
        if result["values"]:
            impact = self.run(
                {
                    "op": "impact",
                    "model": built["model"],
                    "values": result["values"],
                    "today": built["today"],
                }
            )
        elif result["status"] == "infeasible":
            relaxed = self.run({"op": "relax", "model": built["model"]})
            result["changes"] = relaxed["changes"] if relaxed["possible"] else []
        return result, impact

    def check(self, task, words, built, result, impact, last=False) -> Review | None:
        facts = report(built, result, impact, words.unit)
        order = (
            "The model stays as it is now. Set verdict to right."
            if last
            else "Compare the recipe with the task once more. Is a rule missing, reversed or "
            "misread, or is the plan absurd? Only then set verdict to wrong and give the "
            "corrected recipe. A plan that surprises is not wrong."
        )
        try:
            review = self.think(
                f"The solver has finished.\n\n{facts}\n\n{order}\nThen explain the result. Use only "
                "numbers that stand above, and do not calculate new ones. Do not mention "
                f"solvers, recipes or variables. Write in {_LANGUAGES[task.lang]}.",
                Review, "review",
            )  # fmt: skip
        except BrainError:
            return None  # the plan is complete without it
        known = numbers(f"{self.material(task)}\n{facts}")
        honest = lambda text: numbers(text) <= known
        return review.model_copy(update={
            "summary": review.summary if honest(review.summary) else "",
            "actions": [x for x in review.actions if honest(x)],
            "cautions": [x for x in review.cautions if honest(x)],
        })  # fmt: skip


def sentences(task: Task) -> list[str]:
    """The task in numbered pieces, so that each of them can be accounted for."""
    text = "\n".join([task.goal, *(x for _, x in task.dossier.texts if len(x) < 6000)])
    parts = re.split(r"(?<=[。！？])|(?<=[.!?;])\s+|\n+", text)
    return [x.strip() for x in parts if len(x.strip()) > 3][:80]


def clean(recipe: str) -> str:
    """The code without the block around it."""
    found = re.findall(r"```\w*\n(.*?)```", recipe, re.DOTALL)
    return (max(found, key=len) if found else re.sub(r"^\s*```\w*\n", "", recipe)).strip()


def lacking(recipe: str, words: Reading) -> str:
    """What the recipe leaves out, judged by its comments. Empty if nothing."""
    marked = {
        int(x)
        for comment in re.findall(r"#(.*)", recipe) if "rule" in comment.lower()
        for x in re.findall(r"\d+", comment)
    }  # fmt: skip
    missing = [i for i in range(1, len(words.rules) + 1) if i not in marked]
    if missing:
        lines = "\n".join(f"Rule {i}: {words.rules[i - 1].text}" for i in missing)
        return f"The recipe does not carry these rules, or they are not marked:\n{lines}"
    if words.today and "today(" not in recipe:
        return "The present plan is not recorded. Use today(decision, amount)."
    return ""


def numbers(text: str) -> set[float]:
    """Numbers in a text. Small ones are left out: they count things."""
    out = set()
    for x in re.findall(r"\d[\d,]*(?:\.\d+)?", text):
        v = float(x.replace(",", ""))
        if v > 12 or v != int(v):
            out |= {v}
    return out


def _show(x) -> str:
    if x is None:
        return "unknown"
    x = 0.0 if abs(x) < 1e-9 else x
    return f"{x:,.0f}" if abs(x - round(x)) < 1e-6 else f"{x:,.2f}"


def report(built: dict, result: dict, impact: dict | None, unit: str) -> str:
    """The facts for the review, in words."""
    lines = [f"Status: {result['status']}"]
    if result["values"]:
        lines.append(f"Value of the goal: {_show(result['objective'])} {unit}".rstrip())
        shown = [(k, x) for k, x in result["values"].items() if abs(x) > 1e-6 and "#" not in k]
        lines.append(f"Plan ({len(shown)} entries that are not zero):")
        lines += [f"- {k} = {_show(x)}" for k, x in shown[:80]]
        if len(shown) > 80:
            lines.append(f"- and {len(shown) - 80} more")
        tight = [c["name"] for c in result["constraints"] if c["binding"]]
        if tight:
            lines.append("Used up completely: " + ", ".join(tight[:12]))
    else:
        for c in result.get("changes", [])[:8]:
            lines.append(
                f"Possible if {c['constraint']} changes from {_show(c['from'])} to {_show(c['to'])}"
            )
    if impact and impact["kind"]:
        who = "Today's plan" if impact["kind"] == "today" else "A plan made step by step by hand"
        lines.append(f"{who}: {_show(impact['before'])} {unit}".rstrip())
        lines.append(f"Improvement: {_show(impact['gain'])}")
        if impact["percent"] is not None and math.isfinite(impact["percent"]):
            lines.append(
                f"Improvement in percent: {impact['percent']:.1f} or {impact['percent']:.0f}"
            )
    return "\n".join(lines)
