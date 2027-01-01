"""What becomes of host tokens: none is kept longer than somebody has a session for it, on disk or in
memory, and a session ends when it is replaced (docs/security/token-store.md)."""

import contextlib
import io
import os
import time
import unittest
from unittest import mock

from app.server import cli, util
from app.server.auth import LIVE_FOR, PENDING_TTL
from app.tests.support import Running, bare_repo_with_users, make_config, tempdir
from app.tests.test_server import fake_github

ANN, VIC = "github-1", "github-2"


class TokenCareTest(unittest.TestCase):
    PEOPLE = {"tok-ann-1": (1, "ann", "editor"), "tok-ann-2": (1, "ann", "editor"), "tok-vic-1": (2, "vic", "viewer")}

    def setUp(self):
        self.tmp = tempdir()
        self.cfg = make_config(self.tmp.name, kind="github", upstream_url=bare_repo_with_users(self.tmp.name), api_url="https://api.github.test",
                               **self.settings())
        self.run_ = Running(self.cfg, fake_github(self.PEOPLE), mirror_host="github.test").__enter__()
        self.app = self.run_.app

    def settings(self):
        return {"login_limit": 1000}

    def tearDown(self):
        self.app.gitsvc.stop()
        self.run_.__exit__()
        self.tmp.cleanup()

    def login(self, token="tok-ann-1", c=None):
        c = c or self.run_.client()
        st, _, body = c.post("/api/login/token", {"token": token})
        self.assertEqual(st, 200, body)
        if body.get("register"):
            st, _, body = c.post("/api/register/token", {"ticket": body["ticket"], "name": "Ann", "email": "ann@example.com"})
            self.assertEqual(st, 200, body)
        c.refresh_csrf()
        return c

    def later(self, seconds):
        return mock.patch("app.server.util.now", return_value=util.now() + seconds)

    def admin(self, *args):
        toml = os.path.join(self.tmp.name, "c.toml")
        out = io.StringIO()
        with open(toml, "w"):
            pass
        with mock.patch("app.server.config.load", return_value=self.cfg), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                mock.patch("app.server.cli.setup_logging"):
            code = cli.main(["admin", "-c", toml, *args])
        return code, out.getvalue()


