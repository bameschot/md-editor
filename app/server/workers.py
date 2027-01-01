"""Several workers: the server as more than one process (server.workers), to use more than one core
of a Python that runs one thread at a time (the GIL).

    supervisor          opens the port, starts the workers, starts one again that ended, stops them
      worker 0 … N-1    each a whole server (App, Server), and all of them on the one port

Every account belongs to one worker (owner_of): only that one touches the account's working copy, and
only there are its drafts, event streams, presence and host token in memory, exactly as with one
process. A connection arrives at any worker. That one does the TLS and the HTTP, reads the whole
request, sees from the session whose it is, and asks the owner (Crew.serve). Logins and registrations,
which are nobody's yet, all go to worker 0: the attempts of an address are counted in one place.

Nobody may ever get someone else's answer. So:
- a request between workers has a socket pair of its own, made for it and closed after it. Nothing is
  reused, and nothing of two requests ever shares a channel;
- the owner takes nobody's word for who is asking: it looks the session up from the cookie again, and
  refuses if that is another account than the sender found, or one that isn't its own;
- an answer repeats the request's random number and names the account it was made for. One that doesn't
  fit is dropped, whatever is in it, and logged as critical;
- the parts that open an account's files and streams check whose they are once more (`mine`);
- one server at a time uses a data folder (claim_data), and all of its workers run the same program: one
  started again after the files were updated ends at once, and the server with it.

The socket pairs travel through one inbox per worker, which the supervisor made: there is no path or
port another program could connect to. The inboxes, the port and the lock on the data folder outlive a
worker, so what arrives while it is started again waits for it.
"""

import dataclasses
import hashlib
import http.client
import json
import logging
import mmap
import os
import secrets
import select
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections import deque
from urllib.parse import parse_qs

from . import util
from .config import Config
from .events import LAST, QUEUE, Subscription, encode
from .httpserver import HTTPError, Request, Response
from .locks import FileLock

log = logging.getLogger("docs-editor")
audit = logging.getLogger("docs-editor.audit")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOGIN_WORKER = 0
LOGIN_PATHS = ("/api/login/", "/api/register")  # as in App.handle: these need no session
ANSWER_WAIT = 900  # seconds for an answer: publishing to a slow git host takes a while
TELL_WAIT = 5  # seconds for another worker to say it heard
ASK_WAIT = 30  # seconds for a request to arrive whole at its owner (a worker sends it in one go)
MAX_HEAD = 1 << 20  # bytes of a message's JSON part
REPORT_WAIT = 2  # seconds for another worker's report for the dashboard
SHARE_EVERY = 1  # seconds between telling the other workers who is here, at the least
SHARE_AGAIN = 30  # and at the most: well within presence.EXPIRE
CRASHES, WITHIN = 5, 60  # so many workers ending within so many seconds: something is wrong for good
READY_WAIT = 120
CHANGED = 3  # a worker's exit code: the program on the disk isn't the one the others run


def available() -> bool:
    """Whether this system can hand sockets between processes (Windows can't, from Python)."""
    return os.name == "posix" and hasattr(socket, "send_fds")


def owner_of(account: str, workers: int) -> int:
    """The worker an account belongs to: the same everywhere, for as long as the server runs."""
    return int.from_bytes(hashlib.sha256(account.encode()).digest()[:8], "big") % workers


class Mixup(Exception):
    """Something arrived that belongs to another request, account or worker."""


# ---- messages: a length, that much JSON, and the bytes it announces ("size") ----------------------


def _read(sock, n: int) -> bytes:
    out = bytearray()
    while len(out) < n:
        chunk = sock.recv(min(n - len(out), 1 << 20))
        if not chunk:
            raise EOFError
        out += chunk
    return bytes(out)


def send_message(sock, head: dict, body: bytes = b"") -> None:
    data = json.dumps({**head, "size": len(body)}).encode()
    sock.sendall(struct.pack("!I", len(data)) + data)
    if body:
        sock.sendall(body)


