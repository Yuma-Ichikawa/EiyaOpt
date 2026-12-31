"""A small job queue for one computer that follows Slurm's commands and conventions.

Jobs wait in a SQLite file. A scheduler process starts on demand, runs pending jobs in order
while cores are free, and exits after it has been idle for a while.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from .schema import Problem
from .workers import command

MODELS = (".xlsx", ".json", ".lp", ".mps", ".eiya", ".txt", ".lp.gz", ".mps.gz")
ACTIVE = ("PENDING", "RUNNING")
_IDLE_SECONDS = 20
_COLUMNS = (
    "id INTEGER PRIMARY KEY AUTOINCREMENT, array_job INTEGER, array_task INTEGER, "
    "array_limit INTEGER, name TEXT, state TEXT, command TEXT, cpus INTEGER, seconds REAL, "
    "dependency TEXT, output TEXT, error TEXT, workdir TEXT, submitted REAL, started REAL, "
    "ended REAL, exit_code INTEGER, pid INTEGER, cancel INTEGER DEFAULT 0, reason TEXT"
)


def home() -> Path:
    if path := os.getenv("EIYAOPT_HOME"):
        base = Path(path)
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "EiyaOpt"
    elif os.name == "nt":
        base = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "EiyaOpt"
    else:
        base = Path(os.getenv("XDG_STATE_HOME", str(Path.home() / ".local/state"))) / "eiyaopt"
    base.mkdir(parents=True, exist_ok=True)
    return base


@contextlib.contextmanager
def database():
    db = sqlite3.connect(home() / "jobs.sqlite3", timeout=20, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(f"CREATE TABLE IF NOT EXISTS jobs ({_COLUMNS})")
        yield db
    finally:
        db.close()


def duration(value: str | float) -> float:
    """Slurm time: minutes, MM:SS, HH:MM:SS, D-HH, D-HH:MM or D-HH:MM:SS."""
    text = str(value).strip()
    match = re.fullmatch(r"(?:(\d+)-)?(\d+)(?::(\d+))?(?::(\d+))?", text)
    if not match:
        raise ValueError(f"Write the time like 10, 10:00, 1:00:00 or 1-00:00, not {text}")
    days, *rest = match.groups()
    parts = [int(x) for x in rest if x is not None]
    if days is not None:
        parts += [0] * (3 - len(parts))
        seconds = int(days) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]
    elif len(parts) == 1:
        seconds = parts[0] * 60
    elif len(parts) == 2:
        seconds = parts[0] * 60 + parts[1]
    else:
        seconds = parts[0] * 3600 + parts[1] * 60 + parts[2]
    if seconds <= 0:
        raise ValueError("The time must be longer than 0")
    return seconds


def clock(seconds: float | None) -> str:
    if seconds is None:
        return "0:00"
    s = int(seconds)
    days, s = divmod(s, 86400)
    hours, s = divmod(s, 3600)
    minutes, s = divmod(s, 60)
    if days:
        return f"{days}-{hours:02}:{minutes:02}:{s:02}"
    return f"{hours}:{minutes:02}:{s:02}" if hours else f"{minutes}:{s:02}"


def array(spec: str) -> tuple[list[int], int | None]:
    """0-9, 1,3,5, 0-20:5 and a trailing %N for the number of simultaneous tasks."""
    body, _, limit = spec.partition("%")
    out: list[int] = []
    for part in body.split(","):
        match = re.fullmatch(r"(\d+)(?:-(\d+)(?::(\d+))?)?", part.strip())
        if not match:
            raise ValueError(f"Invalid --array: {spec}")
        first, last, step = (int(x) if x else None for x in match.groups())
        out += range(first, (last if last is not None else first) + 1, step or 1)
    if len(out) > 10_000 or len(set(out)) != len(out) or (limit and int(limit) < 1):
        raise ValueError(f"Invalid range in --array: {spec}")
    return out, int(limit) if limit else None


def directives(script: str) -> list[str]:
    """Options from #SBATCH lines, which end at the first command."""
    out: list[str] = []
    for line in script.splitlines():
        line = line.strip()
        if line.startswith("#SBATCH"):
            out += shlex.split(line[7:], comments=True)
        elif line and not line.startswith("#"):
            break
    return out


