"""End-to-end tests against a running server: request rules, login flows, and isolation between
users. Uses real git repos on disk; host APIs are faked."""

import json
import os
import socket
import subprocess
import tempfile
import unittest
from unittest import mock

from app.server.app import RateLimit
from app.server.users import USERS_PATH, UsersUnreadable, parse_users, remove_user
from app.tests.support import Running, bare_repo_with_users, git_show, make_config, tempdir

SECRET = "correct horse battery staple"


class HostedServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir()
        self.cfg = make_config(self.tmp.name)
        self.run_ = Running(self.cfg).__enter__()
        self.app = self.run_.app

    def tearDown(self):
        self.run_.__exit__()
        self.tmp.cleanup()

    def register(self, login="ann", method="key", secret=None):
        c = self.run_.client()
        code = self.app.accounts.create_invite()
        st, _, body = c.post("/api/register", {"invite": code, "login": login, "name": login.title(), "email": f"{login}@example.com", "method": method, "secret": secret})
        self.assertEqual(st, 200, body)
        c.refresh_csrf()
        return c, body

    # ---- request rules -------------------------------------------------------------------

    def test_security_headers(self):
        st, h, body = self.run_.client().get("/", raw=True)
        self.assertEqual(st, 200)
        self.assertIn("frame-ancestors 'none'", h["content-security-policy"])
        self.assertIn("connect-src 'self'", h["content-security-policy"])
        self.assertEqual(h["x-content-type-options"], "nosniff")
        self.assertEqual(h["cache-control"], "no-store")
        self.assertEqual(h["referrer-policy"], "no-referrer")
        self.assertIn(b'src="/static/app.js"', body)

    def test_a_browser_keeps_static_files(self):
        c = self.run_.client()
        st, h, body = c.get("/static/app.js", raw=True)
        tag = h["etag"]
        for known in (tag, "W/" + tag, f'"other", {tag}'):
            st, h, got = c.request("GET", "/static/app.js", headers={"If-None-Match": known}, raw=True)
            self.assertEqual((st, got, h["etag"], h.get("content-length")), (304, b"", tag, None))
            self.assertIn("content-security-policy", h)
        self.assertEqual(c.request("GET", "/static/app.js", headers={"If-None-Match": '"other"'}, raw=True)[::2], (200, body))
        # Another version of the file is another tag, and the page itself is never kept.
        with tempfile.TemporaryDirectory() as d, mock.patch("app.server.app.WEB_DIR", os.path.realpath(d)):
            for text in (b"one", b"two"):
                with open(os.path.join(d, "app.js"), "wb") as f:
                    f.write(text)
                self.assertEqual(c.request("GET", "/static/app.js", headers={"If-None-Match": tag}, raw=True)[::2], (200, text))
        self.assertNotIn("etag", c.get("/", raw=True)[1])

    def test_static_files_and_traversal(self):
        c = self.run_.client()
        st, h, _ = c.get("/static/app.js", raw=True)
        self.assertEqual((st, h["content-type"]), (200, "text/javascript; charset=utf-8"))
        for p in ("/static/../server/app.py", "/static/%2e%2e/server/app.py", "/static/..%2fserver/app.py", "/static/.hidden", "/static/index.html/", "/static//etc/passwd", "/static/app.py"):
            self.assertEqual(c.get(p, raw=True)[0], 404, p)

    def test_people_get_a_page_programs_get_json(self):
        c, html = self.run_.client(), {"Accept": "text/html,application/xhtml+xml"}
        for path, headers, status, said in (("/nowhere", html, 404, b"There is no page here"), ("/", {**html, "Host": "<b>evil</b>"}, 421, b"another name"),
                                            ("/launch", html, 404, b"There is no page here")):
            st, hdrs, body = c.get(path, headers=headers, raw=True)
            self.assertEqual((st, hdrs["content-type"]), (status, "text/html; charset=utf-8"))
            self.assertIn(said, body)
            self.assertNotIn(b"evil", body)
            self.assertIn("default-src 'self'", hdrs["content-security-policy"])
        for path, headers in (("/nowhere", {}), ("/api/nowhere", html), ("/static/nowhere.js", html), ("/logo", {})):
            self.assertIn("application/json", c.get(path, headers=headers, raw=True)[1]["content-type"], path)

    def test_unknown_host_is_refused(self):
        st, _, _ = self.run_.client().get("/api/config", headers={"Host": "evil.example"})
        self.assertEqual(st, 421)

    def test_state_changes_need_our_origin(self):
        c = self.run_.client()
        code = self.app.accounts.create_invite()
        body = {"invite": code, "login": "ann", "email": "a@example.com", "method": "key"}
        self.assertEqual(c.post("/api/register", body, headers={"Origin": None})[0], 403)
        self.assertEqual(c.post("/api/register", body, headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(c.post("/api/register", body, headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(c.post("/api/register", body, headers={"X-Docs-Editor": None})[0], 403)
        self.assertEqual(c.post("/api/register", body, headers={"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(c.post("/api/register", body)[0], 200, "the invite stays usable after refused attempts")

    def test_body_limit(self):
        port = self.run_.port
        with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
            s.sendall((f"POST /api/login/key HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: http://127.0.0.1:{port}\r\n"
                       f"X-Docs-Editor: 1\r\nContent-Type: application/json\r\nContent-Length: {self.cfg.max_body + 1}\r\n\r\n").encode())
            self.assertTrue(s.recv(100).startswith(b"HTTP/1.1 413"))
        with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
            s.sendall((f"POST /api/login/key HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: http://127.0.0.1:{port}\r\n"
                       "X-Docs-Editor: 1\r\nTransfer-Encoding: chunked\r\n\r\n").encode())
            self.assertTrue(s.recv(100).startswith(b"HTTP/1.1 411"))

    def test_refused_body_is_never_read_as_a_request(self):
        # A POST refused before its body is read (wrong Host) must close the connection, or the
        # body would be parsed as a second, smuggled request.
        port = self.run_.port
        smuggled = f"GET /api/config HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n"
        with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
            s.sendall((f"POST /api/logout HTTP/1.1\r\nHost: evil.example\r\nContent-Length: {len(smuggled)}\r\n\r\n" + smuggled).encode())
            data = b""
            while chunk := s.recv(4096):
                data += chunk
        self.assertEqual(data.count(b"HTTP/1.1 "), 1, data)
        self.assertTrue(data.startswith(b"HTTP/1.1 421"))

    def test_malformed_users_file_records_are_skipped(self):
        users = parse_users(json.dumps({"users": [
            {"host": "server", "id": "a1", "login": "ok", "registered": "soon"},
            {"host": "server", "id": "../x", "login": "bad"},
            {"host": "nope", "id": "b2", "login": "bad"},
            {"host": "server", "id": "a1", "login": "dup"},
            "junk"]}).encode())
        self.assertEqual([(u.login, u.registered) for u in users.users], [("ok", 0)])
        self.assertEqual(len(users.odd), 3, "set apart, not dropped")
        for bad in (b"not json", b"", b"[]", b"{}", b"[" * 100000, b'{"users": {}}'):
            self.assertRaises(UsersUnreadable, parse_users, bad)

    def test_rate_limit(self):
        c = self.run_.client()
        codes = [c.post("/api/login/key", {"key": "x" * 43})[0] for _ in range(11)]
        self.assertEqual(codes[:10], [401] * 10)
        self.assertEqual(codes[10], 429)

    def test_a_higher_limit_is_for_right_logins_only(self):
        """An office behind one address: more people may log in, but nobody gets more guesses."""
        self.app.login_limit = RateLimit(40, 60)
        _, body = self.register("ann")
        right, wrong = {"key": body["access_key"]}, {"key": "x" * 43}
        codes = [self.run_.client().post("/api/login/key", right)[0] for _ in range(12)]
        self.assertEqual(codes, [200] * 12, "right ones don't count as wrong")
        with self.assertLogs("docs-editor.audit", "WARNING") as log:
            codes = [self.run_.client().post("/api/login/key", wrong)[0] for _ in range(12)]
        self.assertEqual(codes, [401] * 10 + [429] * 2)
        self.assertIn("too many wrong logins", log.output[-1])
        self.assertEqual(self.run_.client().post("/api/login/key", right)[0], 429, "from that address, nobody can try for now")

    # ---- registration and login (no tokens) ----------------------------------------------

    def test_register_needs_an_invite(self):
        st, _, body = self.run_.client().post("/api/register", {"login": "ann", "email": "a@example.com", "method": "key"})
        self.assertEqual(st, 403, body)

    def test_register_with_key_then_log_in(self):
        _, body = self.register("ann")
        key = body["access_key"]
        self.assertEqual(body["user"]["role"], "editor")
        users = parse_users(git_show(self.cfg.hosted_repo, USERS_PATH)).users
        self.assertEqual([u.login for u in users], ["ann"])
        raw = git_show(self.cfg.hosted_repo, USERS_PATH)
        self.assertNotIn(key.encode(), raw)
        self.assertNotIn(b"secret", raw.lower().replace(b"note", b""))
        c2 = self.run_.client()
        st, _, body = c2.post("/api/login/key", {"key": key})
        self.assertEqual((st, body["user"]["login"]), (200, "ann"))
        self.assertEqual(c2.post("/api/login/key", {"key": key[:-2] + "zz"})[0], 401)

    def test_register_with_own_secret_then_log_in(self):
        _, body = self.register("bo", method="secret", secret=SECRET)
        self.assertNotIn("access_key", body)
        c = self.run_.client()
        self.assertEqual(c.post("/api/login/secret", {"login": "bo", "secret": SECRET})[0], 200)
        self.assertEqual(c.post("/api/login/secret", {"login": "bo", "secret": SECRET + "!"})[0], 401)
        self.assertEqual(c.post("/api/login/secret", {"login": "nobody", "secret": SECRET})[0], 401)

    def test_short_secret_and_taken_name(self):
        c = self.run_.client()
        st, _, _ = c.post("/api/register", {"invite": self.app.accounts.create_invite(), "login": "cy", "email": "c@example.com", "method": "secret", "secret": "short"})
        self.assertEqual(st, 400)
        self.register("cy")
        st, _, _ = c.post("/api/register", {"invite": self.app.accounts.create_invite(), "login": "CY", "email": "c@example.com", "method": "key"})
        self.assertEqual(st, 409)

    def test_one_name_registered_twice_at_once(self):
        # Both pass the first check before either is committed (simulated): the second still loses.
        from unittest import mock

        with mock.patch.object(type(self.app.mirror), "find_login", return_value=None):
            self.register("dee")
            st, _, body = self.run_.client().post("/api/register", {"invite": self.app.accounts.create_invite(), "login": "DEE",
                                                                    "email": "d@example.com", "method": "key"})
        self.assertEqual(st, 409, body)
        self.assertEqual([u.login for u in parse_users(git_show(self.cfg.hosted_repo, USERS_PATH)).users], ["dee"])

    def test_nobody_registers_as_somebody_else(self):
        """The name and the address are all that says whose work a page is, in git."""
        def add(login, name, email):
            return self.run_.client().post("/api/register", {"invite": code, "login": login, "name": name, "email": email, "method": "key"})[::2]

        self.register("ann")
        code = self.app.accounts.create_invite()
        for name, email, words in (("Bob", "ANN@example.com", "email address"), (" ANN ", "b@example.com", "this name"), ("\uff21nn", "b@example.com", "this name")):
            st, body = add("bob", name, email)
            self.assertEqual(st, 409, name)
            self.assertIn(words, body["error"])
        self.assertEqual(add("bob", "Bob", "b@example.com")[0], 200, "the invite is still good")
        self.assertEqual([u.name for u in parse_users(git_show(self.cfg.hosted_repo, USERS_PATH)).users], ["Ann", "Bob"])

    def test_an_event_stream_that_never_starts_holds_nothing(self):
        c, body = self.register("ann")
        account = body["user"]["account"]
        s = socket.create_connection(("127.0.0.1", self.run_.port), timeout=10)
        s.sendall(f"HEAD /api/events HTTP/1.1\r\nHost: 127.0.0.1:{self.run_.port}\r\nCookie: {c.cookie}\r\n\r\n".encode())
        head = b""
        while b"\r\n\r\n" not in head:
            head += s.recv(4096)
        s.close()
        self.assertIn(b" 200 ", head.split(b"\r\n", 1)[0])
        self.assertFalse(self.app.events.listening(account), "a HEAD request leaves no subscription behind")

    def test_logout_needs_csrf(self):
        c, _ = self.register("ann")
        csrf, c.csrf = c.csrf, None
        self.assertEqual(c.post("/api/logout")[0], 403)
        c.csrf = csrf
        self.assertEqual(c.post("/api/logout")[0], 200)
        self.assertIsNone(c.cookie)
        self.assertEqual(c.get("/api/session")[0], 401)

    # ---- isolation -----------------------------------------------------------------------

    def test_users_see_only_their_own_session(self):
        a, _ = self.register("ann")
        b, _ = self.register("bo")
        self.assertEqual(a.get("/api/session")[2]["user"]["login"], "ann")
        self.assertEqual(b.get("/api/session")[2]["user"]["login"], "bo")
        self.assertNotEqual(a.csrf, b.csrf)
        # B's CSRF token does not work with A's session.
        mixed = self.run_.client()
        mixed.cookie, mixed.csrf = a.cookie, b.csrf
        self.assertEqual(mixed.post("/api/logout")[0], 403)
        # A changed cookie is no session at all.
        name, value = a.cookie.split("=", 1)
        bad = self.run_.client()
        bad.cookie = f"{name}={value[:-3]}{'AAA' if value[-3:] != 'AAA' else 'BBB'}"
        self.assertEqual(bad.get("/api/session")[0], 401)

    def test_removing_the_record_removes_the_user(self):
        a, body = self.register("ann")
        key = body["access_key"]
        b, _ = self.register("bo")
        ann = next(u for u in self.app.mirror.users() if u.login == "ann")
        os.makedirs(os.path.join(self.cfg.data_dir, "users", ann.account))
        # Someone removes ann's record (as if edited on the host).
        self.app.mirror.change_users(remove_user("server", ann.id), "remove ann", ("t", "t@t"))
        self.app.auth.reconcile()
        self.assertEqual(a.get("/api/session")[0], 401)
        self.assertEqual(b.get("/api/session")[0], 200)
        self.assertEqual(self.run_.client().post("/api/login/key", {"key": key})[0], 401)
        self.assertFalse(os.path.exists(os.path.join(self.cfg.data_dir, "users", ann.account)))

    def test_users_file_api_is_not_reachable(self):
        c, _ = self.register("ann")
        for p in ("/api/files/.docs-editor/users.json", "/.docs-editor/users.json", "/docs/../.docs-editor/users.json"):
            st, _, body = c.get(p, raw=True)
            self.assertNotIn(b"users", body if st != 200 else b"", p)

    def test_secrets_are_private_files(self):
        self.register("ann")
        for dirpath, dirs, files in os.walk(os.path.join(self.cfg.data_dir, "secrets")):
            self.assertEqual(os.stat(dirpath).st_mode & 0o077, 0, dirpath)
            for f in files:
                self.assertEqual(os.stat(os.path.join(dirpath, f)).st_mode & 0o077, 0, f)


def fake_github(people):
    """people: token -> (id, login, role). A fake GitHub API answering by the token sent."""

    def get(url, headers):
        token = headers.get("Authorization", "").removeprefix("Bearer ")
        if token not in people:
            return 401, {}, b""
        uid, login, role = people[token]
        if url.endswith("/user"):
            return 200, {"GitHub-Authentication-Token-Expiration": "2099-01-01 00:00:00 UTC"}, json.dumps({"id": uid, "login": login, "name": login.title()}).encode()
        if "/repos/" in url:
            if role is None:
                return 404, {}, b""
            return 200, {}, json.dumps({"permissions": {"push": role == "editor", "pull": True}}).encode()
        return 404, {}, b""

    return get


class TokenServerTest(unittest.TestCase):
    PEOPLE = {
        "tok-ann-1": (1, "ann", "editor"),
        "tok-ann-2": (1, "ann", "editor"),
        "tok-vic-1": (2, "vic", "viewer"),
        "tok-bo-1": (4, "bo", "editor"),
        "tok-out-1": (3, "out", None),
    }

    def setUp(self):
        self.tmp = tempdir()
        self.bare = bare_repo_with_users(self.tmp.name)
        self.cfg = make_config(self.tmp.name, kind="github", upstream_url=self.bare, api_url="https://api.github.test")
        self.run_ = Running(self.cfg, fake_github(self.PEOPLE), mirror_host="github.test").__enter__()
        self.app = self.run_.app

    def tearDown(self):
        self.run_.__exit__()
        self.tmp.cleanup()

    def login(self, token):
        c = self.run_.client()
        st, _, body = c.post("/api/login/token", {"token": token})
        return c, st, body

    def register_ann(self, token="tok-ann-1"):
        c, st, body = self.login(token)
        self.assertEqual(st, 200, body)
        self.assertTrue(body.get("register"))
        st, _, body = c.post("/api/register/token", {"ticket": body["ticket"], "name": "Ann", "email": "ann@example.com"})
        self.assertEqual(st, 200, body)
        c.refresh_csrf()
        return c

    def test_viewer_gets_no_record(self):
        c, st, body = self.login("tok-vic-1")
        self.assertEqual((st, body["user"]["role"]), (200, "viewer"))
        self.assertEqual(self.app.mirror.users(), [])

    def test_no_access_and_bad_token(self):
        self.assertEqual(self.login("tok-out-1")[1], 403)
        self.assertEqual(self.login("tok-nobody")[1], 401)

    def test_editor_registers_with_own_commit(self):
        c = self.register_ann()
        users = parse_users(git_show(self.bare, USERS_PATH)).users
        self.assertEqual([(u.host, u.id, u.login, u.email) for u in users], [("github", "1", "ann", "ann@example.com")])
        log = subprocess.run(["git", "--git-dir", self.bare, "log", "-1", "--format=%an%x09%ae", "main"], capture_output=True, text=True).stdout.strip()
        self.assertEqual(log, "Ann\tann@example.com")
        self.assertEqual(c.get("/api/session")[2]["user"]["role"], "editor")

    def test_token_never_written_anywhere(self):
        self.register_ann()
        for root in (self.cfg.data_dir, self.bare):
            for dirpath, _, files in os.walk(root):
                for f in files:
                    with open(os.path.join(dirpath, f), "rb") as fh:
                        self.assertNotIn(b"tok-ann-1", fh.read(), os.path.join(dirpath, f))

    def test_token_is_rebuilt_from_cookie_and_server_share(self):
        c = self.register_ann()
        session = self.app.sessions.lookup(c.cookie.split("=", 1)[1])
        self.assertEqual(self.app.auth.token_for(session), "tok-ann-1")

    def test_same_token_keeps_sessions_new_token_ends_them(self):
        first = self.register_ann()
        second, st, body = self.login("tok-ann-1")
        self.assertEqual((st, body.get("register")), (200, None), "a registered editor logs straight in")
        self.assertEqual(first.get("/api/session")[0], 200)
        third, st, _ = self.login("tok-ann-2")
        self.assertEqual(st, 200)
        self.assertEqual(first.get("/api/session")[0], 401)
        self.assertEqual(second.get("/api/session")[0], 401)
        self.assertEqual(third.get("/api/session")[0], 200)
        self.assertEqual(self.app.tokens.accounts(), ["github-1"], "one token record per account")

    def test_registration_ticket_is_single_use(self):
        c, _, body = self.login("tok-ann-1")
        ticket = body["ticket"]
        self.assertEqual(c.post("/api/register/token", {"ticket": ticket, "name": "Ann", "email": "ann@example.com"})[0], 200)
        self.assertEqual(self.run_.client().post("/api/register/token", {"ticket": ticket, "name": "X", "email": "x@example.com"})[0], 410)

    def test_nobody_registers_as_somebody_else(self):
        self.register_ann()
        c, _, body = self.login("tok-bo-1")
        form = {"ticket": body["ticket"], "name": "Bo", "email": "bo@example.com"}
        for other, words in (({"email": "Ann@Example.com"}, "email address"), ({"name": "ann"}, "this name")):
            st, _, out = c.post("/api/register/token", {**form, **other})
            self.assertEqual(st, 409, out)
            self.assertIn(words, out["error"])
        self.assertEqual(c.post("/api/register/token", form)[0], 200, "the ticket is still good")

    def test_registration_can_be_tried_again(self):
        """After a typing mistake, or when the host was away; it once had to begin with the login again."""
        from unittest import mock

        from app.server.gitrun import GitError

        c, _, body = self.login("tok-ann-1")
        form = {"ticket": body["ticket"], "name": "Ann", "email": "ann@example.com"}
        self.assertEqual(c.post("/api/register/token", {**form, "email": "ann@"})[0], 400)
        with mock.patch.object(type(self.app.auth.mirror), "change_users", side_effect=GitError("the host is away")):
            self.assertEqual(c.post("/api/register/token", form)[0], 502)
        self.assertEqual(c.post("/api/register/token", form)[0], 200)
        self.assertEqual(c.post("/api/register/token", form)[0], 410)

    def test_the_login_page_knows_where_tokens_are_made(self):
        _, _, body = self.run_.client().get("/api/config")
        self.assertIn("token_page", body)

    def test_a_viewer_is_checked_with_the_host_again(self):
        from unittest import mock

        from app.server import util
        from app.server.hosts import HostError

        c, st, _ = self.login("tok-vic-1")
        self.assertEqual(st, 200)
        adapter = self.app.auth.adapter
        step = self.cfg.fetch_interval + 1
        # Revoked on the host: nothing is asked again until the interval has passed …
        adapter.get = fake_github({})
        self.assertEqual(c.get("/api/session")[0], 200)
        # … then the host is asked, refuses the token, and every session of the account ends.
        with mock.patch("app.server.util.now", return_value=util.now() + step):
            self.assertEqual(c.get("/api/session")[0], 401)
        self.assertFalse([s for s in self.app.sessions.all() if s.account == "github-2"])
        self.assertFalse(self.app.tokens.has("github-2"), "the stored token goes too")

        # Taken out of the (private) repository: the same.
        adapter.get = fake_github(self.PEOPLE)
        c, _, _ = self.login("tok-vic-1")
        adapter.get = fake_github({"tok-vic-1": (2, "vic", None)})
        with mock.patch("app.server.util.now", return_value=util.now() + step):
            self.assertEqual(c.get("/api/session")[0], 401)

        # A host that can't be reached is no refusal: reading goes on.
        adapter.get = fake_github(self.PEOPLE)
        c, _, _ = self.login("tok-vic-1")
        with mock.patch("app.server.util.now", return_value=util.now() + step), \
                mock.patch.object(type(adapter), "check", side_effect=HostError("down")):
            self.assertEqual(c.get("/api/session")[0], 200)

    def test_viewer_cannot_register(self):
        c, _, _ = self.login("tok-vic-1")
        self.assertEqual(c.post("/api/register/token", {"ticket": "made-up", "name": "V", "email": "v@example.com"})[0], 410)


if __name__ == "__main__":
    unittest.main()


class FileApiTest(unittest.TestCase):
    """The editor's file API: each editor works in their own copy, and paths can't escape it."""

    def setUp(self):
        self.tmp = tempdir()
        self.cfg = make_config(self.tmp.name)
        self.run_ = Running(self.cfg).__enter__()
        self.app = self.run_.app

    def tearDown(self):
        self.run_.__exit__()
        self.tmp.cleanup()

    register = HostedServerTest.register

    @staticmethod
    def put(c, path, data: bytes):
        from urllib.parse import quote

        return c.request("PUT", "/api/fs/file?path=" + quote(path), data, headers={"Content-Type": "application/octet-stream"})

    @staticmethod
    def read(c, path):
        from urllib.parse import quote

        return c.get("/api/fs/file?path=" + quote(path), raw=True)

    def paths(self, c):
        st, _, body = c.get("/api/fs/tree")
        self.assertEqual(st, 200, body)
        return {e["p"] for e in body["entries"]}

    def test_edits_stay_in_each_users_copy(self):
        a, _ = self.register("ann")
        b, _ = self.register("bo")
        self.assertEqual(self.put(a, "Guide/Intro.md", b"# Ann's draft\n")[0], 200)
        self.assertIn("Guide/Intro.md", self.paths(a))
        self.assertNotIn("Guide/Intro.md", self.paths(b))
        self.assertEqual(self.read(b, "Guide/Intro.md")[0], 404)
        st, h, body = self.read(a, "Guide/Intro.md")
        self.assertEqual((st, body, h["x-type"]), (200, b"# Ann's draft\n", "text/markdown; charset=utf-8"))
        self.assertEqual(h["content-disposition"], "attachment")
        self.assertIn("sandbox", h["content-security-policy"])
        # Two separate working copies on disk, each a git clone.
        users = os.path.join(self.cfg.data_dir, "users")
        works = sorted(os.listdir(users))
        self.assertEqual(len(works), 2)
        for w in works:
            self.assertTrue(os.path.isdir(os.path.join(users, w, "work", ".git")))

    def test_needs_an_editor_session_and_csrf(self):
        anon = self.run_.client()
        self.assertEqual(anon.get("/api/fs/tree")[0], 401)
        a, _ = self.register("ann")
        csrf, a.csrf = a.csrf, None
        self.assertEqual(self.put(a, "x.md", b"x")[0], 403)
        a.csrf = csrf
        a2 = self.run_.client()
        a2.cookie, a2.csrf = a.cookie, a.csrf
        self.assertEqual(self.put(a2, "x.md", b"x")[0], 200)

    def test_paths_and_types_are_checked(self):
        a, _ = self.register("ann")
        for p in ("../x.md", "/etc/passwd", ".git/config", ".docs-editor/users.json", "a/../../b.md"):
            self.assertIn(self.put(a, p, b"x")[0], (400, 403), p)
            self.assertIn(self.read(a, p)[0], (400, 403), p)
        self.assertEqual(self.put(a, "x.svg", b"<svg/>")[0], 415)
        self.assertEqual(self.put(a, "x.html", b"<b>")[0], 415)
        self.assertEqual(a.post("/api/fs/move", {"from": "README.md", "to": ".docs-editor/users.json"})[0], 403)
        self.assertNotIn(".docs-editor/users.json", self.paths(a))

    def test_move_mkdir_remove_and_trash(self):
        a, _ = self.register("ann")
        self.assertEqual(a.post("/api/fs/mkdir", {"path": "Notes"})[0], 200)
        self.put(a, "Notes/one.md", b"1")
        self.assertEqual(a.post("/api/fs/move", {"from": "Notes/one.md", "to": ".trash/one.md"})[0], 200)
        self.assertIn(".trash/one.md", self.paths(a))
        self.assertEqual(a.post("/api/fs/remove", {"path": ".trash/one.md"})[0], 200)
        self.assertIn("Notes/README.md", self.paths(a), "a new folder gets its landing page (git keeps no empty folders)")
        self.assertEqual(a.post("/api/fs/remove", {"path": "Notes"})[0], 409, "not empty")
        self.assertEqual(a.post("/api/fs/remove", {"path": "Notes", "recursive": True})[0], 200)
        self.assertEqual(self.paths(a), {".trash"})

    def test_picture_upload_limit_and_state(self):
        a, _ = self.register("ann")
        png = b"\x89PNG\r\n\x1a\n" + b"\0" * (2 << 20)
        self.assertEqual(self.put(a, "assets/big.png", png)[0], 200)  # larger than the JSON body limit
        st, h, _ = self.read(a, "assets/big.png")
        self.assertEqual((st, h["x-type"]), (200, "image/png"))
        self.assertEqual(a.request("PUT", "/api/state", {"set": {"settings": "{}", "x": "1"}})[0], 200)
        self.assertEqual(a.request("PUT", "/api/state", {"del": ["x"]})[0], 200)
        b, _ = self.register("bo")
        self.assertEqual(a.get("/api/state")[2]["items"], {"settings": "{}"})
        self.assertEqual(b.get("/api/state")[2]["items"], {})
        self.assertEqual(a.request("PUT", "/api/state", {"set": {"x": 1}})[0], 400)
