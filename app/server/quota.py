"""Per-user disk quotas (plan: Security, Hardening).

What counts is everything kept for one account under data/users/<account>: the working copy, its
own git objects (drafts, autocommits, the stored versions of saved pages; the objects borrowed
from the shared mirror don't count), the trash, and the editor state. The total is counted by
walking the folder at most once a minute, and estimated from the writes in between.

A write that makes a file larger is refused (507) once the account is over its limit. A write that
keeps a file the same size or makes it smaller always goes through, and so do deleting and moving:
someone who hits the limit can always tidy up.
"""

import os
import threading
import time

RECOUNT = 60  # seconds a counted total is trusted for (plus the writes since)


class QuotaError(Exception):
    status = 507


def folder_size(path: str) -> int:
    """Bytes in the files under `path`. Links are not followed; a file gone meanwhile counts 0."""
    total = 0
    stack = [path]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


class Quota:
    def __init__(self, limit_bytes: int, dir_for):
        self.limit = limit_bytes
        self.dir_for = dir_for  # account -> the folder that counts
        self._used = {}  # account -> (bytes, counted at)
        self._counting = set()  # accounts being counted again in the background
        self._lock = threading.Lock()

    @property
    def on(self) -> bool:
        return self.limit > 0

    def usage(self, account: str) -> int:
        """The last count plus the writes since. Only an account's first count is made while a
        save waits: later ones (a walk over every file, git's included) run in the background, so a
        busy server never holds a save up behind thousands of file calls."""
        with self._lock:
            used, at = self._used.get(account, (0, None))
            if at is not None:
                if time.monotonic() - at >= RECOUNT and account not in self._counting:
                    self._counting.add(account)
                    threading.Thread(target=self._count, args=(account,), name="quota-count", daemon=True).start()
                return used
            self._counting.add(account)
        return self._count(account)

    def _count(self, account: str) -> int:
        try:
            used = folder_size(self.dir_for(account))
            with self._lock:
                self._used[account] = (used, time.monotonic())
            return used
        finally:
            with self._lock:
                self._counting.discard(account)

    def check(self, account: str, old: int, new: int) -> None:
        """Raise QuotaError if replacing `old` bytes by `new` would take the account past its limit."""
        if not self.on or new <= old:
            return
        if self.usage(account) + new - old > self.limit:
            raise QuotaError(f"Your copy of the repository has reached its {self.limit // (1 << 20)} MB limit. "
                             "Delete pages or pictures you no longer need (and empty the trash), or ask the server's admin for more room.")

    def note(self, account: str, delta: int) -> None:
        """A write changed the total by about `delta` bytes (until the next count)."""
        with self._lock:
            if account in self._used:
                used, at = self._used[account]
                self._used[account] = (max(0, used + delta), at)

    def forget(self, account: str) -> None:
        with self._lock:
            self._used.pop(account, None)
