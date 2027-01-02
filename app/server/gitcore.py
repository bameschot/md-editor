"""Git for each editor's working copy (phase 3).

- Autocommit: the editor's changes are committed commit_interval seconds after the first of them,
  so at most that often, with a generated message and the user as author and committer. The first
  commit on the base branch (main) starts a bundle branch, docs/<login>/<date>, that collects the
  edits until they are published (phase 6).
- Backup push: a bundle branch is pushed upstream at most once every BACKUP_EVERY seconds, with
  the user's own token (S5: the UI says these drafts are visible on the host).
- The branch upstream is never overwritten: others may have added to it (a reviewer, on the host or
  with git). What they added is merged in first (_take_in), and a push that is refused because they
  were quicker is done again after that. While a draft is in review this goes at REVIEW_PACE.
- Background fetch: while the user is active, upstream is fetched every fetch_interval seconds
  (refreshing the shared mirror first, with the user's token), host access is checked again (S4),
  and when the base branch moved, the user's pages get an `upstream` event.
- Opening another branch (open()): on a server the copy goes there, to read it, as it is upstream
  (a detached HEAD at its newest commit), while your own draft waits where it was; nothing can be
  changed then (may_change()). branches.py says which ones there are. In local mode it is a plain
  git switch, and you go on writing there.
- Update: merging upstream into the working branch on demand. When the same lines changed on
  both sides nothing changes, and the conflicts go to the resolution view (resolve()).
- Asking for a review (publish() with `review`, withdraw()): on a host the pull request is opened and
  the people are asked there, and the draft stays as it is; asks.py says how it goes without one.
- Publish (phase 6): the draft becomes one commit on main. Upstream is merged in first (conflicts
  go to the same view), then: on a host with an API (GitHub, GitLab, Gitea, Azure DevOps) the
  branch is pushed and a pull request opened and squash-merged with the user's token, or left
  open for review; for the server-hosted repo and in local mode a squash commit on top of main is
  pushed (or, with no remote, main moves to it). Afterwards the working copy is back on main and
  the bundle branch is deleted here and upstream; the next edit starts a new one. Edits made
  while publishing stay on the draft. One publish lands at a time; see _publish().

Server mode: the working copy belongs to the server, so `git add -A` takes everything in it.
Local mode (E1, E2): the checkout is yours, so only paths the editor changed are committed (the
"touched" set, kept across restarts), with your own git config and credentials.

All local git commands on a working copy hold its lock (shared with file writes); fetches and
pushes run outside it. Remote commands use only the acting user's token.
"""

import contextlib
import datetime
import hashlib
import logging
import math
import os
import posixpath
import random
import re
import stat
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

from . import asks, comments, gitdiff, util
from .asks import ASKED, PUBLISHED, WITHDRAWN, Ask, People, message, published
from .branches import Branches
from .files import TMP_NAME, FileError
from .gitrun import NO_SUBMODULES, GitError, lost_push_race
from .hosts import Answer, BadToken, Bearer, HostError, NeedsReview, NotMergeable, Person, PullRequest
from .locks import FileLock, lock_at

log = logging.getLogger("docs-editor")

BACKUP_EVERY = 60
REVIEW_COMMIT = 30  # while a draft is in review, changes are committed this soon (or after commit_interval, if that is less)
REVIEW_PACE = 60  # and upstream is asked this often for what others added to it
ACTIVE_FOR = 900
TICK = 2
TIP_FOR = 600  # seconds a copy's branch and head are remembered at most, should anything but this server change it
MAX_LISTED = 50
MAX_PREVIEW = 2000  # changed pages the publish window lists
MAX_MARKED = 500  # changed pages that status() names, for the marks in the page list
FALLBACK_IDENTITY = ("Docs Editor", "docs-editor@localhost")
TITLE_MAX = 120
DESCRIPTION_MAX = 4000
PUBLISH_TRIES = 3
PUBLISH_WAIT = 120  # seconds a publish waits for the ones before it
HEAD_TRIES = 5  # looks at a pull request until the host has noticed what was just pushed to it
OID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
MAINTAIN_EVERY = 86400  # a working copy's git housekeeping, at most once a day, while its editor is away
CROWDED_EVERY = 1800  # the same for an account that is nearly out of room (quota.py), also while its editor works
LOCAL_WORKERS = 4  # commits and housekeeping at once
HOST_WORKERS = 4  # fetches and backup pushes at once, when upstream is on this machine: that is work for its cores
REMOTE_WORKERS = 16  # the same for a git host, which is mostly waiting for its answers
SAID = ("branch", "kind", "title", "person", "pr", "note")  # what is remembered of a branch that is open to read
LOOK_AGAIN = 10  # seconds: upstream is asked again for its branches when somebody opens the list of them
FETCH_SPREAD = 60  # seconds over which fetches that are all due together (a restart) are spread
FLUSH_WORKERS = 8  # commits at once when the server stops
PRUNE_AFTER = "14.days.ago"  # unreachable objects (old stored versions, abandoned drafts) kept this long
PRUNE_CROWDED = "1.hour.ago"  # the same for an account that is nearly out of room


def clean_title(v) -> str:
    v = " ".join(str(v or "").split())
    return "".join(c for c in v if c.isprintable())[:TITLE_MAX].strip()


def clean_description(v) -> str:
    v = str(v or "").replace("\r\n", "\n").replace("\r", "\n")
    v = "".join(c for c in v if c.isprintable() or c in "\n\t")
    return re.sub(r"\n{3,}", "\n\n", v)[:DESCRIPTION_MAX].strip()


class GitCoreError(Exception):
    def __init__(self, msg: str, status: int = 409, data: dict | None = None):
        super().__init__(msg)
        self.status = status
        self.data = data or {}


class Raced(GitCoreError):
    """Somebody else pushed to the draft's branch first: take that in, and push again."""


def branch_slug(login: str, account: str, unique: bool = True) -> str:
    """A name part for the bundle branch (S10): lower-case letters, digits, '.', '_' and '-'.
    It must differ for every account, or one editor's backup pushes and pull requests would land on
    another's branch. The login alone can't promise that once it is made fit for a ref name ("ann-"
    and "ann" both become "ann"), and a suffix only for changed logins could be forged by registering
    the result as a login. So it always ends in a hash of the account id, which the server or the
    host assigns and nobody chooses: docs/ann-1f3a9c2b/<date>. Local mode (`unique` off) has one
    user and one account id for everyone, so there it is just the login: docs/ann/<date>."""
    s = re.sub(r"[^a-z0-9._-]+", "-", (login or "").lower())
    s = re.sub(r"\.{2,}", ".", s)[:32].strip(".-_")
    if s.endswith(".lock"):
        s = s[:-5].strip(".-_")
    if not unique:
        return s or "me"
    return (s + "-" if s else "") + hashlib.sha256(account.encode()).hexdigest()[:8]


def _split_z(out: bytes) -> list[str]:
    return [x for x in out.decode("utf-8", "replace").split("\0") if x]


# git commands that change neither the files, the index nor HEAD of the copy they run in (at most its
# objects, its remote branches or the remote). Any other one ends what is remembered about the copy
# (FileLock.changed), so one missing here costs time, never a stale page. Keep it that way round.
READS = {"cat-file", "check-ref-format", "commit-tree", "diff", "fetch", "for-each-ref", "grep", "hash-object", "log", "ls-files",
         "ls-tree", "merge-base", "merge-file", "merge-tree", "push", "remote", "rev-list", "rev-parse", "status", "var"}


def reads_only(args) -> bool:
    return args[0] in READS or args[:2] == ["symbolic-ref", "-q"]  # -q asks; without it HEAD is set


@dataclass
class Draft:
    """What a publish puts on main: the draft with main merged in."""
    branch: str
    head: str
    theirs: str | None  # main, as merged in
    title: str
    body: str
    empty: bool = False  # main already has all of it
    words: str = ""  # the description as it was written, without the list of pages
    helped: tuple = ()  # the others whose commits are in it: (name, address)
    reviewed: bool = False  # it was in review, and no pull request says so

    def message(self) -> str:
        """The text of its commit on main. The hosts count those who are named like this as its authors too.
        Which draft it was is for the link to its review (Branches.over)."""
        last = [*(f"Co-authored-by: {name} <{at}>" for name, at in self.helped), *([published(self.branch)] if self.reviewed else [])]
        return "\n\n".join(x for x in (self.body, "\n".join(last)) if x)


