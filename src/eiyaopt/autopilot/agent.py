"""From documents to a proven plan.

read -> understand and model -> build on every row -> solve -> review -> compare with today

The assistant only writes a recipe and words. Its recipe runs in an interpreter without access to
anything, the solver decides, and the numbers in its words are checked against the calculation.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from .brains import BrainError, Endless
from .checks import (
    Doubt,
    Task,
    amounts,
    clean,
    hollow,
    lacking,
    open_points,
    present,
    same,
    sentences,
    suspicious,
    tidy,
    unmarked,
)
from .facts import numbers, report
from .forms import Addition, Reading, Review
from .material import describe
from .recipe import idle, unfounded

GUIDE = Path(__file__).with_name("guide.md")


REPAIRS = 3


_LANGUAGES = {"en": "English", "ja": "Japanese"}


@dataclass
class Draft:
    """One attempt at the model, with its solution and what still looks odd about it."""

    recipe: str
    built: dict
    result: dict
    impact: dict | None
    doubt: Doubt | None = None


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
        words, missed, recipe, agreed, doubt = None, [], task.recipe, None, None
        if recipe:
            built = self.build(task, recipe)
        else:
            words, missed = self.understand(task)
            if words.questions and not task.assume:
                return {"questions": words.questions, "title": words.title}
            task.title = words.title
            agreed, draft = self.agree(task, words)
            recipe, built, doubt = draft.recipe, draft.built, draft.doubt
            result, impact = draft.result, draft.impact
        if task.recipe:
            result, impact = self.calculate(task, built)
        unit = words.unit if words else task.unit
        if words:
            # A number that went straight into the recipe was not missed.
            there = amounts(recipe) | {0.0, 1.0}
            missed = [x for x in missed if not amounts(x) or amounts(x) - there]
            missed += [words.rules[i - 1] for i in unmarked(recipe, words)]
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
        return {
            "title": task.title or built["model"]["name"],
            "understanding": words.understanding if words else "",
            "rules": words.rules if words else [],
            "assumptions": words.assumptions if words else [],
            "missed": missed,
            "agreed": agreed,
            "doubt": {"kind": doubt.kind, "names": doubt.names} if doubt else None,
            "unfounded": self.foreign(task, recipe) if words else [],
            "unused": idle(recipe, task.dossier.tables)[1] if words else [],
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
        try:
            return self.brain.ask(text, shape, step=step, on_text=tick, **options)
        except Endless:
            count = 0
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
            f"{request}\n\nRead the task. Do not write the recipe yet. Go through the numbered "
            f"sentences one by one. Write in {_LANGUAGES[task.lang]}, short and plain.",
            Reading, "read", images=task.dossier.images,
        )  # fmt: skip
        asked = sentences(task)

        gaps = open_points(asked, words)
        if gaps:
            self.emit("understood", self.outline(words))
            lines = "\n".join(f"[{i}] {asked[i - 1]} ({why})" for i, why in gaps.items())
            more = self.think(
                f"Something is still missing:\n{lines}\nGive only the missing entries.",
                Addition, "read", again=True,
            )  # fmt: skip
            wrong = {i for i, why in gaps.items() if why.startswith("it says")}
            fixed = {x.sentence for x in more.lines} & wrong
            words.lines = [x for x in words.lines if x.sentence not in fixed] + more.lines
        for x in words.lines:
            # Small models like to turn the plan in use now into a rule for the new one.
            if (
                x.kind == "rule"
                and 0 < x.sentence <= len(asked)
                and present(asked[x.sentence - 1])
            ):
                x.kind = "today"
        tidy(words, task, request)
        self.emit("understood", self.outline(words))
        self.start = len(self.brain.messages)
        return words, [asked[i - 1] for i in open_points(asked, words)]

    @staticmethod
    def outline(words: Reading) -> dict:
        keep = {"title", "understanding", "assumptions", "questions", "unit"}
        return {**words.model_dump(include=keep), "rules": words.rules}

    def write(self, task: Task, words: Reading) -> tuple[str, dict]:
        """Get a recipe that runs and carries every rule."""
        rules = "\n".join(f"Rule {i}: {x}" for i, x in enumerate(words.rules, 1))
        recipe = self.think(
            f"Now write the recipe, and nothing else, in one code block. It has to carry\n{rules}\n"
            "Mark each of them with a comment such as `# rule 1`. Write no other comments."
            + ("\nRecord the present plan with today(decision, amount). It is not a rule." if words.today else ""),
            None, "model",
        )  # fmt: skip
        error: str | bool = ""
        for attempt in range(REPAIRS + 1):
            recipe = clean(recipe)
            built = None
            try:
                built = self.build(task, recipe)
                # Two chances. What is open after that is shown to the person.
                error = attempt < 2 and (
                    lacking(recipe, words) or self.stray(task, recipe, attempt) or hollow(built)
                )
                if not error:
                    return recipe, built
            except ValueError as exc:
                error = str(exc)
            if attempt == REPAIRS:
                break
            self.emit("repair", {"reason": error})
            recipe = self.think(
                f"{error}\nCorrect the cause and write the whole recipe again in one code block.",
                None, "model", again=True,
            )  # fmt: skip
        raise BrainError(f"The AI could not write a working model. Last problem: {error}"[:400])

    def agree(self, task: Task, words: Reading) -> tuple[bool | None, Draft]:
        """Write the model, for small AIs until two drafts agree. Mistakes rarely lead to the
        same value, so drafts that agree are far more likely to be right."""
        drafts: list[Draft] = []
        problem = None
        for number in range(1, 4):
            if number > 1:
                self.emit("draft", {"number": number})
                # A conversation full of mistakes rarely recovers. Start from the rules.
                del self.brain.messages[self.start :]
            try:
                fresh = self.compose(task, words)
            except BrainError as exc:
                problem = exc
                continue
            if not self.brain.drafts:
                return None, fresh
            for old in drafts:
                if not fresh.doubt and not old.doubt and same(old.result, fresh.result):
                    # Prefer the one that knows today's plan.
                    return True, max(old, fresh, key=lambda d: len(d.built["today"]))
            drafts.append(fresh)
        if not drafts:
            raise problem or BrainError("The AI could not write a working model")
        return False, min(drafts, key=lambda d: d.doubt is not None)

    def compose(self, task: Task, words: Reading) -> Draft:
        """Write, solve, and let the assistant look again if the plan looks odd."""
        recipe, built = self.write(task, words)
        draft = Draft(recipe, built, *self.calculate(task, built))
        draft.doubt = suspicious(built, draft.result, draft.impact)
        if not draft.doubt:
            return draft
        self.emit("repair", {"reason": draft.doubt.advice})
        impossible = draft.doubt.kind == "impossible"
        advice = draft.doubt.advice
        if impossible:
            draft.doubt = None  # rules can really contradict each other
        fresh = clean(self.think(
            f"{advice}\nWrite the whole recipe again in one code block. If the plan is "
            "right as it is, repeat the recipe.", None, "model", again=True,
        ))  # fmt: skip
        try:
            built = self.build(task, fresh)
        except ValueError:
            return draft
        better = Draft(fresh, built, *self.calculate(task, built))
        better.doubt = suspicious(built, better.result, better.impact)
        return draft if better.doubt or lacking(fresh, words) else better

    def foreign(self, task: Task, recipe: str) -> list[str]:
        """Numbers of the recipe that the material does not contain."""
        return unfounded(recipe, f"{self.material(task)}\n{task.previous}", task.dossier.tables)

    def stray(self, task: Task, recipe: str, attempt: int) -> str:
        """Invented numbers and forgotten tables."""
        if found := self.foreign(task, recipe):
            return (
                f"These numbers appear nowhere in the material: {', '.join(found[:12])}. Read "
                "numbers from the tables with row[...], and do not make any up."
            )
        if not attempt and re.search(r"<=\s*1\s*-\s*total\(", recipe):
            return (
                "`x <= 1 - total(...)` allows at most one of the others even without x. Write "
                "`when(x, total(...) <= 0)` if they are only ruled out by x."
            )
        unused, columns = idle(recipe, task.dossier.tables)
        numeric = [c for c in columns if self.counts(task, c)]
        if numeric and not attempt:  # once, since some columns really do not matter
            return (
                f"The recipe never reads these columns of numbers: {', '.join(numeric[:8])}. If a "
                "cost, an amount or a limit is missing, add it. Otherwise repeat the recipe."
            )
        if unused:
            return (
                f"The recipe does not use the table {' and '.join(unused)}. Add the rule that needs "
                "it. If it shows the present plan, record it with today(decision, amount)."
            )
        return ""

    @staticmethod
    def counts(task: Task, column: str) -> bool:
        """Whether a column, given as "table: column", holds numbers."""
        name, _, title = column.partition(": ")
        table = next(t for t in task.dossier.tables if t.name == name)
        cells = [r[table.columns.index(title)] for r in table.rows]
        numbers = [isinstance(x, (int, float)) for x in cells if x is not None]
        return bool(numbers) and all(numbers)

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
