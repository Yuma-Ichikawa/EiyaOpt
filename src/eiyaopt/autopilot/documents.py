"""Read what people already have: spreadsheets, tables, text, Word and PDF files."""

from __future__ import annotations

import csv
import io
import zipfile
from pathlib import PurePath
from xml.etree import ElementTree

from .._extras import install
from .material import Dossier, _identifier, tabulate

MAX_BYTES = 40_000_000


MAX_CELLS = 2_000_000


IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


SUPPORTED = (
    *(".csv", ".tsv", ".xlsx", ".xlsm", ".txt", ".md", ".docx", ".pdf", ".json"),
    *IMAGES,
)


_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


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
        raise ValueError(f"PDF files need: {install('ai')}") from exc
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
