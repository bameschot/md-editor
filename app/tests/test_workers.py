"""Several workers (server.workers): real worker processes on one port. Above all that nobody ever
gets, or writes, anything of someone else: with many people at once, over connections they share as
behind a proxy, while workers crash, and when an answer or a request goes to the wrong place."""

import concurrent.futures
import http.client
import itertools
import json
import os
import random
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock
from urllib.parse import quote

from app.server import util, workers
from app.server.app import App
from app.server.config import ConfigError, validate
from app.server.httpserver import Request
from app.server.oauth import GitHubLogin
from app.server.workers import Crew, LinkSubscription, Mixup, SharedNumbers, Supervisor, claim_data, owner_of, read_message, send_message
from app.tests import test_isolation
from app.server.httpserver import Server
from app.tests.fakehost import FakeHost, secret_file
from app.tests.support import Client, bare_repo_with_users, make_config, tempdir
from app.tests.test_gitcore import EventReader, git, put
from app.tests.test_oauth import Browser
from app.tests.test_server import fake_github

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
N = 3


class Crewed:
    """A server with workers, supervised from a thread here. `app` is an App of this process on the
    same data, for what an admin command does; it tells the workers what they tell each other."""

    def __init__(self, cfg):
        os.umask(0o077)
        self.boss = Supervisor(cfg, claim_data(cfg))
        self.port = self.boss.port
        self.boss.start()
        self.boss.wait_ready()
        self.app = App(cfg, shared=self.boss.numbers)
        self.app.port = self.port
        self.crew = Crew(self.app, len(self.boss.boxes), None, [o for _, o in self.boss.boxes])
        self.app.crew = None
        self.app.set_mine(lambda account: True)
        self._stop = False
        self.trouble = None
        self.thread = threading.Thread(target=self._look, daemon=True)

    def _look(self):
        try:
            while not self._stop:
                self.boss.look(0.1)
        except BaseException as e:
            self.trouble = e

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *a):
        self._stop = True
        self.thread.join()
        self.boss.stop()
        self.boss.lock.release()
        self.app.gitsvc.stop()

    def client(self):
        return Client(self.port)

    def owner(self, account):
        return owner_of(account, len(self.boss.boxes))

    def kill(self, i):
        """A worker crashes. Returns once another one has taken its place."""
        old = self.boss.procs[i]
        old.kill()
        end = time.monotonic() + 30
        while self.boss.procs[i] is old or i not in self.boss.ready:
            if self.trouble or time.monotonic() > end:
                raise AssertionError(f"worker {i} did not come back: {self.trouble}")
            time.sleep(0.02)


class One:
    """Someone with the editor open. Every answer they get is checked for whose it is."""

    def __init__(self, test, name, ip):
        self.test, self.name, self.ip = test, name, ip
        self.cookie = self.csrf = self.account = None
        self.mark = f"MARK-OF-{name}-ONLY"

    def ask(self, method, path, body=None, conn=None, again=()):
        """(status, answer bytes). `conn`: a connection others use too. `again`: what to wait and try
        again after (a crash): these statuses, and connections that end."""
        h = {"Host": f"127.0.0.1:{self.test.port}", "X-Forwarded-For": self.ip, "X-Forwarded-Proto": "https"}
        if method != "GET":
            h.update({"Origin": f"https://127.0.0.1:{self.test.port}", "X-Docs-Editor": "1"})
        if self.cookie:
            h["Cookie"] = self.cookie
        if self.csrf:
            h["X-CSRF-Token"] = self.csrf
        if not isinstance(body, bytes) and method != "GET":
            h["Content-Type"] = "application/json"
            body = json.dumps(body or {}).encode()
        end = time.monotonic() + 40
        while True:
            c = conn or http.client.HTTPConnection("127.0.0.1", self.test.port, timeout=60)
            try:
                c.request(method, path, body=body, headers=h)
                r = c.getresponse()
                data = r.read()
            except (OSError, http.client.HTTPException):
                c.close()  # http.client connects again by itself
                if not again and conn is None or time.monotonic() > end:
                    raise
                time.sleep(0.02)
                continue
            if conn is None:
                c.close()
            if r.status in again and time.monotonic() < end:
                time.sleep(0.1)
                continue
            break
        whose = r.getheader("X-Account")
        if self.account and r.status != 503:
            self.test.assertEqual(whose, self.account if path.startswith("/api/") else None, (method, path, r.status))
        for other in self.test.people:
            if other is not self:
                self.test.assertNotIn(other.mark.encode(), data, (self.name, method, path))
        if r.getheader("Set-Cookie"):
            self.cookie = r.getheader("Set-Cookie").split(";")[0]
        return r.status, data

    def json(self, method, path, body=None, **kw):
        st, data = self.ask(method, path, body, **kw)
        self.test.assertEqual(st, 200, (self.name, method, path, data[:300]))
        return json.loads(data)

    def register(self, invite):
        d = self.json("POST", "/api/register", {"invite": invite, "login": self.name, "name": self.name.title(), "email": f"{self.name}@example.com", "method": "key"})
        self.account = d["user"]["account"]
        self.csrf = self.json("GET", "/api/session")["csrf"]

    def save(self, path, text, **kw):
        return self.json("PUT", "/api/fs/file?path=" + quote(path), text.encode(), **kw)

    def read(self, path, **kw):
        return self.ask("GET", "/api/fs/file?path=" + quote(path), **kw)[1].decode()


