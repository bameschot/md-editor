"""Scale and behaviour: many people at once, long workflows, a large repository.

Every person connects from an address of their own through a trusted proxy (as in production
behind nginx), keeps one HTTP connection alive like a browser, and keeps an event stream open.

The size comes from DE_SCALE: "small" (default) runs with the rest of the suite; "full" is a team
(30 editors, 2,000 pages; 6,000 in the large-repository test); "huge" is a stress run.

    DE_SCALE=full python -m unittest app.tests.test_scale -v

Each test prints a latency report to standard error; DE_SCALE_REPORT=<file> also appends it there.
"""

import collections
import http.client
import json
import logging
import os
import random
import socket
import statistics
import subprocess
import sys
import threading
import time
import unittest
from urllib.parse import quote

from app.tests.support import Running, bare_repo_with_users, make_config, tempdir
from app.tests.test_publish import FakeGitHub

SCALE = os.environ.get("DE_SCALE", "small")
SIZES = {
    "small": dict(editors=8, pairs=2, readers=3, folders=8, per_folder=12, imported=40, rounds=2,
                  big_repo=800, crowd=8, viewers=6, pr_editors=2),
    "full": dict(editors=30, pairs=5, readers=10, folders=50, per_folder=40, imported=300, rounds=4,
                 big_repo=6000, crowd=20, viewers=30, pr_editors=5),
    "huge": dict(editors=60, pairs=10, readers=20, folders=100, per_folder=100, imported=1000, rounds=4,
                 big_repo=20000, crowd=40, viewers=60, pr_editors=8),
}[SCALE]

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
WORDS = ("install configure deploy monitor backup restore upgrade network storage cluster access token "
         "review publish release rollback schedule incident runbook latency throughput quota").split()


