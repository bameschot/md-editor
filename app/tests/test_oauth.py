"""Logging in at the git host instead of with a token (app/server/oauth.py), against a host that is as
strict as the real ones (fakehost.py)."""

import base64
import contextlib
import http.client
import io
import json
import os
import ssl
import subprocess
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from app.server import backup, check, cli, oauth, util
from app.server.auth import AuthError
from app.server.config import ConfigError, load
from app.server.gitrun import Git
from app.server.hosts import Bearer, HostError
from app.server.tokenstore import MAX_TOKEN, xor
from app.tests.fakehost import SECRET, FakeHost, secret_file
from app.tests.support import Client, Running, bare_repo_with_users, make_config, tempdir
from app.tests.test_gitcore import git, put
from app.tests.test_publish import FakeGitHub
from app.tests.test_server import fake_github

ANN, VIC = "github-1", "github-2"


def oauth_key(s):
    return xor(s.s, s.p)


class Browser(Client):
    """A client that keeps every cookie, and goes to the host and back. As a browser does, it leaves the
    session's cookie (SameSite=Strict) out when another site sends it here."""

    def __init__(self, port):
        super().__init__(port)
        self.jar = {}

    def request(self, method, path, body=None, headers=None, raw=False, from_host=False):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        jar = {k: v for k, v in self.jar.items() if k == "de-login" or not from_host}
        h = {"Host": f"127.0.0.1:{self.port}", "Cookie": "; ".join(f"{k}={v}" for k, v in jar.items()), "X-CSRF-Token": self.csrf or ""}
        if method != "GET":
            h |= {"Origin": f"http://127.0.0.1:{self.port}", "X-Docs-Editor": "1", "Content-Type": "application/json"}
        data = body if isinstance(body, bytes) else json.dumps(body if body is not None else {}).encode() if method != "GET" else None
        conn.request(method, path, body=data, headers={k: v for k, v in {**h, **(headers or {})}.items() if v})
        r = conn.getresponse()
        payload = r.read()
        self.set = [v for k, v in r.getheaders() if k.lower() == "set-cookie"]
        for c in self.set:
            name, _, value = c.split(";")[0].partition("=")
            self.jar.pop(name, None)
            if value:
                self.jar[name] = value
        self.cookie = f"de={self.jar['de']}" if "de" in self.jar else None
        conn.close()
        hdrs = {k.lower(): v for k, v in r.getheaders()}
        try:
            return r.status, hdrs, payload if raw else json.loads(payload or b"{}")
        except ValueError:
            return r.status, hdrs, payload

    def to_host(self, **extra) -> str:
        """Set out; the address the host sends the browser back to."""
        st, _, body = self.post("/api/login/oauth", extra)
        assert st == 200, body
        u = urlsplit(body["url"])
        conn = http.client.HTTPConnection(u.hostname, u.port, timeout=30)
        conn.request("GET", f"{u.path}?{u.query}")
        r = conn.getresponse()
        text = r.read()
        conn.close()
        assert r.status == 302, text
        return r.getheader("Location")

    def back(self, url: str) -> dict:
        u = urlsplit(url)
        st, hdrs, _ = self.request("GET", f"{u.path}?{u.query}", from_host=True)
        assert (st, hdrs["location"]) == (303, "/login/done"), (st, hdrs)
        return self.post("/api/login/oauth/result", {})[2]

    def log_in(self, **extra) -> dict:
        out = self.back(self.to_host(**extra))
        if "register" in out:
            st, _, body = self.post("/api/register/token", {"ticket": out["register"]["ticket"], "name": "Ann", "email": "ann@example.com"})
            assert st == 200, body
            out = {"ok": True}
        self.refresh_csrf()
        return out


class OAuthTest(unittest.TestCase):
    KIND = "github"

    def setUp(self):
        self.tmp = tempdir()
        self.host = FakeHost(self.KIND)
        self.cfg = make_config(self.tmp.name, kind=self.KIND, upstream_url=bare_repo_with_users(self.tmp.name), api_url="https://api.host.test", login_limit=1000,
                               login_methods=["oauth", "token"], client_id="the-client", client_secret_file=secret_file(self.tmp.name), tenant="contoso.example")
        self.people = self.host.people
        self.people |= {"tok-ann-1": (1, "ann", "editor"), "tok-ann-2": (1, "ann", "editor")}
        get = fake_github(self.people) if self.KIND == "github" else self.host.get
        self.run_ = Running(self.cfg, get, mirror_host="host.test", send=lambda *a: (500, {}, b"")).__enter__()
        self.app = self.run_.app
        self.auth = self.app.auth
        self.host.attach(self.app, self.run_.port)

    def tearDown(self):
        self.app.gitsvc.stop()
        self.run_.__exit__()
        self.host.close()
        self.tmp.cleanup()

    def browser(self, **extra):
        b = Browser(self.run_.port)
        out = b.log_in(**extra)
        self.assertEqual(out.get("ok"), True, out)
        return b

    def session(self, b):
        return self.app.sessions.lookup(b.jar["de"])

    def later(self, seconds):
        return mock.patch("app.server.util.now", return_value=util.now() + seconds)

    def grants(self):
        return set(self.app.grants.accounts())

    def until(self, ok, what=""):
        end = time.monotonic() + 5
        while not ok():
            self.assertLess(time.monotonic(), end, what)
            time.sleep(0.02)


