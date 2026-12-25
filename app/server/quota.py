"""Per-user disk quotas (plan: Security, Hardening).

What counts is everything kept for one account under data/users/<account>: the working copy, its
own git objects (drafts, autocommits, the stored versions of saved pages; the objects borrowed
from the shared mirror don't count), the trash, and the editor state. Every file and folder counts
ENTRY bytes more than what is in it: an empty one takes room on the disk too. The total is counted by
walking the folder about once a minute, and estimated from the writes and deletions in between; before
a write is refused it is counted again.

A write that makes a file larger is refused (507) once the account is over its limit. A write that
keeps a file the same size or makes it smaller always goes through, and so do deleting and moving:
someone who hits the limit can always tidy up.
"""

import math
import os
import threading
import time

ENTRY = 1024  # bytes a file or folder counts for by being there
RECOUNT = 60  # seconds a counted total is trusted for (plus the writes since)
REFUSE = 5  # the same for saying no: someone may just have made room


class QuotaError(Exception):
    status = 507


def folder_size(path: str) -> int:
    """Bytes in the files under `path`, and ENTRY for each file and folder. Links are not followed; a
    file gone meanwhile counts 0."""
    total = 0
    stack = [path]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    total += ENTRY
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

    def known(self, account: str) -> int | None:
        """What usage() last found, without counting. None: not counted since the server started."""
        with self._lock:
            return self._used[account][0] if account in self._used else None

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
        over = self.usage(account) + new - old > self.limit
        if over and self._age(account) >= REFUSE:  # the total is partly an estimate: not on that alone
            over = self._count(account) + new - old > self.limit
        if over:
            raise QuotaError(f"Your copy of the repository has reached its {self.limit // (1 << 20)} MB limit. "
                             "Delete pages or pictures you no longer need (and empty the trash), or ask the server's admin for more room.")

    def _age(self, account: str) -> float:
        with self._lock:
            return time.monotonic() - self._used.get(account, (0, -math.inf))[1]

    def note(self, account: str, delta: int) -> None:
        """A write or a deletion changed the total by about `delta` bytes (until the next count)."""
        with self._lock:
            if account in self._used:
                used, at = self._used[account]
                self._used[account] = (max(0, used + delta), at)

    def forget(self, account: str) -> None:
        with self._lock:
            self._used.pop(account, None)
