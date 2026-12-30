import json
import os
import sys
import time
from itertools import pairwise
from pathlib import Path

import pytest

from eiyaopt import jobs
from eiyaopt.cli import main

ROOT = Path(__file__).resolve().parents[1]
posix = pytest.mark.skipif(os.name == "nt", reason="needs a POSIX shell")


@pytest.fixture(autouse=True)
def queue(monkeypatch, tmp_path):
    monkeypatch.setenv("EIYAOPT_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("PYTHONPATH", str(ROOT / "src"))
    monkeypatch.chdir(tmp_path)
    # Run the scheduler in the foreground, so that every test is deterministic.
    monkeypatch.setattr(jobs, "wake", lambda: None)
    return tmp_path


def run():
    jobs.schedule(idle_seconds=0, poll=0.02)


def states(*ids):
    return [jobs.show(i)["state"] for i in ids]


@pytest.mark.parametrize(
    "text,seconds",
    [("10", 600), ("1:30", 90), ("2:00:00", 7200), ("1-00", 86400), ("1-02:03:04", 93784)],
)
def test_time_formats(text, seconds):
    assert jobs.duration(text) == seconds
    for bad in ("", "abc", "1:2:3:4", "0"):
        with pytest.raises(ValueError):
            jobs.duration(bad)


def test_array_and_clock():
    assert jobs.array("0-6:3,9%2") == ([0, 3, 6, 9], 2)
    assert jobs.array("4") == ([4], None)
    for bad in ("a", "1,1", "3-", "1%0"):
        with pytest.raises(ValueError):
            jobs.array(bad)
    assert [jobs.clock(s) for s in (5, 3661, 90061)] == ["0:05", "1:01:01", "1-01:01:01"]


def test_model_job(capsys):
    assert main(["sbatch", "--parsable", "-J", "plan", str(ROOT / "examples/cargo.json")]) == 0
    ident = int(capsys.readouterr().out)
    main(["squeue"])
    out = capsys.readouterr().out
    assert "plan" in out and "PD" in out
    run()
    assert states(ident) == ["COMPLETED"]
    assert jobs.result(ident)["objective"] == 22
    main(["sacct", "-j", str(ident)])
    assert "COMPLETED" in capsys.readouterr().out
    main(["scontrol", "show", "job", str(ident)])
    assert f"JobId={ident}" in capsys.readouterr().out


@posix
def test_script_with_directives(queue, capsys):
    script = queue / "job.sh"
    script.write_text(
        "#!/bin/sh\n#SBATCH --job-name=sweep\n#SBATCH --array=1-3%1 -c 1\n"
        "#SBATCH --output=out-%A-%a.txt\necho $SLURM_ARRAY_TASK_ID $SLURM_CPUS_PER_TASK $1\n"
        "#SBATCH --time=bad\n"
    )
    assert main(["sbatch", str(script), "hello"]) == 0
    first = int(capsys.readouterr().out.split()[-1])
    script.write_text("changed after submission")
    run()
    assert states(*jobs.find(str(first))) == ["COMPLETED"] * 3
    assert [(queue / f"out-{first}-{i}.txt").read_text() for i in (1, 2, 3)] == [
        f"{i} 1 hello\n" for i in (1, 2, 3)
    ]
    rows = jobs.listing(active=False, ids=[first])
    # The limit of one simultaneous task keeps them strictly in sequence.
    assert all(a["ended"] <= b["started"] for a, b in pairwise(rows))
    assert rows[1]["label"] == f"{first}_2" and jobs.find(f"{first}_2") == [rows[1]["id"]]


@posix
def test_dependencies_failures_and_limits(capsys):
    def submit(*options):
        assert main(["sbatch", "--parsable", *options]) == 0
        return int(capsys.readouterr().out)

    bad = submit("--wrap", "exit 3")
    after = submit("--wrap", "true", "-d", f"afterok:{bad}")
    anyway = submit("--wrap", "true", "-d", f"afterany:{bad}")
    slow = submit("--wrap", "sleep 30", "-t", "1")
    with jobs.database() as db:
        db.execute("UPDATE jobs SET seconds=0.3 WHERE id=?", (slow,))
    run()
    assert states(bad, after, anyway, slow) == ["FAILED", "CANCELLED", "COMPLETED", "TIMEOUT"]
    assert jobs.show(bad)["exit_code"] == 3
    assert jobs.show(after)["reason"] == "DependencyNeverSatisfied"
    assert main(["sbatch", "--wrap", "true", "-d", "afterok:999"]) == 2


@posix
def test_cancel_running_job_and_its_children(queue):
    import threading

    marker = queue / "alive"
    ident = jobs.submit(
        ["/bin/sh", "-c", f"(sleep 2; touch {marker}) & sleep 30"], name="tree", cpus=1
    )
    waiting = jobs.submit(["/bin/sh", "-c", "true"], name="never", cpus=1)
    assert jobs.cancel([str(waiting)]) == [waiting]
    thread = threading.Thread(target=run)
    thread.start()
    while states(ident) == ["PENDING"]:
        time.sleep(0.02)
    assert jobs.cancel([str(ident)]) == [ident]
    thread.join(15)
    assert states(ident, waiting) == ["CANCELLED", "CANCELLED"]
    time.sleep(2.2)
    assert not marker.exists()


@posix
def test_cores_are_not_oversubscribed():
    cores = os.cpu_count() or 1
    ids = [
        jobs.submit(["/bin/sh", "-c", "sleep 0.3"], name=f"wide{i}", cpus=cores) for i in range(2)
    ]
    run()
    a, b = (jobs.show(i) for i in ids)
    assert a["ended"] <= b["started"]
    with pytest.raises(ValueError):
        jobs.submit(["true"], name="too wide", cpus=cores + 1)


def test_scheduler_is_single_and_recovers():
    ident = jobs.submit([sys.executable, "-c", "pass"], name="lost")
    with jobs.database() as db:
        db.execute("UPDATE jobs SET state='RUNNING', started=1 WHERE id=?", (ident,))
    held = jobs._lock()
    assert jobs._lock() is None
    held.close()
    run()
    assert states(ident) == ["NODE_FAIL"]


def test_bad_input_is_explained(capsys):
    for argv in (["sbatch"], ["scancel", "7"], ["scancel", "x"], ["sbatch", "missing.sh"]):
        assert main(argv) == 2
        assert capsys.readouterr().err
    assert json.dumps(jobs.listing()) == "[]"
