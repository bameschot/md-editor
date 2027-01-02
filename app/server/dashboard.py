"""The admin dashboard: GET /admin/, a page that shows how the server, its workers and the editors
are doing, and changes nothing.

- Off until `admin dashboard-password` made a password (HTTP basic auth, user "admin"). It is random
  (256 bits), so its SHA-256 is all that is kept and checking it costs nothing; it opens this page
  only, and no login of an editor opens it.
- Each worker reports on its own people (report), from what it has in memory: looking starts no git
  command and walks no folder. The worker that got the request asks the others (Crew.reports) and
  puts it together. One that doesn't answer in time is shown as such, without its people.
- Nothing in it says what anyone writes: no page names or text, no commit or error messages (git's
  can name both), no addresses, sessions or tokens. Counts, times and states only.
"""

import base64
import bisect
import collections
import datetime
import hashlib
import hmac
import json
import logging
import math
import os
import platform
import secrets
import shutil
import ssl
import sys
import threading
import time

from . import util
from .httpserver import HTTPError, Response

audit = logging.getLogger("docs-editor.audit")

USER = "admin"
PATH = "/admin"
SLOT, SLOTS = 5, 12  # the counts are of the last minute, in parts of 5 seconds
BOUNDS = [1, 2, 3, 5, 7, 10, 15, 20, 30, 50, 70, 100, 150, 200, 300, 500, 700, 1000, 1500, 2000, 3000, 5000, 10000, 30000]  # ms
STORED_FOR = 30  # seconds what is on the disk about someone who isn't here is remembered


class Password:
    """data/secrets/dashboard.json. Read for every request: a new password counts at once, for all workers."""

    def __init__(self, secrets_dir: str):
        self.path = os.path.join(secrets_dir, "dashboard.json")

    def create(self) -> str:
        password = secrets.token_urlsafe(32)
        util.write_json(self.path, {"hash": self._hash(password), "created": util.now()})
        return password

    def off(self) -> bool:
        was = self.on()
        util.remove(self.path)
        return was

    def on(self) -> bool:
        return bool(self._stored())

    def _stored(self) -> str:
        h = _json(self.path).get("hash")
        return h if isinstance(h, str) and len(h) == 64 else ""

    @staticmethod
    def _hash(password: str) -> str:
        return hashlib.sha256(password.encode("utf-8")).hexdigest()

    def check(self, header: str) -> bool:
        """An Authorization header's value."""
        kind, _, value = header.partition(" ")
        stored = self._stored()
        if not stored or kind.lower() != "basic" or len(value) > 1000:
            return False
        try:
            user, _, password = base64.b64decode(value.strip(), validate=True).decode("utf-8").partition(":")
        except ValueError:
            return False
        right = hmac.compare_digest(self._hash(password), stored)
        return hmac.compare_digest(user.encode(), USER.encode()) and right


