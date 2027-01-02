"""Excel, HTML, alternatives, notebooks and the Colab script, all without a network."""

import os
import re
import stat
import sys
from pathlib import Path

import pytest

from eiyaopt import alternatives, colab, parse, solve
from eiyaopt.cli import main
from eiyaopt.report import html
from eiyaopt.templates import catalog
from eiyaopt.workbook import read, write

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_workbook_round_trip(lang):
    for t in catalog(lang):
        if t["model"]["quadratic"] or t["model"]["definitions"]:
            continue
        r = solve(t["model"])
        p = type(parse("max: x")).model_validate(t["model"])
        again = read(write(p, r, lang))
        assert again.model_dump() == p.model_dump()


def test_workbook_edges(tmp_path):
    p = parse(
        "# =2+2\nmin: -2 `=SUM(A1)` + 0.5 `@x` - 3\n`-row`: `=SUM(A1)` + 2 `@x` >= -4\nfree `@x`"
    )
    data = write(p)
    from io import BytesIO

    from openpyxl import load_workbook

    book = load_workbook(BytesIO(data))
    assert all(c.data_type != "f" for s in book for row in s.iter_rows() for c in row)
    assert read(data).model_dump() == p.model_dump()

    def broken(edit):
        book = load_workbook(BytesIO(data))
        edit(book)
        out = BytesIO()
        book.save(out)
        return out.getvalue()

    for edit, message in (
        (lambda b: b.remove(b["Limits"]), "sheets"),
        (lambda b: b["Limits"].__setitem__("B2", "?"), "row 2"),
        (lambda b: b["Limits"].__setitem__("D2", "many"), "number"),
        (lambda b: b["Decisions"].__setitem__("A2", None), "name"),
    ):
        with pytest.raises(ValueError, match=message):
            read(broken(edit))
    with pytest.raises(ValueError, match="xlsx"):
        read(b"not a workbook")
    path = tmp_path / "plan.xlsx"
    path.write_bytes(write(parse("max: x\nc: x <= 4")))
    assert main(["solve", str(path)]) == 0


def test_report_escapes_names():
    p = parse("# <script>alert(1)</script>\nmax: `<img src=x>`\n`a & b`: `<img src=x>` <= 3")
    page = html(p, solve(p))
    assert "<script" not in page and "<img" not in page
    assert "&lt;img src=x&gt;" in page and "a &amp; b" in page
    # It loads nothing from the network. The only address is a link for a person to press.
    assert re.findall(r'(\w+)="?https?://', page) == ["href"] and "url(" not in page
    assert page.count("<link") == page.count("@import") == 0
    text = solve(p)._repr_html_()
    assert "<img" not in text and "optimal" in text


def test_alternatives():
    p = parse(
        "max: 10 a + 10 b + 9 c + 3 d\none: a + b + c <= 1\ntwo: d <= 2\nbin a, b, c\nint d"
    )
    r = solve(p)
    plans = alternatives(p, r, within=0.1, count=3)
    assert len(plans) >= 2
    seen = [r.values, *(q["values"] for q in plans)]
    assert len({tuple(v.items()) for v in seen}) == len(seen)
    for q in plans:
        assert q["objective"] >= 0.9 * r.objective - 1e-6 and q["changes"]
    assert (
        alternatives(parse("max: x\nc: x <= 4"), solve(parse("max: x\nc: x <= 4")), within=0)
        == []
    )
    with pytest.raises(ValueError):
        alternatives(p, solve(parse("min: x\na: x >= 2\nb: x <= 1")))


def fake_colab(folder: Path, body: str) -> str:
    """Stands in for Google's command line tool and runs the script on this computer."""
    path = folder / "colab"
    path.write_text(f"#!{sys.executable}\nimport subprocess, sys\n{body}\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


@pytest.mark.skipif(os.name == "nt", reason="the Colab tool supports Linux and macOS")
def test_colab(monkeypatch, tmp_path):
    p = parse("max: 45 a + 70 b\nw: 2 a + 5 b <= 100\nl: 3 a + 2 b <= 90\nint a, b")
    # Skip the installation, keep everything else of the remote program.
    run = (
        "assert sys.argv[1:5] == ['run', '--gpu', 'A100', '--timeout']\n"
        "text = open(sys.argv[-1]).read().replace('def pip(*what):', 'def pip(*what):\\n    return')\n"
        "text = text.replace('/tmp/eiyaopt-source', sys.argv[-1] + '-source')\n"
        "exec(compile(text, 'job', 'exec'), {'__name__': '__main__'})"
    )
    monkeypatch.setenv("EIYAOPT_COLAB", fake_colab(tmp_path, run))
    monkeypatch.setenv("PYTHONPATH", str(ROOT / "src"))
    seen = []
    r = colab.solve(p, gpu="a100", time_limit=5, on_progress=seen.append)
    assert (r.status, r.objective) == ("optimal", 1760) and seen
    assert r.details["colab"]["gpu"] == "A100"

    for body, message in (
        ("print('To authorize visit https://accounts.google.com/x')", "Sign in"),
        ("print('quota exceeded'); sys.exit(1)", "quota exceeded"),
    ):
        monkeypatch.setenv("EIYAOPT_COLAB", fake_colab(tmp_path, body))
        with pytest.raises(colab.ColabError, match=message):
            colab.solve(p)
    with pytest.raises(colab.ColabError, match="GPU"):
        colab.solve(p, gpu="B200")
    monkeypatch.delenv("EIYAOPT_COLAB")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    with pytest.raises(colab.ColabError, match="colab-cli"):
        colab.solve(p)


def test_gres():
    from eiyaopt.cli.slurm import _gres

    assert [_gres(s) for s in (None, "gpu", "gpu:1", "gpu:a100", "gpu:L4:1")] == [
        None, "T4", "T4", "A100", "L4",
    ]  # fmt: skip
    for bad in ("tpu:1", "gpu:T4:2", "gpu:a:b:1"):
        with pytest.raises(ValueError):
            _gres(bad)
