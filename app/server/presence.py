"""Presence (Q14): which editors have which page open, shown to the other editors.

Each open editor page reports its active page (POST /api/presence, with a random id of its own)
when it changes and every HEARTBEAT seconds; a page not heard from for EXPIRE seconds is gone.
What others see is a display name and a page path, nothing else, and only for pages that exist on
main: a page someone has only in their own draft is not announced, its name included.

Every editor whose event stream is open gets a `presence` event with the people on other pages
when that list changes (their own pages are left out), at most once a second.
"""

import logging
import threading
import time

log = logging.getLogger("docs-editor")

EXPIRE = 75  # seconds without a heartbeat
EVERY = 1  # seconds between broadcasts at the least: changes in between go out together
RECHECK = 10  # seconds after which a heartbeat without news looks again at which pages are on main
PAGES_PER_ACCOUNT = 8
MAX_PATH = 512


class Presence:
    def __init__(self, events, on_main):
        """`on_main() -> container of paths`: the pages on main (only those may be announced)."""
        self.events = events
        self.on_main = on_main
        self._lock = threading.Lock()
        self._sending = threading.Lock()  # one broadcast at a time, so the last one sent is the newest
        self._pages: dict[tuple[str, str], tuple[str, str | None, float]] = {}  # (account, pid) -> (name, path, at)
        self._last: dict[str, list] = {}  # account -> the list it was last sent
        self._sent_at = float("-inf")  # when the last broadcast started
        self._waiting = False  # a broadcast is scheduled
        self._main_paths = (None, 0.0)  # (pages on main, looked up at)

    @staticmethod
    def valid_pid(pid) -> bool:
        return isinstance(pid, str) and 8 <= len(pid) <= 64 and pid.isalnum()

    def update(self, account: str, name: str, pid: str, path: str | None) -> list:
        """Record a page's active document (None: none). Returns what this account sees now."""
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
        return self._view_for(account, self._people())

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
        """Tell the others: at once, or with whatever else changes until EVERY seconds after the
        last time. One broadcast looks at everyone for everyone, so it must not run per change."""
        with self._lock:
            if self._waiting:
                return
            now = time.monotonic()
            wait = min(EVERY, self._sent_at + EVERY - now)
            if wait > 0:
                t = threading.Timer(wait, self._late)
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
        """The pages on main, looked up at most every EVERY seconds."""
        paths, at = self._main_paths
        now = time.monotonic()
        if paths is None or not 0 <= now - at < EVERY:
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
        sends = []
        with self._lock:
            here = {a for a, _ in self._pages}
            for account in here | set(self._last):
                view = self._view_for(account, people)
                if view != self._last.get(account):
                    self._last[account] = view
                    sends.append((account, view))
            for account in [a for a in self._last if a not in here]:
                if not self._last[account]:
                    del self._last[account]
        for account, view in sends:
            self.events.publish(account, "presence", {"people": view})
