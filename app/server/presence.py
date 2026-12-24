"""Presence (Q14): which editors have which page open, shown to the other editors.

Each open editor page reports its active page (POST /api/presence, with a random id of its own)
when it changes and every HEARTBEAT seconds; a page not heard from for EXPIRE seconds is gone.
What others see is a display name and a page path, nothing else, and only for pages that exist on
main: a page someone has only in their own draft is not announced, its name included.

The list has a number that goes up by one with every change, at most once
every `presence_interval` seconds. Every editor
whose event stream is open gets a `presence` event with that number and what changed since the one
before: {n, add, gone}, their own pages left out. The whole list goes only to a page that asks with
another number than the current one (a page just opened, or one that missed an event): sent to
everyone on every change, it would grow with the square of the number of people.
"""

import json
import logging
import threading
import time

from .events import Shared

log = logging.getLogger("docs-editor")

EXPIRE = 75  # seconds without a heartbeat
MAIN_FOR = 1  # seconds the pages on main are remembered
BATCH = 20  # editors told at once, then a PAUSE: every stream is a thread, and all of them woken together
PAUSE = 0.02  # hold up everyone else's requests (a thousand editors hear it within a second)
RECHECK = 10  # seconds after which a heartbeat without news looks again at which pages are on main
PAGES_PER_ACCOUNT = 8
MAX_PATH = 512


class Presence:
    def __init__(self, events, on_main, every: float):
        """`on_main() -> container of paths`: the pages on main (only those may be announced).
        `every`: seconds between broadcasts at the least; changes in between go out together."""
        self.every = every
        self.events = events
        self.on_main = on_main
        self._lock = threading.Lock()
        self._sending = threading.Lock()  # one broadcast at a time, so the last one sent is the newest
        self._pages: dict[tuple[str, str], tuple[str, str | None, float]] = {}  # (account, pid) -> (name, path, at)
        self._shown: list[tuple[str, str, str]] = []  # (path, name, account), sorted: what everyone was told
        self._n = int(time.time() * 1000)  # its number; not from 0, so that one from before a restart is never current
        self._sent_at = float("-inf")  # when the last broadcast started
        self._waiting = False  # a broadcast is scheduled
        self._main_paths = (None, 0.0)  # (pages on main, looked up at)

    @staticmethod
    def valid_pid(pid) -> bool:
        return isinstance(pid, str) and 8 <= len(pid) <= 64 and pid.isalnum()

    def update(self, account: str, name: str, pid: str, path: str | None, have: int | None = None) -> dict:
        """Record a page's active document (None: none). Returns {n, people}: what this account sees,
        without `people` when the page has that already (`have`: the number it is at)."""
        now = time.monotonic()
        with self._lock:
            before = self._pages.get((account, pid))
            self._pages[(account, pid)] = (name, path, now)
            mine = sorted((at, k) for k, (_, _, at) in self._pages.items() if k[0] == account)
            for _, k in mine[:-PAGES_PER_ACCOUNT]:
                del self._pages[k]
            # A heartbeat that says nothing new only matters because main may have changed since.
            news = before is None or before[:2] != (name, path) or now - self._sent_at >= RECHECK
        if news:
            self._changed()
        with self._lock:
            n, shown = self._n, self._shown
        return {"n": n} if have == n else {"n": n, "people": self._view_for(account, shown)}

    def leave(self, account: str, pid: str | None = None) -> None:
        with self._lock:
            for k in [k for k in self._pages if k[0] == account and (pid is None or k[1] == pid)]:
                del self._pages[k]
        self._changed()

    def prune(self) -> None:
        cut = time.monotonic() - EXPIRE
        with self._lock:
            gone = [k for k, (_, _, at) in self._pages.items() if at < cut]
            for k in gone:
                del self._pages[k]
        if gone:
            self._changed()

    def _changed(self) -> None:
        """Tell the others: now, or with whatever else changes until `every` seconds after the
        last time. One broadcast looks at everyone for everyone, so it must not run per change."""
        with self._lock:
            if self._waiting:
                return
            now = time.monotonic()
            wait = min(self.every, self._sent_at + self.every - now)
            # To many people it takes a moment: not in the request that brought the change.
            if wait > 0 or len(self._pages) > BATCH:
                t = threading.Timer(max(wait, 0), self._late)
                t.daemon = True
                t.start()
                self._waiting = True  # only once it runs: a thread that can't start must not end all updates
                return
            self._sent_at = now
        self._broadcast()

    def _late(self) -> None:
        with self._lock:
            self._waiting = False
            self._sent_at = time.monotonic()
        try:
            self._broadcast()
        except Exception as e:  # nobody's request: the next change tries again
            log.warning("presence update failed: %s", e.__class__.__name__)

    def _main(self):
        """The pages on main, looked up at most every MAIN_FOR seconds."""
        paths, at = self._main_paths
        now = time.monotonic()
        if paths is None or not 0 <= now - at < MAIN_FOR:
            paths = self.on_main()
            self._main_paths = (paths, now)
        return paths

    def _people(self) -> list[tuple[str, str, str]]:
        """(path, name, account) of every page open and on main, sorted."""
        with self._lock:
            pages = {(path, account): name for (account, _), (name, path, _) in self._pages.items() if path}
        if not pages:
            return []
        main = self._main()  # outside the lock: it may read the index
        return sorted((path, name, account) for (path, account), name in pages.items() if path in main)

    @staticmethod
    def _view_for(account: str, people) -> list:
        return [{"name": name, "path": path} for path, name, acct in people if acct != account]

    def _broadcast(self) -> None:
        with self._sending:
            self._broadcast_now()

    def _broadcast_now(self) -> None:
        people = self._people()
        with self._lock:
            if people == self._shown:
                return
            now, was = set(people), set(self._shown)
            add, gone = sorted(now - was), sorted(was - now)
            self._shown = people
            self._n = n = self._n + 1
            here = {a for a, _ in self._pages}
        add, gone = _Part(add), _Part(gone)
        everyone = self._event(n, add, gone, None)  # the others hear it without their own part, but still the number
        for i, account in enumerate(here):
            if i and i % BATCH == 0:
                time.sleep(PAUSE)
            self.events.publish(account, "presence", self._event(n, add, gone, account) if account in add.at or account in gone.at else everyone)

    @staticmethod
    def _event(n: int, add: "_Part", gone: "_Part", account: str | None) -> Shared:
        (a, a_text), (g, g_text) = add.without(account), gone.without(account)
        return Shared({"n": n, "add": a, "gone": g}, _written(n, a_text, g_text))


def _written(n: int, add: str, gone: str) -> bytes:
    return f'event: presence\ndata: {{"n": {n}, "add": [{add}], "gone": [{gone}]}}\n\n'.encode("utf-8")


class _Part:
    """People in an event, each written out once. After a restart everyone is in it and everyone
    gets it without themselves: written out for each of them, that grows with the square."""

    def __init__(self, people):
        self.views = Presence._view_for("", people)
        self.texts = [json.dumps(v, ensure_ascii=False) for v in self.views]
        self.at: dict[str, list[int]] = {}  # account -> where it is
        for i, (_, _, account) in enumerate(people):
            self.at.setdefault(account, []).append(i)

    def without(self, account: str | None) -> tuple[list, str]:
        views, texts = self.views[:], self.texts[:]
        for i in reversed(self.at.get(account, ())):
            del views[i], texts[i]
        return views, ", ".join(texts)