class EndOfTokensTest(TokenCareTest):
    def test_the_last_logout_deletes_the_stored_token(self):
        a, b = self.login(), self.login()
        self.assertEqual(a.post("/api/logout", {})[2], {"ok": True, "token_deleted": False})
        self.assertTrue(self.app.tokens.has(ANN), "the other session still needs it")
        self.assertEqual(b.get("/api/session")[0], 200)
        self.assertEqual(self.app.auth.live_token(ANN)[0], "tok-ann-1")
        self.assertEqual(b.post("/api/logout", {})[2], {"ok": True, "token_deleted": True})
        self.assertFalse(self.app.tokens.stored(ANN))
        self.assertIsNone(self.app.auth.live_token(ANN))
        self.assertEqual(os.listdir(os.path.join(self.cfg.secrets_dir, "sessions")), [])
        self.login()  # and the next login works as before
        self.assertTrue(self.app.tokens.has(ANN))

    def test_an_old_copy_of_the_cookie_and_session_is_worth_nothing_after_that(self):
        from app.server.tokenstore import TokenStore

        a = self.login()
        s = self.app.sessions.lookup(a.cookie.split("=", 1)[1])
        a.post("/api/logout", {})
        self.login()  # the same token again: under another key
        store = TokenStore(self.cfg.secrets_dir, self.app.tokens.key)
        self.assertIsNone(store.token(ANN, s.s, s.p))

    def test_log_out_everywhere(self):
        a, b, vic = self.login(), self.login(), self.login("tok-vic-1")
        b_events = self.app.events
        heard = []
        with mock.patch.object(b_events, "publish", lambda account, kind, data: heard.append((account, kind))):
            self.assertEqual(a.post("/api/logout", {"everywhere": True})[2]["token_deleted"], True)
        self.assertIn((ANN, "logout"), heard, "open pages on other devices hear it at once")
        self.assertEqual([c.get("/api/session")[0] for c in (a, b, vic)], [401, 401, 200])
        self.assertFalse(self.app.tokens.stored(ANN))
        self.assertTrue(self.app.tokens.has(VIC), "nobody else's")

    def test_logging_out_everywhere_needs_the_session_and_its_csrf_token(self):
        a = self.login()
        self.assertEqual(a.post("/api/logout", {"everywhere": True}, headers={"X-CSRF-Token": "x"})[0], 403)
        self.assertEqual(self.run_.client().post("/api/logout", {"everywhere": True})[2]["token_deleted"], False)
        self.assertEqual(a.get("/api/session")[0], 200)

    def test_sessions_that_ran_out_take_the_token_along(self):
        self.login()
        self.app.auth.tidy()
        self.assertTrue(self.app.tokens.has(ANN))
        with self.later(self.cfg.session_idle_hours * 3600 + 60):
            self.app.auth.tidy()
        self.assertFalse(self.app.tokens.stored(ANN))

    def test_admin_commands_that_end_sessions(self):
        self.login()
        one, two = [s.id for s in self.app.sessions.all()] + [s.id for s in [self.app.sessions.lookup(self.login().cookie.split("=", 1)[1])]]
        self.assertEqual(self.admin("end-session", one[:16]), (0, "session ended\n"))
        self.assertTrue(self.app.tokens.has(ANN))
        code, said = self.admin("end-session", two[:16])
        self.assertEqual(code, 0)
        self.assertIn("its stored token was deleted", said)
        self.assertFalse(self.app.tokens.stored(ANN))
        # The server still has it in memory, and finds out.
        self.login()
        self.assertTrue(self.app.auth.live_token(ANN))
        self.assertIn("1 sessions ended; the stored token was deleted", self.admin("end-sessions", ANN)[1])
        self.assertEqual(self.admin("end-sessions", "../x")[0], 1)
        with self.later(61):
            self.app.auth.sweep()
            self.assertIsNone(self.app.auth.live_token(ANN))

    def test_a_login_meanwhile_keeps_its_token(self):
        """The last session ends while the same person logs in somewhere else."""
        import threading

        for _ in range(15):
            a = self.login()
            out = []
            t = threading.Thread(target=lambda: out.append(self.login()))
            t.start()
            a.post("/api/logout", {})
            self.app.auth.tidy()
            t.join()
            s = self.app.sessions.lookup(out[0].cookie.split("=", 1)[1])
            self.assertEqual(self.app.auth.token_for(s), "tok-ann-1")
            out[0].post("/api/logout", {})


class MemoryTest(TokenCareTest):
    def until(self, ok):
        end = time.monotonic() + 10
        while not ok() and time.monotonic() < end:
            time.sleep(0.05)
        self.assertTrue(ok())

    def test_a_token_leaves_memory_in_time_though_nobody_asks_for_it(self):
        self.login()
        self.app.gitsvc.start()
        self.assertIn(ANN, self.app.auth._live)
        with self.later(LIVE_FOR - 5):
            time.sleep(2.5)
            self.assertIn(ANN, self.app.auth._live)
        with self.later(LIVE_FOR + 5):
            self.until(lambda: ANN not in self.app.auth._live)

    def test_an_unfinished_registration_too(self):
        c = self.run_.client()
        ticket = c.post("/api/login/token", {"token": "tok-ann-1"})[2]["ticket"]
        self.app.gitsvc.start()
        with self.later(PENDING_TTL + 5):
            self.until(lambda: not self.app.auth._pending)
        self.assertEqual(c.post("/api/register/token", {"ticket": ticket, "name": "Ann", "email": "a@example.com"})[0], 410)


class ReplacedSessionTest(TokenCareTest):
    def test_logging_in_again_in_the_same_browser_ends_the_session_before(self):
        c = self.login()
        old = self.run_.client()
        old.cookie = c.cookie
        other = self.login()
        self.login(c=c)
        self.assertNotEqual(c.cookie, old.cookie)
        self.assertEqual([x.get("/api/session")[0] for x in (c, old, other)], [200, 401, 200])
        self.assertEqual(len(self.app.sessions.all()), 2)

    def test_as_someone_else(self):
        c = self.login()
        self.login("tok-vic-1", c)
        self.assertEqual([s.account for s in self.app.sessions.all()], [VIC])
        self.assertEqual(self.app.tokens.accounts(), [VIC])
        self.assertIsNone(self.app.auth.live_token(ANN))

    def test_a_login_that_fails_ends_nothing(self):
        c = self.login()
        self.assertEqual(c.post("/api/login/token", {"token": "tok-wrong-1"})[0], 401)
        self.assertEqual(c.get("/api/session")[0], 200)


if __name__ == "__main__":
    unittest.main()