class Meter:
    """What a worker did in the last minute: requests, how long their answers took to make, and CPU."""

    def __init__(self):
        self.began = time.monotonic()
        self._lock = threading.Lock()
        self._slots = collections.deque(maxlen=SLOTS)  # [number, requests, errors, counts per BOUNDS]
        self._cpu = collections.deque(maxlen=64)  # (when, this process's seconds, its git processes')
        self.sample()

    def count(self, seconds: float, error: bool) -> None:
        at = int(time.monotonic() / SLOT)
        i = bisect.bisect_left(BOUNDS, seconds * 1000)
        with self._lock:
            if not self._slots or self._slots[-1][0] != at:
                self._slots.append([at, 0, 0, [0] * (len(BOUNDS) + 1)])
            s = self._slots[-1]
            s[1] += 1
            s[2] += error
            s[3][i] += 1

    def sample(self) -> None:
        """Called every few seconds (GitService.on_tick)."""
        t = os.times()
        now = time.monotonic()
        with self._lock:
            while self._cpu and self._cpu[0][0] < now - 60:
                self._cpu.popleft()
            self._cpu.append((now, t.user + t.system, t.children_user + t.children_system))

    def last_minute(self) -> dict:
        self.sample()
        now = time.monotonic()
        with self._lock:
            slots = [s for s in self._slots if s[0] > now / SLOT - SLOTS]
            n, errors = sum(s[1] for s in slots), sum(s[2] for s in slots)
            counts = [sum(c) for c in zip(*(s[3] for s in slots))]
            (t0, own0, git0), (t1, own1, git1) = self._cpu[0], self._cpu[-1]
        over = max(1.0, min(now - self.began, (SLOTS - 1) * SLOT + now % SLOT))
        long = t1 - t0
        return {
            "requests_s": round(n / over, 1),
            "errors": errors,
            "p95_ms": self._within(counts, n, 0.95),
            "cpu": round((own1 - own0) / long, 3) if long >= 1 else None,  # cores
            "cpu_git": round((git1 - git0) / long, 3) if long >= 1 else None,
        }

    @staticmethod
    def _within(counts: list[int], n: int, part: float) -> int | None:
        """That part of the answers took at most so many ms (the bounds': precise enough)."""
        seen, want = 0, math.ceil(n * part)
        for c, bound in zip(counts, BOUNDS):
            seen += c
            if n and seen >= want:
                return bound
        return BOUNDS[-1] if n else None