def _dependency(db, spec: str | None) -> str | None:
    if not spec:
        return None
    for part in spec.split(","):
        kind, *ids = part.split(":")
        if kind == "singleton" and not ids:
            continue
        if kind not in ("afterok", "afterany", "afternotok", "after") or not ids:
            raise ValueError(f"Invalid --dependency: {spec}")
        for ident in ids:
            known = db.execute(
                "SELECT 1 FROM jobs WHERE id=? OR array_job=?", (ident, ident)
            ).fetchone()
            if not known:
                raise ValueError(f"Dependency not found: job {ident}")
    return spec


def submit(
    argv: list[str],
    *,
    name: str,
    cpus: int = 1,
    seconds: float | None = None,
    dependency: str | None = None,
    tasks: tuple[list[int], int | None] | None = None,
    output: str = "slurm-%j.out",
    error: str | None = None,
    workdir: str | None = None,
) -> int:
    """Queue one command, or one per array task. Return the job (or array) id."""
    cores = os.cpu_count() or 1
    if not 1 <= cpus <= cores:
        raise ValueError(f"--cpus-per-task must be between 1 and {cores}")
    indices, limit = tasks or ([None], None)
    folder = str(Path(workdir or ".").resolve())
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        dependency = _dependency(db, dependency)
        first = None
        for index in indices:
            cursor = db.execute(
                "INSERT INTO jobs (array_job, array_task, array_limit, name, state, command,"
                " cpus, seconds, dependency, output, error, workdir, submitted, reason)"
                " VALUES (?,?,?,?,'PENDING',?,?,?,?,?,?,?,?,'Priority')",
                (first, index, limit, name, json.dumps(argv), cpus, seconds, dependency,
                 output if index is None else output.replace("%j", "%A_%a"), error, folder,
                 time.time()),
            )  # fmt: skip
            if first is None:
                first = cursor.lastrowid
                if index is not None:
                    db.execute("UPDATE jobs SET array_job=? WHERE id=?", (first, first))
        db.execute("COMMIT")
    wake()
    return first


def submit_model(
    problem: Problem, *, name: str, seconds: float, cpus: int, gpu: str | None = None, **options
) -> int:
    """Store a copy of the model, so later edits do not change a waiting job."""
    spool = home() / "spool"
    spool.mkdir(exist_ok=True)
    path = spool / f"{time.time_ns()}.json"
    path.write_text(problem.model_dump_json(), encoding="utf8")
    cpus = min(cpus, os.cpu_count() or 1)
    argv = command("solve", str(path), "--json", "--time-limit", str(seconds))
    argv += ["--threads", str(cpus), "-o", str(path.with_suffix(".result.json"))]
    options.setdefault("output", str(path.with_suffix(".log")))
    grace = 60
    if gpu:
        argv += ["--on", "colab", "--gpu", gpu]
        grace = 1200  # renting the machine and installing the software take a while
    # The solver honours its own limit. The queue only steps in if it does not stop.
    return submit(argv, name=name, cpus=cpus, seconds=seconds + grace, **options)


