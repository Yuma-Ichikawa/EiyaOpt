"""The job queue, with the commands and options of Slurm."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import get_args

from .. import jobs
from ..io import read_problem
from ..schema import Engine

COMMANDS = ("sbatch", "srun", "squeue", "scancel", "sacct", "scontrol")


def _batch_parser(prog: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=f"eiyaopt {prog}", description="Submit a job, in the manner of Slurm"
    )
    p.add_argument("-J", "--job-name")
    p.add_argument("-c", "--cpus-per-task", type=int, default=None)
    p.add_argument("-t", "--time", help="minutes, MM:SS, HH:MM:SS or D-HH:MM:SS")
    p.add_argument(
        "-o", "--output", default=None, help="%%j job ID, %%x name, %%A array ID, %%a index"
    )
    p.add_argument("-e", "--error")
    p.add_argument("-D", "--chdir")
    p.add_argument("-d", "--dependency", help="afterok:ID、afterany:ID、singleton")
    p.add_argument("-a", "--array", help="for example 0-9%%2")
    p.add_argument("--gres", help="gpu:T4:1 runs the job on a Google Colab GPU")
    p.add_argument("--wrap", help="command to run instead of a script")
    p.add_argument("--parsable", action="store_true", help="print only the job ID")
    p.add_argument("--engine", choices=get_args(Engine), default="auto")
    p.add_argument("--relative-gap", type=float, default=0)
    return p


def _gres(spec: str | None) -> str | None:
    """GPU type from --gres=gpu, gpu:1, gpu:T4 or gpu:T4:1."""
    if not spec:
        return None
    kind, *rest = spec.split(":")
    count = rest.pop() if rest and rest[-1].isdigit() else "1"
    if kind != "gpu" or len(rest) > 1 or count != "1":
        raise ValueError("--gres takes one GPU, for example gpu:T4:1")
    return (rest or ["T4"])[0].upper()


def _sbatch(argv: list[str]) -> int:
    parser = _batch_parser("sbatch")
    parser.add_argument("script", nargs="?", help="a model, or a script with #SBATCH lines")
    parser.add_argument("args", nargs=argparse.REMAINDER)
    given = parser.parse_args(argv)
    script = Path(given.script) if given.script else None
    model = script is not None and script.name.lower().endswith(jobs.MODELS)
    body = ""
    if script and not model:
        body = script.read_text(encoding="utf8")
        if not body.startswith("#!"):
            raise ValueError("The script must start with a line such as #!/bin/bash")
        # The command line wins over the directives in the file, as in Slurm.
        merged = parser.parse_args([*jobs.directives(body), *argv])
        given = merged
    if given.gres and not model:
        raise ValueError("--gres works with model files only")
    if (script is None) == (given.wrap is None):
        raise ValueError("Give exactly one of a model, a script or --wrap")
    options = {
        "name": given.job_name or (script.name if script else "wrap"),
        "cpus": given.cpus_per_task or 1,
        "seconds": jobs.duration(given.time) if given.time else None,
        "dependency": given.dependency,
        "tasks": jobs.array(given.array) if given.array else None,
        "output": given.output or "slurm-%j.out",
        "error": given.error,
        "workdir": given.chdir,
    }
    if model:
        options["seconds"] = options["seconds"] or 3600
        problem = read_problem(script)
        cpus = given.cpus_per_task or min(4, os.cpu_count() or 1)
        gpu = _gres(given.gres)
        if gpu:
            cpus = 1  # this computer only waits for the answer
        ident = jobs.submit_model(problem, **options | {"cpus": cpus}, gpu=gpu)
    elif given.wrap:
        shell = ["cmd", "/c"] if os.name == "nt" else ["/bin/sh", "-c"]
        ident = jobs.submit([*shell, given.wrap], **options)
    else:
        spool = jobs.home() / "spool"
        spool.mkdir(exist_ok=True)
        copy = spool / f"{time.time_ns()}.sh"
        copy.write_text(body, encoding="utf8")
        interpreter = body.splitlines()[0][2:].split()
        ident = jobs.submit([*interpreter, str(copy), *given.args], **options)
    print(ident if given.parsable else f"Submitted batch job {ident}")
    return 0


def _srun(argv: list[str]) -> int:
    parser = _batch_parser("srun")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    given = parser.parse_args(argv)
    if not given.command:
        raise ValueError("Give a command to run")
    cpus = given.cpus_per_task or 1
    env = os.environ | {"SLURM_CPUS_PER_TASK": str(cpus)}
    limit = jobs.duration(given.time) if given.time else None
    run = given.command
    if run[0].lower().endswith(jobs.MODELS):
        run = [*jobs.command("solve"), *run, "--threads", str(cpus)]
        if limit:
            run += ["--time-limit", str(limit)]
            limit += 30
    try:
        return subprocess.run(
            run, env=env, cwd=given.chdir, timeout=limit, check=False
        ).returncode
    except subprocess.TimeoutExpired:
        print("The time limit was reached", file=sys.stderr)
        return 124


def _table(rows: list[tuple], heads: tuple[str, ...], rights=()):
    widths = [max(len(str(x)) for x in column) for column in zip(heads, *rows, strict=True)]
    for row in [heads, *rows]:
        cells = [
            str(x).rjust(w) if i in rights else str(x).ljust(w)
            for i, (x, w) in enumerate(zip(row, widths, strict=True))
        ]
        print("  ".join(cells).rstrip())


def run(action: str, argv: list[str]) -> int:
    if action == "sbatch":
        return _sbatch(argv)
    if action == "srun":
        return _srun(argv)
    parser = argparse.ArgumentParser(prog=f"eiyaopt {action}")
    if action == "scancel":
        parser.add_argument("jobs", nargs="+")
        jobs.cancel(parser.parse_args(argv).jobs)
        return 0
    if action == "scontrol":
        parser.add_argument("verb", choices=["show"])
        parser.add_argument("entity", choices=["job"])
        parser.add_argument("job")
        for ident in jobs.find(parser.parse_args(argv).job):
            job = jobs.show(ident)
            print(f"JobId={job['label']} JobName={job['name']}")
            print(
                f"   JobState={job['state']} Reason={job['reason']} Dependency={job['dependency']}"
            )
            limit = jobs.clock(job["seconds"]) if job["seconds"] else "UNLIMITED"
            print(f"   RunTime={jobs.clock(job['elapsed'])} TimeLimit={limit}")
            print(f"   CPUs/Task={job['cpus']} ExitCode={job['exit_code']}")
            print(f"   WorkDir={job['workdir']}")
            print(f"   StdOut={jobs._expand(job['output'], job)}")
        return 0
    parser.add_argument("-j", "--jobs")
    parser.add_argument("--json", action="store_true")
    given = parser.parse_args(argv)
    ids = [i for k in given.jobs.split(",") for i in jobs.find(k)] if given.jobs else None
    rows = jobs.listing(active=action == "squeue", ids=ids, limit=1000 if ids else 50)
    if given.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    elif action == "squeue":
        short = {"PENDING": "PD", "RUNNING": "R"}
        _table(
            [
                (r["label"], r["name"][:24], short[r["state"]], jobs.clock(r["elapsed"]),
                 r["cpus"], f"({r['reason']})" if r["state"] == "PENDING" else "localhost")
                for r in rows
            ],
            ("JOBID", "NAME", "ST", "TIME", "CPUS", "NODELIST(REASON)"),
            rights=(0, 3, 4),
        )  # fmt: skip
    else:
        _table(
            [
                (r["label"], r["name"][:24], r["cpus"], r["state"], jobs.clock(r["elapsed"]),
                 "" if r["exit_code"] is None else f"{r['exit_code']}:0")
                for r in rows
            ],
            ("JobID", "JobName", "AllocCPUS", "State", "Elapsed", "ExitCode"),
            rights=(2, 4),
        )  # fmt: skip
    return 0
