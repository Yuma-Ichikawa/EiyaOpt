"""Read what people already have: spreadsheets, tables, text, Word and PDF files.

Tables stay tables. An assistant sees their columns and a few rows, and the model is built from
every row by program, so no number is ever copied by a language model.
"""

from __future__ import annotations

import csv
import io
import keyword
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import PurePath
from xml.etree import ElementTree

MAX_BYTES = 40_000_000
MAX_CELLS = 2_000_000
IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
SUPPORTED = (
    *(".csv", ".tsv", ".xlsx", ".xlsm", ".txt", ".md", ".docx", ".pdf", ".json"),
    *IMAGES,
)
_NUMBER = re.compile(
    r"^[(\-−+]?\s*[¥$€£₩]?\s*[\-−]?(\d{1,3}(,\d{3})+|\d+)?(\.\d+)?(e[+-]?\d+)?\s*(%|円|yen)?\)?$",
    re.IGNORECASE,
)
# Names with a meaning in recipes. A table called today.csv becomes today_table.
RESERVED = frozenset(
    [
        "number",
        "integer",
        "choice",
        "used",
        "total",
        "sum",
        "limit",
        "when",
        "largest",
        "smallest",
        "absolute",
        "maximize",
        "minimize",
        "today",
        "columns",
        "len",
        "abs",
        "round",
        "int",
        "float",
        "str",
        "bool",
        "min",
        "max",
        "range",
        "list",
        "set",
        "dict",
        "tuple",
        "sorted",
        "reversed",
        "enumerate",
        "zip",
        "any",
        "all",
        "ceil",
        "floor",
        "sqrt",
        "product",
        "next",
        "inf",
        "pi",
        "math",
        "tables",
        "row",
    ]
)
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@dataclass
class Table:
    name: str
    columns: list[str]
    rows: list[list]
    source: str = ""

    def records(self) -> list[Row]:
        return [
            Row(zip(self.columns, r, strict=True), table=self.name, number=i)
            for i, r in enumerate(self.rows, 1)
        ]

    def outline(self) -> dict:
        numbers = [
            c for j, c in enumerate(self.columns)
            if any(isinstance(r[j], (int, float)) for r in self.rows)
        ]  # fmt: skip
        return {
            "name": self.name, "rows": len(self.rows), "columns": self.columns, "numbers": numbers,
        }  # fmt: skip


class Row(dict):
    """One line of a table. Mistakes are explained in terms of the table."""

    def __init__(self, items, table: str, number: int):
        super().__init__(items)
        self.table, self.number = table, number

    def __missing__(self, key):
        names = ", ".join(map(str, self))
        raise KeyError(f"The table {self.table} has no column {key!r}. Its columns: {names}")


@dataclass
class Dossier:
    """Everything a person handed over."""

    tables: list[Table] = field(default_factory=list)
    texts: list[tuple[str, str]] = field(default_factory=list)
    images: list[tuple[str, str, bytes]] = field(default_factory=list)

    def outline(self) -> dict:
        return {
            "tables": [t.outline() for t in self.tables],
            "texts": [{"name": n, "characters": len(x)} for n, x in self.texts],
            "images": [n for n, _, _ in self.images],
        }


def value(cell):
    """Numbers as people write them, dates as ISO text, nothing as None."""
    if cell is None or isinstance(cell, (bool, int, float)):
        return cell
    if isinstance(cell, datetime):
        return (
            cell.date().isoformat() if cell.time() == time() else cell.isoformat(" ", "minutes")
        )
    if isinstance(cell, (date, time)):
        return cell.isoformat()
    text = str(cell).strip()
    if not text or text in {"-", "—", "N/A", "n/a"}:
        return None
    if any(c.isdigit() for c in text) and _NUMBER.match(text):
        digits = re.sub(r"[^\d.e+\-]", "", text.replace("−", "-").replace("yen", "").lower())
        x = float(digits)
        if text.startswith("("):
            x = -abs(x)
        if text.endswith("%"):
            x /= 100
        # 007 and 0123 are codes, not numbers.
        if re.match(r"^0\d", text):
            return text
        return int(x) if x.is_integer() and "." not in text and abs(x) < 2**53 else x
    return text


