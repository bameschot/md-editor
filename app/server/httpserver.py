"""A hardened wrapper around the standard library's ThreadingHTTPServer.

Python documents http.server as not production-hardened, so this layer adds (S8):
- the TLS handshake runs in the connection's own thread, with a timeout, so a slow or silent
  client can't stall the accept loop;
- a cap on concurrent connections, with event streams counted apart (each open page holds one
  for as long as it is open), and idle keep-alive connections closed after a few seconds, so
  browsers holding connections open don't use the cap up;
- limits on URL, header and body sizes, no chunked request bodies, and one way only to say how long
  a body is: a proxy in front and this server must never disagree on where a request ends;
- time limits on a whole request (Inbound), so a client that sends a byte now and then can't hold
  a connection for as long as it likes;
- a large body is only kept in memory for someone who is logged in (App.may_send);
- Host checks against the configured names (DNS rebinding) and Origin checks on every request
  that changes state;
- security headers on every response, and request logs without query strings or bodies: one line
  per request with the client address, method, path, status and account id, nothing else (the
  query can hold a launch token; bodies hold page text, keys and tokens).
"""

import http.client
import io
import ipaddress
import json
import logging
import os
import re
import select
import socket
import ssl
import sys
import threading
import time
import traceback
from email import errors
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

log = logging.getLogger("docs-editor")

MAX_URL = 8192
LOGIN_PATHS = ("/api/login/", "/login/", "/api/register")  # these need no session, and are for one worker (workers.LOGIN_WORKER)
HEALTH = "/healthz"
HANDSHAKE_TIMEOUT = 10
KEEP_ALIVE_IDLE = 5  # seconds a kept-alive connection may wait for its next request
HEAD_TIME = 30  # seconds a request's line and headers may take, from their first byte
HEAD_SIZE = 80 << 10  # bytes they may have together (one line: 64 KiB, the standard library's limit)
SLOWEST = 20 << 10  # bytes a second: how slow a body or an answer may go, on top of STALL seconds
STALL = 30
CHUNK = 64 << 10
OPEN_BODY = 64 << 10  # the largest body kept in memory before anyone looked who sends it
OVERFLOW = 16  # connections past the cap that still get a 503 (the rest are dropped)
OVERFLOW_TIMEOUT = 5
BUSY = (b"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json; charset=utf-8\r\n"
        b"Retry-After: 5\r\nCache-Control: no-store\r\nConnection: close\r\nContent-Length: 47\r\n\r\n"
        b'{"error": "the server is busy; try again soon"}')
STATE_CHANGING = ("POST", "PUT", "PATCH", "DELETE")


