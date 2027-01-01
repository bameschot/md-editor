"""Phase 8: quotas, housekeeping, logs that keep secrets out, and the start-up checks."""

import logging
import os
import stat
import subprocess
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from app.server import quota as quota_mod
from app.server.cli import preflight
from app.server.sessions import MAX_PER_ACCOUNT
from app.tests.support import Running, bare_repo_with_users, make_config, tempdir
from app.tests.test_gitcore import ENV, git, put
from app.tests.test_server import fake_github

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 24


def picture(kb: int) -> bytes:
    return PNG + os.urandom(kb * 1024)  # random: git can't compress it away


class HostedMixin:
    def start(self, **kw):
        self.tmp = tempdir()
        self.cfg = make_config(self.tmp.name, **kw)
        self.run_ = Running(self.cfg).__enter__()
        self.app = self.run_.app

    def tearDown(self):
        self.app.gitsvc.stop()
        self.run_.__exit__()
        self.tmp.cleanup()

    def register(self, login, method="key", secret=None):
        c = self.run_.client()
        st, _, body = c.post("/api/register", {"invite": self.app.accounts.create_invite(), "login": login, "name": login.title(), "email": f"{login}@example.com", "method": method, "secret": secret})
        self.assertEqual(st, 200, body)
        c.refresh_csrf()
        c.account = body["user"]["account"]
        c.key = body.get("access_key")
        return c


class QuotaTest(HostedMixin, unittest.TestCase):
    def setUp(self):
        self.start(quota_mb=1)

    def test_growing_stops_at_the_limit_tidying_up_never_does(self):
        a = self.register("ann")
        b = self.register("bo")
        for i in range(3):
            self.assertEqual(put(a, f"assets/p{i}.png", picture(280))[0], 200)
        st, _, body = put(a, "assets/p3.png", picture(280))
        self.assertEqual(st, 507)
        self.assertIn("1 MB limit", body["error"])
        self.assertFalse(os.path.exists(os.path.join(self.cfg.data_dir, "users", a.account, "work", "assets", "p3.png")))
        # The same size or smaller: fine. Deleting: fine.
        self.assertEqual(put(a, "assets/p0.png", picture(100))[0], 200)
        self.assertEqual(a.post("/api/fs/remove", {"path": "assets/p1.png"})[0], 200)
        self.assertEqual(a.post("/api/fs/move", {"from": "assets/p2.png", "to": "assets/q2.png"})[0], 200)
        # Someone else's room is their own.
        self.assertEqual(put(b, "assets/p.png", picture(280))[0], 200)
        # After the next count, the room freed is there again.
        self.app.quota.forget(a.account)
        self.assertEqual(put(a, "assets/p3.png", picture(280))[0], 200)

    def test_saving_the_same_size_again_and_again_stops_too(self):
        """git keeps every version, so a page that never grows could fill the disk."""
        a = self.register("ann")
        kept = 0
        for i in range(12):  # text that doesn't compress
            st, _, body = put(a, "big.md", os.urandom(75_000).hex().encode())
            if st != 200:
                break
            kept += 1
        self.assertEqual(st, 507, "150 KB that git keeps each time, with 1 MB of room")
        self.assertIn("within two hours", body["error"])
        self.assertGreater(kept, 1)
        home = os.path.join(self.cfg.data_dir, "users", a.account)
        self.assertLess(quota_mod.folder_size(home), 1.3 * (1 << 20))
        # Pictures the same way: git has the former one once it is committed.
        self.assertEqual(put(a, "p.png", picture(280))[0], 507)
        # What makes room works still.
        self.assertEqual(put(a, "big.md", b"# Short\n")[0], 200)
        self.assertEqual(a.post("/api/fs/move", {"from": "big.md", "to": ".trash/big.md"})[0], 200)

    def test_many_saves_at_once_dont_share_the_same_room(self):
        a = self.register("ann")
        put(a, "a.md", b"# A\n")
        with ThreadPoolExecutor(10) as ex:
            done = list(ex.map(lambda i: put(a, f"assets/p{i}.png", picture(280))[0], range(10)))
        self.assertEqual((done.count(200), done.count(507)), (3, 7))

    def test_a_save_that_fails_takes_no_room(self):
        a = self.register("ann")
        put(a, "a.md", b"# A\n")
        before = self.app.quota.known(a.account)
        stale = a.request("PUT", "/api/fs/file?path=a.md&base=" + "0" * 40, b"x" * 100_000, headers={"Content-Type": "application/octet-stream"})
        self.assertEqual(stale[0], 409)
        self.assertEqual(put(a, "no.exe", b"x" * 100_000)[0], 415)
        self.assertEqual(self.app.quota.known(a.account), before)

    def test_old_versions_make_room_within_hours_when_it_runs_out(self):
        a = self.register("ann")
        self.assertIn(507, (put(a, "big.md", os.urandom(75_000).hex().encode())[0] for _ in range(12)))
        r = self.app.gitsvc.repo(a.account)
        r.commit()
        self.assertTrue(self.app.quota.crowded(a.account))
        objects = os.path.join(r.work, ".git", "objects")
        past = time.time() - 2 * 3600
        for d, _, names in os.walk(objects):
            for n in names:
                os.utime(os.path.join(d, n), (past, past))
        r.gc_at = past
        self.app.gitsvc.tick(wait=True)  # also while the editor is active
        self.assertGreater(r.gc_at, past)
        self.assertFalse(self.app.quota.crowded(a.account))
        self.assertEqual(put(a, "big.md", b"# There is room again\n")[0], 200)
        subprocess.run(["git", "fsck", "--no-progress"], cwd=r.work, env=ENV, check=True, capture_output=True)

    def test_counted_at_most_once_a_minute(self):
        a = self.register("ann")
        put(a, "a.md", b"# A\n")
        with mock.patch.object(quota_mod, "folder_size", wraps=quota_mod.folder_size) as count:
            for i in range(5):
                put(a, f"b{i}.md", b"# B\n")
            self.assertLessEqual(count.call_count, 1)

    def test_local_mode_and_zero_have_no_limit(self):
        self.assertFalse(quota_mod.Quota(0, lambda a: "/").on)
        from app.server.config import local

        self.assertEqual(local(self.tmp.name, os.path.join(self.tmp.name, "d"), 0).quota_mb, 0)


