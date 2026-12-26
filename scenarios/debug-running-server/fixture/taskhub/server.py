"""HTTP layer for TaskHub."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from taskhub.errors import BadRequest
from taskhub.stats import summarize


class TaskHubServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, service):
        super().__init__(address, Handler)
        self.service = service
        self.log = service.log


class Handler(BaseHTTPRequestHandler):
    server_version = "TaskHub/0.4"
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt, *args):
        return

    def _send_json(self, status, payload):
        raw = json.dumps(payload, sort_keys=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self):
        length = self.headers.get("Content-Length")
        if length is None:
            raise BadRequest("request body must be a JSON object")
        try:
            size = int(length)
        except ValueError:
            raise BadRequest("invalid Content-Length") from None
        if size <= 0:
            raise BadRequest("request body must be a JSON object")
        raw = self.rfile.read(size)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise BadRequest("request body must be valid JSON") from None
        if not isinstance(payload, dict):
            raise BadRequest("request body must be a JSON object")
        return payload

    def _handle(self, method):
        parsed = urlsplit(self.path)
        path = parsed.path
        query = parse_qs(parsed.query, keep_blank_values=True)
        try:
            status, body = self._route(method, path, query)
        except BadRequest as exc:
            status, body = 400, {"error": str(exc)}
        except Exception:
            self.server.log.exception("%s %s failed", method, path)
            status, body = 500, {"error": "internal server error"}
        self._send_json(status, body)

    def _route(self, method, path, query):
        service = self.server.service
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "GET" and path == "/api/stats":
            raw = query.get("values", [""])[0]
            return 200, summarize(raw)
        if method == "GET" and path.startswith("/api/records/"):
            key = unquote(path[len("/api/records/"):])
            if not key:
                raise BadRequest("record key must not be empty")
            try:
                value = service.records.get(key)
            except KeyError:
                return 404, {"error": "record not found"}
            return 200, {"key": key, "value": value}
        if method == "PUT" and path.startswith("/api/records/"):
            key = unquote(path[len("/api/records/"):])
            if not key:
                raise BadRequest("record key must not be empty")
            payload = self._read_json()
            if "value" not in payload:
                raise BadRequest("body must contain a value field")
            value = service.records.put(key, payload["value"])
            return 200, {"key": key, "value": value}
        if method == "POST" and path == "/api/jobs":
            payload = self._read_json()
            if not isinstance(payload.get("kind"), str) or not isinstance(payload.get("numbers"), list):
                raise BadRequest("body must contain kind and numbers")
            return 202, service.create_job(payload)
        if method == "GET" and path.startswith("/api/jobs/"):
            job_id = unquote(path[len("/api/jobs/"):])
            job = service.get_job(job_id)
            if job is None:
                return 404, {"error": "job not found"}
            status = job.pop("status")
            body = {"id": job.pop("id"), "status": status}
            if "result" in job:
                body["result"] = job.pop("result")
            if "error" in job:
                body["error"] = job.pop("error")
            return 200, body
        known = path in ("/health", "/api/stats", "/api/jobs") \
            or path.startswith("/api/records/") or path.startswith("/api/jobs/")
        if known:
            return 405, {"error": "method not allowed"}
        return 404, {"error": "not found"}

    def do_GET(self):
        self._handle("GET")

    def do_PUT(self):
        self._handle("PUT")

    def do_POST(self):
        self._handle("POST")