def git(*args, cwd=None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def page(title: str, links=(), extra: str = "", rnd=None) -> bytes:
    """A seeded page: links near the top, a body in the middle, room to add at the end. Edits at
    the end and relinked links at the top are far enough apart for git to merge them cleanly."""
    rnd = rnd or random
    body = "\n\n".join(" ".join(rnd.choice(WORDS) for _ in range(30)).capitalize() + "." for _ in range(4))
    see = "".join(f"See also [{t}]({p}).\n" for t, p in links)
    return f"# {title}\n\nStatus: draft\n\n{see}\n{body}\n\n## Notes\n\nNothing yet.\n{extra}".encode()


# ---- measuring -------------------------------------------------------------------------------


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.times = collections.defaultdict(list)
        self.codes = collections.Counter()
        self.counts = collections.Counter()
        self.failures = []

    def add(self, label, status, seconds):
        with self.lock:
            self.times[label].append(seconds)
            self.codes[(label, status)] += 1

    def count(self, what, n=1):
        with self.lock:
            self.counts[what] += n

    def fail(self, who, what):
        with self.lock:
            self.failures.append(f"{who}: {what}")

    def server_errors(self):
        return {k: n for k, n in self.codes.items() if k[1] >= 500}

    def report(self, title, seconds) -> str:
        def ms(x):
            return f"{x * 1000:8.0f}"

        total = sum(len(v) for v in self.times.values())
        lines = [f"", f"== {title} [{SCALE}] — {total} requests in {seconds:.1f} s ({total / max(seconds, 0.001):.0f}/s)",
                 f"{'request':42} {'n':>6} {'p50 ms':>8} {'p95 ms':>8} {'max ms':>8}  statuses"]
        for label in sorted(self.times, key=lambda k: -statistics.median(self.times[k])):
            v = sorted(self.times[label])
            p95 = v[min(len(v) - 1, int(len(v) * 0.95))]
            st = " ".join(f"{s}×{n}" for (lb, s), n in sorted(self.codes.items()) if lb == label)
            lines.append(f"{label[:42]:42} {len(v):6} {ms(statistics.median(v))} {ms(p95)} {ms(v[-1])}  {st}")
        if self.counts:
            lines.append("events: " + ", ".join(f"{k} {n}" for k, n in sorted(self.counts.items())))
        out = "\n".join(lines)
        print(out, file=sys.stderr, flush=True)
        if os.environ.get("DE_SCALE_REPORT"):
            with open(os.environ["DE_SCALE_REPORT"], "a") as f:
                f.write(out + "\n")
        return out

    def p95(self, label):
        v = sorted(self.times.get(label, [0]))
        return v[min(len(v) - 1, int(len(v) * 0.95))]


class Unexpected(Exception):
    pass


# ---- one person ------------------------------------------------------------------------------


class Person:
    """A browser: one kept-alive connection through the proxy, a cookie, a CSRF token."""

    def __init__(self, port, ip, stats, name):
        self.port, self.ip, self.stats, self.name = port, ip, stats, name
        self.conn = None
        self.cookie = self.csrf = None
        self.account = None
        self.stream = None

    def _conn(self):
        if self.conn is None:
            self.conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        return self.conn

    def call(self, method, path, body=None, ok=(200,), raw=False, label=None):
        h = {"Host": f"127.0.0.1:{self.port}", "X-Forwarded-For": self.ip, "X-Forwarded-Proto": "https"}
        if method != "GET":
            h.update({"Origin": f"https://127.0.0.1:{self.port}", "X-Docs-Editor": "1"})
        if self.cookie:
            h["Cookie"] = self.cookie
        if self.csrf:
            h["X-CSRF-Token"] = self.csrf
        if isinstance(body, bytes):
            h["Content-Type"] = "application/octet-stream"
            data = body
        else:
            h["Content-Type"] = "application/json"
            data = json.dumps(body).encode() if body is not None else (b"{}" if method != "GET" else None)
        label = label or f"{method} {path.split('?')[0]}"
        for attempt in (1, 2):
            t = time.monotonic()
            try:
                c = self._conn()
                c.request(method, path, body=data, headers=h)
                r = c.getresponse()
                payload = r.read()
                break
            except (http.client.RemoteDisconnected, BrokenPipeError, ConnectionResetError, http.client.CannotSendRequest):
                # The server closed a kept-alive connection that sat idle: it never read this request.
                self.conn.close()
                self.conn = None
                if attempt == 2:
                    raise
                self.stats.count("reconnects")
        took = time.monotonic() - t
        self.stats.add(label, r.status, took)
        if r.getheader("Connection", "").lower() == "close":
            self.conn.close()
            self.conn = None
        sc = r.getheader("Set-Cookie")
        if sc:
            pair = sc.split(";")[0]
            self.cookie = None if pair.endswith("=") else pair
        if raw:
            out = payload
        else:
            try:
                out = json.loads(payload or b"{}")
            except ValueError:
                out = payload
        if r.status not in ok:
            raise Unexpected(f"{method} {path} → {r.status}: {payload[:300]!r}")
        return r.status, out

    def get(self, path, **kw):
        return self.call("GET", path, **kw)[1]

    def post(self, path, body=None, **kw):
        return self.call("POST", path, body, **kw)[1]

    def save(self, path, data: bytes):
        return self.call("PUT", "/api/fs/file?path=" + quote(path), data)[1]

    def read(self, path) -> bytes:
        return self.call("GET", "/api/fs/file?path=" + quote(path), raw=True)[1]

    def after_login(self, body):
        self.account = body["user"]["account"]
        self.csrf = self.get("/api/session")["csrf"]

    def retrying(self, method, path, body=None, tries=15):
        """What a person does when the server says "try again": waits a moment and does."""
        for i in range(tries):
            st, out = self.call(method, path, body, ok=(200, 409))
            if st == 200 or out.get("conflicts"):
                return st, out
            err = out.get("error", "")
            if "try again" not in err and "another git task" not in err:
                raise Unexpected(f"{method} {path} → 409: {err}")
            self.stats.count(f"retried {path.rsplit('/', 1)[-1]}")
            time.sleep(random.uniform(0.05, 0.3) * (i + 1))
        raise Unexpected(f"{method} {path}: still busy after {tries} tries")

    def open_stream(self):
        self.stream = Stream(self)
        self.stream.start()
        if not self.stream.opened.wait(30) or self.stream.status != 200:
            raise Unexpected(f"event stream: {self.stream.status}")

    def close(self):
        if self.stream:
            self.stream.close()
        if self.conn:
            self.conn.close()


class Stream(threading.Thread):
    """An open page's event stream; records every event."""

    def __init__(self, person):
        super().__init__(daemon=True)
        self.p = person
        self.events = []
        self.status = None
        self.opened = threading.Event()
        self.closing = False
        self.ended_early = False

    def run(self):
        p = self.p
        try:
            self.sock = socket.create_connection(("127.0.0.1", p.port), timeout=None)
            self.sock.sendall((f"GET /api/events HTTP/1.1\r\nHost: 127.0.0.1:{p.port}\r\nCookie: {p.cookie}\r\n"
                               f"X-Forwarded-For: {p.ip}\r\nX-Forwarded-Proto: https\r\n\r\n").encode())
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = self.sock.recv(65536)
                if not chunk:
                    raise EOFError
                buf += chunk
            head, buf = buf.split(b"\r\n\r\n", 1)
            self.status = int(head.split(b" ", 2)[1])
            self.opened.set()
            while True:
                while b"\n\n" not in buf:
                    chunk = self.sock.recv(65536)
                    if not chunk:
                        raise EOFError
                    buf += chunk
                block, buf = buf.split(b"\n\n", 1)
                f = dict(line.split(": ", 1) for line in block.decode().splitlines() if ": " in line and not line.startswith(":"))
                if "event" in f:
                    self.events.append((f["event"], json.loads(f.get("data") or "null"), time.monotonic()))
                    p.stats.count(f"event {f['event']}")
        except (OSError, EOFError, ValueError):
            if not self.closing:
                self.ended_early = True
        finally:
            self.opened.set()

    def kinds(self):
        return {k for k, _, _ in self.events}

    def close(self):
        self.closing = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
            self.sock.close()
        except (OSError, AttributeError):
            pass


# ---- the server ------------------------------------------------------------------------------


class ScaleBase(unittest.TestCase):
    maxDiff = None

    def serve(self, **kw):
        self.tmp = tempdir()
        self.addCleanup(self.tmp.cleanup)
        self.stats = Stats()
        cfg = make_config(self.tmp.name, proxy=True, trusted_proxies=["127.0.0.1"], max_connections=1024,
                          fetch_interval=3, **kw)
        self.cfg = cfg
        # Errors the server logs anywhere (a traceback in a request, the git loop) fail the test.
        self.errors = []
        test = self

        class Catch(logging.Handler):
            def emit(self, record):
                if record.levelno >= logging.ERROR:
                    test.errors.append(self.format(record))

        h = Catch()
        lg = logging.getLogger("docs-editor")
        lg.addHandler(h)
        self.addCleanup(lg.removeHandler, h)
        quiet = lg.level, lg.propagate
        lg.setLevel(logging.WARNING)  # thousands of request lines would drown the report
        self.addCleanup(lambda: (lg.setLevel(quiet[0]), setattr(lg, "propagate", quiet[1])))
        return cfg

    def start(self, cfg, *a, **kw):
        self.run_ = Running(cfg, *a, **kw).__enter__()
        self.addCleanup(self.run_.__exit__)
        self.addCleanup(self.run_.app.gitsvc.stop)
        self.app = self.run_.app
        return self.run_

    def person(self, n, name):
        return Person(self.run_.port, f"198.18.{n // 250}.{n % 250 + 1}", self.stats, name)

    def register(self, n, login):
        p = self.person(n, login)
        body = p.post("/api/register", {"invite": self.app.accounts.create_invite(), "login": login, "name": login.title(),
                                        "email": f"{login}@example.com", "method": "key"})
        p.after_login(body)
        return p

    def seed(self, repo, folders, per_folder, extra=None):
        """Pages in folders, each linking to the next one in its folder; a shared folder for pairs."""
        w = os.path.join(self.tmp.name, "seed-work")
        git("clone", "-q", repo, w)
        git("checkout", "-q", "-B", "main", cwd=w)
        rnd = random.Random(1)
        paths = []
        for f in range(folders):
            d = os.path.join(w, f"area-{f:03}")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "README.md"), "wb") as fh:
                fh.write(f"# Area {f}\n\nPages about area {f}.\n".encode())
            for i in range(per_folder):
                nxt = f"page-{(i + 1) % per_folder:03}.md"
                with open(os.path.join(d, f"page-{i:03}.md"), "wb") as fh:
                    fh.write(page(f"Area {f} page {i}", [(f"page {(i + 1) % per_folder}", nxt)], rnd=rnd))
                paths.append(f"area-{f:03}/page-{i:03}.md")
            with open(os.path.join(d, "diagram.png"), "wb") as fh:
                fh.write(PNG)
        for path, data in (extra or {}).items():
            os.makedirs(os.path.dirname(os.path.join(w, path)), exist_ok=True)
            with open(os.path.join(w, path), "wb") as fh:
                fh.write(data)
        git("add", "-A", cwd=w)
        subprocess.run(["git", "-c", "user.name=seed", "-c", "user.email=seed@example.com", "commit", "-q", "-m", "seed"], cwd=w, check=True)
        git("push", "-q", "origin", "HEAD:refs/heads/main", cwd=w)
        return paths

    def crowd(self, jobs, timeout):
        """Run (who, fn) jobs at once; a job's exception is a failure of the whole test."""
        def wrap(who, fn):
            try:
                fn()
            except Exception as e:  # noqa: BLE001 - every failure is reported, with who and what
                self.stats.fail(who, f"{e.__class__.__name__}: {e}")

        threads = [threading.Thread(target=wrap, args=job, daemon=True, name=job[0]) for job in jobs]
        for t in threads:
            t.start()
        end = time.monotonic() + timeout
        for t in threads:
            t.join(max(0, end - time.monotonic()))
        stuck = [t.name for t in threads if t.is_alive()]
        if stuck:
            self.stats.fail("crowd", f"still running after {timeout} s: {', '.join(stuck[:10])}")

    def _guard(self, who, fn, *a):
        try:
            fn(*a)
        except Exception as e:  # noqa: BLE001 - every failure is reported, with who and what
            self.stats.fail(who, f"{e.__class__.__name__}: {e}")

    def assert_healthy(self):
        self.assertEqual(self.stats.failures, [], "workflows failed")
        self.assertEqual(self.stats.server_errors(), {}, "5xx answers")
        self.assertEqual(self.errors, [], "errors in the server log")

    def assert_at_rest(self, people):
        for p in people:
            p.close()
        srv = self.run_.srv
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if srv.slots._value == self.cfg.max_connections and srv.stream_slots._value == self.cfg.max_connections:
                break
            time.sleep(0.1)
        self.assertEqual((srv.slots._value, srv.stream_slots._value), (self.cfg.max_connections, self.cfg.max_connections),
                         "every connection gave its slot back")

    def fsck(self, repo):
        p = subprocess.run(["git", "--git-dir" if repo.endswith(".git") else "-C", repo, "fsck", "--no-progress"],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, f"git fsck {repo}: {p.stdout}{p.stderr}")