def wake():
    """Start the scheduler. A second one notices the lock and leaves."""
    flags = {}
    if os.name == "nt":
        flags["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
    else:
        flags["start_new_session"] = True
    subprocess.Popen(
        command("_scheduler"),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=home(),
        **flags,
    )


def _lock():
    handle = (home() / "scheduler.lock").open("a+")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def _waits(db, job) -> str | None:
    """Reason why a pending job cannot start, 'never' if it never will."""
    for part in (job["dependency"] or "").split(","):
        kind, *ids = part.split(":")
        earlier = "SELECT 1 FROM jobs WHERE name=? AND id<? AND state IN ('PENDING','RUNNING')"
        if kind == "singleton" and db.execute(earlier, (job["name"], job["id"])).fetchone():
            return "Dependency"
        for ident in ids:
            states = [
                r["state"]
                for r in db.execute(
                    "SELECT state FROM jobs WHERE id=? OR array_job=?", (ident, ident)
                )
            ]
            if kind == "after":
                if "PENDING" in states:
                    return "Dependency"
            elif any(s in ACTIVE for s in states):
                return "Dependency"
            elif (
                kind == "afterok"
                and any(s != "COMPLETED" for s in states)
                or kind == "afternotok"
                and all(s == "COMPLETED" for s in states)
            ):
                return "never"
    if job["array_limit"]:
        running = db.execute(
            "SELECT COUNT(*) c FROM jobs WHERE array_job=? AND state='RUNNING'",
            (job["array_job"],),
        ).fetchone()["c"]
        if running >= job["array_limit"]:
            return "JobArrayTaskLimit"
    return None


def _expand(pattern: str, job) -> Path:
    names = {
        "%j": str(job["id"]),
        "%J": str(job["id"]),
        "%A": str(job["array_job"] or job["id"]),
        "%a": str(job["array_task"] if job["array_task"] is not None else 0),
        "%x": re.sub(r"[\\/:]", "_", job["name"]),
        "%%": "%",
    }
    path = Path(re.sub(r"%[jJAax%]", lambda m: names[m[0]], pattern))
    return path if path.is_absolute() else Path(job["workdir"]) / path


def _start(job) -> subprocess.Popen:
    env = os.environ | {
        "SLURM_JOB_ID": str(job["id"]),
        "SLURM_JOB_NAME": job["name"],
        "SLURM_CPUS_PER_TASK": str(job["cpus"]),
        "SLURM_SUBMIT_DIR": job["workdir"],
    }
    if job["array_task"] is not None:
        env["SLURM_ARRAY_JOB_ID"] = str(job["array_job"])
        env["SLURM_ARRAY_TASK_ID"] = str(job["array_task"])
    options = {"start_new_session": True}
    if os.name == "nt":
        options = {"creationflags": subprocess.CREATE_NO_WINDOW}
    out = _expand(job["output"], job)
    out.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.ExitStack() as stack:
        stdout = stack.enter_context(out.open("ab"))
        stderr = subprocess.STDOUT
        if job["error"]:
            stderr = stack.enter_context(_expand(job["error"], job).open("ab"))
        return subprocess.Popen(
            json.loads(job["command"]),
            stdin=subprocess.DEVNULL,
            stdout=stdout,
            stderr=stderr,
            cwd=job["workdir"],
            env=env,
            **options,
        )


def _kill(process: subprocess.Popen):
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False
        )
        return
    # The job leads its own process group, so this reaches its children and nothing else.
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(3)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)


def schedule(idle_seconds: float = _IDLE_SECONDS, poll: float = 0.2) -> int:
    """Run the queue until it has been empty for a while."""
    lock = None
    patience = time.monotonic() + 3
    while lock is None:
        lock = _lock()
        if lock is None:
            if time.monotonic() > patience:
                return 0
            time.sleep(0.1)
    running: dict[int, tuple[subprocess.Popen, float]] = {}
    cores = os.cpu_count() or 1
    quiet = time.monotonic()
    with lock, database() as db:

        def finish(ident, state, code=None, reason="None"):
            db.execute(
                "UPDATE jobs SET state=?, exit_code=?, ended=?, reason=?, pid=NULL WHERE id=?",
                (state, code, time.time(), reason, ident),
            )

        # Jobs of a scheduler that died with the computer cannot be running any more.
        db.execute(
            "UPDATE jobs SET state='NODE_FAIL', ended=?, pid=NULL, reason='NodeDown'"
            " WHERE state='RUNNING'",
            (time.time(),),
        )
        while True:
            for ident, (process, until) in list(running.items()):
                code = process.poll()
                cancelled = db.execute("SELECT cancel FROM jobs WHERE id=?", (ident,)).fetchone()
                if code is not None:
                    finish(ident, "COMPLETED" if code == 0 else "FAILED", code,
                           "None" if code == 0 else "NonZeroExitCode")  # fmt: skip
                elif cancelled and cancelled["cancel"]:
                    _kill(process)
                    finish(ident, "CANCELLED")
                elif time.monotonic() > until:
                    _kill(process)
                    finish(ident, "TIMEOUT", reason="TimeLimit")
                else:
                    continue
                del running[ident]
            free = cores - sum(
                db.execute("SELECT cpus FROM jobs WHERE id=?", (i,)).fetchone()["cpus"]
                for i in running
            )
            pending = db.execute(
                "SELECT * FROM jobs WHERE state='PENDING' ORDER BY id"
            ).fetchall()
            for job in pending:
                reason = _waits(db, job)
                if reason == "never":
                    finish(job["id"], "CANCELLED", reason="DependencyNeverSatisfied")
                    continue
                if reason is None and job["cpus"] > free:
                    # First come, first served: a large job is not overtaken forever.
                    db.execute("UPDATE jobs SET reason='Resources' WHERE id=?", (job["id"],))
                    break
                if reason:
                    db.execute("UPDATE jobs SET reason=? WHERE id=?", (reason, job["id"]))
                    continue
                try:
                    process = _start(job)
                except OSError as exc:
                    finish(job["id"], "FAILED", 127, str(exc)[:200])
                    continue
                free -= job["cpus"]
                limit = time.monotonic() + job["seconds"] if job["seconds"] else float("inf")
                running[job["id"]] = process, limit
                db.execute(
                    "UPDATE jobs SET state='RUNNING', started=?, pid=?, reason='None' WHERE id=?",
                    (time.time(), process.pid, job["id"]),
                )
            if running or pending:
                quiet = time.monotonic()
            elif time.monotonic() - quiet > idle_seconds:
                return 0
            time.sleep(poll)


