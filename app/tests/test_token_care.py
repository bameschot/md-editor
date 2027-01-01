"""What becomes of host tokens: none is kept longer than somebody has a session for it, on disk or in
memory, and a session ends when it is replaced (docs/security/token-store.md)."""

import base64
import contextlib
import io
import os
import subprocess
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from app.server import cli, util
from app.server.auth import LIVE_FOR, PENDING_TTL
from app.server.tokenstore import MAX_TOKEN, TokenError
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
        self.assertEqual(a.post("/api/logout", {})[2], {"ok": True, "token_deleted": False, "at_host": False})
        self.assertTrue(self.app.tokens.has(ANN), "the other session still needs it")
        self.assertEqual(b.get("/api/session")[0], 200)
        self.assertEqual(self.app.auth.live_token(ANN)[0], "tok-ann-1")
        self.assertEqual(b.post("/api/logout", {})[2], {"ok": True, "token_deleted": True, "at_host": False})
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


class TokenRulesTest(TokenCareTest):
    """upstream.token_max_days and upstream.classic_tokens."""

    def settings(self):
        return {"login_limit": 1000, "token_max_days": 90, "classic_tokens": False}

    def test_what_is_taken(self):
        plain = self.app.adapter.get
        day = 86400

        def ends(seconds):
            return {"GitHub-Authentication-Token-Expiration": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(time.time() + seconds))}

        for headers, want in ((ends(30 * day), ""), (ends(90 * day + 3600), ""), (ends(92 * day), "this one expires later"), ({}, "has no expiry date"),
                              ({"GitHub-Authentication-Token-Expiration": "?"}, "the host doesn't say when"),
                              ({**ends(30 * day), "X-OAuth-Scopes": "repo"}, "no classic tokens"), ({**ends(30 * day), "X-OAuth-Scopes": ""}, "no classic tokens")):
            self.app.adapter.get = lambda url, h: (lambda st, _, body: (st, headers, body))(*plain(url, h))
            st, _, body = self.run_.client().post("/api/login/token", {"token": "tok-vic-1"})
            self.assertEqual(st, 403 if want else 200, (headers, body))
            self.assertIn(want, body.get("error", ""))
        body = self.run_.client().get("/api/config")[2]
        self.assertEqual((body["token_max_days"], body["classic_tokens"]), (90, False))

    def test_only_where_the_host_can_tell(self):
        from app.server.config import ConfigError, load

        base = '[server]\npublic_hosts = ["docs.test"]\nproxy = true\ntrusted_proxies = ["127.0.0.1"]\n[upstream]\nkind = "{}"\n{}\n{}'
        path = os.path.join(self.tmp.name, "rules.toml")
        url = 'url = "https://git.test/a/b.git"'
        for kind, rule, said in (("github", "token_max_days = 90", ""), ("gitlab", "token_max_days = 90", ""), ("gitea", "token_max_days = 90", "gitea doesn't say"),
                                 ("hosted", "token_max_days = 90", "no host tokens"), ("github", "classic_tokens = false", ""), ("gitlab", "classic_tokens = false", "github only"),
                                 ("gitea", "token_max_days = 0\nclassic_tokens = true", "")):
            with open(path, "w") as f:
                f.write(base.format(kind, rule, "" if kind == "hosted" else url))
            if said:
                with self.assertRaisesRegex(ConfigError, said):
                    load(path)
            else:
                load(path)