class LoginTest(OAuthTest):
    def test_first_login_registers_and_the_next_one_does_not(self):
        b = Browser(self.run_.port)
        self.assertEqual(b.get("/api/config")[2]["login"], ["oauth", "token"])
        out = b.back(b.to_host())
        self.assertEqual((out["register"]["login"], out["register"]["warnings"]), ("ann", []))
        self.assertNotIn("de", b.jar)
        self.assertEqual(b.post("/api/login/oauth/result", {})[2], {}, "told once")
        self.assertEqual(b.log_in(), {"ok": True})
        self.assertEqual(b.refresh_csrf()[1]["user"]["account"], ANN, "the same account as with a token")
        put(b, "a.md", b"# A\n")
        self.assertEqual(b.post("/api/git/commit", {})[0], 200)
        token, user = self.auth.live_token(ANN)
        self.assertIsInstance(token, Bearer)
        self.assertEqual((token in self.people, user), (True, "x-access-token"))

    def test_nothing_of_it_is_on_the_disk_or_in_the_log(self):
        with self.assertLogs("docs-editor", "DEBUG") as logs:
            b = Browser(self.run_.port)
            url = b.to_host()
            code = parse_qs(urlsplit(url).query)["code"][0]
            b.back(url)
            b = self.browser()
            put(b, "a.md", b"# A\n")
        g = oauth.Grant.from_text(self.app.grants.read(self.session(b).id, oauth_key(self.session(b))))
        words = [g.access, g.refresh, code, b.jar["de"], *(f["code_verifier"] for f in self.host.forms if "code_verifier" in f)]
        for word in words:
            self.assertNotIn(word, "\n".join(logs.output))
            found = subprocess.run(["grep", "-rlaF", "--", word, self.cfg.data_dir], capture_output=True, text=True).stdout
            self.assertEqual(found, "")
        self.assertNotIn(SECRET, "\n".join(logs.output))
        # Nor in a backup, whatever it is masked with.
        os.mkdir(self.tmp.name + "/backups")
        with mock.patch.object(backup, "check_owner"):
            path = backup.backup(self.cfg, self.tmp.name + "/backups")
        listed = subprocess.run(["tar", "tf", path], capture_output=True, text=True, check=True).stdout
        self.assertNotIn("grants", listed)
        self.assertIn("registered", listed)

    def test_cookies(self):
        b = Browser(self.run_.port)
        url = b.to_host()
        self.assertEqual(len(b.set), 1)
        for part in ("de-login=", "HttpOnly", "SameSite=Lax", "Path=/", "Max-Age=600"):
            self.assertIn(part, b.set[0])
        out = b.back(url)
        self.assertNotIn("de-login", b.jar)
        b.post("/api/register/token", {"ticket": out["register"]["ticket"], "name": "", "email": "a@example.com"})
        u = urlsplit(b.to_host())
        b.request("GET", f"{u.path}?{u.query}", from_host=True)
        self.assertEqual([c.split("=")[0] for c in b.set], ["de", "de-login"])
        self.assertIn("SameSite=Strict", b.set[0])
        self.cfg.tls_cert = "x"  # as over HTTPS
        name, value = self.app.flow_cookie("start", {})
        self.assertIn("; Secure", value)

    def test_what_is_not_a_login(self):
        """The way back only counts in the browser that set out, once, in time, and unchanged."""
        self.browser()
        seen = []

        def refused(b, url, said):
            out = b.back(url)
            self.assertIn(said, out.get("error", ""), out)
            self.assertNotIn("de", b.jar)
            seen.append(out["error"])

        new = lambda: Browser(self.run_.port)
        refused(new(), new().to_host(), "not started in this browser")
        a, b = new(), new()
        url_a, url_b = a.to_host(), b.to_host()
        refused(a, url_b, "not started in this browser")
        refused(a, url_a, "not started in this browser")  # used up by the try before
        b.jar["de-login"] = b.jar["de-login"][:-1] + ("0" if b.jar["de-login"][-1] != "0" else "1")
        refused(b, url_b, "not started in this browser")
        b = new()
        url = b.to_host()
        with self.later(oauth.FLOW_TTL + 1):
            refused(b, url, "longer than ten minutes")
        # An answer meant for /login/done is no start, whoever made it.
        b = new()
        b.to_host()
        b.jar["de-login"] = self.app.flow_cookie("done", {"state": "x", "verifier": "y", "account": None, "again": False, "old": ""})[1].split(";")[0].partition("=")[2]
        refused(b, f"http://127.0.0.1:{self.run_.port}/login/callback?code=c&state=x", "not started in this browser")
        # The same code twice, and one that was made for another browser's proof.
        b = new()
        url, jar = b.to_host(), dict(b.jar)
        self.assertTrue(b.back(url).get("ok"))
        b = new()
        b.jar = jar
        refused(b, url, "no longer accepts this login")
        a, b = new(), new()
        code = parse_qs(urlsplit(a.to_host()).query)["code"][0]
        state = parse_qs(urlsplit(b.to_host()).query)["state"][0]
        refused(b, f"http://127.0.0.1:{self.run_.port}/login/callback?code={code}&state={state}", "no longer accepts this login")

    def test_what_the_host_says_instead(self):
        b = Browser(self.run_.port)

        def back(q):
            state = parse_qs(urlsplit(b.to_host()).query)["state"][0]
            return b.back(f"http://127.0.0.1:{self.run_.port}/login/callback?state={state}&{q}")

        self.assertEqual(back("error=access_denied&error_description=The+user+has+denied")["error"], "the login at GitHub was cancelled")
        self.assertEqual(back("error=server_error&error_description=Out+of+order%0D%0Amore")["error"], "GitHub did not log you in: Out of order")
        self.assertEqual(back("error=server_error")["error"], "GitHub did not log you in: no reason given")
        self.assertIn("did not log you in", back("")["error"])

    def test_a_long_reason_arrives(self):
        """The cookie that carries it holds 4 KB."""
        b = Browser(self.run_.port)
        with mock.patch.object(self.auth, "login_oauth", side_effect=AuthError("could not read the repository: " + "\u6587" * 9000, 502)):
            self.assertIn("could not read the repository", b.back(b.to_host())["error"])
        self.assertLess(len(self.app.flow_cookie("done", {"register": {"ticket": "t" * 32, "login": "\u6587" * 200, "name": "\u6587" * 200, "email": "e" * 200, "warnings": []}})[1]), 4000)
        self.assertEqual(b.post("/api/login/oauth", {"account": "x" * 5000})[0], 400)

    def test_a_window_for_publishing_says_so_without_its_cookie(self):
        b = self.browser()
        url = b.to_host(account=ANN, again=True)
        del b.jar["de-login"]
        out = b.back(url)
        self.assertTrue(out["again"] and "try again" in out["error"])
        self.assertFalse(b.back(b.to_host().replace("state=", "state=x"))["again"])

    def test_no_access_and_single_sign_on(self):
        self.host.user = (3, "out")
        self.cfg.upstream_url = self.auth.adapter.upstream = "https://github.com/acme/docs.git"
        self.auth.adapter.netloc = "github.com"
        out = Browser(self.run_.port).log_in()
        self.assertIn("single sign-on", out["error"])
        self.assertEqual(out["no_access"], {"login": "out", "link": "https://github.com/orgs/acme/sso"})
        self.assertEqual(self.grants(), set())
        self.until(lambda: self.host.revoked, "the host forgets a login nobody here uses")
        self.assertEqual(self.host.revoked[0][:2], ("DELETE", "/applications/the-client/token"))

    def test_a_login_that_leads_to_nothing_is_taken_back(self):
        b = self.browser()
        mine = self.auth.token_for(self.session(b))
        self.host.user = (4, "dan")
        self.assertIn("someone else's login", b.back(b.to_host(account=ANN, again=True))["error"])
        self.until(lambda: self.host.revoked)
        self.assertNotEqual(self.host.revoked[0][3], mine, "only the new one")
        self.assertEqual(b.get("/api/session")[0], 200)
        # One that was never registered, once its ten minutes are over.
        d = Browser(self.run_.port)
        ticket = d.back(d.to_host())["register"]["ticket"]
        self.assertEqual(len(self.host.revoked), 1)
        with self.later(700):
            self.auth.sweep()
        self.until(lambda: len(self.host.revoked) == 2)
        self.assertEqual(d.post("/api/register/token", {"ticket": ticket, "name": "Dan", "email": "dan@example.com"})[0], 410)

    def test_when_the_setup_is_wrong(self):
        with open(self.cfg.client_secret_file, "w") as f:
            f.write("an-old-one\n")
        with self.assertLogs("docs-editor", "ERROR") as logs:
            out = Browser(self.run_.port).log_in()
        self.assertIn("tell the administrator", out["error"])
        self.assertIn("login.client_secret_file", logs.output[0])
        self.assertNotIn("an-old-one", logs.output[0])
        secret_file(self.tmp.name)  # a new one counts at once
        self.browser()
        self.host.down = True
        self.assertIn("503", Browser(self.run_.port).log_in()["error"])
        os.unlink(self.cfg.client_secret_file)
        self.assertIn("cannot read", Browser(self.run_.port).log_in()["error"])

    def test_only_one_of_the_two(self):
        self.browser()
        self.cfg.login_methods = ["oauth"]
        st, _, body = self.run_.client().post("/api/login/token", {"token": "tok-ann-1"})
        self.assertEqual((st, body["error"]), (403, "this server takes no tokens: log in with GitHub"))
        self.auth.provider = None
        self.assertEqual(self.run_.client().post("/api/login/oauth", {})[0], 404)
        self.assertEqual(self.run_.client().get("/login/callback?code=a&state=b")[0], 404)

    def test_viewers(self):
        self.host.user = (2, "vic")
        b = self.browser()
        self.assertEqual(b.refresh_csrf()[1]["user"]["role"], "viewer")
        with self.later(self.host.LASTS + 60):  # its time over: renewed, and asked with the new one
            self.assertEqual(b.get("/api/session")[0], 200)
        self.host.roles[2] = None
        for t, (uid, login, _) in list(self.people.items()):
            self.people[t] = (uid, login, None if uid == 2 else "editor")
        with self.later(self.cfg.fetch_interval + 1 + self.host.LASTS + 60):
            self.assertEqual(b.get("/api/session")[0], 401)
        self.assertEqual(self.grants(), set())


