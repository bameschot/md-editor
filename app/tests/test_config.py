"""The configuration file: what it accepts, what it refuses (with a message that says why), the
API address a token is sent to, and `check-config`. Also the start-up and running behaviour an
operator relies on: /healthz, stopping on SIGTERM, idle keep-alive connections and event streams
counted apart, and the shared mirror's refresh not holding up readers."""

import contextlib
import glob
import io
import json
import logging
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import tomllib
import unittest
from unittest import mock

from app.server import config, util
from app.server.app import WRONG_LOGINS
from app.server.cli import main, public_urls
from app.server.gitrun import GitError
from app.tests.support import Running, make_config, tempdir

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EXAMPLE = os.path.join(ROOT, "app", "docs", "config.example.toml")


def wait_logged(logs, *wants, timeout=3.0):
    """A request is logged just after its answer is sent: wait for the lines, inside assertLogs."""
    end = time.monotonic() + timeout
    while time.monotonic() < end and not all(w in "\n".join(logs.output) for w in wants):
        time.sleep(0.02)
    return "\n".join(logs.output)


class ConfigFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir()
        os.makedirs(os.path.join(self.tmp.name, "certs"))
        for name in ("fullchain.pem", "privkey.pem"):
            with open(os.path.join(self.tmp.name, "certs", name), "w") as f:
                f.write("x")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text: str) -> str:
        path = os.path.join(self.tmp.name, "c.toml")
        with open(path, "w") as f:
            f.write(text)
        return path

    def conf(self, server="", upstream='kind = "hosted"', extra="") -> str:
        return self.write(f'[server]\npublic_hosts = ["docs.example.com"]\ntls_cert = "certs/fullchain.pem"\ntls_key = "certs/privkey.pem"\n{server}\n'
                          f'[upstream]\n{upstream}\n{extra}')

    def refused(self, path, *words):
        with self.assertRaises(config.ConfigError) as e:
            config.load(path)
        for w in words:
            self.assertIn(w, str(e.exception))
        return str(e.exception)

    def test_own_name_and_logo(self):
        png = os.path.join(self.tmp.name, "logo.png")
        with open(png, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"0" * 100)
        site = '[site]\ntitle = "Acme Handbook"\ntext = "How we work"\nlogo = "logo.png"\nhelp = "{}"'
        for to in ("https://intranet.example/help", "mailto:docs@example.com"):
            cfg = config.load(self.conf(extra=site.format(to)))
            self.assertEqual((cfg.site_title, cfg.site_text, cfg.site_logo, cfg.site_help), ("Acme Handbook", "How we work", png, to))
        for to in ("javascript:alert(1)", "http://intranet.example/", "help"):
            self.refused(self.conf(extra=site.format(to)), "site.help")
        self.refused(self.conf(extra='[site]\ntitle = "a\\nb"'), "site.title", "one line")
        self.refused(self.conf(extra=f'[site]\ntitle = "{"x" * 61}"'), "at most 60")
        self.refused(self.conf(extra='[site]\nlogo = "none.png"'), "site.logo")
        for data, why in ((b"<svg></svg>", "must be a PNG"), (b"\x89PNG\r\n\x1a\n" + b"0" * (256 << 10), "larger than")):
            with open(png, "wb") as f:
                f.write(data)
            self.refused(self.conf(extra='[site]\nlogo = "logo.png"'), why)

    def test_the_example_loads(self):
        shutil.copy(EXAMPLE, os.path.join(self.tmp.name, "example.toml"))
        cfg = config.load(os.path.join(self.tmp.name, "example.toml"))
        self.assertEqual((cfg.kind, cfg.api_url, cfg.port, cfg.open_registration), ("github", "https://api.github.com", 8443, False))
        self.assertEqual(cfg.tls_cert, os.path.join(self.tmp.name, "certs", "fullchain.pem"))

    def test_misspelled_sections_and_settings_are_refused(self):
        msg = self.refused(self.write('[server]\npublic_hosts = ["d.example.com"]\n[upstrem]\nkind = "github"\n'), "unknown section [upstrem]", "did you mean 'upstream'")
        self.assertNotIn("hosted", msg)
        self.refused(self.conf('open_registraton = true'), "unknown setting server.open_registraton", "'open_registration'")
        # Every mistake at once, not one per try.
        msg = self.refused(self.conf('sesion_idle_hours = 1\nportt = 1'))
        self.assertIn("sesion_idle_hours", msg)
        self.assertIn("portt", msg)

    def test_types_are_what_they_say(self):
        # A quoted "false" would be true, and open registration to anyone who reaches the server.
        self.refused(self.conf('open_registration = "false"'), "open_registration must be true or false")
        self.refused(self.conf('port = "eighty"'), "server.port must be a whole number")
        self.refused(self.conf('port = true'), "server.port must be a whole number")
        self.refused(self.conf('max_body = "1MB"'), "server.max_body must be a whole number")
        self.refused(self.write('[server]\npublic_hosts = "docs.example.com"\n'), "public_hosts must be a list")
        self.refused(self.write('server = 1\n'), "server must be a section")
        self.refused(self.write('[server\n'), "not valid TOML")
        self.refused(os.path.join(self.tmp.name, "missing.toml"), "cannot read")

    def test_values_in_range(self):
        for setting, words in (("session_idle_hours = 0", "between 1 and 8760"), ("max_connections = 0", "between 16"),
                               ("port = 70000", "between 1 and 65535"), ("quota_mb = -1", "at least 0"), ("login_limit = 0", "between 1 and 1000"), ("max_body = 10", "between"),
                               ("commit_interval = 5", "between 10 and 600"), ("presence_interval = 0", "between 1 and 60")):
            self.refused(self.conf(setting), setting.split()[0], words)
        self.refused(self.conf(upstream='kind = "hosted"\nfetch_interval = 5'), "fetch_interval")
        self.refused(self.conf('bind = "everywhere"'), "server.bind must be an IP address")

    def test_login_limit(self):
        self.assertEqual(config.load(self.conf()).login_limit, 10)
        self.assertEqual(config.load(self.conf("login_limit = 120")).login_limit, 120)

    def test_intervals(self):
        cfg = config.load(self.conf())
        self.assertEqual((cfg.commit_interval, cfg.presence_interval, cfg.fetch_interval), (600, 10, 300))
        cfg = config.load(self.conf("commit_interval = 30\npresence_interval = 2", upstream='kind = "hosted"\nfetch_interval = 60'))
        self.assertEqual((cfg.commit_interval, cfg.presence_interval, cfg.fetch_interval), (30, 2, 60))

    def test_ipv6_addresses(self):
        self.assertEqual(config.load(self.conf('bind = "::"')).bind, "::")
        self.assertEqual(config.load(self.conf('bind = "::1"')).bind, "::1")
        hosts = config.load(self.write('[server]\npublic_hosts = ["[::1]:8443", "[2001:DB8::1]", "docs.example.com"]\n'
                                       'tls_cert = "certs/fullchain.pem"\ntls_key = "certs/privkey.pem"\n')).public_hosts
        self.assertEqual(hosts, ["[::1]:8443", "[2001:db8::1]", "docs.example.com"])
        self.refused(self.write('[server]\npublic_hosts = ["[nope]"]\ntls_cert = "certs/fullchain.pem"\ntls_key = "certs/privkey.pem"\n'), "not an IPv6 address")

    def test_log_settings(self):
        cfg = config.load(self.conf(extra='[log]\nlevel = "warning"\nformat = "json"\n'))
        self.assertEqual((cfg.log_level, cfg.log_format), ("warning", "json"))
        self.assertEqual((config.load(self.conf()).log_level, config.load(self.conf()).log_format), ("info", "text"))
        self.refused(self.conf(extra='[log]\nlevel = "loud"\n'), "log.level must be one of", '"debug"')
        self.refused(self.conf(extra='[log]\nformat = "xml"\n'), "log.format must be one of")

    def test_proxy_settings(self):
        no_tls = '[server]\npublic_hosts = ["docs.example.com"]\n'
        cfg = config.load(self.write(no_tls + 'bind = "127.0.0.1"\nproxy = true\ntrusted_proxies = ["127.0.0.1", "10.0.0.0/8", "::1"]\n'))
        self.assertEqual((cfg.tls, cfg.https, cfg.trusted_proxies), (False, True, ["127.0.0.1", "10.0.0.0/8", "::1"]))
        self.refused(self.write(no_tls + 'proxy = true\n'), "set server.trusted_proxies")
        self.refused(self.write(no_tls + 'proxy = true\ntrusted_proxies = ["the proxy"]\n'), "not an IP address or network")
        self.refused(self.conf('trusted_proxies = ["127.0.0.1"]'), "only used with server.proxy = true")
        self.refused(self.write(no_tls), "set server.tls_cert and server.tls_key, or put it behind an HTTPS proxy")
        self.refused(self.write(no_tls + 'tls_cert = "certs/fullchain.pem"\n'), "set both")
        # A proxy that speaks TLS to the server too: both can be set.
        self.assertTrue(config.load(self.conf('proxy = true\ntrusted_proxies = ["10.1.2.3"]')).tls)

    def test_files_hosts_and_kinds(self):
        os.remove(os.path.join(self.tmp.name, "certs", "privkey.pem"))
        self.refused(self.conf(), "server.tls_key: no file")
        with open(os.path.join(self.tmp.name, "certs", "privkey.pem"), "w") as f:
            f.write("x")
        self.refused(self.write('[server]\npublic_hosts = ["https://docs.example.com/"]\ntls_cert = "certs/fullchain.pem"\ntls_key = "certs/privkey.pem"\n'), "not a host name")
        self.assertEqual(config.load(self.write('[server]\npublic_hosts = ["Docs.Example.com:8443"]\ntls_cert = "certs/fullchain.pem"\ntls_key = "certs/privkey.pem"\n')).public_hosts,
                         ["docs.example.com:8443"])
        self.refused(self.conf(upstream='kind = "bitbucket"'), "upstream.kind must be one of")
        self.refused(self.conf(upstream='kind = "github"'), "set upstream.url")
        self.refused(self.conf(upstream='kind = "github"\nurl = "http://github.com/a/b.git"'), "https URL")
        self.refused(self.conf(upstream='kind = "hosted"\nurl = "https://github.com/a/b.git"'), "not used with kind")

    def test_a_token_is_only_sent_to_the_repositorys_own_host(self):
        def api(kind, url):
            return config.load(self.conf(upstream=f'kind = "{kind}"\nurl = "{url}"')).api_url

        self.assertEqual(api("github", "https://github.com/acme/docs.git"), "https://api.github.com")
        # GitHub Enterprise Server: its own API, never github.com's.
        self.assertEqual(api("github", "https://github.acme.internal/docs/site.git"), "https://github.acme.internal/api/v3")
        self.assertEqual(api("github", "https://github.acme.internal:8443/docs/site.git"), "https://github.acme.internal:8443/api/v3")
        self.assertEqual(api("gitlab", "https://gitlab.com/g/docs.git"), "https://gitlab.com/api/v4")
        self.assertEqual(api("gitea", "https://codeberg.org/o/docs.git"), "https://codeberg.org/api/v1")
        self.assertEqual(api("azure", "https://dev.azure.com/o/p/_git/docs"), "https://dev.azure.com")
        cfg = config.load(self.conf(upstream='kind = "github"\nurl = "https://github.acme.internal/d/s.git"\napi = "https://api.acme.internal/v3"'))
        self.assertEqual(cfg.api_url, "https://api.acme.internal/v3", "an explicit api is kept")

    def test_an_address_that_can_t_work_is_refused(self):
        """These passed, and then nobody could log in. Each message says what to write instead."""
        for kind, url, said in (
                ("azure", "https://contoso@dev.azure.com/contoso/Docs/_git/handbook", 'leave out "contoso@", as in "https://dev.azure.com/contoso/Docs/_git/handbook"'),
                ("azure", "https://contoso.visualstudio.com/Docs/_git/handbook", '"https://dev.azure.com/contoso/Docs/_git/handbook"'),
                ("azure", "https://contoso.visualstudio.com/DefaultCollection/Our%20Docs/_git/handbook", '"https://dev.azure.com/contoso/Our%20Docs/_git/handbook"'),
                ("azure", "https://contoso.visualstudio.com/_git/Docs", '"https://dev.azure.com/contoso/Docs/_git/Docs"'),
                ("azure", "https://dev.azure.com/contoso/_git/Docs", '"https://dev.azure.com/contoso/Docs/_git/Docs"'),
                ("azure", "https://dev.azure.com/contoso/Docs", "looks like"),
                ("azure", "https://tfs.example.com/DefaultCollection/Docs/_git/handbook", "Azure DevOps Server, on machines of your own (tfs.example.com), isn't supported"),
                ("github", "git@github.com:acme/handbook.git", 'as in "https://github.com/acme/handbook.git"'),
                ("gitlab", "ssh://git@gitlab.example.com:2222/acme/handbook.git", 'as in "https://gitlab.example.com/acme/handbook.git"'),
                ("github", "https://ann:secret@github.com/acme/handbook.git", "without credentials"),
                ("github", "https://github.com/acme/handbook/tree/main", "looks like"),
                ("github", "https://github.com/acme", "looks like"),
                ("github", "https://github.com/acme/handbook?tab=readme", "what follows ? or #"),
                ("gitlab", "https://gitlab.com/acme/handbook/-/tree/main", "looks like"),
                ("gitea", "https://example.com/git/acme/handbook.git", 'set upstream.api too, like "https://example.com/git/api/v1"')):
            with self.subTest(url):
                self.refused(self.conf(upstream=f'kind = "{kind}"\nurl = "{url}"'), said)
        for kind, url, api in (("gitlab", "https://gitlab.com/acme/team/handbook.git", ""), ("github", "https://github.com/acme/handbook/", ""),
                               ("azure", "https://dev.azure.com/contoso/Our%20Docs/_git/handbook", ""),
                               ("gitea", "https://example.com/git/acme/handbook.git", 'api = "https://example.com/git/api/v1"')):
            with self.subTest(url):
                self.assertEqual(config.load(self.conf(upstream=f'kind = "{kind}"\nurl = "{url}"\n{api}')).upstream_url, url)

    def test_check_config_command(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch("logging.basicConfig"):
            self.assertEqual(main(["check-config", "-c", self.conf(upstream='kind = "github"\nurl = "https://github.com/acme/docs.git"')]), 0)
            self.assertEqual(main(["check-config", "-c", self.conf('open_registration = "no"')]), 2)
        self.assertIn("no mistakes found", out.getvalue())
        self.assertIn("checked at https://api.github.com", out.getvalue())
        self.assertIn("open_registration must be true or false", err.getvalue())


class LogFormatTest(unittest.TestCase):
    def setUp(self):
        root = logging.getLogger()
        saved = (root.handlers[:], root.level)
        self.addCleanup(lambda: (setattr(root, "handlers", saved[0]), root.setLevel(saved[1])))

    def test_json_lines_and_level(self):
        from app.server.cli import JsonFormatter, setup_logging

        setup_logging("warning", "json")
        root = logging.getLogger()
        self.assertEqual(root.level, logging.WARNING)
        self.assertIsInstance(root.handlers[0].formatter, JsonFormatter)
        rec = logging.LogRecord("docs-editor.audit", logging.WARNING, __file__, 1, "login refused (%d) from %s", (401, "203.0.113.9"), None)
        d = json.loads(root.handlers[0].formatter.format(rec))
        self.assertEqual({k: d[k] for k in ("level", "logger", "message")},
                         {"level": "warning", "logger": "docs-editor.audit", "message": "login refused (401) from 203.0.113.9"})
        self.assertRegex(d["time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}\+00:00$")
        try:
            raise ValueError("boom")
        except ValueError:
            rec = logging.LogRecord("docs-editor", logging.ERROR, __file__, 1, "failed", (), sys.exc_info())
        out = root.handlers[0].formatter.format(rec)
        self.assertNotIn("\n", out, "one line per record")
        self.assertIn("ValueError: boom", json.loads(out)["error"])
        setup_logging()
        self.assertEqual(root.level, logging.INFO)
        self.assertNotIsInstance(root.handlers[0].formatter, JsonFormatter)


class RunningTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir()

    def tearDown(self):
        self.tmp.cleanup()

    def start(self, **kw):
        run = Running(make_config(self.tmp.name, **kw)).__enter__()
        self.addCleanup(run.__exit__)
        self.addCleanup(run.app.gitsvc.stop)
        return run

    def raw(self, port, data: bytes, host=None) -> bytes:
        s = socket.create_connection(host or ("127.0.0.1", port), timeout=10)
        s.sendall(data)
        out = b""
        while b"\r\n\r\n" not in out:
            chunk = s.recv(4096)
            if not chunk:
                break
            out += chunk
        s.close()
        return out

    def test_healthz_answers_any_host_and_says_nothing_else(self):
        run = self.start()
        head = self.raw(run.port, b"GET /healthz HTTP/1.1\r\nHost: 10.0.0.7\r\nConnection: close\r\n\r\n")
        self.assertIn(b" 200 ", head.split(b"\r\n", 1)[0])
        st, _, body = run.client().get("/healthz")
        self.assertEqual((st, body), (200, {"ok": True}))
        self.assertEqual(run.client().get("/api/config", headers={"Host": "10.0.0.7"})[0], 421, "the rest still checks the host")
        run.app.gitsvc.stop()
        self.assertEqual(run.client().get("/healthz")[0], 503)

    def test_odd_requests_get_a_plain_refusal(self):
        run = self.start()
        host = f"Host: 127.0.0.1:{run.port}\r\nConnection: close\r\n\r\n".encode()
        with self.assertNoLogs("docs-editor", "ERROR"):
            for line in (b"GET /?" + b"&".join(b"a%d=1" % i for i in range(60)) + b" HTTP/1.1\r\n", b"GET http://[x HTTP/1.1\r\n"):
                self.assertIn(b" 400 ", self.raw(run.port, line + host).split(b"\r\n", 1)[0])
            self.raw(run.port, b"GET /\r\n\r\n")  # HTTP/0.9: no headers, either way

    def test_an_idle_kept_alive_connection_is_closed_soon(self):
        run = self.start()
        with mock.patch("app.server.httpserver.KEEP_ALIVE_IDLE", 0.5):
            s = socket.create_connection(("127.0.0.1", run.port), timeout=10)
            s.sendall(f"GET /api/config HTTP/1.1\r\nHost: 127.0.0.1:{run.port}\r\n\r\n".encode())
            got = b""
            while b"\r\n\r\n" not in got:
                got += s.recv(65536)
            self.assertIn(b" 200 ", got.split(b"\r\n", 1)[0])
            t = time.monotonic()
            while s.recv(65536):  # the rest of the body, then the server's close
                pass
            self.assertLess(time.monotonic() - t, 5, "closed after the idle time, not the 30 s request timeout")
            s.close()

    def test_small_answers_leave_at_once(self):
        """On a kept-alive connection the body must not wait for the client's delayed ACK (40 ms)."""
        import http.client
        import statistics

        run = self.start()
        conn = http.client.HTTPConnection("127.0.0.1", run.port, timeout=10)
        self.addCleanup(conn.close)
        took = []
        for _ in range(15):
            t = time.monotonic()
            conn.request("GET", "/api/config")
            conn.getresponse().read()
            took.append(time.monotonic() - t)
        self.assertLess(statistics.median(took), 0.03)

    def test_a_stream_on_a_high_descriptor(self):
        """select() can't watch descriptors from 1024 up: an open page there must not count as gone."""
        try:
            import fcntl
            import resource
        except ImportError:
            self.skipTest("POSIX only")
        if resource.getrlimit(resource.RLIMIT_NOFILE)[0] <= 1100:
            self.skipTest("the open files limit is too low")
        from types import SimpleNamespace

        from app.server.httpserver import Handler

        a, b = socket.socketpair()
        high = socket.socket(fileno=fcntl.fcntl(a.fileno(), fcntl.F_DUPFD, 1050))
        a.close()
        try:
            h = SimpleNamespace(connection=high)
            self.assertFalse(Handler._peer_gone(h))
            b.close()
            self.assertTrue(Handler._peer_gone(h))
        finally:
            high.close()

    def test_the_open_files_limit_fits_the_connections(self):
        try:
            import resource
        except ImportError:
            self.skipTest("POSIX only")
        from app.server.cli import raise_file_limit

        with mock.patch.object(resource, "getrlimit", return_value=(1024, 4096)), mock.patch.object(resource, "setrlimit") as put:
            raise_file_limit(1536)
            put.assert_called_once_with(resource.RLIMIT_NOFILE, (1536, 4096))
            put.reset_mock()
            raise_file_limit(1000)
            put.assert_not_called()
            with self.assertLogs("docs-editor", "WARNING"):
                raise_file_limit(20512)
            put.assert_called_once_with(resource.RLIMIT_NOFILE, (4096, 4096))

    def test_event_streams_have_slots_of_their_own(self):
        from app.tests.test_gitcore import EventReader

        run = self.start(max_connections=2)
        c = run.client()
        st, _, body = c.post("/api/register", {"invite": run.app.accounts.create_invite(), "login": "ann", "email": "a@example.com", "method": "key"})
        self.assertEqual(st, 200, body)
        streams = [EventReader(run.port, c.cookie) for _ in range(2)]
        try:
            for ev in streams:
                self.assertEqual(ev.status, 200)
                ev.next("status")
            self.assertEqual(c.get("/api/session")[0], 200, "open pages don't use up the request slots")
            third = EventReader(run.port, c.cookie)
            self.assertEqual(third.status, 503)
            third.close()
        finally:
            for ev in streams:
                ev.close()

    def test_a_full_server_says_so(self):
        run = self.start(max_connections=2)
        idle = [socket.create_connection(("127.0.0.1", run.port)) for _ in range(2)]  # hold both slots
        try:
            time.sleep(0.2)
            head = self.raw(run.port, f"GET /api/config HTTP/1.1\r\nHost: 127.0.0.1:{run.port}\r\n\r\n".encode())
            self.assertIn(b" 503 ", head.split(b"\r\n", 1)[0])
            self.assertIn(b"Retry-After: 5", head)
        finally:
            for s in idle:
                s.close()
        for _ in range(50):  # the slots come back
            if run.client().get("/api/config")[0] == 200:
                break
            time.sleep(0.1)
        self.assertEqual(run.client().get("/api/config")[0], 200)

    def test_ipv6_and_dual_stack(self):
        if not socket.has_ipv6:
            self.skipTest("no IPv6 here")
        try:
            run = self.start(bind="::", public_hosts=["127.0.0.1", "[::1]"])
        except OSError:
            self.skipTest("can't listen on ::")
        with self.assertLogs("docs-editor", level="INFO") as logs:
            head = self.raw(run.port, f"GET /api/config HTTP/1.1\r\nHost: [::1]:{run.port}\r\nConnection: close\r\n\r\n".encode(), host=("::1", run.port))
            self.assertIn(b" 200 ", head.split(b"\r\n", 1)[0])
            self.assertEqual(run.client().get("/api/config")[0], 200, "IPv4 clients too")
            text = wait_logged(logs, "::1 GET /api/config 200", ":127.0.0.1 GET /api/config 200")
        self.assertIn("::1 GET /api/config 200", text)
        self.assertIn(":127.0.0.1 GET /api/config 200", text, "an IPv4 client is logged (and rate-limited) as IPv4, not ::ffff:")

    def test_readers_never_wait_for_a_mirror_fetch_and_a_failing_one_is_not_retried_at_once(self):
        run = self.start()
        m = run.app.mirror
        calls = []
        real = m.git.run

        def failing(args, **kw):
            if args and args[0] == "fetch":
                calls.append(1)
                raise GitError("git fetch failed", "fatal: unable to access")
            return real(args, **kw)

        with mock.patch.object(m.git, "run", side_effect=failing):
            with self.assertRaises(GitError):
                m.refresh(wait=False)
            self.assertTrue(m.refresh(wait=False))
            self.assertEqual(len(calls), 1, "upstream down: asked once per FETCH_EVERY, not on every request")
            with mock.patch("app.server.util.now", return_value=util.now() + 31):
                with m.lock:  # another fetch is running
                    t = time.monotonic()
                    self.assertTrue(m.refresh(wait=False))
                    self.assertLess(time.monotonic() - t, 1)
                self.assertEqual(len(calls), 1, "a reader doesn't queue behind it")


class ProxyTest(unittest.TestCase):
    """Behind a reverse proxy that serves HTTPS: only it may connect, only HTTPS requests pass, and
    the client is the address the proxy saw (for the rate limit and the logs)."""

    def setUp(self):
        self.tmp = tempdir()
        self.addCleanup(self.tmp.cleanup)

    def start(self, trusted=("127.0.0.1",)):
        run = Running(make_config(self.tmp.name, proxy=True, trusted_proxies=list(trusted))).__enter__()
        self.addCleanup(run.__exit__)
        self.addCleanup(run.app.gitsvc.stop)
        self.run_ = run
        return run

    def via(self, path, client="203.0.113.5", proto="https", method="GET", body=None, c=None, **extra):
        c = c or self.run_.client()
        h = {"Origin": f"https://127.0.0.1:{self.run_.port}", **({"X-Forwarded-For": client} if client else {}),
             **({"X-Forwarded-Proto": proto} if proto else {}), **extra}
        return c.request(method, path, body, headers=h)

    def test_only_https_through_a_trusted_proxy(self):
        self.start()
        self.assertEqual(self.via("/api/config")[0], 200)
        for proto in (None, "http", "https, http", "http, https"):
            st, _, body = self.via("/api/config", proto=proto)
            self.assertEqual(st, 403, proto)
            self.assertIn("HTTPS", body["error"])
        # The browser sees HTTPS: the cookie is __Host- and Secure, and HSTS is on.
        c = self.run_.client()
        st, h, _ = self.via("/api/register", method="POST", c=c,
                             body={"invite": self.run_.app.accounts.create_invite(), "login": "ann", "email": "a@example.com", "method": "key"})
        self.assertEqual(st, 200)
        self.assertTrue(c.cookie.startswith("__Host-de="))
        self.assertIn("Strict-Transport-Security", {k.title() for k in h})
        st, _, body = self.via("/api/session", c=c)
        self.assertEqual((st, body["user"]["login"]), (200, "ann"))

    def test_ipv4_clients_written_as_ipv6_are_told_apart(self):
        self.start()
        login = lambda client: self.via("/api/login/key", client, method="POST", body={"key": "x" * 43})[0]
        said = [login("::ffff:198.51.100.7") for _ in range(WRONG_LOGINS + 1)]
        self.assertEqual((said[0], said[-1]), (401, 429))
        self.assertEqual(login("198.51.100.7"), 429, "the same one, written the other way")
        self.assertEqual(login("::ffff:203.0.113.9"), 401, "someone else")

    def test_nobody_else_may_connect(self):
        self.start(trusted=("10.0.0.0/8",))  # the test client connects from 127.0.0.1
        self.assertEqual(self.via("/api/config")[0], 403)
        self.assertEqual(self.run_.client().get("/healthz")[0], 200, "health checks still answer")

    def test_the_real_client_is_logged_and_rate_limited(self):
        self.start(trusted=("127.0.0.1", "10.0.0.0/8"))
        with self.assertLogs("docs-editor", level="INFO") as logs:
            self.via("/api/config", client="203.0.113.5")
            self.via("/api/config", client="198.51.100.1, 203.0.113.6")  # anyone can put addresses in front
            self.via("/api/config", client="203.0.113.7, 10.1.1.1")  # a second proxy of ours
            self.via("/api/config", client="")
            text = wait_logged(logs, "203.0.113.5 GET", "203.0.113.6 GET", "203.0.113.7 GET", ":127.0.0.1 GET")
        for want in ("203.0.113.5 GET", "203.0.113.6 GET", "203.0.113.7 GET", ":127.0.0.1 GET"):
            self.assertIn(want, text)
        self.assertNotIn("198.51.100.1", text)
        codes = [self.via("/api/login/key", client="203.0.113.9", method="POST", body={"key": "x" * 43})[0] for _ in range(11)]
        self.assertEqual(codes[-1], 429)
        self.assertEqual(self.via("/api/login/key", client="203.0.113.10", method="POST", body={"key": "x" * 43})[0], 401,
                         "another client behind the same proxy isn't limited with it")


@unittest.skipUnless(shutil.which("openssl"), "needs openssl to make a test certificate")
class CertReloadTest(unittest.TestCase):
    def make(self, name):
        cert, key = os.path.join(self.tmp.name, name + "-cert.pem"), os.path.join(self.tmp.name, name + "-key.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", f"/CN={name}",
                        "-keyout", key, "-out", cert], check=True, capture_output=True)
        return cert, key

    def presented(self):
        import ssl

        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # throwaway self-signed certificates
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s, ctx.wrap_socket(s) as t:
            return t.getpeercert(binary_form=True)

    def test_a_renewed_certificate_is_picked_up(self):
        import ssl

        from app.server.app import App
        from app.server.httpserver import CertReloader, Server, ssl_context

        self.tmp = tempdir()
        self.addCleanup(self.tmp.cleanup)
        a, b = self.make("a"), self.make("b")
        cert, key = os.path.join(self.tmp.name, "cert.pem"), os.path.join(self.tmp.name, "key.pem")
        shutil.copy(a[0], cert)
        shutil.copy(a[1], key)
        app = App(make_config(self.tmp.name, tls_cert=cert, tls_key=key))
        srv = Server(("127.0.0.1", 0), app, ssl_context(cert, key), 8)
        self.port = app.port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        r = CertReloader(srv, cert, key)
        first = self.presented()
        self.assertFalse(r.check(), "nothing changed")
        shutil.copy(b[0], cert)
        shutil.copy(b[1], key)
        os.utime(cert, ns=(time.time_ns() + 10**9,) * 2)
        with self.assertLogs("docs-editor", level="INFO"):
            self.assertTrue(r.check())
        second = self.presented()
        self.assertNotEqual(first, second)
        self.assertEqual(second, ssl.PEM_cert_to_DER_cert(open(b[0]).read()))
        # A broken renewal changes nothing.
        with open(cert, "w") as f:
            f.write("not a certificate")
        with self.assertLogs("docs-editor", level="ERROR"):
            self.assertFalse(r.check())
        self.assertEqual(self.presented(), second)
        # SIGHUP (systemctl reload) wakes it at once.
        shutil.copy(a[0], cert)
        shutil.copy(a[1], key)
        stop = threading.Event()
        t = threading.Thread(target=r.run, args=(stop,), daemon=True)
        t.start()
        r.wake.set()
        for _ in range(50):
            if self.presented() == first:
                break
            time.sleep(0.1)
        stop.set()
        r.wake.set()
        self.assertEqual(self.presented(), first)


@unittest.skipUnless(shutil.which("openssl"), "needs openssl to make a test certificate")
class StopTest(unittest.TestCase):
    def test_sigterm_stops_it_cleanly(self):
        tmp = tempdir()
        self.addCleanup(tmp.cleanup)
        cert, key = os.path.join(tmp.name, "cert.pem"), os.path.join(tmp.name, "key.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=127.0.0.1",
                        "-keyout", key, "-out", cert], check=True, capture_output=True)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        path = os.path.join(tmp.name, "c.toml")
        with open(path, "w") as f:
            f.write(f'[server]\nbind = "127.0.0.1"\nport = {port}\npublic_hosts = ["127.0.0.1"]\ntls_cert = "cert.pem"\ntls_key = "key.pem"\n')
        p = subprocess.Popen([sys.executable, "-m", "app", "serve", "-c", path], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            line = p.stdout.readline()
            self.assertIn(b"serving https", line, p.stderr.read() if p.poll() is not None else b"")
            self.assertEqual(p.stdout.readline().decode().strip(), f"Open: https://127.0.0.1:{port}/")
            p.send_signal(signal.SIGTERM)
            self.assertEqual(p.wait(timeout=20), 0)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            p.stdout.close()
            p.stderr.close()


class PublicUrlsTest(unittest.TestCase):
    def urls(self, hosts, port=8443, tls=True):
        return public_urls(mock.Mock(public_hosts=hosts, tls=tls), port)

    def test_the_port_is_added_when_the_server_serves_https_itself(self):
        self.assertEqual(self.urls(["localhost", "docs.example.com"]), ["https://localhost:8443/", "https://docs.example.com:8443/"])

    def test_no_port_on_443(self):
        self.assertEqual(self.urls(["docs.example.com"], port=443), ["https://docs.example.com/"])

    def test_a_host_with_a_port_keeps_it(self):
        self.assertEqual(self.urls(["docs.example.com:9000", "[2001:db8::1]:8443"]), ["https://docs.example.com:9000/", "https://[2001:db8::1]:8443/"])

    def test_an_ipv6_address_without_a_port_gets_one(self):
        self.assertEqual(self.urls(["[2001:db8::1]"]), ["https://[2001:db8::1]:8443/"])

    def test_behind_a_proxy_the_proxy_has_the_port(self):
        self.assertEqual(self.urls(["docs.example.com"], port=8080, tls=False), ["https://docs.example.com/"])


class DeployTest(unittest.TestCase):
    """What the guides tell an administrator to copy."""

    def read(self, *path):
        with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
            return f.read()

    def test_every_configuration_in_the_docs_is_taken(self):
        """With the files it names made up, and what it leaves out as in the recipes."""
        with tempfile.TemporaryDirectory() as tmp:
            for name, data in (("cert", b"x"), ("logo.png", b"\x89PNG\r\n\x1a\n")):
                with open(os.path.join(tmp, name), "wb") as f:
                    f.write(data)
            seen = 0
            for page in sorted(glob.glob(os.path.join(ROOT, "docs", "**", "*.md"), recursive=True)):
                for block in re.findall(r"^ *```toml\n(.*?)^ *```", self.read(page), re.S | re.M):
                    d = tomllib.loads(textwrap.dedent(block))
                    if not any(isinstance(v, dict) for v in d.values()):  # lines to add under [server]
                        d = {"server": d}
                    d["server"] = {"public_hosts": ["docs.example.com"], **d.get("server", {})}
                    if not d["server"].get("proxy"):
                        d["server"].update(tls_cert="cert", tls_key="cert")
                    d["upstream"] = d.get("upstream", {})
                    if d["upstream"].get("kind") != "hosted":
                        d["upstream"] = {"kind": "github", "url": "https://github.com/acme/docs.git", **d["upstream"]}
                    for section, key, value in (("login", "client_secret_file", "cert"), ("site", "logo", "logo.png")):
                        if key in d.get(section, {}):
                            d[section][key] = value
                    path = os.path.join(tmp, "docs-editor.toml")
                    with open(path, "w", encoding="utf-8") as f:
                        f.write("".join(f"[{s}]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in t.items()) for s, t in d.items()))
                    with self.subTest(page=os.path.relpath(page, ROOT), block=block[:60]):
                        config.load(path)
                    seen += 1
            self.assertGreater(seen, 15)

    def test_the_unit_in_the_guide_is_the_shipped_one(self):
        self.assertIn("```ini\n" + self.read("deploy", "systemd", "docs-editor.service") + "```\n", self.read("docs", "security", "operating-safely.md"))

    def test_the_settings_in_the_operations_guide_exist(self):
        seen = 0
        for page in ("setting-up.md", "https-and-networks.md"):
            for block in re.findall(r"^ *```toml\n(.*?)^ *```$", self.read("docs", "operations", page), re.S | re.M):
                for section, settings in tomllib.loads(block).items():
                    known = config.SCHEMA[section] if isinstance(settings, dict) else config.SCHEMA["server"]
                    for name in settings if isinstance(settings, dict) else [section]:
                        self.assertIn(name, known, page)
                        seen += 1
        self.assertGreater(seen, 15)


if __name__ == "__main__":
    unittest.main()
