"""Phase 3: autocommits onto bundle branches, backup pushes, upstream notices, merging, the event
stream, token re-checks, and local mode on your own checkout. Real git repos; host APIs faked."""

import datetime
import json
import os
import shutil
import socket
import subprocess
import time
import unittest
from unittest import mock
from urllib.parse import quote

from app.server import config, util
from app.server.gitcore import UserRepo
from app.tests.support import Running, bare_repo_with_users, make_config, tempdir
from app.tests.test_server import fake_github

TODAY = datetime.date.today().isoformat()
ENV = {**os.environ, "GIT_AUTHOR_NAME": "Outsider", "GIT_AUTHOR_EMAIL": "o@x", "GIT_COMMITTER_NAME": "Outsider", "GIT_COMMITTER_EMAIL": "o@x"}


def git(*args, cwd=None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=True, env=ENV).stdout.decode().rstrip()


def prefix(c, login) -> str:
    """The client's draft branch prefix: docs/<login>-<account hash>/."""
    from app.server.gitcore import branch_slug

    return f"docs/{branch_slug(login, c.account)}/"


def put(c, path, data: bytes):
    return c.request("PUT", "/api/fs/file?path=" + quote(path), data, headers={"Content-Type": "application/octet-stream"})


def later(seconds):
    return mock.patch("app.server.util.now", return_value=util.now() + seconds)


class EventReader:
    """A raw /api/events stream, read event by event."""

    def __init__(self, port, cookie):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.sock.sendall(f"GET /api/events HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nCookie: {cookie}\r\n\r\n".encode())
        self.buf = b""
        head = self._until(b"\r\n\r\n")
        self.status = int(head.split(b" ", 2)[1])

    def _until(self, sep):
        while sep not in self.buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise EOFError
            self.buf += chunk
        out, self.buf = self.buf.split(sep, 1)
        return out

    def next(self, kind=None):
        end = time.monotonic() + 60  # pings go on for ever
        while time.monotonic() < end:
            block = self._until(b"\n\n").decode()
            fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":"))
            if "event" in fields and (kind is None or fields["event"] == kind):
                return fields["event"], json.loads(fields["data"])
        raise TimeoutError(f"no {kind} event")

    def close(self):
        self.sock.close()


class HostedGitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir()
        self.cfg = make_config(self.tmp.name)
        self.run_ = Running(self.cfg).__enter__()
        self.app = self.run_.app
        self.svc = self.app.gitsvc

    def tearDown(self):
        self.svc.stop()
        self.run_.__exit__()
        self.tmp.cleanup()

    def register(self, login):
        c = self.run_.client()
        st, _, body = c.post("/api/register", {"invite": self.app.accounts.create_invite(), "login": login, "name": login.title(), "email": f"{login}@example.com", "method": "key"})
        self.assertEqual(st, 200, body)
        c.refresh_csrf()
        c.account = body["user"]["account"]
        return c

    def repo(self, c) -> UserRepo:
        return self.svc.repo(c.account)

    def publish_upstream(self, files: dict, message="Upstream change"):
        """Someone else commits to main on the server-hosted repo."""
        w = os.path.join(self.tmp.name, "other")
        if not os.path.isdir(w):
            git("clone", "-q", self.cfg.hosted_repo, w)
            git("checkout", "-q", "-B", "main", cwd=w)
        else:
            git("pull", "-q", "origin", "main", cwd=w)
        for p, data in files.items():
            os.makedirs(os.path.dirname(os.path.join(w, p)) or w, exist_ok=True)
            with open(os.path.join(w, p), "wb") as f:
                f.write(data)
        git("add", "-A", cwd=w)
        git("commit", "-q", "-m", message, cwd=w)
        git("push", "-q", "origin", "HEAD:refs/heads/main", cwd=w)

    def test_a_gitmodules_git_cant_read_stops_nobody(self):
        """git reads it as soon as there is a submodule, and gives up on one that makes no sense."""
        a = self.register("ann")
        a.get("/api/fs/tree")
        w = os.path.join(self.tmp.name, "other")
        for i, text in enumerate((b"[broken", b'[submodule "x"]\n\tpath = x\n\turl = u\n\tupdate = !touch x\n')):
            shutil.rmtree(w, ignore_errors=True)  # a pull gives up on such a file as well
            self.publish_upstream({".gitmodules": text, "p.md": b"# P%d\n" % i})
            if not i:
                git("update-index", "--add", "--cacheinfo", "160000," + "1" * 40 + ",x", cwd=w)
                git("commit", "-q", "-m", "a submodule", cwd=w)
                git("push", "-q", "origin", "HEAD:refs/heads/main", cwd=w)
            self.assertEqual(a.post("/api/git/update")[0], 200)
            self.assertEqual(a.get("/api/site/page?path=p.md")[0], 200)
            self.assertEqual(put(a, "n.md", b"# N%d\n" % i)[0], 200)
            st, _, body = a.get("/api/git/status")
            self.assertEqual((st, body["pending"]), (200, 1))
            self.assertIsNotNone(self.repo(a).commit())
            self.assertEqual(a.post("/api/git/publish", {"title": "N"})[0], 200)
        self.assertIn("160000", git("ls-tree", "main", cwd=self.cfg.hosted_repo), "the submodule is still there")

    # ---- commits ---------------------------------------------------------------------------

    def test_first_commit_starts_a_bundle_branch(self):
        a = self.register("ann")
        put(a, "setup-guide.md", b"# Setup\n")
        r = self.repo(a)
        info = r.commit()
        self.assertEqual(info["branch"], f"{prefix(a, 'ann')}{TODAY}")
        self.assertEqual(info["message"], "Add setup-guide.md")
        work = r.work
        self.assertEqual(git("log", "-1", "--format=%an <%ae>|%cn", cwd=work), "Ann <ann@example.com>|Ann")
        put(a, "setup-guide.md", b"# Setup\n\nMore.\n")
        put(a, "other.md", b"# Other\n")
        a.post("/api/fs/move", {"from": "setup-guide.md", "to": "guide.md"})
        info = r.commit()
        self.assertEqual(info["branch"], f"{prefix(a, 'ann')}{TODAY}", "later commits stay on the branch")
        self.assertTrue(info["message"].startswith("Update 2 files") or "files" in info["message"])
        body = git("log", "-1", "--format=%B", cwd=work)
        self.assertIn("other.md", body)
        self.assertIn("guide.md", body)
        self.assertIsNone(r.commit(), "nothing left to commit")
        st = a.get("/api/git/status")[2]
        self.assertEqual((st["branch"], st["bundle"], st["pending"], st["ahead"]), (f"{prefix(a, 'ann')}{TODAY}", True, 0, 2))

    def test_autocommit_waits_for_the_interval(self):
        a = self.register("ann")
        put(a, "a.md", b"a")
        r = self.repo(a)
        self.svc.tick(wait=True)
        self.assertEqual((r.status()["pending"], r.last_commit), (1, None), "not yet: more may follow")
        with later(self.cfg.commit_interval - 5):
            put(a, "a.md", b"a, longer")
            self.svc.tick(wait=True)
        self.assertIsNone(r.last_commit, "not before the interval is over")
        with later(self.cfg.commit_interval + 1):  # counted from the first change, not the last
            self.svc.tick(wait=True)
        self.assertEqual(r.last_commit["message"], "Add a.md")
        self.assertEqual(r.status()["pending"], 0)

    def test_nothing_waits_uncommitted_for_a_restart(self):
        a = self.register("ann")
        put(a, "a.md", b"a")
        r = self.repo(a)
        self.assertEqual(r.status()["pending"], 1)
        self.svc.flush()  # what the server does when it is stopped
        self.assertEqual((r.status()["pending"], r.last_commit["message"]), (0, "Add a.md"))
        put(a, "b.md", b"b")
        self.svc.forget(a.account)  # killed instead: nothing in memory is left
        r = self.repo(a)
        self.svc.tick(wait=True)
        self.assertEqual((r.status()["pending"], r.last_commit["message"]), (0, "Add b.md"))

    def test_trash_and_temp_files_are_never_committed(self):
        a = self.register("ann")
        put(a, "a.md", b"a")
        r = self.repo(a)
        r.commit()
        a.post("/api/fs/move", {"from": "a.md", "to": ".trash/a.md"})
        info = r.commit()
        self.assertEqual(info["message"], "Delete a.md")
        self.assertNotIn("a.md", git("ls-tree", "-r", "--name-only", "HEAD", cwd=r.work))
        self.assertEqual(git("status", "--porcelain", "--untracked-files=all", cwd=r.work), "")

    def test_second_branch_on_the_same_day_gets_a_suffix(self):
        self.publish_upstream({"README.md": b"# Docs\n"})
        self.publish_upstream({"x.md": b"x"})
        w = os.path.join(self.tmp.name, "other")
        a = self.register("ann")
        git("push", "-q", "origin", f"HEAD:refs/heads/{prefix(a, 'ann')}{TODAY}", cwd=w)
        self.app.mirror.refresh(force=True)
        put(a, "a.md", b"a")
        self.assertEqual(self.repo(a).commit()["branch"], f"{prefix(a, 'ann')}{TODAY}-2")

    # ---- backup push -------------------------------------------------------------------------

    def test_backup_push_at_most_once_a_minute(self):
        a = self.register("ann")
        put(a, "a.md", b"a")
        r = self.repo(a)
        r.commit()
        self.assertTrue(r.backup_due())
        self.assertTrue(r.backup_push())
        branch = f"{prefix(a, 'ann')}{TODAY}"
        self.assertEqual(git("--git-dir", self.cfg.hosted_repo, "rev-parse", branch), r.head())
        put(a, "b.md", b"b")
        r.commit()
        self.assertFalse(r.backup_due(), "pushed less than a minute ago")
        with later(61):
            self.assertTrue(r.backup_due())
            self.svc.seen(a.account)
            self.svc.tick(wait=True)
        self.assertEqual(git("--git-dir", self.cfg.hosted_repo, "rev-parse", branch), r.head())
        self.assertNotEqual(git("--git-dir", self.cfg.hosted_repo, "rev-parse", "main"), r.head(), "main is never pushed")

    def test_background_fetch_leaves_a_copy_alone_when_nothing_moved(self):
        self.publish_upstream({"README.md": b"# Docs\n"})
        a = self.register("ann")
        put(a, "a.md", b"a")
        r = self.repo(a)
        r.commit()

        def fetches():
            self.app.mirror.last_try = 0  # ask upstream now, not once per FETCH_EVERY
            with mock.patch.object(r.git, "run", wraps=r.git.run) as run:
                info = r.fetch()
            return info, sum(1 for c in run.call_args_list if c.args[0][0] == "fetch" and c.kwargs.get("cwd") == r.work)

        self.assertEqual(fetches()[1], 1, "the first one since the server started")
        before = r.fetched_at
        with later(5):
            self.assertEqual(fetches(), (None, 0))
        self.assertGreater(r.status()["fetched_at"], before, "it was still looked at")
        self.publish_upstream({"up.md": b"# Up\n"})
        info, n = fetches()
        self.assertEqual((n, info["behind"], info["files"]), (1, 1, ["up.md"]))
        self.assertTrue(r.backup_push())
        self.assertEqual(fetches()[1], 1, "its own draft branch moved upstream")
        self.assertEqual(fetches()[1], 0)
        # A fetch that failed after git's part is not taken for done.
        self.publish_upstream({"up2.md": b"# Up\n"})
        with mock.patch.object(r, "upstream_info", side_effect=OSError), self.assertRaises(OSError):
            fetches()
        self.assertEqual(fetches()[0]["files"], ["up.md", "up2.md"])

    def test_edits_stay_in_their_own_copy_until_pushed(self):
        a = self.register("ann")
        b = self.register("bo")
        put(a, "secret-draft.md", b"draft")
        self.repo(a).commit()
        put(b, "b.md", b"b")
        rb = self.repo(b)
        rb.commit()
        rb.fetch(force=True)
        self.assertNotIn("secret-draft", git("log", "--all", "--name-only", "--format=", cwd=rb.work))
        self.assertNotIn("docs/ann", git("--git-dir", self.app.mirror.dir, "branch", "--format=%(refname:short)"))
        self.assertEqual(self.read_status(b)["ahead"], 1)

    def read_status(self, c):
        return c.get("/api/git/status")[2]

    # ---- upstream changes ---------------------------------------------------------------------

    def test_upstream_change_is_announced_to_that_user_only(self):
        self.publish_upstream({"README.md": b"# Docs\n"})
        a = self.register("ann")
        b = self.register("bo")
        put(a, "a.md", b"a")
        put(b, "b.md", b"b")
        ra, rb = self.repo(a), self.repo(b)
        ra.commit()
        rb.commit()
        ev_a = EventReader(self.run_.port, a.cookie)
        ev_b = EventReader(self.run_.port, b.cookie)
        self.assertEqual(ev_a.status, 200)
        self.assertEqual(ev_a.next("status")[1]["branch"], f"{prefix(a, 'ann')}{TODAY}")
        self.assertEqual(ev_b.next("status")[1]["branch"], f"{prefix(b, 'bo')}{TODAY}")
        self.publish_upstream({"guide/setup.md": b"# Setup\n"}, "Add setup")
        info = ra.fetch(force=True)
        self.assertEqual((info["behind"], info["files"], info["authors"]), (1, ["guide/setup.md"], ["Outsider"]))
        kind, data = ev_a.next("upstream")
        self.assertEqual(data["files"], ["guide/setup.md"])
        self.assertEqual(ev_a.next()[0], "status")
        ra.fetch(force=True)  # nothing new upstream: no second announcement
        self.assertEqual(ev_a.next()[0], "status")
        # Bo's stream got nothing about Ann: the next thing it sees is its own status.
        rb.commit()
        put(b, "c.md", b"c")
        self.assertEqual(ev_b.next()[0], "changed")
        ev_a.close()
        ev_b.close()

    def test_update_merges_upstream(self):
        self.publish_upstream({"README.md": b"# Docs\n"})
        a = self.register("ann")
        put(a, "a.md", b"a")
        r = self.repo(a)
        r.commit()
        self.publish_upstream({"new.md": b"new"})
        st, _, body = a.post("/api/git/update")
        self.assertEqual((st, body["merged"]), (200, True), body)
        with open(os.path.join(r.work, "new.md"), "rb") as f:
            self.assertEqual(f.read(), b"new")
        self.assertEqual(body["status"]["behind"], 0)
        self.assertEqual(a.post("/api/git/update")[2]["reason"], "already up to date")

    def test_update_with_a_conflict_changes_nothing(self):
        self.publish_upstream({"README.md": b"# Docs\n\nline\n"})
        a = self.register("ann")
        put(a, "README.md", b"# Docs\n\nAnn's line\n")
        r = self.repo(a)
        r.commit()
        head = r.head()
        self.publish_upstream({"README.md": b"# Docs\n\nTheir line\n"})
        st, _, body = a.post("/api/git/update")
        self.assertEqual((st, body["conflicts"]), (409, ["README.md"]))
        self.assertEqual(r.head(), head)
        with open(os.path.join(r.work, "README.md"), "rb") as f:
            self.assertEqual(f.read(), b"# Docs\n\nAnn's line\n")
        self.assertFalse(os.path.exists(os.path.join(r.work, ".git", "MERGE_HEAD")))

    def test_git_api_needs_an_editor(self):
        self.assertEqual(self.run_.client().get("/api/git/status")[0], 401)
        self.assertEqual(self.run_.client().get("/api/events")[0], 401)
        a = self.register("ann")
        a.csrf = None
        self.assertEqual(a.post("/api/git/commit")[0], 403)

    def test_at_most_four_event_streams(self):
        a = self.register("ann")
        streams = [EventReader(self.run_.port, a.cookie) for _ in range(4)]
        self.assertEqual([s.status for s in streams], [200] * 4)
        newest = EventReader(self.run_.port, a.cookie)
        self.assertEqual(newest.status, 200, "the newest page wins (a reload opens a stream before the old one is noticed gone)")
        self.assertEqual(streams[0].next("replaced")[0], "replaced")
        with self.assertRaises(EOFError):
            streams[0].next()
        self.assertEqual(len(self.app.events._subs[a.account]), 4)
        for s in streams + [newest]:
            s.close()

    def test_a_closed_page_gives_its_stream_back_soon(self):
        a = self.register("ann")
        slots = self.run_.srv.stream_slots
        with mock.patch("app.server.app.EVENT_CHECK", 0.2):
            ev = EventReader(self.run_.port, a.cookie)
            ev.next("status")
            free = slots._value
            ev.sock.shutdown(socket.SHUT_RDWR)
            ev.close()
            for _ in range(50):  # not at the next ping (20 s), nor the failed write after it
                if slots._value == free + 1:
                    break
                time.sleep(0.1)
        self.assertEqual(slots._value, free + 1)
        self.assertEqual(self.app.events._subs.get(a.account) or [], [], "unsubscribed too")

    def test_a_stream_that_missed_an_event_ends(self):
        """The page trusts the stream to say when files change: it must notice when that failed."""
        from app.server.events import QUEUE

        a = self.register("ann")
        ev = EventReader(self.run_.port, a.cookie)
        ev.next("status")
        sub = self.app.events._subs[a.account][0]
        with sub.q.mutex:  # a page that does not read
            sub.q.queue.extend([("changed", {"paths": []})] * QUEUE)
        self.app.events.publish(a.account, "changed", {"paths": ["lost.md"]})
        self.assertTrue(sub.lost)
        with sub.q.not_empty:
            sub.q.not_empty.notify()
        with self.assertRaises(EOFError):
            for _ in range(QUEUE + 1):
                ev.next()
        ev.close()

    def test_a_quiet_stream_is_heard(self):
        a = self.register("ann")
        with mock.patch("app.server.app.EVENT_PING", 0.1):
            ev = EventReader(self.run_.port, a.cookie)
            self.assertEqual(ev.next("ping"), ("ping", {}))
            ev.close()

    def test_a_new_folder_is_announced(self):
        a = self.register("ann")
        ev = EventReader(self.run_.port, a.cookie)
        ev.next("status")
        self.assertEqual(a.post("/api/fs/mkdir", {"path": "assets"})[0], 200)   # gets no README.md
        self.assertEqual(ev.next("changed")[1], {"paths": ["assets"]})
        ev.close()

    def test_a_save_says_what_changed_without_git(self):
        self.publish_upstream({"README.md": b"# Home\n"})
        a = self.register("ann")
        ev = EventReader(self.run_.port, a.cookie)
        self.assertEqual(ev.next("status")[1]["pending"], 0)
        r = self.app.gitsvc.repo(a.account)
        self.assertEqual(put(a, "a.md", b"# A\n")[0], 200)
        r.backup_due()
        with mock.patch.object(type(r.git), "run", side_effect=AssertionError("a save starts no git")):
            for i, (path, pending) in enumerate((("a.md", 1), ("b.md", 2), ("a.md", 2), ("README.md", 3))):
                self.assertEqual(put(a, path, f"# {i}\n".encode())[0], 200)
                r.backup_due()
                data = ev.next("changed")[1]
                while data["paths"] != [path] or (i == 0 and data["pending"] is None):
                    data = ev.next("changed")[1]
                self.assertEqual(data["pending"], pending)
        self.assertEqual(r.status()["pending"], 3, "as git counts them")
        # Deleting one: the pages open are to ask.
        self.assertEqual(a.post("/api/fs/remove", {"path": "b.md"})[0], 200)
        self.assertNotIn("pending", ev.next("changed")[1])
        self.assertEqual(r.status()["pending"], 2)
        r.commit()
        self.assertEqual(ev.next("status")[1]["pending"], 0)
        put(a, "a.md", b"# other\n")
        self.assertEqual(ev.next("changed")[1]["pending"], 1)
        # Typed and taken back: nothing to commit, and the pages hear that nothing waits any more.
        put(a, "a.md", b"# 2\n")
        self.assertIsNone(r.commit())
        self.assertEqual(ev.next("status")[1]["pending"], 0)
        ev.close()

    def test_saved_versions_are_git_objects(self):
        a = self.register("ann")
        put(a, "first.md", b"x")
        r = self.app.gitsvc.repo(a.account)
        tree = self.app.spaces.tree(a.account)
        for data in (b"", b"# A\n", "é\r\n".encode() * 5000):
            self.assertTrue(tree.store(data))
            self.assertTrue(tree.store(data), "again")
            oid = r.out(["hash-object", "--stdin"], stdin=data)
            self.assertEqual(r.g(["cat-file", "blob", oid]).stdout, data)
            path = os.path.join(tree.objects, oid[:2], oid[2:])
            self.assertEqual(os.stat(path).st_mode & 0o222, 0, "read-only, as git makes them")
            os.utime(path, (1, 1))
            tree.store(data)
            self.assertGreater(os.stat(path).st_mtime, 1e9, "kept for another while")
            self.assertFalse([n for n in os.listdir(os.path.dirname(path)) if n.startswith("tmp")])
        r.g(["fsck", "--strict", "--no-progress"])
        with mock.patch("app.server.files.os.replace", side_effect=OSError), self.assertRaises(OSError):
            tree.store(b"no room")
        r.g(["config", "extensions.objectFormat", "sha1"])
        self.assertFalse(tree.store(b"whatever is not plainly SHA-1 is left to git"))

    def test_logout_ends_the_stream(self):
        a = self.register("ann")
        with mock.patch("app.server.app.EVENT_PING", 0.2):  # the stream checks the session at every ping
            ev = EventReader(self.run_.port, a.cookie)
            ev.next("status")
            a.post("/api/logout")
            self.assertEqual(ev.next("logout")[0], "logout")
            ev.close()