def tabulate(name: str, grid: list[list], source: str) -> list[Table]:
    """Find the header and drop empty lines. Blank rows separate tables on one sheet."""
    blocks, block = [], []
    for row in grid:
        row = [value(c) for c in row]
        if any(c is not None for c in row):
            block.append(row)
        elif block:
            blocks.append(block)
            block = []
    if block:
        blocks.append(block)
    tables, notes = [], []
    for block in blocks:
        width = max(len(r) for r in block)
        block = [r + [None] * (width - len(r)) for r in block]
        used = [j for j in range(width) if any(r[j] is not None for r in block)]
        # Titles and remarks fill one cell, a header fills most of them.
        start = next(
            (
                i
                for i, r in enumerate(block)
                if sum(r[j] is not None for j in used) * 2 > len(used)
            ),
            0,
        )
        notes += [str(c) for r in block[:start] for c in r if c is not None]
        head, body = block[start], block[start + 1 :]
        if not body or len(used) < 2:
            notes += [" ".join(str(c) for c in r if c is not None) for r in block[start:]]
            continue
        columns = []
        for k, j in enumerate(used, 1):
            title = " ".join(str(head[j]).split()) if head[j] is not None else f"column {k}"
            while title in columns:
                title += " 2"
            columns.append(title)
        label = name if len(blocks) == 1 or not tables else f"{name}_{len(tables) + 1}"
        tables.append(Table(label, columns, [[r[j] for j in used] for r in body], source))
    if notes:
        tables.append(Table("", [], [[n] for n in notes], source))
    return tables


def _identifier(name: str, taken: set[str]) -> str:
    name = re.sub(r"\W+", "_", name.strip()).strip("_").lower() or "table"
    if name[0].isdigit():
        name = "t_" + name
    if name in RESERVED or keyword.iskeyword(name):
        name += "_table"
    base, k = name, 2
    while name in taken:
        name, k = f"{base}_{k}", k + 1
    taken.add(name)
    return name


def _text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp932", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("The text encoding is unknown")


def _csv(data: bytes, tab: bool) -> list[list]:
    text = _text(data)
    if tab:
        separator = "\t"
    else:
        first = text[:5000]
        separator = max(",;\t", key=first.count)
    return list(csv.reader(io.StringIO(text), delimiter=separator))


def _sheets(data: bytes) -> list[tuple[str, list[list]]]:
    from openpyxl import load_workbook

    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise ValueError("The Excel file could not be read") from exc
    out, cells = [], 0
    for sheet in book.worksheets:
        grid = []
        for row in sheet.iter_rows(values_only=True):
            cells += len(row)
            if cells > MAX_CELLS:
                raise ValueError("The workbook has more than two million cells")
            grid.append(list(row))
        out.append((sheet.title, grid))
    return out


def _word(data: bytes) -> tuple[str, list[list[list]]]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if z.getinfo("word/document.xml").file_size > MAX_BYTES:
                raise ValueError("The document is too large")
            raw = z.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError) as exc:
        raise ValueError("The Word file could not be read") from exc
    if b"<!DOCTYPE" in raw:
        raise ValueError("The Word file could not be read")
    body = ElementTree.fromstring(raw).find(f"{_WORD}body")
    words = lambda node: "".join(t.text or "" for t in node.iter(f"{_WORD}t"))
    text, tables = [], []
    for node in body if body is not None else ():
        if node.tag == f"{_WORD}p":
            text.append(words(node))
        elif node.tag == f"{_WORD}tbl":
            tables.append(
                [[words(c) for c in r.iter(f"{_WORD}tc")] for r in node.iter(f"{_WORD}tr")]
            )
    return "\n".join(text).strip(), tables