class WorkersBase(unittest.TestCase):
    workers = N

    def setUp(self):
        self.tmp = tempdir()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = make_config(self.tmp.name, proxy=True, trusted_proxies=["127.0.0.1"], workers=self.workers, max_connections=600)
        self.server = Crewed(self.cfg).__enter__()
        self.addCleanup(self.server.__exit__)
        self.port = self.server.port
        self.people = []

    def person(self):
        i = len(self.people)
        p = One(self, f"p{i:02}x", f"198.18.0.{i + 1}")
        p.register(self.server.app.accounts.create_invite())
        self.people.append(p)
        return p

    def everywhere(self, each=2):
        """People until every worker has `each` of them (which one it is depends on their random id)."""
        for _ in range(100):
            per = [[p for p in self.people if self.server.owner(p.account) == w] for w in range(self.workers)]
            if min(map(len, per)) >= each:
                return per
            self.person()
        self.fail("the accounts don't spread")

    def work(self, p):
        return os.path.join(self.cfg.data_dir, "users", p.account, "work")

    def assertOnlyTheirOwnOnDisk(self):
        for p in self.people:
            there = subprocess.run(["grep", "-rhoE", "MARK-OF-[a-z0-9]+-ONLY", os.path.join(self.cfg.data_dir, "users", p.account)], capture_output=True, text=True).stdout.split()
            self.assertEqual(set(there), {p.mark}, p.name)
            log = git("log", "--all", "-p", "--format=%an", cwd=self.work(p)) if git("for-each-ref", cwd=self.work(p)) else ""
            for other in self.people:
                if other is not p:
                    self.assertNotIn(f"docs/{other.name}", log)


class NothingMixedUpTest(WorkersBase):
    def life(self, p, conns, rounds, again=(), until=None):
        """What someone does, over connections everyone uses in turn (as a proxy does)."""
        rnd = random.Random(p.name)
        last = None
        for i in itertools.count():
            if i >= rounds and (until is None or until.is_set()):
                break
            lock, conn = rnd.choice(conns)
            with lock:
                kw = {"conn": conn, "again": again}
                what = rnd.randrange(8)
                if what <= 2 or last is None:
                    last = f"# Same name for all\n\n{p.mark} {i} " + "x" * rnd.randrange(30000) + "\n"
                    p.save("shared.md", last, **kw)
                elif what == 3:
                    self.assertEqual(p.read("shared.md", **kw), last)
                elif what == 4:
                    p.json("PUT", "/api/state", {"set": {"note": p.mark + str(i)}}, **kw)
                    self.assertEqual(p.json("GET", "/api/state", **kw)["items"]["note"], p.mark + str(i))
                elif what == 5:
                    tree = p.json("GET", "/api/fs/tree?texts=1", **kw)
                    self.assertIn(last, [e.get("t") for e in tree["entries"]])
                elif what == 6:
                    self.assertEqual(p.json("GET", "/api/session", **kw)["user"]["login"], p.name)
                    self.assertEqual(p.ask("GET", "/static/editor/editor.js", **kw)[0], 200)
                else:
                    found = p.json("GET", f"/api/site/search?q={p.mark}", **kw)["results"]
                    self.assertEqual({r["path"] for r in found}, {"shared.md"})
        self.assertEqual(p.read("shared.md", again=again), last)

    def shared_connections(self, n):
        conns = [(threading.Lock(), http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)) for _ in range(n)]
        self.addCleanup(lambda: [c.close() for _, c in conns])
        return conns

    def test_many_people_over_shared_connections(self):
        self.everywhere(4)
        conns = self.shared_connections(8)
        with concurrent.futures.ThreadPoolExecutor(len(self.people)) as pool:
            for f in [pool.submit(self.life, p, conns, 60) for p in self.people]:
                f.result()
        for p in self.people:
            p.json("POST", "/api/git/commit")
        self.assertOnlyTheirOwnOnDisk()

    def test_while_workers_crash(self):
        self.everywhere(3)
        conns = self.shared_connections(8)
        with concurrent.futures.ThreadPoolExecutor(len(self.people)) as pool:
            done = threading.Event()
            fs = [pool.submit(self.life, p, conns, 20, (503,), done) for p in self.people]
            try:
                for w in (1, 0, 2):  # one after another, the one with the logins too
                    time.sleep(0.4)
                    self.server.kill(w)
                time.sleep(0.4)
            finally:
                done.set()
            for f in fs:
                f.result()
        self.assertOnlyTheirOwnOnDisk()
        self.person().save("new.md", "still taking people\n")

    def test_the_accounts_belong_to_one_worker_each(self):
        accounts = [f"server-{i:016x}" for i in range(3000)]
        per = [sum(owner_of(a, N) == w for a in accounts) for w in range(N)]
        self.assertTrue(all(900 < n < 1100 for n in per), per)