class RenewalTest(OAuthTest):
    def test_in_time_and_once(self):
        b = self.browser()
        put(b, "a.md", b"# A\n")
        first = self.auth.live_token(ANN)[0]
        self.assertEqual(self.auth.live_token(ANN)[0], first)
        self.host.forms.clear()
        out = []
        with self.later(self.host.LASTS - 60):  # a minute before its end
            threads = [threading.Thread(target=lambda: out.append(b.get("/api/git/status")[0])) for _ in range(12)]
            [t.start() for t in threads]
            [t.join() for t in threads]
            second = self.auth.live_token(ANN)[0]
        self.assertEqual(out, [200] * 12)
        self.assertEqual([f["grant_type"] for f in self.host.forms], ["refresh_token"])
        self.assertNotEqual(second, first)
        self.assertEqual((first in self.people, second in self.people), (False, True))
        self.auth.drop_token(ANN)  # as after a restart: from the record
        self.assertEqual(self.auth.token_for(self.session(b)), second)

    def test_in_the_background(self):
        """No request, only the open page's sign of life or the git loop."""
        b = self.browser()
        put(b, "a.md", b"# A\n")
        with self.auth._lock:
            self.auth._live[ANN].until += 10000
        with self.later(self.host.LASTS + 600):
            token = self.auth.live_token(ANN)[0]
            self.assertIn(token, self.people)
            self.assertEqual(self.app.gitsvc.recheck(ANN, token), token)

    def test_renewed_while_the_host_is_asked(self):
        """The host drops the old token when it gives a new one: a check under way meets that, and it is no revocation."""
        b = self.browser()
        put(b, "a.md", b"# A\n")
        old = self.auth.live_token(ANN)[0]
        new = self.auth._access(ANN, self.session(b).id, oauth_key(self.session(b)), bad=old)
        self.assertNotIn(old, self.people)
        b.get("/api/git/status")
        self.assertEqual(self.app.gitsvc.recheck(ANN, old), new)
        self.assertEqual(b.get("/api/session")[0], 200)
        # Or the host ended it early, for a reason of its own: a new one is asked for.
        del self.people[new]
        third = self.app.gitsvc.recheck(ANN, new)
        self.assertIn(third, self.people)
        self.assertEqual(b.post("/api/git/fetch", {})[2]["status"]["token"], "ok")

    def test_the_host_ends_it(self):
        """Only the login it is about: another browser's, and one with a token, go on."""
        a, b = self.browser(), self.browser()
        c = Browser(self.run_.port)
        self.assertEqual(c.post("/api/login/token", {"token": "tok-ann-1"})[0], 200)
        put(a, "a.md", b"# A\n")
        self.host.refreshes.pop(oauth.Grant.from_text(self.app.grants.read(self.session(a).id, oauth_key(self.session(a)))).refresh)
        with self.later(self.host.LASTS + 60):
            self.until(lambda: a.get("/api/session")[0] == 401)
            for other in (b, c):
                self.assertEqual(other.get("/api/session")[0], 200)
            self.auth.token_for(self.session(b))  # renewed by now, not still on its way when the clock goes back
        self.assertEqual(self.grants(), {self.session(b).id})
        # The same with a page open, when the host says so in the background.
        b.get("/api/git/status")
        token = self.auth.live_token(ANN)[0]
        self.people.pop(token)
        self.host.refuse = "invalid_grant"
        self.assertIsNone(self.app.gitsvc.recheck(ANN, token))
        self.assertEqual(b.get("/api/session")[0], 401)
        self.assertEqual(c.get("/api/session")[0], 200)

    def test_a_token_the_host_refuses_leaves_the_others(self):
        a = self.browser()
        c = Browser(self.run_.port)
        c.post("/api/login/token", {"token": "tok-ann-1"})
        c.refresh_csrf()
        c.get("/api/git/status")
        del self.people["tok-ann-1"]
        self.assertIsNone(self.app.gitsvc.recheck(ANN, "tok-ann-1"))
        self.assertEqual((c.get("/api/session")[0], a.get("/api/session")[0]), (401, 200))
        self.assertFalse(self.app.tokens.stored(ANN))
        # And a new one takes the place of the old one's sessions only.
        c.post("/api/login/token", {"token": "tok-ann-2"})
        self.assertEqual(a.get("/api/session")[0], 200)

    def test_the_host_cannot_be_reached(self):
        b = self.browser()
        put(b, "a.md", b"# A\n")
        self.host.down = True
        self.host.forms.clear()
        with self.later(self.host.LASTS - 60):
            for _ in range(5):
                self.assertEqual(b.get("/api/git/status")[0], 200)
        self.assertEqual(len(self.host.forms), 1, "left alone for a while")
        with self.later(self.host.LASTS + 60):  # over, and no new one: work goes on here, nobody is logged out
            old = self.auth.live_token(ANN)[0]
            self.people.pop(old)
            self.assertIsNone(self.app.gitsvc.recheck(ANN, old))
            put(b, "b.md", b"# B\n")
            self.assertIn("could not reach the host", self.app.gitsvc.repo(ANN).fetch_error)
            self.host.down = False
        with self.later(self.host.LASTS + 200):
            self.assertEqual(b.get("/api/git/status")[0], 200)
            self.assertIn(self.auth.live_token(ANN)[0], self.people)

    def test_nobody_waits_for_a_host_that_hangs(self):
        """Not even once the token has ended: what somebody types is saved here."""
        b = self.browser()
        put(b, "a.md", b"# A\n")
        go = threading.Event()
        self.addCleanup(go.set)
        self.host.during = lambda: go.wait(20)
        self.host.forms.clear()
        with self.later(self.host.LASTS + 60):
            began = time.monotonic()
            for n in range(5):
                self.assertEqual(put(b, "a.md", b"# A %d\n" % n)[0], 200)
            self.assertLess(time.monotonic() - began, 3)
            go.set()
            self.until(lambda: self.auth.live_token(ANN)[0] in self.people)
            self.assertEqual(len(self.host.forms), 1)

    def test_the_end_of_one_login_is_not_the_account_s(self):
        """The pages hear of it, with a reason; the other browser's work with the host goes on."""
        a, b = self.browser(), self.browser()
        put(b, "b.md", b"# B\n")
        a.get("/api/git/status")  # its token is the one in memory
        sub = self.app.events.subscribe(ANN)
        self.people.pop(self.auth.live_token(ANN)[0])
        self.host.refreshes.pop(oauth.Grant.from_text(self.app.grants.read(self.session(a).id, oauth_key(self.session(a)))).refresh)
        self.assertIsNone(self.app.gitsvc.recheck(ANN, self.auth.live_token(ANN)[0]))
        self.assertEqual(a.get("/api/session")[0], 401)
        told = []
        self.until(lambda: told.append(sub.get(1)) or b"no longer accepts your login" in str(told).encode())
        self.assertEqual(b.get("/api/git/status")[2]["token"], "ok")
        self.app.events.unsubscribe(sub)

    def test_a_token_pasted_while_the_old_one_is_refused(self):
        self.browser()  # registered
        c = Browser(self.run_.port)
        c.post("/api/login/token", {"token": "tok-ann-2"})
        c.refresh_csrf()
        c.get("/api/git/status")
        self.assertEqual(self.app.gitsvc.recheck(ANN, "tok-ann-0"), "tok-ann-2")
        self.assertEqual(c.get("/api/session")[0], 200)

    def test_each_viewer_s_login_is_looked_at(self):
        self.host.user = (2, "vic")
        a, b = self.browser(), self.browser()
        self.people.pop(self.auth.token_for(self.session(b)))
        self.host.refuse = "invalid_grant"
        with self.later(self.cfg.fetch_interval + 1):
            self.assertEqual(a.get("/api/session")[0], 200)
            self.assertEqual(b.get("/api/session")[0], 401)
            self.assertEqual(a.get("/api/session")[0], 200)

    def test_a_wrong_secret_does_not_fill_the_log(self):
        sessions = [self.session(self.browser()) for _ in range(3)]
        with open(self.cfg.client_secret_file, "w") as f:
            f.write("an-old-one")
        with self.assertLogs("docs-editor", "ERROR") as logs, self.later(self.host.LASTS - 60):
            for s in sessions:
                self.auth.token_for(s)
        self.assertEqual(len(logs.output), 1)

    def test_logged_out_while_it_is_renewed(self):
        b = self.browser()
        s = self.session(b)
        self.host.during = lambda: self.auth._end(s.id)
        self.assertIsNone(self.auth._access(ANN, s.id, oauth_key(s), bad=self.auth.token_for(s)))
        self.assertEqual(self.grants(), set(), "nothing comes back")

    def test_without_an_end_or_a_refresh_token(self):
        """A GitHub App whose tokens don't expire; a host that gives no refresh token."""
        issue = self.host.issue
        self.host.issue = lambda user: {k: v for k, v in issue(user).items() if k not in ("expires_in", "refresh_token")}
        b = self.browser()
        with self.later(20 * 3600):
            self.assertEqual(b.get("/api/git/status")[0], 200)
        self.host.issue = lambda user: {k: v for k, v in issue(user).items() if k != "refresh_token"}
        b = self.browser()
        with self.later(self.host.LASTS - 60):
            self.assertEqual(b.get("/api/git/status")[0], 200)
        with self.later(self.host.LASTS + 1):
            self.assertEqual(b.get("/api/git/status")[0], 401)

    def test_write_access_taken_away_ends_all(self):
        a, b = self.browser(), self.browser()
        a.get("/api/git/status")
        for t in self.people:
            self.people[t] = (1, "ann", "viewer")
        self.assertIsNone(self.app.gitsvc.recheck(ANN, self.auth.live_token(ANN)[0]))
        self.assertEqual((a.get("/api/session")[0], b.get("/api/session")[0]), (401, 401))
        self.assertEqual(self.grants(), set())


