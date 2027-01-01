"""Bugs found by reading the server's code: each of these went wrong once."""

import json
import os
import random
import re
import subprocess
import threading
import time
import unittest
from unittest import mock
from urllib.parse import quote

from app.server import mdindex, relink, util
from app.server.files import blob_id
from app.server.gitrun import GitError
from app.server.hosts import Azure, GitHub, HostError, PullRequest
from app.server.httpserver import parse_cookies
from app.server.quota import Quota
from app.server.users import USERS_PATH, remove_user
from app.tests import test_gitcore
from app.tests.support import git_show
from app.tests.test_gitcore import git, later, put
from app.tests.test_hosts import fake


class HostedTest(unittest.TestCase):
    setUp, tearDown = test_gitcore.HostedGitTest.setUp, test_gitcore.HostedGitTest.tearDown
    register, repo, publish_upstream = test_gitcore.HostedGitTest.register, test_gitcore.HostedGitTest.repo, test_gitcore.HostedGitTest.publish_upstream

    def sign_up(self, login, **kw):
        body = {"invite": self.app.accounts.create_invite(), "login": login, "name": login, "email": f"{login}@example.com", "method": "key", **kw}
        return self.run_.client().post("/api/register", body)


class UsersFileTest(HostedTest):
    """What the users file doesn't say must never cost anyone their work."""

    def setUp(self):
        super().setUp()
        self.app.login_limit.n = 100
        self.ann, self.bo = self.register("ann"), self.register("bo")
        put(self.ann, "draft.md", b"unpublished")
        self.work = self.repo(self.ann).work
        self.good = git_show(self.cfg.hosted_repo, USERS_PATH)

    def edit(self, raw: bytes | None):
        """Somebody changes the file on main by hand, and the server fetches it."""
        w = os.path.join(self.tmp.name, "by-hand")
        if not os.path.isdir(w):
            git("clone", "-q", self.cfg.hosted_repo, w)
            git("config", "user.email", "m@example.com", cwd=w)
            git("config", "user.name", "Maintainer", cwd=w)
        git("pull", "-q", "origin", "main", cwd=w)
        path = os.path.join(w, USERS_PATH)
        if raw is None:
            os.unlink(path)
        else:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(raw)
        git("add", "-A", cwd=w)
        git("commit", "-q", "-m", "by hand", cwd=w)
        git("push", "-q", "origin", "HEAD:refs/heads/main", cwd=w)
        self.app.mirror.refresh(force=True)

    def edit_records(self, change):
        d = json.loads(self.good)
        change(d["users"])
        self.edit(json.dumps(d).encode())

    def still_there(self):
        self.assertTrue(os.path.exists(os.path.join(self.work, "draft.md")))
        self.assertEqual([c.get("/api/session")[0] for c in (self.ann, self.bo)], [200, 200])

    def test_a_file_that_cant_be_read_removes_nobody(self):
        key = self.app.accounts.issue_key(self.ann.account)
        for raw in (self.good[:-4], b"", b"<<<<<<< HEAD\n" + self.good, b'{"version": 1}', None):
            with self.subTest(raw=raw and raw[:20]):
                with self.assertLogs("docs-editor", "ERROR") as logs:
                    self.edit(raw)
                    self.assertEqual(self.app.auth.reconcile(), [])
                    self.assertEqual(self.app.auth.reconcile(), [], "said once")
                self.assertEqual(len(logs.output), 1)
                # A login finds no record: that must not remove the account either.
                st, _, body = self.run_.client().post("/api/login/key", {"key": key})
                self.assertEqual(st, 502, body)
                self.assertIn(USERS_PATH, body["error"])
                before = git("--git-dir", self.cfg.hosted_repo, "rev-parse", "main")
                self.assertEqual(self.sign_up("cy")[0], 502, "a new file with only cy in it would remove the others")
                self.assertEqual(git("--git-dir", self.cfg.hosted_repo, "rev-parse", "main"), before)
                self.still_there()
        self.edit(self.good)  # repaired: all as before
        self.assertEqual(self.app.auth.reconcile(), [])
        self.assertEqual(self.run_.client().post("/api/login/key", {"key": key})[0], 200)
        self.still_there()

    def test_git_failing_is_not_an_empty_file(self):
        mirror, real = self.app.mirror, self.app.mirror.git.run
        mirror._cache = (None, None)
        self.app.auth._marked = object()

        def run(args, **kw):
            if args[0] == "cat-file":
                return subprocess.CompletedProcess(args, 128, b"", b"fatal: out of memory")
            return real(args, **kw)

        with mock.patch.object(mirror.git, "run", run), self.assertLogs("docs-editor", "ERROR"):
            self.assertEqual(self.app.auth.reconcile(), [])
        self.still_there()

    def test_a_damaged_record_keeps_its_person(self):
        def damage(users):
            next(u for u in users if u["login"] == "ann")["login"] = ""

        self.edit_records(damage)
        self.assertEqual(self.app.auth.reconcile(), [])
        self.still_there()
        self.assertEqual(self.sign_up("cy")[0], 200)
        kept = json.loads(git_show(self.cfg.hosted_repo, USERS_PATH))["users"]
        self.assertIn(self.ann.account, [f"{u['host']}-{u['id']}" for u in kept], "a change by the server leaves it in the file")
        # When it doesn't say whose it is, it may be anybody's.
        self.edit_records(lambda users: users[0].pop("id"))
        with self.assertLogs("docs-editor", "ERROR"):
            self.assertEqual(self.app.auth.reconcile(), [])
        self.still_there()

    def test_someone_really_taken_out_is_still_removed(self):
        self.edit_records(lambda users: users.remove(next(u for u in users if u["login"] == "ann")))
        self.assertEqual(self.app.auth.reconcile(), [self.ann.account])
        self.assertFalse(os.path.exists(self.work))
        self.assertEqual(self.bo.get("/api/session")[0], 200)

    def test_the_last_one_can_be_taken_out(self):
        for c in (self.ann, self.bo):
            host, _, ident = c.account.partition("-")
            self.app.mirror.change_users(remove_user(host, ident), "out", ("t", "t@example.com"))
        self.assertEqual(self.app.auth.reconcile(), sorted([self.ann.account, self.bo.account]))


