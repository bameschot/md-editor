"""The shared mirror of the upstream, and the users file `.docs-editor/users.json` on its main
branch.

The mirror is only ever fetched from upstream (never pushed to by a clone), so nobody's
unpublished commits enter shared storage. The server trusts only the users file as it is on
upstream (via the mirror), never a copy in someone's working copy.

The users file is changed by plumbing in a separate bare repo (data/system.git, borrowing the
mirror's objects), with no working tree: build the new file, commit it on top of upstream main
and push with the acting user's token (or straight to the server-hosted repo). After the push
the mirror is fetched again. Nothing derived from a token is ever written to the file.
"""

import json
import os
import re
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from . import util
from .gitrun import GitError, lost_push_race
from .locks import lock_at

USERS_PATH = ".docs-editor/users.json"
HOSTS = ("github", "gitlab", "gitea", "azure", "server")
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_EMAIL = re.compile(r"^[^@\s<>\"]{1,128}@[^@\s<>\"]{1,125}$")
LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,38}$")
HEAD_FOR = 10  # seconds main's commit is remembered at most, should an admin command fetch it anew
FETCH_EVERY = 30  # seconds between mirror refreshes when nothing forces one


class UsersError(Exception):
    pass


class ProtectedBranch(UsersError):
    """Upstream refused a direct commit to main (branch protection)."""


class ReviewPending(UsersError):
    """Main is protected: the change is in a pull request that waits for a review."""

    def __init__(self, msg: str, url: str = ""):
        super().__init__(msg)
        self.url = url


def clean_text(v, n: int) -> str:
    return "".join(c for c in v if c.isprintable()).strip()[:n] if isinstance(v, str) else ""


def valid_email(v) -> bool:
    return isinstance(v, str) and bool(_EMAIL.fullmatch(v))


@dataclass
class User:
    host: str
    id: str
    login: str
    name: str
    email: str
    registered: int

    @property
    def account(self) -> str:
        return util.account_key(self.host, self.id)

    def record(self) -> dict:
        return {"host": self.host, "id": self.id, "login": self.login, "name": self.name, "email": self.email, "registered": self.registered}


def parse_users(raw: bytes | None) -> list[User]:
    """Valid records only; a malformed record is skipped rather than trusted."""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    out, seen = [], set()
    for r in (data.get("users") if isinstance(data, dict) else None) or []:
        if not isinstance(r, dict):
            continue
        host, ident = r.get("host"), str(r.get("id", ""))
        if host not in HOSTS or not _ID.fullmatch(ident) or (host, ident) in seen:
            continue
        email = r.get("email") if valid_email(r.get("email")) else ""
        login = clean_text(r.get("login"), 100)
        if not login:
            continue
        seen.add((host, ident))
        reg = r.get("registered")
        out.append(User(host, ident, login, clean_text(r.get("name"), 200) or login, email, reg if isinstance(reg, int) and not isinstance(reg, bool) else 0))
    return out


