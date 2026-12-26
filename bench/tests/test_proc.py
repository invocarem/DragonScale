"""Process-tree guards: a timed-out or dead grader must not leak workers.

Regression cover for the 21-hour orphan: a mutated solver stuck in an
infinite search loop survived its harness, pinned one core at 100% and held
the CPU package at 97 C. `subprocess.run(timeout=...)` kills only the direct
child, so bench.proc runs every child as its own process-group leader, kills
the whole group, and asks the kernel to take the child down with us.
"""

import subprocess
import sys
import time
from pathlib import Path

import pytest

from bench import dispatcher, grader, proc

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"),
                                reason="process-group + /proc assertions are Linux-specific")

ROOT = Path(__file__).resolve().parent.parent.parent

# A child that leaves a spinning grandchild behind and then hangs itself.
SPAWN_AND_HANG = """
import os, subprocess, sys, time
out = sys.argv[1]
child = subprocess.Popen([sys.executable, "-c", "while True: pass"])
with open(out, "w") as fh:
    fh.write(str(child.pid))
time.sleep(300)
"""


def _alive(pid):
    """True while pid exists and is not a reaped-or-pending zombie."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


def _gone(pid, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return not _alive(pid)


def _read_pid(path, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if path.is_file() and path.read_text().strip():
            return int(path.read_text().strip())
        time.sleep(0.05)
    raise AssertionError(f"no pid written to {path}")


def test_timeout_kills_the_whole_process_group(tmp_path):
    """The grandchild — the actual spinner — must die with the timeout."""
    pidfile = tmp_path / "spinner.pid"
    with pytest.raises(subprocess.TimeoutExpired):
        proc.run([sys.executable, "-c", SPAWN_AND_HANG, str(pidfile)], timeout=1.5)
    grandchild = _read_pid(pidfile)
    assert _gone(grandchild), f"grandchild {grandchild} survived the timeout"


def test_partial_output_survives_the_timeout_kill():
    """Output flushed before the kill is still reported to the caller."""
    code = "import sys, time; print('started', flush=True); time.sleep(300)"
    with pytest.raises(subprocess.TimeoutExpired) as exc:
        proc.run([sys.executable, "-c", code], timeout=1.0)
    assert "started" in (exc.value.stdout or "")


def test_straggler_is_reaped_after_a_clean_exit(tmp_path):
    """A child that exits leaving a detached sleeper must not leak it."""
    pidfile = tmp_path / "detached.pid"
    code = ("import subprocess, sys, pathlib; "
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'], "
            "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
            f"pathlib.Path({str(pidfile)!r}).write_text(str(p.pid))")
    result = proc.run([sys.executable, "-c", code], timeout=30)
    assert result.returncode == 0
    detached = _read_pid(pidfile)
    assert _gone(detached), f"detached grandchild {detached} leaked past a clean exit"


def test_child_dies_when_the_runner_is_sigkilled(tmp_path):
    """The 21-hour failure mode: harness SIGKILLed, worker keeps spinning."""
    pidfile = tmp_path / "worker.pid"
    worker = ("import os, pathlib, time; "
              f"pathlib.Path({str(pidfile)!r}).write_text(str(os.getpid())); "
              "time.sleep(300)")
    runner = ("import sys; sys.path.insert(0, %r); "
              "from bench import proc; proc.run([sys.executable, '-c', %r])"
              % (str(ROOT), worker))
    harness = subprocess.Popen([sys.executable, "-c", runner],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)
    worker_pid = _read_pid(pidfile)
    assert _alive(worker_pid)
    harness.kill()  # SIGKILL: no atexit, no cleanup handler runs
    harness.wait(timeout=10)
    assert _gone(worker_pid), f"worker {worker_pid} outlived its SIGKILLed runner"


def test_grader_run_reports_timeout_without_leaking(tmp_path):
    pidfile = tmp_path / "g.pid"
    result = grader._run([sys.executable, "-c", SPAWN_AND_HANG, str(pidfile)], timeout=1.5)
    assert result == {"exit": -1, "output": "", "stderr": "TIMEOUT 1.5s"}
    assert _gone(_read_pid(pidfile))


def test_dispatcher_run_keeps_partial_output_on_timeout(tmp_path):
    code = "import sys, time; print('dispatching', flush=True); time.sleep(300)"
    result = dispatcher._run([sys.executable, "-c", code], tmp_path, 1.0)
    assert result["exit"] == -1 and result["timed_out"] is True
    assert "dispatching" in result["stdout"]
    assert "TIMEOUT 1.0s" in result["stderr"]


def test_pytest_result_timeout_leaves_no_spinning_worker(tmp_path, monkeypatch):
    """End to end: the mutant path — pytest spawns a spinner and hangs."""
    tests = tmp_path / "tests"
    tests.mkdir()
    pidfile = tmp_path / "spinner.pid"
    (tests / "test_hang.py").write_text(
        "import subprocess, sys, time, pathlib\n"
        "def test_hang():\n"
        "    p = subprocess.Popen([sys.executable, '-c', 'while True: pass'])\n"
        f"    pathlib.Path({str(pidfile)!r}).write_text(str(p.pid))\n"
        "    time.sleep(300)\n")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    result = grader._pytest_result(tmp_path, tests / "test_hang.py", timeout=4, details=True)
    assert result["exit"] == -1
    assert _gone(_read_pid(pidfile), timeout=10), "spinner outlived the pytest timeout"
