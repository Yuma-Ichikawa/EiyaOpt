"""Excel workbooks. The sheets match the tables of the Studio, so either side can edit them."""

from __future__ import annotations

import io

from .schema import Constraint, Problem, Result, Variable
from .text import number

_HEADS = {
    "ja": {
        "model": "モデル", "variables": "決めること", "constraints": "守ること", "result": "結果",
        "name": "名前", "kind": "種類", "lower": "下限", "upper": "上限", "effect": "1 あたりの効果",
        "relation": "関係", "limit": "限度", "value": "値", "used": "使用量", "room": "余裕",
        "goal": "目標", "max": "最大", "min": "最小", "constant": "Constant", "status": "状態",
        "continuous": "小数", "integer": "整数", "binary": "する/しない",
    },
    "en": {
        "model": "Model", "variables": "Decisions", "constraints": "Limits", "result": "Result",
        "name": "Name", "kind": "Type", "lower": "Minimum", "upper": "Maximum",
        "effect": "Effect per unit", "relation": "Relation", "limit": "Limit", "value": "Value",
        "used": "Used", "room": "Room left", "goal": "Goal", "max": "Maximize", "min": "Minimize",
        "constant": "Constant", "status": "Status", "continuous": "Any amount",
        "integer": "Whole number", "binary": "Yes/no",
    },
}  # fmt: skip
_LOOKUP = {}
for _table in _HEADS.values():
    for _key, _word in _table.items():
        _LOOKUP[_word.lower()] = _key
_OPS = {"<=": "<=", "≤": "<=", "≦": "<=", ">=": ">=", "≥": ">=", "≧": ">=", "=": "==", "==": "=="}
_MAX_CELLS = 2_000_000