class AccountsTest(HostedTest):
    def test_a_fetch_that_fails_after_the_push_does_not_fail_the_registration(self):
        real, pushed = self.app.mirror.git.run, []

        def run(args, **kw):
            if args[0] == "push":
                pushed.append(1)
            elif args[0] == "fetch" and self.cfg.hosted_repo in args and pushed:
                raise GitError("git fetch timed out")
            return real(args, **kw)

        with mock.patch.object(self.app.mirror.git, "run", run), self.assertLogs("docs-editor", "WARNING"):
            st, _, body = self.sign_up("ann")
            self.assertEqual(st, 200, body)
            self.assertEqual([u.login for u in self.app.mirror.users()], ["ann"], "the server knows, without the fetch")
            self.assertEqual(self.app.auth.reconcile(), [], "and does not remove them again")

    def test_a_login_that_cant_be_stored_takes_no_name(self):
        with mock.patch.object(self.app.accounts, "set_secret", side_effect=OSError("disk full")):
            self.assertEqual(self.sign_up("ann", method="secret", secret="x" * 20)[0], 502)
        self.assertEqual(self.sign_up("ann")[0], 200)

    def test_a_registration_that_fails_leaves_no_login(self):
        with mock.patch.object(self.app.mirror, "change_users", side_effect=GitError("no")):
            self.assertEqual(self.sign_up("ann")[0], 502)
        self.assertEqual((os.listdir(self.app.accounts.logins), os.listdir(self.app.accounts.keys)), ([], []))

    def test_a_logout_is_final(self):
        c = self.register("ann")
        store, cookie, real = self.app.sessions, c.cookie.split("=", 1)[1], os.utime
        sid = store.lookup(cookie).id

        def utime(path, *a, **kw):  # the logout comes between reading the record and marking it as seen
            store.delete(sid)
            return real(path, *a, **kw)

        with later(120), mock.patch("app.server.sessions.os.utime", utime):
            self.assertIsNone(store.lookup(cookie))
        self.assertEqual(c.get("/api/session")[0], 401)

    def test_a_session_in_use_does_not_go_idle(self):
        c = self.register("ann")
        store, cookie = self.app.sessions, c.cookie.split("=", 1)[1]
        store.lookup(cookie)
        with later(store.idle_s - 10):
            self.assertIsNotNone(store.lookup(cookie))
        with later(2 * store.idle_s - 100):
            self.assertEqual(store.prune(), 0)
            self.assertIsNotNone(store.lookup(cookie))
        with later(4 * store.idle_s):
            self.assertIsNone(store.lookup(cookie))

    def test_other_apps_cookies_do_no_harm(self):
        c = self.register("ann")
        mine = c.cookie
        for other in ('theme={"dark":true}', "x[y]=1", "a b=c", "=;;", 'q="a'):
            for header in (f"{other}; {mine}", f"{mine}; {other}"):
                c.cookie = header
                self.assertEqual(c.get("/api/session")[0], 200, header)
        self.assertEqual(parse_cookies('a=1; b="2"; c=x=y;d'), {"a": "1", "b": "2", "c": "x=y"})