class DevicesTest(TokenCareTest):
    """The account menu's list of where somebody is logged in."""

    def on(self, agent, token="tok-ann-1"):
        c = self.run_.client()
        st, _, body = c.post("/api/login/token", {"token": token}, headers={"User-Agent": agent})
        self.assertEqual(st, 200, body)
        c.refresh_csrf()
        return c

    def test_list_and_end(self):
        self.login()
        here = self.on("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36 Edg/140.0")
        phone = self.on("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605 CriOS/140.0 Mobile Safari/604")
        vic = self.on("curl/8", "tok-vic-1")
        mine = lambda c: {s["device"]: s for s in c.get("/api/sessions")[2]["sessions"]}
        self.assertEqual(set(mine(here)), {"", "Edge on Windows", "Chrome on iPhone"})
        self.assertTrue(mine(here)["Edge on Windows"]["here"] and not mine(here)["Chrome on iPhone"]["here"])
        self.assertEqual(set(mine(vic)), {""})
        # Not somebody else's, nor without the CSRF token.
        other = mine(here)["Chrome on iPhone"]["id"]
        self.assertEqual(vic.post("/api/sessions/end", {"id": other})[0], 404)
        self.assertEqual(here.post("/api/sessions/end", {"id": other}, headers={"X-CSRF-Token": "x"})[0], 403)
        self.assertEqual(phone.get("/api/session")[0], 200)
        self.assertEqual(here.post("/api/sessions/end", {"id": other})[0], 200)
        self.assertEqual(phone.get("/api/session")[0], 401)
        self.assertEqual(here.get("/api/fs/tree")[0], 200, "the stored token is still there for the others")
        for odd in (other, "../x", None, 7, ["a"]):  # over already, or never there
            self.assertEqual(here.post("/api/sessions/end", {"id": odd})[0], 200)
        self.assertEqual(len(mine(here)), 2)
        self.assertEqual(self.run_.client().get("/api/sessions")[0], 401)

    def test_when_it_ends(self):
        c = self.login()
        st, _, body = c.get("/api/session")
        self.assertEqual((body["login"], body["idle"]), ("token", 86400))
        self.assertAlmostEqual(body["left"], 7 * 86400, delta=5)
        with self.later(86000):
            self.assertAlmostEqual(c.get("/api/session")[2]["left"], 7 * 86400 - 86000, delta=5)

    def test_asking_is_not_using(self):
        """An open page asks now and then whether its session goes on. That alone doesn't keep it."""
        c = self.login()
        with self.later(80000):
            self.assertEqual(c.get("/api/session/check")[0], 200)
        with self.later(90000):
            self.assertEqual(c.get("/api/session/check")[0], 401)
        self.assertEqual(self.run_.client().get("/api/session/check")[0], 401)

    def test_an_open_page_is_not_somebody(self):
        """Nor do the event stream of an open page, and what it asks for while nobody is there."""
        from app.server.app import EventStream
        from app.tests.test_gitcore import put

        c = self.login()
        put(c, "a.md", b"# A\n")
        s = self.app.sessions.all()[0]
        stream = EventStream(self.app, s.account, self.app.gitsvc.repo(s.account), c.cookie.split("=", 1)[1])
        quiet = {"X-Background": "1"}
        with self.later(80000):
            self.assertIn(b"event: ping", stream.beat()[0])
            st, _, body = c.request("GET", "/api/session", headers=quiet)
            self.assertEqual(st, 200)
            self.assertAlmostEqual(body["idle_left"], 6400, delta=5)
            self.assertEqual(c.request("POST", "/api/presence", {"pid": "0" * 24, "path": None}, headers=quiet)[0], 200)
        with self.later(86000):  # somebody is back in time
            self.assertEqual(c.get("/api/session")[2]["idle_left"], 86400)
        with self.later(86000 + 86300):
            self.assertIn(b"event: ping", stream.beat()[0])
        with self.later(86000 + 86500):
            self.assertEqual(stream.beat(), (b"event: logout\ndata: {}\n\n", False))
            self.assertEqual(c.get("/api/session")[0], 401)

    def test_names_of_devices(self):
        from app.server.sessions import device

        for agent, name in (("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18 Safari/605.1.15", "Safari on Mac"),
                            ("Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0", "Firefox on Linux"),
                            ("Mozilla/5.0 (Linux; Android 14) Chrome/140 Mobile Safari/537", "Chrome on Android"), ("<b>odd</b> Windows", "A browser on Windows"), ("", "")):
            self.assertEqual(device(agent), name)