def _pdf(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError('PDF files need: pip install "eiyaopt[ai]"') from exc
    try:
        pages = PdfReader(io.BytesIO(data)).pages
        return "\n\n".join(p.extract_text(extraction_mode="layout") for p in pages).strip()
    except Exception as exc:
        raise ValueError("The PDF could not be read") from exc


def read(files: list[tuple[str, bytes]]) -> Dossier:
    """Turn (name, bytes) pairs into tables and text."""
    out, taken = Dossier(), set()

    def keep(name, grid, source):
        for t in tabulate(name, grid, source):
            if t.columns:
                t.name = _identifier(t.name, taken)
                out.tables.append(t)
            else:
                out.texts.append((f"Notes in {source}", "\n".join(r[0] for r in t.rows)))

    for path, data in files:
        name = PurePath(path.replace("\\", "/"))
        kind = name.suffix.lower()
        if len(data) > MAX_BYTES:
            raise ValueError(f"{name.name} is larger than 40 MB")
        if kind in {".csv", ".tsv"}:
            keep(name.stem, _csv(data, kind == ".tsv"), name.name)
        elif kind in {".xlsx", ".xlsm"}:
            sheets = _sheets(data)
            for title, grid in sheets:
                keep(title if len(sheets) > 1 else name.stem, grid, name.name)
        elif kind == ".docx":
            text, grids = _word(data)
            if text:
                out.texts.append((name.name, text))
            for grid in grids:
                keep(name.stem, grid, name.name)
        elif kind == ".pdf":
            text = _pdf(data)
            if not text:
                raise ValueError(f"{name.name} contains no text. It may be a scan")
            out.texts.append((name.name, text))
        elif kind in IMAGES:
            out.images.append((name.name, IMAGES[kind], data))
        elif kind in {".txt", ".md", ".json", ""}:
            out.texts.append((name.name, _text(data)))
        else:
            raise ValueError(
                f"{name.name}: this type is not supported. Use {', '.join(SUPPORTED)}"
            )
    return out


def pasted(text: str) -> tuple[str, list[Table]]:
    """Cells copied from a spreadsheet arrive as lines with tabs. Take them out as tables."""
    prose, grid, tables = [], [], []

    def close():
        if len(grid) > 1:
            tables.extend(tabulate(f"pasted_{len(tables) + 1}", grid, "pasted"))
        else:
            prose.extend("\t".join(r) for r in grid)
        grid.clear()

    for line in text.splitlines():
        if "\t" in line:
            grid.append(line.split("\t"))
        else:
            close()
            prose.append(line)
    close()
    return "\n".join(prose).strip(), [t for t in tables if t.columns]


def describe(dossier: Dossier, whole: int = 30, sample: int = 5) -> str:
    """What an assistant needs to know about the data, and no more."""
    parts = []
    for t in dossier.tables:
        lines = [f"### Table `{t.name}` ({len(t.rows)} rows, from {t.source})"]
        for j, c in enumerate(t.columns):
            cells = [r[j] for r in t.rows]
            known = [x for x in cells if x is not None]
            numbers = [
                x for x in known if isinstance(x, (int, float)) and not isinstance(x, bool)
            ]
            if known and len(numbers) == len(known):
                about = f"numbers from {min(numbers):g} to {max(numbers):g}, sum {sum(numbers):g}"
            else:
                kinds = list(dict.fromkeys(map(str, known)))
                shown = ", ".join(kinds[:12]) + (", …" if len(kinds) > 12 else "")
                about = f"{len(kinds)} different values: {shown}"
            empty = len(cells) - len(known)
            lines.append(f"- `{c}`: {about}" + (f". {empty} empty cells" if empty else ""))
        shown = t.rows if len(t.rows) <= whole else t.rows[:sample]
        # Models make up what they cannot see. Tell them that nothing is lost.
        note = "All rows" if shown is t.rows else f"The first {sample} rows, as an example"
        lines.append(f"{note}. The recipe reads all {len(t.rows)} with `for row in {t.name}`:")
        lines += [repr(dict(zip(t.columns, r, strict=True))) for r in shown]
        parts.append("\n".join(lines))
    parts += [f"### Document {name}\n{text}" for name, text in dossier.texts]
    return "\n\n".join(parts)
