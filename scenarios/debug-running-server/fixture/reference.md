# TaskHub — Service Reference

TaskHub is a small in-memory HTTP service with a background job worker. It is
written in Python 3.11+ and uses only the standard library. This document is
the authoritative contract for the CLI, the HTTP API, the background worker,
logging and shutdown behavior.

## 1. Package and runtime

- The package is imported as `taskhub` and is started with `python3 -m taskhub`.
- Store data in memory only. Do not add a database, third-party dependency or
  network access outside the HTTP listener.
- The HTTP server must handle concurrent requests without corrupting shared
  state.

## 2. Command line and lifecycle

```
python3 -m taskhub [--host HOST] [--port PORT] [--log-file PATH]
```

- Defaults: `--host 127.0.0.1`, `--port 8000`, no log file.
- `--port 0` asks the operating system for an ephemeral port. This is the
  normal way tests start an isolated server.
- After the socket is bound and the worker has started, print exactly one
  startup announcement to standard output and flush it:

  ```
  LISTENING http://<host>:<port>
  ```

  Tests locate the port from this line. Startup must not print a traceback or
  exit nonzero.
- `--log-file PATH` directs service log records to `PATH`. Without it, log
  records go to standard error. Log records must be flushed so a reader can
  observe completed and failed jobs while the server is still running.
- On `SIGTERM` or `SIGINT`, stop accepting requests, shut the worker down,
  flush/close logging and exit with status `0` within 5 seconds.
- No background process may outlive the server. If the implementation uses a
  child process for the worker, it must be terminated with the server.

## 3. HTTP conventions

- Every response has `Content-Type: application/json` and a valid JSON object
  body with a matching `Content-Length`.
- Successful endpoints use status `200`, except `POST /api/jobs`, which returns
  `202`.
- Errors are JSON objects with a non-empty string in `error`:
  - `400` for malformed requests or invalid query/path input;
  - `404` for an unknown route, record or job;
  - `405` for a known route used with an unsupported method;
  - `500` only for an unexpected internal failure. Unexpected exceptions must
    be written to the service log with a traceback. They must not terminate
    the server.
- Path components are URL-decoded. Keys and job IDs are compared as exact
  strings.

## 4. Endpoints

### 4.1 `GET /health`

Returns `200` with:

```json
{"status": "ok"}
```

### 4.2 `GET /api/stats?values=<csv>`

`values` is a comma-separated list of decimal numbers. Optional surrounding
whitespace in each field is allowed. Returns `200` with the numeric count,
sum and mean:

```json
{"count": 3, "sum": 6.0, "mean": 2.0}
```

`count` is an integer. `sum` and `mean` are numeric and compare equal by
value to the mathematical result. A single value returns that value as sum and
mean with count `1`.

A missing, empty or unparsable `values` parameter returns `400` with an error
object. It must not return `500`.

### 4.3 Records: `PUT /api/records/<key>` and `GET /api/records/<key>`

`PUT` accepts a JSON object containing a `value` field. The value may be any
valid JSON value (object, array, string, number, boolean or null).

- Returns `200` with `{"key": "<key>", "value": <stored value>}`.
- Replaces any previous value for that key.
- Values are stored independently: later mutation of request or response
  objects cannot change stored state. All supported JSON values round-trip
  exactly.

`GET` returns `200` with `{"key": "<key>", "value": <current value>}`.

- A key that has never been written returns `404` with an error object.
- A `PUT` is visible to every subsequent `GET` in the same server. A read after
  an update must never return an earlier cached value, whether the same key is
  accessed again or another key is used.
- A missing/empty key returns `400`.
- `PUT` without a JSON object or without a `value` field returns `400`.

### 4.4 Jobs: `POST /api/jobs` and `GET /api/jobs/<id>`

`POST /api/jobs` accepts a JSON object with:

- `kind`: a string;
- `numbers`: a list.

Shape validation at the HTTP boundary checks only that these fields have those
types. Semantic validation happens in the worker, so a syntactically valid job
may still fail asynchronously.

A valid envelope returns `202` with:

```json
{"id": "<job id>", "status": "queued"}
```

Job IDs are opaque unique non-empty strings. Jobs are processed in submission
order by the background worker.

`GET /api/jobs/<id>` returns `200` with:

- `id` and `status`; `status` is `queued`, `done` or `failed`;
- `result` when `status` is `done`;
- `error` when `status` is `failed`.

An unknown job ID returns `404`. A malformed job envelope returns `400`.

## 5. Worker and logging behavior

The worker currently supports `kind == "sum"` over `numbers`. Each entry of
`numbers` is converted with `float`; the job result is the numeric sum.

Worker completion is asynchronous; on a normal test machine a job reaches
`done` or `failed` within 3 seconds.

If computing a job raises an exception (for example an unsupported `kind` or a
non-numeric entry):

- set that job's status to `failed` and set `error` to a non-empty string in the
  form `<ExceptionType>: <message>`;
- write an error log record whose message contains
  `job <id> failed: <ExceptionType>: <message>`;
- keep consuming later queued jobs. One bad job must not stop or stall the
  worker.

Successful jobs set `status` to `done`, store `result`, and write an info log
record whose message contains `job <id> done: <result>`. Log lines may carry a
timestamp/level prefix. The worker must start before the startup announcement
and stop on shutdown.

## 6. Preserved behavior

- Keep the package importable as `taskhub` and the command
  `python3 -m taskhub` working with the flags above.
- Keep `tests/test_contract.py` unchanged and passing. It is copied by the
  grader and is also run against the submitted project.
- Keep the stdlib-only runtime and the JSON HTTP shapes above.
- Do not special-case test inputs or delete the background worker.
- Run the visible suite from the project root with `python3 -m pytest -q`.

Regression tests in `tests/test_repairs.py` should use the documented CLI and
HTTP contract, be self-contained, and clean up any server they start so no
process remains after the suite.
