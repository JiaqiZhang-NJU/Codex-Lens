"""Short-lived, bounded WAL read transactions for one open details dialog."""

from collections import OrderedDict
from contextlib import contextmanager
import secrets
import threading
from time import monotonic

from reports import Report, integer


class Expired(Exception):
    pass


class Snapshots:
    def __init__(self, limit=8, ttl=300):
        self.limit, self.ttl = limit, ttl
        self.open = OrderedDict()
        self.lock = threading.RLock()

    def release(self, token):
        with self.lock:
            pair = self.open.pop(token, None)
            if pair:
                pair[1].close()

    def sweep(self, clear=False):
        with self.lock:
            for key, (deadline, _) in list(self.open.items()):
                if clear or deadline <= monotonic():
                    self.release(key)

    @contextmanager
    def reader(self, monitor, action, body):
        token = body.get("snapshot")
        if action != "detail" and token is None:
            report = Report(
                monitor.folder, monitor.settings, monitor.titles, body, monitor.paths
            )
            try:
                yield report
            finally:
                report.close()
            return
        if action not in ("csv", "detail"):
            raise ValueError()
        with self.lock:
            self.sweep()
            if token is None:
                while len(self.open) >= self.limit:
                    self.release(next(iter(self.open)))
                token = secrets.token_urlsafe(20)
                report = Report(
                    monitor.folder,
                    monitor.settings,
                    monitor.titles,
                    body,
                    monitor.paths,
                )
                report.snapshot = token
                self.open[token] = (monotonic() + self.ttl, report)
            else:
                if not isinstance(token, str) or token not in self.open:
                    raise Expired()
                report = self.open[token][1]
                self.open.move_to_end(token)
            try:
                report.page = integer(body.get("page", 1), 1, 100000000)
                yield report
            except Exception:
                self.release(token)
                raise