def memory_of(pid: int) -> int | None:
    """Bytes of memory a process holds. Only where the system says so in a file (Linux)."""
    try:
        with open(f"/proc/{pid}/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return None


def certificate_ends(path: str) -> int | None:
    """When the first certificate in a PEM file expires (the standard library has no public function
    for it). Certificate -> its first part -> version, number, algorithm, issuer, then the two dates."""

    def item(b, i):  # (tag, where its content starts, where it ends)
        tag, n, i = b[i], b[i + 1], i + 2
        if n & 0x80:
            k = n & 0x7F
            n, i = int.from_bytes(b[i:i + k], "big"), i + k
        return tag, i, i + n

    try:
        with open(path, encoding="ascii", errors="replace") as f:
            pem = f.read()
        end = "-----END CERTIFICATE-----"
        der = ssl.PEM_cert_to_DER_cert(pem[pem.index("-----BEGIN CERTIFICATE-----"):pem.index(end) + len(end)] + "\n")
        i = item(der, item(der, 0)[1])[1]
        if der[i] == 0xA0:  # the version, which may be left out
            i = item(der, i)[2]
        for _ in range(3):
            i = item(der, i)[2]
        _, first, _ = item(der, i)
        tag, a, b = item(der, item(der, first)[2])
        text = der[a:b].decode("ascii")
        if tag == 0x17:  # two digits for the year: 1950 to 2049
            text = ("19" if text[:2] >= "50" else "20") + text
        return int(datetime.datetime.strptime(text, "%Y%m%d%H%M%SZ").replace(tzinfo=datetime.UTC).timestamp())
    except (OSError, ValueError, IndexError):
        return None


def _json(path: str) -> dict:
    try:
        d = util.read_json(path)
    except (OSError, ValueError):  # damaged: as if it weren't there
        d = None
    return d if isinstance(d, dict) else {}


def _at(v) -> int | None:
    return int(v) if isinstance(v, (int, float)) and v > 0 else None


class Dashboard:
    def __init__(self, app, limit):
        self.app = app
        self.cfg = app.cfg
        self.password = Password(app.cfg.secrets_dir)
        self.limit = limit  # of wrong passwords, per address
        self.meter = Meter()
        self.connections = lambda: (0, 0)  # set by the Server: requests in progress, event streams
        self.began = util.now()
        self.names = {}  # account -> its session's name and login, of who was here since the server started
        self._stored = {}  # account -> (when read, its git.json)
        self._certificate = (None, None)

    @staticmethod
    def wants(path: str) -> bool:
        return path == PATH or path.startswith(PATH + "/")

    # ---- the request ------------------------------------------------------------------------

    def serve(self, req) -> Response:
        """Any worker answers, for all of them. No session is looked at: an editor's opens nothing here."""
        if self.cfg.mode != "server" or not self.password.on():
            raise HTTPError(404, "not found")
        if req.method != "GET":
            return Response.json({"error": "the dashboard only shows"}, 405, [("Allow", "GET, HEAD")])
        if req.path == PATH:  # with the slash, the browser sends the password for /admin/ only
            return Response.redirect(PATH + "/")
        header = req.headers.get("Authorization") or ""
        if not self.password.check(header):
            if header:
                # Guessing 256 bits is hopeless: the limit is for the log. It never keeps the right one out.
                if not self.limit.hit(req.client):
                    return Response.json({"error": "too many attempts; wait a minute"}, 429, [("Retry-After", "60")])
                audit.warning("dashboard: wrong password from %s", req.client)
            return Response.json({"error": "the dashboard's password is needed"}, 401, [("WWW-Authenticate", 'Basic realm="Docs editor dashboard", charset="UTF-8"')])
        if req.path == PATH + "/":
            audit.info("dashboard opened from %s", req.client)
            return self.app.static("admin.html", "text/html; charset=utf-8")
        if req.path == PATH + "/status":
            resp = Response.json(self.status())
            resp.quiet = True  # every few seconds, from every open dashboard
            return resp
        raise HTTPError(404, "not found")

    # ---- all of it ------------------------------------------------------------------------------

    def status(self) -> dict:
        crew = self.app.crew
        reports = {crew.index: self.report(), **crew.reports()} if crew else {0: self.report()}
        known = getattr(self.app.mirror.numbers, "process", lambda i: None)  # what the supervisor noted
        workers, editors, git = [], [], []
        for i in sorted(reports):
            r, p = reports[i], known(i) or {}
            w = {"index": i, "restarts": p.get("restarts", 0), "restarted": p.get("started") if p.get("restarts") else None}
            if r is None:
                w.update(answers=False, pid=p.get("pid"), memory=memory_of(p["pid"]) if p.get("pid") else None)
            else:
                w.update(r["worker"], answers=True)
                editors += [{**e, "worker": i} for e in r["editors"]]
                git += [{**g, "worker": i} for g in r["git"]]
            workers.append(w)
        boss = known(None)
        cfg, m = self.cfg, self.app.mirror
        try:
            disk = shutil.disk_usage(cfg.data_dir)
        except OSError:
            disk = None
        return {
            "now": util.now(),
            "server": {
                "started": boss["started"] if boss else self.began,
                "supervisor": {"pid": boss["pid"], "memory": memory_of(boss["pid"])} if boss else None,
                "python": platform.python_version(),
                "gil": getattr(sys, "_is_gil_enabled", lambda: True)(),
                "system": platform.system(),
                "cores": os.cpu_count(),
                "load": round(os.getloadavg()[0], 2) if hasattr(os, "getloadavg") else None,
                "disk_free": disk.free if disk else None,
                "disk_total": disk.total if disk else None,
                "certificate_ends": self.certificate(),
                "client_secret_ends": util.day(cfg.client_secret_expires) if cfg.client_secret_expires else None,
                "fetched": _at(m.last_fetch),
                "fetch_tried": _at(m.last_try),
                "kind": cfg.kind,
                "workers": cfg.workers,
                "max_connections": cfg.max_connections,
                "commit_interval": cfg.commit_interval,
                "fetch_interval": cfg.fetch_interval,
                "quota": cfg.quota_mb << 20,
            },
            "workers": workers,
            "editors": editors,
            "git": sorted(git, key=lambda g: -g["seconds"]),
        }

    def certificate(self) -> int | None:
        if not self.cfg.tls:
            return None
        try:
            stamp = os.stat(self.cfg.tls_cert).st_mtime_ns
        except OSError:
            return None
        if self._certificate[0] != stamp:
            self._certificate = (stamp, certificate_ends(self.cfg.tls_cert))
        return self._certificate[1]

    # ---- this worker's part ------------------------------------------------------------------------

    def report(self) -> dict:
        svc = self.app.gitsvc
        streams = self.app.events.counts()
        requests, _ = self.connections()
        accounts = set(self.app.auth.registered_accounts()) | set(streams) | set(svc.repos)
        names = {u.account: {"name": u.name, "login": u.login} for u in self.app.mirror.remembered()} | self.names
        editors = [self._editor(a, streams.get(a, 0), names) for a in sorted(accounts) if self.app.mine(a)]
        return {
            "worker": {
                "pid": os.getpid(),
                "started": self.began,
                "memory": memory_of(os.getpid()),
                "threads": threading.active_count(),
                "editors": len(editors),
                "online": sum(1 for e in editors if e["pages"]),
                "pages": sum(streams.values()),
                "in_progress": requests,
                "git_waiting": sum(1 for r in list(svc.repos.values()) if r.queued),
                **self.meter.last_minute(),
            },
            "editors": editors,
            "git": [{"command": c, "account": self._whose(where), "seconds": round(time.monotonic() - since, 1)}
                    for c, where, since in list(self.app.git.running.values())],
        }

    def _editor(self, account: str, pages: int, names: dict) -> dict:
        svc = self.app.gitsvc
        r = svc.repos.get(account)
        if r:
            self._stored.pop(account, None)
            ident, login, last, backup, pr = r.identity, r.login, r.last_commit, r.backup, r.pr
            # What the open pages count from (UserRepo._saved). "some": how many was not asked since.
            version, unsaved = r._unsaved
            waiting = (version is r.lock.git_version and len(unsaved) or "some") if r.first_change else 0 if r.looked else None
            since = _at(r.first_change)
        else:
            d = self._on_disk(account)
            drafts = d.get("drafts") if isinstance(d.get("drafts"), dict) else {}
            draft = drafts.get(d.get("branch")) if isinstance(d.get("branch"), str) else None
            draft = draft if isinstance(draft, dict) else {}
            ident, login, last, backup, pr = d.get("identity"), d.get("login"), d.get("last_commit"), draft.get("backup"), draft.get("pr")
            waiting = since = None  # not known: their copy was not looked at since the server started
        user = names.get(account) or {}
        return {
            "account": account,
            "name": str(ident[0] if isinstance(ident, list) and ident else user.get("name") or "")[:80],
            "login": str(login or user.get("login") or "")[:80],
            "pages": pages,
            "seen": _at(svc.active.get(account)),
            "waiting": waiting,
            "waiting_since": since,
            "publishing": bool(r and r.publishing),
            "committed": _at(last.get("at")) if isinstance(last, dict) else None,
            "backup": {"ok": backup.get("ok") is True, "at": _at(backup.get("at"))} if isinstance(backup, dict) and backup else None,
            "pull_request": str(pr["number"]) if isinstance(pr, dict) and str(pr.get("number", "")).isdigit() else None,
            "fetch_failed": bool(r and r.fetch_error),
            "token": r.token_state if r and self.cfg.token_host else None,
            "disk": self.app.quota.known(account),
        }

    def _on_disk(self, account: str) -> dict:
        """Of someone who wasn't here since the server started: what their copy's state file says."""
        now = time.monotonic()
        at, d = self._stored.get(account, (None, None))
        if at is None or now - at > STORED_FOR:
            d = _json(os.path.join(self.cfg.data_dir, "users", account, "git.json"))
            self._stored[account] = (now, d)
        return d

    def _whose(self, where: str) -> str | None:
        """The account in whose folder a git command runs. None: the server's own (the mirror)."""
        users = os.path.join(os.path.realpath(self.cfg.data_dir), "users") + os.sep
        path = os.path.realpath(where)
        return path[len(users):].split(os.sep, 1)[0] if path.startswith(users) else None

    def forget(self, account: str) -> None:
        self.names.pop(account, None)
        self._stored.pop(account, None)