class HostAnswersTest(unittest.TestCase):
    USER = (200, {}, {"id": 42, "login": "ann"})

    def test_a_rate_limit_says_nothing_about_access(self):
        for answer in ((403, {"X-RateLimit-Remaining": "0"}, {}), (403, {"Retry-After": "60"}, {}), (429, {}, {}),
                       (403, {}, {"message": "You have exceeded a secondary rate limit"})):
            host = GitHub("https://api.github.com", "https://github.com/acme/docs.git", fake({"/user": self.USER, "/repos/": answer}))
            self.assertRaises(HostError, host.check, "tok")
        host = GitHub("https://api.github.com", "https://github.com/acme/docs.git", fake({"/user": self.USER, "/repos/": (403, {}, {"message": "Forbidden"})}))
        self.assertIsNone(host.check("tok").role)

    def test_a_rate_limit_is_no_review(self):
        send = lambda *a: (403, {"Retry-After": "60"}, b'{"message": "slow down"}')
        host = GitHub("https://api.github.com", "https://github.com/acme/docs.git", fake({}), send)
        with self.assertRaises(HostError) as e:
            host.merge_pr("tok", PullRequest("1", "", "open"), "t", "m", "0" * 40)
        self.assertIs(type(e.exception), HostError)

    def test_an_azure_outage_makes_no_viewer(self):
        def check(status):
            return Azure("https://dev.azure.com", "https://dev.azure.com/o/p/_git/r", fake({
                "connectionData": (200, {}, {"authenticatedUser": {"id": "1" * 8 + "-0000-0000-0000-" + "0" * 12}}),
                "permissions": (status, {}, {}), "repositories": (200, {}, {"id": "r", "project": {"id": "p"}})})).check("tok")

        self.assertRaises(HostError, check, 503)
        self.assertEqual(check(403).role, "viewer")


class FilesTest(HostedTest):
    def test_downloads_with_any_name(self):
        self.publish_upstream({"files/日本.pdf": b"%PDF", 'files/a "é".pdf': b"%PDF"})
        self.app.mirror.refresh(force=True)
        c = self.register("ann")
        for name in ("日本.pdf", 'a "é".pdf'):
            st, headers, _ = c.get("/api/site/raw?path=" + quote("files/" + name), raw=True)
            self.assertEqual(st, 200)
            self.assertIn("filename*=UTF-8''" + quote(name, safe=""), headers["content-disposition"])
            self.assertRegex(headers["content-disposition"], r'^attachment; filename="[\w.-]+"; ')

    def test_paths_and_moves_that_make_no_sense(self):
        c = self.register("ann")
        put(c, "d/a.md", b"a")
        for to in ("d/e", "d/a/b"):
            st, _, body = c.post("/api/fs/move", {"from": "d", "to": to})
            self.assertEqual(st, 409, body)
        self.assertEqual(c.post("/api/fs/move", {"from": "d", "to": "dd"})[0], 200, "only looks like it")
        self.assertEqual(c.post("/api/fs/mkdir", {"path": "x\ud800"})[0], 400)
        self.assertEqual([e["p"] for e in c.get("/api/fs/tree")[2]["entries"]], ["dd", "dd/a.md", ".trash"])

    def test_a_picture_from_the_repository_can_go_to_the_trash(self):
        c = self.register("ann")
        put(c, "a.md", b"a")
        with open(os.path.join(self.repo(c).work, "pic.svg"), "w") as f:
            f.write("<svg/>")
        self.assertEqual(c.post("/api/fs/move", {"from": "a.md", "to": "a.svg"})[0], 415, "a page does not become one")
        self.assertEqual(c.post("/api/fs/move", {"from": "pic.svg", "to": "pic.html"})[0], 415)
        self.assertEqual(c.post("/api/fs/move", {"from": "pic.svg", "to": ".trash/pic.svg"})[0], 200)

    def test_history_has_what_is_new_on_main(self):
        self.publish_upstream({"a.md": b"one\n"}, "First")
        c = self.register("ann")
        put(c, "own.md", b"mine")
        self.repo(c).commit()
        self.publish_upstream({"a.md": b"two\n"}, "Second")
        self.app.mirror.refresh(force=True)
        page = c.get("/api/site/page?path=a.md")[2]
        found = c.get("/api/site/history?path=a.md")[2]["versions"]
        self.assertEqual([v["message"] for v in found], ["Second", "First"])
        self.assertEqual(found[0]["commit"], page["updated"]["commit"])
        self.assertEqual(c.get(f"/api/site/version?path=a.md&commit={found[0]['commit']}", raw=True)[2], b"two\n")
        self.assertEqual([v["message"] for v in c.get("/api/site/history?path=own.md")[2]["versions"]], ["Add own.md"])


