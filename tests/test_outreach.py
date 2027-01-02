"""What newcomers meet first: the website, the notebook and the entry for the registry of MCP."""

import json
import re
import sys
import tomllib
from pathlib import Path
from urllib.parse import unquote, urljoin

import pytest

import eiyaopt

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not (ROOT / "docs/images/hero.gif").exists(), reason="only in the repository")
def test_website(tmp_path):
    sys.path.insert(0, str(ROOT / "site"))
    import build

    out = tmp_path / "site"
    build.build(out)
    pages = sorted(out.rglob("index.html"))
    assert len(pages) == 26
    there = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    titles = set()
    for page in pages:
        text = page.read_text(encoding="utf8")
        here = page.relative_to(out).as_posix()
        titles.add(re.search(r"<title>(.+?)</title>", text)[1])
        assert 50 < len(re.search(r'name="description" content="([^"]+)"', text)[1]) < 200, here
        json.loads(re.search(r'ld\+json">(.+?)</script>', text)[1])
        # What can be moved sideways on a phone can be reached with the keyboard.
        assert text.count('class="scroll"') == text.count('class="scroll" tabindex="0"')
        assert text.count('hreflang="') == 4 and text.count("<h1>") == 1
        assert "<script>" not in text and 'src="http' not in text  # nothing from elsewhere
        for link in re.findall(r'(?:href|src|srcset)="([^"]+)"', text):
            if link.startswith(build.BASE):
                target = link.removeprefix(build.BASE)
            elif link.startswith("http"):
                continue
            else:
                target = urljoin(f"/{here}", link).lstrip("/")
            name, _, mark = unquote(target).partition("#")
            name = f"{name}index.html" if name.endswith("/") or not name else name
            assert name in there, (here, link)
            if mark:
                assert f'id="{mark}"' in (out / name).read_text(encoding="utf8"), (here, link)
    assert len(titles) == 26
    assert (out / "sitemap.xml").read_text(encoding="utf8").count("<loc>") == 26
    for model in (out / "models").iterdir():  # what people download can be read again
        assert eiyaopt.read_problem(model).variables


def test_notebook():
    shell = pytest.importorskip("IPython.core.interactiveshell").InteractiveShell.instance()
    cells = json.loads((ROOT / "examples/first-steps.ipynb").read_text(encoding="utf8"))["cells"]
    for cell in cells:
        text = "".join(cell["source"])
        if cell["cell_type"] == "code" and "%pip" not in text:
            assert shell.run_cell(text).success, text
    assert shell.user_ns["plan"].objective == 1760 and shell.user_ns["result"].objective == 182


def test_entry_for_the_registry_of_mcp():
    entry = json.loads((ROOT / "server.json").read_text(encoding="utf8"))
    [package] = entry["packages"]
    assert entry["version"] == package["version"] == eiyaopt.__version__
    readme = (ROOT / "README.md").read_text(encoding="utf8")
    assert f"<!-- mcp-name: {entry['name']} -->" in readme.splitlines()
    assert len(entry["description"]) <= 100
    # Apps append the name of the package to these arguments in different ways. An extra part
    # given with --with works in all of them, and --from does not.
    given = {x["name"]: x["value"] for x in package["runtimeArguments"]}
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))["project"]
    assert [given["--with"]] == project["optional-dependencies"]["mcp"]
    assert given["--python"] == project["requires-python"] and "--from" not in given