class LoginBeforePublishingTest(TokenCareTest):
    HOURS = 72

    def aged(self, c, hours):
        """`c`'s session, as if it had begun `hours` ago."""
        store, sid = self.app.sessions, self.app.sessions.lookup(c.cookie.split("=", 1)[1]).id
        path = os.path.join(store.dir, sid + ".json")
        rec = util.read_json(path)
        rec["created"] -= hours * 3600
        rec["mac"] = store._mac(sid, rec)
        util.write_json(path, rec)

    def test_an_old_login_does_everything_but_publish(self):
        from app.tests.test_gitcore import put

        c = self.login()
        put(c, "a.md", b"# A\n")
        self.aged(c, self.HOURS - 1)
        self.assertEqual(c.post("/api/git/publish/preview", {})[0], 200)
        self.aged(c, 2)
        st, _, body = c.post("/api/git/publish", {"title": "A"})
        self.assertEqual((st, body["login"]), (403, "token"), body)
        self.assertEqual(c.post("/api/git/publish/preview", {})[0], 200, "looking at what would go, and writing the summary, comes before the login")
        put(c, "a.md", b"# A\n\nMore.\n")
        self.assertEqual(c.post("/api/git/commit", {})[0], 200)
        # Somebody else's token doesn't do, and changes nothing here.
        st, _, body = c.post("/api/login/token", {"token": "tok-vic-1", "account": ANN})
        self.assertEqual(st, 403, body)
        self.assertEqual(c.refresh_csrf()[1]["user"]["account"], ANN)
        self.assertEqual(c.post("/api/login/token", {"token": "tok-ann-1", "account": ANN})[0], 200)
        c.refresh_csrf()
        self.assertEqual(c.post("/api/git/publish/preview", {})[0], 200)
        self.assertEqual(c.get("/api/git/status")[2]["pending"], 0, "the draft is as it was")

    def test_it_can_be_turned_off(self):
        self.cfg.publish_login_hours = 0
        c = self.login()
        self.aged(c, 150)
        self.assertEqual(c.post("/api/git/publish", {})[0], 409, "nothing to publish yet")

    def test_server_hosted(self):
        with tempdir() as tmp:
            with Running(make_config(tmp)) as run:
                self.app, app = run.app, self.app
                try:
                    for method, kind in (("key", "key"), ("secret", "secret")):
                        c = run.client()
                        secret = "correct horse battery" if method == "secret" else None
                        st, _, body = c.post("/api/register", {"invite": run.app.accounts.create_invite(), "login": kind, "name": "", "email": f"{kind}@example.com", "method": method, "secret": secret})
                        self.assertEqual(st, 200, body)
                        me, key = body["user"]["account"], body.get("access_key")
                        c.refresh_csrf()
                        self.aged(c, self.HOURS + 1)
                        self.assertEqual(c.post("/api/git/publish", {})[2].get("login"), kind)
                        login = {"key": key} if key else {"login": kind, "secret": secret}
                        self.assertEqual(c.post(f"/api/login/{kind}", {**login, "account": "server-00"})[0], 403)
                        self.assertEqual(c.post(f"/api/login/{kind}", {**login, "account": me})[0], 200)
                        c.refresh_csrf()
                        self.assertEqual(c.post("/api/git/publish", {})[0], 409, "nothing to publish yet")
                finally:
                    run.app.gitsvc.stop()
                    self.app = app


class LongTokenTest(TokenCareTest):
    """Tokens as long as OAuth access tokens get (JWTs of some thousand characters)."""

    LONG = "eyJ0eXAiOiJKV1Qi." + "Zm9vYmFyYmF6cXV4" * 180 + ".c2ln"
    LONGEST = LONG + "x" * (MAX_TOKEN - len(LONG))
    PEOPLE = {**TokenCareTest.PEOPLE, LONG: (1, "ann", "editor"), LONGEST: (1, "ann", "editor")}

    def test_login_restart_and_publish(self):
        from app.tests.test_gitcore import put

        self.assertGreater(len(self.LONG), 2800)
        for token in (self.LONG, self.LONGEST):
            c, other = self.login(token), self.login(token)
            self.assertLess(len(c.cookie), 600, "the cookie doesn't grow with the token")
            self.app.auth.drop_token(ANN)  # as after a restart: only the cookie brings it back
            put(c, "a.md", token[-9:].encode())
            self.assertEqual(self.app.auth.live_token(ANN)[0], token)
            self.assertEqual(other.get("/api/session")[0], 200, "the same token again ends nobody's session")
            self.assertEqual(self.app.tokens.accounts(), [ANN])
            where = subprocess.run(["grep", "-rlaF", token[-40:], self.tmp.name], capture_output=True, text=True)
            self.assertEqual(where.stdout, "", "nowhere on the disk")
        self.assertEqual(c.post("/api/git/commit", {})[0], 200)
        self.assertEqual(c.post("/api/git/publish/preview", {})[0], 200)

    def test_what_is_no_token(self):
        for token, said in ((self.LONGEST + "x", f"{MAX_TOKEN + 1} characters, and the server keeps {MAX_TOKEN} at most"), ("x" * 20000, "too long"),
                            ("tok-ann\n-1xx", "one line"), ("tok-ann -1", "one line"), ("tok-änn-1", "one line"), ("tok-ann\x00-1", "one line"),
                            ("short", "paste a token"), (["tok-ann-1"], "paste a token")):  # fewer than the wrong logins a minute allows
            st, _, body = self.run_.client().post("/api/login/token", {"token": token})
            self.assertEqual(st, 400, (token, body))
            self.assertIn(said, body["error"])
        self.assertEqual(self.run_.client().post("/api/login/token", {"token": "  tok-ann-1\n"})[0], 200, "blanks around it are fine")

    def test_git_sends_it_whole(self):
        """git itself, with a server that asks for a login: GIT_ASKPASS gives it every character."""
        seen = []

        class Host(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.headers.get("Authorization"))
                self.send_response(200 if seen[-1] else 401)
                refs = b"001e# service=git-upload-pack\n0000" + b"003d" + b"a" * 40 + b" refs/heads/main\n" + b"0000"
                self.send_header("WWW-Authenticate", 'Basic realm="x"')
                self.send_header("Content-Type", "application/x-git-upload-pack-advertisement")
                self.send_header("Content-Length", str(len(refs) if seen[-1] else 0))
                self.end_headers()
                if seen[-1]:
                    self.wfile.write(refs)

            def log_message(self, *a):
                pass

        srv = HTTPServer(("127.0.0.1", 0), Host)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            host = f"127.0.0.1:{srv.server_address[1]}"
            p = self.app.git.run(["-c", "protocol.http.allow=always", "ls-remote", f"http://{host}/a/b.git"], token=self.LONGEST, username="ann", host=host,
                                        env={"GIT_ALLOW_PROTOCOL": "http"})
            self.assertIn(b"refs/heads/main", p.stdout)
            self.assertEqual(base64.b64decode(seen[-1].removeprefix("Basic ")).decode(), "ann:" + self.LONGEST)
        finally:
            srv.shutdown()
            srv.server_close()


