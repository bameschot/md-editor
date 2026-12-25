"""Server-Sent Events: each account's open pages get that account's events, and only those.

publish(account, kind, data) puts an event in the queue of every stream the account has open.
There is no way to publish to all accounts: an event always names whose it is.
"""

import json
import queue
import threading

MAX_STREAMS = 4  # per account (S8): a fifth page takes over the oldest page's stream
QUEUE = 100
LAST = ("logout", "replaced")  # after these a stream ends


class Subscription:
    def __init__(self, account: str):
        self.account = account
        self.q = queue.Queue(QUEUE)
        self.lost = False  # an event did not fit: the stream ends, and the page starts over on a new one

    def put(self, kind: str, data) -> None:
        try:
            self.q.put_nowait((kind, data))
        except queue.Full:  # a stalled page: what it shows can no longer be trusted
            self.lost = True

    def end(self, kind: str, data) -> None:
        """The last event, whatever else is waiting."""
        try:
            self.q.put_nowait((kind, data))
        except queue.Full:
            self.q.get_nowait()
            self.q.put_nowait((kind, data))

    def get(self, timeout: float):
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None


class EventBus:
    def __init__(self):
        self._subs: dict[str, list[Subscription]] = {}
        self._lock = threading.Lock()
        self.mine = lambda account: True  # with several workers: whether the account belongs to this one

    def subscribe(self, account: str, sub: Subscription | None = None) -> Subscription:
        """`sub`: one of another kind (workers.LinkSubscription)."""
        if not self.mine(account):
            raise RuntimeError("an event stream of an account that belongs to another worker")
        sub = sub or Subscription(account)
        with self._lock:
            subs = self._subs.setdefault(account, [])
            while len(subs) >= MAX_STREAMS:
                # The newest page wins: reloads open a new stream before the server notices the
                # old one is gone. The oldest is told so and ends (its thread with it).
                subs.pop(0).end("replaced", {})
            subs.append(sub)
            return sub

    def unsubscribe(self, sub: Subscription) -> None:
        with self._lock:
            subs = self._subs.get(sub.account, [])
            if sub in subs:
                subs.remove(sub)
            if not subs:
                self._subs.pop(sub.account, None)

    def listening(self, account: str) -> bool:
        with self._lock:
            return bool(self._subs.get(account))

    def counts(self) -> dict[str, int]:
        """How many pages each account has open."""
        with self._lock:
            return {account: len(subs) for account, subs in self._subs.items()}

    def publish(self, account: str, kind: str, data=None) -> None:
        with self._lock:
            subs = list(self._subs.get(account, []))
        for sub in subs:
            if sub.account == account:  # always so; and never anyone else's, whatever went wrong before
                sub.put(kind, data)


class Shared(dict):
    """Data that is written out already (`encoded`: what encode() would make of it), not again by
    every stream it goes to."""

    def __init__(self, data: dict, encoded: bytes):
        super().__init__(data)
        self.encoded = encoded


def encode(kind: str, data) -> bytes:
    """One SSE message. JSON never holds a raw newline, so one data line is enough."""
    if isinstance(data, Shared):
        return data.encoded
    if not kind.replace("-", "").isalnum():
        raise ValueError("bad event name")
    return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")