def read_message(sock) -> tuple[dict, bytes]:
    n, = struct.unpack("!I", _read(sock, 4))
    if n > MAX_HEAD:
        raise ValueError("message too long")
    head = json.loads(_read(sock, n))
    return head, _read(sock, head["size"])


# ---- an open page whose connection another worker has --------------------------------------------


class LinkSubscription(Subscription):
    """The owner's side of an event stream: events are written into the stream's own socket right
    where they are published, so it needs no thread here."""

    def __init__(self, account: str, sock, stream):
        super().__init__(account)
        self.sock = sock
        self.stream = stream  # the app's EventStream
        self.heard = time.monotonic()  # when it last had something
        self.over = False
        self._lock = threading.Lock()
        self._held = []  # what is published before the first look is sent. None: nothing is held any more

    def put(self, kind: str, data) -> None:
        self.write(encode(kind, data), kind in LAST)

    end = put

    def write(self, chunk: bytes, last: bool = False) -> None:
        with self._lock:
            if self._held is None:
                self._send(chunk, last)
            elif len(self._held) < QUEUE:
                self._held.append((chunk, last))
            else:
                self.lost = True

    def begin(self, chunks) -> None:
        """Send the first look ((bytes, whether more follows) each), then what came meanwhile."""
        for chunk, more in chunks:
            self.sock.sendall(chunk)
            if not more:
                self.stop()
                return
        with self._lock:
            self.sock.setblocking(False)  # from here on nobody who publishes waits for a page
            held, self._held = self._held, None
            if self.lost:
                self._stop()
            for chunk, last in held:
                self._send(chunk, last)

    def _send(self, chunk: bytes, last: bool) -> None:
        if self.over:
            return
        try:
            whole = self.sock.send(chunk) == len(chunk)
        except OSError:  # full (a page that doesn't read) or gone
            whole = False
        self.heard = time.monotonic()
        if last or not whole:  # half an event is no event to the browser: the page connects again
            self._stop()

    def stop(self) -> None:
        with self._lock:
            self._stop()

    def _stop(self) -> None:
        self.over = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # what was sent still arrives
        except OSError:
            pass


class LinkStream:
    """The other side: what the owner writes goes on to the page as it is, until either ends."""

    def __init__(self, sock, gone, check: float):
        self.sock = sock
        self.gone = gone
        sock.settimeout(check)

    def __iter__(self):
        while True:
            try:
                chunk = self.sock.recv(65536)
            except TimeoutError:
                if self.gone():
                    return
                continue
            except OSError:
                return
            if not chunk:
                return
            yield chunk

    def close(self) -> None:
        self.sock.close()


# ---- one worker's part --------------------------------------------------------------------------


