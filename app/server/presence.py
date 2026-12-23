"""Presence (Q14): which editors have which page open, shown to the other editors.

Each open editor page reports its active page (POST /api/presence, with a random id of its own)
when it changes and every HEARTBEAT seconds; a page not heard from for EXPIRE seconds is gone.
What others see is a display name and a page path, nothing else, and only for pages that exist on
main: a page someone has only in their own draft is not announced, its name included.

Every editor whose event stream is open gets a `presence` event with the people on other pages
when that list changes (their own pages are left out).
"""

import threading
import time

EXPIRE = 75  # seconds without a heartbeat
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

    @staticmethod
    def valid_pid(pid) -> bool:
        return isinstance(pid, str) and 8 <= len(pid) <= 64 and pid.isalnum()

    def update(self, account: str, name: str, pid: str, path: str | None) -> list:
        """Record a page's active document (None: none). Returns what this account sees now."""
        now = time.monotonic()
        with self._lock:
            self._pages[(account, pid)] = (name, path, now)
            mine = sorted((at, k) for k, (_, _, at) in self._pages.items() if k[0] == account)
            for _, k in mine[:-PAGES_PER_ACCOUNT]:
                del self._pages[k]
        self._broadcast()
        with self._lock:
            return list(self._last.get(account, []))

    def leave(self, account: str, pid: str | None = None) -> None:
        with self._lock:
            for k in [k for k in self._pages if k[0] == account and (pid is None or k[1] == pid)]:
                del self._pages[k]
        self._broadcast()

    def prune(self) -> None:
        cut = time.monotonic() - EXPIRE
        with self._lock:
            gone = [k for k, (_, _, at) in self._pages.items() if at < cut]
            for k in gone:
                del self._pages[k]
        if gone:
            self._broadcast()

    def _visible(self) -> dict[str, tuple[str, set]]:
        """account -> (name, paths open on main)."""
        out: dict[str, tuple[str, set]] = {}
        for (account, _), (name, path, _) in self._pages.items():
            entry = out.setdefault(account, (name, set()))
            if path:
                entry[1].add(path)
        return out

    @staticmethod
    def _view_for(account: str, visible) -> list:
        people = [{"name": name, "path": p} for acct, (name, paths) in visible.items() if acct != account for p in sorted(paths)]
        return sorted(people, key=lambda x: (x["path"], x["name"]))

    def _broadcast(self) -> None:
        with self._sending:
            self._broadcast_now()

    def _broadcast_now(self) -> None:
        with self._lock:
            visible = self._visible()
        # Only pages on main are announced (looked up outside the lock: it may read the index).
        if any(paths for _, paths in visible.values()):
            main = self.on_main()
            for _, paths in visible.values():
                paths.intersection_update(p for p in list(paths) if p in main)
        sends = []
        with self._lock:
            for account in {a for a, _ in self._pages} | set(self._last):
                view = self._view_for(account, visible)
                if view != self._last.get(account):
                    self._last[account] = view
                    sends.append((account, view))
            for account in [a for a in self._last if a not in {k[0] for k in self._pages}]:
                if not self._last[account]:
                    del self._last[account]
        for account, view in sends:
            self.events.publish(account, "presence", {"people": view})
