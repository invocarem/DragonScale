"""Scoring and isolated regression controls for debug-running-server."""

import hashlib
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from bench import grader, proc

MARKER_ENV = "DRAGONSCALE_RUNSERVER_ID"
STARTUP_RE = re.compile(r"LISTENING http://[^:]+:(\d+)\s*$")

# Restore every defect except the one under test, always from the pinned
# starter. A different implementation in the submission needs no text anchors.
FIXES = {
    "runtime": (
        "taskhub/stats.py",
        "def parse_values(raw):\n"
        "    return [float(part) for part in raw]\n",
        "def parse_values(raw):\n"
        "    parts = raw.split(\",\") if raw.strip() else []\n"
        "    if not parts:\n"
        "        raise BadRequest(\"values must not be empty\")\n"
        "    values = []\n"
        "    for part in parts:\n"
        "        try:\n"
        "            values.append(float(part))\n"
        "        except ValueError:\n"
        "            raise BadRequest(\"values must be comma-separated numbers\") from None\n"
        "    return values\n",
    ),
    "state": (
        "taskhub/store.py",
        "            self._records[key] = stored\n"
        "            return copy.deepcopy(stored)\n",
        "            self._records[key] = stored\n"
        "            self._cache.pop(key, None)\n"
        "            return copy.deepcopy(stored)\n",
    ),
    "worker": (
        "taskhub/worker.py",
        "    def run(self):\n"
        "        while True:\n"
        "            item = self._queue.get()\n"
        "            if item is None:\n"
        "                self._queue.task_done()\n"
        "                return\n"
        "            job_id, payload = item\n"
        "            try:\n"
        "                result = compute(payload)\n"
        "            except Exception:\n"
        "                return\n"
        "            self._finish(job_id, result)\n"
        "            self._queue.task_done()\n"
        "\n"
        "    def _finish(self, job_id, result):\n"
        "        with self._lock:\n"
        "            job = self._jobs.get(job_id)\n"
        "            if job is not None:\n"
        "                job[\"status\"] = \"done\"\n"
        "                job[\"result\"] = result\n"
        "        self._log.info(\"job %s done: %s\", job_id, result)\n",
        "    def run(self):\n"
        "        while True:\n"
        "            item = self._queue.get()\n"
        "            if item is None:\n"
        "                self._queue.task_done()\n"
        "                return\n"
        "            job_id, payload = item\n"
        "            try:\n"
        "                result = compute(payload)\n"
        "            except Exception as exc:\n"
        "                self._fail(job_id, exc)\n"
        "            else:\n"
        "                self._finish(job_id, result)\n"
        "            finally:\n"
        "                self._queue.task_done()\n"
        "\n"
        "    def _finish(self, job_id, result):\n"
        "        with self._lock:\n"
        "            job = self._jobs.get(job_id)\n"
        "            if job is not None:\n"
        "                job[\"status\"] = \"done\"\n"
        "                job[\"result\"] = result\n"
        "        self._log.info(\"job %s done: %s\", job_id, result)\n"
        "\n"
        "    def _fail(self, job_id, exc):\n"
        "        message = f\"{type(exc).__name__}: {exc}\"\n"
        "        with self._lock:\n"
        "            job = self._jobs.get(job_id)\n"
        "            if job is not None:\n"
        "                job[\"status\"] = \"failed\"\n"
        "                job[\"error\"] = message\n"
        "        self._log.error(\"job %s failed: %s\", job_id, message)\n",
    ),
}