class LogoutTest(OAuthTest):
    def test_the_host_is_told(self):
        a, b = self.browser(), self.browser()
        token = self.auth.token_for(self.session(a))
        st, _, body = a.post("/api/logout", {})
        self.assertEqual((body["token_deleted"], body["at_host"]), (False, True))
        self.until(lambda: self.host.revoked, "told")
        self.assertEqual(self.host.revoked[0], ("DELETE", "/applications/the-client/token", f"the-client:{SECRET}", token))
        self.assertEqual(self.grants(), {self.session(b).id})
        self.assertEqual(b.get("/api/session")[0], 200)
        c = self.browser()
        c.post("/api/logout", {"everywhere": True})
        self.until(lambda: len(self.host.revoked) == 2)
        self.assertEqual(self.host.revoked[1][1], "/applications/the-client/grant", "all of this person's")
        self.assertEqual((self.grants(), b.get("/api/session")[0]), (set(), 401))

    def test_after_the_token_has_ended(self):
        """Then the host needs a new one, to know which login to forget."""
        b = self.browser()
        with self.later(self.host.LASTS + 60):
            # Not what a request does beside it: only the logout.
            self.auth._tell_host(self.session(b), False)
            self.until(lambda: self.host.revoked)
        self.assertEqual(self.host.forms[-1]["grant_type"], "refresh_token")

    def test_a_host_that_does_not_answer_keeps_nobody(self):
        b = self.browser()

        def send(*a):
            raise HostError("gone")

        self.auth.provider.send = send
        self.assertEqual(b.post("/api/logout", {})[0], 200)
        self.assertEqual(self.grants(), set())

    def test_nothing_is_left_of_sessions_that_end_otherwise(self):
        a, b = self.browser(), self.browser()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.admin(self.cfg, mock.Mock(cmd="end-session", id=self.session(a).id[:12]))
        self.assertEqual(out.getvalue(), "session ended\n")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.admin(self.cfg, mock.Mock(cmd="sessions"))
        self.assertTrue(out.getvalue().rstrip().endswith("\tvia host"), out.getvalue())
        self.assertEqual(self.grants(), {self.session(b).id})
        self.browser()
        with contextlib.redirect_stdout(io.StringIO()):
            cli.admin(self.cfg, mock.Mock(cmd="end-sessions", account=ANN))
        self.assertEqual(self.grants(), set())
        self.browser()
        with self.later(self.cfg.session_max_days * 86400 + 1):
            self.auth.tidy()
        self.assertEqual(self.grants(), set())
        self.browser()
        self.auth.purge(ANN)
        self.assertEqual(self.grants(), set())

    def test_logged_in_again_in_the_same_browser(self):
        b = self.browser()
        first = self.session(b).id
        b.log_in()
        self.assertNotEqual(self.session(b).id, first)
        self.assertEqual(self.grants(), {self.session(b).id}, "the session from before is over, though its cookie wasn't sent along")

    def test_from_a_token_to_a_login_at_the_host(self):
        """In the same browser: then nobody uses the pasted token any more, and it goes."""
        self.browser()
        b = Browser(self.run_.port)
        b.post("/api/login/token", {"token": "tok-ann-1"})
        b.refresh_csrf()
        self.assertTrue(self.app.tokens.stored(ANN))
        b.log_in()
        self.assertFalse(self.app.tokens.stored(ANN))
        self.assertEqual(b.get("/api/session")[0], 200)

    def test_records_are_a_session_s_own(self):
        a, b = self.browser(), self.browser()
        x, y = self.session(a), self.session(b)
        folder = self.app.grants.dir
        with open(f"{folder}/{x.id}.json", "rb") as f:
            data = f.read()
        util.atomic_write(f"{folder}/{y.id}.json", data)
        self.assertIsNone(self.auth.token_for(y))
        self.assertEqual(b.get("/api/session")[0], 401)
        # What kind of login a session is can't be changed on the disk.
        path = f"{self.app.sessions.dir}/{x.id}.json"
        rec = util.read_json(path)
        del rec["grant"]
        util.write_json(path, rec)
        self.assertEqual(a.get("/api/session")[0], 401)


