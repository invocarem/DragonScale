"""In-memory record storage with deep-copied values."""

import copy
import threading


class RecordStore:
    def __init__(self):
        self._records = {}
        self._cache = {}
        self._lock = threading.Lock()

    def put(self, key, value):
        with self._lock:
            stored = copy.deepcopy(value)
            self._records[key] = stored
            return copy.deepcopy(stored)

    def get(self, key):
        with self._lock:
            if key not in self._cache:
                if key not in self._records:
                    raise KeyError(key)
                self._cache[key] = copy.deepcopy(self._records[key])
            return copy.deepcopy(self._cache[key])
