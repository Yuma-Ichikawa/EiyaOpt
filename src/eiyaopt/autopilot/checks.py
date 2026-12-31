"""Mechanical checks of what an assistant understood and wrote. None of them trusts it."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from .facts import _show
from .forms import Reading
from .material import Dossier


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
class Doubt:
    kind: Literal["idle", "today", "impossible"]
    names: list[str]
    advice: str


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
