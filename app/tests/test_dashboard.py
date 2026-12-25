"""The admin dashboard (/admin/): who gets in, that it changes nothing and tells nothing anyone wrote,
and what it says about people and workers, one process and several."""

import base64
import contextlib
import io
import json
import logging
import os
import signal
import subprocess
import threading
import time
import unittest

from app.server import cli
from app.server.dashboard import BOUNDS, Meter, Password, certificate_ends
from app.tests.support import Running, bare_repo_with_users, make_config, tempdir
from app.tests.test_gitcore import EventReader, git, put
from app.tests.test_server import fake_github
from app.tests.test_workers import N, WorkersBase


def basic(password, user="admin"):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir()
        self.addCleanup(self.tmp.cleanup)
        self.run_ = Running(make_config(self.tmp.name)).__enter__()
        self.addCleanup(self.run_.__exit__)
        self.app = self.run_.app
        self.addCleanup(self.app.gitsvc.stop)
        self.c = self.run_.client()

    def on(self):
        self.pw = self.app.dashboard.password.create()

    def status(self):
        st, h, d = self.c.get("/admin/status", headers=basic(self.pw))
        self.assertEqual(st, 200, d)
        return d

    def person(self, login):
        c = self.run_.client()
        st, _, d = c.post("/api/register", {"invite": self.app.accounts.create_invite(), "login": login, "name": login.title(), "email": f"{login}@example.com", "method": "key"})
        self.assertEqual(st, 200, d)
        c.refresh_csrf()
        c.account = d["user"]["account"]
        return c

    def test_off_until_there_is_a_password(self):
        for path in ("/admin", "/admin/", "/admin/status"):
            st, h, _ = self.c.get(path, headers=basic(""))
            self.assertEqual((st, h.get("www-authenticate")), (404, None))
        self.on()
        self.assertEqual(self.c.get("/admin/status", headers=basic(self.pw))[0], 200)
        old = self.pw
        self.on()
        self.assertEqual(self.c.get("/admin/status", headers=basic(old))[0], 401, "a new one takes the old one's place at once")
        self.assertTrue(self.app.dashboard.password.off())
        self.assertEqual(self.c.get("/admin/status", headers=basic(self.pw))[0], 404)

    def test_only_with_the_password(self):
        self.on()
        self.assertEqual(self.c.get("/admin")[1]["location"], "/admin/", "with the slash, browsers send the password to nothing else")
        for h in ({}, basic(""), basic("x"), basic(self.pw[:-1]), basic(self.pw + "x"), basic(self.pw, "root"), {"Authorization": "Bearer " + self.pw},
                  {"Authorization": "Basic"}, {"Authorization": "Basic %%%"}, {"Authorization": "Basic " + base64.b64encode(b"\xff\xfe").decode()}):
            for path in ("/admin/", "/admin/status"):
                st, got, d = self.c.get(path, headers=h)
                self.assertIn(st, (401, 429))
                self.assertEqual(list(d), ["error"])
                if st == 401:
                    self.assertTrue(got["www-authenticate"].startswith("Basic "))
        ann = self.person("ann")
        for path in ("/admin/", "/admin/status"):
            self.assertEqual(ann.get(path)[0], 401, "an editor's login opens nothing here")
        # And the password opens nothing else.
        self.assertEqual(self.c.get("/api/fs/tree", headers=basic(self.pw))[0], 401)
        self.assertEqual(self.c.get("/api/session", headers=basic(self.pw))[0], 401)

    def test_wrong_passwords_are_limited_and_never_keep_the_right_one_out(self):
        self.on()
        with self.assertLogs("docs-editor.audit", "WARNING") as logs:
            got = [self.c.get("/admin/status", headers=basic("wrong-guess"))[0] for _ in range(14)]
        self.assertEqual(got, [401] * 10 + [429] * 4)
        self.assertEqual(len(logs.output), 10)
        self.assertNotIn("wrong-guess", "".join(logs.output))
        self.status()

    def test_it_only_shows(self):
        self.on()
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            for path in ("/admin", "/admin/", "/admin/status"):
                st, h, _ = self.c.request(method, path, headers=basic(self.pw))
                self.assertEqual((st, h["allow"]), (405, "GET, HEAD"))
        self.assertEqual(self.c.get("/admin/other", headers=basic(self.pw))[0], 404)
        self.assertEqual(self.c.request("HEAD", "/admin/", raw=True, headers=basic(self.pw))[0], 200)
        st, h, page = self.c.get("/admin/", raw=True, headers=basic(self.pw))
        self.assertIn(b"/static/admin/admin.js", page)
        self.assertEqual((h["cache-control"], h["x-frame-options"]), ("no-store", "DENY"))

    def test_what_it_says_about_people(self):
        self.on()
        ann, bo, cy = self.person("ann"), self.person("bo"), self.person("cy")
        put(ann, "a.md", b"a")
        put(ann, "b.md", b"b")
        ann.get("/api/git/status")
        put(bo, "a.md", b"a")
        self.assertEqual(bo.post("/api/git/commit")[0], 200)
        ev = EventReader(self.run_.port, ann.cookie)
        self.addCleanup(ev.close)
        ev.next("status")
        people = {e["login"]: e for e in self.status()["editors"]}
        self.assertEqual({k: (e["name"], e["account"], e["pages"]) for k, e in people.items()},
                         {"ann": ("Ann", ann.account, 1), "bo": ("Bo", bo.account, 0), "cy": ("Cy", cy.account, 0)})
        self.assertEqual((people["ann"]["waiting"], people["ann"]["committed"]), (2, None))
        self.assertLess(time.time() - people["ann"]["waiting_since"], 30)
        self.assertEqual(people["bo"]["waiting"], 0)
        self.assertLess(time.time() - people["bo"]["committed"], 30)
        self.assertGreater(people["ann"]["disk"], 0)
        self.assertIsNone(people["cy"]["disk"], "looking counts nothing")
        self.app.auth.remove_user(bo.account)
        self.assertEqual({e["login"] for e in self.status()["editors"]}, {"ann", "cy"})

    def test_after_a_restart(self):
        """What is not known yet is not made up: there may be changes from before."""
        self.on()
        ann = self.person("ann")
        put(ann, "a.md", b"a")
        put(ann, "b.md", b"b")
        ann.post("/api/git/commit")
        put(ann, "a.md", b"aa")
        with Running(self.app.cfg) as again:
            c = again.client()
            e, = c.get("/admin/status", headers=basic(self.pw))[2]["editors"]
            self.assertEqual((e["name"], e["login"], e["waiting"], e["seen"]), ("Ann", "ann", None, None))
            self.assertIsNotNone(e["committed"], "from the copy's state file")
            with open(os.path.join(self.tmp.name, "data", "users", ann.account, "git.json"), "w") as f:
                f.write("{damaged")
            again.app.dashboard._stored.clear()
            e, = c.get("/admin/status", headers=basic(self.pw))[2]["editors"]
            self.assertEqual((e["account"], e["committed"]), (ann.account, None))
            again.app.gitsvc.stop()

    def test_nothing_anyone_wrote_or_could_log_in_with(self):
        self.on()
        ann = self.person("ann")
        ev = EventReader(self.run_.port, ann.cookie)
        self.addCleanup(ev.close)
        ev.next("status")
        put(ann, "SECRETNAME.md", b"SECRETTEXT")
        ann.post("/api/git/commit")
        put(ann, "SECRETDIR/SECRETNAME2.md", b"SECRETTEXT")
        ann.post("/api/presence", {"pid": "a" * 12, "path": "SECRETNAME.md"})
        r = self.app.gitsvc.repo(ann.account)
        r.backup = {"ok": False, "at": time.time(), "branch": "docs/x", "error": "SECRETNAME.md failed"}
        r.fetch_error = "SECRETNAME.md"
        r.pr = {"number": "7", "url": "https://example.com/SECRETNAME", "state": "open"}
        self.app.git.running[1] = ("push", r.work, time.monotonic())
        self.app.git.running[2] = ("fetch", self.app.mirror.dir, time.monotonic())
        text = json.dumps(d := self.status())
        e, = d["editors"]
        self.assertEqual((e["backup"]["ok"], e["fetch_failed"], e["pull_request"]), (False, True, "7"))
        self.assertEqual({(g["command"], g["account"]) for g in d["git"]}, {("push", ann.account), ("fetch", None)})
        for secret in ("SECRET", "example.com", ann.cookie.split("=", 1)[1], ann.csrf, self.pw, "docs/x", self.tmp.name, "127.0.0.1"):
            self.assertNotIn(secret, text)

    def test_looking_starts_nothing(self):
        self.on()
        ann = self.person("ann")
        put(ann, "a.md", b"a")
        ran = []
        run = self.app.git.run
        self.app.git.run = lambda args, **kw: ran.append(args) or run(args, **kw)
        seen = self.app.gitsvc.active[ann.account]
        for _ in range(3):
            self.status()
        self.assertEqual((ran, self.app.gitsvc.active[ann.account]), ([], seen))
        self.app.git.run = run
        run(["--version"])
        self.assertEqual(self.app.git.running, {})

    def test_requests_are_counted(self):
        self.on()
        before = self.status()["workers"][0]
        self.assertEqual((before["errors"], before["index"], before["answers"], before["pid"]), (0, 0, True, os.getpid()))
        for _ in range(5):
            self.status()
        self.assertEqual(self.app.dashboard.meter._slots[-1][1] if self.app.dashboard.meter._slots else 0, 0, "but not its own")
        self.app.routes[("GET", "/api/config")] = lambda req: 1 / 0
        with self.assertLogs("docs-editor", "ERROR"):
            self.c.get("/api/config")
        w, = self.status()["workers"]
        self.assertEqual(w["errors"], 1)
        self.assertGreater(w["requests_s"], 0)
        self.assertIn(w["p95_ms"], BOUNDS)
        self.assertIsNone(self.status()["server"]["supervisor"])

    def test_the_log(self):
        self.on()
        with self.assertLogs("docs-editor", "INFO") as logs:
            self.c.get("/admin/", raw=True, headers=basic(self.pw))
            self.status()
            self.c.get("/healthz")
        text = "\n".join(logs.output)
        self.assertIn("dashboard opened from 127.0.0.1", text)
        self.assertNotIn("/admin/status", text, "every five seconds: not at this level")
        self.assertNotIn(self.pw, text)

    def test_the_command(self):
        toml = os.path.join(self.tmp.name, "c.toml")
        with open(toml, "w") as f:
            f.write('[server]\npublic_hosts = ["docs.test"]\nproxy = true\ntrusted_proxies = ["127.0.0.1"]\ndata_dir = "data"\n')

        def run(*args):
            out, level = io.StringIO(), logging.getLogger().level
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["admin", "-c", toml, "dashboard-password", *args]), 0)
            logging.getLogger().setLevel(level)
            return out.getvalue()

        text = run()
        self.assertIn("https://docs.test/admin/", text)
        self.pw = text.split("password: ")[1].strip()
        self.status()  # the server that runs already knows
        for d, _, files in os.walk(self.tmp.name):
            for f in files:
                with open(os.path.join(d, f), "rb") as fh:
                    self.assertNotIn(self.pw.encode(), fh.read(), f)
        self.assertEqual(os.stat(self.app.dashboard.password.path).st_mode & 0o077, 0)
        self.assertIn("is off", run("--off"))
        self.assertIn("off already", run("--off"))
        self.assertEqual(self.c.get("/admin/", headers=basic(self.pw))[0], 404)


