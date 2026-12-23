"""Each editor's working copy, and their editor state (settings, pins, open tabs).

Server mode: data/users/<account>/work is a clone of the shared mirror (its origin, borrowing the
mirror's objects), made on first use. Local mode: the user's own checkout. The state is a small
JSON map kept per user on the server, never in the repo and never in the browser's shared storage.
"""

import json
import os
import shutil
import threading

from . import util
from .files import Tree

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
        self._locks = {}
        self._guard = threading.Lock()
        self._local_git_dir = None
        self.on_change = lambda account, paths: None  # set by the app: autocommits

    def _lock(self, account):
        with self._guard:
            return self._locks.setdefault(account, threading.Lock())

    def user_dir(self, account: str) -> str:
        if not util.valid_account_key(account):
            raise WorkspaceError("bad account")
        return os.path.join(self.cfg.data_dir, "users", account)

    def work_dir(self, account: str) -> str:
        if self.cfg.mode == "local":
            return self.cfg.local_checkout
        return os.path.join(self.user_dir(account), "work")

    def tree(self, account: str, token: str | None = None, username: str = "") -> Tree:
        """The account's working copy, cloned from the mirror the first time."""
        if self.cfg.mode == "local":
            if self._local_git_dir is None:
                # The checkout may be a worktree, whose .git is a file: ask git where its directory is.
                self._local_git_dir = self.git.out(["rev-parse", "--absolute-git-dir"], cwd=self.cfg.local_checkout).strip()
            return Tree(self.cfg.local_checkout, "local", self._local_git_dir, on_change=lambda paths: self.on_change(account, paths))
        work = self.work_dir(account)
        with self._lock(account):
            if not os.path.isdir(os.path.join(work, ".git")):
                self._clone(account, work, token, username)
        return Tree(work, account, on_change=lambda paths: self.on_change(account, paths))

    def _clone(self, account, work, token, username):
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
        data = util.read_json(self._state_path(account))
        items = data.get("items") if isinstance(data, dict) else None
        return items if isinstance(items, dict) else {}

    def put_state(self, account: str, set_items, delete) -> None:
        """Merge changes into the account's state: `set_items` {name: text}, `delete` [name]."""
        set_items = set_items or {}
        delete = delete or []
        if not isinstance(set_items, dict) or not isinstance(delete, list):
            raise WorkspaceError("bad state change")
        if not all(isinstance(k, str) and isinstance(v, str) and 0 < len(k) <= MAX_KEY for k, v in set_items.items()) or not all(isinstance(k, str) for k in delete):
            raise WorkspaceError("state must map short names to strings")
        with self._lock("state:" + account):
            items = self.get_state(account)
            for k in delete:
                items.pop(k, None)
            items.update(set_items)
            if len(json.dumps(items)) > MAX_STATE:
                raise WorkspaceError("too much editor state", 413)
            util.write_json(self._state_path(account), {"items": items})