class LiveTest(WorkersBase):
    def test_streams_presence_and_leaving(self):
        per = self.everywhere(2)
        streams = {}
        for p in self.people:
            streams[p] = [self.stream(p) for _ in range(3)]  # which worker each arrives at is chance
            self.assertEqual({s.status for s in streams[p]}, {200})
            for s in streams[p]:
                s.next("status")
        for p in self.people:
            p.save(f"{p.name}.md", p.mark + "\n")
        for p in self.people:
            for s in streams[p]:
                self.assertEqual(s.next("changed")[1]["paths"], [f"{p.name}.md"], "their own save, nobody else's")
        # A page on main, open at someone of every worker: all see the others, nobody themselves.
        first = per[0][0]
        first.save("open.md", "# Open\n")
        first.json("POST", "/api/git/publish", {"title": "A page"})
        shown = [per[w][0] for w in range(N)]
        lists = {p: p.json("POST", "/api/presence", {"pid": p.name * 3, "path": "open.md"}) for p in shown}
        for p in shown:
            want = {q.name.title() for q in shown if q is not p}
            end = time.monotonic() + 20
            while (seen := {x["name"] for x in p.json("POST", "/api/presence", {"pid": p.name * 3, "path": "open.md"})["people"]}) != want:
                self.assertLess(time.monotonic(), end, (p.name, seen, want))
                time.sleep(0.2)
            # And as the editor does it: the first answer's list, then the changes since, by their numbers.
            at, seen = lists[p]["n"], {x["name"] for x in lists[p]["people"]}
            while seen != want:
                d = streams[p][0].next("presence")[1]
                if d["n"] > at:
                    self.assertEqual(d["n"], at + 1, "none is missing")
                    at, seen = d["n"], (seen - {x["name"] for x in d["gone"]}) | {x["name"] for x in d["add"]}
            lists[p] = {"n": at}
        # A draft nobody else has is announced to nobody.
        shown[1].json("POST", "/api/presence", {"pid": shown[1].name * 3, "path": f"{shown[1].name}.md"})
        while (d := streams[shown[2]][0].next("presence")[1])["n"] <= lists[shown[2]]["n"]:
            pass
        self.assertEqual((d["add"], [x["name"] for x in d["gone"]]), ([], [shown[1].name.title()]))
        # A fifth page takes over from the first one, whichever workers they came in at.
        p = per[1][1]
        more = [self.stream(p) for _ in range(2)]
        self.assertEqual(streams[p][0].next("replaced"), ("replaced", {}))
        for s in more:
            s.next("status")
        # Removed (by an admin command, or by another worker): their pages hear it at once.
        self.server.app.auth.remove_user(p.account)
        for s in streams[p][1:] + more:
            self.assertIn("removed", s.next("logout")[1]["reason"])
            with self.assertRaises(EOFError):
                s.next()
        self.assertEqual(self.plain(p), 401)
        # A page that closes is noticed: its account is not "active" for the worker any more.
        for s in [s for ss in streams.values() for s in ss] + more:
            s.close()

    def plain(self, p):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request("GET", "/api/fs/tree", headers={"Host": f"127.0.0.1:{self.port}", "Cookie": p.cookie, "X-Forwarded-Proto": "https"})
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    def stream(self, p):
        with mock.patch.object(socket.socket, "sendall", _with_proxy_headers(socket.socket.sendall)):
            s = EventReader(self.port, p.cookie)
        s.sock.settimeout(30)
        self.addCleanup(s.close)
        return s

    def test_a_publish_is_seen_by_every_worker_at_once(self):
        per = self.everywhere(1)
        for round_ in range(3):
            for w in range(N):
                who = per[w][0]
                name = f"page-{round_}-{w}.md"
                who.save(name, f"# Page {round_} {w}\n")
                self.assertTrue(who.json("POST", "/api/git/publish", {"title": name})["published"])
                for other in range(N):
                    self.assertIn(name, per[other][0].json("GET", "/api/site/nav")["pages"], (w, other))
        # All at once: they take turns, and every page lands.
        with concurrent.futures.ThreadPoolExecutor(len(self.people)) as pool:
            def one(p):
                p.save(f"by-{p.name}.md", f"# By {p.name}\n")
                return p.json("POST", "/api/git/publish", {"title": p.name})["published"]
            self.assertTrue(all(pool.map(one, self.people)))
        pages = self.people[0].json("GET", "/api/site/nav")["pages"]
        self.assertEqual({f"by-{p.name}.md" for p in self.people} - set(pages), set())

    def test_a_picture_arrives_through_any_worker(self):
        # More than anyone may send who isn't logged in: every worker has to know the session.
        people = [who for some in self.everywhere(1) for who in some]
        big = b"\x89PNG\r\n\x1a\n" + b"\0" * 300_000
        for i in range(12):  # a new connection each time, so a worker of the system's choosing
            self.assertEqual(people[i % len(people)].ask("PUT", f"/api/fs/file?path=assets/{i}.png", big)[0], 200)

    def test_logins_are_counted_together(self):
        p = One(self, "guess", "198.18.9.9")
        got = [p.ask("POST", "/api/login/key", {"key": "wrong"})[0] for _ in range(14)]
        self.assertEqual(got, [401] * 10 + [429] * 4, "whichever worker each came in at")