class TokenHostTest(unittest.TestCase):
    def test_a_refused_token(self):
        with tempdir() as tmp:
            people = {"tok-ann-1": (1, "ann", "editor")}
            cfg = make_config(tmp, kind="github", upstream_url=bare_repo_with_users(tmp), api_url="https://api.github.test")
            with Running(cfg, fake_github(people), mirror_host="github.test") as run:
                c = run.client()
                d = c.post("/api/login/token", {"token": "tok-ann-1"})[2]
                c.post("/api/register/token", {"ticket": d["ticket"], "name": "Ann", "email": "ann@example.com"})
                c.refresh_csrf()
                put(c, "a.md", b"a")
                pw = run.app.dashboard.password.create()
                look = lambda: run.client().get("/admin/status", headers=basic(pw))[2]
                self.assertEqual(look()["editors"][0]["token"], "ok")
                del people["tok-ann-1"]
                run.app.gitsvc.repo("github-1").fetch(force=True)
                d = look()
                self.assertEqual(d["editors"][0]["token"], "rejected")
                self.assertNotIn("tok-ann", json.dumps(d))
                run.app.gitsvc.stop()


class PartsTest(unittest.TestCase):
    def test_local_mode_has_none(self):
        with tempdir() as tmp:
            git("init", "-q", "-b", "main", tmp + "/work")
            with Running(make_config(tmp, mode="local", local_checkout=tmp + "/work")) as run:
                Password(run.app.cfg.secrets_dir).create()
                self.assertEqual(run.client().get("/admin/")[0], 404)

    def test_the_time_most_answers_took(self):
        m = Meter()
        self.assertIsNone(m.last_minute()["p95_ms"])
        for _ in range(95):
            m.count(0.004, False)
        for _ in range(5):
            m.count(0.9, True)
        got = m.last_minute()
        self.assertEqual((got["p95_ms"], got["errors"]), (5, 5))
        m.count(99, False)
        self.assertEqual(m.last_minute()["p95_ms"], 1000)
        for s in m._slots:
            s[0] -= 100
        self.assertEqual(m.last_minute()["requests_s"], 0, "what is over a minute ago is over")

    def test_counted_from_many_threads(self):
        m = Meter()
        ts = [threading.Thread(target=lambda: [m.count(0.001, False) for _ in range(5000)]) for _ in range(8)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(sum(s[1] for s in m._slots), 40000)

    def test_when_a_certificate_ends(self):
        with tempdir() as tmp:
            for days, alg in ((1, ["rsa:2048"]), (90, ["ec", "-pkeyopt", "ec_paramgen_curve:prime256v1"]), (20000, ["rsa:2048"])):  # the last: with four digits for the year
                pem = os.path.join(tmp, "c.pem")
                subprocess.run(["openssl", "req", "-x509", "-newkey", *alg, "-nodes", "-days", str(days), "-subj", "/CN=x", "-keyout", os.path.join(tmp, "k.pem"), "-out", pem],
                               check=True, capture_output=True)
                self.assertLess(abs(certificate_ends(pem) - time.time() - days * 86400), 60)
            self.assertIsNone(certificate_ends(os.path.join(tmp, "k.pem")))
            self.assertIsNone(certificate_ends(os.path.join(tmp, "none.pem")))


class WithWorkersTest(WorkersBase):
    def look(self):
        """From whichever worker the connection arrives at."""
        c = self.server.client()
        st, _, d = c.get("/admin/status", headers={**basic(self.pw), "X-Forwarded-For": "198.18.7.7", "X-Forwarded-Proto": "https"})
        self.assertEqual(st, 200, d)
        return d

    def test_all_of_them(self):
        self.pw = self.server.app.dashboard.password.create()
        self.everywhere(2)
        for p in self.people:
            p.save("mine.md", p.mark)
        for _ in range(12):  # each says the same, whoever puts it together
            d = self.look()
            self.assertEqual([(w["index"], w["answers"], w["restarts"]) for w in d["workers"]], [(i, True, 0) for i in range(N)])
            self.assertEqual([w["pid"] for w in d["workers"]], [p.pid for p in self.server.boss.procs])
            self.assertEqual({e["account"]: (e["worker"], e["login"], e["waiting"]) for e in d["editors"]},
                             {p.account: (self.server.owner(p.account), p.name, "some") for p in self.people})
            self.assertEqual(len(d["editors"]), len(self.people), "each once")
            self.assertNotIn("MARK", json.dumps(d))
            self.assertNotIn("mine.md", json.dumps(d))
        self.assertEqual(d["server"]["supervisor"]["pid"], os.getpid())
        # One crashes and is started again.
        self.server.kill(1)
        d = self.look()
        self.assertEqual([w["restarts"] for w in d["workers"]], [0, 1, 0])
        self.assertEqual({e["waiting"] for e in d["editors"] if e["worker"] == 1}, {None}, "not known, rather than none")
        self.assertEqual(self.server.client().get("/admin/status", headers={"X-Forwarded-Proto": "https"})[0], 401)

    def test_one_that_hangs(self):
        self.pw = self.server.app.dashboard.password.create()
        self.everywhere(1)
        pid = self.server.boss.procs[2].pid
        os.kill(pid, signal.SIGSTOP)
        try:
            # Asked at one that answers, as the page does by trying again: the port still gives the other its connections.
            crew = self.server.crew
            began = time.monotonic()
            got = crew.reports()
            self.assertLess(time.monotonic() - began, 5)
            self.assertEqual({w: r is not None for w, r in got.items()}, {0: True, 1: True, 2: False})
        finally:
            os.kill(pid, signal.SIGCONT)
        end = time.monotonic() + 20
        while not all(w["answers"] for w in self.look()["workers"]):
            self.assertLess(time.monotonic(), end)
        d = self.look()
        self.assertEqual({e["worker"] for e in d["editors"]}, {0, 1, 2})


if __name__ == "__main__":
    unittest.main()