class QuotaTest(HostedTest):
    def test_room_made_can_be_used_at_once(self):
        c = self.register("ann")
        put(c, "a.md", b"a")
        self.app.quota.limit = self.app.quota.usage(c.account) + (2 << 20)
        picture = b"\x89PNG\r\n\x1a\n" + bytes(1500000)
        self.assertEqual(put(c, "p/1.png", picture)[0], 200)
        self.assertEqual(put(c, "2.png", picture)[0], 507)
        self.assertEqual(c.post("/api/fs/remove", {"path": "p", "recursive": True})[0], 200)
        self.assertEqual(put(c, "2.png", picture)[0], 200)
        self.assertEqual(c.post("/api/fs/remove", {"path": "2.png"})[0], 200)
        self.assertEqual(put(c, "3.png", picture)[0], 200)

    def test_nobody_is_refused_on_an_estimate(self):
        now, q = [100.0], Quota(100, lambda account: "/nowhere")
        with mock.patch("app.server.quota.time.monotonic", lambda: now[0]), mock.patch("app.server.quota.folder_size", return_value=10) as count:
            q.check("a", 0, 50)
            q.note("a", 95)  # more than it turned out to be
            now[0] += 6
            q.check("a", 0, 50)
            self.assertEqual(count.call_count, 2)
            count.return_value = 90
            q.note("a", 95)
            now[0] += 6
            for _ in range(5):
                self.assertRaises(Exception, q.check, "a", 0, 50)
            self.assertEqual(count.call_count, 3, "someone at the limit doesn't have it counted with every save")


class GitObjectsTest(HostedTest):
    def object(self, r, data):
        blob = blob_id(data)
        return os.path.join(r.work, ".git", "objects", blob[:2], blob[2:])

    def damage(self, path, data=b""):
        os.chmod(path, 0o600)
        with open(path, "wb") as f:
            f.write(data)

    def test_a_save_repairs_its_damaged_object(self):
        c = self.register("ann")
        put(c, "a.md", b"text")
        r = self.repo(c)
        for left in (b"", b"\0" * 20, open(self.object(r, b"text"), "rb").read()[:-5]):
            self.damage(self.object(r, b"text"), left)
            with self.assertLogs("docs-editor", "WARNING"):
                self.assertEqual(put(c, "a.md", b"text")[0], 200)
            self.assertEqual(git("cat-file", "blob", blob_id(b"text"), cwd=r.work), "text")

    def test_objects_emptied_by_a_power_cut_are_not_committed(self):
        for staged in (False, True):
            with self.subTest(staged=staged):
                c = self.register(f"p{int(staged)}")
                put(c, "old.md", b"old")
                self.repo(c).commit()
                put(c, "a.md", b"text")
                r = self.repo(c)
                if staged:  # it happened between git add and git commit
                    r.g(["add", "-A"])
                self.damage(self.object(r, b"text"))
                self.svc.forget(c.account)  # the server starts again
                r = self.repo(c)
                with self.assertLogs("docs-editor", "WARNING"):
                    self.assertEqual(r.commit()["message"], "Add a.md")
                self.assertEqual(git("show", "HEAD:a.md", cwd=r.work), "text")
                git("fsck", "--strict", cwd=r.work)

    def test_a_commit_waits_for_the_disk(self):
        c = self.register("ann")
        for text in (b"1", b"2", b"3"):
            put(c, "a.md", text)
        put(c, "b.md", b"b")
        r, real, synced = self.repo(c), os.fsync, []

        def fsync(fd):
            synced.append(os.fstat(fd).st_ino)
            real(fd)

        want = {os.stat(self.object(r, t)).st_ino for t in (b"3", b"b")}
        with mock.patch("app.server.gitcore.os.fsync", fsync):
            r.commit()
        self.assertEqual({i for i in synced if i in want}, want)
        self.assertNotIn(os.stat(self.object(r, b"1")).st_ino, synced, "only what is committed")
        self.assertEqual(r.stored, {})