class SessionCapTest(HostedMixin, unittest.TestCase):
    def setUp(self):
        self.start()

    def test_at_most_twenty_sessions_per_account_oldest_go(self):
        a = self.register("ann")
        sessions = self.app.sessions
        made = []
        for i in range(MAX_PER_ACCOUNT + 3):
            with mock.patch("app.server.util.now", return_value=time.time() + i):
                made.append(sessions.create(a.account, "editor", {})[1].id)
        mine = {s.id for s in sessions.all() if s.account == a.account}
        self.assertEqual(len(mine), MAX_PER_ACCOUNT)
        self.assertTrue(set(made[-MAX_PER_ACCOUNT:]) <= mine, "the newest stay")
        self.assertEqual(self.register("bo").get("/api/fs/tree")[0], 200, "others are not affected")


class HousekeepingTest(HostedMixin, unittest.TestCase):
    def setUp(self):
        self.start()

    def test_old_unreachable_objects_and_temp_files_go(self):
        a = self.register("ann")
        put(a, "a.md", b"# A\n")
        r = self.app.gitsvc.repo(a.account)
        r.commit()
        work = r.work
        store = lambda data: subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=work, input=data, capture_output=True, env=ENV, check=True).stdout.decode().strip()
        old, new = store(b"old unreachable\n"), store(b"new unreachable\n")
        month = time.time() - 30 * 86400
        os.utime(os.path.join(work, ".git", "objects", old[:2], old[2:]), (month, month))
        tmp = os.path.join(work, ".git", "docs-editor-tmp")
        os.makedirs(tmp, exist_ok=True)
        for name, at in (("w-stale", month), ("w-fresh", time.time())):
            with open(os.path.join(tmp, name), "wb") as f:
                f.write(b"x")
            os.utime(os.path.join(tmp, name), (at, at))
        r.maintain()
        exists = lambda oid: subprocess.run(["git", "cat-file", "-e", oid], cwd=work, env=ENV).returncode == 0
        self.assertFalse(exists(old))
        self.assertTrue(exists(new), "kept for two weeks")
        self.assertEqual(sorted(os.listdir(tmp)), ["w-fresh"])
        subprocess.run(["git", "fsck", "--no-progress"], cwd=work, env=ENV, check=True, capture_output=True)
        self.assertIn("a.md", git("ls-tree", "-r", "--name-only", "HEAD", cwd=work))
        self.assertTrue(git("log", "--format=%H", "origin/main", cwd=work), "the history borrowed from the mirror still reads")

    def test_runs_once_a_day_while_the_editor_is_away(self):
        a = self.register("ann")
        put(a, "a.md", b"# A\n")
        svc = self.app.gitsvc
        r = svc.repo(a.account)
        r.commit()
        r.gc_at = time.time() - 2 * 86400
        with mock.patch.object(type(r), "maintain") as m:
            svc.tick(wait=True)
            m.assert_not_called()  # still active
            svc.active[a.account] = 0
            svc.tick(wait=True)
            m.assert_called_once()


