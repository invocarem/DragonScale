"""Hidden HTTP integration checks for TaskHub.

Harness-owned; not copied into the model's sandbox. Every check starts a fresh
server process from the submitted project on an ephemeral port and uses only
the documented CLI and HTTP contract. The three defect checks are independent;
test_preserved covers behavior that already works in the starter.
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
            _LIBC.prctl(1, signal.SIGKILL, 0, 0, 0)  # PR_SET_PDEATHSIG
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
            status, ctype, body = _request(base, "GET", "/health")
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
    with tempfile.TemporaryDirectory(prefix="taskhub_hidden_") as tmp:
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


def test_runtime():
    with _server() as (base, log_path, proc):
        status, ctype, body = _request(base, "GET", "/api/stats?values=1,2,3")
        assert status == 200, (status, body)
        assert ctype.startswith("application/json"), ctype
        assert body == {"count": 3, "sum": 6, "mean": 2}, body

        status, _, body = _request(base, "GET", "/api/stats?values=%20-1.5%20,%202.25%20")
        assert status == 200, (status, body)
        assert body == {"count": 2, "sum": 0.75, "mean": 0.375}, body

        status, _, body = _request(base, "GET", "/api/stats?values=5")
        assert status == 200, (status, body)
        assert body == {"count": 1, "sum": 5, "mean": 5}, body

        for query in ("/api/stats", "/api/stats?values=", "/api/stats?values=1,x"):
            status, _, body = _request(base, "GET", query)
            assert status == 400, (query, status, body)
            assert isinstance(body, dict) and isinstance(body.get("error"), str) and body["error"], body

        assert proc.poll() is None, "server exited during the runtime check"


def test_state():
    with _server() as (base, log_path, proc):
        first = {"count": 1, "tags": ["a"]}
        status, _, body = _request(base, "PUT", "/api/records/alpha", {"value": first})
        assert status == 200, (status, body)
        assert body == {"key": "alpha", "value": first}, body

        status, _, body = _request(base, "GET", "/api/records/alpha")
        assert status == 200, (status, body)
        assert body == {"key": "alpha", "value": first}, body

        second = {"count": 2, "tags": ["b"]}
        status, _, body = _request(base, "PUT", "/api/records/alpha", {"value": second})
        assert status == 200, (status, body)
        assert body == {"key": "alpha", "value": second}, body

        status, _, body = _request(base, "GET", "/api/records/alpha")
        assert status == 200, (status, body)
        assert body == {"key": "alpha", "value": second}, body

        status, _, body = _request(base, "PUT", "/api/records/beta", {"value": 10})
        assert status == 200 and body == {"key": "beta", "value": 10}, (status, body)
        status, _, body = _request(base, "GET", "/api/records/beta")
        assert status == 200 and body == {"key": "beta", "value": 10}, (status, body)
        status, _, body = _request(base, "PUT", "/api/records/beta", {"value": 11})
        assert status == 200 and body == {"key": "beta", "value": 11}, (status, body)
        status, _, body = _request(base, "GET", "/api/records/beta")
        assert status == 200 and body == {"key": "beta", "value": 11}, (status, body)

        assert proc.poll() is None, "server exited during the state check"


def test_worker():
    with _server() as (base, log_path, proc):
        status, _, first = _request(base, "POST", "/api/jobs",
                                    {"kind": "sum", "numbers": [1, 2, 3]})
        assert status == 202, (status, first)
        assert first["status"] == "queued", first
        done = _wait_job(base, first["id"])
        assert done["status"] == "done", done
        assert done["result"] == 6, done

        failures = []
        for payload, error_type in [
            ({"kind": "explode", "numbers": [1]}, "ValueError"),
            ({"kind": "sum", "numbers": [1, None]}, "TypeError"),
        ]:
            status, _, poison = _request(base, "POST", "/api/jobs", payload)
            assert status == 202, (status, poison)
            failed = _wait_job(base, poison["id"])
            assert failed["status"] == "failed", failed
            assert failed.get("error", "").startswith(error_type + ": "), failed
            if payload["kind"] == "explode":
                assert "explode" in failed["error"], failed
            failures.append((poison["id"], failed["error"]))

        status, _, second = _request(base, "POST", "/api/jobs",
                                     {"kind": "sum", "numbers": [4, 5]})
        assert status == 202, (status, second)
        after = _wait_job(base, second["id"])
        assert after["status"] == "done", after
        assert after["result"] == 9, after

        log = log_path.read_text(encoding="utf-8")
        for job_id, error in failures:
            pattern = re.compile(rf"(?:^|\s)job {re.escape(job_id)} failed: {re.escape(error)}")
            assert any(pattern.search(line) for line in log.splitlines()), log
        assert proc.poll() is None, "server exited during the worker check"


def test_preserved():
    with _server() as (base, log_path, proc):
        status, ctype, body = _request(base, "GET", "/health")
        assert status == 200, (status, body)
        assert ctype.startswith("application/json"), ctype
        assert body == {"status": "ok"}, body

        status, _, body = _request(base, "GET", "/api/stats?values=5")
        assert status == 200 and body == {"count": 1, "sum": 5, "mean": 5}, (status, body)

        status, _, body = _request(base, "PUT", "/api/records/note", {"value": "hello"})
        assert status == 200 and body == {"key": "note", "value": "hello"}, (status, body)
        status, _, body = _request(base, "GET", "/api/records/note")
        assert status == 200 and body == {"key": "note", "value": "hello"}, (status, body)

        status, _, body = _request(base, "GET", "/api/records/missing")
        assert status == 404, (status, body)
        assert isinstance(body.get("error"), str) and body["error"], body

        status, _, body = _request(base, "POST", "/api/jobs",
                                   {"kind": "sum", "numbers": [2, 3]})
        assert status == 202 and body["status"] == "queued", (status, body)
        done = _wait_job(base, body["id"])
        assert done["status"] == "done" and done["result"] == 5, done

        status, _, body = _request(base, "POST", "/api/jobs", {"kind": "sum"})
        assert status == 400, (status, body)
        assert isinstance(body.get("error"), str) and body["error"], body

        status, _, body = _request(base, "POST", "/health", {"value": 1})
        assert status == 405, (status, body)
        assert isinstance(body.get("error"), str) and body["error"], body

        status, _, body = _request(base, "GET", "/api/unknown")
        assert status == 404, (status, body)
        assert isinstance(body.get("error"), str) and body["error"], body

        assert proc.poll() is None, "server exited during the preserved check"
