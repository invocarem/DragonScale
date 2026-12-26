"""Service state shared by the HTTP handlers and the background worker."""

import copy
import threading

from taskhub.store import RecordStore
from taskhub.worker import Worker


class TaskHubService:
    def __init__(self, log):
        self.log = log
        self.records = RecordStore()
        self._jobs = {}
        self._jobs_lock = threading.Lock()
        self._next_job = 1
        self.worker = Worker(self._jobs, self._jobs_lock, log)

    def start(self):
        self.worker.start()

    def stop(self):
        self.worker.stop()

    def create_job(self, payload):
        with self._jobs_lock:
            job_id = f"job-{self._next_job}"
            self._next_job += 1
            self._jobs[job_id] = {"id": job_id, "status": "queued"}
        self.worker.submit(job_id, copy.deepcopy(payload))
        return {"id": job_id, "status": "queued"}

    def get_job(self, job_id):
        with self._jobs_lock:
            job = self._jobs.get(job_id)
            return copy.deepcopy(job) if job is not None else None
