"""The isolation suite (plan: Security, Verification): two editors on one server, and everything
one of them can send that could reach the other's work. Each test names the rule it checks.

Run before every release (see app/docs/running.md); the browser half (a stale offline queue
after another account logs in) is in test_browser.IsolationUITest.
"""

import concurrent.futures
import json
import os
import socket
import subprocess
import sys
import time
import unittest
from urllib.parse import quote

from app.server import gitcore
from app.server.gitcore import branch_slug
from app.tests.support import Running, make_config, tempdir
from app.tests.test_gitcore import ENV, EventReader, git, put

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TODAY = __import__("datetime").date.today().isoformat()


def read(c, path):
    return c.get("/api/fs/file?path=" + quote(path), raw=True)


def drain(ev: EventReader, seconds: float) -> list:
    """Every event the stream brings within `seconds`."""
    ev.sock.settimeout(seconds)
    out = []
    try:
        while True:
            out.append(ev.next())
    except (socket.timeout, TimeoutError, EOFError):
        pass
    return out


@unittest.skipUnless(os.path.isdir("/proc/self/fd"), "looks in /proc")
class OpenFilesTest(unittest.TestCase):
    """git gets none of the server's open files and connections, those of its start included."""

    def test_git_gets_nothing_of_the_servers(self):
        code = """if True:
            import os, socket, sys, tempfile
            from app.server.gitrun import Git, LocalGit, keep_files_private
            given = int(sys.argv[1])
            keep_files_private()
            tmp = tempfile.mkdtemp(dir=sys.argv[2])
            a, b = socket.socketpair()
            f, d = open(os.path.join(tmp, "f"), "w"), os.dup(a.fileno())
            mine = {os.readlink(f"/proc/self/fd/{n}") for n in (given, a.fileno(), b.fileno(), f.fileno(), d)}
            for git in (Git(tmp), LocalGit(tmp)):
                got = git.out(["-c", "alias.fds=!for f in /proc/$$/fd/*; do readlink $f; done; true", "fds"]).split()
                print(len(got) > 2, mine & set(got))
        """
        with tempdir() as tmp:
            r, w = os.pipe()
            try:
                os.set_inheritable(w, True)
                p = subprocess.run([sys.executable, "-c", code, str(w), tmp], capture_output=True, text=True, pass_fds=[w], cwd=ROOT)
            finally:
                os.close(r)
                os.close(w)
        self.assertEqual((p.stdout.split("\n")[:2], p.returncode), (["True set()"] * 2, 0), p.stderr)


class IsolationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir()
        self.cfg = make_config(self.tmp.name)
        self.run_ = Running(self.cfg).__enter__()
        self.app = self.run_.app
        self.publish_upstream({"README.md": b"# Docs\n", "guide.md": b"# Guide\n\nShared text.\n"})
        self.ann = self.register("ann")
        self.bo = self.register("bo")
        # Bo's draft: in his copy, committed, and backed up to the hosted repo (so the shared mirror,
        # which Ann's copy borrows objects from, holds it too).
        self.assertEqual(put(self.bo, "plans/bo-secret.md", b"# Bo's secret plan\n\nBO-ONLY-TEXT\n")[0], 200)
        rb = self.repo(self.bo)
        rb.commit()
        self.assertTrue(rb.backup_push() or rb.backup_push())  # with workers, Bo's own may push the same at this moment
        self.bo_commit = rb.head()
        self.app.mirror.refresh(force=True)
        self.assertEqual(read(self.ann, "README.md")[0], 200)  # Ann's copy exists
        self.repo(self.ann).fetch(force=True)

    def tearDown(self):
        self.app.gitsvc.stop()
        self.run_.__exit__()
        self.tmp.cleanup()

    # ---- helpers -------------------------------------------------------------------------------

    def register(self, login):
        c = self.run_.client()
        st, _, body = c.post("/api/register", {"invite": self.app.accounts.create_invite(), "login": login, "name": login.title(), "email": f"{login}@example.com", "method": "key"})
        self.assertEqual(st, 200, body)
        c.refresh_csrf()
        c.account = body["user"]["account"]
        return c

    def repo(self, c):
        return self.app.gitsvc.repo(c.account)

    def work(self, c):
        return os.path.join(self.cfg.data_dir, "users", c.account, "work")

    def publish_upstream(self, files: dict, links: dict | None = None):
        """Someone commits to main on the hosted repo directly (files, and symlinks: path -> target)."""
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
        for p, target in (links or {}).items():
            os.symlink(target, os.path.join(w, p))
        git("add", "-A", cwd=w)
        git("commit", "-q", "-m", "Upstream change", cwd=w)
        git("push", "-q", "origin", "HEAD:refs/heads/main", cwd=w)
        self.app.mirror.refresh(force=True)

    def snapshot(self):
        """Every file under the data folder except Ann's own working copy and the shared bits that
        change by themselves (sessions, the mirror's fetch state), with its bytes."""
        out = {}
        skip = (os.path.join(self.cfg.data_dir, "sessions"), os.path.join(self.cfg.data_dir, "users", self.ann.account))
        for d, _, fs in os.walk(self.cfg.data_dir):
            if d.startswith(skip):
                continue
            for f in fs:
                p = os.path.join(d, f)
                if not os.path.islink(p):
                    with open(p, "rb") as fh:
                        out[p] = fh.read()
        return out

    def settled(self):
        """The snapshot once Bo's own commit, backup and first fetch are done. The server looks for such
        work every TICK, so only when nothing has changed for two of them is there none left."""
        was, since, end = self.snapshot(), time.monotonic(), time.monotonic() + 60
        while time.monotonic() - since < 2 * gitcore.TICK + 0.5 and time.monotonic() < end:
            time.sleep(0.5)
            now = self.snapshot()
            if now != was:
                was, since = now, time.monotonic()
        return was

    def assertBoUntouched(self):
        with open(os.path.join(self.work(self.bo), "plans", "bo-secret.md"), "rb") as f:
            self.assertEqual(f.read(), b"# Bo's secret plan\n\nBO-ONLY-TEXT\n")

    # ---- identity decides the repo ------------------------------------------------------------

    def test_the_session_alone_decides_whose_copy(self):
        """No endpoint takes a user, repo or absolute path; extra parameters are ignored."""
        for q in (f"&account={self.bo.account}", f"&user={self.bo.account}", "&repo=../" + self.bo.account):
            self.assertEqual(self.ann.get("/api/fs/file?path=plans/bo-secret.md" + q, raw=True)[0], 404)
            st, _, body = self.ann.get("/api/fs/tree?x=1" + q)
            self.assertNotIn("plans/bo-secret.md", {e["p"] for e in body["entries"]})
        # Ann's cookie with Bo's CSRF token (or none): refused, nothing written anywhere.
        ann_csrf = self.ann.csrf
        self.ann.csrf = self.bo.csrf
        self.assertEqual(put(self.ann, "x.md", b"x")[0], 403)
        self.ann.csrf = None
        self.assertEqual(put(self.ann, "x.md", b"x")[0], 403)
        self.ann.csrf = ann_csrf
        self.assertFalse(os.path.exists(os.path.join(self.work(self.ann), "x.md")))
        self.assertFalse(os.path.exists(os.path.join(self.work(self.bo), "x.md")))

    def test_paths_never_leave_your_own_copy(self):
        """Traversal, absolute paths, NUL, .git and its look-alikes, option-like names, the users file."""
        bo_abs = os.path.join(self.work(self.bo), "plans", "bo-secret.md")
        bad = [
            bo_abs, "/" + bo_abs.lstrip("/"), "../" + self.bo.account + "/work/plans/bo-secret.md",
            "../../users/" + self.bo.account + "/work/plans/bo-secret.md", "a/../../x.md", "..", ".", "",
            "plans/../../x.md", "..\\x.md", "x.md\0.png", ".git/config", ".GIT/config", ".git./config",
            ".git /config", "a/.git/config", ".git", "-rf.md", "a/--output=x.md", ".docs-editor/users.json",
            "//etc/passwd", "a//b.md",
        ]
        before = self.settled()
        for p in bad:
            with self.subTest(path=p):
                self.assertIn(read(self.ann, p)[0], (400, 403, 404))
                self.assertIn(put(self.ann, p, b"# evil\n")[0], (400, 403, 404))
                self.assertIn(self.ann.post("/api/fs/mkdir", {"path": p})[0], (400, 403, 404, 409))
                self.assertIn(self.ann.post("/api/fs/remove", {"path": p, "recursive": True})[0], (400, 403, 404))
                self.assertIn(self.ann.post("/api/fs/move", {"from": "README.md", "to": p})[0], (400, 403, 404, 409))
                self.assertIn(self.ann.post("/api/fs/move", {"from": p, "to": "stolen.md"})[0], (400, 403, 404))
                for ep in ("page", "raw", "history"):
                    self.assertIn(self.ann.get(f"/api/site/{ep}?path=" + quote(p), raw=True)[0], (400, 403, 404))
        # Odd but harmless names are just names, inside her own copy (the server decodes the URL once).
        for p in ("~/x.md", "%2e%2e/x.md"):
            self.assertEqual(put(self.ann, p, b"# odd\n")[0], 200)
            self.assertTrue(os.path.isfile(os.path.join(self.work(self.ann), *p.split("/"))))
        self.assertEqual(self.snapshot(), before, "nothing outside Ann's own copy changed")
        self.assertBoUntouched()
        self.assertFalse(os.path.exists(os.path.join(self.work(self.ann), "stolen.md")))

    def test_committed_symlinks_are_plain_text(self):
        """core.symlinks=false: a link committed upstream is checked out as a file holding its target."""
        bo_abs = os.path.join(self.work(self.bo), "plans", "bo-secret.md")
        self.publish_upstream({}, {"passwd.md": "/etc/passwd", "bo.md": bo_abs, "up.md": "../../" + self.bo.account + "/work/plans/bo-secret.md",
                                   "bo-dir": os.path.dirname(bo_abs)})
        self.assertEqual(self.ann.post("/api/git/update", {})[0], 200)
        for name, target in (("passwd.md", "/etc/passwd"), ("bo.md", bo_abs)):
            self.assertFalse(os.path.islink(os.path.join(self.work(self.ann), name)))
            st, _, body = read(self.ann, name)
            self.assertEqual((st, body), (200, target.encode()))
            st, _, page = self.ann.get("/api/site/page?path=" + quote(name))
            self.assertIn(st, (200, 404))  # the site leaves link entries out
            self.assertNotIn("root:", json.dumps(page))
            self.assertNotIn("BO-ONLY-TEXT", json.dumps(page))
        self.assertIn(read(self.ann, "bo-dir/bo-secret.md")[0], (400, 404, 409))  # bo-dir is a plain file here
        # Writing "through" it writes the plain file.
        self.assertEqual(put(self.ann, "bo.md", b"# overwritten\n")[0], 200)
        self.assertBoUntouched()
        # A link planted on disk (not by git) is never followed either.
        os.symlink(os.path.dirname(bo_abs), os.path.join(self.work(self.ann), "planted"))
        os.symlink(bo_abs, os.path.join(self.work(self.ann), "planted.md"))
        self.assertIn(read(self.ann, "planted/bo-secret.md")[0], (400, 404, 409))
        self.assertIn(read(self.ann, "planted.md")[0], (400, 404, 409))
        self.assertIn(put(self.ann, "planted.md", b"x")[0], (400, 409))
        self.assertIn(put(self.ann, "planted/new.md", b"x")[0], (400, 404, 409))
        self.assertBoUntouched()
        self.assertFalse(os.path.exists(os.path.join(self.work(self.bo), "plans", "new.md")))

    # ---- refs and object ids --------------------------------------------------------------------

    def test_other_peoples_drafts_cant_be_read_by_id_or_ref(self):
        """Ids from the client count only if reachable from the user's own refs; never options or rev expressions."""
        # Ann's copy can reach the object (borrowed from the mirror): only the check stops her.
        self.assertEqual(subprocess.run(["git", "cat-file", "-e", self.bo_commit], cwd=self.work(self.ann), env=ENV).returncode, 0)
        bo_branch = f"docs/{branch_slug('bo', self.bo.account)}/{TODAY}"
        for commit in (self.bo_commit, self.bo_commit[:12], bo_branch, "origin/" + bo_branch, f"refs/remotes/origin/{bo_branch}", "HEAD",
                       "main", "HEAD@{1}", f"{self.bo_commit}^{{tree}}", "--output=" + os.path.join(self.tmp.name, "out"), "-p", "@{-1}", ""):
            with self.subTest(commit=commit):
                st, _, body = self.ann.get("/api/site/version?path=plans/bo-secret.md&commit=" + quote(commit), raw=True)
                self.assertEqual(st, 404)
                self.assertNotIn(b"BO-ONLY-TEXT", body)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "out")))
        st, _, hist = self.ann.get("/api/site/history?path=plans/bo-secret.md")
        self.assertEqual((st, hist), (200, {"versions": []}))
        # Search, the nav and backlinks are built from main and the user's own changes only (S2).
        for path in ("/api/site/search?q=BO-ONLY-TEXT", "/api/site/nav", "/api/site/export"):
            body = json.dumps(self.ann.get(path)[2])
            self.assertNotIn("BO-ONLY-TEXT", body, path)
            self.assertNotIn("bo-secret", body, path)
        # Conditional writes and conflict resolution take object ids only.
        for base in ("HEAD", self.bo_commit[:12], "--all", "main"):
            self.assertEqual(self.ann.request("PUT", "/api/fs/file?path=guide.md&base=" + quote(base), b"x", headers={"Content-Type": "application/octet-stream"})[0], 400)
        for ours, theirs in (("--output=/tmp/x", self.bo_commit), (self.bo_commit, "HEAD"), ("HEAD", "main")):
            self.assertEqual(self.ann.post("/api/git/resolve", {"ours": ours, "theirs": theirs, "choices": {}})[0], 400)

    def test_each_editor_pushes_only_to_their_own_branches(self):
        """Backups go to docs/<login>-<account hash>/; main changes only by publishing."""
        put(self.ann, "ann.md", b"# Ann\n\nANN-ONLY-TEXT\n")
        ra = self.repo(self.ann)
        ra.commit()
        self.assertTrue(ra.backup_push())
        heads = git("--git-dir", self.cfg.hosted_repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/").split()
        mine = {self.ann.account: [h for h in heads if h.startswith(ra.bundle_prefix())],
                self.bo.account: [h for h in heads if h.startswith(self.repo(self.bo).bundle_prefix())]}
        self.assertEqual(sorted(heads), sorted(["main"] + mine[self.ann.account] + mine[self.bo.account]))
        for c, name in ((self.ann, "Ann"), (self.bo, "Bo")):
            self.assertEqual(len(mine[c.account]), 1)
            authors = set(git("--git-dir", self.cfg.hosted_repo, "log", "--format=%an", "main.." + mine[c.account][0]).split("\n"))
            self.assertEqual(authors, {name})
        main = git("--git-dir", self.cfg.hosted_repo, "log", "-p", "main")
        self.assertNotIn("ANN-ONLY-TEXT", main)
        self.assertNotIn("BO-ONLY-TEXT", main)
        # Publishing puts Ann's change on main, and nothing of Bo's.
        st, _, out = self.ann.post("/api/git/publish", {"title": "Ann's page"})
        self.assertEqual(st, 200, out)
        main = git("--git-dir", self.cfg.hosted_repo, "log", "-p", "main")
        self.assertIn("ANN-ONLY-TEXT", main)
        self.assertNotIn("BO-ONLY-TEXT", main)

    def test_logins_that_look_alike_get_different_branches(self):
        """A login that has to be changed into a ref name can't take over someone else's branches."""
        self.app.login_limit.hit = lambda ip: True
        others = [self.register(n) for n in ("ann-", "Ann.", "ann--x")]
        prefixes = {self.repo(self.ann).bundle_prefix() if self.repo(self.ann) else f"docs/{branch_slug('ann', self.ann.account)}/"}
        for c, login in zip(others, ("ann-", "Ann.", "ann--x")):
            prefixes.add(f"docs/{branch_slug(login, c.account)}/")
        self.assertEqual(len(prefixes), 4, prefixes)
        # Registering the exact branch name of someone else as a login doesn't reach it either.
        taken = branch_slug("ann", self.ann.account)
        imitator = self.register(taken)
        self.assertNotEqual(branch_slug(taken, imitator.account), taken)
        self.app.login_limit.hit = lambda ip: True  # many registrations from one address
        for bad in ("bo/x", "../x", "-x", "x y", "", "a" * 40, "x\nfoo"):
            c = self.run_.client()
            st, _, _ = c.post("/api/register", {"invite": self.app.accounts.create_invite(), "login": bad, "name": "X", "email": "x@example.com", "method": "key"})
            self.assertEqual(st, 400, bad)

    # ---- live channels -------------------------------------------------------------------------

    def test_event_streams_carry_only_your_own_events(self):
        ev_a = EventReader(self.run_.port, self.ann.cookie)
        ev_b = EventReader(self.run_.port, self.bo.cookie)
        self.assertEqual((ev_a.status, ev_b.status), (200, 200))
        # Bo works: writes, commits, backs up, opens a draft page and a page on main.
        put(self.bo, "plans/bo-secret.md", b"# Bo's secret plan\n\nBO-ONLY-TEXT\n\nMore.\n")
        rb = self.repo(self.bo)
        rb.commit()
        rb.backup_push()
        self.app.gitsvc.publish_status(rb)
        pid = "b" * 24
        self.ann.post("/api/presence", {"pid": "a" * 24, "path": "README.md"})  # Ann has the editor open
        self.bo.post("/api/presence", {"pid": pid, "path": "plans/bo-secret.md"})
        got_b = drain(ev_b, 1.5)
        got_a = drain(ev_a, 1.5)
        self.assertTrue(any(k == "status" for k, _ in got_b))
        text = json.dumps(got_a)
        for secret in ("BO-ONLY-TEXT", "bo-secret", branch_slug("bo", self.bo.account), self.bo.account):
            self.assertNotIn(secret, text)
        # On a page that is on main, Ann sees Bo's name and that path, and nothing more.
        self.bo.post("/api/presence", {"pid": pid, "path": "guide.md"})
        kind, data = ev_a.next("presence")
        self.assertIs(type(data.pop("n")), int)
        self.assertEqual(data, {"add": [{"name": "Bo", "path": "guide.md"}], "gone": []})
        ev_a.close()
        ev_b.close()

    # ---- concurrency ---------------------------------------------------------------------------

    def test_concurrent_writes_and_commits_stay_apart(self):
        """One lock per copy: interleaved saves and autocommits of two editors never mix."""
        ra, rb = self.repo(self.ann), self.repo(self.bo)

        def writes(c, who):
            for i in range(25):
                self.assertEqual(put(c, "shared.md", f"# Shared\n\n{who}-LINE-{i}\n".encode())[0], 200)
                self.assertEqual(put(c, f"{who}-{i % 3}.md", f"{who} {i}\n".encode())[0], 200)

        def commits():
            for _ in range(15):
                ra.commit()
                rb.commit()

        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            for f in [pool.submit(writes, self.ann, "ANN"), pool.submit(writes, self.bo, "BO"), pool.submit(commits)]:
                f.result()
        ra.commit()
        rb.commit()
        self.assertEqual(read(self.ann, "shared.md")[2], b"# Shared\n\nANN-LINE-24\n")
        self.assertEqual(read(self.bo, "shared.md")[2], b"# Shared\n\nBO-LINE-24\n")
        for c, mine, theirs in ((self.ann, "ANN", "BO-"), (self.bo, "BO", "ANN")):
            w = self.work(c)
            self.assertEqual(git("status", "--porcelain", cwd=w), "")
            log = git("log", "-p", "main..HEAD", cwd=w)
            self.assertIn(f"{mine}-LINE-24", log)
            self.assertNotIn(theirs + "LINE" if theirs == "BO-" else "ANN-LINE", log)
            subprocess.run(["git", "fsck", "--no-progress"], cwd=w, env=ENV, check=True, capture_output=True)

    # ---- removal -------------------------------------------------------------------------------

    def test_a_removed_editor_loses_everything_at_once(self):
        ev = EventReader(self.run_.port, self.bo.cookie)
        ev.next("status")
        self.app.auth.remove_user(self.bo.account)
        self.assertEqual(ev.next("logout")[0], "logout", "open pages stop at once")
        self.assertEqual(self.bo.get("/api/fs/tree")[0], 401)
        self.assertFalse(os.path.exists(os.path.join(self.cfg.data_dir, "users", self.bo.account)))
        self.assertEqual(read(self.ann, "README.md")[0], 200, "others carry on")
        ev.close()


if __name__ == "__main__":
    unittest.main()