class StatusTest(unittest.TestCase):
    """What status() reads from git, in every state a working copy can be in."""

    def setUp(self):
        self.tmp = tempdir()
        self.addCleanup(self.tmp.cleanup)
        self.run_ = Running(make_config(self.tmp.name)).__enter__()
        self.addCleanup(self.run_.__exit__)
        c = self.run_.client()
        st, _, body = c.post("/api/register", {"invite": self.run_.app.accounts.create_invite(), "login": "ann", "email": "a@example.com", "method": "key"})
        self.assertEqual(st, 200, body)
        c.refresh_csrf()
        self.assertEqual(put(c, "a.md", b"# A\n\nSome text that stays the same.\n")[0], 200)
        self.r = self.run_.app.gitsvc.repo(body["user"]["account"])
        self.r.commit()
        self.work = self.r.work

    def seen(self):
        s = self.r.status()
        return s["branch"], s["head"], s["pending"], s["ahead"], s["behind"]

    def test_the_states_of_a_working_copy(self):
        w, up = self.work, "refs/remotes/origin/main"
        branch, head = git("symbolic-ref", "--short", "HEAD", cwd=w), git("rev-parse", "HEAD", cwd=w)
        self.assertEqual(self.seen(), (branch, head, 0, 1, 0))
        # Upstream moved on by two, on a line of its own.
        base = git("rev-parse", up, cwd=w)
        tree, new = git("rev-parse", up + "^{tree}", cwd=w), base
        for i in range(2):
            new = git("commit-tree", tree, "-p", new, "-m", f"up {i}", cwd=w)
        git("update-ref", up, new, cwd=w)
        self.assertEqual(self.seen(), (branch, head, 0, 1, 2))
        # A staged rename is one change, not two; every new file counts, in new folders too.
        git("mv", "a.md", "b.md", cwd=w)
        os.makedirs(os.path.join(w, "new dir"))
        for n in ("1 x.md", "é.md"):
            with open(os.path.join(w, "new dir", n), "w") as fh:
                fh.write("x")
        self.assertEqual(self.seen(), (branch, head, 3, 1, 2))
        git("switch", "-q", "--detach", cwd=w)
        self.assertEqual(self.seen(), (None, head, 3, 1, 2))
        # No upstream branch: everything here is ahead.
        git("update-ref", "-d", up, cwd=w)
        self.assertEqual(self.seen(), (None, head, 3, int(git("rev-list", "--count", "HEAD", cwd=w)), 0))
        # No commit yet, without and with an upstream.
        git("symbolic-ref", "HEAD", "refs/heads/fresh", cwd=w)
        self.assertEqual(self.seen()[:2] + self.seen()[3:], ("fresh", None, 0, 0))
        git("update-ref", up, new, cwd=w)
        self.assertEqual(self.seen()[3:], (0, int(git("rev-list", "--count", new, cwd=w))))

    def test_two_git_calls(self):
        with mock.patch.object(self.r.git, "run", wraps=self.r.git.run) as run:
            self.r.status()
            self.assertEqual([c.args[0][0] for c in run.call_args_list], ["status", "rev-list", "merge-base", "diff", "for-each-ref"], "what the draft changed: once per commit; what is in review: once per state of upstream")
            run.reset_mock()
            self.r.status()
            self.assertEqual([c.args[0][0] for c in run.call_args_list], ["status", "rev-list"])


