"""Build, self-test and package the desktop application for the current system.

macOS: dist/EiyaOpt.app and a .dmg. Windows: dist/EiyaOpt and, with Inno Setup, an installer.
"""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import zipfile
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUNDLED = [
    "highspy",
    "openpyxl",
    "et-xmlfile",
    "ortools",
    "numpy",
    "scipy",
    "pandas",
    "pydantic",
    "pydantic-core",
    "fastapi",
    "starlette",
    "uvicorn",
    "mcp",
    "mcp-types",
    "anyio",
    "httpx2",
    "httpcore2",
    "h11",
    "idna",
    "sniffio",
    "click",
    "jsonschema",
    "attrs",
    "referencing",
    "rpds-py",
    "cryptography",
    "cffi",
    "pycparser",
    "pyjwt",
    "sse-starlette",
    "python-multipart",
    "opentelemetry-api",
    "absl-py",
    "protobuf",
    "immutabledict",
    "python-dateutil",
    "six",
    "typing-extensions",
    "typing-inspection",
    "annotated-types",
    "annotated-doc",
    "pywebview",
    "bottle",
    "proxy-tools",
    "pythonnet",
    "clr-loader",
    "truststore",
    "tzdata",
    "pyobjc-core",
    "pyobjc-framework-cocoa",
    "pyobjc-framework-quartz",
    "pyobjc-framework-webkit",
    "pyobjc-framework-security",
    "pyobjc-framework-uniformtypeidentifiers",
    "pyinstaller",
]


def version() -> str:
    for line in (ROOT / "src/eiyaopt/_version.py").read_text(encoding="utf8").splitlines():
        if line.startswith("__version__"):
            return line.split('"')[1]
    raise RuntimeError("version not found")


def notices(target: Path):
    """Collect the licenses that must accompany the redistributed libraries."""
    parts = ["EiyaOpt includes the following third-party software.\n"]
    for name in BUNDLED:
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        info = dist.metadata
        terms = info.get("License-Expression") or info.get("License") or "see below"
        parts.append(
            f"{'=' * 72}\n{info['Name']} {dist.version}\n{terms.splitlines()[0][:200]}\n"
        )
        for file in dist.files or []:
            stem = file.name.lower()
            if any(k in stem for k in ("license", "licence", "copying", "notice", "third")):
                path = Path(dist.locate_file(file))
                if path.is_file() and path.stat().st_size < 500_000 and path.suffix != ".py":
                    parts.append(path.read_text(encoding="utf8", errors="replace"))
    python = Path(sys.base_prefix)
    for candidate in (python / "LICENSE.txt", *python.glob("lib/python3*/LICENSE.txt")):
        if candidate.is_file():
            parts += [f"{'=' * 72}\nPython {platform.python_version()}\n", candidate.read_text()]
            break
    target.parent.mkdir(exist_ok=True)
    target.write_text("\n".join(parts), encoding="utf8")


def self_test(app: Path, cli: Path, out: Path):
    """Exercise the packaged programs, not the source tree."""
    env = os.environ | {"EIYAOPT_HOME": str(out / "state")}
    model = ROOT / "examples" / "cargo.json"
    done = subprocess.run(
        [cli, "solve", model, "--json"], capture_output=True, timeout=120, check=False, env=env
    )
    assert done.returncode == 0, done.stderr.decode(errors="replace")[-2000:]
    result = json.loads(done.stdout)
    assert result["status"] == "optimal" and result["objective"] == 22, result
    assert "native" in result["details"]["method"], "the compiled kernel is missing"
    if os.getenv("EIYAOPT_SKIP_WINDOW_TEST"):
        print("window test skipped")
        return
    report = out / "window.json"
    report.unlink(missing_ok=True)
    subprocess.run([app, "--self-test", report], timeout=180, check=False, env=env)
    data = json.loads(report.read_text(encoding="utf8"))
    print("window test", data)
    assert data["ok"], data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-test", action="store_true")
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    dist, work = args.dist.resolve(), ROOT / "build"
    notices(work / "THIRD_PARTY_NOTICES.txt")
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN",
         "--distpath", dist, "--workpath", work / "pyinstaller", "packaging/eiyaopt.spec"],
        cwd=ROOT, check=True,
    )  # fmt: skip
    # Names without a version, so that a link to the latest release never changes.
    mac = sys.platform == "darwin"
    chip = "apple-silicon" if platform.machine() == "arm64" else "intel"
    label = f"EiyaOpt-mac-{chip}" if mac else "EiyaOpt-windows"
    programs = dist / ("EiyaOpt.app/Contents/MacOS" if mac else "EiyaOpt")
    suffix = ".exe" if os.name == "nt" else ""
    if not args.no_test:
        self_test(programs / f"EiyaOpt{suffix}", programs / f"eiyaopt-cli{suffix}", work)
    if mac:
        stage = work / "dmg"
        shutil.rmtree(stage, ignore_errors=True)
        stage.mkdir(parents=True)
        subprocess.run(["ditto", dist / "EiyaOpt.app", stage / "EiyaOpt.app"], check=True)
        (stage / "Applications").symlink_to("/Applications")
        subprocess.run(
            ["hdiutil", "create", "-quiet", "-ov", "-format", "UDZO", "-volname", "EiyaOpt",
             "-srcfolder", stage, dist / f"{label}.dmg"],
            check=True,
        )  # fmt: skip
        shutil.rmtree(stage)
    elif os.name == "nt":
        with zipfile.ZipFile(dist / f"{label}-portable.zip", "w", zipfile.ZIP_DEFLATED) as z:
            for path in (dist / "EiyaOpt").rglob("*"):
                z.write(path, path.relative_to(dist))
        inno = shutil.which("iscc") or r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
        if Path(inno).exists():
            subprocess.run(
                [inno, "/Qp", f"/DVersion={version()}", f"/DSource={dist / 'EiyaOpt'}",
                 f"/O{dist}", f"/F{label}-setup", "packaging/windows.iss"],
                cwd=ROOT, check=True,
            )  # fmt: skip
        else:
            print("Inno Setup not found. Only the portable archive was built.")
    for path in sorted(dist.glob(f"{label}*")):
        print(f"{path.name}  {path.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