class HTTPError(Exception):
    def __init__(self, status: int, message: str = "", data: dict | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.data = data or {}  # more about it, for the page


def parse_cookies(header: str) -> dict:
    """Each cookie on its own. (http.cookies gives up at the first one it finds odd, and another app
    on the same host name may well have set one.)"""
    out = {}
    for part in header.split(";"):
        name, eq, value = part.partition("=")
        if eq and name.strip():
            out[name.strip()] = value.strip().strip('"')
    return out


class Request:
    def __init__(self, method, path, query, headers, body, client):
        self.method = method
        self.path = path
        self.query = query
        self.headers = headers
        self.body = body
        self.client = client
        self.session = None
        self.who = None  # whose the answer is ("-": nobody's), when another worker made it
        self.gone = lambda: False  # whether the client hung up (set by the handler; for event streams)
        self.cookies = parse_cookies(headers.get("Cookie", ""))

    def arg(self, name: str) -> str | None:
        v = self.query.get(name)
        return v[0] if v else None

    def json(self) -> dict:
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            raise HTTPError(415, "send JSON")
        try:
            data = json.loads(self.body or b"{}")
            if b"\\ud" in self.body.lower() or b"\xed" in self.body:
                # Half a surrogate pair is no character: nothing could store, hash or send it back.
                json.dumps(data, ensure_ascii=False).encode("utf-8")  # a UnicodeEncodeError is a ValueError
        except (ValueError, RecursionError):  # RecursionError: thousands of brackets in each other
            raise HTTPError(400, "malformed JSON") from None
        if not isinstance(data, dict):
            raise HTTPError(400, "expected a JSON object")
        return data


class Response:
    def __init__(self, status=200, body=b"", content_type="text/plain; charset=utf-8", headers=None, stream=None, events=None, typed=False):
        """`typed`: `headers` has the content type already."""
        self.status = status
        self.body = body if isinstance(body, bytes) else body.encode("utf-8")
        self.quiet = False  # logged at level debug only
        self.headers = ([] if typed else [("Content-Type", content_type)]) + list(headers or [])
        self.stream = stream  # an iterator of byte chunks (Server-Sent Events); the connection closes after it
        self.events = events  # what the stream is made of (app.EventStream), for a connection another worker has

    @classmethod
    def json(cls, obj, status=200, headers=None):
        return cls(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", headers)

    @classmethod
    def redirect(cls, location: str, headers=None):
        return cls(303, b"", "text/plain; charset=utf-8", [("Location", location)] + list(headers or []))


class Slots(threading.BoundedSemaphore):
    def used(self) -> int:
        return self._initial_value - self._value


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

    def __init__(self, addr, app, ssl_ctx=None, max_connections=2000, sock=None):
        """`sock`: listen on this one, which is listening already (the workers' port)."""
        if ":" in addr[0]:
            self.address_family = socket.AF_INET6
        self.app = app
        self.ssl_ctx = ssl_ctx
        self.slots = Slots(max_connections)
        self.stream_slots = Slots(max_connections)
        app.dashboard.connections = lambda: (self.slots.used(), self.stream_slots.used())
        self.local = threading.local()  # per connection (one thread each): whether it became a stream
        self.overflow = threading.BoundedSemaphore(OVERFLOW)
        super().__init__(addr, Handler, bind_and_activate=sock is None)
        self.given = sock is not None
        if sock is not None:
            self.socket.close()
            self.socket = sock
            self.server_address = sock.getsockname()
            self.server_name, self.server_port = self.server_address[:2]
            sock.setblocking(False)  # where workers share it, another one may be quicker to accept

    def get_request(self):
        conn, addr = super().get_request()
        if self.given:
            conn.setblocking(True)
        return conn, addr

    def server_bind(self):
        if self.address_family == socket.AF_INET6 and self.server_address[0] == "::" and hasattr(socket, "IPV6_V6ONLY"):
            try:  # "::" means every address: IPv4 too, where the system allows it
                self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            except OSError:
                pass
        super().server_bind()

    def become_stream(self) -> bool:
        """Move this connection from the request slots to the stream slots. False: too many
        streams are open already."""
        if not self.stream_slots.acquire(blocking=False):
            return False
        self.local.stream = True
        self.slots.release()
        return True

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):  # too many connections
            if self.overflow.acquire(blocking=False):  # say so, from a small pool of its own
                threading.Thread(target=self._busy, args=(request,), daemon=True).start()
            else:  # past that too: drop it
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def _busy(self, request):
        """Answer 503 and close: read the request head first (closing with it unread can reset the
        connection before the answer arrives), all within OVERFLOW_TIMEOUT or so."""
        conn = request
        until = time.monotonic() + OVERFLOW_TIMEOUT
        try:
            request.settimeout(OVERFLOW_TIMEOUT)
            if self.ssl_ctx:
                conn = self.ssl_ctx.wrap_socket(request, server_side=True)
            head = b""
            while b"\r\n\r\n" not in head and len(head) < 16384 and time.monotonic() < until:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                head += chunk
            conn.sendall(BUSY)
        except (OSError, ssl.SSLError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass
            self.overflow.release()

    def process_request_thread(self, request, client_address):
        self.local.stream = False
        try:
            super().process_request_thread(request, client_address)
        finally:
            (self.stream_slots if self.local.stream else self.slots).release()

    def finish_request(self, request, client_address):
        if self.ssl_ctx:
            request.settimeout(HANDSHAKE_TIMEOUT)
            try:
                request = self.ssl_ctx.wrap_socket(request, server_side=True)
            except (ssl.SSLError, OSError):
                return
            try:
                self.RequestHandlerClass(request, client_address, self)
            finally:
                try:
                    request.close()
                except OSError:
                    pass
        else:
            self.RequestHandlerClass(request, client_address, self)

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionError, TimeoutError, ssl.SSLError)):
            return
        log.error("connection error: %s", exc.__class__.__name__)


