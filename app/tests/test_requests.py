"""What a hostile client may send: requests that would be read differently by a proxy, large bodies
from nobody in particular, requests that never end, names and texts nothing can store."""

import logging
import os
import socket
import threading
import time
import unittest
from unittest import mock

from app.server import httpserver
from app.server.app import RateLimit, WrongLogins, client_network
from app.server.mdindex import SUMMARY_DEPTH, parse_summary
from app.server.quota import ENTRY, folder_size
from app.server.users import valid_email
from app.tests.support import tempdir
from app.tests.test_gitcore import put
from app.tests.test_hardening import HostedMixin, picture


class RequestTest(HostedMixin, unittest.TestCase):
    def setUp(self):
        self.start()
        self.host = f"127.0.0.1:{self.run_.port}"
        self.ours = f"Host: {self.host}\r\nOrigin: http://{self.host}\r\nX-Docs-Editor: 1\r\n"

    def connect(self):
        s = socket.create_connection(("127.0.0.1", self.run_.port), timeout=20)
        self.addCleanup(s.close)
        return s

    def answers(self, data) -> list[int]:
        """The statuses of everything answered on one connection, until the server closes it."""
        s = self.connect()
        got = b""
        try:
            s.sendall(data if isinstance(data, bytes) else data.encode("latin-1"))
            while chunk := s.recv(65536):
                got += chunk
        except ConnectionError:
            pass
        return [int(part[:3]) for part in got.split(b"HTTP/1.1 ")[1:]]

    def test_a_request_never_hides_another(self):
        hidden = f"GET /api/config HTTP/1.1\r\nHost: {self.host}\r\n\r\n"
        n = len(hidden)
        for path in ("/", "/healthz", "/api/config"):
            for method in ("GET", "HEAD"):
                self.assertEqual(self.answers(f"{method} {path} HTTP/1.1\r\nHost: {self.host}\r\nContent-Length: {n}\r\n\r\n{hidden}"), [400], path)
                self.assertEqual(self.answers(f"{method} {path} HTTP/1.1\r\nHost: {self.host}\r\nTransfer-Encoding: chunked\r\n\r\n{hidden}"), [411], path)
        for head in (f"Content-Length: +{n}", f"Content-Length: {n:_}_0", f"Content-Length: {n}, {n}", f"Content-Length: {n}\r\nContent-Length: 0",
                     "Content-Length: 0\r\nContent-Length: 0", "Content-Length:", f"Content-Length : {n}", f"X: y\r\n: z\r\nContent-Length: {n}",
                     f"Host: {self.host}"):
            self.assertEqual(self.answers(f"POST /api/logout HTTP/1.1\r\n{self.ours}{head}\r\n\r\n{hidden}"), [400], head)
        self.assertEqual(self.answers(f"POST /api/logout HTTP/1.1\r\n{self.ours}Transfer-Encoding:\r\nContent-Length: 0\r\n\r\n{hidden}"), [411])
        # A carriage return on its own: the header parser would see two headers, a proxy one.
        self.assertEqual(self.answers(f"POST /api/logout HTTP/1.1\r\n{self.ours}X: y\rContent-Length: {n}\r\n\r\n{hidden}"), [431])
        self.assertEqual(self.answers(f"GET /\rx HTTP/1.1\r\nHost: {self.host}\r\n\r\n{hidden}"), [])

    def test_proper_requests_share_a_connection(self):
        get = f"GET /healthz HTTP/1.1\r\nHost: {self.host}\r\n\r\n"
        post = f"POST /api/logout HTTP/1.1\r\n{self.ours}Content-Length: 2\r\n\r\n{{}}"
        zero = f"GET /healthz HTTP/1.1\r\nHost: {self.host}\r\nContent-Length: 0\r\n\r\n"
        last = f"GET /healthz HTTP/1.1\r\nHost: {self.host}\r\nConnection: close\r\n\r\n"
        self.assertEqual(self.answers(get + post + zero + post + last), [200] * 5)

    def test_a_large_body_is_kept_for_editors_only(self):
        n = 3 << 20
        kept = []
        read = httpserver.Handler._read_body

        def spy(handler, size, keep=True):
            body = read(handler, size, keep)
            kept.append(len(body))
            return body

        with mock.patch.object(httpserver.Handler, "_read_body", spy):
            # Read to its end all the same, so the client hears why, and the connection goes on.
            put_ = f"PUT /api/fs/file?path=a.md HTTP/1.1\r\n{self.ours}%sContent-Length: {n}\r\n\r\n" + "x" * n
            last = f"GET /healthz HTTP/1.1\r\nHost: {self.host}\r\nConnection: close\r\n\r\n"
            self.assertEqual(self.answers(put_ % "" + last), [401, 200])
            self.assertEqual(self.answers(put_ % "Cookie: de=AAAA\r\n" + last), [401, 200])
            self.assertEqual(kept, [0, 0])
            a = self.register("ann")
            kept.clear()
            self.assertEqual(put(a, "assets/p.png", picture(3000))[0], 200)
            self.assertGreater(kept[-1], 3000 << 10)
            a.post("/api/logout")
            self.assertEqual(a.request("PUT", "/api/fs/file?path=b.md", b"x" * n)[0], 401)
            self.assertEqual(kept[-1], 0)

    def test_a_request_has_to_end(self):
        def drip(start: str, gap=0.05) -> float:
            s, began = self.connect(), time.monotonic()
            s.settimeout(gap)
            s.sendall(start.encode())
            while time.monotonic() - began < 15:
                try:
                    s.sendall(b"a")
                    if not (got := s.recv(4096)) or b"HTTP/1.1 408" in got:
                        return time.monotonic() - began
                except TimeoutError:
                    pass
                except ConnectionError:
                    return time.monotonic() - began
            self.fail("still open")

        with mock.patch.object(httpserver, "HEAD_TIME", 0.6), mock.patch.object(httpserver, "STALL", 0.6):
            for start in ("GET /", "GET / HTTP/1.1\r\nX: "):
                self.assertGreater(drip(start), 0.5)
            self.assertGreater(drip(f"PUT /api/state HTTP/1.1\r\n{self.ours}Content-Length: 9000\r\n\r\n"), 0.5)

    def test_headers_have_a_limit_together(self):
        many = "".join(f"X-{i}: {'y' * 60000}\r\n" for i in range(3))
        self.assertEqual(self.answers(f"GET /healthz HTTP/1.1\r\nHost: {self.host}\r\n{many}\r\n"), [431])
        cookies = f"Cookie: {'c' * 40000}\r\n"  # other apps on the same host name may set many
        self.assertEqual(self.answers(f"GET /healthz HTTP/1.1\r\nHost: {self.host}\r\n{cookies}Connection: close\r\n\r\n"), [200])

    def test_nothing_sent_is_an_internal_error(self):
        c = self.run_.client()
        half = "\ud800"
        with self.assertNoLogs("docs-editor", logging.ERROR):
            self.assertEqual(c.request("POST", "/api/login/key", b'{"key": ' + b"[" * 60000)[0], 400)
            self.assertEqual(c.request("POST", "/api/login/key", b"[" * 30000 + b"]" * 30000)[0], 400)
            self.assertEqual(c.post("/api/login/key", {"key": half * 30})[0], 400)
            self.assertEqual(c.request("POST", "/api/login/key", b'{"key": "' + b"\xed\xa0\x80" * 30 + b'"}')[0], 400)
            self.assertEqual(c.post("/api/register", {"invite": half, "login": "x", "email": "a@b", "method": "key"})[0], 400)
            self.assertEqual(c.post("/api/register", {"invite": self.app.accounts.create_invite(), "login": "x", "email": "a\0@b", "method": "key"})[0], 400)
            a = self.register("ann")
            self.assertEqual(a.request("PUT", "/api/state", {"set": {"k": half}})[0], 400)
            self.assertEqual(a.request("PUT", "/api/state", {"set": {"k": "\U0001f600 \u00ed"}})[0], 200, "a whole pair is a character")
            self.assertEqual(a.get("/api/state")[2]["items"], {"k": "\U0001f600 \u00ed"})
        self.assertFalse(valid_email("a\x1b[1m@b"))
        self.assertTrue(valid_email("zoë@example.com"))

    def test_the_log_shows_control_characters_spelled_out(self):
        with self.assertLogs("docs-editor", logging.INFO) as logs:
            self.assertEqual(self.answers(f"GET /a\x1b[31mred\x07 HTTP/1.1\r\nHost: {self.host}\r\nConnection: close\r\n\r\n"), [404])
        self.assertIn(r"/a\x1b[31mred\x07", logs.output[0])
        self.assertTrue(logs.output[0].isprintable())

    def test_deep_chapters_do_not_break_the_site(self):
        a = self.register("ann")
        put(a, "a.md", b"# A\n")
        put(a, "SUMMARY.md", ("# Summary\n" + "".join(" " * i + "- [a](a.md)\n" for i in range(1500))).encode())
        st, _, nav = a.get("/api/site/nav")
        self.assertEqual(st, 200)

        def count(nodes):
            return sum(1 + count(n["children"]) for n in nodes)

        self.assertEqual(count(nav["tree"]), 1500, "none is lost")

    def test_chapters_keep_their_levels(self):
        def depth(nodes):
            return 1 + max((depth(n["children"]) for n in nodes), default=0) if nodes else 0

        for n in (1, 5, SUMMARY_DEPTH, SUMMARY_DEPTH + 30):
            self.assertEqual(depth(parse_summary("".join("  " * i + "- [a](a.md)\n" for i in range(n)))), min(n, SUMMARY_DEPTH))