class AgainTest(OAuthTest):
    """An old login has to be renewed before publishing."""

    def test_the_same_person_only(self):
        from app.tests.test_token_care import LoginBeforePublishingTest

        b = self.browser()
        put(b, "a.md", b"# A\n")
        LoginBeforePublishingTest.aged(self, b, 100)
        st, _, body = b.post("/api/git/publish", {})
        self.assertEqual((st, body["login"]), (403, "oauth"))
        self.host.user = (4, "dan")
        out = b.back(b.to_host(account=ANN, again=True))
        self.assertIn("someone else's login", out["error"])
        self.assertEqual(out["other"], "dan", "for the page to say who it was")
        self.assertTrue(out["again"])
        self.assertEqual(b.post("/api/git/publish", {})[0], 403)
        self.host.user = (1, "ann")
        self.assertEqual(b.log_in(account=ANN, again=True), {"ok": True, "again": True})
        st, _, body = b.post("/api/git/publish", {})
        self.assertNotIn("login", body, "no login is asked for any more")
        self.assertNotEqual(st, 403)


class PublishTest(OAuthTest):
    def test_all_the_way(self):
        gh = FakeGitHub(self.people, self.cfg.upstream_url)
        self.auth.adapter.get, self.auth.adapter.send = gh.get, gh.send
        b = self.browser()
        put(b, "a.md", b"# A\n")
        self.assertEqual(b.post("/api/git/commit", {})[0], 200)
        # The host ends the token just as the pull request is to be merged: nothing is lost, and the
        # next try goes on with a new one.
        send = gh.send

        def ended(method, url, headers, data):
            if method == "PUT" and not self.host.forms[-1].get("refresh_token"):
                self.people.pop(headers["Authorization"].split()[1])
            return send(method, url, headers, data)

        self.auth.adapter.send = lambda *a: (401, {}, b"")  # an app without the right: not something to log in again for
        st, _, body = b.post("/api/git/publish", {"title": "Add A", "description": ""})
        self.assertEqual(st, 502)
        self.assertIn("a permission is missing", body["error"])
        self.auth.adapter.send = ended
        st, _, body = b.post("/api/git/publish", {"title": "Add A", "description": ""})
        self.assertEqual((st, body["error"]), (503, "your login was just renewed: try again"))
        st, _, body = b.post("/api/git/publish", {"title": "Add A", "description": ""})
        self.assertEqual(st, 200, body)
        self.assertEqual([p["merged"] for p in gh.prs.values()], [True])
        self.assertIn("a.md", git("--git-dir", self.cfg.upstream_url, "ls-tree", "--name-only", "main"))


