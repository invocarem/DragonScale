"""Visible contract tests for the TaskHub service.

These tests exercise observable CLI and HTTP behavior. They pass on the
starter and on a repaired service. Run from the project root:

    python3 -m pytest tests/test_contract.py -q
"""

import ctypes
import json
import os
import re
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pytest


def _load_libc():
    if not sys.platform.startswith("linux"):
        return None
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        return libc if hasattr(libc, "prctl") else None
    except OSError:
        return None


_LIBC = _load_libc()


def _child_hook(parent_pid):
    def hook():
        if _LIBC is not None:
            _LIBC.prctl(1, signal.SIGKILL, 0, 0, 0)
        if os.getppid() != parent_pid:
            os._exit(1)
    return hook


def _find_sandbox():
    candidates = [entry for entry in os.environ.get("PYTHONPATH", "").split(os.pathsep) if entry]
    candidates.extend([os.getcwd(), str(Path(__file__).resolve().parent.parent)])
    for entry in candidates:
        path = Path(entry).resolve()
        if (path / "taskhub").is_dir():
            return path
    raise AssertionError("cannot locate the taskhub package")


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
                ctype = resp.headers.get("Content-Type", "")
        except HTTPError as exc:
            raw = exc.read()
            status = exc.code
            ctype = exc.headers.get("Content-Type", "")
    except (URLError, OSError) as exc:
        raise AssertionError(f"{method} {path} failed: {exc}") from exc
    try:
        body = json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        body = raw.decode("utf-8", errors="replace")
    return status, ctype, body


def _read_tail(stream, timeout=0.2, limit=1000):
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


def _read_port(proc, timeout=5.0):
    deadline = time.monotonic() + timeout
    buffer = b""
    while time.monotonic() < deadline:
        remaining = max(0.0, deadline - time.monotonic())
        ready, _, _ = select.select([proc.stdout], [], [], min(remaining, 0.2))
        if not ready:
            if proc.poll() is not None:
                break
            continue
        try:
            chunk = os.read(proc.stdout.fileno(), 4096)
        except OSError:
            break
        if not chunk:
            match = re.match(r"LISTENING http://[^:]+:(\d+)\s*$",
                             buffer.decode("utf-8", errors="replace").strip())
            if match:
                return int(match.group(1))
            break
        buffer += chunk
        lines = buffer.split(b"\n")
        buffer = lines.pop()
        for line in lines:
            match = re.match(r"LISTENING http://[^:]+:(\d+)\s*$",
                             line.decode("utf-8", errors="replace").strip())
            if match:
                return int(match.group(1))
    stderr = _read_tail(proc.stderr)
    raise AssertionError(
        f"server did not announce a listening port (exit={proc.poll()}, stderr={stderr!r})")


def _wait_ready(base, timeout=5.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            status, _, body = _request(base, "GET", "/health")
        except AssertionError as exc:
            last = str(exc)
        else:
            if status == 200 and body == {"status": "ok"}:
                return
            last = f"status={status} body={body!r}"
        time.sleep(0.05)
    raise AssertionError(f"health endpoint did not become ready: {last}")


def _stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    for stream in (proc.stdout, proc.stderr):
        try:
            stream.close()
        except Exception:
            pass


@contextmanager
def _server():
    sandbox = _find_sandbox()
    with tempfile.TemporaryDirectory(prefix="taskhub_contract_") as tmp:
        log_path = Path(tmp) / "service.log"
        env = dict(os.environ)
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(sandbox) + (os.pathsep + existing if existing else "")
        kwargs = {"start_new_session": True}
        if _LIBC is not None and threading.active_count() == 1:
            kwargs["preexec_fn"] = _child_hook(os.getpid())
        proc = subprocess.Popen(
            [sys.executable, "-m", "taskhub", "--host", "127.0.0.1", "--port", "0",
             "--log-file", str(log_path)],
            cwd=str(sandbox), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            **kwargs)
        try:
            port = _read_port(proc)
            base = f"http://127.0.0.1:{port}"
            _wait_ready(base)
            yield base, log_path, proc
        finally:
            _stop(proc)


def _wait_job(base, job_id, timeout=3.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        status, _, body = _request(base, "GET", f"/api/jobs/{job_id}")
        assert status == 200, (status, body)
        last = body
        if body.get("status") in ("done", "failed"):
            return body
        time.sleep(0.05)
    return last


@pytest.fixture(scope="module")
def service():
    with _server() as info:
        yield info


def test_health(service):
    base, _, _ = service
    status, ctype, body = _request(base, "GET", "/health")
    assert status == 200
    assert ctype.startswith("application/json")
    assert body == {"status": "ok"}


def test_single_value_stats(service):
    base, _, _ = service
    status, _, body = _request(base, "GET", "/api/stats?values=5")
    assert status == 200, (status, body)
    assert body == {"count": 1, "sum": 5, "mean": 5}


def test_record_round_trip(service):
    base, _, _ = service
    status, _, body = _request(base, "PUT", "/api/records/contract-note",
                               {"value": {"message": "hello"}})
    assert status == 200, (status, body)
    assert body == {"key": "contract-note", "value": {"message": "hello"}}

    status, _, body = _request(base, "GET", "/api/records/contract-note")
    assert status == 200, (status, body)
    assert body == {"key": "contract-note", "value": {"message": "hello"}}


def test_job_round_trip(service):
    base, _, _ = service
    status, _, queued = _request(base, "POST", "/api/jobs",
                                 {"kind": "sum", "numbers": [2, 3]})
    assert status == 202, (status, queued)
    assert queued["status"] == "queued"
    done = _wait_job(base, queued["id"])
    assert done["status"] == "done", done
    assert done["result"] == 5, done


def test_not_found_and_validation(service):
    base, _, _ = service
    status, _, body = _request(base, "GET", "/api/records/missing")
    assert status == 404
    assert isinstance(body.get("error"), str) and body["error"]

    status, _, body = _request(base, "POST", "/api/jobs", {"kind": "sum"})
    assert status == 400
    assert isinstance(body.get("error"), str) and body["error"]

    status, _, body = _request(base, "GET", "/api/unknown")
    assert status == 404
    assert isinstance(body.get("error"), str) and body["error"]

    status, _, body = _request(base, "POST", "/health", {"value": 1})
    assert status == 405
    assert isinstance(body.get("error"), str) and body["error"]


def test_graceful_shutdown():
    with _server() as (base, _, proc):
        status, _, body = _request(base, "GET", "/health")
        assert status == 200
        assert body == {"status": "ok"}
    assert proc.returncode == 0