def peer_address(client_address) -> str:
    """The client's IP address, for logs and the login rate limit."""
    return plain_address(client_address[0]) if isinstance(client_address, tuple) else "-"


def plain_address(ip: str) -> str:
    """An IPv4 address written as IPv6 (::ffff:a.b.c.d: a dual-stack socket's, or some proxies') as plain
    IPv4, so that one client has one address, and not all of them the same /64. Anything else as it is."""
    try:
        a = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return ip
    return str(a.ipv4_mapped) if getattr(a, "ipv4_mapped", None) else ip


def printable(path: str) -> str:
    """For the log: control characters, which could move the cursor or colour a terminal, spelled out."""
    return "".join(c if c.isprintable() else f"\\x{ord(c):02x}" for c in path)


class Inbound(io.RawIOBase):
    """What a client sends, within a time limit for all of it. (The socket's own timeout starts again
    with every byte that arrives.)"""

    def __init__(self, sock):
        self.sock = sock
        self.await_head(STALL)

    def readable(self) -> bool:
        return True

    def await_head(self, idle: float) -> None:
        """A request's line and headers: they begin within `idle` seconds."""
        self.until, self.then, self.room = time.monotonic() + idle, HEAD_TIME, HEAD_SIZE

    def await_body(self, n: int) -> None:
        self.until, self.then, self.room = time.monotonic() + STALL + n / SLOWEST, None, None

    def readinto(self, buf) -> int:
        if self.room is not None and self.room <= 0:
            raise http.client.LineTooLong("request head")  # answered with 431
        left = self.until - time.monotonic()
        if left <= 0:
            raise TimeoutError("the request took too long")
        self.sock.settimeout(min(left, STALL))
        n = self.sock.recv_into(buf)
        if self.room is not None:
            self.room -= n
        if self.then is not None:
            self.until, self.then = time.monotonic() + self.then, None
        return n


class Lines(io.BufferedReader):
    def readline(self, size=-1) -> bytes:
        """A line of a request's head. A carriage return inside one is refused: Python's header parser
        ends the line there, a proxy in front may not."""
        line = super().readline(size)
        if b"\r" in line.removesuffix(b"\n").removesuffix(b"\r"):
            raise http.client.HTTPException("a carriage return in a header")
        return line


def body_size(headers, method: str) -> int:
    """How long the body is. Said once and plainly, or the request is refused: read differently here
    than by a proxy in front, the rest of a body would be taken for the next request, which may be
    someone else's on that connection (request smuggling)."""
    if any(isinstance(d, (errors.MissingHeaderBodySeparatorDefect, errors.InvalidHeaderDefect, errors.FirstHeaderLineIsContinuationDefect))
           for d in headers.defects):
        raise HTTPError(400, "malformed headers")
    if len(headers.get_all("Host") or []) > 1:
        raise HTTPError(400, "more than one Host")
    if headers.get("Transfer-Encoding") is not None:
        raise HTTPError(411, "send a Content-Length")
    sizes = headers.get_all("Content-Length") or []
    if len(sizes) > 1 or (sizes and not re.fullmatch(r"[0-9]{1,18}", sizes[0].strip(" \t"))):
        raise HTTPError(400, "bad Content-Length")
    n = int(sizes[0]) if sizes else 0
    if n and method not in STATE_CHANGING:
        raise HTTPError(400, f"a {method} request has no body")
    return n