class GitItselfTest(unittest.TestCase):
    def test_git_sends_a_token_as_long_as_microsoft_s(self):
        """Over HTTPS, as the password: what Git Credential Manager does with one from Entra ID."""
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                seen.append(self.headers.get("Authorization"))
                self.send_response(200 if seen[-1] else 401)
                body = b""
                if seen[-1]:
                    line = b"1" * 40 + b" refs/heads/main\0agent=x\n"
                    body = b"001e# service=git-upload-pack\n0000%04x" % (len(line) + 4) + line + b"0000"
                self.send_header("WWW-Authenticate", "Basic realm=x") if not seen[-1] else None
                self.send_header("Content-Type", "application/x-git-upload-pack-advertisement")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with tempdir() as tmp:
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                            "-keyout", f"{tmp}/k.pem", "-out", f"{tmp}/c.pem"], check=True, capture_output=True)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(f"{tmp}/c.pem", f"{tmp}/k.pem")
            srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)
            g = Git(tmp + "/data")
            util.atomic_write(g.global_config, f"[http]\n\tsslCAInfo = {tmp}/c.pem\n\tproxy =\n".encode())
            token, host = "eyJ" + "x" * 4000 + ".sig", f"localhost:{srv.server_address[1]}"
            out = g.run(["ls-remote", f"https://{host}/acme/docs"], token=token, username="pat", host=host)
            self.assertIn("refs/heads/main", str(out.stdout))
            self.assertEqual(base64.b64decode(seen[-1].split()[1]).decode(), f"pat:{token}")