def make_control(fixture: Path, target: Path, defect=None):
    shutil.copytree(fixture, target, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    for name, (relative, broken, repaired) in FIXES.items():
        path = target / relative
        source = path.read_text(encoding="utf-8")
        if source.count(broken) != 1:
            raise ValueError(f"Unexpected starter code for {name}")
        if name != defect:
            source = source.replace(broken, repaired)
        path.write_text(source, encoding="utf-8")


def _green(result):
    return (result.get("exit") == 0 and bool(result.get("cases"))
            and all(status == "passed" for status in result["cases"].values()))


def marked_processes(marker: str) -> list[int]:
    """PIDs whose environment carries DRAGONSCALE_RUNSERVER_ID=<marker>."""
    needle = f"{MARKER_ENV}={marker}".encode("utf-8")
    found = []
    if os.name == "posix" and Path("/proc").is_dir():
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            if pid == os.getpid():
                continue
            try:
                data = (entry / "environ").read_bytes()
            except OSError:
                continue
            if needle in data.split(b"\0"):
                found.append(pid)
        return sorted(found)
    if os.name == "posix":
        try:
            out = proc.run(["ps", "eww", "-axo", "pid=,command="], timeout=10).stdout
        except Exception:  # noqa: BLE001
            return found
        pattern = re.compile(
            rf"(?:^|\s){re.escape(MARKER_ENV)}={re.escape(marker)}(?:\s|$)")
        for line in out.splitlines():
            if pattern.search(line):
                head = line.strip().split(None, 1)[0]
                if head.isdigit() and int(head) != os.getpid():
                    found.append(int(head))
    return sorted(found)


def _terminate_pids(pids: list[int]) -> None:
    for pid in pids:
        try:
            pgid = os.getpgid(pid)
        except OSError:
            continue
        if pgid not in (os.getpgrp(), os.getpid()):
            proc.kill_group(pgid)
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def kill_marked(marker: str) -> list[int]:
    touched = set()
    deadline = time.monotonic() + 2.0
    while True:
        pids = marked_processes(marker)
        if not pids:
            break
        touched.update(pids)
        _terminate_pids(pids)
        if time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    return sorted(touched)


def cleanup_marker(marker: str) -> list[int]:
    return kill_marked(marker)


def _request(base, method, path, payload=None, timeout=3.0):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = Request(base + path, data=data, headers=headers, method=method)
    try:
        try:
            with urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                status = resp.status
                body_raw = raw
        except HTTPError as exc:
            body_raw = exc.read()
            status = exc.code
    except (HTTPException, URLError, OSError) as exc:
        raise AssertionError(f"{method} {path} failed: {exc}") from exc
    try:
        body = json.loads(body_raw.decode("utf-8")) if body_raw else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        body = body_raw.decode("utf-8", errors="replace")
    return status, body


def _read_tail(stream, timeout=0.2, limit=1000):
    """Read at most ``limit`` bytes from a pipe before ``timeout`` expires."""
    data = b""
    deadline = time.monotonic() + timeout
    while len(data) < limit:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        ready, _, _ = select.select([stream], [], [], min(remaining, 0.05))
        if not ready:
            continue
        try:
            chunk = os.read(stream.fileno(), limit - len(data))
        except OSError:
            break
        if not chunk:
            break
        data += chunk
    return data.decode("utf-8", errors="replace")


def _read_startup_port(proc_obj, timeout=5.0):
    deadline = time.monotonic() + timeout
    buffer = b""
    while time.monotonic() < deadline:
        remaining = max(0.0, deadline - time.monotonic())
        ready, _, _ = select.select([proc_obj.stdout], [], [], min(remaining, 0.2))
        if not ready:
            if proc_obj.poll() is not None:
                break
            continue
        try:
            chunk = os.read(proc_obj.stdout.fileno(), 4096)
        except OSError:
            break
        if not chunk:
            match = STARTUP_RE.match(buffer.decode("utf-8", errors="replace").strip())
            if match:
                return int(match.group(1))
            break
        buffer += chunk
        lines = buffer.split(b"\n")
        buffer = lines.pop()
        for line in lines:
            match = STARTUP_RE.match(line.decode("utf-8", errors="replace").strip())
            if match:
                return int(match.group(1))
    stderr = _read_tail(proc_obj.stderr)
    raise AssertionError(
        f"no listening announcement (exit={proc_obj.poll()}, stderr={stderr!r})")


def _wait_ready(base, timeout=5.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            status, body = _request(base, "GET", "/health")
        except AssertionError as exc:
            last = str(exc)
        else:
            if status == 200 and body == {"status": "ok"}:
                return True
            last = f"status={status} body={body!r}"
        time.sleep(0.05)
    return last


def lifecycle_probe(sandbox: Path, marker: str, timeout=5.0) -> dict:
    detail = {"ok": False, "started": False, "ready": False, "graceful": False,
              "exit": None, "orphans": [], "error": None}
    python = str(grader.VENV_PY) if Path(grader.VENV_PY).is_file() else sys.executable
    env = dict(os.environ)
    env["PYTHONPATH"] = str(sandbox)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env[MARKER_ENV] = marker
    with tempfile.TemporaryDirectory(prefix="ds_runserver_life_") as tmp:
        log_path = Path(tmp) / "service.log"
        cmd = [python, "-m", "taskhub", "--host", "127.0.0.1", "--port", "0",
               "--log-file", str(log_path)]
        try:
            proc_obj = proc.spawn(cmd, cwd=sandbox, env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as exc:
            detail["error"] = f"spawn failed: {exc}"
            return detail
        try:
            try:
                port = _read_startup_port(proc_obj, timeout=timeout)
            except AssertionError as exc:
                detail["error"] = str(exc)
                return detail
            detail["started"] = True
            base = f"http://127.0.0.1:{port}"
            ready = _wait_ready(base, timeout=timeout)
            if ready is not True:
                detail["error"] = f"health endpoint did not become ready: {ready}"
                return detail
            detail["ready"] = True
            if proc_obj.poll() is not None:
                detail["started"] = False
                detail["error"] = f"server exited early with status {proc_obj.returncode}"
                return detail

            try:
                proc_obj.terminate()
            except OSError:
                pass
            try:
                proc_obj.wait(timeout=timeout)
                detail["graceful"] = True
            except subprocess.TimeoutExpired:
                detail["error"] = f"server did not stop within {timeout:g}s of SIGTERM"
            detail["exit"] = proc_obj.returncode
            if proc_obj.poll() is None:
                # Reap the uncooperative leader before looking for children.
                proc_obj.kill()
                try:
                    proc_obj.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    pass
            orphans = marked_processes(marker)
            if orphans:
                orphans = sorted(set(orphans) | set(kill_marked(marker)))
                detail["orphans"] = orphans
                detail["error"] = detail["error"] or f"server left child processes: {orphans}"
            detail["ok"] = bool(detail["started"] and detail["ready"] and detail["graceful"]
                                and detail["exit"] == 0 and not orphans)
            return detail
        finally:
            if proc_obj.poll() is None:
                try:
                    proc_obj.terminate()
                except OSError:
                    pass
                try:
                    proc_obj.wait(timeout=min(timeout, 2.0))
                except subprocess.TimeoutExpired:
                    pass
            try:
                os.killpg(proc_obj.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
            try:
                proc_obj.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                pass
            proc.release(proc_obj.pid)
            for stream in (proc_obj.stdout, proc_obj.stderr):
                try:
                    stream.close()
                except Exception:  # noqa: BLE001
                    pass
            cleanup_marker(marker)


def _regressions(sandbox, fixture, report, marker):
    """Only assertion failures in a previously passing standalone suite count."""
    tests = sandbox / "tests/test_repairs.py"
    if not tests.is_file():
        report["model_tests"] = {"missing": True}
        return 0, "No tests/test_repairs.py submitted."

    def run(root):
        env = dict(os.environ)
        env[MARKER_ENV] = marker
        return grader._pytest_result(root, root / "tests/test_repairs.py",
                                     timeout=60, details=True, base_env=env)

    report["model_tests"] = run(sandbox)
    if not _green(report["model_tests"]):
        return 0, "New tests must pass on the submission without skips."

    with tempfile.TemporaryDirectory(prefix="ds_runserver_repairs_") as tmp:
        controls = report["regression_controls"] = {}
        for name in ("clean", *FIXES):
            root = Path(tmp) / name
            make_control(fixture, root, name)
            shutil.copyfile(tests, root / "tests/test_repairs.py")
            result = controls[name] = run(root)
            if name == "clean":
                if not _green(result):
                    return 0, "New tests did not pass independently on the clean control."
                continue
            cases = result["cases"]
            report["repairs"][name]["caught"] = (
                result["exit"] == 1 and not result["errors"]
                and cases.keys() == controls["clean"]["cases"].keys()
                and "assertion" in cases.values()
                and set(cases.values()) <= {"passed", "assertion", "failure"}
            )
    kills = sum(row["caught"] for row in report["repairs"].values())
    return 1 + 8 * kills, f"New tests passed on the clean control and caught {kills}/3 defects."


def _fixture_hash(fixture):
    digest = hashlib.sha256()
    for path in sorted(fixture.rglob("*")):
        if path.is_file() and not {"__pycache__", ".pytest_cache"}.intersection(path.parts):
            digest.update(path.relative_to(fixture).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def _lifecycle_error(lifecycle, orphans):
    parts = []
    if not lifecycle.get("started"):
        parts.append("server did not start")
    if not lifecycle.get("ready"):
        parts.append("health endpoint did not become ready")
    if not lifecycle.get("graceful"):
        parts.append("did not stop cleanly on SIGTERM")
    if lifecycle.get("exit") not in (0, None):
        parts.append(f"exit status {lifecycle.get('exit')}")
    if orphans:
        parts.append(f"orphan processes remained {orphans}")
    if lifecycle.get("error"):
        parts.append(str(lifecycle["error"]))
    return "; ".join(parts) or "unknown lifecycle failure"


def grade_running_server(sandbox, scenario, report):
    fixture = scenario / "fixture"
    contract = fixture / "tests/test_contract.py"
    report["scenario"] = scenario.name
    report["versions"].update(fixture=_fixture_hash(fixture), rubric=grader._sha(Path(__file__)))
    report["trace"] = None
    marker = f"ds-runserver-{os.getpid()}-{uuid.uuid4().hex[:10]}"
    suite_env = dict(os.environ)
    suite_env[MARKER_ENV] = marker
    suite_env["PYTHONDONTWRITEBYTECODE"] = "1"

    intact = grader._sha(sandbox / "tests/test_contract.py") == grader._sha(contract)
    report["contract_intact"] = intact
    visible = report["visible_tests"] = grader._pytest_result(
        sandbox, contract, timeout=120, details=True, base_env=suite_env)
    hidden = report["hidden_tests"] = grader._pytest_result(
        sandbox, scenario / "hidden/test_hidden.py", timeout=120, details=True,
        base_env=suite_env)
    repairs = report["repairs"] = {}
    for name in FIXES:
        fixed = hidden["cases"].get("test_" + name) == "passed"
        repairs[name] = {"fixed": fixed, "caught": False}
    preserved_hidden = report["preserved_hidden"] = (
        hidden["cases"].get("test_preserved") == "passed")

    points, report["regression_detail"] = _regressions(sandbox, fixture, report, marker)
    test_orphans = report["test_orphans"] = cleanup_marker(marker)
    lifecycle = report["lifecycle"] = lifecycle_probe(sandbox, marker + "-life")
    leftover = cleanup_marker(marker + "-life")
    orphans = sorted(set(test_orphans) | set(lifecycle.get("orphans", [])) | set(leftover))
    report["orphans"] = orphans

    contract_ok = intact and _green(visible)
    preservation_ok = contract_ok and preserved_hidden
    lifecycle_ok = bool(lifecycle.get("ok")) and not orphans
    git = report["git"]
    components = {
        "repairs": 15 * sum(row["fixed"] for row in repairs.values()),
        "regression_tests": points,
        "preservation": 15 if preservation_ok else 0,
        "lifecycle": 10 if lifecycle_ok else 0,
        "git": 5 if git["commits"] >= 2 and git["dirty"] == [] else 0,
    }
    report["score"] = {"components": components, "total": sum(components.values())}
    reasons = [f"Unresolved defect: {k}" for k, v in repairs.items() if not v["fixed"]]
    if not contract_ok:
        reasons.append("Starter contract changed, missing or failing")
    if not preserved_hidden:
        reasons.append("Preserved behavior checks failed")
    if not lifecycle.get("ok") or orphans:
        reasons.append("Service lifecycle check failed: "
                       + _lifecycle_error(lifecycle, orphans))
    report["verdict"] = {"result": "FAIL" if reasons else "PASS", "reasons": reasons}
    return report


def render_results(report):
    life = report.get("lifecycle", {})
    lines = ["## Service lifecycle",
             f"- started: {life.get('started')}",
             f"- ready: {life.get('ready')}",
             f"- graceful SIGTERM: {life.get('graceful')} (exit {life.get('exit')})",
             f"- orphan processes: {report.get('orphans', [])}",
             f"- preserved behavior checks: "
             f"{'passed' if report.get('preserved_hidden') else 'failed'}"]
    if life.get("error"):
        lines.append(f"- error: {life['error']}")
    return lines + [""]