class Crew:
    """What a worker needs of the others: passing requests on, answering theirs, telling them."""

    def __init__(self, app, index: int, inbox, outboxes):
        self.app = app
        self.index = index
        self.inbox = inbox  # its own, to read
        self.outboxes = outboxes  # everyone's, to write to
        self.n = len(outboxes)
        self.stopped = threading.Event()
        self._links: set[LinkSubscription] = set()
        self._lock = threading.Lock()
        self._news = threading.Event()  # who is here may have changed
        self._asking: dict[int, tuple] = {}  # worker -> (thread, where its report goes): see reports()
        self._all_again = False  # another worker started and knows nobody yet
        app.crew = self
        app.set_mine(self.mine)
        app.auth.on_drop = lambda account: self.tell_owner(account, "drop")
        app.on_forget = lambda account: self.tell_owner(account, "forget")
        app.presence.on_news = self._news.set

    def mine(self, account: str) -> bool:
        return owner_of(account, self.n) == self.index

    def start(self) -> None:
        for name, fn in (("inbox", self._read_inbox), ("streams", self._keep_streams), ("who-is-here", self._share_presence)):
            threading.Thread(target=fn, name=name, daemon=True).start()

    def stop(self) -> None:
        self.stopped.set()
        self._news.set()

    # ---- asking ----------------------------------------------------------------------------------

    def serve(self, req, head: bool = False) -> Response:
        """The answer to a request, from the worker whose it is."""
        if self.app.nobodys(req):
            return self.app.handle(req)
        session = self.app.session_of(req)
        account = session.account if session else None
        if req.path.startswith(LOGIN_PATHS):
            to = LOGIN_WORKER
        else:
            to = owner_of(account, self.n) if account else self.index
        if to == self.index:
            return self.app.handle(req, session)
        return self._ask(to, account, req, head)

    def _ask(self, to: int, account: str | None, req, head: bool) -> Response:
        number, sock = secrets.token_hex(16), None
        try:
            sock = self._link(to)
            sock.settimeout(ANSWER_WAIT)
            send_message(sock, {"do": "request", "to": to, "of": self.n, "number": number, "account": account, "method": req.method, "head": head,
                                "path": req.path, "query": req.query, "headers": req.headers.items(), "client": req.client}, req.body)
            answer, body = read_message(sock)
            self._check(answer, to, number, account)
            req.who = answer["account"] or "-"
            stream = None
            if answer["stream"]:
                stream, sock = LinkStream(sock, req.gone, self.app.event_check), None
            return Response(answer["status"], body, headers=[tuple(h) for h in answer["headers"]], stream=stream, typed=True)
        except Mixup as e:
            audit.critical("dropped an answer that was not for its request: %s", e)
            return Response.json({"error": "internal error"}, 500)
        except (OSError, EOFError) as e:  # it ended while it had the request, or doesn't answer
            log.error("worker %d did not answer %s %s: %s", to, req.method, req.path, e.__class__.__name__)
            return Response.json({"error": "the server is restarting; try again in a moment"}, 503, [("Retry-After", "2")])
        finally:
            if sock is not None:
                sock.close()

    @staticmethod
    def _check(answer: dict, worker: int, number: str, account: str | None) -> None:
        if answer.get("number") != number:
            raise Mixup("another request's number")
        if answer.get("from") != worker:
            raise Mixup(f"from worker {answer.get('from')}, not {worker}")
        if answer.get("account") not in (None, account):  # None: it found no session, so it is about nobody
            raise Mixup(f"made for {answer.get('account')}, asked by {account}")

    def _link(self, to: int):
        """A new socket pair: one end is returned, the other is in worker `to`'s inbox."""
        mine, theirs = socket.socketpair()
        try:
            socket.send_fds(self.outboxes[to], [b"link"], [theirs.fileno()])
        except BaseException:
            mine.close()
            raise
        finally:
            theirs.close()
        return mine

    def tell(self, to: int, what: str, **data) -> bool:
        """Tell another worker something, and wait until it has done it."""
        try:
            with self._link(to) as sock:
                sock.settimeout(TELL_WAIT)
                number = secrets.token_hex(16)
                send_message(sock, {"do": what, "to": to, "of": self.n, "from": self.index, "number": number, **data})
                answer, _ = read_message(sock)
                self._check(answer, to, number, None)
                return True
        except (OSError, EOFError, Mixup) as e:
            if not self.stopped.is_set():
                log.warning("worker %d was not told (%s): %s", to, what, e.__class__.__name__)
            return False

    def tell_owner(self, account: str, what: str) -> None:
        if not self.mine(account):
            self.tell(owner_of(account, self.n), what, account=account)

    def reports(self) -> dict[int, dict | None]:
        """Every other worker's report for the dashboard (Dashboard.report). None: it didn't answer in time."""
        with self._lock:
            for w in self._others():
                if w not in self._asking or not self._asking[w][0].is_alive():  # else one still waits: for that one's
                    got = []
                    self._asking[w] = (threading.Thread(target=self._ask_report, args=(w, got), name="report", daemon=True), got)
                    self._asking[w][0].start()
            asking = dict(self._asking)
        end = time.monotonic() + REPORT_WAIT
        for t, _ in asking.values():
            t.join(max(0, end - time.monotonic()))
        return {w: got[0] if got else None for w, (_, got) in asking.items()}

    def _ask_report(self, to: int, got: list) -> None:
        try:
            with self._link(to) as sock:
                sock.settimeout(REPORT_WAIT)
                number = secrets.token_hex(16)
                send_message(sock, {"do": "report", "to": to, "of": self.n, "number": number})
                answer, body = read_message(sock)
                self._check(answer, to, number, None)
                got.append(json.loads(body))
        except (OSError, EOFError, ValueError, Mixup) as e:
            log.warning("worker %d gave no report: %s", to, e.__class__.__name__)

    # ---- answering --------------------------------------------------------------------------------

    def _read_inbox(self) -> None:
        # Closed when git is started, like all the server's files (see gitrun): from the first moment.
        flag = getattr(socket, "MSG_CMSG_CLOEXEC", 0)
        while not self.stopped.is_set():
            try:
                _, fds, _, _ = socket.recv_fds(self.inbox, 16, 1, flag)
            except OSError as e:
                if not self.stopped.is_set():
                    log.error("the worker's inbox: %s", e.__class__.__name__)
                    time.sleep(0.1)
                continue
            for fd in fds:
                if not flag:
                    os.set_inheritable(fd, False)
                sock = socket.socket(fileno=fd)
                try:
                    threading.Thread(target=self._answer_link, args=(sock,), daemon=True).start()
                except RuntimeError:  # no room for another thread: who asked hears that it closed
                    sock.close()

    def _answer_link(self, sock) -> None:
        kept = False
        try:
            sock.settimeout(ASK_WAIT)
            head, body = read_message(sock)
            if head.get("to") != self.index or head.get("of") != self.n:
                raise Mixup(f"a message for worker {head.get('to')} of {head.get('of')}")
            sock.settimeout(ANSWER_WAIT)
            if head["do"] == "request":
                kept = self._answer(sock, head, body)
            elif head["do"] == "report":
                send_message(sock, {"number": head["number"], "from": self.index, "account": None}, json.dumps(self.app.dashboard.report()).encode())
            else:
                self._hear(head)
                send_message(sock, {"number": head["number"], "from": self.index, "account": None})
        except Mixup as e:
            audit.critical("refused a request between workers: %s", e)
        except (OSError, EOFError):
            pass  # who asked is gone
        except Exception:
            log.error("a request between workers failed:\n%s", traceback.format_exc(limit=8))
        finally:
            if not kept:
                sock.close()

    def _answer(self, sock, head: dict, body: bytes) -> bool:
        """Answer another worker's request. Whether the socket is kept (it became an event stream)."""
        headers = http.client.HTTPMessage()
        for k, v in head["headers"]:
            headers[k] = v
        req = Request(head["method"], head["path"], head["query"], headers, body, head["client"])
        # From the cookie, not from what the other worker says: that only has to agree.
        session = self.app.session_of(req)
        if session and session.account != head["account"]:
            raise Mixup(f"sent as {head['account']}, with the session of {session.account}")
        try:
            resp = self.app.handle(req, session)
        except HTTPError as e:
            resp = Response.json({"error": e.message or "error"}, e.status)
        except Exception:
            log.error("error handling %s %s:\n%s", req.method, req.path, traceback.format_exc(limit=8))
            resp = Response.json({"error": "internal error"}, 500)
        stream = resp.events if not head["head"] else None
        if resp.stream is not None:
            resp.stream.close()  # the one for a connection of this worker's own
        send_message(sock, {"number": head["number"], "from": self.index, "account": req.session.account if req.session else None,
                            "status": resp.status, "headers": resp.headers, "stream": stream is not None}, resp.body)
        if stream is None:
            return False
        sub = LinkSubscription(stream.account, sock, stream)
        with self._lock:
            self._links.add(sub)
        self.app.events.subscribe(stream.account, sub)
        try:
            sub.begin(stream.first())
        except (OSError, Exception) as e:
            if not isinstance(e, OSError):
                log.error("an event stream failed: %s", e.__class__.__name__)
            sub.stop()
        return True  # _keep_streams closes it

    def _hear(self, head: dict) -> None:
        what = head["do"]
        if what == "drop":
            self.app.auth.drop_token(head["account"])
        elif what == "forget":
            self.app.auth.drop_token(head["account"])
            self.app.forget(head["account"])
        elif what == "people":
            self.app.presence.hear(head["from"], [tuple(p) for p in head["people"]])
        elif what == "hello":
            self._all_again = True
            self._news.set()
        else:
            raise Mixup(f"an unknown message {what!r}")

    # ---- in the background --------------------------------------------------------------------------

    def _keep_streams(self) -> None:
        """For all streams at once what each connection's thread does for its own: notice pages that
        went away, and on a quiet one look at the session again and say something."""
        while not self.stopped.wait(self.app.event_check):
            try:
                self.look_at_streams()
            except Exception:
                log.exception("event streams")

    def look_at_streams(self) -> None:
        with self._lock:
            links = list(self._links)
        poll = select.poll()
        by_fd = {}
        for sub in links:
            by_fd[sub.sock.fileno()] = sub
            poll.register(sub.sock, select.POLLIN)  # the other side never writes: readable means closed
        gone = {by_fd[fd] for fd, _ in poll.poll(0)} if links else set()
        for sub in links:
            if sub in gone or sub.over:
                sub.stop()
                self.app.events.unsubscribe(sub)
                with self._lock:
                    self._links.discard(sub)
                sub.sock.close()
            elif time.monotonic() - sub.heard >= self.app.event_ping:
                try:
                    chunk, more = sub.stream.beat()
                except Exception as e:
                    log.error("an event stream failed: %s", e.__class__.__name__)
                    sub.stop()
                    continue
                sub.write(chunk, not more)

    def _share_presence(self) -> None:
        """Each worker knows its own people. The others hear the list when it changes, and every
        SHARE_AGAIN seconds: whoever is not heard from for longer is forgotten there."""
        told, at = [], float("-inf")
        for w in self._others():
            self.tell(w, "hello")
        while not self.stopped.is_set():
            self._news.wait(self.app.presence.RECHECK)
            self._news.clear()
            if self.stopped.is_set():
                return
            try:
                people = self.app.presence.own_people()
                if people != told or self._all_again or (people and time.monotonic() - at >= SHARE_AGAIN):
                    self._all_again = False
                    heard = [self.tell(w, "people", people=people) for w in self._others()]
                    told, at = people if all(heard) else None, time.monotonic()
            except Exception as e:
                log.warning("telling who is here failed: %s", e.__class__.__name__)
            self.stopped.wait(SHARE_EVERY)

    def _others(self):
        return [w for w in range(self.n) if w != self.index]


