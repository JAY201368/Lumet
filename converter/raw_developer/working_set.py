"""Bounded shared results. Unrelated RAW files can decode in parallel."""
from collections import OrderedDict
from concurrent.futures import Future
from threading import Condition, Lock
from contextlib import contextmanager


class WorkingSet:
    def __init__(self, limit):
        self.limit = limit
        self.lock = Lock()
        self.values = OrderedDict()
        self.pending = {}

    def get(self, key):
        with self.lock:
            if key in self.values:
                self.values.move_to_end(key)
                return self.values[key]

    def clear(self):
        with self.lock:
            self.values.clear()

    def put(self, key, value):
        with self.lock:
            self.values[key] = value
            self.values.move_to_end(key)
            if len(self.values) > self.limit:
                self.values.popitem(last=False)
        return value

    def load(self, key, build):
        with self.lock:
            if key in self.values:
                self.values.move_to_end(key)
                return self.values[key]
            owner = key not in self.pending
            if owner:
                self.pending[key] = Future()
            job = self.pending[key]
        if not owner:
            return job.result()
        try:
            value = self.put(key, build())
            job.set_result(value)
            return value
        except BaseException as exc:
            job.set_exception(exc)
            raise
        finally:
            with self.lock:
                del self.pending[key]


class DecodeSlots:
    """Give requested full previews priority over thumbnail and speculative work."""
    def __init__(self, count=2):
        self.condition = Condition()
        self.free = count
        self.waiting = 0

    @contextmanager
    def take(self, foreground=True):
        with self.condition:
            self.waiting += int(foreground)
            try:
                self.condition.wait_for(lambda: self.free and (foreground or not self.waiting))
                self.free -= 1
            finally:
                self.waiting -= int(foreground)
        try:
            yield
        finally:
            with self.condition:
                self.free += 1
                self.condition.notify_all()