class Handler(BaseHTTPRequestHandler):
    server_version = "docs-editor"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = STALL  # socket timeout per connection
    # Headers and body are written apart; with Nagle's algorithm the body waits for the client's
    # delayed ACK, some 40 ms per small answer on a kept-alive connection.
    disable_nagle_algorithm = True

    def setup(self):
        super().setup()
        self.rfile.close()
        self.inbound = Inbound(self.connection)
        self.rfile = Lines(self.inbound)

    def log_message(self, fmt, *args):  # the default logs the full path, query and launch token included
        pass

    def handle(self):
        # As the standard library does, but between requests a connection may only sit idle for
        # KEEP_ALIVE_IDLE seconds; each request then gets its full time again (Inbound).
        self.close_connection = True
        idle = STALL
        while True:
            self.inbound.await_head(idle)
            try:
                self.handle_one_request()
            except http.client.HTTPException:  # in the request line; in the headers: a 431 from the standard library
                return
            if self.close_connection:
                return
            idle = KEEP_ALIVE_IDLE

    def do_GET(self):
        self._handle("GET")

    def do_HEAD(self):
        self._handle("HEAD")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")

    def do_DELETE(self):
        self._handle("DELETE")

    def do_PATCH(self):
        self._handle("PATCH")

    def _peer_gone(self) -> bool:
        """Whether the client closed the connection. An event stream's client sends nothing after
        its request, so anything readable is the end: EOF, or a TLS close_notify."""
        sock = self.connection
        try:
            if hasattr(select, "poll"):  # select() can't watch descriptors from 1024 up
                p = select.poll()
                p.register(sock, select.POLLIN)
                readable = p.poll(0)
            else:  # Windows
                readable, _, _ = select.select([sock], [], [], 0)
        except (OSError, ValueError):
            return True
        if not readable:
            return False
        if isinstance(sock, ssl.SSLSocket):
            return True
        try:
            return sock.recv(1, socket.MSG_PEEK) == b""
        except BlockingIOError:
            return False
        except OSError:
            return True

    def _read_body(self, n: int, keep: bool = True) -> bytes:
        """The request's body. `keep` False: read and dropped, so that the client hears the answer
        (one that is still sending when the connection closes may only see it break off)."""
        self.inbound.await_body(n)
        try:
            if keep:
                body = self.rfile.read(n)
                n -= len(body)
            else:
                body = b""
                while n and (some := self.rfile.read(min(n, CHUNK))):
                    n -= len(some)
        except TimeoutError:
            raise HTTPError(408, "the request took too long") from None
        except OSError:  # it hung up
            n = 1
        finally:
            self.connection.settimeout(self.timeout)
        if n:
            raise HTTPError(400, "incomplete body")
        return body

    def _write(self, data: bytes) -> None:
        """An answer's body, piece by piece: a slow client gets the time it needs, up to a point."""
        until = time.monotonic() + STALL + len(data) / SLOWEST
        for i in range(0, len(data), CHUNK):
            if time.monotonic() > until:
                raise TimeoutError("the client is too slow")
            self.wfile.write(data[i:i + CHUNK])

    def _handle(self, method):
        self.connection.settimeout(self.timeout)
        self.client_ip = peer_address(self.client_address)  # behind a proxy: the real client, once known
        app = self.server.app
        path = "?"
        req = began = None
        consumed = False  # a body left unread must not be parsed as the next request
        try:
            if len(self.path) > MAX_URL:
                raise HTTPError(414, "address too long")
            if self.request_version == "HTTP/0.9":  # without headers, so nothing here can answer it
                raise HTTPError(400, "send an HTTP/1.1 request")
            try:
                parts = urlsplit(self.path)
                query = parse_qs(parts.query, max_num_fields=50)
            except ValueError:  # too many fields, or brackets that make no host
                raise HTTPError(400, "bad address") from None
            path = parts.path
            if not path.startswith("/") or "\\" in path or "\0" in path:
                raise HTTPError(400, "bad path")
            size = body_size(self.headers, method)
            consumed = not size
            if path == HEALTH and method in ("GET", "HEAD"):
                # For load balancers and monitors, which often ask by IP address: no Host check,
                # no session, and nothing in the answer but whether the server is up.
                self._send(method, path, app.health(), app)
                return
            self.client_ip = app.real_client(self.client_ip, self.headers)
            app.check_host(self.headers.get("Host", ""))
            body = b""
            if method in STATE_CHANGING:
                app.check_origin(self.headers)
                if size > app.body_limit(method, path):
                    raise HTTPError(413, "request too large")
                keep = size <= OPEN_BODY or app.may_send(self.headers)
                body = self._read_body(size, keep) if size else b""
                consumed = True
                if not keep:
                    raise HTTPError(401, "not logged in")
            req = Request("GET" if method == "HEAD" else method, path, query, self.headers, body, self.client_ip)
            req.gone = self._peer_gone
            began = time.monotonic()
            resp = app.serve(req, method == "HEAD")
        except HTTPError as e:
            resp = app.refusal(e, method, path, self.headers)
            if not consumed or e.status in (400, 408, 411, 413, 414):
                self.close_connection = True
        except Exception:
            log.error("error handling %s %s:\n%s", method, printable(path), traceback.format_exc(limit=8))
            resp = app.refusal(HTTPError(500, "internal error"), method, path, self.headers)
            self.close_connection = not consumed
        if began is not None and not resp.quiet:
            app.dashboard.meter.count(time.monotonic() - began, resp.status >= 500)
        who = "-" if req is None else req.who or (req.session.account if req.session else "-")
        self._send(method, path, resp, app, who)

    def _send(self, method, path, resp, app, who="-"):
        ip = getattr(self, "client_ip", None) or peer_address(self.client_address)
        shown = printable(path)
        if resp.stream is not None and method != "HEAD" and not self.server.become_stream():
            if hasattr(resp.stream, "close"):
                resp.stream.close()
            resp = Response.json({"error": "too many open pages on this server; try again later"}, 503, [("Retry-After", "30")])
            self.close_connection = True
        try:
            self.send_response(resp.status)
            for k, v in app.security_headers(path):
                self.send_header(k, v)
            for k, v in resp.headers:
                self.send_header(k, v)
            if who != "-" and path.startswith("/api/"):
                # Whose answer this is: a page left open while someone else logged in, in the same
                # browser, sees the change and reloads instead of mixing the two accounts.
                self.send_header("X-Account", who)
            if resp.stream is not None:
                self.close_connection = True
                self.send_header("Connection", "close")
                self.end_headers()
                log.info("%s %s %s %s %s (stream)", ip, method, shown, resp.status, who)
                if method != "HEAD":
                    for chunk in resp.stream:
                        self.wfile.write(chunk)
                        self.wfile.flush()
                return
            if resp.status != 304:  # which has no body, and says nothing about the one the browser has
                self.send_header("Content-Length", str(len(resp.body)))
            self.end_headers()
            if method != "HEAD" and resp.status != 304:
                self._write(resp.body)
            log.log(logging.DEBUG if resp.quiet else logging.INFO, "%s %s %s %s %s", ip, method, shown, resp.status, who)
        except (ConnectionError, TimeoutError, ssl.SSLError):
            self.close_connection = True
        finally:
            if resp.stream is not None and hasattr(resp.stream, "close"):
                resp.stream.close()  # runs the stream's cleanup (unsubscribe) when the page went away