class TokenHostGitTest(unittest.TestCase):
    PEOPLE = {"tok-ann-1": (1, "ann", "editor")}

    def setUp(self):
        self.tmp = tempdir()
        self.people = dict(self.PEOPLE)
        self.bare = bare_repo_with_users(self.tmp.name)
        self.cfg = make_config(self.tmp.name, kind="github", upstream_url=self.bare, api_url="https://api.github.test")
        self.run_ = Running(self.cfg, fake_github(self.people), mirror_host="github.test").__enter__()
        self.app = self.run_.app

    def tearDown(self):
        self.app.gitsvc.stop()
        self.run_.__exit__()
        self.tmp.cleanup()

    def login(self):
        c = self.run_.client()
        st, _, body = c.post("/api/login/token", {"token": "tok-ann-1"})
        st, _, body = c.post("/api/register/token", {"ticket": body["ticket"], "name": "Ann", "email": "ann@example.com"})
        self.assertEqual(st, 200, body)
        c.refresh_csrf()
        put(c, "a.md", b"a")
        return c, self.app.gitsvc.repo("github-1")

    def test_token_kept_in_memory_only_while_active(self):
        c, r = self.login()
        self.assertEqual(self.app.auth.live_token("github-1")[0], "tok-ann-1")
        with later(901):
            self.assertIsNone(self.app.auth.live_token("github-1"), "wiped after 15 idle minutes")
        c.get("/api/git/status")
        self.assertIsNotNone(self.app.auth.live_token("github-1"))
        for dirpath, _, files in os.walk(self.cfg.data_dir):
            for f in files:
                with open(os.path.join(dirpath, f), "rb") as fh:
                    self.assertNotIn(b"tok-ann-1", fh.read(), os.path.join(dirpath, f))

    def test_backup_push_uses_the_users_token(self):
        c, r = self.login()
        r.commit()
        self.assertTrue(r.backup_push())
        self.assertEqual(git("--git-dir", self.bare, "rev-parse", f"{r.bundle_prefix()}{TODAY}"), r.head())
        self.app.auth.drop_token("github-1")
        put(c, "b.md", b"b")
        r.commit()
        r.backup = {}
        self.app.auth.drop_token("github-1")
        self.assertFalse(r.backup_push(), "no token in memory: no push, no other credential")

    def test_a_revoked_token_ends_the_sessions(self):
        c, r = self.login()
        ev = EventReader(self.run_.port, c.cookie)
        ev.next("status")
        del self.people["tok-ann-1"]
        self.assertIsNone(r.fetch(force=True))
        self.assertIn("no longer accepts your token", ev.next("logout")[1]["reason"])
        self.assertIsNone(self.app.auth.live_token("github-1"))
        self.assertEqual(c.get("/api/session")[0], 401)
        self.assertFalse(self.app.tokens.has("github-1"), "the stored token goes too")
        self.assertTrue(os.path.exists(os.path.join(r.work, "a.md")), "the working copy stays for the next login")
        ev.close()
        # A new token for the same account picks up where it was.
        self.people["tok-ann-2"] = (1, "ann", "editor")
        c2 = self.run_.client()
        st, _, body = c2.post("/api/login/token", {"token": "tok-ann-2"})
        self.assertEqual((st, body.get("user", {}).get("account")), (200, "github-1"), body)
        c2.refresh_csrf()
        st, _, text = c2.get("/api/fs/file?path=a.md", raw=True)
        self.assertEqual((st, text), (200, b"a"))

    def test_lost_write_access_ends_sessions(self):
        c, r = self.login()
        ev = EventReader(self.run_.port, c.cookie)
        ev.next("status")
        self.people["tok-ann-1"] = (1, "ann", "viewer")
        self.assertIsNone(r.fetch(force=True))
        self.assertEqual(ev.next("logout")[0], "logout")
        self.assertEqual(c.get("/api/session")[0], 401)
        ev.close()


class LocalGitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir()
        self.remote = os.path.join(self.tmp.name, "remote.git")
        git("init", "-q", "--bare", "-b", "main", self.remote)
        self.checkout = os.path.join(self.tmp.name, "docs")
        git("clone", "-q", self.remote, self.checkout)
        git("config", "user.name", "Local Me", cwd=self.checkout)
        git("config", "user.email", "me@local", cwd=self.checkout)
        git("checkout", "-q", "-b", "main", cwd=self.checkout)
        with open(os.path.join(self.checkout, "README.md"), "w") as f:
            f.write("# Docs\n")
        git("add", "-A", cwd=self.checkout)
        git("commit", "-q", "-m", "init", cwd=self.checkout)
        git("push", "-q", "origin", "main", cwd=self.checkout)
        self.cfg = config.local(self.checkout, os.path.join(self.tmp.name, "data"), 0)
        self.run_ = Running(self.cfg).__enter__()
        self.app = self.run_.app
        c = self.run_.client()
        c.get(f"/launch?t={self.app.auth.new_launch_token()}", raw=True)
        c.refresh_csrf()
        self.c = c

    def tearDown(self):
        self.app.gitsvc.stop()
        self.run_.__exit__()
        self.tmp.cleanup()

    def test_only_the_editors_changes_are_committed(self):
        # Your own work in progress: a staged file and an unstaged change.
        with open(os.path.join(self.checkout, "mine.txt"), "w") as f:
            f.write("mine")
        git("add", "mine.txt", cwd=self.checkout)
        with open(os.path.join(self.checkout, "README.md"), "a") as f:
            f.write("my edit\n")
        put(self.c, "guide/setup.md", b"# Setup\n")
        r = self.app.gitsvc.repo("local-user")
        info = r.commit()
        login = os.environ.get("USER", "me")
        self.assertTrue(info["branch"].startswith("docs/") and info["branch"].endswith(TODAY), info["branch"])
        self.assertEqual(git("show", "--name-only", "--format=%an", "HEAD", cwd=self.checkout).split(), ["Local", "Me", "guide/setup.md"])
        status = git("status", "--porcelain", cwd=self.checkout)
        self.assertIn("A  mine.txt", status, "your staged file stays staged, uncommitted")
        self.assertIn(" M README.md", status)
        self.assertTrue(login)

    def test_backup_push_and_fetch_use_your_own_remote(self):
        put(self.c, "a.md", b"a")
        r = self.app.gitsvc.repo("local-user")
        r.commit()
        self.assertTrue(r.backup_push())
        self.assertEqual(git("--git-dir", self.remote, "rev-parse", r.current_branch()), r.head())
        other = os.path.join(self.tmp.name, "other")
        git("clone", "-q", self.remote, other)
        with open(os.path.join(other, "up.md"), "w") as f:
            f.write("up")
        git("add", "-A", cwd=other)
        git("commit", "-q", "-m", "up", cwd=other)
        git("push", "-q", "origin", "HEAD:main", cwd=other)
        self.assertEqual(r.fetch(force=True)["files"], ["up.md"])
        self.assertTrue(r.update()["merged"])
        self.assertTrue(os.path.exists(os.path.join(self.checkout, "up.md")))

    def test_a_page_renamed_or_deleted_before_its_first_commit(self):
        # Never committed, gone again: git doesn't know those names, and must not be asked to commit them.
        put(self.c, "Untitled.md", b"# Real\n")
        self.assertEqual(self.c.post("/api/fs/move", {"from": "Untitled.md", "to": "Real.md"})[0], 200)
        put(self.c, "scratch.md", b"x")
        self.assertEqual(self.c.post("/api/fs/remove", {"path": "scratch.md", "recursive": False})[0], 200)
        r = self.app.gitsvc.repo("local-user")
        self.assertEqual(r.touched, {"Untitled.md", "Real.md", "scratch.md"})
        self.assertTrue(r.commit())
        self.assertEqual(git("show", "--name-only", "--format=", "HEAD", cwd=self.checkout), "Real.md")
        self.assertEqual(r.touched, set())
        put(self.c, "next.md", b"next")
        self.assertTrue(r.commit(), "and later changes are committed too")

    def test_update_says_when_upstream_cannot_be_reached(self):
        r = self.app.gitsvc.repo("local-user")
        git("remote", "set-url", "origin", os.path.join(self.tmp.name, "gone.git"), cwd=self.checkout)
        from app.server.gitcore import GitCoreError

        with self.assertRaises(GitCoreError) as e:
            r.update()
        self.assertEqual(e.exception.status, 502)
        self.assertIn("could not reach upstream", str(e.exception))

    def test_touched_paths_survive_a_restart(self):
        put(self.c, "a.md", b"a")
        r = self.app.gitsvc.repo("local-user")
        again = UserRepo(self.app.gitsvc, "local-user", r.work, True)
        self.assertEqual(again.touched, {"a.md"})
        self.assertTrue(again.first_change, "pending changes are committed after a restart")


if __name__ == "__main__":
    unittest.main()
