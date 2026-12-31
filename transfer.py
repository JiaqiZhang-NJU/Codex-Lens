"""A small bounded cache of page results. Only the client holding a cursor may request its delta."""

from collections import OrderedDict
import secrets
import threading


def changes(before, after, path=()):
    if before == after:
        return []
    if (
        isinstance(before, dict)
        and isinstance(after, dict)
        and before.keys() == after.keys()
    ):
        result = []
        for key in before:
            if key in ("__proto__", "prototype", "constructor"):
                return [(path, after)]
            result.extend(changes(before[key], after[key], path + (key,)))
        return result
    if isinstance(before, list) and isinstance(after, list):
        if len(before) == len(after):
            return [
                part
                for i, (a, b) in enumerate(zip(before, after))
                if a != b
                for part in changes(a, b, path + (i,))
            ]
        if len(after) > len(before) and after[: len(before)] == before:
            return [(path, after[len(before) :], "append")]
    return [(path, after)]


class Pages:
    def __init__(self):
        self.history = OrderedDict()
        self.tabs = OrderedDict()
        self.lock = threading.Lock()

    def clear(self):
        with self.lock:
            self.history.clear()
            self.tabs.clear()

    def response(self, body, previous=None, client=None):
        token = secrets.token_urlsafe(14)
        if not isinstance(previous, str):
            previous = None
        with self.lock:
            if isinstance(client, str) and 1 <= len(client) <= 64:
                seen, prior = self.tabs.pop(client, (None, None))
                old = prior if seen == previous else None
                self.tabs[client] = (token, body)
                while len(self.tabs) > 8:
                    self.tabs.popitem(last=False)
            else:
                old = self.history.pop(previous, None)
                self.history[token] = body
                while len(self.history) > 4:
                    self.history.popitem(last=False)
        if old is not None:
            diff = changes(old, body)
            return {"token": token, "delta": diff}
        return {"token": token, "full": body}