# ---- numbers all workers share -----------------------------------------------------------------------


class SharedNumbers:
    """A few whole numbers in memory that every worker sees: users.Mirror's, about the shared mirror,
    and what the supervisor notes about the processes, for the dashboard."""

    SIZE = 4096
    BOSS, WORKERS = 8, 16  # where those are: its pid and start; and for each worker 4

    def __init__(self, fd: int):
        self._map = mmap.mmap(fd, self.SIZE)
        self._cells = memoryview(self._map).cast("q")

    def __getitem__(self, i: int) -> int:
        return self._cells[i]

    def __setitem__(self, i: int, v: int) -> None:
        self._cells[i] = v

    def note_boss(self) -> None:
        self[self.BOSS], self[self.BOSS + 1] = os.getpid(), util.now()

    def note_worker(self, i: int, pid: int) -> None:
        at = self.WORKERS + 4 * i
        self[at + 2] += bool(self[at])  # not the first: started again
        self[at], self[at + 1] = pid, util.now()

    def process(self, i: int | None) -> dict:
        """The supervisor's (None) or a worker's."""
        if i is None:
            return {"pid": self[self.BOSS], "started": self[self.BOSS + 1]}
        at = self.WORKERS + 4 * i
        return {"pid": self[at], "started": self[at + 1], "restarts": self[at + 2]}


