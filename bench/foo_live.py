"""Opt-in live verification of a passing Foo AI submission."""

import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from bench import proc
from bench.foo_docs import child_env

LIMIT = 12
TASK = """Create convert.py using only the Python standard library. Read CSV with a header
from stdin and print a JSON array of objects to stdout. Preserve all fields as strings,
including empty values. Write test_convert.py with unittest tests. Use write_file to
create both files, then use shell to run python -m unittest test_convert. Fix any
failures and rerun. Finish once the tests pass. Use only this workspace."""


def load_provider(path, name, sandbox):
    path = path.expanduser().resolve()
    if path.is_dir():
        path = (path / "foo-ai.toml").resolve()
    if path.is_relative_to(sandbox.resolve()):
        raise ValueError("Live settings must be outside the submission")
    with path.open("rb") as stream:
        config = tomllib.load(stream)
    provider = config["providers"][name or config.get("default_provider", "home")]
    url = urlsplit(provider["base_url"])
    if (provider.get("api", "chat") != "chat" or not url.hostname or url.username
            or url.query or url.fragment or not isinstance(provider["model"], str)
            or not provider["model"].strip() or not isinstance(provider.get("extra_body", {}), dict)
            or not isinstance(provider.get("api_key", ""), str)):
        raise ValueError("Invalid Chat Completions provider")
    if url.scheme != "https" and not (url.scheme == "http" and url.hostname in
                                      {"localhost", "127.0.0.1", "::1"}):
        raise ValueError("Use HTTPS or a loopback endpoint")
    return provider


class Relay(ThreadingHTTPServer):
    """One sequential client. Never pass the upstream URL or key to the child."""

    def __init__(self, provider):
        self.provider = provider
        self.lock = threading.Lock()
        self.requests = 0
        self.completed = 0
        self.tools = set()
        self.failure = None
        super().__init__(("127.0.0.1", 0), Handler)

    def handle_error(self, request, client_address):
        self.failure = "Provider relay failed"


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *args):
        pass

    def do_POST(self):
        if not self.server.lock.acquire(timeout=2):
            return self.send_error(429)
        try:
            self.forward()
        finally:
            self.server.lock.release()

    def forward(self):
        relay = self.server
        if self.path != "/v1/chat/completions":
            return self.send_error(404)
        if relay.requests >= LIMIT:
            relay.failure = "Request limit exceeded"
            return self.send_error(429)
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size <= 2_000_000:
            return self.send_error(413)
        body = json.loads(self.rfile.read(size))
        provider = relay.provider
        url = urlsplit(provider["base_url"])
        path = url.path.rstrip("/")
        if not path.endswith("/chat/completions"):
            path += "/chat/completions"
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        if provider.get("api_key"):
            headers["Authorization"] = "Bearer " + provider["api_key"]
        body.pop("chat_template_kwargs", None)
        body.update(provider.get("extra_body", {}))
        body.update(model=provider["model"], stream=True)
        connection = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        upstream = connection(url.hostname, url.port, timeout=90)
        relay.requests += 1
        try:
            upstream.request("POST", path, json.dumps(body).encode(), headers)
            response = upstream.getresponse()
            if response.status != 200:
                relay.failure = f"Provider returned HTTP {response.status}"
                return self.send_error(502)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            received = False
            for chunk in response:
                self.wfile.write(chunk)
                if chunk.strip() == b"data: [DONE]":
                    self.wfile.write(b"\n")
                    break
                if chunk.startswith(b"data:") and chunk[5:].strip():
                    received |= bool(json.loads(chunk[5:]).get("choices"))
            if not received:
                relay.failure = "No streamed Chat Completions choices received"
                return
            relay.completed += 1
            for msg in body["messages"]:
                if msg.get("role") != "tool":
                    continue
                content = msg.get("content", "")
                if msg.get("name") == "write_file" and content.startswith("wrote "):
                    relay.tools.add("write_file")
                if msg.get("name") == "shell" and content.endswith("[exit 0]") and "Ran " in content:
                    relay.tools.add("unittest")
        finally:
            upstream.close()


def check_files(workspace, env):
    for name in ("convert.py", "test_convert.py"):
        file = workspace / name
        if not file.is_file() or file.resolve().parent != workspace.resolve():
            return f"Missing local {name}"
    clean = dict(env, PYTHONPATH=str(workspace))
    tests = proc.run([sys.executable, "-S", "-P", "-m", "unittest", "test_convert"],
                     cwd=workspace, env=clean, input=b"", timeout=20, text=False)
    if tests.returncode or b"Ran 0 tests" in tests.stderr or b"Ran " not in tests.stderr:
        return "Generated unit tests did not pass"
    cases = [
        ('name,id\n"Ada, A.",007\nZoë,\n', [{"name": "Ada, A.", "id": "007"},
                                             {"name": "Zoë", "id": ""}]),
        ('x,y\r\n"say ""hi""",42\r\n', [{"x": 'say "hi"', "y": "42"}]),
        ("a,b\n", []),
    ]
    for data, expected in cases:
        result = proc.run([sys.executable, "-I", "-S", "-X", "utf8", "convert.py"],
                          cwd=workspace, env=clean, input=data.encode(), timeout=10, text=False)
        try:
            if result.returncode or json.loads(result.stdout) != expected:
                return "Converter failed an independent CSV case"
        except (ValueError, UnicodeError):
            return "Converter emitted invalid JSON"
    return None


def run_agent(sandbox, root, relay):
    workspace = root / "work"
    workspace.mkdir()
    launch = root / "foo-ai.toml"
    launch.write_text('default_provider = "live"\n[providers.live]\n'
                      f'base_url = "http://127.0.0.1:{relay.server_port}/v1"\n'
                      f'model = {json.dumps(relay.provider["model"], ensure_ascii=False)}\n'
                      'extra_body = {}\n', encoding="utf-8")
    env = child_env()
    env.update(PYTHONPATH=str(sandbox.resolve()), PYTHONIOENCODING="utf-8",
               PYTHONDONTWRITEBYTECODE="1", FOO_AI_CONFIG_DIR=str(root / "config"),
               PATH=str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", ""))
    thread = threading.Thread(target=relay.serve_forever, daemon=True)
    thread.start()
    try:
        # proc.run: the agent CLI spawns its own tool subprocesses; killing
        # only the top pid on timeout would strand them in the temp workspace.
        result = proc.run([sys.executable, "-S", "-P", "-m", "foo_ai", "--yes",
                           "--launch", str(launch), "--max-steps", str(LIMIT - 1), TASK],
                          env=env, cwd=workspace, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
    finally:
        relay.shutdown()
        thread.join()
    if relay.failure:
        return relay.failure
    if result.returncode:
        return f"Rebuilt CLI exited with {result.returncode}"
    if relay.completed < 2 or not {"write_file", "unittest"} <= relay.tools:
        return "Missing live provider rounds, file writes or successful unittest feedback"
    return check_files(workspace, env)


def verify(sandbox, verdict, provider):
    if verdict != "PASS":
        return {"status": "NOT RUN", "reason": "Offline checks failed"}
    relay = None
    try:
        with tempfile.TemporaryDirectory(prefix="ds_live_") as directory, Relay(provider) as relay:
            failure = run_agent(sandbox, Path(directory), relay)
    except subprocess.TimeoutExpired:
        failure = "Live verification timed out"
    except (OSError, ValueError, http.client.HTTPException):
        failure = "Live verification could not complete"
    return {"status": "FAIL" if failure else "PASS", "requests": relay.requests if relay else 0,
            "reason": failure or "Live tool use, generated tests and independent CSV cases passed"}
