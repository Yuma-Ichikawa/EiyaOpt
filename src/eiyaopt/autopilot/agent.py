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

from .brains import BrainError, Endless
from .documents import Dossier, describe
from .recipe import idle, unfounded

GUIDE = Path(__file__).with_name("guide.md")
REPAIRS = 3
_LANGUAGES = {"en": "English", "ja": "Japanese"}


class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sentence: int = Field(description="Number of the sentence")
    kind: Literal["rule", "goal", "today", "background"] = Field(
        description="rule: the new plan must keep it. goal: what should be low or high. today: "
        "it tells or names the plan in use now. background: anything else"
    )
    meaning: str = Field(
        description="For a rule: what exactly must hold, in plain words without code. Otherwise empty"
    )


class Reading(BaseModel):
    """The task, sentence by sentence and in order, so that nothing is lost silently."""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(description="Heading for the plan, two to four words, such as: Shift plan")
    understanding: str = Field(
        description="One sentence about the plan itself, such as: Who works on which day, at the "
        "lowest wages"
    )
    lines: list[Line] = Field(
        description="Every numbered sentence in order. Two entries if it contains two rules"
    )
    table_rules: list[str] = Field(
        description="Rules that stand in the tables and in no sentence. Never repeat one. No formulas"
    )
    assumptions: list[str] = Field(
        description="At most three things you assumed that would change the plan if wrong"
    )
    questions: list[str] = Field(
        description="Only what is missing and changes the plan. Usually empty"
    )
    unit: str = Field(description="Unit of the goal, such as yen, USD, hours or km, or empty")

    @property
    def stated(self) -> list[str]:
        """Rules that the person wrote down. The recipe has to carry each of them."""
        found = [x.meaning.strip() for x in self.lines if x.kind == "rule"]
        return list(dict.fromkeys(x for x in found if x))

    @property
    def rules(self) -> list[str]:
        found = self.stated + [
            x for x in self.table_rules if not re.search(r"\n|\w\(|\w\[", x)
        ]  # no code
        return list(dict.fromkeys(x.strip() for x in found if x.strip()))

    @property
    def today(self) -> bool:
        return any(x.kind == "today" for x in self.lines)


class Addition(BaseModel):
    """What a first reading left out."""

    model_config = ConfigDict(extra="forbid")
    lines: list[Line]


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


@dataclass
class Draft:
    """One attempt at the model, with its solution and what still looks odd about it."""

    recipe: str
    built: dict
    result: dict
    impact: dict | None
    doubt: Doubt | None = None


@dataclass
class Doubt:
    kind: Literal["idle", "today", "impossible"]
    names: list[str]
    advice: str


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


_KNOWN_UNITS = frozenset(
    [
        "yen",
        "usd",
        "eur",
        "gbp",
        "jpy",
        "dollars",
        "euros",
        "pounds",
        "points",
        "hours",
        "minutes",
        "days",
        "weeks",
        "km",
        "m",
        "kg",
        "g",
        "tonnes",
        "t",
        "litres",
        "l",
        "pieces",
        "people",
        "%",
        "$",
        "€",
        "£",
        "¥",
        "円",
        "万円",
        "時間",
        "分",
        "日",
        "人",
        "個",
        "点",
        "件",
        "箱",
        "本",
    ]
)


def tidy(words: Reading, task: Task, request: str):
    """Small models fill in the form where they should leave it empty, or repeat the question."""
    unit = words.unit.strip(" .-").lower()
    if unit not in _KNOWN_UNITS and (not unit or unit not in request.lower()):
        words.unit = ""
    title = words.title.strip(" .")
    if title.lower() in {"", "rules", "rule", "task", "reading", "title", "plan", "goal"}:
        first = (sentences(task) or [""])[0].strip(" .。")
        words.title = first if len(first) <= 40 else ""
    if re.search(r"\b(sentences?|numbered|read the task|rules? in plain|recipe)\b",
                 words.understanding, re.IGNORECASE):  # fmt: skip
        words.understanding = ""


def sentences(task: Task) -> list[str]:
    """The task in numbered pieces, so that each of them can be accounted for."""
    text = "\n".join([task.goal, *(x for _, x in task.dossier.texts if len(x) < 6000)])
    parts = re.split(r"(?<=[。！？])|(?<=[.!?;])\s+|\n+", text)
    return [x.strip() for x in parts if len(x.strip()) > 3][:80]


_NOW = re.compile(
    r"\b(now|today|currently|current|present)\b|今の|いまの|現在|現状", re.IGNORECASE
)
_PLAN = re.compile(r"\b(plan|schedule|roster|rota|assignment)|計画|シフト|勤務|予定|割り?当て|配置",
                   re.IGNORECASE)  # fmt: skip
_KEEP = re.compile(
    r"\b(must|keep|stay|only|not|never|cannot|same)\b|守|維持|まま|ない|必ず|変え", re.IGNORECASE
)


def present(sentence: str) -> bool:
    """Whether a sentence only describes the plan in use now."""
    return bool(_NOW.search(sentence) and _PLAN.search(sentence) and not _KEEP.search(sentence))


_WORDS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
]