# ---- the supervisor --------------------------------------------------------------------------------


def claim_data(cfg) -> FileLock:
    """One server at a time on a data folder: two would each keep their own idea of what is in it."""
    util.ensure_dir(cfg.data_dir)
    util.ensure_dir(os.path.join(cfg.data_dir, "locks"))
    lock = FileLock(cfg.lock_path("server"))
    if not lock.acquire(timeout=5):  # one that is just stopping may take a moment
        raise SystemExit(f"another server is running on the data folder {cfg.data_dir}: stop it first")
    return lock


def open_port(cfg) -> list:
    """The listening sockets, one per worker. On Linux each has its own and the system deals new
    connections out evenly; elsewhere they share one."""
    v6 = ":" in cfg.bind

    def listen(port, several):
        s = socket.socket(socket.AF_INET6 if v6 else socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if several:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            if cfg.bind == "::" and hasattr(socket, "IPV6_V6ONLY"):
                try:
                    s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
                except OSError:
                    pass
            s.bind((cfg.bind, port))
            s.listen(128)
            return s
        except BaseException:
            s.close()
            raise

    first = listen(cfg.port, False)  # alone: fails if anything else listens there
    if not sys.platform.startswith("linux"):
        return [first] * cfg.workers
    port = first.getsockname()[1]
    first.close()
    return [listen(port, True) for _ in range(cfg.workers)]


def program() -> str:
    """Which version of the server's code is on the disk."""
    h = hashlib.sha256()
    here = os.path.dirname(os.path.abspath(__file__))
    for name in sorted(n for n in os.listdir(here) if n.endswith(".py")):
        with open(os.path.join(here, name), "rb") as f:
            h.update(name.encode() + b"\0" + hashlib.sha256(f.read()).digest())
    return h.hexdigest()


BOOT = "import sys; sys.path.insert(0, sys.argv[1]); from app.server.workers import work; work(int(sys.argv[2]))"


class Supervisor:
    """Starts the workers and keeps them running. It has one thread and no part in any request."""

    def __init__(self, cfg, lock: FileLock):
        self.cfg = cfg
        self.lock = lock
        self.ports = open_port(cfg)
        self.port = self.ports[0].getsockname()[1]
        self.boxes = [socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM) for _ in range(cfg.workers)]
        for _, outbox in self.boxes:
            outbox.settimeout(ASK_WAIT)  # a full inbox: wait for room, but not for ever
        # Memory without a name where the system has that; else a file without one.
        self.shared = open(os.memfd_create("docs-editor"), "r+b") if hasattr(os, "memfd_create") else tempfile.TemporaryFile()
        self.shared.truncate(SharedNumbers.SIZE)
        self.program = program()
        self.numbers = SharedNumbers(self.shared.fileno())
        self.numbers.note_boss()
        self.procs: list = [None] * cfg.workers
        self.controls: list = [None] * cfg.workers
        self.ready: set[int] = set()
        self.crashes: deque = deque()

    def start(self) -> None:
        from .app import App

        App(self.cfg).tokens.upgrade()  # makes what is missing in the data folder, once, before there are several to do it
        for i in range(self.cfg.workers):
            self._spawn(i)

    def _spawn(self, i: int) -> None:
        ours, theirs = socket.socketpair()
        fds = {"port": self.ports[i].fileno(), "inbox": self.boxes[i][0].fileno(), "outboxes": [o.fileno() for _, o in self.boxes],
               "shared": self.shared.fileno(), "lock": self.lock.fileno()}
        give = [theirs.fileno(), fds["port"], fds["inbox"], *fds["outboxes"], fds["shared"]] + ([fds["lock"]] if fds["lock"] is not None else [])
        try:
            self.procs[i] = subprocess.Popen([sys.executable, "-P", "-c", BOOT, ROOT, str(theirs.fileno())], pass_fds=give, stdin=subprocess.DEVNULL)
        finally:
            theirs.close()
        self.controls[i] = ours
        self.numbers.note_worker(i, self.procs[i].pid)
        # The settings as this process read them: a file edited meanwhile must not give one worker others.
        send_message(ours, {"index": i, "fds": fds, "port": self.port, "program": self.program, "config": dataclasses.asdict(self.cfg)})

    def wait_ready(self) -> None:
        end = time.monotonic() + READY_WAIT
        while len(self.ready) < self.cfg.workers:
            if time.monotonic() > end:
                raise SystemExit("the workers did not start")
            self.look(1)

    def look(self, timeout: float) -> None:
        """Wait for something to happen to a worker, and see to it."""
        open_now = {c: i for i, c in enumerate(self.controls) if c is not None}
        for c in select.select(list(open_now), [], [], timeout)[0]:
            i = open_now[c]
            if c.recv(16):
                self.ready.add(i)
                continue
            # Closed: the worker ended (it may take a moment to be gone).
            c.close()
            self.controls[i] = None
            self.ready.discard(i)
            code = self._ended(self.procs[i])
            if code == CHANGED:
                raise SystemExit("the server's program files were changed while it ran: stopping, start it again")
            now = time.monotonic()
            self.crashes.append(now)
            while self.crashes[0] < now - WITHIN:
                self.crashes.popleft()
            if len(self.crashes) >= CRASHES:
                raise SystemExit(f"the workers keep ending (the last one with {code}): giving up")
            log.error("worker %d ended (%s): starting it again", i, code)
            self.numbers[0] = time.monotonic_ns()  # it may have been fetching: nobody trusts what they remember of the mirror
            self._spawn(i)

    @staticmethod
    def _ended(proc) -> int:
        try:
            return proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
            return proc.wait()

    def signal(self, signum) -> None:
        for p in self.procs:
            if p is not None and p.poll() is None:
                p.send_signal(signum)

    def stop(self) -> None:
        """All at once, and as long as it takes: they commit what is waiting."""
        self.signal(signal.SIGTERM)
        for p in self.procs:
            if p is not None:
                p.wait()
        for s in [*set(self.ports), *(s for box in self.boxes for s in box), *(c for c in self.controls if c is not None)]:
            s.close()
        self.shared.close()
        self.controls = [None] * self.cfg.workers