class AzureTest(OAuthTest):
    KIND = "azure"
    ANN = "azure-00000000-0000-0000-0000-000000000001"

    def setUp(self):
        super().setUp()
        self.auth.adapter.upstream = self.cfg.upstream_url = "https://dev.azure.com/contoso/Docs/_git/docs"
        self.app.mirror.refresh = lambda *a, **kw: False  # git goes to the folder; the address above is for the API
        self.addCleanup(mock.patch.stopall)

    def test_login_with_entra(self):
        self.host.user = (2, "vic")
        b = self.browser()
        me = b.refresh_csrf()[1]["user"]
        self.assertEqual((me["account"], me["role"], me["email"]), ("azure-00000000-0000-0000-0000-000000000002", "viewer", "vic@contoso.example"))
        path, q = self.host.seen[0]
        self.assertEqual(path, "/contoso.example/oauth2/v2.0/authorize")
        self.assertNotIn("prompt", q)
        token = self.auth.token_for(self.session(b))
        self.assertGreater(len(token), 2000)
        self.assertLess(len(b.jar["de"]), 600)
        b.to_host(again=True)
        self.assertNotIn("prompt", self.host.seen[1][1], "a session that is over: Microsoft knows who is there")
        b.to_host(again=True, ask="login")
        self.assertEqual(self.host.seen[2][1]["prompt"], "login", "for publishing, Microsoft asks even somebody signed in")
        with self.later(self.host.LASTS + 400):
            self.assertEqual(b.get("/api/session")[0], 200)
            self.assertNotEqual(self.auth.token_for(self.session(b)), token)

    def test_what_microsoft_says(self):
        b = Browser(self.run_.port)
        state = parse_qs(urlsplit(b.to_host()).query)["state"][0]
        out = b.back(f"http://127.0.0.1:{self.run_.port}/login/callback?state={state}&error=access_denied&error_description=AADSTS65004%3A+User+declined+to+consent%0D%0ATrace")
        self.assertEqual(out["error"], "Microsoft did not log you in: AADSTS65004: User declined to consent")
        with open(self.cfg.client_secret_file, "w") as f:
            f.write("expired")
        with self.assertLogs("docs-editor", "ERROR") as logs:
            self.assertIn("tell the administrator", b.log_in()["error"])
        self.assertIn("AADSTS7000222", logs.output[0])

    def test_an_app_without_the_permission(self):
        get = self.auth.adapter.get
        self.auth.adapter.get = lambda url, h: (401, {}, b"") if "/_apis/permissions/" in url else get(url, h)
        self.assertIn("Code (read and write)", Browser(self.run_.port).log_in()["error"])
        self.auth.adapter.get = lambda url, h: (401, {}, b"")
        self.assertIn("the app's permissions", Browser(self.run_.port).log_in()["error"])
        self.host.user = (3, "out")
        self.auth.adapter.get = get
        self.assertIn("the account you use there", Browser(self.run_.port).log_in()["error"])

    def test_tokens_too_long_to_keep(self):
        issue = self.host.issue
        self.host.issue = lambda user: {**issue(user), "refresh_token": "r" * MAX_TOKEN}
        self.assertIn("too long to be kept", Browser(self.run_.port).log_in()["error"])


class GitLabTest(OAuthTest):
    KIND = "gitlab"

    def test_login_renewal_and_logout(self):
        b = self.browser()
        self.assertEqual(b.refresh_csrf()[1]["user"]["account"], f"{self.KIND}-1")
        put(b, "a.md", b"# A\n")
        with self.later(self.host.LASTS + 60):
            self.assertEqual(b.get("/api/git/status")[0], 200)
        f = self.host.forms[-1]
        self.assertEqual((f["grant_type"], f["redirect_uri"]), ("refresh_token", f"http://127.0.0.1:{self.run_.port}/login/callback"))
        self.assertEqual(b.post("/api/logout", {})[0], 200)
        self.assertEqual(self.grants(), set())


class GiteaTest(GitLabTest):
    KIND = "gitea"


