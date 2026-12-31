"""Solve on a Google Colab GPU through Google's official command line tool.

`colab run` rents a fresh machine, runs one script and releases the machine. The script made
here carries the model and, from a source checkout, this version of EiyaOpt. The model leaves
this computer for the user's own Colab runtime. The answer is verified again after it returns.

Setup, once:  uv tool install google-colab-cli  and  colab sessions  (signs in to Google)
"""

from __future__ import annotations

import base64
import gzip
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from . import __version__
from .schema import Problem, Result
from .verify import verify

GPUS = ("T4", "L4", "G4", "A100", "H100")
_REPOSITORY = "git+https://github.com/Yuma-Ichikawa/EiyaOpt"
_SCRIPT = r'''
import base64, gzip, io, json, os, subprocess, sys, threading, zipfile

SOURCE = {source!r}
JOB = {job!r}
CUOPT = {cuopt!r}


def pip(*what):
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *what], check=True)


if SOURCE.startswith("git+"):
    try:
        pip("eiyaopt[qqa]=={version}")
    except subprocess.CalledProcessError:  # this version is not on PyPI
        pip("eiyaopt[qqa] @ " + SOURCE)
else:
    zipfile.ZipFile(io.BytesIO(base64.b64decode(SOURCE))).extractall("/tmp/eiyaopt-source")
    pip("/tmp/eiyaopt-source[qqa]")
if CUOPT and os.path.exists("/usr/bin/nvidia-smi"):
    print("EIYAOPT_NOTE installing cuOpt", flush=True)
    try:
        pip("--extra-index-url=https://pypi.nvidia.com", "cuopt-cu12")
    except subprocess.CalledProcessError as error:
        print("EIYAOPT_NOTE cuOpt is not available:", error, flush=True)

RUN = r"""
import base64, gzip, json, sys
from eiyaopt import gpu, solve
job = json.loads(gzip.decompress(base64.b64decode(sys.stdin.read())))
print("EIYAOPT_NOTE", json.dumps(gpu.describe()), flush=True)
def show(point):
    print("EIYAOPT_PROGRESS", json.dumps(point), flush=True)
r = solve(job["model"], **job["options"], on_progress=show)
r.details["machine"] = gpu.describe()
print("EIYAOPT_RESULT", base64.b64encode(gzip.compress(r.model_dump_json().encode())).decode())
"""
# A new process sees the packages that were just installed.
process = subprocess.Popen([sys.executable, "-c", RUN], stdin=subprocess.PIPE,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
process.stdin.write(JOB)
process.stdin.close()
for line in process.stdout:
    print(line, end="", flush=True)
if process.wait():
    raise SystemExit("the solver failed")
'''


class ColabError(ValueError):
    pass


def _source() -> str:
    """This checkout as a small archive. Installed packages use PyPI or the repository."""
    root = Path(__file__).resolve().parents[2]
    if not (root / "pyproject.toml").exists() or not (root / "native").exists():
        return _REPOSITORY
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("pyproject.toml", "setup.py", "README.md"):
            z.write(root / name, name)
        for folder in ("native", "src/eiyaopt"):
            for path in sorted((root / folder).rglob("*")):
                inside = path.relative_to(root)
                if path.is_file() and path.suffix not in (".so", ".pyd", ".pyc", ".png"):
                    z.write(path, inside)
    return base64.b64encode(buffer.getvalue()).decode()


def script(p: Problem, *, cuopt: bool = True, **options) -> str:
    """The self-contained program that runs on the remote machine."""
    job = json.dumps({"model": p.model_dump(), "options": options}).encode()
    return _SCRIPT.format(
        version=__version__,
        source=_source(),
        job=base64.b64encode(gzip.compress(job)).decode(),
        cuopt=cuopt,
    )


def solve(
    p: Problem, *, gpu: str = "T4", cuopt: bool = True, on_progress=None, on_note=None, **options
) -> Result:
    """Solve on a rented GPU. Raises ColabError with the next step if something is missing."""
    gpu = gpu.upper()
    if gpu not in GPUS:
        raise ColabError(f"Choose a GPU from {', '.join(GPUS)}")
    tool = os.getenv("EIYAOPT_COLAB") or shutil.which("colab")
    if not tool:
        raise ColabError(
            "The Colab CLI was not found. Install it with `uv tool install google-colab-cli`, "
            "then sign in to Google with `colab sessions`"
        )
    result, tail = None, []
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "eiyaopt_job.py"
        path.write_text(script(p, cuopt=cuopt, **options), encoding="utf8")
        process = subprocess.Popen(
            [tool, "run", "--gpu", gpu, "--timeout", "0", str(path)],
            stdin=subprocess.DEVNULL,  # never wait for a sign-in that nobody sees
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf8",
            errors="replace",
        )
        try:
            for line in process.stdout:
                line = line.strip()
                if line.startswith("EIYAOPT_PROGRESS ") and on_progress:
                    on_progress(json.loads(line[17:]))
                elif line.startswith("EIYAOPT_RESULT "):
                    data = gzip.decompress(base64.b64decode(line[15:]))
                    result = Result.model_validate_json(data)
                elif line:
                    tail = [*tail, line][-12:]
                    if on_note:
                        on_note(line.removeprefix("EIYAOPT_NOTE "))
            process.wait()
        finally:
            if process.poll() is None:
                process.terminate()
    if result is None:
        text = "\n".join(tail)
        if re.search(r"accounts\.google\.com|authoriz", text, re.IGNORECASE):
            raise ColabError("Sign in to Google first: run `colab sessions` in a terminal")
        raise ColabError(f"The calculation on Colab failed\n{text[-800:]}")
    if result.values:
        check = verify(p, result.values)
        if not check.valid:
            raise ColabError("The solution returned by Colab does not satisfy the original model")
        result = result.model_copy(update={"objective": check.objective})
    result.details["colab"] = {"gpu": gpu, "version": __version__}
    return result