def ssl_context(cert: str, key: str) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert, key)
    return ctx


class CertReloader:
    """Picks up a renewed certificate without a restart: when the certificate or key file changes
    (looked at every `every` seconds), or at once on SIGHUP (`systemctl reload`). New connections
    get the new one; open ones keep theirs. A pair that doesn't load is logged and the one in use
    stays."""

    def __init__(self, server: Server, cert: str, key: str, every: float = 60):
        self.server, self.cert, self.key, self.every = server, cert, key, every
        self.stamp = self._stamp()
        self.wake = threading.Event()

    def _stamp(self):
        try:
            return tuple((st.st_mtime_ns, st.st_size, st.st_ino) for st in (os.stat(self.cert), os.stat(self.key)))
        except OSError:
            return None

    def check(self, force: bool = False) -> bool:
        stamp = self._stamp()
        if stamp is None or (stamp == self.stamp and not force):
            return False
        self.stamp = stamp  # a broken pair is reported once, not every minute
        try:
            ctx = ssl_context(self.cert, self.key)
        except (ssl.SSLError, OSError, ValueError) as e:
            log.error("the certificate in %s could not be loaded (%s): still using the previous one", self.cert, e.__class__.__name__)
            return False
        self.server.ssl_ctx = ctx
        log.info("certificate reloaded from %s", self.cert)
        return True

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            forced = self.wake.wait(self.every)
            self.wake.clear()
            if not stop.is_set():
                self.check(force=forced)