class RemovedMeanwhileTest(HostedTest):
    def test_no_repo_is_kept_for_someone_being_removed(self):
        c = self.register("ann")
        put(c, "a.md", b"a")
        work, lock = self.repo(c).work, self.app.spaces.lock(c.account)
        self.svc.forget(c.account)
        got, asking = [], threading.Event()
        real = self.app.spaces.lock

        def ask(account):
            asking.set()
            return real(account)

        with lock, mock.patch.object(self.app.spaces, "lock", ask):
            t = threading.Thread(target=lambda: got.append(self.svc.repo(c.account)))
            t.start()
            self.assertTrue(asking.wait(10))
            os.rename(work, work + "-gone")
        t.join(10)
        self.assertEqual((got, c.account in self.svc.repos), ([None], False))

    def test_work_for_someone_removed_ends_quietly(self):
        c = self.register("ann")
        put(c, "a.md", b"a")
        r = self.repo(c)
        os.rename(r.work, r.work + "-gone")
        with self.assertNoLogs("docs-editor", "WARNING"):
            self.svc.tick(wait=True)
        self.assertNotIn(c.account, self.svc.repos)


# What the functions in mdindex replace: right, but far too slow for some lines.
OLD_CODE_SPAN = re.compile(r"(`+)(.+?)\1")
OLD_WIKI = re.compile(r"(?<!!)\[\[([^\]|#\n]*)(#[^\]|\n]*)?(?:\|[^\]\n]*)?\]\]")
OLD_PICTURE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
OLD_ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
OLD_RELINK_SPAN = re.compile(r"(`+)[^`]*?\1")
PIECES = ["[", "[", "]", "]", "(", ")", "](", "](", "[[", "]]", "!", "`", "``", "```", "<", ">", '"', "'", " ", "  ", "a", "b", "#", "|", "\t", "a.md", "\u00a0", "# "]


class LongLinesTest(unittest.TestCase):
    def test_the_same_is_found_as_before(self):
        rnd = random.Random(1)
        for _ in range(8000):
            line = "".join(rnd.choice(PIECES) for _ in range(rnd.randint(1, 28)))
            with self.subTest(line=line):
                want = [(m.start(), m.end(), m[1], m[2]) for m in mdindex.RE_LINK.finditer(line)]
                self.assertEqual(mdindex.links(line), want)
                with mock.patch.object(mdindex, "FEW", 0):
                    self.assertEqual(mdindex.links(line), want)
                self.assertEqual(mdindex.wiki_links(line), [(m.start(), m.end(), m[1]) for m in OLD_WIKI.finditer(line)])
                self.assertEqual(mdindex.pictures(line), [(m.start(), m.end(), m[1]) for m in OLD_PICTURE.finditer(line)])
                self.assertEqual(mdindex.code_spans(line), [m.span() for m in OLD_CODE_SPAN.finditer(line)])
                self.assertEqual(relink._code_spans(line), [m.span() for m in OLD_RELINK_SPAN.finditer(line)])
                m = OLD_ATX.match(line)
                self.assertEqual(mdindex.heading(line), m and (len(m[1]), m[2] or ""))

    def test_no_line_takes_long(self):
        """Every one of these took from many seconds to hours."""
        n = 200_000
        for bit in ("[", "[[a", "![", "![a](", "[a](", "](< ", "[a](< ", '[a](b "', "# ", "`", "a`"):
            for start in ("", "# a", "[x"):
                line = start + bit * (n // len(bit))
                t = time.perf_counter()
                mdindex.parse("a.md", line)
                relink.rewrite(line, "a.md", "b/a.md", "a.md", "b/a.md")
                self.assertLess(time.perf_counter() - t, 5, (start, bit))
        for line in ("`" * 3000 + "a" * n, "# a" + " " * n + "b", "[a](b" + " " * n + "c"):
            t = time.perf_counter()
            mdindex.parse("a.md", line)
            self.assertLess(time.perf_counter() - t, 5, line[:10])


if __name__ == "__main__":
    unittest.main()
