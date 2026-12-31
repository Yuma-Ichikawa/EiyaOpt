"""Build the one-click extension for Claude Desktop: dist/eiyaopt-VERSION.mcpb.

It holds the Python sources. The host installs the pinned dependencies with uv.
"""

import json
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENTRY = "from eiyaopt.mcp_server import main\n\nif __name__ == '__main__':\n    main()\n"
TOOLS = {
    "solve_optimization": "Find the best plan under limits and explain it",
    "check_model": "Check a model without solving it",
    "suggest_relaxation": "Find which limits to relax when no plan exists",
    "compare_scenarios": "Answer what-if questions",
    "suggest_alternatives": "Find different plans of similar value",
    "balance_goals": "Show what one goal costs the other",
    "replan": "Plan again with as few changes as possible",
    "price_of_safety": "Show what it costs to be safe against wrong numbers",
    "why_not": "Explain why something is not in the plan",
    "convert_model": "Convert between text, JSON, LP, MPS and Python",
    "list_examples": "Show small working models",
    "submit_job": "Queue a long solve",
    "job_status": "Check a queued solve",
    "cancel_job": "Cancel a queued solve",
}


def main(folder: Path = ROOT / "dist") -> Path:
    scope: dict = {}
    exec((ROOT / "src/eiyaopt/_version.py").read_text(encoding="utf8"), scope)  # noqa: S102
    version = scope["__version__"]
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))["project"]
    needs = [*project["dependencies"], *project["optional-dependencies"]["mcp"]]
    manifest = {
        "manifest_version": "0.4",
        "name": "eiyaopt",
        "display_name": "EiyaOpt",
        "version": version,
        "description": "Optimization solver with verified answers",
        "long_description": "Plans production, budgets, staffing, transport, blending and more. "
        "Solving happens on this computer.",
        "author": {"name": "Yuma Ichikawa", "url": "https://github.com/Yuma-Ichikawa"},
        "license": "BSD-3-Clause-Clear",
        "repository": {"type": "git", "url": "https://github.com/Yuma-Ichikawa/EiyaOpt"},
        "icon": "icon.png",
        "server": {
            "type": "uv",
            "entry_point": "src/server.py",
            "mcp_config": {
                "command": "uv",
                "args": ["run", "--directory", "${__dirname}", "src/server.py"],
            },
        },
        "tools": [{"name": k, "description": v} for k, v in TOOLS.items()],
        "compatibility": {
            "platforms": ["darwin", "win32", "linux"],
            "runtimes": {"python": project["requires-python"]},
        },
        "keywords": ["optimization", "planning", "milp"],
    }
    pyproject = (
        f'[project]\nname = "eiyaopt-extension"\nversion = "{version}"\n'
        f'requires-python = "{project["requires-python"]}"\n'
        f"dependencies = {json.dumps(needs, indent=2)}\n"
    )
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"eiyaopt-{version}.mcpb"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        z.writestr("pyproject.toml", pyproject)
        z.writestr("src/server.py", ENTRY)
        z.write(ROOT / "packaging/icon.png", "icon.png")
        for path in sorted((ROOT / "src/eiyaopt").rglob("*")):
            skip = {"__pycache__"} & set(path.parts) or path.suffix in (".so", ".pyd")
            if path.is_file() and not skip and not path.name.startswith("."):
                z.write(path, Path("src") / path.relative_to(ROOT / "src"))
    print(target)
    return target


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist")