class UserRepo:
    def __init__(self, svc, account: str, work: str, local: bool):
        self.svc = svc
        self.account = account
        self.work = work
        self.local = local
        self.git = svc.local_git if local else svc.git
        self.lock = svc.spaces.lock(account)
        self.busy = threading.Lock()  # one background job per working copy at a time
        self._tip_was = None  # see _tip()
        self._unsaved = (None, set())  # (git_version, paths): what is not committed, as status() last saw it, and saved since
        self._drafted = (None, None, [])  # (what it was worked out for, and _mine() for it)
        self.moves = []  # (from, to) since the last commit, while git still sees a page gone and a new one
        self.upstream_untold = False  # main moved while no editor was open to hear of it
        self.publishing = False
        self._away = None  # see away()
        self.told = (0, ())  # news_of_reviews(), as this person's pages were last told
        self._landing = False  # publishing: a fetch leaves the pull request alone, publish() follows it
        self.state_path = os.path.join(svc.cfg.data_dir, "local-git.json") if local else os.path.join(svc.cfg.data_dir, "users", account, "git.json")
        st = util.read_json(self.state_path) or {}
        self.identity = st.get("identity") if isinstance(st.get("identity"), list) else None
        self.login = st.get("login") or ""
        self.touched = set(p for p in st.get("touched", []) if isinstance(p, str))
        self.on = None  # the branch the copy was last seen on: whose record `backup` and `pr` are
        self.drafts = self._read_drafts(st)
        if not local and isinstance(st.get("away"), dict) and isinstance(st["away"].get("branch"), str):
            self._away = st["away"]
        self.done = [x for x in st.get("done", []) if isinstance(x, str)] if isinstance(st.get("done"), list) else []  # drafts that ended, lately
        self.over = [x for x in st.get("over", []) if isinstance(x, str)] if isinstance(st.get("over"), list) else []  # the same of others, where this person wrote too: see _guest_over()
        self.ended = st.get("ended") if isinstance(st.get("ended"), dict) else None  # how the last one did, until another branch is opened
        self.clash = None  # (branch, its commit upstream, who): added there, where the same lines changed here
        self.upstream_seen = st.get("upstream_seen")
        self.last_commit = st.get("last_commit")
        self.review = st.get("review") is True  # the last choice in the publish dialog
        self.gc_at = st.get("gc_at") if isinstance(st.get("gc_at"), (int, float)) else util.now()
        self.first_change = 0.0
        self.fetched_at = 0.0
        self.checked_at = 0.0  # when the host was last asked whether this person may be here
        self.fetched_refs = None  # what upstream looked like at the last fetch (see _mirror_refs)
        self.fetch_error = ""
        self.token_state = "ok"
        self.queued = set()  # the kinds of background work waiting or running for this copy (GitService)
        self.stored = {}  # page -> the git object its last save was stored as, not yet surely on the disk
        self.checked = local  # whether objects a power cut damaged were looked for
        self.looked = False  # whether changes from before a restart were looked for
        if local:  # known without asking git
            self.look()

    # ---- small helpers ---------------------------------------------------------------------

    def g(self, args, **kw):
        try:
            return self.git.run(args, cwd=self.work, **kw)
        finally:
            if not reads_only(args):
                self.lock.changed()

    def out(self, args, **kw) -> str:
        return self.g(args, **kw).stdout.decode("utf-8", "replace").strip()

    def ok(self, args) -> bool:
        return self.g(args, check=False).returncode == 0

    def _save(self):
        util.write_json(self.state_path, {
            "identity": self.identity, "login": self.login, "touched": sorted(self.touched), "branch": self.on, "drafts": self.drafts, "away": self._away,
            "done": self.done, "over": self.over, "ended": self.ended, "upstream_seen": self.upstream_seen, "last_commit": self.last_commit, "review": self.review, "gc_at": self.gc_at,
        })

    # ---- what is known about each draft ------------------------------------------------------
    # By branch: `backup` (the last push: at, branch, pushed, ok, error), `pr` (a pull request left open
    # for review), `asked` (the request for one: title, description, note, at, people: [{account, name,
    # login, and `refused`: why the host didn't ask them}]), `was` (the same, when it was taken back: to begin
    # the next with) and `had`, the newest commit of the branch upstream that is surely in it here too.
    # Without that one nothing was pushed from here yet: a branch of that name upstream is another's.
    # Somebody else's draft that this person helps with has `guest`: {person, title, pr} (see guest()), and
    # `stuck`: {who, tip} while what was written there can't be sent, because they changed the same lines.

    def _read_drafts(self, st: dict) -> dict:
        if isinstance(st.get("drafts"), dict):
            self.on = st.get("branch") if isinstance(st.get("branch"), str) else None
            return {b: d for b, d in st["drafts"].items() if isinstance(d, dict)}
        # As it was written before there was a record for each branch.
        backup, pr = (st.get(k) if isinstance(st.get(k), dict) else {} for k in ("backup", "pr"))
        self.on = pr.get("branch") or backup.get("branch")
        if not self.on:
            return {}
        return {self.on: {k: v for k, v in (("backup", backup), ("pr", pr), ("had", backup.get("pushed"))) if v}}

    def _know(self, branch: str | None) -> dict:
        return self.drafts.get(branch) or {}

    def _note(self, branch: str | None, **what) -> None:
        if branch:
            now = {**self._know(branch), **what}
            self.drafts[branch] = {k: v for k, v in now.items() if v}

    @property
    def backup(self) -> dict:
        return self._know(self.on).get("backup") or {}

    @backup.setter
    def backup(self, v) -> None:
        self._note(self.on, backup=v)

    @property
    def pr(self) -> dict | None:
        return self._know(self.on).get("pr")

    @pr.setter
    def pr(self, v) -> None:
        self._note(self.on, pr=v)

    @property
    def asked(self) -> dict | None:
        return self._know(self.on).get("asked")

    def in_review(self) -> bool:
        return bool(self.pr or self.asked)

    def _guests(self) -> list[str]:
        """The drafts of others that were opened here to write in, and aren't over and done with."""
        return [b for b, d in self.drafts.items() if d.get("guest")]

    def _shared(self, branch: str | None) -> bool:
        """A branch that goes to and comes from upstream: your own draft, or one you help with."""
        return self.on_bundle(branch) or bool(self._know(branch).get("guest"))

    # ---- housekeeping ------------------------------------------------------------------------

    def maintain_due(self) -> bool:
        return not self.local and util.now() - self.gc_at >= (CROWDED_EVERY if self.svc.crowded(self.account) else MAINTAIN_EVERY)

    def maintain(self) -> None:
        """Pack this copy's own objects and drop unreachable ones older than PRUNE_AFTER, and temp
        files a crash left behind (server mode only: a local checkout is yours to look after).
        The objects borrowed from the shared mirror are not touched: gc packs local objects only,
        and the mirror itself never prunes. An account that is nearly out of room keeps them for an
        hour only, and git's own notes of where its branches were no longer hold on to them."""
        with self.lock:
            crowded = self.svc.crowded(self.account)
            if crowded:
                self.g(["reflog", "expire", "--expire=now", f"--expire-unreachable={PRUNE_CROWDED}", "--all"])
            self.g(["gc", "--quiet", f"--prune={PRUNE_CROWDED if crowded else PRUNE_AFTER}"], timeout=900)
            tmp = os.path.join(self.work, ".git", TMP_NAME)
            cutoff = util.now() - 86400
            for name in (os.listdir(tmp) if os.path.isdir(tmp) else []):
                p = os.path.join(tmp, name)
                try:
                    st = os.lstat(p)
                    if stat.S_ISREG(st.st_mode) and st.st_mtime < cutoff:
                        os.unlink(p)
                except OSError:
                    pass
            self.gc_at = util.now()
            self._save()
        self.svc.on_maintained(self.account)

    def ref_exists(self, ref: str) -> bool:
        return self.ok(["rev-parse", "--verify", "-q", ref + "^{commit}"])

    def head(self) -> str | None:
        p = self.g(["rev-parse", "--verify", "-q", "HEAD^{commit}"], check=False)
        return p.stdout.decode().strip() or None

    def current_branch(self) -> str | None:
        p = self.g(["symbolic-ref", "-q", "--short", "HEAD"], check=False)
        return self._seen_on(p.stdout.decode().strip() or None)

    def _seen_on(self, branch: str | None) -> str | None:
        """(While another branch is read, what is known is still about the draft that waits.)"""
        self.on = branch or (self._away or {}).get("home")
        return branch

    def away(self) -> dict | None:
        """The branch that is open and not your own, in server mode: {branch, kind, title, person, pr, note, home,
        guest}; `home` is the draft that waits meanwhile, None for none. None: this is your own work. The
        copy itself says which it is: what is remembered holds while it is on no branch (to read), or on that one."""
        return self._away if self._is_away(self._tip()[0]) else None

    def _is_away(self, branch: str | None) -> bool:
        return bool(self._away) and branch == (self._away["branch"] if self._away.get("guest") else None)

    def reading(self) -> dict | None:
        """away(), when nothing can be changed there."""
        away = self.away()
        return away if away and not away.get("guest") else None

    def guest(self) -> dict | None:
        """away(), when it is somebody's draft that is in review: whoever may write can help with it. The
        copy is on a branch of the same name then. What is written is committed there under this person's
        own name and goes to the draft's branch upstream, from where the author's copy takes it in
        (_take_in). Publishing it stays with the author."""
        away = self.away()
        return away if away and away.get("guest") else None

    def draft(self) -> str | None:
        """Your own draft, open or waiting."""
        return self._tip()[1]

    def draft_head(self) -> str | None:
        return self._tip()[2]

    def opened(self) -> dict:
        """What is open, for the button of the branch menu and the bar above the pages. `draft`: whether
        you have one of your own (open, or waiting)."""
        return self._opened(self._tip()[0])

    def _opened(self, branch: str | None) -> dict:
        if self._is_away(branch):
            away = self._away
            return {k: away.get(k) for k in SAID} | {"away": True, "readonly": not away.get("guest"), "draft": bool(away["home"])}
        own, pr = self.on_bundle(branch), self.pr
        return {"branch": branch or "", "kind": "draft" if own else "main" if branch == self.base_branch() else "branch", "title": (pr or self.asked or {}).get("title") or "",
                "person": "", "pr": pr and {"number": pr["number"], "url": pr.get("url", "")}, "note": "", "away": False, "readonly": False, "draft": own, "review": own and self.in_review(), "ended": self.ended}

    def view_commit(self) -> str | None:
        """What there is to read, when it isn't your own work."""
        return self._tip()[3] if self.reading() else None

    def work_id(self) -> str:
        """Whose work the copy holds: "" on main and on your own drafts, which are one piece of work
        that goes on through them, and else the branch. A page sends along what it has open."""
        branch = self._tip()[0]
        if self._is_away(branch):
            return self._away["branch"]
        return "" if self.on_bundle(branch) or branch == self.base_branch() else branch or "no branch"

    def must_be(self, work: str) -> None:
        """Before a change that was made for `work` (under the lock)."""
        now = self.work_id()
        if now != work:
            raise FileError(f"{f'the branch {now}' if now else 'your own draft'} is open now, and this was written in {work or 'your own draft'}", 409, {"work": now})

    def may_change(self, work: str | None) -> None:
        """Before any change (under the lock). `work`: what it was made for, if the page said so."""
        if work is not None:
            self.must_be(work)
        if away := self.reading():
            raise FileError(f"{away['branch']} is open to read, not to change", 403)

    def _at_home(self) -> None:
        if away := self.away():
            raise GitCoreError(f"{away['branch']} is open now: go back to your own pages first", 409)

    def has_origin(self) -> bool:
        return not self.local or self.ok(["remote", "get-url", "origin"])

    def base_branch(self) -> str:
        want = self.svc.cfg.branch
        if not self.local:
            return want
        for cand in dict.fromkeys([want, "main", "master"]):
            if self.ref_exists(f"refs/heads/{cand}") or self.ref_exists(f"refs/remotes/origin/{cand}"):
                return cand
        return want

    def upstream_ref(self) -> str | None:
        if not self.has_origin():
            return None
        ref = f"refs/remotes/origin/{self.base_branch()}"
        return ref if self.ref_exists(ref) else None

    def bundle_prefix(self) -> str:
        return f"docs/{branch_slug(self.login, self.account, unique=not self.local)}/"

    def on_bundle(self, branch: str | None) -> bool:
        return bool(branch) and branch.startswith(self.bundle_prefix())

    def env(self) -> dict:
        if not self.identity:
            if self.local and self.ok(["var", "GIT_AUTHOR_IDENT"]):
                return {}  # your own git identity
            name, email = FALLBACK_IDENTITY
        else:
            name, email = self.identity
        return {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}

    # ---- changes and commits ---------------------------------------------------------------

    def note_change(self, paths) -> None:
        """Called by the file layer (under the lock) after a write, move or delete."""
        self.first_change = self.first_change or util.now()
        if len(paths) == 2 and not os.path.lexists(os.path.join(self.work, paths[0])):
            self.moves.append(tuple(paths))
        if self.local:
            self.touched.update(paths)
            self._save()
        event = {"paths": list(paths)[:MAX_LISTED]}
        unsaved = self._saved(paths)
        if unsaved is not None:
            event.update(pending=len(unsaved), changed=len(self._once(unsaved | {p[-1] for _, p in self._drafted[2]})))
        self.svc.events.publish(self.account, "changed", event)

    def _saved(self, paths) -> set | None:
        """Which changes wait to be committed after one page was saved, the one thing in status()
        that changes: with them, no open page has to ask. None (they ask): anything else changed, or
        there is nothing to count from. Not in a local checkout, which other programs change too."""
        version, unsaved = self._unsaved
        if self.local or version is not self.lock.git_version:
            return None
        if len(paths) != 1 or not os.path.isfile(os.path.join(self.work, paths[0])):  # moved or deleted
            self._unsaved = (None, set())
            return None
        unsaved.add(paths[0])
        return unsaved

    def look(self) -> None:
        """Changes left uncommitted before a restart are due at once. Asking git takes a while, and after
        a restart everyone's copy is new: so this is background work, no request waits for it."""
        with self.lock:
            if not self.looked:
                if not self.first_change and self._pending_count():  # with something saved since: all goes in with that
                    self.first_change = util.now() - self.svc.cfg.commit_interval
                branch = self.current_branch()
                if not self.local and not (self._is_away(branch) if self._away else self.on_bundle(branch) or branch == self.base_branch()):  # stopped halfway, or which one it was is lost
                    self._go_home()
                self.looked = True

    def commit_due(self) -> bool:
        most = self.svc.cfg.commit_interval
        return bool(self.first_change) and util.now() - self.first_change >= (min(most, REVIEW_COMMIT) if self.in_review() or self._away else most)

    def fetch_due(self) -> bool:
        every = self.svc.fetch_every
        return util.now() - self.fetched_at >= (min(every, REVIEW_PACE) if self.in_review() or self._away else every)

    def _pending_count(self) -> int:
        if self.local:
            return len(self.touched)
        if self.reading():
            return 0
        p = self.g(["status", "--porcelain=v1", "-z", "--untracked-files=all", NO_SUBMODULES], check=False)
        return len([e for e in _split_z(p.stdout) if e[:2].strip() or e.startswith("??")])

    def _stage(self) -> list[str] | None:
        """Stage the editor's changes. Returns the pathspec to commit (None: everything staged)."""
        if not self.local:
            self.g(["add", "-A", "--", "."])
            return None
        paths = sorted(self.touched)
        for p in paths:
            if os.path.lexists(os.path.join(self.work, p)):
                self.g(["add", "-A", "--", p])
            else:
                self.g(["rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", p])
        return paths

    def _staged(self, paths) -> list[tuple[str, list[str]]]:
        args = ["diff", "--cached", "--name-status", "-z", "-M"]
        if paths is not None:
            args += ["--", *paths]
        return gitdiff.name_status(self.g, args)

    @staticmethod
    def message(changes) -> str:
        verbs = {"A": "Add", "M": "Update", "D": "Delete", "R": "Rename", "C": "Copy", "T": "Update"}

        def line(code, paths):
            return f"{verbs.get(code, 'Update')} {' → '.join(paths)}"

        if len(changes) == 1:
            return line(*changes[0])
        kinds = {c for c, _ in changes}
        verb = verbs[kinds.pop()] if len(kinds) == 1 else "Update"
        body = "\n".join(line(c, p) for c, p in changes[:MAX_LISTED])
        more = f"\n… and {len(changes) - MAX_LISTED} more" if len(changes) > MAX_LISTED else ""
        return f"{verb} {len(changes)} files\n\n{body}{more}"

    def commit(self) -> dict | None:
        """Commit the editor's changes now. Returns {sha, message, branch} or None (nothing to commit)."""
        with self.lock:
            if self.reading():  # where nothing was changed
                self.first_change = 0.0
                return None
            # A failure leaves the changes pending and tries again after the next interval.
            self.first_change = util.now()
            self.looked = True  # whatever there was goes in now
            self.moves = []  # which git finds itself, from now on
            self._mend_objects()
            paths = self._stage()
            if paths == []:
                self.first_change = 0.0
                return None
            changes = self._staged(paths)
            if not changes:
                self.first_change = 0.0
                self.touched.clear()
                self._save()
                if self._unsaved[1]:  # typed and taken back: the pages open were told of a change
                    self.svc.publish_status(self)
                return None
            branch = self._ensure_branch()
            msg = self.message(changes)
            args = ["-c", "commit.gpgsign=false", "commit", "-q", "--no-verify", "-m", msg]
            if paths is not None:
                # Only what is staged: a touched path that was never committed and is gone again
                # (created, then renamed or deleted) is unknown to git, which refuses it as a pathspec.
                args += ["--only", "--", *sorted({p for _, ps in changes for p in ps})]
            self._sync_objects()
            self.g(args, env=self.env())
            sha = self.head()
            self.first_change = 0.0
            self.touched.clear()
            self.last_commit = {"sha": sha, "message": msg.split("\n", 1)[0], "at": util.now(), "branch": branch}
            self._save()
        self.svc.publish_status(self)
        return self.last_commit

    def _sync_objects(self) -> None:
        """git waits for the disk with every object it writes, but a save is stored without it (see
        Tree.store): the pages' last versions are what a commit is made of, so they are due now."""
        stored, self.stored = self.stored, {}
        for blob in set(list(stored.values())):
            try:
                fd = os.open(os.path.join(self.work, ".git", "objects", blob[:2], blob[2:]), os.O_RDONLY | os.O_CLOEXEC)
            except FileNotFoundError:  # packed meanwhile
                continue
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    def _mend_objects(self) -> None:
        """Once, before the first commit after a start: a power cut can leave objects empty that were
        stored but not committed yet. git takes an object with the right name for a good one and would
        commit it, so those go, and git makes them again from the files."""
        if self.checked:
            return
        gone = 0
        top = os.path.join(self.work, ".git", "objects")
        for d in os.listdir(top):
            if len(d) != 2:
                continue
            with os.scandir(os.path.join(top, d)) as it:
                for e in it:
                    if len(e.name) >= 38 and not e.stat(follow_symlinks=False).st_size:
                        os.unlink(e.path)
                        gone += 1
        if gone:
            log.warning("%s: %d empty git objects removed (a power cut?)", self.account, gone)
            self.g(["read-tree", "HEAD" if self.head() else "--empty"])  # what was staged is read from the files again
        self.checked = True

    def _ensure_branch(self) -> str:
        """Commits go to a bundle branch: the first one on the base branch starts it."""
        cur = self.current_branch()
        if cur is None:
            raise GitCoreError("the working copy is not on a branch (detached HEAD)")
        if cur != self.base_branch():
            return cur  # the bundle branch (or, in local mode, a branch you chose yourself)
        name = self._new_bundle_name()
        if self.head() is None:  # an empty repository: no commit to branch from yet
            self.g(["symbolic-ref", "HEAD", f"refs/heads/{name}"])
        else:
            self.g(["switch", "-q", "-c", name])  # carries the staged changes along
        self.on = name
        self.drafts = {b: d for b, d in self.drafts.items() if self.ref_exists(f"refs/heads/{b}")}
        return name

    def _new_bundle_name(self) -> str:
        """Never the name of an earlier draft: what is left of that one upstream, or comes back with an
        old fetch, would be taken for something added to this one."""
        base = self.bundle_prefix() + datetime.date.today().isoformat()
        self.done = [x for x in self.done if x.startswith(base)]
        for n in range(1, 100):
            name = base if n == 1 else f"{base}-{n}"
            if not self.ok(["check-ref-format", "--branch", name]):
                raise GitCoreError("no valid branch name for this login")
            if name not in self.done and not (self.ref_exists(f"refs/heads/{name}") or self.ref_exists(f"refs/remotes/origin/{name}")):
                return name
        raise GitCoreError("too many bundle branches today")

    # ---- a draft that others add to ------------------------------------------------------------

    def _news(self, branch: str | None) -> str | None:
        """The draft's branch upstream, as last fetched, when somebody added to it."""
        if not self._shared(branch) or not self._know(branch).get("had"):
            return None
        p = self.g(["rev-parse", "--verify", "-q", f"refs/remotes/origin/{branch}^{{commit}}"], check=False)
        tip = p.stdout.decode().strip()
        return tip if tip and not self.ok(["merge-base", "--is-ancestor", tip, "HEAD"]) else None

    def _take_in(self, branch: str | None, publishing: bool = False) -> bool:
        """Merge in what others added to the draft (under the lock, everything committed). 409 with the
        conflicts when the same lines changed here: nothing changed then."""
        tip = self._news(branch)
        if not tip:
            self.clash = None
            return False
        head, base = self.head(), f"refs/remotes/origin/{self.base_branch()}"
        who = self.out(["log", "--no-merges", "--format=%an", f"{head}..{tip}", *(["--not", base] if self.ref_exists(base) else [])]).splitlines()
        who = list(dict.fromkeys(who))[:10]
        try:
            self._merge_in(head, tip, publishing, shared=who)
        except GitCoreError as e:
            if e.data.get("conflicts"):
                self.clash = (branch, tip, who)
            raise
        self.clash = None
        self._note(branch, had=tip, stuck=None)
        self._save()
        files = _split_z(self.g(["diff", "--name-only", "-z", head, "HEAD"]).stdout)
        talk = gitdiff.talk(self.g, head, self.head(), files[:MAX_LISTED]) if files else []  # (only commented on)
        files = [f for f in files if f not in talk]
        first = (files or talk)[:1]
        self.svc.events.publish(self.account, "files", {})
        self.svc.events.publish(self.account, "draft", {"authors": who, "of": (self.guest() or {}).get("person", ""), "files": files[:MAX_LISTED], "more_files": max(0, len(files) - MAX_LISTED), "talk": talk,
                                                             "title": gitdiff.titles(self.g, [("HEAD", first[0])])[0] if first else ""})
        return True

    def catch_up(self) -> None:
        """The same in the background. Where the same lines changed it waits for the person (status()
        says so, and update() asks)."""
        with self.lock:
            branch = self.current_branch()
            tip = None if self.publishing else self._news(branch)
            if not tip:
                return
            self.commit()
            try:
                self._take_in(branch)
            except GitCoreError as e:
                if not e.data.get("conflicts"):
                    raise

    def _push_branch(self, branch: str, commit: str, url: str, auth: dict, only=()) -> str:
        """Push a draft's commit to its branch upstream: what git said when it failed, or "". Raised:
        Raced, when somebody added to it. A first push that finds the name taken (this account's copy
        was made anew, or you have another computer) gives the draft another name. `only`: git's options
        that say when to push."""
        p = self.g(["push", "-q", "--no-verify", *only, url, f"{commit}:refs/heads/{branch}"], check=False, **auth)
        err = p.stderr.decode("utf-8", "replace").strip()
        if p.returncode == 0:
            self._note(branch, had=commit, stuck=None)
            if not self.local and not self.publishing and (self._know(branch).get("guest") or self._know(branch).get("pr") or self._know(branch).get("asked")):
                self.svc.mirror.take(self.work, branch, commit)  # who reads it here sees it now, and not after the next fetch
            return ""
        if lost_push_race(err):
            raise Raced("somebody else is adding to this draft right now: try again in a moment")
        return err or "push failed"

    def _rename_draft(self, branch: str) -> str:
        with self.lock:
            self.done.append(branch)
            name = self._new_bundle_name()
            self.g(["branch", "-q", "-m", branch, name])
            self.drafts[name] = self.drafts.pop(branch, {})
            self.on = name
            if self._away and self._away.get("home") == branch:
                self._away["home"] = name
                self.lock.changed()
            self._save()
            return name

    # ---- another branch --------------------------------------------------------------------------

    def _commit_of(self, branch: str) -> str | None:
        return self._commit_of_ref(f"refs/heads/{branch}")

    def _commit_of_ref(self, ref: str) -> str | None:
        p = self.g(["rev-parse", "--verify", "-q", ref + "^{commit}"], check=False)
        return p.stdout.decode().strip() or None

    def look_upstream(self) -> None:
        """What upstream has now, for the list of branches, unless it was just asked. Not being able to
        is no error here: the list is as it was."""
        try:
            if self.local:
                self._bring(True, check=False)
            else:
                live = self.svc.auth.live_token(self.account) or (None, "")
                self.svc.mirror.refresh(*live, force=util.now() - self.svc.mirror.last_fetch > LOOK_AGAIN)
        except GitError as e:
            log.warning("upstream could not be asked for its branches: %s", e)

    def open(self, name: str) -> dict:
        """Go to another branch: one that Branches.find() gives this person, or "" for your own work.
        What was written is committed first, and stays where it is."""
        self.look()
        there = None
        if name and (self.local or name != self.draft()):
            there = self.svc.branches.find(self, name)
            if not there:
                if self.svc.branches.reviews(self.account)[1]:
                    raise GitCoreError("the host can't be asked right now which branches are in review: try again in a moment", 502)
                raise GitCoreError("there is no such branch", 404)
        if self.local:
            return self._switch(there)
        if there:
            self.g(["fetch", "-q", "--prune", "--no-tags", "origin"])  # from the mirror
        with self.lock:
            if self.publishing:
                raise GitCoreError("your draft is being published: try again in a moment", 409)
            self.commit()
            self.ended = None
            if not there:
                left = self.guest()
                self._go_home()
            else:
                left = self.guest()
                branch, tip = self.current_branch(), self.out(["rev-parse", "--verify", "-q", f"refs/remotes/origin/{name}^{{commit}}"], check=False)
                if not tip:
                    raise GitCoreError("there is no such branch", 404)
                if self.head() is None:
                    raise GitCoreError("there is nothing to come back to yet: write a page first", 409)
                home = self._away.get("home") if self._is_away(branch) else branch if self.on_bundle(branch) else None
                was, self._away = self._away, {k: there[k] for k in SAID} | {"home": home, "guest": bool(there.get("guest"))}
                self._save()  # first: a copy on no branch, or on another's, must always say what it shows
                try:
                    self._enter(name, tip)
                except GitError:
                    self._away = was
                    self._save()
                    raise
                self.current_branch()
                self._save()
        if not there or self.guest():
            self.catch_up()
            self.fetched_at, self.fetched_refs = 0.0, None  # what came in meanwhile is looked at now
        self._went()
        if left and left["branch"] != (self.guest() or {}).get("branch"):
            self._leave(left["branch"])
        return self.status()

    def _enter(self, name: str, tip: str) -> None:
        """The copy to a branch of others (under the lock): on no branch to read it, on one of its name to
        help with it."""
        if self._away["guest"]:
            own, had = self._commit_of(name), self._had(name)
            # Something written here before, that couldn't be sent yet, or that upstream wasn't asked about since.
            waits = bool(own) and not self.ok(["merge-base", "--is-ancestor", own, tip]) and (own != had or self.ok(["merge-base", "--is-ancestor", tip, own]))
            if self.g(["switch", "-q", name] if waits else ["switch", "-q", "--no-track", "-C", name, tip], check=False).returncode == 0:
                self._note(name, guest={k: self._away[k] for k in ("person", "title", "pr")}, had=had if waits else tip)
                return
            self._away["guest"] = False  # no branch of that name can be here ("docs" and "docs/ann/…" at once): to read it, then
            self._save()
        self.g(["switch", "-q", "--detach", tip])

    def _went(self) -> None:
        self.svc.events.publish(self.account, "files", {})
        self.svc.publish_status(self)

    def _go_home(self) -> None:
        """Back to your own draft, or to main (under the lock)."""
        now = self.current_branch()
        if not self.on_bundle(now) and now != self.base_branch():
            home = (self._away or {}).get("home")
            if not home or not self._commit_of(home):  # (the second: what was remembered is lost)
                own = _split_z(self.g(["for-each-ref", "--sort=-committerdate", "--format=%(refname:lstrip=2)%00", "refs/heads/" + self.bundle_prefix().rstrip("/")]).stdout)
                home = own[0].strip() if own else None
            base = self.base_branch()
            if home or self.ref_exists(f"refs/heads/{base}"):
                self.g(["switch", "-q", home or base])
            else:
                self.g(["switch", "-q", "-C", base, "--no-track", f"refs/remotes/origin/{base}"])
        self._away = None
        self.current_branch()
        self._save()

    def _follow(self) -> None:
        """What is read is as it is upstream now: on to its newest commit, or back home when the branch is
        gone or is no longer for others to read (published, or taken back)."""
        name = self._away["branch"]
        if self._away.get("guest"):
            self._look_after(name)
            return
        there = self.svc.branches.find(self, name)
        if not there and self.svc.branches.unsure(self, name):
            return
        with self.lock:
            away = self.away()
            if not away or away["branch"] != name:  # another one was opened meanwhile
                return
            if there:
                tip = self.out(["rev-parse", "--verify", "-q", f"refs/remotes/origin/{away['branch']}^{{commit}}"], check=False)
                self._away = {**away, **{k: there[k] for k in SAID}}
                if not tip or tip == self.head():
                    return
                self.g(["switch", "-q", "--detach", tip])
            else:
                self._go_home()
        if not there:
            self.catch_up()
            self.fetched_refs = None
        self._went()

    # ---- helping with somebody's draft ---------------------------------------------------------------

    def _had(self, branch: str) -> str | None:
        """The newest commit of somebody's draft that is surely upstream and in the one here. Is that not known
        any more (the record was lost), then where the two parted: nothing that was written here passes for sent."""
        had = self._know(branch).get("had")
        if had or not (own := self._commit_of(branch)):
            return had
        for ref in (f"refs/remotes/origin/{branch}", f"refs/remotes/origin/{self.base_branch()}"):
            if self.ref_exists(ref) and (had := self.out(["merge-base", own, ref], check=False)):
                self._note(branch, had=had)
                return had
        return None

    def _unsent(self, branch: str) -> bool:
        head = self._tip()[4].get(branch)
        return bool(head) and head != self._had(branch)

    def stuck(self) -> list[dict]:
        """The drafts of others, left by now, that don't have what was written there, and won't by themselves:
        {branch, person, title, why: "clash", "login" or "error", who, error}."""
        out = []
        for b in self._guests():
            if b == self.on or not self._unsent(b):
                continue
            know = self._know(b)
            clash, last = know.get("stuck"), know.get("backup") or {}
            why = "clash" if clash else "login" if not self._remote() else "error" if last.get("ok") is False else ""
            if why:
                out.append({"branch": b, "person": know["guest"].get("person", ""), "title": know["guest"].get("title", ""), "why": why,
                            "who": (clash or {}).get("who", []), "error": last.get("error", "")})
        return out

    def _send(self, branch: str) -> bool:
        """What was written in somebody's draft to its branch upstream, with what others added merged in.
        False: not now. Never onto a branch that went or was made anew meanwhile (the lease)."""
        remote = self._remote()
        if not remote:
            return False
        ref, err = f"refs/heads/{branch}", ""
        for last in (False, False, True):
            head, had = self._commit_of(branch), self._had(branch)
            if not head or head == had:
                return True
            try:
                err = self._push_branch(branch, head, *remote, only=[f"--force-with-lease={ref}:{had}"])
                break
            except Raced as e:
                err = str(e)
                if last or self._bring(True, check=False) is None:
                    break
                if not self.ref_exists(f"refs/remotes/origin/{branch}") or not self._with_theirs(branch):
                    self.svc.publish_status(self)
                    return False  # it is over, or the same lines changed
        self._note(branch, backup={"at": util.now(), "branch": branch, "pushed": self._know(branch).get("had"), "ok": not err, "error": err.splitlines()[-1][:300] if err else ""}, wrote=not err or self._know(branch).get("wrote"))
        with self.lock:
            self._save()
        if err and self._auth_failed(err):
            self._token_rejected()
        self.svc.publish_status(self)
        return not err

    def send_now(self) -> bool:
        with self.lock:
            guest = self.guest()
        if not guest or not self.busy.acquire(timeout=10):
            return False
        try:
            return self._send(guest["branch"])
        finally:
            self.busy.release()

    def _with_theirs(self, branch: str) -> bool:
        """What others added to a draft merged with what was written here, whether it is open or not."""
        if (self.guest() or {}).get("branch") == branch:
            self.catch_up()
            return not self.clash
        with self.lock:
            head, tip = self._commit_of(branch), self._commit_of_ref(f"refs/remotes/origin/{branch}")
            if not head or not tip:
                return False
            if not self.ok(["merge-base", "--is-ancestor", tip, head]):
                tree, conflicts, _ = self._merge_tree(head, tip)
                if conflicts:
                    who = self.out(["log", "--no-merges", "--format=%an", f"{head}..{tip}"]).splitlines()
                    self._note(branch, stuck={"who": list(dict.fromkeys(who))[:10], "tip": tip})
                    self._save()
                    return False
                new = self.out(["commit-tree", tree, "-p", head, "-p", tip, "-m", f"Merge what others added to {branch}"], env=self.env())
                self.g(["update-ref", f"refs/heads/{branch}", new, head])
            self._note(branch, had=tip, stuck=None)
            self._save()
            return True

    def _leave(self, branch: str) -> None:
        """Somebody's draft was left: what was written there goes off now, or else with the next backup."""
        with self.lock:
            if self.clash and self.clash[0] == branch:  # not the open draft's any more
                self._note(branch, stuck={"who": self.clash[2], "tip": self.clash[1]})
                self.clash = None
        if self._unsent(branch) and self.busy.acquire(timeout=5):
            try:
                self._send(branch)
            finally:
                self.busy.release()
        with self.lock:
            if not self._unsent(branch) and (self.guest() or {}).get("branch") != branch and self.svc.mirror.has(branch, self._commit_of(branch)):
                self._forget_guest(branch)
                self._save()

    def _forget_guest(self, branch: str) -> None:
        self.g(["branch", "-q", "-D", branch], check=False)
        self.drafts.pop(branch, None)

    def _look_after(self, branch: str) -> None:
        """Whether a draft that this person helps with is still in review."""
        there = self.svc.branches.find(self, branch)
        if there and there["kind"] == "review":
            with self.lock:
                self._note(branch, guest={k: there[k] for k in ("person", "title", "pr")})
                if self._away and self._away["branch"] == branch:
                    self._away = {**self._away, **{k: there[k] for k in SAID}}
                elif not self._unsent(branch) and self.svc.mirror.has(branch, self._commit_of(branch)):
                    self._forget_guest(branch)  # left, and all of it is there
            return
        if self.svc.branches.unsure(self, branch):
            return
        how, last = self._how_over(branch)
        if how:
            self._guest_over(branch, how, last)

    def _how_over(self, branch: str) -> tuple[str, str | None]:
        """("published", "withdrawn", or "" as long as the host can't say; the draft's commit that was published,
        where the host says it)."""
        pr = self._know(branch)["guest"].get("pr")
        if not pr:
            return ("withdrawn" if self.svc.branches.withdrawn(branch) else "published"), None
        live, adapter = self.svc.auth.live_token(self.account), self.svc.auth.adapter
        try:
            now = adapter.pr_state(live[0], PullRequest(str(pr["number"]), pr.get("url", ""), "open")) if live and adapter else None
        except HostError:
            return "", None
        state = now.state if now else ""
        if state == "open" and not self.ref_exists(f"refs/remotes/origin/{branch}"):
            return "withdrawn", None  # somebody deleted the branch: nothing more can go there
        return {"merged": "published", "closed": "withdrawn"}.get(state, ""), now.head if state == "merged" else None

    def _too_late(self, had: str | None, last: str | None) -> str | None:
        """Something this person wrote that was sent, and isn't in what was published (`last`): merged on the host
        a moment before. The commit from which on it is missing."""
        if not had or not last or not self._commit_of_ref(last) or self.ok(["merge-base", "--is-ancestor", had, last]):
            return None
        mine = (self.identity or FALLBACK_IDENTITY)[1]
        if mine not in self.out(["log", "--no-merges", "--format=%ae", f"{last}..{had}"]).splitlines():
            return None
        return self.out(["merge-base", had, last], check=False) or None

    def _guest_over(self, branch: str, how: str, last: str | None = None) -> None:
        """A draft that this person helped with was published or taken back: they are in their own work
        again. Everything that was sent is the author's to go on with. What wasn't yet goes after it when
        the draft was only taken back, and else into this person's own. So does what came too late for what was
        published (`last`): the author may be done with that draft."""
        with self.lock:
            said, here = self._know(branch)["guest"], (self.guest() or {}).get("branch") == branch
            if here:
                self.commit()
            head, had = self._commit_of(branch), self._had(branch)
            if since := self._too_late(had, last):
                had = since
            rest = head if head and had and head != had else None
            if here:
                self._go_home()
        moved, check = [], []
        sent = not rest or how == "withdrawn" and self._send(branch)
        with self.lock:
            if not sent:
                self.commit()
                moved, check = self._move_here(had, rest, said["person"], how == "published")
            self._forget_guest(branch)
            if how == "published":  # a page that still has something typed for it sends that here
                self.over = [x for x in self.over if x != branch][-19:] + [branch]
            if here or moved:
                self.ended = {"branch": branch, "person": said["person"], "title": said["title"], "how": how, "at": util.now(),
                              "moved": moved[:MAX_LISTED], "more": max(0, len(moved) - MAX_LISTED), "check": check[:MAX_LISTED]}
            self._save()
        if here:
            self.catch_up()
            self.fetched_refs = None
        if here or moved:
            self.svc.events.publish(self.account, "guest", self.ended)
            self._went()

    def _move_here(self, since: str, head: str, person: str, published: bool) -> tuple[list, list]:
        """What was written from `since` to `head` into this person's own draft (under the lock): the pages
        that changed, and those of them where the same lines were different here. There the newer words
        stand; the others are in the page's history."""
        up = self.upstream_ref() if published else None
        if up and not self.ok(["merge-base", "--is-ancestor", up, "HEAD"]):  # it was written on what is on main now
            try:
                self._merge_in(self.head(), self.out(["rev-parse", up]))
            except GitCoreError:
                log.info("%s: main waits, what was written in another draft comes in without it", self.account)
        own = self.head()
        # This person's own work as if it were made from `since`: git compares the two from there on.
        mine = self.out(["commit-tree", f"{own}^{{tree}}", "-p", since, "-m", "Own work"], env=self.env())
        tree, conflicts, _ = self._merge_tree(head, mine)
        if conflicts:
            texts = {path: self._settle(path, st, always=True) for path, st in conflicts.items()}
            tree = self._with_files(tree, {path: (st[2][0], self._store(texts[path])) if texts[path] is not None else st.get(2) or st.get(3) for path, st in conflicts.items()})
        if tree == self.out(["rev-parse", f"{own}^{{tree}}"]):
            return [], []
        branch = self._ensure_branch()
        msg = f"Written in {person + chr(39) + 's' if person else 'another'} draft"
        commit = self.out(["commit-tree", tree, "-p", own, "-m", msg], env=self.env())
        self._go_to(commit)
        self.last_commit = {"sha": commit, "message": msg, "at": util.now(), "branch": branch}
        return _split_z(self.g(["diff", "--name-only", "-z", own, commit]).stdout), sorted(conflicts)

    def _switch(self, there: dict | None) -> dict:
        """The same in your own checkout: git switch, with what git says when it can't."""
        with self.lock:
            self.commit()
            name = there["branch"] if there else self.base_branch()
            args = ["switch", "-q", name] if self._commit_of(name) else ["switch", "-q", "-c", name, "--track", f"origin/{name}"]
            p = self.g(args, check=False)
            if p.returncode != 0:
                said = [x.strip() for x in p.stderr.decode("utf-8", "replace").splitlines() if x.strip()]
                raise GitCoreError("git could not open it: " + " ".join(said)[:600].removeprefix("error: ").removeprefix("fatal: "), 409)
            self.current_branch()
        self._went()
        return self.status()

    # ---- remote work -------------------------------------------------------------------------

    def _remote(self) -> tuple[str, dict] | None:
        """Where pushes go and the credentials for it, or None when this can't push now."""
        if self.local:
            return ("origin", {}) if self.has_origin() else None
        cfg = self.svc.cfg
        if cfg.token_host:
            live = self.svc.auth.live_token(self.account)
            if not live:
                return None
            token, user = live
            return cfg.upstream(), {"token": token, "username": user, "host": self.svc.mirror.host}
        return cfg.hosted_repo, {}

    def _tip(self) -> tuple:
        """(branch, your own draft, its newest commit, the copy's commit when it is on no branch, {the drafts
        of others that you help with: their newest commit here}),
        remembered until git changes the copy (saving a page changes none of it): the background loop
        asks for everyone every TICK. Not in a local checkout, which is also changed by whatever else you use."""
        version, now = self.lock.git_version, time.monotonic()  # the version from before looking
        tip = self._tip_was
        if tip and tip[0] is version and now - tip[1] < TIP_FOR:
            return tip[2]
        branch = self.current_branch()
        draft = branch if self.on_bundle(branch) else self._away.get("home") if self._is_away(branch) else None
        found = (branch, draft, self._commit_of(draft) if draft else None, self.head() if branch is None else None, {b: self._commit_of(b) for b in self._guests()})  # nothing asks for main's
        if not self.local:
            self._tip_was = (version, now, found)
        return found

    def backup_due(self) -> bool:
        return self._backup_due() or bool(self._to_send())

    def _to_send(self) -> list[str]:
        """The drafts of others where something was written that they don't have yet."""
        return [b for b in self._guests() if self._unsent(b) and util.now() - (self._know(b).get("backup") or {}).get("at", 0) >= BACKUP_EVERY
                and not (self.clash and self.clash[0] == b) and not ((stuck := self._know(b).get("stuck")) and stuck["tip"] == self._commit_of_ref(f"refs/remotes/origin/{b}"))]

    def _backup_due(self) -> bool:
        branch, head = self._tip()[1:3]
        if util.now() - (self._know(branch).get("backup") or {}).get("at", 0) < BACKUP_EVERY:
            return False
        if self.clash and self.clash[0] == branch:  # it would be refused until that is settled
            return False
        return bool(branch) and bool(head) and head != (self._know(branch).get("backup") or {}).get("pushed")

    def backup_push(self) -> bool:
        if guests := self._to_send():
            sent = [self._send(b) for b in guests]
            if not self._backup_due():
                return all(sent)
        branch = self.draft()
        if not branch:
            return False
        remote = self._remote()
        if not remote:
            return False
        for last in (False, True):
            head = self._commit_of(branch)
            if not head:  # published meanwhile
                return False
            try:
                err = self._push_branch(branch, head, *remote)
                break
            except Raced as e:
                err = str(e)
                if last:
                    break
                if not self._know(branch).get("had"):
                    branch = self._rename_draft(branch)
                    continue
                if self.away():  # taken in when it is opened again
                    self._note(branch, backup={**(self._know(branch).get("backup") or {}), "at": util.now()})
                    return False
                if self._bring(True, check=False):
                    self.catch_up()
                if self.clash:  # waits for the person, who is asked in the editor: until then there is nothing wrong
                    return False
        was = self._know(branch).get("backup") or {}
        self._note(branch, backup={"at": util.now(), "branch": branch, "pushed": was.get("pushed") if err else head,
                                   "ok": not err, "error": err.splitlines()[-1][:300] if err else ""})
        with self.lock:
            self._save()
        if err and self._auth_failed(err):
            self._token_rejected()
        self.svc.publish_status(self)
        return not err

    @staticmethod
    def _auth_failed(err: str) -> bool:
        low = err.lower()
        return "authentication failed" in low or "could not read username" in low or " 401" in low or " 403" in low

    def _token_rejected(self):
        live = self.svc.auth.live_token(self.account)
        if live and isinstance(live[0], Bearer):
            return  # renewed by itself; whether the login is over is for the host to say (GitService.recheck)
        self.token_state = "rejected"
        self.svc.auth.drop_token(self.account)
        self.svc.events.publish(self.account, "token", {"state": "rejected"})

    def _mirror_refs(self) -> bytes:
        """Where the mirror has the branches this copy follows: the base branch, this editor's own
        drafts (backups; a new draft's name must not be one of them), and the one that is open."""
        also = [f"refs/heads/{b}" for b in {*([self._away["branch"]] if self._away else []), *self._guests()}]
        return self.git.run(["for-each-ref", "--format=%(objectname) %(refname)", f"refs/heads/{self.base_branch()}",
                             "refs/heads/" + self.bundle_prefix().rstrip("/"), *also], git_dir=self.svc.mirror.dir).stdout

    def fetch(self, force: bool = False) -> dict | None:
        """Fetch upstream (through the mirror in server mode). Returns the upstream info.
        `force`: refresh the shared mirror even if another user's fetch just did (an explicit request).
        Without it (the background fetch, every editor's every fetch_interval), a copy whose branches
        did not move upstream is left alone, and the answer is None. Access is checked either way."""
        check = force or util.now() - self.checked_at >= self.svc.fetch_every
        got = self._bring(force, check)
        if got is None:
            return None
        if check:
            self.checked_at = self.fetched_at
        fetched, refs = got
        if self.pr and not self._landing and not self.local and self.svc.cfg.token_host and not self.away():
            self._check_pr()
        if not self.publishing:  # (then the draft goes first)
            for branch in self._guests():
                if not self._away or self._away["branch"] != branch:
                    self._look_after(branch)
        if self._away:
            self._follow()
            fetched = fetched or self.fetched_refs is None  # back home
        if not fetched:
            self.svc.publish_status(self)  # when it was last looked at
            return None
        if self.reading():
            self.fetched_refs = refs
            return None
        self.catch_up()
        if self.away():  # what is on main is for the author to take in
            self.fetched_refs = refs
            self.svc.publish_status(self)
            return None
        info = self.upstream_info()
        up = info.get("sha") if info else None
        if up and up != self.upstream_seen and info["behind"]:
            self.upstream_seen = up
            with self.lock:
                self._save()
            self.upstream_untold = not self.svc.events.listening(self.account)  # reading: told when the editor opens
            self.svc.events.publish(self.account, "upstream", info)
        self.fetched_refs = refs  # only now: a fetch that failed on the way is done again
        self.svc.publish_status(self)
        return info

    def _bring(self, force: bool, check: bool = True, since: int | None = None) -> tuple | None:
        """Upstream's branches into this copy: (whether they had to be fetched, _mirror_refs()), or
        None when that can't be (fetch_error or token_state says why). `check`: ask the host whether
        this person still has access. `since`: see Mirror.refresh."""
        cfg, refs = self.svc.cfg, None
        self.fetched_at = util.now()
        try:
            if self.local:
                if not self.has_origin():
                    return None
                self.g(["fetch", "-q", "--prune", "--no-tags", "origin"])
            else:
                auth = {}
                if cfg.token_host:
                    live = self.svc.auth.live_token(self.account)
                    if not live:
                        self.token_state = "missing"
                        return None
                    token, user = live
                    if check:
                        token = self.svc.recheck(self.account, token)
                        if not token:
                            return None
                    auth = {"token": token, "username": user}
                self.svc.mirror.refresh(auth.get("token"), auth.get("username", ""), force=force, since=since)
                self.svc.auth.reconcile()
                if not os.path.isdir(self.work):  # removed by reconcile
                    return None
                refs = self._mirror_refs()  # read before fetching: a move in between is seen next time
                if force or refs != self.fetched_refs:
                    self.g(["fetch", "-q", "--prune", "--no-tags", "origin"])
            self.fetch_error = ""
            self.token_state = "ok"
        except GitError as e:
            self.fetch_error = (e.stderr.splitlines() or [str(e)])[-1][:300]
            if self._auth_failed(e.stderr):
                self._token_rejected()
            self.svc.publish_status(self)
            return None
        return force or refs is None or refs != self.fetched_refs, refs

    def upstream_info(self) -> dict | None:
        up = self.upstream_ref()
        if not up:
            return None
        sha = self.out(["rev-parse", up])
        head = self.head()
        if head:
            behind = int(self.out(["rev-list", "--count", f"HEAD..{up}"]) or 0)
            files = _split_z(self.g(["diff", "--name-only", "-z", f"HEAD...{up}"]).stdout) if behind else []
            authors = self.out(["log", "--format=%an", f"HEAD..{up}"]).splitlines() if behind else []
        else:
            behind = int(self.out(["rev-list", "--count", up]) or 0)
            files = _split_z(self.g(["ls-tree", "-r", "-z", "--name-only", up]).stdout)
            authors = self.out(["log", "--format=%an", up]).splitlines()
        return {"sha": sha, "branch": self.base_branch(), "behind": behind, "files": files[:MAX_LISTED], "more_files": max(0, len(files) - MAX_LISTED),
                "authors": list(dict.fromkeys(authors))[:10]}

    def update(self) -> dict:
        """Merge upstream's base branch into the working branch. The merge is worked out first with
        `git merge-tree`, which touches neither the working copy nor the branch: when the same lines
        changed on both sides nothing changes, and the conflicts come back (409) for resolve(). In a draft
        of somebody else, only what was added to that."""
        if self.reading():
            self._at_home()
        self.commit()
        if self.has_origin():
            self.fetch(force=True)
            # Never compare against what an old fetch left behind.
            if self.fetch_error:
                raise GitCoreError("could not reach upstream: " + self.fetch_error, 502)
            if self.token_state != "ok":
                raise GitCoreError("could not reach upstream: your access token is missing or was rejected", 502)
        with self.lock:
            taken = self._take_in(self.current_branch())
            up = None if self.guest() else self.upstream_ref()
            if not up and not taken:
                return {"merged": False, "reason": "no upstream branch yet"}
            head = self.head()
            if not up or head and int(self.out(["rev-list", "--count", f"HEAD..{up}"]) or 0) == 0:
                if not taken:
                    return {"merged": False, "reason": "already up to date"}
            else:
                self._merge_in(head, self.out(["rev-parse", up]))
        self.svc.events.publish(self.account, "files", {})
        self.svc.publish_status(self)
        return {"merged": True}

    def _merge_in(self, head: str | None, theirs: str, publishing: bool = False, shared: list | None = None) -> None:
        """Merge `theirs` into the working branch (under the lock); 409 with the conflicts, untouched.
        It is main, or the draft's own branch upstream (`shared`: who added to it)."""
        branch = self.current_branch() or "HEAD"
        msg = f"Merge {self.base_branch()} into {branch}" if shared is None else f"Merge what {' and '.join(shared) or 'others'} added to {branch}"
        if head:
            tree, conflicts, settled = self._merge_tree(head, theirs)
            if conflicts:
                info = self._conflict_info(head, theirs, conflicts, shared)
                if publishing:
                    info["publishing"] = True
                raise GitCoreError("the same lines changed here and upstream", 409, info)
            if settled:
                self._go_to(self.out(["commit-tree", tree, "-p", head, "-p", theirs, "-m", msg], env=self.env()))
                self._merged(theirs, shared)
                return
        p = self.g(["-c", "commit.gpgsign=false", "merge", "-q", "--no-verify", "--no-edit", "-m", msg, theirs], check=False, env=self.env())
        if p.returncode != 0:
            if self.ok(["rev-parse", "-q", "--verify", "MERGE_HEAD"]):
                self.g(["merge", "--abort"], check=False)
            err = p.stderr.decode("utf-8", "replace").strip()
            raise GitCoreError("the update could not be merged: " + ((err.splitlines() or ["merge failed"])[-1][:300]))
        self._merged(theirs, shared)

    def _merged(self, theirs: str, shared: list | None) -> None:
        if shared is None:
            self.upstream_seen = theirs
        else:
            self.clash = None
            self._note(self.on, had=theirs)
        self._save()

    # ---- conflicts -----------------------------------------------------------------------------

    def _go_to(self, commit: str) -> None:
        """The branch and the files to a commit made on top of the branch."""
        if self.g(["merge", "--ff-only", "-q", commit], check=False).returncode != 0:
            raise GitCoreError("the working copy changed while merging: try again", 409)

    def _with_files(self, tree: str, blobs: dict) -> str:
        """The tree with other content, {path: (mode, blob), or None for a file that goes}, made in a
        separate index."""
        index = os.path.join(self.out(["rev-parse", "--absolute-git-dir"]), "docs-editor-merge-index")
        util.remove(index)
        env = {**self.env(), "GIT_INDEX_FILE": index}
        try:
            self.g(["read-tree", tree], env=env)
            for path, got in blobs.items():
                if got:
                    self.g(["update-index", "--add", "--cacheinfo", f"{got[0]},{got[1]},{path}"], env=env)
                else:
                    self.g(["update-index", "--force-remove", "--", path], env=env)
            return self.out(["write-tree"], env=env)
        finally:
            util.remove(index)

    def _store(self, text: str) -> str:
        return self.out(["hash-object", "-w", "--stdin"], stdin=text.encode("utf-8"))

    def _sides(self, st: dict) -> list | None:
        """The texts of a conflicted page, [base ("" for none), ours, theirs], when both sides have it."""
        try:
            return [self.g(["cat-file", "blob", st[k][1]]).stdout.decode("utf-8") if k in st else "" for k in (1, 2, 3)] if 2 in st and 3 in st else None
        except UnicodeDecodeError:
            return None

    def merge_page(self, path: str, base: str, ours: bytes, theirs: bytes) -> bytes:
        """A page that was being written while it changed here, when nobody is there any more to ask: both,
        and where the same lines changed, `ours`. `base`: the version (a blob) that it was made from."""
        try:
            st = {n: ("100644", x if isinstance(x, str) else self.out(["hash-object", "-w", "--stdin"], stdin=x)) for n, x in ((1, base), (2, ours), (3, theirs))}
            text = self._settle(path, st, always=True)
        except GitError:  # the version it was made from is not known here
            text = None
        if text is None:
            return ours
        text = text.replace("\r\n", "\n")
        return (text.replace("\n", "\r\n") if b"\r\n" in ours else text).encode("utf-8")

    def _settle(self, path: str, st: dict, always: bool = False) -> str | None:
        """A page that only conflicts because both sides commented on it: its text, with the comments of
        both. None when the text itself conflicts (`always`: ours has the word then)."""
        texts = self._sides(st) if path.lower().endswith(".md") and 120000 not in {int(m) for m, _ in st.values()} else None
        if not texts or not (always or any("<!-- comments" in t for t in texts)):
            return None
        (b, was), (o, mine), (t, other) = ((text.rstrip() + "\n", threads) for text, threads in map(comments.split, texts))
        if o == t or t == b:
            text = o
        elif o == b:
            text = t
        else:
            blobs = [self._store(x) for x in (o, b, t)]
            p = self.g(["merge-file", "-p", "-q", *(["--ours"] if always else []), "--object-id", *blobs], check=False)
            if p.returncode != 0:  # the same lines, or a git that can't do it this way: for the person to settle
                return None
            text = p.stdout.decode("utf-8")
        return comments.joined(text, comments.merge(was, mine, other))

    def _merge_tree(self, ours: str, theirs: str) -> tuple[str, dict, bool]:
        """(merged tree, {path: {stage: (mode, blob)}} for the conflicted paths ({} when clean), whether
        there were more, which are settled: git itself would not merge these)."""
        p = self.g(["merge-tree", "--write-tree", "-z", "--no-messages", ours, theirs], check=False)
        if p.returncode not in (0, 1):
            raise GitCoreError("the update could not be worked out: " + p.stderr.decode("utf-8", "replace").strip()[-300:])
        parts = p.stdout.split(b"\0")
        tree, conflicts = parts[0].decode(), {}
        for rec in parts[1:]:
            if not rec:
                break
            meta, path = rec.split(b"\t", 1)
            mode, blob, stage = meta.decode().split()
            conflicts.setdefault(path.decode("utf-8", "replace"), {})[int(stage)] = (mode, blob)
        settled = {}
        for path, st in conflicts.items():
            text = self._settle(path, st)
            if text is not None:
                settled[path] = (st[2][0], self._store(text))
        if settled:
            tree = self._with_files(tree, settled)
            conflicts = {p: st for p, st in conflicts.items() if p not in settled}
        return tree, conflicts, bool(settled)

    def _conflict_info(self, ours: str, theirs: str, conflicts: dict, shared: list | None = None) -> dict:
        """What the resolution view needs: the three commits and, per path, which sides have it.
        `upstream`: what the other side is called, and `shared` that it is not main."""
        base = self.out(["merge-base", ours, theirs])
        files = []
        for path in sorted(conflicts):  # all of them: resolve() needs a choice for each
            st = conflicts[path]
            files.append({"path": path, "base": 1 in st, "ours": 2 in st, "theirs": 3 in st, "text": path.lower().endswith(".md")})
        return {"conflicts": [f["path"] for f in files], "files": files, "ours": ours, "theirs": theirs, "base": base,
                "branch": self.current_branch() or "", "upstream": self.base_branch() if shared is None else " and ".join(shared) or "the host",
                "shared": shared is not None, "of": (self.guest() or {}).get("person", "")}

    def resolve(self, ours: str, theirs: str, choices: dict) -> dict:
        """Finish an update whose conflicts the user resolved. `choices`: {path: {"content": text} |
        {"take": "ours" | "theirs"} | {"delete": true}}, one for every conflicted path. The merge
        commit is built from the merged tree with those files replaced (in a separate index), and
        the branch moves to it (fast-forward), so the working copy never holds conflict markers.
        If the branch or upstream moved meanwhile in a way that matters, 409 with the new conflicts."""
        from .files import MAX_MD, check_path

        # Object ids only (never options or rev expressions); and see below: theirs must be upstream
        # as it is, and ours one of this copy's own commits.
        if not (isinstance(ours, str) and isinstance(theirs, str) and isinstance(choices, dict)
                and OID.fullmatch(ours) and OID.fullmatch(theirs)):
            raise GitCoreError("bad request", 400)
        if self.reading():
            self._at_home()
        self.commit()  # what was typed while resolving goes in first
        with self.lock:
            up = None if self.guest() else self.upstream_ref()
            head = self.head()
            branch = self.current_branch() or "HEAD"
            shared = self.clash[2] if self.clash and self.clash[1] == theirs and self._news(branch) == theirs else None
            if not (up or shared is not None) or not head:
                raise GitCoreError("nothing to resolve", 409)
            if (shared is None and self.out(["rev-parse", up]) != theirs) or not self.ok(["merge-base", "--is-ancestor", ours, "HEAD"]):
                raise GitCoreError("upstream changed again: look at the conflicts once more", 409, self._fresh(head))
            tree, conflicts, _ = self._merge_tree(head, theirs)
            if set(conflicts) != set(choices):
                raise GitCoreError("the conflicts changed: look at them once more", 409, self._fresh(head))
            if head != ours and _split_z(self.g(["diff", "--name-only", "-z", ours, head, "--", *conflicts]).stdout):
                raise GitCoreError("you changed a conflicted page meanwhile: look at it once more", 409, self._fresh(head))
            blobs = {}
            for path, c in choices.items():
                st = conflicts[path]
                if not isinstance(c, dict):
                    raise GitCoreError("bad resolution for " + path, 400)
                if c.get("delete") is True:
                    blobs[path] = None
                    continue
                if c.get("take") in ("ours", "theirs"):
                    blobs[path] = side = st.get(2 if c["take"] == "ours" else 3)  # None: that side deleted it
                    if not side or not path.lower().endswith(".md"):
                        continue
                    text = None
                elif isinstance(c.get("content"), str):
                    try:
                        check_path(path)
                    except FileError as e:
                        raise GitCoreError(f"{path}: {e}", e.status) from None
                    text = c["content"]
                    if not path.lower().endswith(".md") or len(text.encode("utf-8")) > MAX_MD:
                        raise GitCoreError(f"{path}: only Markdown pages can be edited here", 400)
                else:
                    raise GitCoreError("bad resolution for " + path, 400)
                # The comments of both sides, whatever the text became.
                texts = self._sides(st)
                threads = comments.merge(*(comments.split(x)[1] for x in texts)) if texts else {}
                if text is not None or threads:
                    if text is None:
                        text = texts[1 if c["take"] == "ours" else 2]
                    text = comments.joined(comments.without(text), threads) if threads else text
                    blobs[path] = ("100644", self._store(text))
            final = self._with_files(tree, blobs)
            what = f"{self.base_branch()} into" if shared is None else f"what {' and '.join(shared) or 'others'} added to"
            msg = f"Merge {what} {branch}\n\nResolved: " + ", ".join(sorted(choices)[:MAX_LISTED])
            commit = self.out(["commit-tree", final, "-p", head, "-p", theirs, "-m", msg], env=self.env())
            p = self.g(["merge", "--ff-only", "-q", commit], check=False)
            if p.returncode != 0:
                raise GitCoreError("the working copy changed while merging: try again", 409, self._fresh(self.head()))
            self._merged(theirs, shared)
            self.last_commit = {"sha": commit, "message": msg.split("\n", 1)[0], "at": util.now(), "branch": branch}
            self._save()
        self.svc.events.publish(self.account, "files", {})
        self.svc.publish_status(self)
        return {"merged": True}

    def _fresh(self, head) -> dict:
        news = self._news(self.current_branch())
        for theirs, shared in ((news, self.clash[2] if self.clash else []), (None if self.guest() else self.upstream_ref(), None)):
            if theirs:
                theirs = self.out(["rev-parse", theirs])
                _, conflicts, _ = self._merge_tree(head, theirs)
                if conflicts:
                    if shared is not None:
                        self.clash = (self.on, theirs, shared)
                    return self._conflict_info(head, theirs, conflicts, shared)
        return {"conflicts": []}

    # ---- publish -------------------------------------------------------------------------------

    def strategy(self) -> str:
        """"pr": through the host's pull requests; "direct": a squash commit pushed to main."""
        return "pr" if not self.local and self.svc.cfg.token_host else "direct"

    def _target(self) -> str | None:
        """What the draft is published onto: upstream's main, or (local, no remote) the local main."""
        up = self.upstream_ref()
        if up or self.has_origin():
            return up
        ref = f"refs/heads/{self.base_branch()}"
        return ref if self.ref_exists(ref) else None

    def _changes_since(self, base: str | None, head: str) -> list[tuple[str, list[str]]]:
        if not base:
            base = self.out(["hash-object", "-t", "tree", "--stdin"], stdin=b"")  # the empty tree
        return gitdiff.between(self.g, base, head)

    def _suggest(self, changes, head: str, base: str | None) -> str:
        verbs = {"A": "Add", "D": "Delete", "R": "Move"}
        code, paths = changes[0]
        name = gitdiff.titles(self.g, [(base if code == "D" and base else head, paths[-1])])[0]
        kinds = {c for c, _ in changes}
        verb = verbs.get(kinds.pop(), "Update") if len(kinds) == 1 else "Update"
        if len(changes) == 1:
            return clean_title(f"{verb} {name}")
        rest = len(changes) - 1
        return clean_title(f"{verb} {name} and {rest} other {'page' if rest == 1 else 'pages'}")

    @staticmethod
    def _change_list(changes) -> str:
        words = {"A": "added", "D": "deleted", "R": "moved", "C": "copied"}
        lines = [f"- {' → '.join(p)} ({words.get(c, 'edited')})" for c, p in changes[:MAX_LISTED]]
        if len(changes) > MAX_LISTED:
            lines.append(f"- … and {len(changes) - MAX_LISTED} more")
        return "\n".join(lines)

    def _own(self, branch: str | None) -> bool:
        """A branch you chose yourself (locally): the editor commits there, and publishes nothing."""
        return self.local and branch != self.base_branch() and not self.on_bundle(branch)

    def _mine(self, head: str, theirs: str | None) -> tuple[str | None, list]:
        """(where the draft left main, what it changed since)."""
        base = self.out(["merge-base", head, theirs], check=False) or None if theirs else None
        return base, self._changes_since(base, head)

    def publish_preview(self) -> dict:
        """What Publish would do: the draft's changes against main, a suggested title, the open PR.
        `since` and `head` are the commits with the pages as they were and as they are."""
        self._at_home()
        if self._own(self.current_branch()):
            raise GitCoreError("there is no draft to publish", 409)
        self.commit()
        with self.lock:
            branch = self.current_branch()
            head = self.head()
            target = self._target()
            theirs = self.out(["rev-parse", target]) if target else None
            base, changes = self._mine(head, theirs) if head and self.on_bundle(branch) else (None, [])
            files = gitdiff.files(self.g, changes[:MAX_PREVIEW], base, head)
            if self.in_review() and files:
                gitdiff.count_open(self.g, head, files)
            helped = [name for name, _ in self._helpers(theirs, head)] if changes else []
            behind = int(self.out(["rev-list", "--count", f"{head}..{theirs}" if head else theirs]) or 0) if theirs else 0
            self._ask_again_known(branch, head)
            return {"branch": branch, "since": base, "head": head, "base": self.base_branch(), "strategy": self.strategy(), "files": files,
                    "more_files": max(0, len(changes) - MAX_PREVIEW), "behind": behind, "title": self._suggest(changes, head, base) if changes else "", "pr": self.pr, "review": self.review, "can_ask": not self.local, "asked": self.asked, "was": self._know(branch).get("was"), "helped": helped,
                    "answers": self._said(False, branch, head)["answers"]}

    def published(self, path) -> dict:
        """What the page at `path` is compared with while it is written: where the draft left main
        (`since`), and the page's name there (`from`), or None for a page that is new. Nothing is
        committed for it."""
        from .files import check_path

        check_path(path)
        with self.lock:
            _, head, _ = self._work_state()
            ahead, behind = self._ahead_behind(head)
            base, changes = self._left(head, ahead, behind)
            for src, dst in reversed(self.moves):
                if path == dst or path.startswith(dst + "/"):
                    path = src + path[len(dst):]
            path = next((p[0] for c, p in changes if c == "R" and p[-1] == path), path)
            return {"since": base, "from": path if base and self.ok(["cat-file", "-e", f"{base}:{path}"]) else None}

    # ---- taking a change back --------------------------------------------------------------------

    def discard(self, tree, path, find=None) -> dict:
        """Make one page as it is on main again (where the draft left it): an edited or deleted one
        gets its text back, a new one goes, a moved one returns and the links to it with it. Nothing
        is lost: it is one more commit on the draft, and `undo` is what undo_discard() takes."""
        from . import relink

        with self.lock:
            self._still(self.current_branch())
            self.commit()
            head, target = self.head(), self._target()
            base, changes = self._mine(head, self.out(["rev-parse", target]) if target else None) if self.on_bundle(self.current_branch()) and head else (None, [])
            code, paths = next(((c, p) for c, p in changes if p[-1] == path), (None, None))
            if not code:
                raise GitCoreError("there is nothing to discard: this page is as it was", 404)
            touched = set(paths)
            if code == "R":
                old, new = paths
                if tree.exists(old):
                    raise GitCoreError(f"another page has its former name now ({old}): move that one first", 409)
                tree.move(new, old)
                touched.update(relink.relink(tree, new, old, find))
                self._bring_back(base, [old])
            elif code in "AC":
                tree.remove(path)
            else:
                self._bring_back(base, [path])
            self._tidy(tree, [path])
            self.note_change(sorted(touched))
            self.commit()
            return self._taken_back(head, touched)

    def _tidy(self, tree, gone: list) -> None:
        """The folders these pages were the last ones in go with them: git knows no empty folders."""
        for p in gone:
            while (p := posixpath.dirname(p)):
                try:
                    tree.remove(p)
                except FileError:  # not empty, or gone already
                    break

    def undo_discard(self, tree, since, head, paths) -> dict:
        """The pages again as they were at `since`, one of the draft's commits, unless they changed
        after `head`, the commit that discarded them."""
        from .files import check_path

        if not (isinstance(since, str) and isinstance(head, str) and OID.fullmatch(since) and OID.fullmatch(head)
                and isinstance(paths, list) and 0 < len(paths) <= 5000 and all(isinstance(p, str) for p in paths)):
            raise GitCoreError("bad request", 400)
        for p in paths:
            check_path(p)
        with self.lock:
            self._still(self.current_branch())
            self.commit()
            if not all(self.ok(["merge-base", "--is-ancestor", c, "HEAD"]) for c in (since, head)):
                raise GitCoreError("the draft was published or closed meanwhile", 409)
            if _split_z(self.g(["diff", "--name-only", "-z", head, "HEAD", "--", *paths]).stdout):
                raise GitCoreError("the page was changed meanwhile: its earlier version is in its history", 409)
            there = set(_split_z(self.g(["ls-tree", "-r", "-z", "--name-only", "--full-tree", since, "--", *paths]).stdout)) & set(paths)
            was = self.head()
            for p in paths:
                if p not in there and tree.exists(p):
                    tree.remove(p)
            self._bring_back(since, sorted(there))
            self._tidy(tree, [p for p in paths if p not in there])
            self.note_change(sorted(paths))
            self.commit()
            return self._taken_back(was, paths)

    def _still(self, branch) -> None:
        self._at_home()
        if self.publishing:
            raise GitCoreError("the draft is being published: try again in a moment", 409)
        if self._own(branch):
            raise GitCoreError("this branch is yours: take changes back with git", 409)

    def _bring_back(self, commit: str | None, paths: list) -> None:
        if paths:
            self.g(["restore", f"--source={commit}", "--worktree", "--", *paths])

    def _taken_back(self, was: str, paths) -> dict:
        self.svc.events.publish(self.account, "files", {})
        return {"undo": {"since": was, "head": self.head(), "paths": sorted(paths)}}

    def publish(self, title, description, review=False) -> dict:
        """Publish the draft (see the module notes). 409 with conflicts when upstream must be merged
        in first and the same lines changed; the resolution view then calls this again.
        `review`: send it for a review instead, or change what was asked: {people: account ids, note, again: those
        of them who are to look at it again, after their answer}, or True for nobody by name."""
        title, description = clean_title(title), clean_description(description)
        if review:
            if self.local:
                raise GitCoreError("there is nobody here to ask for a review", 409)
            review = review if isinstance(review, dict) else {}
            people = self.svc.people.named(self.account, review.get("people") or [], (self.asked or {}).get("people", []))
            if people is None:
                raise GitCoreError("somebody in the list can't be asked any more: choose again", 409)
            again = review.get("again") if isinstance(review.get("again"), list) else []
            review = {"people": people, "note": clean_description(review.get("note")), "again": [p["account"] for p in people if p["account"] in again]}
        if not title and (was := self.pr or self.asked):  # one that was in review goes with what was written for it
            title, description = was.get("title") or "", description or was.get("description") or ""
        with self._one_at_a_time():
            if self.review != bool(review):
                self.review = bool(review)
                with self.lock:
                    self._save()
            self.commit()  # before anything that can fail or take long
            self._drop_resolved()
            return self._publish(title, description, review or None)

    @contextlib.contextmanager
    def _one_at_a_time(self):
        """While the draft is published, sent for a review or taken back: no other git task of this person."""
        if not self.busy.acquire(timeout=30):  # the background job (commit, backup, fetch) first
            raise GitCoreError("another git task is running: try again in a moment", 409)
        try:
            with self.lock:
                self._at_home()
                self.publishing = True
            yield
        finally:
            self.publishing = self._landing = False
            self.busy.release()
            self.svc.publish_status(self)

    def _drop_resolved(self) -> None:
        """The comments that were resolved on the pages of this draft go before it is published."""
        with self.lock:
            head, target = self.head(), self._target()
            if not head or not self.on_bundle(self.current_branch()):
                return
            _, changes = self._mine(head, self.out(["rev-parse", target]) if target else None)
            paths = {p[-1] for c, p in changes if c != "D" and p[-1].lower().endswith(".md")}
            # (only those with comments are read)
            found = self.g(["grep", "-l", "-z", "--full-name", "-e", "^<!-- comments", head], check=False).stdout if paths else b""
            blobs = {}
            for path in paths & {name.split(":", 1)[1] for name in _split_z(found)}:
                try:
                    text = self.g(["cat-file", "blob", f"{head}:{path}"]).stdout.decode("utf-8")
                except UnicodeDecodeError:
                    continue
                left = comments.drop_resolved(text)
                if left != text:
                    blobs[path] = ("100644", self._store(left))
            if blobs:
                tree = self._with_files(head, blobs)
                self._go_to(self.out(["commit-tree", tree, "-p", head, "-m", f"Resolved comments removed from {len(blobs)} page{'' if len(blobs) == 1 else 's'}"], env=self.env()))
        if blobs:
            self.svc.events.publish(self.account, "files", {})

    def _publish(self, title, description, review) -> dict:
        """In three parts. Everyone publishes to the same main, so one at a time per server: racing
        only makes the losers merge and push again (and after PUBLISH_TRIES, give up). But only what
        has to be in turn is: the last merge of main and the landing. What takes long (above all
        asking the host) comes before the queue, where conflicts show at once too, or after it.
        Pushes to main from outside this server are not in the queue: those are retried."""
        svc, pr, since = self.svc, None, 0
        if not self.local:  # locally nobody else is waiting
            since = svc.mirror.started
            self.fetch(force=True)  # also: is this person still allowed to
            self._main_known()
            self._landing = True
            for attempt in range(PUBLISH_TRIES):
                draft = self._draft(title, description)
                if draft.empty:
                    return self._nothing_new(draft)
                try:
                    if self.strategy() == "pr":
                        pr = self._open_pr(draft, review["note"] if review else "")
                        if review:
                            self._ask_host(draft, review)
                    elif review:
                        self._ask_here(draft, review, review["people"])
                    break
                except Raced:
                    if attempt == PUBLISH_TRIES - 1:
                        raise
                    self._bring(True, check=False)
                    self._main_known()
            if review:
                self.fetch(force=True)  # the others can see it at once
                return {"published": False, "review": True, "pr": self.pr, "asked": self.asked}
        if not svc.publish_lock.acquire(timeout=PUBLISH_WAIT):
            raise GitCoreError("many people are publishing right now: try again in a moment", 409)
        try:
            for attempt in range(PUBLISH_TRIES):
                last = attempt == PUBLISH_TRIES - 1
                # A fetch of before will do while nobody published after it. If main did move
                # otherwise, the push or the host's merge says so, and the next round asks again.
                if self.has_origin():
                    self._bring(True, check=False, since=max(since, svc.mirror.landed) if attempt == 0 else None)
                    self._main_known()
                draft = self._draft(title, description)
                if draft.empty:
                    break
                if self.strategy() == "pr":
                    landed = self._publish_pr(pr, draft, attempt > 0, last)
                    if isinstance(landed, dict):
                        return landed
                else:
                    landed = self._publish_direct(draft, last)
                if landed:
                    if not self.local:
                        svc.mirror.landed = svc.mirror.started  # a fetch from here on has it
                    break
        finally:
            svc.publish_lock.release()
        return self._nothing_new(draft) if draft.empty else self._landed(draft, landed)

    # ---- asking for a review -----------------------------------------------------------------------

    def _ask_here(self, draft, review: dict, people: list) -> None:
        """The request as a commit on the draft's branch (asks.py), for `people`; Raced as _push_draft()."""
        draft.head = self._ask_commit(Ask(ASKED, draft.title, review["note"], [(p["account"], p["name"]) for p in people], again={p["account"]: 0 for p in people if p["account"] in review["again"]}))
        self._push_draft(draft)
        if self.strategy() != "pr":
            self._remember_ask(draft, review)

    def _ask_commit(self, ask: Ask) -> str:
        """An empty commit with the request, unless it says so already. Returns the draft's newest."""
        with self.lock:
            head = self.head()
            now = self._ask_at(head)
            if now and not ask.again and message(replace(now, again={})) == message(ask):
                return head
            new = self.out(["commit-tree", f"{head}^{{tree}}", "-p", head, "-m", message(ask)], env=self.env())
            self.g(["update-ref", "-m", "docs editor: review", "HEAD", new, head])
            return new

    def _ask_at(self, head: str) -> Ask | None:
        return self.svc.branches.asks.newest(self.git, {"cwd": self.work}, self._target(), head)

    def _ask_again_known(self, branch: str | None, head: str | None) -> None:
        """A request that stands on the branch and isn't remembered (git.json was lost, or this is another
        computer) is known again."""
        if self.local or self.strategy() == "pr" or self.asked or not head or not self.on_bundle(branch):
            return
        ask = self._ask_at(head)
        if ask and ask.state == ASKED:
            self._note(branch, asked={"title": ask.title, "description": "", "note": ask.note, "at": ask.at, "people": [{"account": a, "name": n, "login": ""} for a, n in ask.people]})
            self._save()

    def _remember_ask(self, draft, review: dict, refused: dict | None = None) -> None:
        people = [{**p, **({"refused": refused[p["account"]]} if refused and p["account"] in refused else {})} for p in review["people"]]
        with self.lock:
            self._note(draft.branch, was=None, asked={"title": draft.title, "description": draft.words, "note": review["note"], "at": util.now(), "people": people})
            self._save()

    def _ask_host(self, draft, review: dict) -> None:
        """The people and the note on the pull request. Whom the host doesn't ask is asked on the branch."""
        def person(p):
            return Person(p["account"].split("-", 1)[1], p["login"], p["name"])

        before = {p["account"]: p for p in (self.asked or {}).get("people", [])}
        now = {p["account"] for p in review["people"]}
        again = [p for p in review["people"] if p["account"] in review["again"]]
        add = [p for p in review["people"] if p not in again and (p["account"] not in before or before[p["account"]].get("refused"))]
        drop = [p for a, p in before.items() if a not in now and not p.get("refused")]
        pr, refused = PullRequest(self.pr["number"], self.pr.get("url", ""), "open"), {}
        with self._host() as (adapter, token):
            if add or drop:
                said = adapter.ask(token, pr, [person(p) for p in add], [person(p) for p in drop])
                refused = {p["account"]: said[person(p).id] for p in add if person(p).id in said}
            for p in again:
                try:
                    adapter.ask_again(token, pr, person(p))
                except BadToken:
                    raise
                except HostError as e:
                    refused[p["account"]] = str(e)
            self._remember_ask(draft, review, refused)
            if (self.pr.get("note") or "") != review["note"]:
                adapter.note_pr(token, pr, self.pr.get("note") or "", review["note"])
                with self.lock:
                    self._note(draft.branch, pr={**self.pr, "note": review["note"]})
                    self._save()
        self.svc.branches.asked_again(draft.branch, [person(p) for p in again if p["account"] not in refused])
        self.svc.branches.news()
        left = [p for p in review["people"] if p["account"] in refused]
        stands = self._ask_at(self.head())
        if left or stands and stands.state == ASKED and stands.people:
            self._ask_here(draft, review, left)

    def answer(self, branch: str, good: bool, note, seen=None) -> dict:
        """What this person says about somebody's draft in review: Looks good, or Please change something, with a
        note. What they wrote in it goes to its author first. On a host it is a review there, and else a commit
        on the branch (asks.py). `seen`: the commit they had before them, when the draft isn't open here."""
        note = clean_description(note)
        there = self.svc.branches.find(self, branch)
        if not there or not there.get("guest"):
            if there and there["mine"]:
                raise GitCoreError("this is your own draft: somebody else says whether it looks good", 409)
            if self.svc.branches.reviews(self.account)[1]:
                raise GitCoreError("the host can't be asked right now whether this draft is in review: try again in a moment", 502)
            raise GitCoreError("this draft is not in review any more", 404)
        if not self.busy.acquire(timeout=30):
            raise GitCoreError("another git task is running: try again in a moment", 409)
        try:
            here = (self.guest() or {}).get("branch") == branch
            if here:
                self.commit()
            if self._unsent(branch) and not self._send(branch):
                if who := self._know(branch).get("stuck", {}).get("who") or (self.clash and self.clash[0] == branch and self.clash[2]):
                    raise GitCoreError(f"{' and '.join(who)} changed this draft in the same places as you did, so what you wrote isn't there yet. "
                                       "Edit the draft, press Resolve at the top, and finish your review after that.", 409)
                raise GitCoreError("what you wrote in this draft could not be sent yet: try again in a moment", 502)
            commit = self._commit_of(branch) if here else seen if self.svc.branches.holds(branch, seen) else there["tip"]
            if there["pr"]:
                me = self.account.split("-", 1)[1]
                with self._host() as (adapter, token):
                    adapter.answer(token, PullRequest(there["pr"]["number"], there["pr"]["url"], "open"), me, good, note, commit)
            else:
                me = self.account
                self._answer_here(branch, Answer(me, "", good, note, 0, commit))
            self.svc.branches.answered(branch, Answer(me, (self.identity or FALLBACK_IDENTITY)[0], good, note, util.now(), commit))
        finally:
            self.busy.release()
        return {"answered": True, "status": self.status()}

    def _answer_here(self, branch: str, a: Answer) -> None:
        """An empty commit with the answer on top of the draft as it is upstream."""
        remote, ref = self._remote(), f"refs/heads/{branch}"
        for last in (False, False, True):
            self._bring(True, check=False)
            tip = self._commit_of_ref(f"refs/remotes/origin/{branch}")
            if not remote or not tip:
                raise GitCoreError("this draft is not in review any more", 404)
            new = self.out(["commit-tree", f"{tip}^{{tree}}", "-p", tip, "-m", asks.answer_message(a)], env=self.env())
            p = self.g(["push", "-q", "--no-verify", f"--force-with-lease={ref}:{tip}", remote[0], f"{new}:{ref}"], check=False, **remote[1])
            if p.returncode == 0:
                break
            err = p.stderr.decode("utf-8", "replace").strip()
            if last or not lost_push_race(err):
                raise GitCoreError("your answer could not be sent: " + (err.splitlines() or ["push failed"])[-1][:300], 502)
        self._bring(True, check=False)

    def withdraw(self) -> dict:
        """Take the draft back from review: its pull request is closed, and it is only its author's again."""
        with self._one_at_a_time():
            if not self.in_review():
                raise GitCoreError("this draft isn't in review", 409)
            self.commit()
            branch, pr = self.current_branch(), self.pr
            if pr:
                with self._host() as (adapter, token):
                    now = adapter.pr_state(token, PullRequest(pr["number"], pr.get("url", ""), "open"))
                    if now.state == "open":
                        adapter.close_pr(token, now)
                if now.state == "merged":
                    with self.lock:
                        self._pr_is(now, branch)
                    raise GitCoreError("it was published meanwhile", 409)
            elif self._bring(True, check=False):  # what was answered until now belongs to this request, not to the next one
                with self.lock:
                    try:
                        self._take_in(branch, publishing=True)
                    except GitCoreError as e:
                        log.info("what others added to the draft of %s is not in it yet: %s", self.account, e)
            self._unask()
            for last in (False, False, True) if not pr else ():  # (with a pull request the next backup will do)
                try:
                    self._push_draft(Draft(self.current_branch(), self.head(), None, "", ""))
                    break
                except Raced:
                    if last:
                        raise
                    self._bring(True, check=False)
                    with self.lock:
                        self._take_in(self.current_branch(), publishing=True)
            self._taken_from_review()
            self.svc.branches.news()
            if not pr:
                self.fetch(force=True)  # nobody else finds it any more
        return {"withdrawn": True, "pr": pr}

    def _unask(self, state: str = WITHDRAWN) -> None:
        """A request on the branch no longer stands."""
        head = self.head()
        ask = self._ask_at(head) if head else None
        if ask and ask.state == ASKED:
            self._ask_commit(Ask(state))

    def _taken_from_review(self) -> None:
        with self.lock:
            was = self.asked or self.pr and {k: self.pr.get(k, "") for k in ("title", "description", "note")} | {"people": []}
            self._note(self.on, pr=None, asked=None, was=was)
            self._save()

    def _main_known(self) -> None:
        """After a fetch for publishing: never go by what an old one left behind."""
        if self.fetch_error:
            raise GitCoreError("could not reach upstream: " + self.fetch_error, 502)
        if self.token_state != "ok":
            raise GitCoreError("log in again to publish: the host needs your token", 409)

    def _draft(self, title, description) -> Draft:
        """Commit, merge main in (409 with the conflicts), and what there is to publish then."""
        with self.lock:
            self.commit()
            branch, head = self.current_branch(), self.head()
            if not self.on_bundle(branch) or not head:
                raise GitCoreError("there is no draft to publish", 409)
            if self._take_in(branch, publishing=True):
                head = self.head()
            target = self._target()
            theirs = self.out(["rev-parse", target]) if target else None
            if self.local and theirs:
                local_base = f"refs/heads/{self.base_branch()}"
                if target != local_base and self.ref_exists(local_base) and not self.ok(["merge-base", "--is-ancestor", local_base, theirs]):
                    raise GitCoreError(f"your local {self.base_branch()} has commits that are not on the remote yet: push them first", 409)
            if theirs and not self.ok(["merge-base", "--is-ancestor", theirs, head]):
                if target and not target.startswith("refs/remotes/"):
                    raise GitCoreError(f"{self.base_branch()} has commits made outside the editor: merge it into {branch} first", 409)
                self._merge_in(head, theirs, publishing=True)
                head = self.head()
            changes = self._changes_since(theirs, head)
            if not changes:
                return Draft(branch, head, theirs, "", "", empty=True)
            title = title or self._suggest(changes, head, theirs)
            return Draft(branch, head, theirs, title, "\n\n".join(x for x in (description, "Pages:\n" + self._change_list(changes)) if x), words=description, helped=self._helpers(theirs, head),
                         reviewed=bool(self.asked) and self.strategy() == "direct" and not self.local)

    def _helpers(self, theirs: str | None, head: str) -> tuple:
        """Who else wrote in a draft, more than comments: (name, address), the first one first."""
        own = {self.identity[1].lower()} if self.identity else {m[1].lower() for m in [re.search(r"<([^<>]*)>", self.out(["var", "GIT_AUTHOR_IDENT"], check=False))] if m}
        return tuple(gitdiff.wrote(self.g, [head, *([f"^{theirs}"] if theirs else [])], own)[:20])

    def _nothing_new(self, draft) -> dict:
        self._drop_backup(draft.branch)
        self._finish(draft.branch, draft.head, draft.theirs)
        return {"published": False, "reason": f"{self.base_branch()} already has every change in this draft"}

    def _landed(self, draft, squash) -> dict:
        """The draft is on main (as commit `squash`, or True: through a pull request). Nobody waits
        for what is left: the branch on the host goes, and the copy goes to the new main."""
        out = {"published": True, "title": draft.title}
        self.svc.branches.news()
        if squash is True:
            out["pr"] = {**self.pr, "state": "merged"}
        else:
            out["commit"] = squash
        self._drop_backup(draft.branch)
        got = self._bring(True, check=False, since=None if self.local else self.svc.mirror.landed) if self.has_origin() else None
        up = self.upstream_ref() if got else None
        base = self.out(["rev-parse", up]) if up else None
        if squash is True:
            if not base:  # not reachable just now: the next fetch finds the pull request merged and goes on from there
                return {**out, "kept_draft": False}
        elif not base or not self.ok(["merge-base", "--is-ancestor", squash, base]):
            base = squash
        return {**out, "kept_draft": self._finish(draft.branch, draft.head, base)}

    def _drop_backup(self, branch) -> None:
        """Delete the draft's branch on the host, unless somebody added to it meanwhile: that is taken in
        when the draft ends here (_finish)."""
        had = self._know(branch).get("had") if branch else None
        remote = self._remote() if had else None
        if remote:
            url, auth = remote
            ref = f"refs/heads/{branch}"
            if self.g(["push", "-q", "--no-verify", f"--force-with-lease={ref}:{had}", url, "--delete", ref], check=False, **auth).returncode == 0:
                self.g(["update-ref", "-d", f"refs/remotes/origin/{branch}"], check=False)

    def _publish_direct(self, draft, last) -> str | None:
        """A squash commit on top of main: pushed to the remote, or (local, no remote) main moves.
        Returns it, or None when main moved first."""
        base, theirs = self.base_branch(), draft.theirs
        with self.lock:
            tree = self.out(["rev-parse", f"{draft.head}^{{tree}}"])
            squash = self.out(["commit-tree", tree, *(["-p", theirs] if theirs else []), "-m", f"{draft.title}\n\n{draft.message()}"], env=self.env())
        if not self.has_origin():
            with self.lock:
                p = self.g(["update-ref", "-m", "docs editor: publish", f"refs/heads/{base}", squash, theirs or ""], check=False)
            if p.returncode != 0:
                return None if not last else self._raise_moved()
            return squash
        remote = self._remote()
        if not remote:
            raise GitCoreError("log in again to publish: the host needs your token", 409)
        url, auth = remote
        p = self.g(["push", "-q", "--no-verify", url, f"{squash}:refs/heads/{base}"], check=False, **auth)
        if p.returncode != 0:
            err = p.stderr.decode("utf-8", "replace")
            if lost_push_race(err):
                return None if not last else self._raise_moved()
            if self._auth_failed(err):
                self._token_rejected()
            if "protected" in err.lower() or "GH006" in err or "GH013" in err:
                raise GitCoreError(f"{base} is protected on the host, so it can't be pushed to directly", 409)
            raise GitCoreError("publishing failed: " + ((err.strip().splitlines() or ["push failed"])[-1][:300]), 502)
        return squash

    def _raise_moved(self):
        raise GitCoreError(f"{self.base_branch()} kept changing while publishing: try again", 409)

    @contextlib.contextmanager
    def _host(self):
        """(adapter, token) for the host's API, with its errors as ours."""
        adapter, live = self.svc.auth.adapter, self.svc.auth.live_token(self.account)
        if not adapter or not live:
            raise GitCoreError("log in again to publish: the host needs your token", 409)
        try:
            yield adapter, live[0]
        except BadToken:
            try:
                if self.svc.auth.refused(self.account, live[0]):  # renewed by another request, in the middle of this
                    raise GitCoreError("your login was just renewed: try again", 503)
            except HostError as e:
                raise GitCoreError(f"the host: {e}", 502) from None
            self.svc.token_over(self.account, live[0])
            raise GitCoreError(f"the host no longer accepts your {'login' if isinstance(live[0], Bearer) else 'token'}: log in again", 401) from None
        except HostError as e:
            raise GitCoreError(f"the host: {e}", 502) from None

    def _push_draft(self, draft) -> None:
        remote = self._remote()
        if not remote:
            raise GitCoreError("log in again to publish: the host needs your token", 409)
        try:
            err = self._push_branch(draft.branch, draft.head, *remote)
        except Raced:
            if self._know(draft.branch).get("had"):
                raise
            draft.branch = self._rename_draft(draft.branch)
            err = self._push_branch(draft.branch, draft.head, *remote)
        if err:
            if self._auth_failed(err):
                self._token_rejected()
            raise GitCoreError("pushing the draft failed: " + err.splitlines()[-1][:300], 502)
        with self.lock:
            self._note(draft.branch, backup={"at": util.now(), "branch": draft.branch, "pushed": draft.head, "ok": True, "error": ""})
            self._save()

    def _open_pr(self, draft, note: str = "") -> PullRequest:
        """Push the draft; its open pull request, or a new one, with the note above its text."""
        self._push_draft(draft)
        with self._host() as (adapter, token):
            pr = None
            if self.pr and self.pr.get("branch") == draft.branch:
                pr = adapter.pr_state(token, PullRequest(self.pr["number"], self.pr.get("url", ""), "open"))
                pr = pr if pr.state == "open" else None
            base = self.base_branch()
            pr = pr or adapter.find_pr(token, draft.branch, base)
            new = not pr
            pr = pr or adapter.create_pr(token, draft.branch, base, draft.title, "\n\n".join(x for x in (note, draft.body) if x))
        self.svc.branches.news()
        self._remember_pr(pr, draft.branch, draft, note if new else None)
        return pr

    def _publish_pr(self, pr, draft, again: bool, last: bool) -> dict | bool | None:
        """Squash-merge the pull request. True, None when the host could not (main moved), or the
        answer when it has to wait for a review. `again`: look the pull request up anew."""
        pushed = False
        try:
            if again:
                pr = self._open_pr(draft)
            elif self.backup.get("pushed") != draft.head:  # main was merged in, or more was typed
                self._push_draft(draft)
                pushed = True
        except Raced:
            if last:
                raise
            return None
        with self._host() as (adapter, token):
            try:
                try:
                    adapter.merge_pr(token, pr, draft.title, draft.message(), draft.head)
                except NotMergeable:
                    if not pushed:
                        raise
                    # Hosts notice a push to an open pull request a moment later.
                    for _ in range(HEAD_TRIES):
                        now = adapter.pr_state(token, pr)
                        if now.head == draft.head or now.state != "open":
                            break
                        adapter.sleep(adapter.WAIT)
                    adapter.merge_pr(token, pr, draft.title, draft.message(), draft.head)
            except NeedsReview as e:
                return {"published": False, "review": True, "pr": self.pr, "reason": str(e)}
            except NotMergeable as e:
                if last:
                    raise GitCoreError(f"the host could not merge the pull request: {e}", 409) from None
                return None
        return True

    def _remember_pr(self, pr: PullRequest, branch: str, draft: Draft | None = None, note: str | None = None) -> None:
        """`note`: what its text there begins with, None: as it was."""
        with self.lock:
            words = {"title": draft.title, "description": draft.words} if draft else {k: (self.pr or {}).get(k, "") for k in ("title", "description")}
            words["note"] = (self.pr or {}).get("note", "") if note is None else note
            self._note(branch, pr={**pr.to_json(), "branch": branch, **words})
            self._save()

    def _check_pr(self) -> None:
        """A pull request left for review: once it is merged, back to main; once closed, forget it."""
        live, was = self.svc.auth.live_token(self.account), self.pr
        adapter = self.svc.auth.adapter
        if not live or not adapter or not was:
            return
        try:
            now = adapter.pr_state(live[0], PullRequest(was["number"], was.get("url", ""), "open"))
        except HostError:
            return
        with self.lock:
            self._pr_is(now, was.get("branch"))

    def _pr_is(self, now: PullRequest, branch: str) -> None:
        if self.current_branch() != branch or not self.pr:  # another one was opened meanwhile: when this one is again
            return
        if now.state == "open":
            if now.head != self.pr.get("head"):
                self._remember_pr(now, branch)
            return
        pr = {**self.pr, "state": now.state}
        if now.state == "merged":
            up = self.upstream_ref()
            kept = self._finish(branch, now.head, self.out(["rev-parse", up]) if up else None)
            self.svc.events.publish(self.account, "published", {"pr": pr, "kept_draft": kept})
        else:
            with self.lock:
                self._unask()
                self._taken_from_review()
            self.svc.events.publish(self.account, "published", {"pr": pr})

    def _finish(self, branch: str, published: str, new_base: str | None) -> bool:
        """The draft is on main now: back to main and the bundle branch is gone. Returns True when
        the draft was kept instead, because edits came in after `published`, from here or from others
        who added to it (they publish next)."""
        with self.lock:
            self.commit()
            here, waits = self.current_branch() == branch, None
            if here:
                try:
                    self._take_in(branch)
                except GitCoreError:
                    log.info("what others added to the draft of %s waits until it can be merged", self.account)
                waits = self._news(branch)
            # (merged on the host, it can be ahead of this copy: with what others added last)
            kept = not (here and new_base and not waits and self.ok(["merge-base", "--is-ancestor", "HEAD", published]))
            had = self._know(branch).get("had") if waits else published
            if not kept:
                p = self.g(["switch", "-q", "-C", self.base_branch(), new_base], check=False)
                if p.returncode == 0:
                    self.g(["branch", "-q", "-D", branch], check=False)
                    self.done.append(branch)
                    self.current_branch()
                else:
                    kept = True
            if kept and new_base:
                self._go_on(branch, published, new_base)
            if kept and here and not self.local:
                self._unask(PUBLISHED)  # what goes on is a draft again
            self.drafts.pop(branch, None)
            if kept:
                self._note(branch, had=had)
            else:
                self.clash = None
            if new_base:
                self.upstream_seen = new_base
            self._save()
        self.svc.events.publish(self.account, "files", {})
        self.svc.publish_status(self)
        return kept

    def _go_on(self, branch, published, new_base) -> None:
        """A draft that goes on after `published` landed on main. Git doesn't know that the squash
        commit there is this same work, and would find the pages edited since in conflict with it.
        So merge main in as what it is: `published` and what others did since."""
        head = self.head()
        if self.current_branch() != branch or head == published or not self.ok(["merge-base", "--is-ancestor", published, head]):
            return
        try:
            same = self.out(["commit-tree", f"{new_base}^{{tree}}", "-p", published, "-p", new_base, "-m", f"Merge {self.base_branch()} into {branch}"], env=self.env())
            self._merge_in(head, same)
        except (GitCoreError, GitError):  # others changed the same lines after it landed: for the next publish
            log.info("the draft of %s goes on without the newest main", self.account)

    # ---- status ------------------------------------------------------------------------------

    def _work_state(self) -> tuple[str | None, str | None, int]:
        """(branch, head commit, pending changes). One git call in server mode: every open page asks
        for the status after every save, so each call saved here counts."""
        if not self.local:
            p = self.g(["status", "--porcelain=v2", "--branch", "--no-ahead-behind", "-z", "--untracked-files=all", NO_SUBMODULES], check=False)
            if p.returncode == 0:
                branch, head, paths = self._parse_status(p.stdout)
                self._unsaved = (self.lock.git_version, paths)
                self._seen_on(branch)
                return branch, head, len(paths)
        return self.current_branch(), self.head(), self._pending_count()

    @staticmethod
    def _parse_status(out: bytes) -> tuple[str | None, str | None, set]:
        """(branch, head commit, the paths changed)."""
        branch = head = None
        paths = set()
        items = iter(_split_z(out))
        for e in items:
            if e.startswith("# branch.oid "):
                head = e[len("# branch.oid "):]
            elif e.startswith("# branch.head "):
                branch = e[len("# branch.head "):]
            elif not e.startswith("# "):
                # "? path", or a letter and 7 (changed), 8 (renamed) or 9 (unmerged) fields before the path.
                paths.add(e.split(" ", {"?": 1, "2": 9, "u": 10}.get(e[0], 8))[-1])
                if e.startswith("2 "):
                    next(items, None)  # a rename is followed by the old path, as an item of its own
        return None if branch == "(detached)" else branch, None if head == "(initial)" else head, paths

    def _ahead_behind(self, head: str | None) -> tuple[int, int]:
        """Commits only on the working copy's branch, and only on upstream's base branch."""
        # Server mode skips asking whether the ref exists: the count itself fails when it doesn't.
        up = self.upstream_ref() if self.local else f"refs/remotes/origin/{self.base_branch()}"
        if up:
            args = ["--left-right", f"{head}...{up}"] if head else [up]
            p = self.g(["rev-list", "--count", *args, "--"], check=False)
            if p.returncode == 0:
                n = [int(x) for x in p.stdout.split()]
                return (n[0], n[1]) if head else (0, n[0])
        return (int(self.out(["rev-list", "--count", head, "--"])) if head else 0), 0

    def _committed(self, head: str | None, ahead: int, behind: int) -> set:
        """The paths in which the draft's commits differ from main."""
        return {p[-1] for _, p in self._left(head, ahead, behind)[1]}

    def _left(self, head: str | None, ahead: int, behind: int) -> tuple[str | None, list]:
        """_mine() for main as it is now, worked out once per commit: the status is asked for after
        every save."""
        key = (head, ahead, behind)
        if self._drafted[0] != key:
            base, changes = head, []
            if head and ahead:
                target = self._target() if self.local else f"refs/remotes/origin/{self.base_branch()}"
                try:
                    base, changes = self._mine(head, target)
                except GitError:  # a history that has nothing in common with main's
                    log.warning("what the draft of %s changed could not be worked out", self.account)
            self._drafted = (key, base, changes)
        return self._drafted[1:]

    def _once(self, changed: set) -> set:
        """Without the former names of pages that moved since the last commit."""
        def now(p):
            for src, dst in self.moves:
                if p == src or p.startswith(src + "/"):
                    p = dst + p[len(src):]
            return p

        return {p for p in changed if now(p) == p or now(p) not in changed or os.path.lexists(os.path.join(self.work, p))} if self.moves else changed

    def news_of_reviews(self) -> tuple:
        """(how many drafts of others wait for this person, who answered about theirs), as far as is known."""
        b, mine = self.svc.branches, (self._away or {}).get("home") or self.on
        return b.waiting(self), tuple((a.who, a.at, a.good, a.again) for a in b.answers(mine)) if mine and self._know(mine).keys() & {"pr", "asked"} else ()

    def _waiting(self) -> int:
        self.told = self.news_of_reviews()
        return self.told[0]

    def answers(self) -> list[dict]:
        """What was answered about this person's own draft, when that is what is open."""
        branch, _, head = self._tip()[:3]
        return self._said(False, branch, head)["answers"] if not self.local and not self._is_away(branch) else []

    def _said(self, guest: bool, branch: str | None, head: str | None) -> dict:
        """What was answered: to this person about their draft, or by them about the one they help with."""
        if self.local or not head or not (guest or self.in_review() and self.on_bundle(branch)):
            return {"answers": [], "answer": None}
        said = self.svc.branches.answers_to(self, branch, head)
        return {"answers": [], "answer": next((a for a in said if a["account"] == self.account), None)} if guest else {"answers": said, "answer": None}

    def status(self) -> dict:
        with self.lock:
            branch, head, pending = self._work_state()
            ahead, behind = self._ahead_behind(head)
            own, on = self._own(branch), self._opened(branch)
            guest = on["away"] and not on["readonly"]
            changed = set() if own or on["readonly"] else self._once(self._committed(head, ahead, behind) | (self.touched if self.local else self._unsaved[1]))
        return {
            "mode": "local" if self.local else "server",
            "branch": branch,
            "head": head,
            "base": self.base_branch(),
            "bundle": self.on_bundle(branch),
            "own": own,
            "on": on,  # when that is another branch, open to read, the rest says nothing
            "pending": pending,
            "changed": len(changed),  # pages and pictures that differ from main, about: publish_preview() knows
            "paths": sorted(changed)[:MAX_MARKED],
            "ahead": ahead,
            "behind": 0 if guest else behind,  # (the author's to take in)
            "unsent": guest and (pending > 0 or head != self._know(branch).get("had")),  # something the author doesn't have yet
            "wrote": guest and bool(self._know(branch).get("wrote")),  # something the author has
            "over": self.over,  # drafts of others that were published while this person helped with them
            "remote": self.has_origin(),
            "last_commit": self.last_commit,
            "backup": self.backup or None,
            "clash": {"authors": self.clash[2]} if self.clash and self.clash[0] == branch else None,
            "stuck": self.stuck(),  # what was written in drafts of others, and isn't there
            "fetched_at": self.fetched_at or None,
            "fetch_error": self.fetch_error,
            "token": self.token_state,
            "publish": self.strategy(),
            "pr": self.pr,
            "reviews": None if self.local else self._waiting(),  # drafts of others that wait for this person
            "asked": self.asked and {"at": self.asked.get("at"), "people": [p["name"] for p in self.asked["people"]]},
            **self._said(guest, branch, head),
        }


