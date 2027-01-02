"""The application: wiring, routes, cookies and the request-level security rules."""

import collections
import contextlib
import hmac
import html
import ipaddress
import hashlib
import json
import logging
import os
import posixpath
import re
import threading
import time
from urllib.parse import quote, unquote

from . import comments, config, mdindex, oauth, relink, util
from .accounts import Accounts
from .auth import Auth, AuthError, Started
from .dashboard import Dashboard
from . import events as sse
from .events import EventBus
from .files import IMAGE_TYPES, MAX_IMAGE, MAX_MD, TRASH, FileError, ext_of, image_type
from .gitcore import GitCoreError, GitService
from .gitrun import Git, GitError, LocalGit
from .hosts import HostError, adapter_for
from .httpserver import LOGIN_PATHS, HTTPError, Response, parse_cookies, plain_address
from .presence import MAX_PATH, Presence
from .quota import ENTRY, Quota, QuotaError
from .sessions import DEVICE, SessionStore, device
from .site import SiteService, blob_id
from .tokenstore import GrantStore, TokenStore, load_server_key
from .upkeep import Upkeep
from .users import Mirror
from .workspace import MAX_STATE, WorkspaceError, Workspaces

EVENT_PING = 20  # seconds between keep-alives on a quiet event stream (backend.js: HEARD_FOR is more than twice this)
EVENT_CHECK = 5  # seconds between looks at whether a stream's page is still there

log = logging.getLogger("docs-editor")
# Security events (logins, refusals, logouts, publishing), for the admin: account ids, client
# addresses and outcomes only. Never tokens, keys, secrets, invite codes, cookies or page text.
audit = logging.getLogger("docs-editor.audit")