def dump_users(users: list[User]) -> bytes:
    body = {"version": 1, "note": "Users of the docs editor. Removing a record removes that user from the editor.", "users": [u.record() for u in users]}
    return (json.dumps(body, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


class Mirror:
    """One bare mirror of the upstream per server, plus the system repo for users-file commits."""

    def __init__(self, cfg, git):
        self.cfg = cfg
        self.git = git
        self.dir = cfg.mirror_dir
        self.system = os.path.join(cfg.data_dir, "system.git")
        self.lock = lock_at(cfg.lock_path("mirror"))  # mirror fetches
        self.change_lock = lock_at(cfg.lock_path("users-file"))  # users-file commits (shared index file in system.git)
        self.last_fetch = 0  # the last fetch that worked
        self.last_try = 0  # the last one tried, worked or not: a failing upstream is tried once per FETCH_EVERY
        self.started = 0  # fetches started so far: each has its number
        self._good = 0  # the number of the last one that worked
        self._cache = (None, [])
        self._head = None  # (the lock's version, when, main's commit)
        self.host = urlsplit(cfg.upstream()).netloc if "://" in cfg.upstream() else ""

    def ensure(self) -> None:
        if self.cfg.kind == "hosted" and not os.path.isdir(self.cfg.hosted_repo):
            util.ensure_dir(os.path.dirname(self.cfg.hosted_repo))
            self.git.run(["init", "--bare", "-q", "--initial-branch", self.cfg.branch, self.cfg.hosted_repo])
        for d in (self.dir, self.system):
            if not os.path.isdir(d):
                self.git.run(["init", "--bare", "-q", d])
                self.git.run(["config", "gc.auto", "0"], git_dir=d)
                self.git.run(["config", "gc.pruneExpire", "never"], git_dir=d)
        alt = os.path.join(self.system, "objects", "info", "alternates")
        if not os.path.exists(alt):
            util.atomic_write(alt, (os.path.realpath(os.path.join(self.dir, "objects")) + "\n").encode())
        if self.cfg.kind == "hosted":
            self.git.check_local_url(self.cfg.hosted_repo)

    def _auth(self, token, username) -> dict:
        return {"token": token, "username": username, "host": self.host} if token else {}

    def refresh(self, token: str | None = None, username: str = "", force: bool = False, wait: bool = True, since: int | None = None) -> bool:
        """Fetch upstream branches into the mirror. Token hosts need a user's token; returns False
        when the fetch was skipped (no token). Unless forced, upstream is asked at most once per
        FETCH_EVERY, failing or not. `wait=False` (a reader's request): when another fetch is
        running, don't queue behind it; the mirror as it is will do.
        Forced, a fetch by someone else will do when it began after this was asked (or after fetch
        number `since`): it saw all there was to see. So those who wait together share one."""
        since = self.started if since is None else since
        if self.cfg.token_host and not token:
            return False
        if not force and util.now() - self.last_try < FETCH_EVERY:
            return True
        if not self.lock.acquire(blocking=wait):
            return True
        try:
            if force and self._good > since:
                return True
            if not force and util.now() - self.last_try < FETCH_EVERY:
                return True  # fetched while this one waited
            self.last_try = util.now()
            self.started += 1  # before asking upstream
            self.git.run(["fetch", "-q", "--prune", "--no-tags", self.cfg.upstream(), "+refs/heads/*:refs/heads/*"],
                         git_dir=self.dir, **self._auth(token, username))
            self._good = self.started
            self.last_fetch = util.now()
        finally:
            self.lock.changed()
            self.lock.release()
        return True

    def head(self) -> str | None:
        """Main's commit, remembered until a fetch: nearly every request asks."""
        version, now, was = self.lock.version, time.monotonic(), self._head  # the version from before looking
        if was and was[0] is version and now - was[1] < HEAD_FOR:
            return was[2]
        p = self.git.run(["rev-parse", "--verify", "-q", f"refs/heads/{self.cfg.branch}^{{commit}}"], git_dir=self.dir, check=False)
        head = p.stdout.decode().strip() or None
        self._head = (version, now, head)
        return head

    def users(self) -> list[User]:
        """The users file as it is on upstream main (cached per commit)."""
        head = self.head()
        at, cached = self._cache  # read once: another thread may replace it
        if head and head == at:
            return cached
        users = self._users_at(head)
        self._cache = (head, users)
        return users

    def _users_at(self, commit: str | None) -> list[User]:
        if not commit:
            return []
        p = self.git.run(["cat-file", "blob", f"{commit}:{USERS_PATH}"], git_dir=self.dir, check=False)
        return parse_users(p.stdout) if p.returncode == 0 else []

    def find(self, host: str, ident: str) -> User | None:
        return next((u for u in self.users() if u.host == host and u.id == ident), None)

    def find_login(self, host: str, login: str) -> User | None:
        low = login.lower()
        return next((u for u in self.users() if u.host == host and u.login.lower() == low), None)

    def change_users(self, change, message: str, author: tuple[str, str], token: str | None = None, username: str = "", adapter=None) -> bool:
        """Apply change(list[User]) -> list[User] | None on top of upstream main and push it.
        Retries when main moved meanwhile. Returns False when the change was a no-op.
        When main is protected and `adapter` is given, the commit goes in through a pull request
        the user's token opens and squash-merges (ReviewPending when it needs a review first)."""
        with self.change_lock:
            return self._change_users(change, message, author, token, username, adapter)

    def _change_users(self, change, message, author, token, username, adapter=None) -> bool:
        for _ in range(3):
            self.refresh(token, username, force=True)
            parent = self.head()
            users = self._users_at(parent)
            new = change(list(users))
            if new is None:
                return False
            commit = self._commit(parent, dump_users(new), message, author)
            p = self.git.run(["push", "-q", self.cfg.upstream(), f"{commit}:refs/heads/{self.cfg.branch}"],
                             git_dir=self.system, check=False, **self._auth(token, username))
            if p.returncode == 0:
                self.refresh(token, username, force=True)
                return True
            err = p.stderr.decode("utf-8", "replace")
            if "protected" in err.lower() or "GH006" in err or "GH013" in err:
                if adapter and token:
                    if self._through_pr(commit, message, token, username, adapter):
                        return True
                    continue  # main moved: start over on the new head
                raise ProtectedBranch("upstream main is protected: the users file cannot be committed directly")
            if lost_push_race(err) or "rejected" in err:
                continue  # main moved: start over on the new head
            raise UsersError("pushing the users file failed: " + err.strip()[-300:])
        raise UsersError("upstream kept changing; try again")

    def _through_pr(self, commit: str, message: str, token: str, username: str, adapter) -> bool:
        from .hosts import HostError, NeedsReview, NotMergeable

        branch = f"docs-editor/users-{commit[:12]}"
        auth = self._auth(token, username)
        p = self.git.run(["push", "-q", "--force", self.cfg.upstream(), f"{commit}:refs/heads/{branch}"], git_dir=self.system, check=False, **auth)
        if p.returncode != 0:
            raise UsersError("pushing the users file failed: " + p.stderr.decode("utf-8", "replace").strip()[-300:])
        pr = None
        try:
            pr = adapter.find_pr(token, branch, self.cfg.branch) or adapter.create_pr(
                token, branch, self.cfg.branch, message, "The docs editor adds this to `.docs-editor/users.json` because the main branch is protected.")
            adapter.merge_pr(token, pr, message, "", commit)
        except NeedsReview:
            raise ReviewPending("the main branch is protected: a pull request that adds you is waiting for a review", pr.url if pr else "") from None
        except NotMergeable:
            return False
        except HostError as e:
            raise UsersError(f"the host: {e}") from None
        self.git.run(["push", "-q", self.cfg.upstream(), "--delete", f"refs/heads/{branch}"], git_dir=self.system, check=False, **auth)
        self.refresh(token, username, force=True)
        return True

    def _commit(self, parent: str | None, content: bytes, message: str, author: tuple[str, str]) -> str:
        name, email = author
        env = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}
        index = os.path.join(self.system, "users-index")
        util.remove(index)
        ienv = {"GIT_INDEX_FILE": index}
        blob = self.git.out(["hash-object", "-w", "--stdin"], git_dir=self.system, stdin=content)
        if parent:
            self.git.run(["read-tree", parent], git_dir=self.system, env=ienv)
        else:
            self.git.run(["read-tree", "--empty"], git_dir=self.system, env=ienv)
        self.git.run(["update-index", "--add", "--cacheinfo", f"100644,{blob},{USERS_PATH}"], git_dir=self.system, env=ienv)
        tree = self.git.out(["write-tree"], git_dir=self.system, env=ienv)
        util.remove(index)
        args = ["commit-tree", tree, "-m", message] + (["-p", parent] if parent else [])
        return self.git.out(args, git_dir=self.system, env=env)


def add_user(user: User):
    def change(users):
        if any(u.host == user.host and u.id == user.id for u in users):
            return None
        return users + [user]
    return change


def remove_user(host: str, ident: str):
    def change(users):
        kept = [u for u in users if not (u.host == host and u.id == ident)]
        return None if len(kept) == len(users) else kept
    return change


__all__ = ["Mirror", "User", "UsersError", "ProtectedBranch", "ReviewPending", "GitError", "add_user", "remove_user", "parse_users", "dump_users"]