def write(p: Problem, r: Result | None = None, lang: str = "en") -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    if p.quadratic or p.definitions:
        raise ValueError("Models with products or functions cannot be written to Excel")
    if p.goals:
        raise ValueError("The Excel layout holds a single goal. Choose text, JSON or Python")
    if len(p.variables) > 16_000 or len(p.variables) * len(p.constraints) > _MAX_CELLS:
        raise ValueError("This model is too large for Excel. Choose the LP format")
    w = _HEADS["ja" if lang == "ja" else "en"]
    book = Workbook()
    head = Font(bold=True), PatternFill("solid", fgColor="ECECFE")

    def sheet(title, titles, rows, first=False):
        s = book.active if first else book.create_sheet()
        s.title = title
        s.append(titles)
        for row in rows:
            s.append(row)
        for row in s.iter_rows():
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"  # a name such as =A1 is text and never a formula
        for cell in s[1]:
            cell.font, cell.fill = head
            cell.alignment = Alignment(vertical="center")
        s.freeze_panes = "B2"
        for i, label in enumerate(titles, 1):
            longest = max([len(str(label)), *(len(str(row[i - 1] or "")) for row in rows[:200])])
            s.column_dimensions[get_column_letter(i)].width = min(40, max(10, 1.8 * longest + 2))
        return s

    info = [(w["name"], p.name), (w["goal"], w[p.sense]), (w["constant"], p.offset)]
    sheet(w["model"], ["EiyaOpt", ""], info, first=True)
    s = sheet(
        w["variables"],
        [w["name"], w["kind"], w["lower"], w["upper"], w["effect"]],
        [(v.name, w[v.kind], v.lb, v.ub, p.objective.get(v.name, 0)) for v in p.variables],
    )
    choice = DataValidation(
        type="list",
        formula1='"' + ",".join(w[k] for k in ("continuous", "integer", "binary")) + '"',
    )
    s.add_data_validation(choice)
    choice.add(f"B2:B{len(p.variables) + 200}")
    names = [v.name for v in p.variables]
    s = sheet(
        w["constraints"],
        [w["name"], w["relation"], w["limit"], *names],
        [
            (c.name, {"==": "="}.get(c.op, c.op).replace("<=", "≤").replace(">=", "≥"), c.rhs,
             *(c.terms.get(k) for k in names))
            for c in p.constraints
        ],
    )  # fmt: skip
    choice = DataValidation(type="list", formula1='"≤,≥,="')
    s.add_data_validation(choice)
    choice.add(f"B2:B{len(p.constraints) + 200}")
    if r is not None:
        from .insights import explain, rows

        table = [(w["status"], r.status, None, None)]
        table.append((w["goal"], r.objective, None, None))
        table += [(None, q["text"], None, None) for q in explain(p, r, lang)["points"]]
        table.append((None, None, None, None))
        table += [(k, x, None, None) for k, x in r.values.items()]
        if r.values:
            table.append((None, None, None, None))
            table.append((w["constraints"], w["used"], w["limit"], w["room"]))
            table += [(q["name"], q["activity"], q["rhs"], q["slack"]) for q in rows(p, r.values)]
        sheet(w["result"], [w["name"], w["value"], "", ""], table)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def read(data: bytes, name: str | None = None) -> Problem:
    """Read a workbook in the layout that write() produces, in either language."""
    from openpyxl import load_workbook

    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise ValueError("This is not a readable Excel file (.xlsx)") from exc
    sheets = {_LOOKUP.get(s.title.strip().lower()): s for s in book.worksheets}
    if "variables" not in sheets or "constraints" not in sheets:
        raise ValueError(
            "The workbook needs the sheets “Decisions” and “Limits”. Export a model to see an example"
        )

    def table(s):
        out = []
        for i, row in enumerate(s.iter_rows(values_only=True)):
            if i > 200_000:
                raise ValueError("The table is too large")
            if any(x not in (None, "") for x in row):
                out.append((i + 1, list(row)))
        return out

    def text(x):
        return (number(x) if isinstance(x, float) else str(x)).strip()

    def value(x, where, empty=0.0):
        if x in (None, ""):
            return empty
        if isinstance(x, bool) or not isinstance(x, (int, float)):
            try:
                return float(str(x).replace(",", ""))
            except ValueError:
                raise ValueError(f"{where}: “{x}” is not a number") from None
        return float(x)

    meta = {}
    if "model" in sheets:
        for _, row in table(sheets["model"]):
            meta[_LOOKUP.get(str(row[0]).strip().lower())] = row[1] if len(row) > 1 else None
    sense = _LOOKUP.get(str(meta.get("goal") or "").strip().lower(), "max")
    (_, titles), *body = table(sheets["variables"]) or [(1, [])]
    at = {_LOOKUP.get(str(t).strip().lower()): i for i, t in enumerate(titles) if t}
    if "name" not in at:
        raise ValueError("The first row of “Decisions” needs a “Name” column")
    variables, objective = [], {}
    for line, row in body:

        def cell(key, row=row):
            return row[at[key]] if key in at and at[key] < len(row) else None

        if cell("name") in (None, ""):
            raise ValueError(f"Decisions, row {line}: the name is missing")
        label = text(cell("name"))
        kind = _LOOKUP.get(str(cell("kind") or "").strip().lower(), "continuous")
        where = f"Decisions, {label}"
        lower = None if cell("lower") in (None, "") else value(cell("lower"), where)
        upper = None if cell("upper") in (None, "") else value(cell("upper"), where)
        if "lower" not in at or kind == "binary" and lower is None:
            lower = 0.0
        variables.append(Variable(name=label, kind=kind, lb=lower, ub=upper))
        objective[label] = value(cell("effect"), where)
    (_, titles), *body = table(sheets["constraints"]) or [(1, [])]
    columns = [None if t in (None, "") else text(t) for t in titles[3:]]
    constraints = []
    for line, row in body:
        row += [None] * (len(titles) - len(row))
        where = f"Limits, row {line}"
        if row[0] in (None, ""):
            raise ValueError(f"{where}: the name is missing")
        op = _OPS.get(str(row[1] or "").strip())
        if op is None:
            raise ValueError(f"{where}: the relation must be ≤, ≥ or =")
        terms = {
            k: value(x, where) for k, x in zip(columns, row[3:]) if k and x not in (None, "")
        }
        constraints.append(
            Constraint(
                name=text(row[0]), op=op, rhs=value(row[2], where),
                terms={k: c for k, c in terms.items() if c},
            )
        )  # fmt: skip
    return Problem(
        name=name or (text(meta["name"]) if meta.get("name") else "Excel"),
        sense=sense,
        variables=variables,
        objective={k: c for k, c in objective.items() if c},
        constraints=constraints,
        offset=value(meta.get("constant"), "Constant"),
    )