class CountedTest(HostedMixin, unittest.TestCase):
    def test_empty_files_and_folders_take_room(self):
        self.start(quota_mb=1)
        a = self.register("ann")
        codes = [a.post("/api/fs/mkdir", {"path": f"{i}/" + "/".join("d" * 300)})[0] for i in range(6)]
        self.assertEqual((codes[0], codes[-1]), (200, 507))
        self.app.quota.limit = self.app.quota.usage(a.account)
        self.assertEqual(put(a, "empty.md", b"")[0], 507)
        self.assertEqual(a.post("/api/fs/mkdir", {"path": "0"})[0], 200, "it is there already")
        self.assertEqual(a.post("/api/fs/remove", {"path": "0", "recursive": True})[0], 200)


class CountingTest(unittest.TestCase):
    def test_the_size_of_a_folder(self):
        with tempdir() as tmp:
            os.makedirs(os.path.join(tmp, "a", "b"))
            with open(os.path.join(tmp, "a", "f"), "wb") as f:
                f.write(b"12345")
            self.assertEqual(folder_size(tmp), 3 * ENTRY + 5)

    def test_an_ipv6_client_is_its_network(self):
        self.assertEqual(client_network("192.0.2.7"), "192.0.2.7")
        self.assertEqual(client_network("2001:db8:1:2:3:4:5:6"), client_network("2001:db8:1:2::9"))
        self.assertNotEqual(client_network("2001:db8:1:2::9"), client_network("2001:db8:1:3::9"))
        self.assertEqual(client_network("-"), "-")
        limit = RateLimit(3, 60)
        self.assertEqual([limit.hit(f"2001:db8::{i}") for i in range(4)], [True] * 3 + [False])
        self.assertEqual([limit.hit(f"192.0.2.{i}") for i in range(4)], [True] * 4)

    def test_wrong_logins_tried_all_at_once_dont_get_past_the_limit(self):
        limit, checked = WrongLogins(3, 60), []

        def login(wrong):
            place = limit.enter("192.0.2.1")
            if place is not None:
                time.sleep(0.02)
                checked.append(wrong)
                limit.leave("192.0.2.1", place, wrong)

        def all_at_once(wrong, n):
            threads = [threading.Thread(target=login, args=(wrong,)) for _ in range(n)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(20)

        all_at_once(False, 12)
        self.assertEqual(len(checked), 12, "right ones wait for each other, and all get in")
        all_at_once(True, 12)
        self.assertEqual(checked.count(True), 3)
        self.assertIsNone(limit.enter("192.0.2.1"))
        self.assertIsNotNone(limit.enter("192.0.2.2"), "another address has its own")
        self.assertEqual(dict(limit.checking), {"192.0.2.2": 1})


if __name__ == "__main__":
    unittest.main()