def _row(job) -> dict:
    out = dict(job)
    start, end = out["started"], out["ended"]
    out["elapsed"] = round((end or time.time()) - start, 1) if start else 0
    out["command"] = json.loads(out["command"])
    task = out["array_task"]
    out["label"] = str(out["id"]) if task is None else f"{out['array_job']}_{task}"
    return out


def listing(
    *, active: bool = True, ids: list[int] | None = None, limit: int = 1000
) -> list[dict]:
    query, values = "SELECT * FROM jobs", []
    clauses = []
    if active:
        clauses.append("state IN ('PENDING','RUNNING')")
    if ids:
        marks = ",".join("?" * len(ids))
        clauses.append(f"(id IN ({marks}) OR array_job IN ({marks}))")
        values += [*ids, *ids]
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    with database() as db:
        rows = db.execute(f"{query} ORDER BY id DESC LIMIT ?", (*values, limit)).fetchall()
    return [_row(r) for r in reversed(rows)]


def find(label: str) -> list[int]:
    """Ids behind 12 (a job or a whole array) or 12_3 (one array task)."""
    match = re.fullmatch(r"(\d+)(?:_(\d+))?", label)
    if not match:
        raise ValueError(f"Invalid job ID: {label}")
    with database() as db:
        if match[2] is not None:
            query = "SELECT id FROM jobs WHERE array_job=? AND array_task=?"
            rows = db.execute(query, (match[1], match[2])).fetchall()
        else:
            query = "SELECT id FROM jobs WHERE id=? OR array_job=?"
            rows = db.execute(query, (match[1], match[1])).fetchall()
    if not rows:
        raise ValueError(f"Job {label} does not exist")
    return [r["id"] for r in rows]


def show(ident: int) -> dict:
    rows = listing(active=False, ids=[ident])
    if not rows:
        raise ValueError(f"Job {ident} does not exist")
    return next((r for r in rows if r["id"] == ident), rows[0])


def cancel(labels: list[str]) -> list[int]:
    out = []
    for label in labels:
        for ident in find(label):
            with database() as db:
                changed = db.execute(
                    "UPDATE jobs SET state='CANCELLED', ended=?, reason='None'"
                    " WHERE id=? AND state='PENDING'",
                    (time.time(), ident),
                ).rowcount
                changed += db.execute(
                    "UPDATE jobs SET cancel=1 WHERE id=? AND state='RUNNING'", (ident,)
                ).rowcount
            if changed:
                out.append(ident)
    return out


def result(ident: int) -> dict | None:
    """Result of a job created by submit_model, once it exists."""
    argv = show(ident)["command"]
    if "-o" not in argv:
        return None
    path = Path(argv[argv.index("-o") + 1])
    if path.parent != home() / "spool" or not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf8"))
