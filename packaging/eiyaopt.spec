# PyInstaller recipe for macOS and Windows. Build with: python packaging/build.py
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, copy_metadata

ROOT = Path(SPECPATH).parent
VERSION = next(
    line.split('"')[1]
    for line in (ROOT / "src/eiyaopt/_version.py").read_text(encoding="utf8").splitlines()
    if line.startswith("__version__")
)
datas = collect_data_files("eiyaopt", include_py_files=False)
datas += [(str(ROOT / "build/THIRD_PARTY_NOTICES.txt"), ".")]
binaries, hidden = [], ["eiyaopt._knapsack", "eiyaopt._search", "eiyaopt._graph", "eiyaopt._core", "eiyaopt._spatial", "eiyaopt._selection", "eiyaopt._tour", "eiyaopt._routes", "eiyaopt._spins"]
for package in ("highspy", "ortools", "uvicorn", "mcp", "mcp_types", "anthropic", "keyring"):
    d, b, h = collect_all(package, filter_submodules=lambda n: ".test" not in n and ".cli" not in n)
    datas, binaries, hidden = datas + d, binaries + b, hidden + h
datas += copy_metadata("mcp") + copy_metadata("anthropic") + copy_metadata("keyring")
hidden += ["pypdf", "httpx2", "eiyaopt.autopilot.terminal"]
excludes = ["tkinter", "pyarrow", "mypy", "plotly", "streamlit", "fontTools", "matplotlib", "IPython", "pytest", "PIL", "pulp", "pyscipopt", "playwright", "torch", "qqa", "cuopt", "gurobipy", "cbcbox"]


def analyse(script):
    return Analysis(
        [str(ROOT / "packaging" / script)],
        datas=datas,
        binaries=binaries,
        hiddenimports=hidden,
        excludes=excludes,
    )


icon = str(ROOT / "packaging" / ("icon.icns" if sys.platform == "darwin" else "icon.ico"))
parts = []
for script, name, console in (
    ("launch_app.py", "EiyaOpt", False),
    ("launch_cli.py", "eiyaopt-cli", True),
):
    a = analyse(script)
    exe = EXE(
        PYZ(a.pure),
        a.scripts,
        exclude_binaries=True,
        name=name,
        console=console,
        icon=icon,
        upx=False,
        # A file opened from the Finder arrives as a command line argument.
        argv_emulation=sys.platform == "darwin" and not console,
    )
    parts += [exe, a.binaries, a.datas]
folder = COLLECT(*parts, name="EiyaOpt", upx=False)
if sys.platform == "darwin":
    BUNDLE(
        folder,
        name="EiyaOpt.app",
        icon=icon,
        bundle_identifier="io.github.yuma-ichikawa.eiyaopt",
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": "EiyaOpt",
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,
            "LSMinimumSystemVersion": "13.0",
            "LSApplicationCategoryType": "public.app-category.productivity",
            "CFBundleLocalizations": ["en", "ja"],
            "CFBundleDocumentTypes": [
                {
                    "CFBundleTypeName": "EiyaOpt Model",
                    "CFBundleTypeExtensions": ["eiya"],
                    "CFBundleTypeRole": "Editor",
                    "LSHandlerRank": "Owner",
                }
            ],
        },
    )
