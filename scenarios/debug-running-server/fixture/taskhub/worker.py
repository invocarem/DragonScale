"""Background job execution for TaskHub."""

import queue
import threading


def compute(payload):
    kind = payload.get("kind")
    if kind != "sum":
        raise ValueError(f"unsupported job kind: {kind}")
    numbers = payload.get("numbers")
    if not isinstance(numbers, list):
        raise ValueError("numbers must be a list")
    total = 0.0
    for number in numbers:
        total += float(number)
    return total


class Worker(threading.Thread):
    def __init__(self, jobs, lock, log):
        super().__init__(name="taskhub-worker", daemon=True)
        self._jobs = jobs
        self._lock = lock
        self._log = log
        self._queue = queue.Queue()

    def submit(self, job_id, payload):
        self._queue.put((job_id, payload))

    def stop(self):
        self._queue.put(None)
        self.join(timeout=2)

    def run(self):
        while True:
            item = self._queue.get()
            if item is None:
                self._queue.task_done()
                return
            job_id, payload = item
            try:
                result = compute(payload)
            except Exception:
                return
            self._finish(job_id, result)
            self._queue.task_done()

    def _finish(self, job_id, result):
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job["status"] = "done"
                job["result"] = result
        self._log.info("job %s done: %s", job_id, result)