WEB_DIR = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "web"))
STATIC_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".png": "image/png", ".ico": "image/x-icon", ".woff2": "font/woff2"}
_STATIC_NAME = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*(/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*$")

ERRORS = {  # what a person reads, in place of the message for programs
    400: ("This address is not complete", "Part of it may be missing. Try it again from the start."),
    404: ("There is no page here", "The address may have a typing mistake, or it is from before something moved."),
    421: ("This server has another name", "It doesn’t answer to the name in the address. Administrators add it to public_hosts in the configuration."),
    500: ("Something went wrong", "It is not your fault, and nothing you saved is lost. Try again in a moment; the server’s log says more."),
}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' data: blob: https: http:; "
       "font-src 'self'; connect-src 'self'; worker-src 'self'; manifest-src 'self'; media-src 'self' blob:; "
       "frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def client_network(ip: str) -> str:
    """Whom a client address stands for. With IPv6 anyone has a whole /64 of them, so that counts as one."""
    try:
        a = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return ip
    return str(a) if a.version == 4 else str(ipaddress.ip_network((a, 64), strict=False))


# Wrong logins a minute from one address, however many right ones `login_limit` allows: what keeps
# someone from guessing. Wrong is a login, secret, token, invite code or registration that isn't
# valid; not a mistake in the form, and not a host that can't be reached.
WRONG_LOGINS = 10
WRONG = (401, 403, 410)


class RateLimit:
    """At most `n` hits per `window` seconds per client address (client_network)."""

    def __init__(self, n: int, window: int):
        self.n, self.window = n, window
        self.hits = collections.defaultdict(collections.deque)
        self.lock = threading.Lock()
        self.pruned = 0.0

    def hit(self, client: str) -> bool:
        with self.lock:
            return self._hit(client_network(client), time.monotonic())

    def _hit(self, key: str, t: float) -> bool:
        q = self.hits[key]
        while q and q[0] < t - self.window:
            q.popleft()
        if len(q) >= self.n:
            return False
        q.append(t)
        if len(self.hits) > 10000 and t - self.pruned > self.window / 4:  # forget idle clients
            self.pruned = t
            for k in [k for k, v in self.hits.items() if not v or v[-1] < t - self.window]:
                del self.hits[k]
        return True


class WrongLogins(RateLimit):
    """At most `n` wrong logins per window and address, also when many are tried at once: each takes
    its place before it is checked, and gives it back when it wasn't wrong. While others are still
    being checked (a git host may take a second), one that finds no place waits for theirs."""

    def __init__(self, n: int, window: int, wait: float = 10):
        super().__init__(n, window)
        self.wait, self.checking = wait, collections.Counter()
        self.changed = threading.Condition(self.lock)

    def enter(self, client: str) -> float | None:
        """A place (for `leave`), or None: too many were wrong."""
        key, end = client_network(client), time.monotonic() + self.wait
        with self.changed:
            while not self._hit(key, place := time.monotonic()):
                if not self.checking[key] or place >= end:
                    return None
                self.changed.wait(end - place)
            self.checking[key] += 1
            return place

    def leave(self, client: str, place: float, wrong: bool) -> None:
        key = client_network(client)
        with self.changed:
            self.checking[key] -= 1
            if not self.checking[key]:
                del self.checking[key]
            if not wrong and place in self.hits.get(key, ()):
                self.hits[key].remove(place)
            self.changed.notify_all()


class EventStream:
    """The events of one open page of an account, for whoever writes them to it: this process's own
    connection (App.api_events) or another worker's (workers.LinkSubscription)."""

    def __init__(self, app, account: str, repo, cookie):
        self.app, self.account, self.repo, self.cookie = app, account, repo, cookie

    def first(self):
        """What a page hears at once: (bytes, whether the stream goes on) each."""
        r = self.repo
        yield b"retry: 5000\n\n", True
        try:
            first = r.status()
        except (GitError, OSError):  # the account was removed meanwhile (its copy is gone)
            yield sse.encode("logout", {}), False
            return
        yield sse.encode("status", first), True
        if r.upstream_untold and first.get("behind") and not r.away():
            try:
                yield sse.encode("upstream", r.upstream_info()), True
                r.upstream_untold = False
            except (GitError, OSError):
                pass

    def beat(self) -> tuple[bytes, bool]:
        """What it hears after EVENT_PING seconds without anything else, and whether it goes on."""
        live = self.app.sessions.lookup(self.cookie, use=False)  # logged out, removed or unused too long meanwhile: end the stream
        if not live or live.account != self.account:
            return sse.encode("logout", {}), False
        if not self.app.auth.keep(live):
            return sse.encode("logout", {"reason": "your login at the host has ended"}), False
        self.app.gitsvc.seen(live.account)
        return sse.encode("ping", {}), True  # an event, not a comment: the page counts on hearing it


CHECK = "/api/session/check"  # whether the session goes on
# An open page asks for these by itself, and marks what else it does while nobody is there with the header
# X-Background (api.js). None of it counts as use of the session, which ends after its idle time.
BY_ITSELF = (CHECK, "/api/events")


class App:
    event_ping, event_check = EVENT_PING, EVENT_CHECK

    def __init__(self, cfg, get=None, send=None, shared=None):
        """`shared`: the mirror's numbers, when several workers share it (workers.SharedNumbers)."""
        self.cfg = cfg
        util.ensure_dir(cfg.data_dir)
        util.ensure_dir(os.path.join(cfg.data_dir, "locks"))
        key = load_server_key(cfg.secrets_dir, cfg.key_file)
        self.tokens = TokenStore(cfg.secrets_dir, key)
        self.sessions = SessionStore(cfg.secrets_dir, key, cfg.session_idle_hours * 3600, cfg.session_max_days * 86400)
        self.accounts = Accounts(cfg.secrets_dir)
        self.git = Git(cfg.data_dir)
        self.local_git = LocalGit(cfg.data_dir) if cfg.mode == "local" else None
        self.mirror = Mirror(cfg, self.git, shared)
        if cfg.mode == "server":
            self.mirror.ensure()
        self.adapter = adapter_for(cfg, get, send) if get else adapter_for(cfg)
        self.grants = GrantStore(cfg.secrets_dir, key)
        self.auth = Auth(cfg, self.tokens, self.sessions, self.accounts, self.mirror, self.adapter, self.grants, oauth.provider_for(cfg) if cfg.token_host else None)
        self.spaces = Workspaces(cfg, self.local_git or self.git, self.mirror)
        self.auth.copy_lock = self.spaces.lock
        self.quota = Quota((cfg.quota_mb << 20) if cfg.mode == "server" else 0, self.spaces.user_dir)
        self.events = EventBus()
        self.gitsvc = GitService(cfg, self.git, self.local_git, self.mirror, self.auth, self.events, self.spaces)
        self.gitsvc.crowded, self.gitsvc.on_maintained = self.quota.crowded, self.quota.recount
        self.auth.on_over = self.gitsvc.login_over
        self.spaces.on_change = self.gitsvc.note_change
        self.site = SiteService(cfg, self.git, self.local_git, self.mirror, self.spaces, cfg.templates)
        self.upkeep = Upkeep(self.site)
        self.presence = Presence(self.events, self.site.main_paths, cfg.presence_interval)
        self._tags: dict[str, tuple] = {}  # static file -> (which file it was, its ETag)

        self.crew = None  # the other workers, when there are several (workers.Crew)
        self.mine = lambda account: True  # whether an account belongs to this one
        self.on_forget = lambda account: None  # set by the crew: the worker it belongs to forgets it too

        def purge(account):
            self.forget(account)
            self.on_forget(account)

        self.auth.on_purge = purge
        self.login_limit = RateLimit(cfg.login_limit, 60)
        self.wrong_logins = WrongLogins(WRONG_LOGINS, 60)
        self.dashboard = Dashboard(self, RateLimit(10, 60))
        self.gitsvc.on_tick = self._tick
        self._proxy_nets = [ipaddress.ip_network(p, strict=False) for p in cfg.trusted_proxies]
        self._logo = config.read_logo(cfg.site_logo) if cfg.site_logo else None
        self.cookie_name = "__Host-de" if cfg.https else "de"
        self.port = cfg.port
        self.routes = {
            ("GET", "/"): self.page,
            ("GET", "/launch"): self.launch,
            ("GET", "/api/config"): self.api_config,
            ("GET", "/logo"): self.logo,
            ("GET", "/api/session"): self.api_session,
            ("GET", "/api/sessions"): self.api_sessions,
            ("POST", "/api/sessions/end"): self.api_sessions_end,
            ("POST", "/api/login/token"): self.api_login_token,
            ("POST", "/api/login/oauth"): self.api_login_oauth,
            ("GET", "/login/callback"): self.login_callback,
            ("GET", "/login/done"): lambda req: self.static("index.html", "text/html; charset=utf-8"),
            ("POST", "/api/login/oauth/result"): self.api_login_result,
            ("POST", "/api/register/token"): self.api_register_token,
            ("POST", "/api/login/key"): self.api_login_key,
            ("POST", "/api/login/secret"): self.api_login_secret,
            ("POST", "/api/register"): self.api_register,
            ("POST", "/api/logout"): self.api_logout,
            ("GET", "/api/state"): self.api_state_get,
            ("PUT", "/api/state"): self.api_state_put,
            ("GET", "/api/fs/tree"): self.api_fs_tree,
            ("GET", "/api/fs/file"): self.api_fs_read,
            ("PUT", "/api/fs/file"): self.api_fs_write,
            ("POST", "/api/fs/mkdir"): self.api_fs_mkdir,
            ("POST", "/api/fs/move"): self.api_fs_move,
            ("POST", "/api/fs/remove"): self.api_fs_remove,
            ("GET", "/api/events"): self.api_events,
            ("GET", "/api/git/status"): self.api_git_status,
            ("GET", "/api/git/published"): self.api_git_published,
            ("GET", "/api/git/branches"): self.api_git_branches,
            ("GET", "/api/git/reviews"): self.api_git_reviews,
            ("POST", "/api/git/open"): self.api_git_open,
            ("POST", "/api/git/commit"): self.api_git_commit,
            ("POST", "/api/git/fetch"): self.api_git_fetch,
            ("POST", "/api/git/update"): self.api_git_update,
            ("GET", "/api/site/nav"): self.api_site_nav,
            ("GET", "/api/site/page"): self.api_site_page,
            ("GET", "/api/site/search"): self.api_site_search,
            ("GET", "/api/site/raw"): self.api_site_raw,
            ("GET", "/api/site/history"): self.api_site_history,
            ("GET", "/api/site/version"): self.api_site_version,
            ("GET", "/api/site/export"): self.api_site_export,
            ("GET", "/api/site/health"): self.api_site_health,
            ("GET", "/api/site/changes"): self.api_site_changes,
            ("GET", "/api/site/moved"): self.api_site_moved,
            ("POST", "/api/git/resolve"): self.api_git_resolve,
            ("POST", "/api/git/publish/preview"): self.api_git_publish_preview,
            ("POST", "/api/git/publish"): self.api_git_publish,
            ("POST", "/api/git/withdraw"): self.api_git_withdraw,
            ("POST", "/api/git/answer"): self.api_git_answer,
            ("GET", "/api/git/people"): self.api_git_people,
            ("POST", "/api/git/discard"): self.api_git_discard,
            ("POST", "/api/presence"): self.api_presence,
        }

    def _tick(self) -> None:
        self.presence.prune()
        self.auth.sweep()
        self.dashboard.meter.sample()

    def set_mine(self, mine) -> None:
        """Several workers: `mine(account)` says whether this is the one an account belongs to."""
        self.mine = self.spaces.mine = self.events.mine = mine

    def forget(self, account: str) -> None:
        """What is in memory for an account that is being removed. Its open pages stop at once."""
        self.events.publish(account, "logout", {"reason": "you were removed from the docs editor", "leave": True})
        self.gitsvc.forget(account)
        self.presence.leave(account)
        self.quota.forget(account)
        self.site.forget(account)
        self.dashboard.forget(account)

    def body_limit(self, method: str, path: str) -> int:
        """Pictures may be uploaded; everything else stays small."""
        if method == "PUT" and path == "/api/fs/file":
            return MAX_IMAGE + 1024
        if method == "PUT" and path == "/api/state":
            return MAX_STATE + 64 * 1024
        if method == "POST" and path == "/api/git/resolve":
            return 2 * MAX_MD + 64 * 1024  # the resolved pages, as text
        return self.cfg.max_body

    def may_send(self, headers) -> bool:
        """Whether a request with these headers may have a large body: only an editor's. (Which worker
        the account belongs to doesn't matter here; the request itself is checked as any other.)"""
        s = self.sessions.lookup(parse_cookies(headers.get("Cookie", "")).get(self.cookie_name), use=False)
        return s is not None and s.role == "editor"

    # ---- request-level rules ---------------------------------------------------------------

    def allowed_hosts(self) -> set:
        if self.cfg.mode == "local":
            return {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        hosts = set()
        for h in self.cfg.public_hosts:
            hosts.add(h)
            if not re.search(r":[0-9]+$", h) or h.endswith("]"):  # no port given ([::1] is an address, not a port)
                hosts.add(f"{h}:{self.port}")
        return hosts

    def health(self):
        """GET /healthz: 200 while the server answers and its data folder is there, else 503."""
        ok = os.path.isdir(self.cfg.data_dir) and not self.gitsvc.stopped()
        return Response.json({"ok": ok}, 200 if ok else 503, headers=[("Cache-Control", "no-store")])

    def real_client(self, peer: str, headers) -> str:
        """The client's address. Behind a proxy (server.proxy): only the trusted proxies may connect,
        they must have received the request over HTTPS, and the client is the last address in
        X-Forwarded-For that isn't one of them (the ones before it could be made up by anyone)."""
        if not self.cfg.proxy:
            return peer
        if not self._trusted(peer):
            audit.warning("refused a connection from %s: not a trusted proxy", peer)
            raise HTTPError(403, "this server is reached through its proxy")
        protos = [p.strip().lower() for v in headers.get_all("X-Forwarded-Proto") or [] for p in v.split(",")]
        if not protos or any(p != "https" for p in protos):
            raise HTTPError(403, "the proxy must pass on HTTPS requests only, with X-Forwarded-Proto: https")
        client = peer
        for hop in reversed([h.strip() for v in headers.get_all("X-Forwarded-For") or [] for h in v.split(",")]):
            try:
                client = plain_address(str(ipaddress.ip_address(hop.strip("[]"))))
            except ValueError:
                break  # not an address: what came before it can't be trusted either
            if not self._trusted(client):
                break
        return client

    def _trusted(self, ip: str) -> bool:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return any(a in net for net in self._proxy_nets)

    def check_host(self, host: str) -> None:
        if host.lower() not in self.allowed_hosts():
            raise HTTPError(421, "unknown host name")

    def check_origin(self, headers) -> None:
        """State-changing requests must come from our own pages: a matching Origin, a same-origin
        fetch, and the X-Docs-Editor header (which a cross-site form can't send)."""
        scheme = "https" if self.cfg.https else "http"
        origin = headers.get("Origin")
        if not origin or origin.lower() not in {f"{scheme}://{h}" for h in self.allowed_hosts()}:
            raise HTTPError(403, "cross-origin request refused")
        site = headers.get("Sec-Fetch-Site")
        if site and site != "same-origin":
            raise HTTPError(403, "cross-site request refused")
        if headers.get("X-Docs-Editor") != "1":
            raise HTTPError(403, "missing request marker")

    def security_headers(self, path: str) -> list:
        h = [
            ("Content-Security-Policy", CSP),
            ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"),
            ("X-Frame-Options", "DENY"),
            ("Cross-Origin-Opener-Policy", "same-origin"),
            ("Cross-Origin-Resource-Policy", "same-origin"),
            ("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
            ("Cache-Control", "no-cache" if path.startswith("/static/") else "no-store"),
        ]
        if self.cfg.https:
            h.append(("Strict-Transport-Security", "max-age=31536000"))
        return h

    def flow_cookie(self, what: str, data: dict | None) -> tuple:
        """What a login at the host carries along (oauth.py). Lax, as the host sends the browser back here."""
        value, age = (oauth.seal(self.tokens.key, what, data), oauth.FLOW_TTL) if data is not None else ("", 0)
        return ("Set-Cookie", f"{self.cookie_name}-login={value}; Max-Age={age}; Path=/; HttpOnly; SameSite=Lax" + ("; Secure" if self.cfg.https else ""))

    def flow(self, req, what: str) -> dict | None:
        return oauth.unseal(self.tokens.key, what, req.cookies.get(f"{self.cookie_name}-login"))

    def cookie(self, value: str | None) -> tuple:
        attrs = "; Path=/; HttpOnly; SameSite=Strict" + ("; Secure" if self.cfg.https else "")
        if value is None:
            return ("Set-Cookie", f"{self.cookie_name}=; Max-Age=0" + attrs)
        return ("Set-Cookie", f"{self.cookie_name}={value}; Max-Age={self.cfg.session_max_days * 86400}" + attrs)

    # ---- dispatch ---------------------------------------------------------------------------

    def serve(self, req, head: bool = False):
        """The answer to a request: made here, or by the worker it belongs to."""
        if self.dashboard.wants(req.path):
            return self.dashboard.serve(req)
        return self.crew.serve(req, head) if self.crew else self.handle(req)

    @staticmethod
    def nobodys(req) -> bool:
        """The web app's own files are the same for everyone: no session is looked at for them."""
        return req.method == "GET" and req.path.startswith("/static/")

    def session_of(self, req):
        somebody = req.path not in BY_ITSELF and req.headers.get("X-Background") != "1"
        return self.sessions.lookup(req.cookies.get(self.cookie_name), use=somebody)

    def handle(self, req, session=None):
        """`session`: the request's, when it was looked up from its cookie just now."""
        if self.nobodys(req):
            return self.static(req.path[len("/static/"):], known=req.headers.get("If-None-Match") or "")
        req.session = session or self.session_of(req)
        if req.path == CHECK and req.method == "GET":  # an open page asks now and then: nobody did anything
            self._someone(req)
            return Response.json({"ok": True})
        if req.session and not self.mine(req.session.account):
            if not req.path.startswith(LOGIN_PATHS):
                audit.critical("refused a request of %s: the account belongs to another worker", req.session.account)
                req.session = None
                raise HTTPError(500, "internal error")
        elif req.session and req.session.role == "editor":
            if self.auth.keep(req.session):  # the token stays in memory while the user is active (N3)
                self.gitsvc.seen(req.session.account)
                self.dashboard.names[req.session.account] = req.session.info
            else:
                req.session = None  # the host ended the login
        elif req.session and not self.auth.viewer_allowed(req.session):
            req.session = None  # the host refused the token or took the access away (S4, for readers)
        fn = self.routes.get((req.method, req.path))
        if fn:
            if req.method != "GET" and req.session and not req.path.startswith(LOGIN_PATHS):
                if not util_compare(req.headers.get("X-CSRF-Token", ""), req.session.csrf):
                    audit.warning("wrong CSRF token for %s on %s from %s", req.session.account, req.path, req.client)
                    raise HTTPError(403, "missing or wrong CSRF token")
            return fn(req)
        if req.path.startswith("/api/"):
            raise HTTPError(404, "no such API")
        if req.method == "GET" and (req.path.startswith(("/docs/", "/tags/", "/reviews/")) or req.path in ("/search", "/changes", "/health", "/reviews")):
            return self.page(req)  # site URLs (G10: /docs/, /tags/, /search, /changes, /health, /reviews): the shell, which routes on the client
        raise HTTPError(404, "not found")

    def logo(self, req):
        """The administrator's own (site.logo), on the login page and the site. Its address has its hash."""
        if not self._logo:
            raise HTTPError(404, "not found")
        data, kind, _ = self._logo
        return Response(200, data, kind)

    def _logo_address(self) -> str:
        return f"/logo?{self._logo[2]}" if self._logo else ""

    def refusal(self, e: HTTPError, method: str, path: str, headers) -> Response:
        """The answer to a request that failed: a page for a person who opens an address, else JSON."""
        if method != "GET" or path.startswith(("/api/", "/static/")) or "text/html" not in headers.get("Accept", ""):
            return Response.json({"error": e.message or "error", **e.data}, e.status)
        title, text = ERRORS.get(e.status, ("That did not work", ""))
        with open(os.path.join(WEB_DIR, "error.html"), encoding="utf-8") as f:
            page = f.read()
        logo = self._logo_address()
        said = {"title": title, "text": text or util.sentence(e.message), "site": self.cfg.site_title or "Docs editor",
                "logo": logo or "/static/icon.png", "mark": "mark own" if logo else "mark"}
        page = re.sub(r"\{(\w+)\}", lambda m: html.escape(said[m[1]]), page)
        return Response(e.status, page, "text/html; charset=utf-8")

    def page(self, req):
        """The editor for logged-in editors, the site for viewers, else the login."""
        if req.session and req.session.role == "editor":
            return self.static("editor.html", "text/html; charset=utf-8")
        if req.session:
            return self.static("site.html", "text/html; charset=utf-8")  # viewers: the site only
        return self.static("index.html", "text/html; charset=utf-8")

    def static(self, name: str, ctype: str | None = None, known: str | None = None):
        """A file of the web app. `known` (the browser's If-None-Match, "" without one): it may keep
        the file, and asks each time whether it is still this one (304, without the file)."""
        if not _STATIC_NAME.fullmatch(name) or ".." in name:
            raise HTTPError(404, "not found")
        path = os.path.realpath(os.path.join(WEB_DIR, name))
        if os.path.commonpath([path, WEB_DIR]) != WEB_DIR or not os.path.isfile(path):
            raise HTTPError(404, "not found")
        ext = os.path.splitext(name)[1]
        ctype = ctype or STATIC_TYPES.get(ext)
        if not ctype:
            raise HTTPError(404, "not found")
        with open(path, "rb") as f:
            if known is None:
                return Response(200, f.read(), ctype)
            st = os.fstat(f.fileno())
            at = (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            was, tag = self._tags.get(name, (None, ""))
            data = None
            if was != at:
                data = f.read()
                tag = f'"{hashlib.sha256(data).hexdigest()[:32]}"'
                self._tags[name] = (at, tag)
            tags = [("ETag", tag)]
            if tag in (t.strip().removeprefix("W/") for t in known.split(",")):
                return Response(304, b"", ctype, tags)
            return Response(200, f.read() if data is None else data, ctype, tags)

    def _limit(self, req):
        if not self.login_limit.hit(req.client):
            self._too_many("login attempts", req)

    @staticmethod
    def _too_many(what, req):
        audit.warning("too many %s from %s", what, req.client)
        raise HTTPError(429, "too many attempts; wait a minute")

    def _login(self, req, what, fn, *a):
        """_auth for logins and registrations, which counts the wrong ones."""
        place, wrong = self.wrong_logins.enter(req.client), False
        if place is None:
            self._too_many("wrong logins", req)
        try:
            return self._auth(req, what, fn, *a)
        except HTTPError as e:
            wrong = e.status in WRONG
            raise
        finally:
            self.wrong_logins.leave(req.client, place, wrong)

    def _started(self, req, st: Started, extra=None):
        body = {"ok": True, "user": self._me(st.session), "warnings": st.warnings}
        if st.access_key:
            body["access_key"] = st.access_key  # shown once, never stored in plain form
        body.update(extra or {})
        self._replace(req, st.session)
        return Response.json(body, headers=[self.cookie(st.cookie)])

    def _replace(self, req, new) -> None:
        """Logged in with a session in this browser already: its cookie is replaced, so it ends."""
        old = self.session_of(req)
        if old and old.id != new.id:
            self.auth.replaced(old, new)

    @staticmethod
    def _me(s) -> dict:
        return {"account": s.account, "role": s.role, "login": s.info.get("login", ""), "name": s.info.get("name", ""), "email": s.info.get("email", ""), "host": s.info.get("host", "")}

    def _auth(self, req, what, fn, *a):
        DEVICE.set(device(req.headers.get("User-Agent", "")))
        try:
            res = fn(*a)
        except AuthError as e:
            audit.warning("%s refused (%d) from %s", what, e.status, req.client)
            raise HTTPError(e.status, str(e), e.data) from None
        if isinstance(res, Started):
            audit.info("%s: %s (%s) from %s", what, res.session.account, res.session.role, req.client)
        else:
            audit.info("%s: not registered yet, from %s", what, req.client)
        return res

    # ---- routes -------------------------------------------------------------------------------

    def launch(self, req):
        if self.cfg.mode != "local":
            raise HTTPError(404, "not found")
        # Called by the name their commits have.
        name = lambda: self.local_git.run(["config", "user.name"], cwd=self.cfg.local_checkout, check=False).stdout.decode("utf-8", "replace").strip()[:80]
        st = self._auth(req, "launch", self.auth.claim_launch, req.arg("t"), name)
        self._replace(req, st.session)
        return Response.redirect("/", headers=[self.cookie(st.cookie)])

    def api_config(self, req):
        up = self.cfg.upstream_url
        return Response.json({
            "mode": self.cfg.mode,
            "kind": self.cfg.kind,
            "open_registration": self.cfg.open_registration,
            "templates": self.cfg.templates,
            "token_max_days": self.cfg.token_max_days,
            "classic_tokens": self.cfg.classic_tokens,
            "login": self.cfg.login_methods if self.cfg.token_host else [],
            "token_page": self._token_page(),
            # Where somebody signs out at the host who wants to be another one here; "": it asks by itself (`ask`).
            "sign_out_at": self.auth.provider.web + "/" if self.auth.provider and not self.auth.provider.can_switch else "",
            "title": self.cfg.site_title,
            "text": self.cfg.site_text,
            "logo": self._logo_address(),
            "help": self.cfg.site_help,
            "upstream": up.split("://", 1)[-1].removesuffix(".git") if up else "",
            # The site's name in local mode, where there is no upstream to name it after: the checkout's folder.
            "name": os.path.basename(self.cfg.local_checkout.rstrip("/")) if self.cfg.mode == "local" and self.cfg.local_checkout else "",
        })

    def _token_page(self) -> str:
        """Where people make a token at the host, for the login page to lead to."""
        try:
            return self.auth.adapter.token_page(self.cfg.token_max_days) if self.cfg.token_host else ""
        except HostError:
            return ""  # an address no repository can be read from: the login says so

    @staticmethod
    def _someone(req):
        if not req.session:
            raise HTTPError(401, "not logged in")
        return req.session

    def api_session(self, req):
        s = self._someone(req)
        return Response.json({"user": self._me(s), "csrf": s.csrf, "login": self.auth.login_kind(s), "left": self.sessions.left(s), "idle": self.sessions.idle_s, "idle_left": self.sessions.idle_left(s)})

    def api_sessions(self, req):
        """Where somebody is logged in, for their account menu."""
        s = self._someone(req)
        return Response.json({"sessions": [
            {"id": x.id, "device": x.info.get("device", ""), "created": x.created, "seen": x.seen, "here": x.id == s.id} for x in self.sessions.of(s.account)]})

    def api_sessions_end(self, req):
        """Log one of them out."""
        s, sid = self._someone(req), req.json().get("id")
        other = self.sessions.get(sid) if isinstance(sid, str) else None
        if other and other.account != s.account:
            raise HTTPError(404, "that is not one of your logins")
        if other:  # else it has ended already
            self.auth.end(other)
            self.events.publish(s.account, "logout", {"reason": "you logged this device out from another one", "leave": True})
            audit.info("logout of another device: %s from %s", s.account, req.client)
        return Response.json({"ok": True})

    def api_login_token(self, req):
        self._limit(req)
        d = req.json()
        res = self._login(req, "login with a host token", self.auth.login_token, d.get("token"), d.get("account"))
        return Response.json(res) if isinstance(res, dict) else self._started(req, res)

    def _callback(self, req) -> str:
        """Where the host sends the browser back to: on the host name it uses, one of ours (check_host)."""
        return f"{'https' if self.cfg.https else 'http'}://{req.headers.get('Host', '').lower()}/login/callback"

    def _provider(self):
        if not self.auth.provider:
            raise HTTPError(404, "this server has no login at the host")
        return self.auth.provider

    def api_login_oauth(self, req):
        """Log in at the host: where to go. `again`: for a page that waits for it, as `account`. `ask`: what the
        host asks somebody it knows already: "login" (before publishing) or "account" (to take another one)."""
        provider = self._provider()
        self._limit(req)
        d = req.json()
        account = d.get("account")
        if account is not None and not util.valid_account_key(account):
            raise HTTPError(400, "bad account")
        flow = oauth.new_flow(account=account, again=d.get("again") is True, old=req.session.id if req.session else "")
        url = provider.authorize_url(self._callback(req), flow["state"], flow["verifier"], d["ask"] if d.get("ask") in ("login", "account") else "")
        return Response.json({"url": url}, headers=[self.flow_cookie("start", flow)])

    def login_callback(self, req):
        """Back from the host. Whatever comes of it goes into the flow cookie, for /login/done to ask."""
        provider = self._provider()
        flow, out, headers = self.flow(req, "start"), {}, []
        what = f"login at {provider.label}"
        if not flow or not util_compare(req.arg("state") or "", flow["state"]):
            # No word about what is in the address: anyone can send a browser here.
            out = {"error": "that login was not started in this browser, took longer than ten minutes, or another one was started after it: try again"}
        elif req.arg("error") or not req.arg("code"):
            audit.warning("%s refused by the host (%s) from %s", what, oauth._text(req.arg("error")), req.client)
            said = oauth._text((req.arg("error_description") or "").split("\n")[0])
            out = {"error": f"the login at {provider.label} was cancelled" if req.arg("error") == "access_denied" and not said.startswith("AADSTS") else f"{provider.label} did not log you in: {said or 'no reason given'}"}
        else:
            try:
                res = self._login(req, what, self.auth.login_oauth, req.arg("code"), flow["verifier"], self._callback(req), flow["account"])
            except HTTPError as e:
                out = {"error": e.message[:600], **e.data}  # a browser keeps 4 KB
            else:
                if isinstance(res, Started):
                    out = {"ok": True}
                    headers.append(self.cookie(res.cookie))
                    old = self.sessions.get(flow["old"])  # its cookie isn't sent along from another site
                    if old:
                        self.auth.replaced(old, res.session)
                else:
                    out = {"register": res}
        out["again"] = (req.arg("state") or "").startswith(oauth.AGAIN)  # from the address: it only says which page to show
        return Response.redirect("/login/done", [*headers, self.flow_cookie("done", out)])

    def api_login_result(self, req):
        return Response.json(self.flow(req, "done") or {}, headers=[self.flow_cookie("done", None)])

    def api_register_token(self, req):
        self._limit(req)
        d = req.json()
        return self._started(req, self._login(req, "registration with a host token", self.auth.register_token, d.get("ticket"), d.get("name"), d.get("email")))

    def api_login_key(self, req):
        self._limit(req)
        d = req.json()
        return self._started(req, self._login(req, "login with an access key", self.auth.login_key, d.get("key"), d.get("account")))

    def api_login_secret(self, req):
        self._limit(req)
        d = req.json()
        return self._started(req, self._login(req, "login with a secret", self.auth.login_secret, d.get("login"), d.get("secret"), d.get("account")))

    def api_register(self, req):
        self._limit(req)
        d = req.json()
        return self._started(req, self._login(req, "registration", self.auth.register_local_account, d.get("invite"), d.get("login"), d.get("name"), d.get("email"), d.get("method"), d.get("secret")))

    # ---- the editor's files and state --------------------------------------------------------

    def _editor(self, req):
        s = req.session
        if not s:
            raise HTTPError(401, "not logged in")
        if s.role != "editor":
            raise HTTPError(403, "viewers can't change documents")
        return s

    def _tree(self, req):
        s = self._editor(req)
        try:
            tree = self.spaces.tree(s.account, lambda: self.auth.token_for(s), self.auth.git_user(s))
        except WorkspaceError as e:
            raise HTTPError(e.status, str(e)) from None
        self.gitsvc.identify(s.account, s.info.get("login", ""), s.info.get("name", ""), s.info.get("email", ""))
        # A change says which work it is for (UserRepo.work_id): one that comes late, from a page that was
        # left open or was offline, never lands in another branch.
        # And nothing is changed in a branch that is open to read.
        if req.method != "GET" and (r := self.gitsvc.repo(s.account)):
            tree.check = lambda: r.may_change(self._work(req))
        return tree

    @staticmethod
    def _work(req) -> str | None:
        work = req.headers.get("X-Work")
        return None if work is None else unquote(work)

    def _repo(self, req, anywhere: bool = False):
        """This editor's repo. `anywhere`: whatever branch the page thinks is open."""
        s = self._editor(req)
        tree = self._tree(req)  # makes the working copy on first use
        r = self.gitsvc.repo(s.account)
        if not r:
            raise HTTPError(409, "no working copy yet")
        if req.method != "GET" and "X-Work" in req.headers and not anywhere:
            with tree.lock:
                self._fs(r.must_be, self._work(req))
        return r

    def _git(self, fn, *a):
        try:
            return fn(*a)
        except GitCoreError as e:
            return Response.json({"error": str(e), **e.data}, e.status)
        except GitError as e:
            raise HTTPError(502, f"{e}: {(e.stderr.splitlines() or [''])[-1][:300]}") from None

    # ---- git ------------------------------------------------------------------------------------

    def api_git_status(self, req):
        r = self._repo(req)
        return self._git(lambda: Response.json(r.status()))

    def api_git_published(self, req):
        """What the editor compares a page with while it is written: {since, from}."""
        r = self._repo(req)
        return self._git(lambda: Response.json(self._fs(r.published, req.arg("path") or "")))

    def api_git_branches(self, req):
        """The branches this editor may open (branches.py). `fresh=1`: upstream is asked for them first."""
        r, q = self._repo(req), req.arg("q") or ""
        if len(q) > 200:
            raise HTTPError(400, "search text too long")
        return self._git(lambda: Response.json(self.gitsvc.branches.listing(r, q, req.arg("fresh") == "1")))

    def api_git_reviews(self, req):
        """The drafts in review (Branches.in_review). `branch=`: that one alone, whether there is one or not
        said the same way for a draft that wasn't sent; `fresh=1`: upstream is asked first; `count=1`: only how many wait for this person, and what was said about their own draft."""
        r, name = self._repo(req), req.arg("branch") or ""
        if req.arg("count") == "1":
            return self._git(lambda: Response.json({"waiting": 0 if r.local else (self.gitsvc.branches.reviews(r.account), self.gitsvc.branches.waiting(r))[1], "answers": r.answers(), "stuck": r.stuck()}))
        return self._git(lambda: Response.json(self.gitsvc.branches.in_review(r, name, req.arg("fresh") == "1")))

    def api_git_open(self, req):
        """{branch}: open that one, "" for your own work."""
        r, name = self._repo(req, anywhere=True), req.json().get("branch")
        if not isinstance(name, str):
            raise HTTPError(400, "bad branch")
        resp = self._git(lambda: Response.json({"status": r.open(name)}))
        self.quota.recount(r.account)  # other files now
        return resp

    def api_git_commit(self, req):
        r = self._repo(req)
        return self._git(lambda: Response.json({"commit": r.commit(), "sent": r.send_now() if r.guest() else None, "status": r.status()}))

    def api_git_fetch(self, req):
        r = self._repo(req)
        return self._git(lambda: Response.json({"upstream": r.fetch(force=True), "status": r.status()}))

    def api_git_update(self, req):
        r = self._repo(req)
        return self._git(lambda: Response.json({**r.update(), "status": r.status()}))

    def api_git_resolve(self, req):
        r = self._repo(req)
        d = req.json()
        choices = d.get("choices") if isinstance(d.get("choices"), dict) else {}
        # The pages sent along, once in the working copy and once in git; what was there stays in git too.
        size = sum(2 * (len(c["content"].encode("utf-8", "replace")) + ENTRY) for c in choices.values() if isinstance(c, dict) and isinstance(c.get("content"), str))
        with self._room(req.session.account, size, True) as unused:
            resp = self._git(lambda: Response.json({**r.resolve(d.get("ours"), d.get("theirs"), d.get("choices")), "status": r.status()}))
            if resp.status != 200:
                unused()
            return resp

    def _login_first(self, req):
        """Publishing changes what everyone reads, so a login of long ago doesn't do (server.
        publish_login_hours): the answer that has the page ask for a new one, else None."""
        s = req.session
        if not s or not self.auth.login_is_old(s):
            return None
        return Response.json({"error": "log in again to publish: your last login is a while ago", "login": self.auth.login_kind(s)}, 403)

    def api_git_publish_preview(self, req):
        r = self._repo(req)
        return self._git(lambda: Response.json({**r.publish_preview(), "status": r.status()}))

    def api_git_discard(self, req):
        """{path}: that page as it is on main again. {undo}: what an earlier answer gave, to take that back."""
        r, tree = self._repo(req), self._tree(req)
        d, account = req.json(), req.session.account
        undo = d.get("undo") if isinstance(d.get("undo"), dict) else None
        with self._room(account, 0, True):
            resp = self._git(lambda: Response.json({**(self._fs(r.undo_discard, tree, undo.get("since"), undo.get("head"), undo.get("paths")) if undo is not None
                                                        else self._fs(r.discard, tree, d.get("path"), self._finder(account))), "status": r.status()}))
        self.quota.forget(account)  # larger or smaller now: counted again when it is next asked for
        return resp

    def api_git_publish(self, req):
        r = self._repo(req)
        if first := self._login_first(req):
            audit.info("publish by %s: a new login is asked for first", r.account)
            return first
        d = req.json()
        review = d.get("review")
        if not (isinstance(review, (bool, dict)) or review is None):
            raise HTTPError(400, "bad review")
        if isinstance(review, dict):
            review = {"people": [], **review}  # an empty one is a request too, never a publish
        resp = self._git(lambda: Response.json({**r.publish(d.get("title"), d.get("description"), review), "status": r.status()}))
        audit.info("%s by %s: %s", "publish" if not review else "review asked", r.account, "done" if resp.status == 200 else resp.status)
        return resp

    def api_git_withdraw(self, req):
        """Take the draft back from review."""
        r = self._repo(req)
        resp = self._git(lambda: Response.json({**r.withdraw(), "status": r.status()}))
        audit.info("review withdrawn by %s: %s", r.account, "done" if resp.status == 200 else resp.status)
        return resp

    def api_git_answer(self, req):
        """{branch, good, note, seen}: what this person says about a draft in review (UserRepo.answer)."""
        r, d = self._repo(req, anywhere=True), req.json()
        if not isinstance(d.get("branch"), str) or not isinstance(d.get("good"), bool) or not isinstance(d.get("note") or "", str):
            raise HTTPError(400, "bad answer")
        resp = self._git(lambda: Response.json(r.answer(d["branch"], d["good"], d.get("note"), d.get("seen"))))
        audit.info("review answered by %s: %s", r.account, "done" if resp.status == 200 else resp.status)
        return resp

    def api_git_people(self, req):
        """Who can be asked for a review (asks.People)."""
        r = self._repo(req)
        return self._git(lambda: Response.json(self.gitsvc.people.listing(r.account)))

    # ---- the read-mode site -------------------------------------------------------------------

    def _view(self, req, main: bool = False):
        """What this request's person reads: main, an editor's own copy, or the branch they have open.
        `main`: for an editor who has one open, main instead of that."""
        s = req.session
        if not s:
            raise HTTPError(401, "not logged in")
        tree = None
        if s.role == "editor":
            tree = self._tree(req)
        elif self.cfg.mode == "server":
            # Viewers read main from the mirror; their own token refreshes it now and then (S3).
            try:
                before = self.mirror.last_fetch
                self.mirror.refresh(self.auth.token_now(s), self.auth.git_user(s), wait=False)
                if self.mirror.last_fetch != before:
                    self.auth.reconcile()  # people taken out of the users file lose access now
            except Exception as e:  # unreachable upstream: show what was fetched last
                log.warning("mirror refresh for a viewer failed: %s", e.__class__.__name__)
        try:
            r = self.gitsvc.repo(s.account) if tree is not None and self.cfg.mode != "local" else None
            commit = r.view_commit() if r else None
            if commit:
                return self.site.view(s) if main else self.site.branch_view(commit, self.gitsvc.branches.changed(self.git, {"git_dir": self.mirror.dir}, self.mirror.head(), commit))
            return self.site.view(s, tree)
        except GitError as e:
            raise HTTPError(502, f"could not read the repository: {e}") from None

    def api_site_nav(self, req):
        v = self._view(req)
        nav = self.site.nav_json(v)  # a JSON object, shared between requests: `synced` goes in front
        r = self.gitsvc.repo(req.session.account) if req.session.role == "editor" else None
        on = f'"on": {json.dumps(r.opened())}, ' if r else ""
        return Response(200, f'{{"synced": {json.dumps(self.mirror.last_fetch or None)}, {on}{nav[1:]}', "application/json; charset=utf-8")

    def api_site_page(self, req):
        v = self._view(req)
        page = self._fs(self.site.page, v, req.arg("path"))
        if req.session.role != "editor":  # the comments on a page are for who writes it
            page["text"] = comments.without(page["text"])
        elif page["draft"] and v.source[0] == "mirror":  # another branch: what it is compared with
            page["was"] = self._git(lambda: self.gitsvc.branches.was(v.base, page["path"]))
        elif page["draft"] and self.cfg.mode != "local" and (r := self.gitsvc.repo(req.session.account)) and r.guest():
            page["was"] = self._git(lambda: r.published(page["path"]))
            page["updated"] = self._git(lambda: self.site.updated(v, page["path"], r.head()))  # there, not on main
        return Response.json(page)

    @staticmethod
    def _readable(req, path: str, data: bytes) -> bytes:
        if req.session.role == "editor" or not path.lower().endswith(".md") or b"<!-- comments" not in data:
            return data
        return comments.without(data.decode("utf-8", "replace")).encode("utf-8")

    def api_site_search(self, req):
        v = self._view(req)
        q = req.arg("q") or ""
        if len(q) > 200:
            raise HTTPError(400, "search text too long")
        return Response.json({"results": self.site.search(v, q)})

    def api_site_history(self, req):
        v = self._view(req)
        return Response.json({"versions": self._fs(self.site.history, v, req.arg("path"))})

    def api_site_version(self, req):
        """A page's text at a commit, or a picture's bytes (only the safe types inline, S1)."""
        v = self._view(req)
        path = req.arg("path") or ""
        data = self._readable(req, path, self._fs(self.site.version, v, path, req.arg("commit")))
        want = IMAGE_TYPES.get(ext_of(path))
        if path.lower().endswith(".md"):
            ctype, disp = "text/plain; charset=utf-8", "attachment"
        elif want and image_type(data) == want:
            ctype, disp = want, "inline"
        else:
            ctype, disp = "application/octet-stream", "attachment"
        return Response(200, data, ctype, [("Content-Disposition", disp), ("Content-Security-Policy", "sandbox; default-src 'none'")])

    def api_site_export(self, req):
        """What the static HTML export of the whole site needs (the browser renders and packs it)."""
        v = self._view(req)
        site = self._fs(self.site.export, v)
        for page in site["pages"].values():  # (for everyone: it is made to be passed on)
            page["text"] = comments.without(page["text"])
        return Response.json(site)

    def api_site_health(self, req):
        return self._upkeep(self.upkeep.health, self._view(req))

    def api_site_changes(self, req):
        return self._upkeep(self.upkeep.changes, self._view(req, main=True), req.arg("before"), req.session.role == "editor")

    def api_site_moved(self, req):
        return self._upkeep(self.upkeep.moved, self._view(req), req.arg("address"))

    def _upkeep(self, fn, *a):
        try:
            return Response.json(self._fs(fn, *a))
        except GitError as e:
            raise HTTPError(502, f"could not read the repository's history: {e}") from None

    def api_site_raw(self, req):
        v = self._view(req)
        data, ctype, inline = self._fs(self.site.raw, v, req.arg("path"))
        data = self._readable(req, req.arg("path") or "", data)
        name = (req.arg("path") or "file").rsplit("/", 1)[-1]
        # Headers are Latin-1: the plain name is for old browsers, the real one goes in filename*.
        safe = "".join(c if c.isascii() and (c.isalnum() or c in "._-") else "_" for c in name)[-100:]
        disposition = "inline" if inline else f'attachment; filename="{safe}"' + ("" if safe == name else f"; filename*=UTF-8''{quote(name, safe='')}")
        return Response(200, data, ctype, [("Content-Disposition", disposition), ("Content-Security-Policy", "sandbox; default-src 'none'")])

    def api_events(self, req):
        """Server-Sent Events for this account's pages only: status, upstream changes, token trouble."""
        s = self._editor(req)
        r = self._repo(req)
        events = EventStream(self, s.account, r, req.cookies.get(self.cookie_name))

        def stream():
            # Subscribed only once the stream runs: a generator that never starts (a HEAD request, or
            # a connection lost before the body) never reaches its finally, so it must hold nothing.
            sub = self.events.subscribe(s.account)
            try:
                for chunk, more in events.first():
                    yield chunk
                    if not more:
                        return
                quiet = 0
                while True:
                    if sub.lost:  # the page connects again and looks at everything afresh
                        return
                    ev = sub.get(min(EVENT_CHECK, EVENT_PING))
                    if ev is None:
                        # A closed page is noticed within seconds, not at the next failed write (two
                        # pings later): its slot, thread and "active" mark go with it.
                        if req.gone():
                            return
                        quiet += min(EVENT_CHECK, EVENT_PING)
                        if quiet < EVENT_PING:
                            continue
                        quiet = 0
                        chunk, more = events.beat()
                        yield chunk
                        if not more:
                            return
                        continue
                    yield sse.encode(*ev)
                    if ev[0] in sse.LAST:
                        return
            finally:
                self.events.unsubscribe(sub)

        return Response(200, b"", "text/event-stream; charset=utf-8", [("X-Accel-Buffering", "no")], stream=stream(), events=events)

    def _fs(self, fn, *a):
        try:
            return fn(*a)
        except FileError as e:
            raise HTTPError(e.status, str(e), e.data) from None
        except PermissionError:
            raise HTTPError(403, "no permission on the server") from None

    def api_state_get(self, req):
        s = self._editor(req)
        return Response.json({"items": self.spaces.get_state(s.account)})

    def api_state_put(self, req):
        s = self._editor(req)
        try:
            d = req.json()
            self.spaces.put_state(s.account, d.get("set"), d.get("del"))
        except WorkspaceError as e:
            raise HTTPError(e.status, str(e)) from None
        return Response.json({"ok": True})

    def api_fs_tree(self, req):
        tree = self._tree(req)
        # The editor's first look brings the pages' texts too (texts=1), not a request for each.
        r = self.gitsvc.repo(req.session.account)
        with tree.lock:
            # A branch that is only open to read is not for the editor: that has your own pages, until you are back.
            if r and r.reading():
                return Response.json({"entries": [], "away": True})
            return Response.json({"entries": self._fs(tree.tree, req.arg("texts") == "1"), "work": r.work_id() if r else ""})

    def api_fs_read(self, req):
        tree = self._tree(req)
        data, mtime, ctype = self._fs(tree.read, req.arg("path"))
        # Raw bytes for the editor's fetch only: never rendered as a page on our origin (S1).
        # X-Blob: the version this is, the base an offline write made from it is sent back with.
        return Response(200, data, "application/octet-stream", [
            ("X-Mtime", str(mtime)), ("X-Type", ctype), ("X-Blob", blob_id(data)), ("Content-Disposition", "attachment"),
            ("Content-Security-Policy", "sandbox; default-src 'none'")])

    @contextlib.contextmanager
    def _room(self, account: str, cost: int, tidying: bool = False):
        """Around a write that takes `cost` bytes of the account's room, or 507. What is yielded: call
        it when nothing was written after all (an exception does it by itself)."""
        try:
            self.quota.take(account, cost, tidying)
        except QuotaError as e:
            raise HTTPError(e.status, str(e)) from None
        try:
            yield lambda: self.quota.note(account, -cost)
        except BaseException:
            self.quota.note(account, -cost)
            raise

    def api_fs_write(self, req):
        tree = self._tree(req)
        path, new = req.arg("path") or "", len(req.body)
        there = self._fs(tree.exists, req.arg("path"))
        old = tree.size(path) if there else 0
        # A page's every version is stored as a git object, which costs about its size again (until the
        # next count, which sees what git compressed). A picture's former one is in git already, most likely.
        cost = (new - old if there else new + ENTRY) + new + ENTRY if path.lower().endswith(".md") else new if there else new + ENTRY
        with self._room(req.session.account, cost, there and new <= old) as unused:
            return self._write(req, tree, unused)

    def _write(self, req, tree, unused):
        account = req.session.account
        base, more = req.arg("base"), {}
        if base is not None:
            # Only onto the version it was made from ("none": onto no file). Otherwise 409 with the page as
            # it is now, which the editor merges with; or merged here (`merge`), when the page that sends
            # it is closing and won't hear the answer.
            if base != "none" and not re.fullmatch(r"[0-9a-f]{40}", base):
                raise HTTPError(400, "bad base")
            with tree.lock:
                self._fs(tree.check)
                try:
                    data, _, _ = tree.read(req.arg("path"))
                except FileError as e:
                    if e.status != 404:
                        raise HTTPError(e.status, str(e)) from None
                    data = None
                now = "none" if data is None else blob_id(data)
                if now != base and data is not None and req.arg("merge") == "1" and (req.arg("path") or "").lower().endswith(".md"):
                    merged = self.gitsvc.repo(account).merge_page(req.arg("path"), base, req.body, data)
                    if merged != req.body and len(merged) <= MAX_MD:
                        self.quota.note(account, 2 * (len(merged) - len(req.body)))  # (the page and its version)
                        req.body, more = merged, {"merged": True, "text": merged.decode("utf-8", "replace")}
                elif now != base:
                    text = data.decode("utf-8", "replace") if data is not None and (req.arg("path") or "").lower().endswith(".md") else None
                    unused()
                    return Response.json({"error": "the page changed meanwhile", "blob": now, "text": text}, 409)
                mtime = self._fs(tree.write, req.arg("path"), req.body)
        else:
            mtime = self._fs(tree.write, req.arg("path"), req.body)
        # E6: a page's every saved version is stored as a git object, and its id returned: the base
        # a later three-way merge can start from (the offline queue sends it back).
        if (req.arg("path") or "").lower().endswith(".md"):
            local = self.cfg.mode == "local"  # your own checkout: only git itself writes in its .git
            try:
                if local or not tree.store(req.body):
                    (self.local_git if local else self.git).out(["hash-object", "-w", "--stdin"], cwd=tree.root, stdin=req.body)
            except (GitError, OSError):
                with tree.lock:  # a removal under way holds it until the copy is all gone
                    there = os.path.isdir(tree.root)
                if there:
                    raise
                raise HTTPError(401, "log in again") from None  # the person was removed just now
            if not local:
                self.gitsvc.stored(account, req.arg("path"), blob_id(req.body))
        # The id the conditional write above compares with (git's SHA-1 blob id, whatever the repo's format).
        return Response.json({"mtime": mtime, "blob": blob_id(req.body), **more})

    def api_presence(self, req):
        s = self._editor(req)
        d = req.json()
        pid, path = d.get("pid"), d.get("path")
        if not Presence.valid_pid(pid) or not (path is None or (isinstance(path, str) and 0 < len(path) <= MAX_PATH)):
            raise HTTPError(400, "bad presence")
        if self.cfg.mode == "local":  # one person: nobody to show
            return Response.json({"people": []})
        if d.get("gone") is True:
            self.presence.leave(s.account, pid)
            return Response.json({"people": []})
        name = (s.info.get("name") or s.info.get("login") or "Someone")[:80]
        have = d.get("have")
        return Response.json(self.presence.update(s.account, name, pid, path, have if type(have) is int else None))

    def api_fs_mkdir(self, req):
        tree = self._tree(req)
        path = req.json().get("path")
        new = not self._fs(tree.exists, path) if isinstance(path, str) else False
        if new:  # the folders above it are made too, up to hundreds in one request
            parts = path.split("/")
            there = next((i for i in range(len(parts)) if not self._fs(tree.exists, "/".join(parts[:i + 1]))), len(parts))
            with self._room(req.session.account, ENTRY * (len(parts) - there)):
                self._fs(tree.mkdir, path)
        else:
            self._fs(tree.mkdir, path)
        if new:  # no file changed, so nothing else tells this person's other windows
            self.events.publish(req.session.account, "changed", {"paths": [path]})
        # git keeps no empty folders: a new one gets a README.md titled after it (its landing page).
        name = posixpath.basename(path) if new else ""
        # Not in the templates folder at the top: every page there is offered as a template.
        readme = (bool(name) and not name.startswith(".") and name.lower() != "assets" and not path.startswith(TRASH)
                  and path.lower() != self.cfg.templates.lower())
        if readme:
            self._fs(tree.write, path + "/README.md", f"# {mdindex.title_from_name(path + '/README.md')}\n".encode())
        return Response.json({"ok": True, "readme": readme})

    def api_fs_move(self, req):
        tree = self._tree(req)
        d = req.json()
        account, to = req.session.account, d.get("to")
        if isinstance(to, str) and to.startswith(TRASH + "/"):  # deleting: whatever room is left
            self._fs(tree.move, d.get("from"), to)
        else:
            with self._room(account, 0, True):
                self._fs(tree.move, d.get("from"), to)
        # Links to what moved (and the moved pages' own relative links) are rewritten (same commit).
        relinked = self._fs(relink.relink, tree, d["from"], d["to"], self._finder(account))
        self.quota.note(account, sum(tree.size(p) for p in relinked))  # git keeps them as they were too
        # A folder renamed while its README is still the generated one: the title follows the name.
        if not d["to"].startswith(TRASH) and self._fs(tree.exists, d["to"] + "/README.md"):
            readme = d["to"] + "/README.md"
            data, _, _ = self._fs(tree.read, readme)
            if data == f"# {mdindex.title_from_name(d['from'] + '/README.md')}\n".encode():
                self._fs(tree.write, readme, f"# {mdindex.title_from_name(readme)}\n".encode())
        return Response.json({"ok": True, "relinked": relinked})

    def _finder(self, account):
        """For relinking: the pages that mention a name, and those under a path, from git (one
        call each, all files in the working copy: committed or not, ignored too)."""
        r = self.gitsvc.repo(account)
        if not r:
            return None

        def split(out: bytes) -> list[str]:
            return [p for p in out.decode("utf-8", "replace").split("\0") if p]

        def find(names, under):
            pats = [a for n in names for a in ("-e", n)]
            p = r.g(["grep", "-z", "-l", "-I", "-F", "--untracked", "--no-exclude-standard", *pats], check=False)
            q = r.g(["ls-files", "-z", "--cached", "--others", "--", under], check=False)
            if p.returncode not in (0, 1) or q.returncode != 0:
                return None  # relink opens every page instead
            return split(p.stdout), split(q.stdout)

        return find

    def api_fs_remove(self, req):
        tree = self._tree(req)
        d = req.json()
        freed = self._fs(tree.remove, d.get("path"), bool(d.get("recursive")))
        self.quota.note(req.session.account, -freed)
        return Response.json({"ok": True})

    def api_logout(self, req):
        gone = at_host = False
        if req.session:
            at_host = req.session.grant
            everywhere = req.json().get("everywhere") is True
            gone = self.auth.logout(req.session, everywhere)
            if everywhere:  # its open pages hear it now, not at their next sign of life
                self.events.publish(req.session.account, "logout", {"reason": "you logged out on all your devices", "leave": True})
            audit.info("logout%s: %s from %s", " everywhere" if everywhere else "", req.session.account, req.client)
        # `token_deleted`: the page says then that the token still works on the host.
        # `at_host`: that the browser is still signed in at the host.
        return Response.json({"ok": True, "token_deleted": gone, "at_host": at_host}, headers=[self.cookie(None)])


def util_compare(a: str, b: str) -> bool:
    return isinstance(a, str) and isinstance(b, str) and hmac.compare_digest(a.encode(), b.encode())