class LoggingTest(unittest.TestCase):
    """Logs carry what happened, to whom, from where; never a token, key, secret, invite, cookie,
    CSRF token or page text (plan: Security, Hardening)."""

    def capture(self):
        return self.assertLogs("docs-editor", level="DEBUG")

    def check_clean(self, lines, secrets):
        text = "\n".join(lines)
        for s in secrets:
            if s:
                self.assertNotIn(s, text)

    def test_hosted_flow(self):
        with tempdir() as tmp:
            cfg = make_config(tmp)
            with Running(cfg) as run:
                app = run.app
                with self.capture() as logs:
                    invite = app.accounts.create_invite()
                    c = run.client()
                    st, _, body = c.post("/api/register", {"invite": invite, "login": "ann", "name": "Ann", "email": "ann@example.com", "method": "key"})
                    key = body["access_key"]
                    c.refresh_csrf()
                    put(c, "secret-page.md", b"# Plan\n\nPAGE-TEXT-MARKER\n")
                    c.get("/api/fs/file?path=secret-page.md&t=QUERY-MARKER")
                    app.gitsvc.repo(body["user"]["account"]).commit()
                    self.assertEqual(c.post("/api/git/publish", {"title": "TITLE-OK"})[0], 200)
                    c.post("/api/logout")
                    secret = "my own secret phrase 42"
                    c2 = run.client()
                    c2.post("/api/register", {"invite": app.accounts.create_invite(), "login": "bo", "name": "Bo", "email": "bo@example.com", "method": "secret", "secret": secret})
                    run.client().post("/api/login/secret", {"login": "bo", "secret": "wrong guess 12345678"})
                    run.client().post("/api/login/key", {"key": key[:-4] + "AAAA"})
                    c3 = run.client()
                    c3.post("/api/login/key", {"key": key})
                    c3.refresh_csrf()
                    c3.csrf = "forged"
                    put(c3, "x.md", b"x")
                    app.gitsvc.stop()
                lines = logs.output
                self.check_clean(lines, [key, secret, "wrong guess", invite, "PAGE-TEXT-MARKER", "QUERY-MARKER", c3.cookie.split("=", 1)[1],
                                         c2.csrf, (c.cookie or "x=").split("=", 1)[1]])
                text = "\n".join(lines)
                acct = body["user"]["account"]
                for want in (f"registration: {acct} (editor) from 127.0.0.1", "login with an access key refused (401) from 127.0.0.1",
                             "login with a secret refused", f"login with an access key: {acct}", f"logout: {acct}", f"publish by {acct}: done",
                             f"wrong CSRF token for {acct} on /api/fs/file", f"127.0.0.1 PUT /api/fs/file 200 {acct}", "127.0.0.1 POST /api/register 200 -"):
                    self.assertIn(want, text)
                self.assertTrue(any(l.startswith("INFO:docs-editor.audit:") for l in lines))

    def test_token_host_flow(self):
        people = {"tok-SECRET-ann-1": (1, "ann", "editor")}
        with tempdir() as tmp:
            bare = bare_repo_with_users(tmp)
            cfg = make_config(tmp, kind="github", upstream_url=bare, api_url="https://api.github.test")
            with Running(cfg, fake_github(people), mirror_host="github.test") as run:
                app = run.app
                with self.capture() as logs:
                    run.client().post("/api/login/token", {"token": "tok-WRONG-guess"})
                    c = run.client()
                    st, _, body = c.post("/api/login/token", {"token": "tok-SECRET-ann-1"})
                    ticket = body["ticket"]
                    st, _, body = c.post("/api/register/token", {"ticket": ticket, "name": "Ann", "email": "ann@example.com"})
                    self.assertEqual(st, 200, body)
                    c.refresh_csrf()
                    put(c, "a.md", b"# A\n\nPAGE-TEXT-MARKER\n")
                    r = app.gitsvc.repo("github-1")
                    r.commit()
                    r.backup_push()
                    r.fetch(force=True)
                    app.auth.revoke("github-1")
                    app.gitsvc.stop()
                self.check_clean(logs.output, ["tok-SECRET-ann-1", "tok-WRONG-guess", ticket, "PAGE-TEXT-MARKER", c.cookie.split("=", 1)[1], c.csrf])
                text = "\n".join(logs.output)
                self.assertIn("login with a host token refused (401)", text)
                self.assertIn("login with a host token: not registered yet", text)
                self.assertIn("registration with a host token: github-1 (editor)", text)
                self.assertIn("write access removed on the host: github-1", text)