class GitService:
    """Owns the UserRepos and runs their background work."""

    def __init__(self, cfg, git, local_git, mirror, auth, events, spaces):
        self.cfg = cfg
        self.git = git
        self.local_git = local_git
        self.mirror = mirror
        self.auth = auth
        self.events = events
        self.spaces = spaces
        self.branches = Branches(cfg, git, local_git, mirror, auth)
        self.people = People(cfg, mirror, auth)
        self._looking, self._seen_reviews = threading.Lock(), None  # see _look_at_reviews()
        self.repos: dict[str, UserRepo] = {}
        self.active: dict[str, float] = {}
        self._lock = threading.Lock()
        self.publish_lock = lock_at(cfg.lock_path("publish")) if cfg.mode == "server" else FileLock(None)  # see UserRepo.publish
        self._stop = threading.Event()
        self._thread = None
        # Apart, so that a slow or unreachable host never holds up commits.
        self._pools = {"local": ThreadPoolExecutor(self._part(LOCAL_WORKERS), thread_name_prefix="git"),
                       "host": ThreadPoolExecutor(self._part(REMOTE_WORKERS if cfg.token_host else HOST_WORKERS), thread_name_prefix="git-host")}
        self.fetch_every = cfg.fetch_interval
        self.on_tick = None  # more periodic work (presence expiry)
        self.crowded = lambda account: False  # whether an account is nearly out of room (Quota)
        self.on_maintained = lambda account: None  # its housekeeping was done

    def _part(self, n: int) -> int:
        """This worker's part of `n` jobs at once, when there are several: they share the machine."""
        return -(-n // self.cfg.workers)

    def repo(self, account: str) -> UserRepo | None:
        """The account's repo once its working copy exists."""
        self.spaces.must_be_mine(account)
        local = self.cfg.mode == "local"
        r = self.repos.get(account)
        if r and (local or os.path.isdir(r.work)):
            return r
        work = self.spaces.work_dir(account)
        if not os.path.isdir(os.path.join(work, ".git")) and not (local and os.path.exists(os.path.join(work, ".git"))):
            with self._lock:
                self.repos.pop(account, None)
            return None
        # Under this copy's own lock, not everyone's: nearly every request comes through here.
        with self.spaces.lock(account):
            if not os.path.isdir(work):  # the person was removed while this waited
                with self._lock:
                    self.repos.pop(account, None)
                return None
            r = self.repos.get(account)
            if not r:
                r = UserRepo(self, account, work, local)
                with self._lock:
                    self.repos[account] = r
            return r

    def identify(self, account: str, login: str, name: str, email: str) -> None:
        """Remember who commits (from the session) for background commits."""
        r = self.repo(account)
        if not r:
            return
        ident = None if self.cfg.mode == "local" else [name or login or "Docs Editor", email or FALLBACK_IDENTITY[1]]
        if r.identity != ident or r.login != login:
            with r.lock:
                r.identity, r.login = ident, login
                r._save()

    def stored(self, account: str, path: str, blob: str) -> None:
        r = self.repos.get(account)
        if r:
            r.stored[path] = blob

    def seen(self, account: str) -> None:
        self.active[account] = util.now()

    def is_active(self, account: str) -> bool:
        return util.now() - self.active.get(account, 0) < ACTIVE_FOR or self.events.listening(account)

    def note_change(self, account: str, paths) -> None:
        r = self.repo(account)
        if r:
            r.note_change(paths)

    def publish_status(self, r: UserRepo) -> None:
        if not self.stopped() and self.events.listening(r.account):
            try:
                self.events.publish(r.account, "status", r.status())
            except GitError as e:
                log.warning("status of %s failed: %s", r.account, e)

    def recheck(self, account: str, token: str) -> str | None:
        """Host access, checked again on every fetch (S4). The token to go on with (another one when a
        login at the host was renewed), or None: stop the remote work."""
        if not self.auth.adapter:
            return token
        try:
            check, token = self.auth.ask_host(account, token)
        except BadToken:  # revoked or expired: a 401 from the host, not a guess from git's output
            self.token_over(account, token)
            return None
        except HostError as e:
            r = self.repos.get(account)
            if r:
                r.fetch_error = f"could not reach the host: {e}"
            return None
        ident = check.identity
        if util.account_key(ident.host, ident.id) != account or check.role != "editor":
            self.end_sessions(account, "write access removed on the host", "your write access to the repository was removed")
            return None
        return token

    def token_over(self, account: str, token: str) -> None:
        """The host no longer knows `token`, and Auth ended the sessions with it. (For a login at the
        host it has told them: on_over.)"""
        if not isinstance(token, Bearer):
            self.login_over(account, "the host no longer accepts your token: log in again with a new one")

    def login_over(self, account: str, reason: str = "the host no longer accepts your login") -> None:
        """Some of an account's sessions have ended. Its pages look whether theirs is one of them."""
        r = self.repos.get(account)
        if r and not any(s.account == account for s in self.auth.sessions.all()):
            r.token_state = "rejected"
        self.events.publish(account, "logout", {"reason": reason})

    def end_sessions(self, account: str, why: str, reason: str) -> None:
        self.auth.revoke(account, why)
        r = self.repos.get(account)
        if r:
            r.token_state = "rejected"
        self.events.publish(account, "logout", {"reason": reason})

    # ---- background loop -------------------------------------------------------------------

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="git-loop", daemon=True)
        self._thread.start()

    def stopped(self) -> bool:
        return self._stop.is_set()

    def stop(self) -> None:
        self._stop.set()
        for pool in self._pools.values():
            pool.shutdown(wait=False, cancel_futures=True)

    def _loop(self):
        while not self._stop.wait(TICK):
            try:
                self.tick()
            except Exception:
                log.exception("git background loop")

    def tick(self, wait: bool = False) -> None:
        """Start the due work: commits, backup pushes, fetches. `wait` waits for it (tests)."""
        if self.on_tick:
            self.on_tick()
        with self._lock:
            repos = list(self.repos.values())
        self._look_at_reviews(repos, wait)
        self._start([(r, "local", self._local_work) for r in repos if self._local_due(r)], wait)
        fetch, push = [], []
        for r in repos:
            if "host" in r.queued or r.busy.locked():
                continue
            if self._fetch_due(r):
                fetch.append(r)
            elif self._backup_due(r):
                push.append(r)
        # When many are due together, those that waited longest go first and the rest with the next ticks.
        fetch.sort(key=lambda r: r.fetched_at)
        most = max(10, math.ceil(len(repos) * TICK / min(FETCH_SPREAD, self.fetch_every / 2)))
        self._start([(r, "host", self._host_work) for r in push + fetch[:most]], wait)

    def _look_at_reviews(self, repos: list, wait: bool) -> None:
        """The host's list of what is in review is asked for now and then while anybody is here, and
        pages hear it when another number of drafts waits for them, or somebody answered about theirs."""
        here = [r for r in repos if self.is_active(r.account)] if self.cfg.mode == "server" else []
        if not here or not (self.branches.due() or self.branches.state() != self._seen_reviews) or not self._looking.acquire(blocking=False):
            return

        def look():
            try:
                if self.branches.due():
                    self.branches.look(random.choice(here))  # (not always the same one's login)
                self._seen_reviews = self.branches.state()
                for r in here:
                    if r.news_of_reviews() != r.told:
                        self.publish_status(r)
            except (GitError, GitCoreError, OSError) as e:
                log.warning("what is in review could not be looked at: %s", e)
            finally:
                self._looking.release()

        try:
            job = self._pools["host"].submit(look)
        except RuntimeError:  # stopped meanwhile
            self._looking.release()
            return
        if wait:
            job.result()

    def _start(self, jobs, wait: bool) -> None:
        futures = []
        for r, kind, work in jobs:
            # One at a time of a kind for each copy, waiting included: what waits for a slow host
            # would otherwise be put in line again with every tick.
            r.queued.add(kind)
            try:
                futures.append(self._pools[kind].submit(self._run, r, kind, work))
            except RuntimeError:  # stopped meanwhile
                r.queued.discard(kind)
        if wait:
            for f in futures:
                f.result()

    def _run(self, r: UserRepo, kind: str, work) -> None:
        try:
            work(r)
        except (GitError, GitCoreError, OSError) as e:
            if os.path.isdir(r.work):
                log.warning("git work for %s failed: %s", r.account, e)
            else:  # the person was removed
                self.forget(r.account)
        finally:
            r.queued.discard(kind)

    # What is due is asked again when the work begins: it may have waited, and a publish or a request
    # may have done it by then.

    def _local_due(self, r: UserRepo) -> bool:
        return "local" not in r.queued and (not r.looked or r.commit_due() or self._maintain_due(r))

    def _maintain_due(self, r: UserRepo) -> bool:
        return r.maintain_due() and not r.busy.locked() and (not self.is_active(r.account) or self.crowded(r.account))

    def _fetch_due(self, r: UserRepo) -> bool:
        return r.fetch_due() and self.is_active(r.account)

    def _backup_due(self, r: UserRepo) -> bool:
        return self.is_active(r.account) and r.backup_due()

    def _local_work(self, r: UserRepo) -> None:
        if not r.looked:
            r.look()
        if r.commit_due() and not r.publishing:  # a publish commits by itself
            r.commit()
        if self._maintain_due(r) and r.busy.acquire(blocking=False):
            try:
                r.maintain()
            finally:
                r.busy.release()

    def _host_work(self, r: UserRepo) -> None:
        if not r.busy.acquire(blocking=False):
            return
        try:
            if self._backup_due(r):
                r.backup_push()
            if self._fetch_due(r):
                r.fetch()
        finally:
            r.busy.release()

    def flush(self) -> None:
        """Commit every working copy's pending changes now (at shutdown), several at once: with a
        long commit_interval nearly everyone has some, and a service manager waits only so long."""
        with self._lock:
            repos = list(self.repos.values())

        def last(r):
            try:
                if not r.looked:
                    r.look()
                if r.first_change:
                    r.commit()
            except (GitError, GitCoreError, OSError) as e:
                log.warning("final commit for %s failed: %s", r.account, e)

        with ThreadPoolExecutor(self._part(FLUSH_WORKERS), thread_name_prefix="git-flush") as pool:
            list(pool.map(last, repos))

    def forget(self, account: str) -> None:
        with self._lock:
            self.repos.pop(account, None)
        self.active.pop(account, None)