# ---- a working day ---------------------------------------------------------------------------


class WorkingDayTest(ScaleBase):
    """A team edits, reorganises, imports, resolves conflicts and publishes at the same time,
    while others read. Afterwards: nothing lost, nothing leaked, nothing broken."""

    def test_a_working_day(self):
        S = SIZES
        cfg = self.serve()
        self.start(cfg)
        hosted = cfg.hosted_repo
        shared = {f"shared/topic-{i}.md": f"# Topic {i}\n\nStatus: draft\n\nOwner: nobody yet.\n\nThe rest stays.\n".encode()
                  for i in range(S["pairs"])}
        paths = self.seed(hosted, S["folders"], S["per_folder"], shared)
        n_ed = S["editors"]
        assert n_ed >= 2 * S["pairs"] + 2

        t0 = time.monotonic()
        editors = [None] * n_ed

        def join(i):
            p = self.register(i, f"ed{i:03}")
            entries = p.get("/api/fs/tree")["entries"]  # the working copy is made now
            if sum(1 for e in entries if e["p"].endswith(".md")) < len(paths):
                raise Unexpected(f"only {len(entries)} entries in the tree")
            p.get("/api/site/nav")
            p.get("/api/git/status")
            p.open_stream()
            editors[i] = p

        self.crowd([(f"ed{i:03}", lambda i=i: join(i)) for i in range(n_ed)], 600)
        self.assert_healthy()
        joined = time.monotonic() - t0
        readers = [self.register(n_ed + i, f"rd{i:03}") for i in range(S["readers"])]

        lock = threading.Lock()
        pending = {}  # marker → owner, while it is only in the owner's draft
        published = []  # (path, text) that must be on main at the end, in publish order
        publishes = collections.Counter()
        done = threading.Event()
        rnd_seed = random.Random(7)

        def publish(p, title):
            st, out = p.retrying("POST", "/api/git/publish", {"title": title})
            if st != 200:
                raise Unexpected(f"unexpected conflicts while publishing: {out.get('conflicts')}")
            if out.get("published"):
                with lock:
                    publishes[p.name] += 1
            s = out["status"]
            if (s["branch"], s["pending"]) != ("main", 0):
                raise Unexpected(f"after publishing: branch {s['branch']}, {s['pending']} pending")
            return out

        def update_if_behind(p):
            s = p.get("/api/git/status")
            if s.get("behind"):
                st, out = p.retrying("POST", "/api/git/update")
                if st != 200:
                    raise Unexpected(f"unexpected conflicts on update: {out.get('conflicts')}")
                p.stats.count("updates")

        own = {i: [x for n, x in enumerate(paths) if n % n_ed == i] for i in range(n_ed)}

        def writer(i):
            p, rnd = editors[i], random.Random(i)
            mine = own[i][: max(1, len(own[i]) // 2)]
            for rnd_no in range(S["rounds"]):
                update_if_behind(p)
                marker = f"zq{p.name}r{rnd_no}x"
                for path in rnd.sample(mine, min(3, len(mine))):
                    text = p.read(path).decode()
                    p.post("/api/presence", {"pid": f"{p.name}tab0001", "path": path})
                    with lock:
                        pending[marker] = p.name
                    for k in range(3):  # autosave while typing
                        text += f"\n{marker} line {k} {rnd.choice(WORDS)}\n"
                        p.save(path, text.encode())
                    if p.read(path).decode() != text:
                        raise Unexpected(f"{path} reads back differently")
                    with lock:
                        published.append((path, text))
                    p.get("/api/site/search?q=" + quote(rnd.choice(WORDS)))
                    p.get("/api/site/page?path=" + quote(path))
                p.post("/api/git/commit")
                pre = p.post("/api/git/publish/preview")
                if not pre.get("files"):
                    raise Unexpected("nothing to publish in the preview")
                with lock:
                    pending.pop(marker, None)  # from now on others may see it
                publish(p, f"Round {rnd_no} by {p.name}")
                time.sleep(rnd.uniform(0, 0.5))

        def pair(a_i, b_i, k):
            a, b = editors[a_i], editors[b_i]
            path = f"shared/topic-{k}.md"
            ready, first_done = threading.Barrier(2), threading.Event()
            result = {}

            def side(p, who, first):
                text = p.read(path).decode()
                p.post("/api/presence", {"pid": f"{p.name}tab0001", "path": path})
                p.save(path, text.replace("Owner: nobody yet.", f"Owner: {who}.").encode())
                p.post("/api/git/commit")
                ready.wait(60)
                for _ in range(20):  # changes go out at most once a second
                    people = p.post("/api/presence", {"pid": f"{p.name}tab0001", "path": path})["people"]
                    if any(x.get("name") == (b if first else a).name.title() for x in people):
                        break
                    time.sleep(0.5)
                else:
                    result["presence"] = f"{p.name} doesn't see the other person on {path}: {people}"
                if first:
                    try:
                        publish(p, f"{who} owns topic {k}")
                        result["first"] = True
                    finally:
                        first_done.set()
                    return
                first_done.wait(300)
                if not result.get("first"):
                    return  # the first one's failure is reported already
                st, out = p.retrying("POST", "/api/git/publish", {"title": f"{who} owns topic {k}"})
                if st != 409 or out.get("conflicts") != [path]:
                    raise Unexpected(f"expected a conflict on {path}, got {st} {out.get('conflicts')}")
                merged = text.replace("Owner: nobody yet.", f"Owner: {a.name} and {who}.")
                for attempt in range(10):  # a busy main can move while resolving: look again
                    st, res = p.call("POST", "/api/git/resolve", {"ours": out["ours"], "theirs": out["theirs"],
                                                                 "choices": {path: {"content": merged}}}, ok=(200, 409))
                    if st == 200:
                        break
                    p.stats.count("resolve looked at again")
                    if res.get("conflicts") == []:  # someone else's change made it moot? not here
                        raise Unexpected("the conflict vanished")
                    if res.get("conflicts"):
                        out = res
                else:
                    raise Unexpected("could not resolve")
                publish(p, f"{a.name} and {who} own topic {k}")
                with lock:
                    published.append((path, merged))

            ta = threading.Thread(target=lambda: self._guard(a.name, side, a, a.name, True), daemon=True)
            ta.start()
            self._guard(b.name, side, b, b.name, False)
            ta.join(600)
            if "presence" in result:
                raise Unexpected(result["presence"])

        def reorganiser(i):
            p = editors[i]
            update_if_behind(p)
            spare = own[i][len(own[i]) // 2:][:3]
            if not spare:
                return
            folder = f"team-{p.name}"
            p.post("/api/fs/mkdir", {"path": folder})
            moved = []
            for src in spare:
                dst = f"{folder}/{src.replace('/', '-')}"
                out = p.post("/api/fs/move", {"from": src, "to": dst})
                moved.append((src, dst, out["relinked"]))
            p.post("/api/fs/move", {"from": folder, "to": folder + "-renamed"})
            gone = f"{folder}-renamed/{moved[-1][1].split('/', 1)[1]}"
            p.post("/api/fs/remove", {"path": gone})
            tree = {e["p"] for e in p.get("/api/fs/tree")["entries"]}
            for src, dst, _ in moved[:-1]:
                if src in tree or dst.replace(folder, folder + "-renamed", 1) not in tree:
                    raise Unexpected(f"{src} didn't move")
            publish(p, f"Reorganise {p.name}'s pages")
            with lock:
                for src, dst, _ in moved[:-1]:
                    published.append(("moved", (src, dst.replace(folder, folder + "-renamed", 1))))
                published.append(("removed", gone))

        def importer(i):
            p = editors[i]
            base = f"import-{p.name}"
            n = S["imported"]
            for k in range(n):
                sub = f"{base}/part-{k // 25:02}"
                if k % 25 == 0:
                    p.post("/api/fs/mkdir", {"path": sub})
                    p.save(f"{sub}/figure.png", PNG)
                p.save(f"{sub}/doc-{k:04}.md", page(f"Imported {k}", [("figure", "figure.png")], f"\nimported-{k}\n"))
            publish(p, f"Import {n} pages")
            with lock:
                published.append(("count", (base, n)))

        leaks = []

        def reader(p):
            rnd = random.Random(p.name)
            while not done.is_set():
                nav = p.get("/api/site/nav")
                pages = [x for x in nav.get("pages", {})] or paths
                path = rnd.choice(pages)
                p.call("GET", "/api/site/page?path=" + quote(path), ok=(200, 404))  # moved meanwhile: 404 is fine
                p.call("GET", "/api/site/history?path=" + quote(path), ok=(200, 404))
                with lock:
                    snapshot = list(pending.items())
                if snapshot:
                    marker, owner = rnd.choice(snapshot)
                    hits = p.get("/api/site/search?q=" + marker)["results"]
                    with lock:
                        if hits and pending.get(marker) == owner:
                            leaks.append(f"{p.name} found {owner}'s unpublished {marker}")
                p.get("/api/site/search?q=" + quote(" ".join(rnd.sample(WORDS, 2))))
                p.call("GET", "/api/site/raw?path=" + quote(rnd.choice(paths).rsplit("/", 1)[0] + "/diagram.png"), raw=True, ok=(200, 404))
                if rnd.random() < 0.2:
                    update_if_behind(p)

        jobs = []
        n_pairs = S["pairs"]
        for k in range(n_pairs):
            jobs.append((f"pair{k}", lambda k=k: pair(2 * k, 2 * k + 1, k)))
        rest = list(range(2 * n_pairs, n_ed))
        jobs.append((f"import-{rest[0]}", lambda: importer(rest[0])))
        for i in rest[1:]:
            jobs.append((f"write-{i}", lambda i=i: writer(i)))
            if i % 5 == 1:
                jobs.append((f"reorg-{i}", lambda i=i: reorganiser_after_writer(i)))

        writers_done = {i: threading.Event() for i in rest}

        def reorganiser_after_writer(i):
            writers_done[i].wait(1200)  # one person, one thing at a time
            reorganiser(i)

        def wrapped_writer(i):
            try:
                writer(i)
            finally:
                writers_done[i].set()

        jobs = [(n, (lambda i=int(n.split("-")[1]): wrapped_writer(i)) if n.startswith("write-") else f) for n, f in jobs]
        reader_threads = [threading.Thread(target=self._guard, args=(r.name, reader, r), daemon=True) for r in readers]
        t1 = time.monotonic()
        for t in reader_threads:
            t.start()
        self.crowd(jobs, 1800)
        done.set()
        for t in reader_threads:
            t.join(120)
        worked = time.monotonic() - t1

        # ---- private drafts never cross over ----
        secrets = {}
        for p in editors:
            secrets[p.name] = f"secret{p.name}{rnd_seed.randrange(10**9)}"
            p.save(f"private/{p.name}.md", f"# Private {p.name}\n\n{secrets[p.name]}\n".encode())
        def look(p):
            tree = {e["p"] for e in p.get("/api/fs/tree")["entries"]}
            for other, secret in secrets.items():
                hits = p.get("/api/site/search?q=" + secret)["results"]
                path = f"private/{other}.md"
                if other == p.name:
                    if not (hits and hits[0]["draft"]) or path not in tree:
                        leaks.append(f"{p.name} can't find their own draft")
                    continue
                if hits or path in tree:
                    leaks.append(f"{p.name} sees {other}'s private draft")
                if p.call("GET", "/api/fs/file?path=" + quote(path), ok=(200, 404), raw=True)[0] != 404:
                    leaks.append(f"{p.name} can read {other}'s private draft")
                if p.call("GET", "/api/site/page?path=" + quote(path), ok=(200, 404))[0] != 404:
                    leaks.append(f"{p.name} can view {other}'s private draft")
        self.crowd([(p.name, lambda p=p: look(p)) for p in editors[: min(10, n_ed)]], 600)

        report = self.stats.report(f"A working day: {n_ed} editors, {len(readers)} readers, {len(paths)} pages "
                                   f"(joined in {joined:.1f} s)", worked)
        self.assert_healthy()
        self.assertEqual(leaks, [], "drafts crossed over")

        # ---- nothing lost: main has every published edit ----
        work = os.path.join(self.tmp.name, "check")
        git("clone", "-q", hosted, work)
        moves = dict(x[1] for x in published if x[0] == "moved")
        for kind, what in published:
            if kind == "moved":
                src, dst = what
                self.assertFalse(os.path.exists(os.path.join(work, src)), f"{src} still there")
                self.assertTrue(os.path.exists(os.path.join(work, dst)), f"{dst} missing")
            elif kind == "removed":
                self.assertFalse(os.path.exists(os.path.join(work, what)), f"{what} not removed")
            elif kind == "count":
                base, n = what
                found = subprocess.run(["git", "ls-files", base], cwd=work, capture_output=True, text=True).stdout.split()
                self.assertEqual(sum(1 for f in found if f.endswith(".md")), n + (n + 24) // 25, f"{base} pages (and a README per new folder)")
        last = {}
        for kind, text in published:
            if kind not in ("moved", "removed", "count"):
                last[kind] = text
        lost = []
        for path, text in last.items():
            path = moves.get(path, path)
            if not os.path.exists(os.path.join(work, path)):
                lost.append(f"{path}: missing")
                continue
            with open(os.path.join(work, path)) as f:
                got = f.read()
            # Others' relinks may have changed links near the top; everything typed must be there.
            typed = [ln for ln in text.splitlines() if ln.startswith(("zq", "Owner:"))]
            missing = [ln for ln in typed if ln not in got.splitlines()]
            if missing:
                lost.append(f"{path}: {missing[:2]}")
        self.assertEqual(lost, [], "published edits missing from main")
        for p in editors:
            self.assertFalse(os.path.exists(os.path.join(work, "private", f"{p.name}.md")), "a private draft reached main")
        commits = int(git("rev-list", "--count", "main", cwd=work))
        self.assertGreaterEqual(commits, sum(publishes.values()) + 1, "one squash commit per publish")

        # ---- the event streams stayed open and told people things ----
        streams = [p.stream for p in editors]
        self.assertEqual([p.name for p in editors if p.stream.ended_early], [], "streams that ended early")
        told = sum(1 for s in streams if "upstream" in s.kinds() or "status" in s.kinds())
        self.assertGreaterEqual(told, len(streams) * 0.8, "most people heard about upstream changes")

        self.fsck(hosted)
        for p in editors[:5]:
            self.fsck(self.app.gitsvc.repo(p.account).work)
        self.assert_at_rest(editors + readers)

        # Loose bounds: a laptop running every client too. The report has the real numbers.
        for label, limit in (("GET /api/fs/file", 2), ("PUT /api/fs/file", 3), ("GET /api/site/page", 3), ("GET /api/site/search", 5)):
            self.assertLess(self.stats.p95(label), limit, f"{label} p95\n{report}")



# ---- a large repository ----------------------------------------------------------------------


class LargeRepoTest(ScaleBase):
    def test_a_large_repository(self):
        S = SIZES
        cfg = self.serve()
        self.start(cfg)
        per = 100
        folders = max(1, S["big_repo"] // per)
        paths = self.seed(cfg.hosted_repo, folders, per, {"deep/" + "/".join(f"level-{d}" for d in range(12)) + "/leaf.md": b"# Leaf\n\nfarthestleaf\n"})
        ed = self.register(0, "big")

        t = time.monotonic()
        entries = ed.get("/api/fs/tree")["entries"]
        first = time.monotonic() - t
        self.assertGreaterEqual(sum(1 for e in entries if e["p"].endswith(".md") and not e["p"].startswith(".")), len(paths) + folders + 1)
        nav = ed.get("/api/site/nav")
        self.assertGreaterEqual(len(nav["pages"]), len(paths))
        hits = ed.get("/api/site/search?q=farthestleaf")["results"]
        self.assertEqual([h["path"] for h in hits], ["deep/" + "/".join(f"level-{d}" for d in range(12)) + "/leaf.md"])
        self.assertEqual(len(ed.get("/api/site/search?q=install")["results"]), 50, "results are capped")
        ed.get("/api/site/page?path=" + quote(paths[-1]))
        ed.get("/api/site/history?path=" + quote(paths[-1]))
        export = ed.get("/api/site/export")
        self.assertGreaterEqual(len(export["pages"]), len(paths))

        # A move rewrites the links to it, however large the repository.
        src = "area-000/page-001.md"
        out = ed.post("/api/fs/move", {"from": src, "to": "area-000/renamed.md"})
        self.assertIn("area-000/page-000.md", out["relinked"], f"links to a moved page are rewritten ({len(paths)} pages)")
        self.assertIn(b"(renamed.md)", ed.read("area-000/page-000.md"))

        # A big page: saved, read back, found.
        big = ("# Big\n\n" + "\n".join(f"line {k} " + " ".join(WORDS) for k in range(25000)) + "\nneedleinbig\n").encode()[: 4 << 20]
        big = big.rsplit(b"\n", 1)[0] + b"\nneedleinbig\n"
        ed.save("big.md", big)
        self.assertEqual(ed.read("big.md"), big)
        ed.post("/api/git/commit")

        # Many readers at once.
        people = [self.register(i + 1, f"rd{i:03}") for i in range(S["crowd"])]

        def browse(p):
            rnd = random.Random(p.name)
            p.get("/api/fs/tree")
            end = time.monotonic() + 15
            while time.monotonic() < end:
                p.get("/api/site/nav")
                p.get("/api/site/page?path=" + quote(rnd.choice(paths[2:])))
                p.get("/api/site/search?q=" + quote(rnd.choice(WORDS)))

        t = time.monotonic()
        self.crowd([(p.name, lambda p=p: browse(p)) for p in people], 600)
        took = time.monotonic() - t
        self.stats.report(f"A large repository: {len(paths)} pages in {folders} folders; first open {first:.1f} s; "
                          f"then {len(people)} readers at once", took)
        self.assert_healthy()
        self.assert_at_rest([ed] + people)


# ---- many viewers, pull requests -------------------------------------------------------------


class SafeGitHub(FakeGitHub):
    """The fake host, safe to call from many threads."""

    def __init__(self, *a):
        super().__init__(*a)
        self.lock = threading.RLock()

    def get(self, url, headers):
        with self.lock:
            return super().get(url, headers)

    def send(self, method, url, headers, data):
        with self.lock:
            return super().send(method, url, headers, data)


class ViewersTest(ScaleBase):
    """Many people only reading (no write access on the host) while editors publish pull requests."""

    def test_many_viewers_while_editors_publish(self):
        S = SIZES
        people = {f"token-e{i:03}": (100 + i, f"writer{i}", "editor") for i in range(S["pr_editors"])}
        people.update({f"token-v{i:03}": (200 + i, f"viewer{i}", "viewer") for i in range(S["viewers"])})
        self.serve()  # the temporary folder and the log watch; the config is this one:
        bare = bare_repo_with_users(self.tmp.name)
        host = SafeGitHub(people, bare)
        cfg = make_config(self.tmp.name, kind="github", upstream_url=bare, api_url="https://api.github.test", proxy=True,
                          trusted_proxies=["127.0.0.1"], max_connections=1024, fetch_interval=1)
        self.cfg = cfg
        self.start(cfg, host.get, mirror_host="github.test", send=host.send)
        paths = self.seed(bare, 5, 20)

        def login(n, token):
            p = self.person(n, token)
            body = p.post("/api/login/token", {"token": token})
            if body.get("register"):
                body = p.post("/api/register/token", {"ticket": body["ticket"], "name": token, "email": f"{token}@example.com"})
            p.after_login(body)
            return p

        editors = [login(i, f"token-e{i:03}") for i in range(S["pr_editors"])]
        viewers = [login(100 + i, f"token-v{i:03}") for i in range(S["viewers"])]
        lock = threading.Lock()
        unpublished, live = {}, set()
        problems = []
        stop = threading.Event()

        def edit(i):
            p = editors[i]
            p.open_stream()
            for r in range(2):
                marker = f"prmark{i}r{r}"
                path = f"news/{p.name}-{r}.md"
                with lock:
                    unpublished[marker] = path
                p.save(path, f"# News {i}.{r}\n\n{marker}\n".encode())
                p.post("/api/git/commit")
                with lock:
                    unpublished.pop(marker)
                st, out = p.retrying("POST", "/api/git/publish", {"title": f"News {i}.{r}"})
                if st != 200 or not out.get("published"):
                    raise Unexpected(f"publish: {st} {out}")
                with lock:
                    live.add((marker, path))

        def view(p):
            rnd = random.Random(p.name)
            while not stop.is_set():
                p.get("/api/site/nav")
                p.get("/api/site/page?path=" + quote(rnd.choice(paths)))
                with lock:
                    snap = list(unpublished)
                for m in snap[:2]:
                    if p.get("/api/site/search?q=" + m)["results"]:
                        with lock:
                            if m in unpublished:
                                problems.append(f"{p.name} saw the unpublished {m}")
                if rnd.random() < 0.1:
                    st, _ = p.call("PUT", "/api/fs/file?path=x.md", b"# x\n", ok=(403,))
                    st, _ = p.call("POST", "/api/git/publish", {}, ok=(403,))

        vt = [threading.Thread(target=self._guard, args=(v.name, view, v), daemon=True) for v in viewers]
        t = time.monotonic()
        for th in vt:
            th.start()
        self.crowd([(e.name, lambda i=i: edit(i)) for i, e in enumerate(editors)], 900)
        stop.set()  # one thing at a time per person (they share a connection)
        for th in vt:
            th.join(60)

        # Every viewer sees every published page soon after (their mirror is refreshed as they read).
        def caught_up(p):
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if all(p.get("/api/site/search?q=" + m)["results"] for m, _ in live):
                    return
                time.sleep(0.5)
            raise Unexpected("never saw every published page")

        self.crowd([(v.name, lambda v=v: caught_up(v)) for v in viewers], 300)
        self.stats.report(f"Viewers: {len(viewers)} reading while {len(editors)} editors publish pull requests", time.monotonic() - t)
        self.assert_healthy()
        self.assertEqual(problems, [])
        self.assertEqual(len(live), 2 * len(editors))
        self.assertEqual(sum(1 for pr in host.prs.values() if pr["merged"]), 2 * len(editors))
        self.assert_at_rest(editors + viewers)


if __name__ == "__main__":
    unittest.main()
