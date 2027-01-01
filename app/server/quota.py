"""Per-user disk quotas (plan: Security, Hardening).

What counts is everything kept for one account under data/users/<account>: the working copy, its
own git objects (drafts, autocommits, the stored versions of saved pages; the objects borrowed
from the shared mirror don't count), the trash, and the editor state. Every file and folder counts
ENTRY bytes more than what is in it: an empty one takes room on the disk too. The total is counted by
walking the folder about once a minute, and estimated from the writes and deletions in between; before
a write is refused it is counted again.

git keeps what was there before, so a write costs room also when the file stays as large as it was: a
page's every saved version is stored. A write over the limit is refused (507). One that doesn't make
its file larger has TIDY more, so that someone who hits the limit can still tidy up, but not
go on for ever. Deleting, and moving to the trash, always work. Room taken by old versions comes back
by itself: an account that is nearly full (`crowded`) gets git's housekeeping more often, which then
keeps less (gitcore.maintain).
"""

import math
import os
import threading
import time

ENTRY = 1024  # bytes a file or folder counts for by being there
RECOUNT = 60  # seconds a counted total is trusted for (plus the writes since)
TIDY = 0.1  # part of the limit that writes which make nothing larger may go over it
CROWDED = 0.8  # part of the limit from which on old versions are cleared early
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
        self._meanwhile = {}  # account -> bytes written while it is being counted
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
        with self._lock:
            self._meanwhile[account] = 0
        try:
            used = folder_size(self.dir_for(account))
            with self._lock:  # what was written during the walk may have been missed: counted on top
                used += self._meanwhile.get(account, 0)
                self._used[account] = (used, time.monotonic())
            return used
        finally:
            with self._lock:
                self._counting.discard(account)
                self._meanwhile.pop(account, None)

    def take(self, account: str, cost: int, tidying: bool = False) -> None:
        """Take `cost` bytes of the account's room before they are written, or raise QuotaError. Taken
        at once, so that many writes together can't all use the same room; note(-cost) gives it back
        when nothing was written. `tidying`: the write makes nothing larger."""
        if not self.on:
            return
        self.usage(account)
        most = self.limit * (1 + TIDY) if tidying else self.limit
        if self._take(account, cost, most):
            return
        if self._age(account) >= REFUSE:  # the total is partly an estimate: not on that alone
            self._count(account)
            if self._take(account, cost, most):
                return
        raise QuotaError(f"Your copy of the repository has reached its {self.limit // (1 << 20)} MB limit. "
                         "Delete pages or pictures you no longer need (and empty the trash), and publish what is done. "
                         "Room taken by earlier versions comes back within two hours. Or ask the server's admin for more.")

    def _take(self, account: str, cost: int, most: float) -> bool:
        with self._lock:
            if cost >= 0 and self._used.get(account, (0, 0))[0] + cost > most:
                return False
            self._add(account, cost)
            return True

    def recount(self, account: str) -> None:
        """Count again, if it was counted before: housekeeping just made room."""
        if self.known(account) is not None:
            self._count(account)

    def crowded(self, account: str) -> bool:
        return self.on and (self.known(account) or 0) >= self.limit * CROWDED

    def _age(self, account: str) -> float:
        with self._lock:
            return time.monotonic() - self._used.get(account, (0, -math.inf))[1]

    def note(self, account: str, delta: int) -> None:
        """A write or a deletion changed the total by about `delta` bytes (until the next count)."""
        with self._lock:
            self._add(account, delta)

    def _add(self, account: str, delta: int) -> None:
        if account in self._used:
            used, at = self._used[account]
            self._used[account] = (max(0, used + delta), at)
        if delta > 0 and account in self._meanwhile:
            self._meanwhile[account] += delta

    def forget(self, account: str) -> None:
        with self._lock:
            self._used.pop(account, None)