class AccountHeaderTest(HostedMixin, unittest.TestCase):
    def setUp(self):
        self.start()

    def test_api_answers_say_whose_they_are(self):
        a = self.register("ann")
        self.assertEqual(a.get("/api/fs/tree")[1].get("x-account"), a.account)
        self.assertEqual(a.request("PUT", "/api/fs/file?path=x.md", b"x", headers={"X-CSRF-Token": "forged", "Content-Type": "application/octet-stream"})[1].get("x-account"), a.account)
        self.assertNotIn("x-account", a.get("/", raw=True)[1])
        self.assertNotIn("x-account", self.run_.client().get("/api/config")[1])


class PreflightTest(unittest.TestCase):
    def test_checks(self):
        with tempdir() as tmp:
            key = os.path.join(tmp, "key.pem")
            with open(key, "w") as f:
                f.write("k")
            os.chmod(key, 0o644)
            data = os.path.join(tmp, "data")
            os.makedirs(data)
            os.chmod(data, 0o755)
            cfg = make_config(tmp, tls_cert=key, tls_key=key, data_dir=data)
            with mock.patch("os.geteuid", return_value=0):
                with self.assertRaises(SystemExit) as e:
                    preflight(cfg)
                self.assertIn("root", str(e.exception))
            warnings = preflight(cfg)
            self.assertTrue(any("key.pem" in w and "chmod 600" in w for w in warnings), warnings)
            self.assertEqual(stat.S_IMODE(os.stat(data).st_mode), 0o700)
            os.chmod(key, 0o600)
            self.assertEqual(preflight(cfg), [])
            # The server key somewhere else: private too, and the one in the data folder no longer needed.
            cfg.key_file = os.path.join(tmp, "server.key")
            for path, mode in ((cfg.key_file, 0o644), (os.path.join(cfg.secrets_dir, "server.key"), 0o600)):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(b"k" * 32)
                os.chmod(path, mode)
            warnings = preflight(cfg)
            self.assertEqual(len(warnings), 2, warnings)
            self.assertIn("the server key", warnings[0])
            self.assertIn("no longer used", warnings[1])
            cfg.key_file = None
            # Without TLS between a proxy and the server, only on this machine.
            cfg.tls_cert = cfg.tls_key = None
            cfg.proxy = True
            for nets, n in ((["127.0.0.1"], 0), (["127.0.0.0/8", "::1"], 0), (["127.0.0.1", "10.0.0.0/8"], 1)):
                cfg.trusted_proxies = nets
                self.assertEqual(len(preflight(cfg)), n, nets)
            self.assertIn("(10.0.0.0/8) isn't encrypted", preflight(cfg)[0])
            cfg.tls_cert = cfg.tls_key = key
            self.assertEqual(preflight(cfg), [])
            cfg.proxy = False
            with mock.patch("hashlib.scrypt", None, create=True), mock.patch("app.server.cli.hasattr", side_effect=lambda o, n: n != "scrypt", create=True):
                with self.assertRaises(SystemExit):
                    preflight(cfg)


if __name__ == "__main__":
    logging.basicConfig()
    unittest.main()