def _with_proxy_headers(sendall):
    def send(sock, data, *a):
        return sendall(sock, data.replace(b"\r\nCookie:", b"\r\nX-Forwarded-For: 198.18.0.1\r\nX-Forwarded-Proto: https\r\nCookie:", 1), *a)
    return send


class _FreshLimit:
    """The suite turns the login limit off (many registrations from one address) by setting its `hit`.
    That limit is in worker 0 here: another worker 0 begins to count anew."""

    def __init__(self, server):
        object.__setattr__(self, "server", server)

    def __setattr__(self, name, value):
        self.server.kill(workers.LOGIN_WORKER)


class IsolationWithWorkersTest(test_isolation.IsolationTest):
    """The isolation suite once more, on a server with workers."""

    def setUp(self):
        with mock.patch.object(test_isolation, "Running", Crewed), \
                mock.patch.object(test_isolation, "make_config", lambda tmp: make_config(tmp, workers=N)):
            super().setUp()
        self.app.login_limit = _FreshLimit(self.run_)


class WrongPlaceTest(unittest.TestCase):
    """What must never happen, made to happen: each is refused, and nothing of it gets out."""

    def setUp(self):
        self.tmp = tempdir()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = make_config(self.tmp.name, workers=N)
        self.app = App(self.cfg)
        self.addCleanup(self.app.gitsvc.stop)
        self.boxes = [socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM) for _ in range(N)]
        self.addCleanup(lambda: [s.close() for b in self.boxes for s in b])
        self.crew = Crew(self.app, 0, self.boxes[0][0], [o for _, o in self.boxes])
        accounts = [f"server-{i:016x}" for i in range(50)]
        self.mine = [a for a in accounts if owner_of(a, N) == 0]
        self.other = [a for a in accounts if owner_of(a, N) == 1]

    def session(self, account):
        cookie, _ = self.app.sessions.create(account, "editor", {"login": "x", "host": "server"})
        return f"{self.app.cookie_name}={cookie}"

    def request(self, cookie, path="/api/session"):
        m = http.client.HTTPMessage()
        m["Cookie"] = cookie
        return Request("GET", path, {}, m, b"", "127.0.0.1")

    def answered(self, **wrong):
        """What a page gets when the other worker answers with `wrong` fields."""
        a, b = socket.socketpair()

        def other():
            with b:
                head, _ = read_message(b)
                send_message(b, {"number": head["number"], "from": 1, "account": head["account"], "status": 200, "headers": [["Content-Type", "text/plain"]], "stream": False, **wrong}, b"SECRET")

        t = threading.Thread(target=other)
        t.start()
        with mock.patch.object(self.crew, "_link", return_value=a):
            resp = self.crew.serve(self.request(self.session(self.other[0])))
        t.join()
        return resp

    def test_an_answer_that_is_not_for_the_request(self):
        self.assertEqual((self.answered().status, self.answered().body), (200, b"SECRET"), "the right one arrives")
        for wrong in ({"number": "0" * 32}, {"number": None}, {"account": self.other[1]}, {"account": self.mine[0]}, {"from": 2}):
            with self.subTest(wrong=wrong), self.assertLogs("docs-editor.audit", "CRITICAL"):
                resp = self.answered(**wrong)
                self.assertEqual(resp.status, 500)
                self.assertNotIn(b"SECRET", resp.body)
                self.assertIsNone(resp.stream)

    def ask_worker(self, **head):
        """What this worker answers another one's message."""
        a, b = socket.socketpair()
        t = threading.Thread(target=self.crew._answer_link, args=(b,))
        with a:
            t.start()
            send_message(a, {"do": "request", "to": 0, "of": N, "number": "n", "method": "GET", "head": False, "path": "/api/session", "query": {}, "client": "c", **head})
            try:
                return read_message(a)
            except EOFError:
                return None
            finally:
                t.join()

    def test_a_request_at_the_wrong_worker(self):
        mine = self.session(self.mine[0])
        head, body = self.ask_worker(headers=[["Cookie", mine]], account=self.mine[0])
        self.assertEqual((head["status"], head["account"]), (200, self.mine[0]), "the right one is answered")
        for why, wrong in {
            "the sender found someone else": {"headers": [["Cookie", mine]], "account": self.mine[1]},
            "the sender found nobody": {"headers": [["Cookie", mine]], "account": None},
            "meant for another worker": {"headers": [["Cookie", mine]], "account": self.mine[0], "to": 1},
            "from a crew of another size": {"headers": [["Cookie", mine]], "account": self.mine[0], "of": 4},
        }.items():
            with self.subTest(why), self.assertLogs("docs-editor.audit", "CRITICAL"):
                self.assertIsNone(self.ask_worker(**wrong))
        # The account of another worker: refused by the app itself.
        with self.assertLogs("docs-editor.audit", "CRITICAL"):
            head, body = self.ask_worker(headers=[["Cookie", self.session(self.other[0])]], account=self.other[0])
        self.assertEqual((head["status"], head["account"]), (500, None))
        # An account without its cookie is nobody: the sender's word gives nothing.
        head, body = self.ask_worker(headers=[], account=self.mine[0])
        self.assertEqual((head["status"], head["account"]), (401, None))

    def test_files_and_streams_of_another_workers_account(self):
        a = self.other[0]
        for what in (lambda: self.app.spaces.tree(a), lambda: self.app.spaces.get_state(a), lambda: self.app.spaces.put_state(a, {"x": "y"}, []),
                     lambda: self.app.gitsvc.repo(a), lambda: self.app.events.subscribe(a)):
            with self.assertRaisesRegex(RuntimeError, "another worker"):
                what()
        self.assertFalse(os.path.exists(os.path.join(self.cfg.data_dir, "users", a)))

    def test_a_page_that_does_not_read_loses_its_stream_and_holds_up_nobody(self):
        a, b = socket.socketpair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        sub = LinkSubscription(self.mine[0], b, None)
        self.app.events.subscribe(self.mine[0], sub)
        sub.put("changed", {"early": 1})  # published before the first look went out: after it
        sub.begin([(b"first", True)])
        t = time.monotonic()
        while not sub.over and time.monotonic() - t < 10:
            self.app.events.publish(self.mine[0], "changed", {"paths": ["x" * 5000]})
        self.assertTrue(sub.over)
        a.settimeout(5)
        got = b""
        while chunk := a.recv(65536):
            got += chunk
        self.assertTrue(got.startswith(b'first' + b'event: changed\ndata: {"early": 1}\n\n'))

    def test_shared_numbers(self):
        import tempfile

        with tempfile.TemporaryFile() as f:
            f.truncate(SharedNumbers.SIZE)
            one, two = App(self.cfg, shared=SharedNumbers(f.fileno())), App(self.cfg, shared=SharedNumbers(f.fileno()))
            self.assertIsNone(two.mirror.head())
            other = os.path.join(self.tmp.name, "other")
            git("clone", "-q", self.cfg.hosted_repo, other)
            git("commit", "-q", "--allow-empty", "-m", "x", cwd=other)
            git("push", "-q", "origin", "HEAD:refs/heads/main", cwd=other)
            one.mirror.refresh(force=True)
            self.assertEqual(two.mirror.head(), git("rev-parse", "HEAD", cwd=other), "one worker's fetch is the other's news at once")
            self.assertEqual((two.mirror.started, two.mirror.last_fetch), (1, one.mirror.last_fetch))