class KeyFileTest(unittest.TestCase):
    """server.key_file, as an administrator moves the key there (docs/security/operating-safely.md)."""

    def test_moving_the_key_logs_nobody_out_and_a_new_one_everyone(self):
        people = {"tok-vic-1": (2, "vic", "viewer")}
        with tempdir() as tmp:
            cfg = make_config(tmp, kind="github", upstream_url=bare_repo_with_users(tmp), api_url="https://api.github.test")

            def ask(cookie=None):
                with Running(cfg, fake_github(people), mirror_host="github.test") as run:
                    c = run.client()
                    c.cookie = cookie
                    if not cookie:
                        self.assertEqual(c.post("/api/login/token", {"token": "tok-vic-1"})[0], 200)
                    s = run.app.sessions.lookup(c.cookie.split("=", 1)[1])
                    out = c.cookie, s and run.app.auth.token_for(s)
                    run.app.auth.tidy()
                    left = run.app.tokens.accounts()
                    run.app.gitsvc.stop()
                    return (*out, left)

            cookie, token, _ = ask()
            self.assertEqual(token, "tok-vic-1")
            cfg.key_file = os.path.join(tmp, "apart.key")
            with self.assertRaisesRegex(TokenError, "no file at"):
                ask(cookie)
            os.rename(os.path.join(cfg.secrets_dir, "server.key"), cfg.key_file)
            self.assertEqual(ask(cookie)[1:], ("tok-vic-1", [VIC]))
            self.assertFalse(os.path.exists(os.path.join(cfg.secrets_dir, "server.key")))
            with open(cfg.key_file, "w") as f:
                f.write(os.urandom(32).hex() + "\n")
            self.assertEqual(ask(cookie)[1:], (None, []), "and what the old key kept is cleared away")

    @mock.patch("app.server.cli.setup_logging")
    def test_a_wrong_path_is_a_mistake_in_the_configuration(self, _):
        with tempdir() as tmp:
            toml, cert = os.path.join(tmp, "c.toml"), os.path.join(tmp, "x.pem")
            for path, text in ((cert, "x"), (toml, '[server]\npublic_hosts = ["docs.test"]\ntls_cert = "x.pem"\ntls_key = "x.pem"\nkey_file = "keys/server.key"\n')):
                with open(path, "w") as f:
                    f.write(text)
            for args in (["check-config"], ["serve"], ["admin", "sessions"]):
                err = io.StringIO()
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()), mock.patch("os.geteuid", return_value=1000):
                    self.assertEqual(cli.main([args[0], "-c", toml, *args[1:]]), 2)
                self.assertIn(f"no file at {tmp}/keys/server.key", err.getvalue())
            os.mkdir(os.path.join(tmp, "keys"))
            with open(os.path.join(tmp, "keys", "server.key"), "wb") as f:
                f.write(os.urandom(32))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["check-config", "-c", toml]), 0)
            self.assertIn(f"the server key in {tmp}/keys/server.key", out.getvalue())


if __name__ == "__main__":
    unittest.main()