def work(control_fd: int) -> None:
    """A worker process: everything it needs arrives on its control socket, which also ties it to the
    supervisor: when that is gone, however it went, the worker stops as it does when told to."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl-C reaches the whole group: the supervisor sees to it
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, signal.SIG_IGN)  # until serving
    from .app import App
    from .cli import run, setup_logging
    from .gitrun import keep_files_private
    from .httpserver import Server, ssl_context

    os.umask(0o077)
    keep_files_private()
    control = socket.socket(fileno=control_fd)
    given, _ = read_message(control)
    if program() != given["program"]:  # updated under a running server, and then a worker ended
        sys.exit(CHANGED)
    cfg, fds, index = Config(**given["config"]), given["fds"], given["index"]
    setup_logging(cfg.log_level, cfg.log_format)
    app = App(cfg, shared=SharedNumbers(fds["shared"]))
    app.port = given["port"]
    crew = Crew(app, index, socket.socket(fileno=fds["inbox"]), [socket.socket(fileno=fd) for fd in fds["outboxes"]])
    for box in crew.outboxes:
        box.settimeout(ASK_WAIT)
    ctx = ssl_context(cfg.tls_cert, cfg.tls_key) if cfg.tls else None
    srv = Server((cfg.bind, given["port"]), app, ctx, -(-cfg.max_connections // cfg.workers), sock=socket.socket(fileno=fds["port"]))

    def tied():
        try:
            while control.recv(16):
                pass
        except OSError:
            pass
        os.kill(os.getpid(), signal.SIGTERM)

    def ready():
        crew.start()
        threading.Thread(target=tied, name="supervisor", daemon=True).start()
        control.sendall(b"ready")

    try:
        run(cfg, app, srv, ready, housekeeping=index == LOGIN_WORKER)
    finally:
        crew.stop()