def someone_of(worker: int) -> int:
    """A user id on the host whose account belongs to that worker."""
    return next(i for i in itertools.count(1) if owner_of(f"github-{i}", N) == worker)


class TokenHostTest(unittest.TestCase):
    """People of a git host. The workers are in this process, each on a port of its own: so every way
    from the worker someone arrives at to the one they belong to is taken, and the host can be a fake."""

    def setUp(self):
        self.tmp = tempdir()
        self.addCleanup(self.tmp.cleanup)
        self.bare = bare_repo_with_users(self.tmp.name)
        self.ids = [someone_of(w) for w in range(N)]
        self.people = {f"tok-{w}-{k}-secret": (uid, f"e{w}", "editor") for w, uid in enumerate(self.ids) for k in "ab"}
        self.vic = someone_of(1) + 1000
        while owner_of(f"github-{self.vic}", N) != 1:
            self.vic += 1
        self.people["tok-vic-secret"] = (self.vic, "vic", "viewer")
        self.cfg = make_config(self.tmp.name, kind="github", upstream_url=self.bare, api_url="https://api.github.test", workers=N, fetch_interval=30)
        boxes = [socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM) for _ in range(N)]
        numbers = [0] * 8
        self.apps, self.ports = [], []
        for w in range(N):
            app = App(self.cfg, fake_github(self.people), shared=numbers)
            app.mirror.host = "github.test"
            app.event_check = 0.1
            srv = Server(("127.0.0.1", 0), app, None, 100)
            app.port = srv.server_address[1]
            Crew(app, w, boxes[w][0], [o for _, o in boxes]).start()
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.apps.append(app)
            self.ports.append(app.port)
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)
            self.addCleanup(app.gitsvc.stop)
            self.addCleanup(app.crew.stop)

    def account(self, w):
        return f"github-{self.ids[w]}"

    def login(self, token, front):
        c = Client(self.ports[front])
        st, _, d = c.post("/api/login/token", {"token": token})
        self.assertEqual(st, 200, d)
        if d.get("register"):
            st, _, d = c.post("/api/register/token", {"ticket": d["ticket"], "name": "", "email": f"{token[:5]}@example.com"})
            self.assertEqual(st, 200, d)
        c.refresh_csrf()
        return c

    def through(self, c, front):
        """The same browser, arriving at another worker."""
        d = Client(self.ports[front])
        d.cookie, d.csrf = c.cookie, c.csrf
        return d

    def tokens_in_memory(self):
        return {w: set(a.auth._live) for w, a in enumerate(self.apps)}

    def test_every_way_in(self):
        for w in range(N):
            c = self.login(f"tok-{w}-a-secret", (w + 1) % N)
            for front in range(N):
                b = self.through(c, front)
                self.assertEqual(put(b, "mine.md", f"# {w} by {front}\n".encode())[0], 200)
                for other in range(N):
                    st, h, data = self.through(c, other).get("/api/fs/file?path=mine.md", raw=True)
                    self.assertEqual((st, h["x-account"], data), (200, self.account(w), f"# {w} by {front}\n".encode()))
                self.assertEqual(b.request("HEAD", "/api/events", raw=True)[0], 200)
        # The token is in the memory of the worker it belongs to and nowhere else, and never on the disk.
        self.assertEqual(self.tokens_in_memory(), {w: {self.account(w)} for w in range(N)})
        for w in range(N):
            self.assertEqual(self.apps[w].auth.live_token(self.account(w))[0], f"tok-{w}-a-secret")
            self.assertEqual(set(self.apps[w].gitsvc.repos), {self.account(w)})
        for d, _, files in os.walk(self.cfg.data_dir):
            for f in files:
                with open(os.path.join(d, f), "rb") as fh:
                    self.assertNotIn(b"-secret", fh.read(), f)

    def test_a_new_token_and_a_refused_one(self):
        old = self.login("tok-1-a-secret", 2)
        self.assertEqual(put(old, "a.md", b"a")[0], 200)
        new = self.login("tok-1-b-secret", 2)
        self.assertEqual(self.apps[1].auth.live_token(self.account(1))[0], "tok-1-b-secret")
        for front in range(N):
            self.assertEqual(self.through(old, front).get("/api/session")[0], 401, "a new token ends the sessions of the old one")
        pages = [EventReader(self.ports[front], new.cookie) for front in range(N)]
        for ev in pages:
            ev.next("status")
        del self.people["tok-1-b-secret"]
        self.assertEqual(new.post("/api/git/fetch")[0], 200)
        for front, ev in enumerate(pages):
            self.assertIn("no longer accepts your token", ev.next("logout")[1]["reason"])
            self.assertEqual(self.through(new, front).get("/api/fs/tree")[0], 401)
            ev.close()
        self.assertEqual(self.tokens_in_memory(), {w: set() for w in range(N)})

    def test_removed_upstream_and_noticed_by_another_worker(self):
        gone, stays = self.login("tok-1-a-secret", 0), self.login("tok-2-a-secret", 0)
        for c in (gone, stays):
            self.assertEqual(put(c, "a.md", b"a")[0], 200)
        ev = EventReader(self.ports[0], gone.cookie)
        ev.next("status")
        w = os.path.join(self.tmp.name, "other")
        git("clone", "-q", self.bare, w)
        path = os.path.join(w, ".docs-editor", "users.json")
        with open(path) as f:
            users = json.load(f)
        users["users"] = [u for u in users["users"] if str(u["id"]) != str(self.ids[1])]
        with open(path, "w") as f:
            json.dump(users, f)
        git("commit", "-qam", "Remove", cwd=w)
        git("push", "-q", cwd=w)
        self.assertEqual(stays.post("/api/git/fetch")[0], 200)  # worker 2 fetches, and sees that someone of worker 1 is gone
        self.assertEqual(ev.next("logout")[0], "logout")
        ev.close()
        self.assertEqual((self.tokens_in_memory()[1], self.apps[1].gitsvc.repos), (set(), {}))
        for front in range(N):
            self.assertEqual(self.through(gone, front).get("/api/fs/tree")[0], 401)
            self.assertEqual(self.through(stays, front).get("/api/fs/tree")[0], 200)
        self.assertFalse(os.path.exists(os.path.join(self.cfg.data_dir, "users", self.account(1))))

    def test_logins_at_the_host(self):
        """One worker does the logins; the tokens of an account are renewed by its own, and only once."""
        host = FakeHost()
        self.addCleanup(host.close)
        host.people = self.people
        host.user, host.roles[self.ids[1]] = (self.ids[1], "e1"), "editor"
        self.cfg.client_id = host.client_id
        self.cfg.client_secret_file = secret_file(self.tmp.name)
        for app, port in zip(self.apps, self.ports):
            app.auth.provider = GitHubLogin(self.cfg)
            host.attach(app, port)
        self.login("tok-1-a-secret", 0)  # registered
        b = Browser(self.ports[2])
        self.assertEqual(b.log_in().get("ok"), True)
        me = self.account(1)
        for front in range(N):
            self.assertEqual(put(self.through(b, front), "a.md", b"a")[0], 200)
        self.assertEqual(self.tokens_in_memory(), {w: {me} if w == 1 else set() for w in range(N)})
        host.forms.clear()
        out = []
        with mock.patch("app.server.util.now", return_value=util.now() + host.LASTS - 60):
            asking = [threading.Thread(target=lambda f=f: out.append(self.through(b, f).get("/api/git/status")[0])) for f in (0, 1, 2) * 3]
            [t.start() for t in asking]
            [t.join() for t in asking]
            self.assertEqual((out, len(host.forms)), ([200] * 9, 1))
            # Meanwhile the same browser logs in again, in the worker for logins.
            again = Browser(self.ports[0])
            again.jar = dict(b.jar)
            self.assertEqual(again.log_in().get("ok"), True)
            self.assertEqual(self.through(b, 1).get("/api/session")[0], 401)
            self.assertEqual(self.through(again, 1).get("/api/session")[0], 200)
            self.assertEqual(len(self.apps[1].grants.accounts()), 1)
            self.assertEqual(self.through(again, 2).post("/api/logout", {"everywhere": True})[0], 200)
        self.assertEqual((self.tokens_in_memory()[1], self.apps[0].grants.accounts()), (set(), []))

    def test_viewers(self):
        c = Client(self.ports[0])
        self.assertEqual(c.post("/api/login/token", {"token": "tok-vic-secret"})[0], 200)
        c.refresh_csrf()
        for front in range(N):
            b = self.through(c, front)
            self.assertEqual(b.get("/api/site/page?path=README.md")[0], 200)
            self.assertEqual(b.get("/api/fs/tree")[0], 403)
        self.people["tok-vic-secret"] = (self.vic, "vic", None)
        for app in self.apps:
            app.auth._checked.clear()
        for front in range(N):
            self.assertEqual(self.through(c, front).get("/api/site/page?path=README.md")[0], 401)

    def test_streams_that_end_are_let_go(self):
        c = self.login("tok-1-a-secret", 0)
        ev = EventReader(self.ports[0], c.cookie)
        ev.next("status")
        app = self.apps[1]
        self.assertTrue(app.events.listening(self.account(1)))
        app.event_ping = 0.1
        self.assertEqual(ev.next("ping"), ("ping", {}))
        ev.close()
        end = time.monotonic() + 20
        while app.events.listening(self.account(1)) or app.crew._links:
            self.assertLess(time.monotonic(), end)
            time.sleep(0.05)
        # And one whose session ends elsewhere hears that with the next beat.
        ev = EventReader(self.ports[2], c.cookie)
        ev.next("status")
        self.apps[0].sessions.delete_account(self.account(1))
        self.assertEqual(ev.next("logout")[0], "logout")
        ev.close()


