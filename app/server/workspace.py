"""Each editor's working copy, and their editor state (settings, pins, open tabs).

Server mode: data/users/<account>/work is a clone of the shared mirror (its origin, borrowing the
mirror's objects), made on first use. Local mode: the user's own checkout. The state is a small
JSON map kept per user on the server, never in the repo and never in the browser's shared storage.
"""

import hashlib
import json
import os
import shutil
import threading

from . import util
from .files import Tree
from .locks import lock_at

MAX_STATE = 2 << 20
MAX_KEY = 200


class WorkspaceError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


class Workspaces:
    def __init__(self, cfg, git, mirror):
        self.cfg = cfg
        self.git = git
        self.mirror = mirror
        self._state_locks = {}  # account -> the lock for merging into its state file
        self._guard = threading.Lock()
        self._local_git_dir = None
        self.on_change = lambda account, paths: None  # set by the app: autocommits
        self.mine = lambda account: True  # with several workers: whether the account belongs to this one

    def must_be_mine(self, account: str) -> None:
        """An account's files are only ever touched by the worker it belongs to. Requests are sent to
        that one, so this never fails; if it did, nobody's files would be opened."""
        if not self.mine(account):
            raise RuntimeError("the files of an account that belongs to another worker")

    def lock(self, account: str):
        """The one lock of an account's working copy: file writes, git commands, making it and
        removing it never interleave, not with an admin command in another process either."""
        if self.cfg.mode == "local":  # the data folder is shared by every checkout you open
            name = "local-" + hashlib.sha256(os.path.realpath(self.cfg.local_checkout).encode()).hexdigest()[:16]
        elif util.valid_account_key(account):
            name = "copy-" + account
        else:
            raise WorkspaceError("bad account")
        return lock_at(self.cfg.lock_path(name), reentrant=True)

    def user_dir(self, account: str) -> str:
        if not util.valid_account_key(account):
            raise WorkspaceError("bad account")
        return os.path.join(self.cfg.data_dir, "users", account)

    def work_dir(self, account: str) -> str:
        if self.cfg.mode == "local":
            return self.cfg.local_checkout
        return os.path.join(self.user_dir(account), "work")

    def tree(self, account: str, token=lambda: None, username: str = "") -> Tree:
        """The account's working copy, cloned from the mirror the first time. `token()`: the host token
        for that. It is only asked for then, as a login at the host may have to be renewed for it."""
        self.must_be_mine(account)
        if self.cfg.mode == "local":
            if self._local_git_dir is None:
                # The checkout may be a worktree, whose .git is a file: ask git where its directory is.
                self._local_git_dir = self.git.out(["rev-parse", "--absolute-git-dir"], cwd=self.cfg.local_checkout).strip()
            return Tree(self.cfg.local_checkout, self.lock(account), self._local_git_dir, on_change=lambda paths: self.on_change(account, paths))
        work = self.work_dir(account)
        lock = self.lock(account)
        if not os.path.isdir(os.path.join(work, ".git")):  # it appears complete, by a rename
            self._check_registered(account)
            with lock:
                if not os.path.isdir(os.path.join(work, ".git")):
                    self._check_registered(account)
                    self._clone(account, work, token, username)
                    lock.changed()  # another copy than the one before, if there was one
        return Tree(work, lock, on_change=lambda paths: self.on_change(account, paths))

    def _check_registered(self, account: str) -> None:
        """A request on its way while the person was removed must not bring their copy back."""
        if not os.path.exists(os.path.join(self.cfg.secrets_dir, "registered", account)):
            raise WorkspaceError("log in again", 401)

    def _clone(self, account, work, token, username):
        token = token()
        if self.cfg.token_host and not token:
            raise WorkspaceError("log in again: your host token is needed to set up your copy", 401)
        try:
            self.mirror.refresh(token, username)
        except Exception as e:
            raise WorkspaceError(f"could not fetch the repository: {e}", 502) from None
        util.ensure_dir(self.user_dir(account))
        tmp = work + ".cloning"
        if os.path.exists(tmp):
            shutil.rmtree(tmp)
        args = ["clone", "-q", "--shared"]
        if self.mirror.head():
            args += ["-b", self.cfg.branch]
        self.git.run(args + ["--", self.mirror.dir, tmp])
        for k, v in (("core.symlinks", "false"), ("core.hooksPath", "/dev/null"), ("core.protectHFS", "true"),
                     ("core.protectNTFS", "true"), ("core.fsmonitor", "false"), ("gc.auto", "0")):
            self.git.run(["config", k, v], cwd=tmp)
        if not self.mirror.head():
            self.git.run(["symbolic-ref", "HEAD", f"refs/heads/{self.cfg.branch}"], cwd=tmp)
        os.rename(tmp, work)

    # ---- per-user editor state ----------------------------------------------------------------

    def _state_path(self, account: str) -> str:
        if self.cfg.mode == "local":
            return os.path.join(self.cfg.data_dir, "local-state.json")
        return os.path.join(self.user_dir(account), "state.json")

    def get_state(self, account: str) -> dict:
        self.must_be_mine(account)
        data = util.read_json(self._state_path(account))
        items = data.get("items") if isinstance(data, dict) else None
        return items if isinstance(items, dict) else {}

    def put_state(self, account: str, set_items, delete) -> None:
        """Merge changes into the account's state: `set_items` {name: text}, `delete` [name]."""
        self.must_be_mine(account)
        set_items = set_items or {}
        delete = delete or []
        if not isinstance(set_items, dict) or not isinstance(delete, list):
            raise WorkspaceError("bad state change")
        if not all(isinstance(k, str) and isinstance(v, str) and 0 < len(k) <= MAX_KEY for k, v in set_items.items()) or not all(isinstance(k, str) for k in delete):
            raise WorkspaceError("state must map short names to strings")
        with self._guard:
            lock = self._state_locks.setdefault(account, threading.Lock())
        with lock:
            items = self.get_state(account)
            for k in delete:
                items.pop(k, None)
            items.update(set_items)
            if len(json.dumps(items)) > MAX_STATE:
                raise WorkspaceError("too much editor state", 413)
            util.write_json(self._state_path(account), {"items": items})