def amounts(text: str) -> set[float]:
    """Numbers in digits or as English words."""
    text = re.sub(r"\b(" + "|".join(_WORDS) + r")\b", lambda m: str(_WORDS.index(m[0].lower())),
                  text, flags=re.IGNORECASE)  # fmt: skip
    return {float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


_UNITS = {
    "hours": r"時間|hours?|hrs?|h", "minutes": r"分|minutes?|mins?", "days": r"日間|日|days?",
    "weeks": r"週間|週|weeks?", "kg": r"kg|キログラム|キロ", "g": r"g|グラム|grams?",
    "tonnes": r"トン|tonnes?|tons?|t", "percent": r"%|％|パーセント|percent",
    "ten thousand yen": r"万円", "yen": r"円|yen",
}  # fmt: skip
_MEASURE = re.compile(
    r"(\d[\d,]*(?:\.\d+)?)\s*(?:"
    + "|".join(f"(?P<u{i}>{u})" for i, u in enumerate(_UNITS.values()))
    + r")(?![A-Za-z])",
    re.IGNORECASE,
)


def measures(text: str) -> dict[float, set[str]]:
    """Units that stand behind the numbers of a text."""
    names, out = list(_UNITS), {}
    for m in _MEASURE.finditer(text):
        unit = next(names[int(k[1:])] for k, v in m.groupdict().items() if v)
        out.setdefault(float(m[1].replace(",", "")), set()).add(unit)
    return out


def changed_unit(sentence: str, rules: str) -> str:
    """A number whose unit is another one in the rules: 20 hours became 20 minutes."""
    said = measures(rules)
    for x, units in measures(sentence).items():
        if x in said and not units & said[x]:
            return (
                f"it says {x:g} {' or '.join(units)}, your rule says {x:g} {' or '.join(said[x])}"
            )
    return ""


def open_points(asked: list[str], words: Reading) -> dict[int, str]:
    """Sentences that were skipped, and numbers in them that no rule mentions."""
    said = amounts(" ".join([*words.rules, words.understanding, *words.assumptions]))
    gaps = {}
    for i, sentence in enumerate(asked, 1):
        kinds = {x.kind for x in words.lines if x.sentence == i}
        lost = amounts(sentence) - said - {0.0, 1.0}
        own = " ".join(x.meaning for x in words.lines if x.sentence == i)
        if not kinds:
            gaps[i] = "not mentioned"
        elif other := changed_unit(sentence, own):
            gaps[i] = other
        elif lost and kinds & {"rule", "goal"}:
            gaps[i] = "no rule mentions " + " and ".join(f"{x:g}" for x in sorted(lost))
    return gaps


def clean(recipe: str) -> str:
    """The code without the block around it."""
    found = re.findall(r"```\w*\n(.*?)```", recipe, re.DOTALL)
    return (max(found, key=len) if found else re.sub(r"^\s*```\w*\n", "", recipe)).strip()


def unmarked(recipe: str, words: Reading) -> list[int]:
    """Numbers of the rules without a comment in the recipe."""
    marked = {
        int(x)
        for comment in re.findall(r"#(.*)", recipe) if re.search(r"rule|ルール|条件|規則|制約", comment, re.IGNORECASE)
        for x in re.findall(r"\d+", comment)
    }  # fmt: skip
    return [i for i in range(1, len(words.stated) + 1) if i not in marked]


def lacking(recipe: str, words: Reading) -> str:
    """What the recipe leaves out, judged by its comments. Empty if nothing."""
    if missing := unmarked(recipe, words):
        lines = "\n".join(f"Rule {i}: {words.rules[i - 1]}" for i in missing)
        return f"The recipe does not carry these rules, or they are not marked:\n{lines}"
    if words.today and "today(" not in recipe:
        return "The present plan is not recorded. Use today(decision, amount)."
    return ""


def hollow(built: dict) -> str:
    """Limits without effect are usually rules written the wrong way."""
    if not built["hollow"]:
        return ""
    names = ", ".join(built["hollow"][:4])
    return (
        f"These limits can never be violated, so they have no effect: {names}. Correct them, or "
        "remove them if the rule already follows from something else and keep only its comment."
    )


def same(a: dict, b: dict) -> bool:
    """Whether two drafts lead to the same answer."""
    x, y = a["objective"], b["objective"]
    if x is None or y is None:
        return a["status"] == b["status"]
    return abs(abs(x) - abs(y)) <= 1e-6 * max(1.0, abs(x))


def suspicious(built: dict, result: dict, impact: dict | None) -> Doubt | None:
    """Signs of a wrong model: nothing moves, or a family of decisions stays at zero."""
    values = result["values"]
    if result["status"] == "infeasible":
        changes = "; ".join(
            f"{c['constraint']} from {_show(c['from'])} to {_show(c['to'])}"
            for c in result.get("changes", [])[:4]
        )
        return Doubt("impossible", [], (
            "No plan keeps all of these limits" + (f". It would take changes such as {changes}. "
            if changes else ". ") + "Check the units, such as percent of a total, and the "
            "direction of <= and >=. Correct the recipe if it does not say what the rules say."
        ))  # fmt: skip
    if not values:
        return None
    if impact and impact["kind"] == "today" and not impact["broken"] and not impact["changed"]:
        return Doubt("today", [], (
            "The best plan is exactly the present plan. The present plan must not be a rule: "
            "record it with today(decision, amount) only, without a limit."
        ))  # fmt: skip
    idle = [
        g["name"] for g in built["groups"]
        if len(g["names"]) > 1 and all(abs(values[n]) < 1e-9 for n in g["names"])
    ]  # fmt: skip
    if not idle or len(idle) == len(built["groups"]):
        return None
    return Doubt("idle", idle, (
        f"In the best plan, every decision of “{' and '.join(idle)}” is 0 while others are not. "
        f"If “{idle[0]}” means that something is opened or used, create it with "
        f"used(\"{idle[0]}\", key, total(the amounts of that key)) instead of choice(...), and delete "
        "the when(...) or limit(...) that linked the two."
    ))  # fmt: skip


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