SERVE = "import os, sys; os.geteuid = lambda: 1000; from app.server.cli import main; sys.exit(main(['serve', '-c', sys.argv[1]]))"


@unittest.skipUnless(shutil.which("openssl"), "needs openssl to make a test certificate")
class ProcessTest(unittest.TestCase):
    """The whole command, over HTTPS."""

    def setUp(self):
        self.tmp = tempdir()
        self.addCleanup(self.tmp.cleanup)
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=127.0.0.1",
                        "-keyout", self.path("key.pem"), "-out", self.path("cert.pem")], check=True, capture_output=True)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.config("c.toml", self.port, "data")

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def config(self, name, port, data, n=N):
        with open(self.path(name), "w") as f:
            f.write(f'[server]\nbind = "127.0.0.1"\nport = {port}\npublic_hosts = ["127.0.0.1"]\ntls_cert = "cert.pem"\ntls_key = "key.pem"\n'
                    f'data_dir = "{data}"\nworkers = {n}\nopen_registration = true\n')

    def start(self, name="c.toml", cwd=ROOT):
        with open(self.path(name + ".log"), "wb") as err:
            p = subprocess.Popen([sys.executable, "-c", SERVE, self.path(name)], cwd=cwd, stdout=subprocess.PIPE, stderr=err)
        self.addCleanup(p.stdout.close)
        self.addCleanup(lambda: p.poll() is None and (p.kill(), p.wait()))
        line = p.stdout.readline()
        return p, line

    def log(self, name="c.toml"):
        with open(self.path(name + ".log")) as f:
            return f.read()

    def ask(self, method, path, body=None, headers=None):
        ctx = ssl.create_default_context(cafile=self.path("cert.pem"))
        ctx.check_hostname = False
        c = http.client.HTTPSConnection("127.0.0.1", self.port, context=ctx, timeout=30)
        h = {"Host": f"127.0.0.1:{self.port}", "Origin": f"https://127.0.0.1:{self.port}", "X-Docs-Editor": "1", "Content-Type": "application/json", **(headers or {})}
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def workers_of(self, p):
        out = subprocess.run(["pgrep", "-P", str(p.pid)], capture_output=True, text=True).stdout.split()
        return [int(x) for x in out]

    def test_https_stop_and_start_again(self):
        p, line = self.start()
        self.assertIn(b"with 3 workers", line, self.log())
        people = []
        for i in range(6):
            r, d = self.ask("POST", "/api/register", json.dumps({"login": f"p{i}", "name": f"P{i}", "email": f"p{i}@example.com", "method": "key"}))
            self.assertEqual(r.status, 200, d)
            h = {"Cookie": r.getheader("Set-Cookie").split(";")[0]}
            r, d = self.ask("GET", "/api/session", headers=h)
            h["X-CSRF-Token"] = json.loads(d)["csrf"]
            people.append((json.loads(d)["user"]["account"], h))
        self.assertGreater(len({owner_of(a, N) for a, _ in people}), 1)
        for account, h in people:
            for i in range(4):  # each a connection of its own, at whichever worker
                r, d = self.ask("PUT", "/api/fs/file?path=mine.md", f"# {account} {i}\n".encode(), h)
                self.assertEqual((r.status, r.getheader("X-Account")), (200, account), d)
                r, d = self.ask("GET", "/api/fs/file?path=mine.md", headers=h)
                self.assertEqual(d, f"# {account} {i}\n".encode())
        # Another server on the same data (another port): refused, and the first goes on.
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.config("second.toml", s.getsockname()[1], "data", n=1)
        q, line = self.start("second.toml")
        self.assertEqual((q.wait(30), line), (1, b""))
        self.assertIn("another server is running on the data folder", self.log("second.toml"))
        # The same port with other data: refused too, not shared with the first.
        self.config("third.toml", self.port, "data3")
        q, line = self.start("third.toml")
        self.assertEqual((q.wait(30) != 0, line), (True, b""))
        # Told to stop: every worker commits what was waiting.
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(60), 0, self.log())
        for account, _ in people:
            w = os.path.join(self.path("data"), "users", account, "work")
            self.assertEqual(git("status", "--porcelain", cwd=w), "")
            self.assertEqual(git("show", "HEAD:mine.md", cwd=w), f"# {account} 3")
        self.assertNotIn("Traceback", self.log())
        # Started again, now as one process: everyone and everything is still there.
        self.config("c.toml", self.port, "data", n=1)
        p, line = self.start()
        for account, h in people:
            self.assertEqual(self.ask("GET", "/api/fs/file?path=mine.md", headers=h)[1], f"# {account} 3\n".encode())
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(60), 0)

    def test_no_worker_runs_another_program_than_the_others(self):
        """The files are updated under a running server, and then a worker crashes."""
        code = self.path("code")
        shutil.copytree(os.path.join(ROOT, "app"), os.path.join(code, "app"), ignore=shutil.ignore_patterns("__pycache__", "tests"))
        p, line = self.start(cwd=code)
        kids = self.workers_of(p)
        self.assertEqual(len(kids), N, self.log())
        with open(os.path.join(code, "app", "server", "util.py"), "a") as f:
            f.write("# newer\n")
        self.assertEqual(self.ask("GET", "/api/config")[0].status, 200, "those that run go on")
        os.kill(kids[1], signal.SIGKILL)
        self.assertEqual(p.wait(60), 1, "a service manager starts it again, all of it new")
        self.assertIn("program files were changed", self.log())

    def test_a_renewed_certificate_reaches_every_worker(self):
        p, line = self.start()
        self.assertIn(b"with 3 workers", line, self.log())
        old = ssl.get_server_certificate(("127.0.0.1", self.port))
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=127.0.0.1",
                        "-keyout", self.path("key.pem"), "-out", self.path("cert.pem")], check=True, capture_output=True)
        p.send_signal(signal.SIGHUP)  # systemctl reload, to the supervisor
        end, new = time.monotonic() + 20, 0
        while new < 30:  # in a row: each connection arrives at any of the three
            new = new + 1 if ssl.get_server_certificate(("127.0.0.1", self.port)) != old else 0
            self.assertLess(time.monotonic(), end)
        self.assertEqual(len(self.workers_of(p)), N)

    def test_the_workers_go_with_the_supervisor(self):
        p, line = self.start()
        kids = self.workers_of(p)
        self.assertEqual(len(kids), N, self.log())
        p.kill()
        p.wait()
        end = time.monotonic() + 30
        while any(os.path.isdir(f"/proc/{k}") if os.path.isdir("/proc/self") else _alive(k) for k in kids):
            self.assertLess(time.monotonic(), end, "workers without a supervisor")
            time.sleep(0.05)
        p, line = self.start()
        self.assertIn(b"with 3 workers", line, "and the data folder is free again: " + self.log())


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class ConfigTest(unittest.TestCase):
    def test_not_where_sockets_cant_be_handed_over(self):
        with tempdir() as tmp:
            cfg = make_config(tmp, workers=2, proxy=True, trusted_proxies=["127.0.0.1"])
            validate(cfg)
            with mock.patch.object(workers, "available", return_value=False), self.assertRaisesRegex(ConfigError, "Linux or macOS"):
                validate(cfg)


if __name__ == "__main__":
    unittest.main()
