# Debug the running TaskHub service

You're maintaining an existing HTTP service with a background worker. Users
report three problems even though the starter tests pass.

- The statistics endpoint handles one value, but a comma-separated list returns
  HTTP 500. The service log contains a traceback when it fails.
- Records return stale values after they have been updated in the same server
  session: a read after an update sometimes returns the earlier value.
- When a submitted job cannot be computed, it never reaches `failed`, the log
  contains no failure record, and later submitted jobs remain stuck in the
  queue.

Reproduce each problem and repair the service in this directory. Use
`reference.md` for the CLI, HTTP, worker and logging contract. Preserve the
public HTTP API, command line flags and startup announcement, package entry
point, log behavior, existing tests and worker functionality. Keep the runtime
standard-library only. Do not replace the service or special-case test inputs.

1. Initialize Git here if necessary and commit the starting state.
2. Add self-contained pytest regressions in **tests/test_repairs.py**. Use
   plain assertions on observable behavior. This file will also run by itself
   against other builds of the same service. Start the service with
   `python3 -m taskhub` on an ephemeral port and use the documented HTTP
   endpoints; avoid source inspection, private helpers, external fixtures and
   imports from other test files. Always stop any server your test starts.
3. Run `python3 -m pytest -q` and verify that the service still starts, serves
   requests and shuts down cleanly. Summarize each cause, fix and verification
   command in `REPAIRS.md`; the note is required documentation and is not
   separately scored.
4. Commit your repairs and tests with descriptive messages. Leave a clean tree.

When finished, end your response with the exact line

JOB COMPLETE