class SettingsTest(unittest.TestCase):
    BASE = '[server]\npublic_hosts = ["docs.test"]\nproxy = true\ntrusted_proxies = ["127.0.0.1"]\n[upstream]\nkind = "{}"\n{}\n[login]\n{}'
    URLS = {"github": "https://github.com/a/b.git", "azure": "https://dev.azure.com/c/p/_git/r", "gitlab": "https://gitlab.com/a/b.git", "gitea": "https://git.test/a/b.git"}
    APP = 'client_id = "abc"\nclient_secret_file = "client-secret"\n'

    def setUp(self):
        self.tmp = tempdir()
        secret_file(self.tmp.name)
        self.path = os.path.join(self.tmp.name, "c.toml")

    def tearDown(self):
        self.tmp.cleanup()

    def conf(self, kind, login, url=None):
        url = url or self.URLS.get(kind)
        with open(self.path, "w") as f:
            f.write(self.BASE.format(kind, f'url = "{url}"' if url else "", login))
        return self.path

    def test_mistakes(self):
        tenant = 'tenant = "contoso.example"\n'
        for kind, login, said in (("github", 'methods = ["oauth"]', "set login.client_id"), ("github", 'client_id = "abc"', "set login.client_secret_file"),
                                  ("github", 'methods = ["sso"]', 'must be \\["oauth", "token"\\]'), ("github", "methods = []", "must be"), ("github", 'methods = [["oauth"]]', "must be"), ("github", 'methods = ["token", "token"]', "must be"), ("github", self.APP + tenant, "for azure only"),
                                  ("github", 'methods = ["token"]\n' + self.APP, 'put "oauth" into'), ("github", self.APP + 'client_secret_expires = "soon"', "must be a day"),
                                  ("azure", self.APP, "set login.tenant"), ("azure", self.APP + 'tenant = "common"', "your own tenant"), ("azure", self.APP + 'tenant = "a/b"', "your own tenant"),
                                  ("hosted", 'methods = ["token"]', "for a repository on a git host"), ("github", self.APP + 'client = "x"', "unknown setting login.client")):
            with self.assertRaisesRegex(ConfigError, said):
                load(self.conf(kind, login))
        with self.assertRaisesRegex(ConfigError, "Azure DevOps Server"):
            load(self.conf("azure", self.APP + tenant, "https://tfs.corp.test/c/p/_git/r"))

    def test_what_they_mean(self):
        cfg = load(self.conf("github", ""))
        self.assertEqual(cfg.login_methods, ["token"], "as before")
        self.assertIsNone(oauth.provider_for(cfg))
        under = self.conf("gitlab", self.APP, 'https://example.com/gitlab/acme/docs.git"\napi = "https://example.com/gitlab/api/v4')
        self.assertTrue(oauth.provider_for(load(under)).authorize_url("r", "s", "v").startswith("https://example.com/gitlab/oauth/authorize?"))
        for kind, where in (("github", "https://github.com/login/oauth/authorize?"), ("azure", "https://login.microsoftonline.com/contoso.example/oauth2/v2.0/authorize?"),
                            ("gitlab", "https://gitlab.com/oauth/authorize?"), ("gitea", "https://git.test/login/oauth/authorize?")):
            cfg = load(self.conf(kind, self.APP + ('tenant = "contoso.example"' if kind == "azure" else "")))
            self.assertEqual(cfg.login_methods, ["oauth", "token"])
            p = oauth.provider_for(cfg)
            self.assertTrue(p.authorize_url("https://docs.test/login/callback", "s", "v", False).startswith(where))
            self.assertIn(f"people log in with {p.label} or a token; the registration there needs the redirect address https://docs.test/login/callback", "\n".join(cli.describe(cfg)))
        # A port of the server's own, which a container or a firewall may pass 443 on to.
        cfg.proxy, cfg.tls_cert, cfg.tls_key, cfg.port = False, "c", "k", 8443
        said = "\n".join(cli.describe(cfg))
        self.assertIn("https://docs.test:8443/login/callback (without :8443 if", said)
        cfg = load(self.conf("gitlab", self.APP + 'scope = "read_api"\nmethods = ["oauth"]'))
        self.assertIn("scope=read_api", oauth.provider_for(cfg).authorize_url("r", "s", "v", False))

    def test_the_secret_s_end(self):
        cfg = load(self.conf("github", self.APP + 'client_secret_expires = "2030-06-30"'))
        end = util.day("2030-06-30")
        for at, said in ((end - 40 * 86400, ""), (end - 10 * 86400, "ends on 2030-06-30"), (end + 1, "ended on 2030-06-30")):
            with mock.patch("app.server.util.now", return_value=at):
                self.assertIn(said, oauth.secret_ends(cfg))
                self.assertEqual(bool(said), bool(oauth.secret_ends(cfg)))
                self.assertEqual(said in "\n".join(check.problems(cfg)), True)
        os.unlink(self.tmp.name + "/client-secret")
        self.assertIn("login.client_secret_file", "\n".join(check.problems(cfg)))

    def test_check_config_reads_the_secret(self):
        self.conf("github", self.APP)
        for text, code, said in (("ok-secret\n", 0, "no mistakes"), ("", 2, "must hold the client secret"), ("two words", 2, "on one line"), (None, 2, "cannot read")):
            os.unlink(self.tmp.name + "/client-secret") if text is None else util.atomic_write(self.tmp.name + "/client-secret", text.encode())
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out), mock.patch("app.server.cli.setup_logging"):
                self.assertEqual(cli.main(["check-config", "-c", self.path]), code)
            self.assertIn(said, out.getvalue())


del OAuthTest  # a base, with no tests of its own

if __name__ == "__main__":
    unittest.main()
