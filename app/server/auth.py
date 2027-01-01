"""Login, self-registration and account removal.

Token hosts: the user pastes a host token; the host says who they are (immutable account id) and
what they may do (editor = write, viewer = read). Or they log in at the host itself (oauth.py), and the
server gets tokens of its own, for that session alone. Editors need a record in the users file and
register themselves on first login; viewers get no record and are identified per session.

Server-hosted repos (no tokens): everyone is an editor. Registration needs an invite code (unless
open registration is on) and gives either a server-issued access key or a secret the user chose.

Local mode: one user, logged in by the launch link the server opens.
"""

import logging
import os
import secrets
import shutil
import threading
import weakref
from dataclasses import dataclass

from . import util
from .accounts import AccountError
from .gitrun import GitError
from .hosts import BadToken, Bearer, Check, HostError, Identity
from .locks import lock_at
from .oauth import Grant, Provider, Refused
from .tokenstore import MAX_TOKEN, PAD, GrantStore, xor
from .users import LOGIN, USERS_PATH, NameTaken, ProtectedBranch, ReviewPending, User, UsersError, UsersUnreadable, add_user, clean_text, remove_user, valid_email

log = logging.getLogger("docs-editor")
audit = logging.getLogger("docs-editor.audit")

PENDING_TTL = 600
LIVE_FOR = 900  # seconds a token stays in memory after the account's last request or event-stream ping
LAUNCH_TTL = 60
RENEW_BEFORE = 300  # a token from a login at the host is renewed this many seconds before its end
RENEW_AGAIN = 30  # seconds to leave the host alone after renewing failed for another reason than a refusal
SWEEP_EVERY = 60  # seconds between looks for tokens in memory whose sessions have all ended


class AuthError(Exception):
    def __init__(self, msg: str, status: int = 400, data: dict | None = None):
        super().__init__(msg)
        self.status = status
        self.data = data  # more about it, for the login page


@dataclass
class Started:
    cookie: str
    session: object
    warnings: list
    access_key: str | None = None


@dataclass
class Live:
    """A token in memory, for work without a request."""

    token: str
    user: str  # the name git sends with it
    until: int  # when it is dropped
    session: str = ""  # the login at the host it is from, and the key to that one's record
    uk: bytes = b""


class Lock:
    """One that a weak reference can be held to."""

    def __init__(self):
        self.lock = threading.Lock()


class Auth:
    def __init__(self, cfg, tokens, sessions, accounts, mirror, adapter, grants: GrantStore | None = None, provider: Provider | None = None):
        self.cfg = cfg
        self.grants = grants
        self.provider = provider  # logging in at the host; None: not on this server
        self._renewing = weakref.WeakValueDictionary()  # session -> the lock for renewing its tokens
        self._failed = {}  # session -> when renewing failed (the host couldn't be reached)
        self.tokens = tokens
        self.sessions = sessions
        self.accounts = accounts
        self.mirror = mirror
        self.adapter = adapter
        self.marks = util.ensure_dir(os.path.join(cfg.secrets_dir, "registered"))
        self._pending = {}  # ticket -> (expires, token, check): memory only, never on disk
        self._lock = threading.Lock()
        self._marked = object()  # another one after every registration
        self._reconciled = None  # (_marked, the marks folder's time, main's commit) as reconcile() last found everyone in order
        self._live: dict[str, Live] = {}  # account -> its token: memory only (N3)
        self._checked = {}  # viewer's account, or session for a login at the host -> when its token was last checked there
        self.on_purge = lambda account: None  # set by the app: forget the account's git state
        self.on_over = lambda account: None  # set by the app: tell the account's pages that the host ended a login
        self.on_drop = lambda account: None  # set by the crew: the worker that has the account's token drops it
        self.copy_lock = None  # set by the app: account -> the lock of its working copy
        mirror.has_editors = lambda: bool(self.registered_accounts())
        self._launch = None  # local mode: (token, expires)
        self._swept = 0
        # Storing a token with its session, and deleting one because no session is left, are each one
        # step: for every process (the workers, an admin command).
        self._records = lock_at(cfg.lock_path("tokens"))

    # ---- token hosts -------------------------------------------------------------------

    def _check(self, token: str):
        if not self.adapter:
            raise AuthError("this server does not use host tokens")
        if "token" not in self.cfg.login_methods:
            raise AuthError(f"this server takes no tokens: log in with {self.provider.label}", 403)
        token = token.strip() if isinstance(token, str) else ""
        if len(token) < 8:
            raise AuthError("paste a token")
        if not all("!" <= c <= "~" for c in token):  # it goes into a request header
            raise AuthError("a token is one line of letters, digits and signs, without spaces: copy it again")
        if len(token) > MAX_TOKEN:
            raise AuthError(f"this token is too long: {len(token)} characters, and the server keeps {MAX_TOKEN} at most")
        try:
            check = self.adapter.check(token)
        except BadToken:
            raise AuthError("the host rejected this token", 401) from None
        except HostError as e:
            raise AuthError(f"could not check the token with the host: {e}", 502) from None
        if check.role is None:
            raise self._no_access(check, "this account has no access to the repository")
        self._rules(check)
        return token, check

    def _rules(self, check) -> None:
        """What the administrator asks of tokens (upstream.token_max_days, upstream.classic_tokens)."""
        if check.classic and not self.cfg.classic_tokens:
            raise AuthError("this server takes no classic tokens: make a fine-grained one, for this repository only", 403)
        days = self.cfg.token_max_days
        if not days:
            return
        if not check.expiry_told:
            raise AuthError(f"this server only takes tokens that expire within {days} days, and the host doesn't say when this one does", 403)
        if check.expires is None or check.expires > util.now() + (days + 1) * 86400:  # a day more: hosts round up to a whole one
            has = "has no expiry date" if check.expires is None else "expires later"
            raise AuthError(f"this server only takes tokens that expire within {days} days, and this one {has}: make a new one", 403)

    @staticmethod
    def _same(account: str | None, expected: str | None, login: str = "") -> None:
        """Logging in again in an open page is for the person whose page it is."""
        if expected is not None and account is not None and account != expected:
            raise AuthError("that is someone else's login, and the page is for the account it was opened with", 403, {"other": login} if login else None)

    def login_is_old(self, session) -> bool:
        """Whether publishing needs a new login first (server.publish_login_hours)."""
        hours = self.cfg.publish_login_hours
        return self.cfg.mode == "server" and hours > 0 and util.now() - session.created > hours * 3600

    def login_kind(self, session) -> str:
        if self.cfg.mode == "local":
            return "local"  # the link in the terminal
        if self.cfg.token_host:
            return "token" if "token" in self.cfg.login_methods and not (session.grant and self.provider) else "oauth"
        return self.accounts.login_kind(session.account)

    def _git_user(self, check) -> str:
        return self.adapter.git_username(check.identity)

    def login_token(self, token: str, expected: str | None = None) -> Started | dict:
        token, check = self._check(token)
        return self._enter(token, check, expected)

    def login_oauth(self, code: str, verifier: str, redirect: str, expected: str | None = None) -> Started | dict:
        """Back from the host with a code (oauth.py): the same as with a pasted token, from here on."""
        try:
            grant = self.provider.exchange(code, verifier, redirect)
        except Refused:
            raise AuthError(f"{self.provider.label} no longer accepts this login: try again", 401) from None
        except HostError as e:
            raise AuthError(str(e), 502) from None
        try:
            return self._enter_with(grant, expected)
        except AuthError:  # nobody here uses it, so it shouldn't go on working there
            self._take_back(grant)
            raise

    def _enter_with(self, grant: Grant, expected: str | None) -> Started | dict:
        try:
            check = self.adapter.check(grant.access)
        except BadToken:
            raise AuthError(f"{self.provider.label} let you in, but the repository's host doesn't accept the login; the administrator has to look at the app's permissions", 403) from None
        except HostError as e:
            raise AuthError(f"could not ask the host about your access: {e}", 502) from None
        if check.role is None:
            raise self._no_access(check)
        return self._enter(grant, check, expected)

    def _no_access(self, check, msg: str = "") -> AuthError:
        """Somebody the host knows, and doesn't show the repository to. The login page tells them what they can do."""
        why, link = self.adapter.no_access()
        return AuthError(msg or why, 403, {"no_access": {"login": check.identity.login, "link": link}})

    def _enter(self, login: str | Grant, check: Check, expected: str | None) -> Started | dict:
        """Somebody the host knows, with a pasted token or a grant."""
        token = login.access if isinstance(login, Grant) else login
        ident = check.identity
        account = util.account_key(ident.host, ident.id)
        self._same(account, expected, ident.login)
        if check.role == "editor":
            self._refresh(token, self._git_user(check))
            user = self._find(ident.host, ident.id)
            if not user:
                ticket = secrets.token_urlsafe(24)
                with self._lock:
                    self._prune_pending()
                    self._pending[ticket] = (util.now() + PENDING_TTL, login, check)
                return {"register": True, "ticket": ticket, "login": ident.login, "name": ident.name, "email": ident.email, "warnings": check.warnings}
            self._mark(account)
            info = {"host": ident.host, "login": user.login, "name": user.name, "email": user.email}
        else:
            info = {"host": ident.host, "login": ident.login, "name": ident.name, "email": ident.email}
        return self._start(account, check.role, info, login, check.warnings)

    def register_token(self, ticket: str, name: str, email: str) -> Started:
        if not valid_email(email):
            raise AuthError("enter a valid email address for your commits")  # before the ticket is used up: they try again
        with self._lock:
            self._prune_pending()
            entry = self._pending.pop(ticket, None) if isinstance(ticket, str) else None
        if not entry:
            raise AuthError("the registration expired; log in again", 410)
        _, login, check = entry
        token = login.access if isinstance(login, Grant) else login
        ident = check.identity
        name = clean_text(name, 200) or ident.name
        user = User(ident.host, ident.id, ident.login, name, email, util.now())
        try:
            self.mirror.change_users(add_user(user), f"Register {ident.login} in the docs editor", (name, email), token, self._git_user(check), self.adapter)
        except ReviewPending as e:
            self._take_back(login)
            where = f" ({e.url})" if e.url else ""
            raise AuthError(f"The main branch is protected, so a pull request that adds you was opened{where}. Log in again once it is merged.", 409) from None
        except ProtectedBranch:
            self._take_back(login)
            raise AuthError("the main branch is protected, so registration cannot be committed yet; ask a maintainer to add you to .docs-editor/users.json", 409) from None
        except (UsersError, GitError, OSError) as e:
            with self._lock:
                self._pending[ticket] = entry  # the host was away, for instance: they try again, until it runs out
            if isinstance(e, NameTaken):
                raise AuthError(str(e), 409) from None
            raise AuthError(f"registration failed: {e}", 502) from None
        account = user.account
        self._mark(account)
        return self._start(account, "editor", {"host": ident.host, "login": ident.login, "name": name, "email": email}, login, check.warnings)

    def _start(self, account, role, info, login, warnings) -> Started:
        if isinstance(login, Grant):  # its own record, and nobody else's business: the other sessions go on
            uk = secrets.token_bytes(PAD)
            with self._records:
                cookie, session = self.sessions.create(account, role, info, self.grants.share(uk), grant=True)
                self.grants.write(session.id, uk, login.to_text())
            with self._lock:
                self._checked[session.id] = util.now()  # the host was just asked
            return Started(cookie, session, warnings)
        token = login
        with self._lock:
            self._checked[account] = util.now()
        with self._records:
            uk, changed = self.tokens.put(account, token)
            if changed:
                self.sessions.delete_account(account, pasted=True)  # a new token ends the sessions with the old one
            cookie, session = self.sessions.create(account, role, info, self.tokens.share(uk))
        if changed:
            self.drop_token(account)
            self.on_drop(account)
        return Started(cookie, session, warnings)

    def _prune_pending(self):
        t = util.now()
        for k in [k for k, v in self._pending.items() if v[0] < t]:
            self._take_back(self._pending.pop(k)[1])

    def git_user(self, session) -> str:
        """The user name git sends with the session's token (some hosts want the login)."""
        if not self.adapter:
            return ""
        i = session.info
        return self.adapter.git_username(Identity(i.get("host", ""), "", i.get("login", ""), i.get("name", ""), i.get("email", "")))

    # ---- tokens kept in memory for background work (N3) ---------------------------------------

    def keep(self, session) -> bool:
        """Called on every request of an editor session, and by its open event stream: keeps the
        rebuilt token in memory for LIVE_FOR seconds, so background fetches and backup pushes can
        use it. It is never written anywhere. Nobody waits for the host here: a login's tokens are
        renewed beside the request. False: the login is over, and the session with it."""
        if not self.cfg.token_host or session.role != "editor":
            return True
        token = self.token_now(session)
        if token:
            sid, uk = (session.id, xor(session.s, session.p)) if session.grant else ("", b"")
            with self._lock:
                self._live[session.account] = Live(token, self.git_user(session), util.now() + LIVE_FOR, sid, uk)
        return token is not None or not session.grant

    def token_now(self, session) -> str | None:
        """token_for, without ever waiting for the host: the token may have ended, and is being renewed."""
        if not session.grant or not session.s or not session.p:
            return self.token_for(session)
        sid, uk = session.id, xor(session.s, session.p)
        g = self._grant(sid, uk)
        if not g or not g.lasts(0) and not self._renewable(g):
            return self._access(session.account, sid, uk)  # which ends it, without the host
        if not g.lasts(RENEW_BEFORE) and self._renewable(g) and not self._failed_just_now(sid) and not self._lock_of(sid).lock.locked():
            threading.Thread(target=self._access, args=(session.account, sid, uk), name="renew", daemon=True).start()
        return g.access

    def live_token(self, account: str) -> tuple[str, str] | None:
        """(token, git user name) while the account is active, else None (and the copy is wiped)."""
        with self._lock:
            live = self._live.get(account)
            if live and live.until < util.now():
                del self._live[account]
                live = None
        if not live:
            return None
        if live.session:
            token = self._access(account, live.session, live.uk)
            if not token:
                return None
            live.token = token
        return live.token, live.user

    def sweep(self) -> None:
        """Called every few seconds: tokens whose time in memory is over go then, not when something
        next asks for them. Once a minute also those whose sessions were all ended meanwhile (by an
        admin command, which is another process)."""
        with self._lock:
            t = util.now()
            self._prune_pending()
            for a in [a for a, live in self._live.items() if live.until < t]:
                del self._live[a]
            if t - self._swept < SWEEP_EVERY:
                return
            self._swept, lives = t, dict(self._live)
            for times, over in ((self._failed, RENEW_AGAIN), (self._checked, self.cfg.fetch_interval)):
                for k in [k for k, at in times.items() if t - at > over]:
                    del times[k]
        for a, live in lives.items():
            if not (self.grants.stored(live.session) if live.session else self.tokens.stored(a)):
                self.drop_token(a, live.session)

    def drop_token(self, account: str, session: str | None = None) -> None:
        """`session`: only if the copy is from that login at the host ("": only if it is a pasted token's)."""
        with self._lock:
            live = self._live.get(account)
            if live and session in (None, live.session):
                del self._live[account]

    def revoke(self, account: str, why: str = "write access removed on the host", pasted: bool = False) -> None:
        """The host no longer gives this account the access it logged in with: end its sessions (S4).
        Or it no longer accepts the pasted token (`pasted`): end those that use it. What is stored for
        them goes too; the working copy, draft branch and settings stay for when the person logs in again."""
        audit.warning("%s: %s logged out", why, account)
        self.sessions.delete_account(account, pasted=pasted)
        self.drop_token(account, "" if pasted else None)
        self.tokens.delete(account)
        if not pasted:
            self.forget_unused(account)  # the records of its logins at the host

    # ---- logins at the host: each session has its own tokens, which are renewed in time ---------

    def _access(self, account: str, sid: str, uk: bytes, bad: str | None = None) -> Bearer | None:
        """The access token of a login at the host, renewed when its end is near, or because the host
        refused it (`bad`). None: the login is over, and its session was ended. Raises HostError only
        with `bad`: then there is no token that works."""
        def good(g: Grant, room: int) -> bool:
            return g.access != bad and g.lasts(room)

        g = self._grant(sid, uk)
        if g and good(g, RENEW_BEFORE):
            return g.access
        one = self._lock_of(sid)
        # While one renews, the others go on with the token there is, as long as it works.
        if not one.lock.acquire(blocking=not g or not good(g, 30)):
            return g.access
        try:
            g = self._grant(sid, uk)
            if not g:
                if self.sessions.get(sid):
                    return self._over(account, sid, "its tokens can't be read")
                self.drop_token(account, sid)  # ended meanwhile, by a logout or an administrator
                return None
            if good(g, RENEW_BEFORE):  # another request did it
                return g.access
            if not self._renewable(g):  # good until its end
                return g.access if good(g, 0) else self._over(account, sid, "it can't be renewed")
            if self._failed_just_now(sid):
                if bad:
                    raise HostError(f"{self.provider.label} could not be reached to renew the login")
                return g.access
            try:
                new = self.provider.renew(g)
            except Refused as e:
                return self._over(account, sid, f"{self.provider.label} doesn't renew it ({e})")
            except HostError as e:
                self._failed[sid] = util.now()
                log.warning("a login of %s could not be renewed: %s", account, e)
                if bad:
                    raise
                return g.access
            with self._records:
                if not self.sessions.get(sid):  # ended meanwhile: nothing may be left of it
                    return None
                self.grants.write(sid, uk, new.to_text())
            return new.access
        finally:
            one.lock.release()

    def _grant(self, sid: str, uk: bytes) -> Grant | None:
        text = self.grants.read(sid, uk)
        return Grant.from_text(text) if text else None

    def _lock_of(self, sid: str) -> Lock:
        with self._lock:
            return self._renewing.setdefault(sid, Lock())

    def _renewable(self, g: Grant) -> bool:
        return bool(g.refresh and self.provider)

    def _failed_just_now(self, sid: str) -> bool:
        return util.now() - self._failed.get(sid, 0) < RENEW_AGAIN

    def _over(self, account: str, sid: str, why: str) -> None:
        audit.warning("a login at the host is over, %s: %s logged out", why, account)
        self._end(sid)
        self.drop_token(account, sid)
        self.on_over(account)

    def _end(self, sid: str) -> None:
        """End one session, with the tokens it has to itself."""
        with self._records:
            self.sessions.delete(sid)
            self.grants.delete(sid)

    def refused(self, account: str, token: str, session=None) -> str | None:
        """The host answered that it doesn't know `token`. The one to use instead, or None: then there
        is none, and the sessions that used it were ended. Raises HostError when the host can't be asked.
        `session`: whose token it is, if not the one in memory."""
        if not isinstance(token, Bearer):
            with self._lock:
                live = self._live.get(account)
            if live and not live.session and live.token != token:  # a new one was pasted meanwhile
                return live.token
            self.revoke(account, "the host no longer accepts the token", pasted=True)
            return None
        if session:
            return self._access(account, session.id, xor(session.s, session.p), token)
        with self._lock:
            live = self._live.get(account)
        if not live:
            return None
        return self._access(account, live.session, live.uk, token) if live.session else live.token

    def ask_host(self, account: str, token: str, session=None) -> tuple[Check, str]:
        """(who the token is and what it may do, the token that works now). Raises BadToken when the
        login is over, after ending it. A token may be renewed by another request at that very moment."""
        try:
            return self.adapter.check(token), token
        except BadToken:
            sid = session.id if session else self._live_session(account)
            token = self.refused(account, token, session)
            if not token:
                raise
        try:
            return self.adapter.check(token), token
        except BadToken:  # a new one, and refused as well
            if isinstance(token, Bearer) and sid:
                self._over(account, sid, "the host refuses its new token")
            raise

    def _live_session(self, account: str) -> str:
        with self._lock:
            live = self._live.get(account)
        return live.session if live else ""

    def viewer_allowed(self, session) -> bool:
        """Viewers have no background fetch to check their access, so a request asks the host
        again, at most once per fetch interval for each token. False: the host refused the token,
        or the account no longer has access, and its sessions have ended. A host that can't be
        reached changes nothing (that is not a refusal)."""
        if not self.adapter or session.role != "viewer":
            return True
        with self._lock:
            t, whose = util.now(), session.id if session.grant else session.account
            if t - self._checked.get(whose, 0) < self.cfg.fetch_interval:
                return True
            self._checked[whose] = t
        token = self.token_for(session)
        if not token:  # the stored token is gone or newer than this session
            self._end(session.id)
            return False
        try:
            check, _ = self.ask_host(session.account, token, session if session.grant else None)
        except BadToken:
            self._end(session.id)
            return False
        except HostError:
            return True
        ident = check.identity
        if util.account_key(ident.host, ident.id) != session.account or check.role is None:
            self.revoke(session.account, "read access removed on the host")
            return False
        return True

    def token_for(self, session) -> str | None:
        """The session's host token, rebuilt in memory from the cookie share (None without one, or
        when the host ended the login)."""
        if not session.s or not session.p:
            return None
        if session.grant:
            return self._access(session.account, session.id, xor(session.s, session.p))
        return self.tokens.token(session.account, session.s, session.p)

    # ---- server-hosted repos (no tokens) -------------------------------------------------

    def _need_hosted(self):
        if self.cfg.kind != "hosted":
            raise AuthError("this server logs in with host tokens")

    def register_local_account(self, invite, login, name, email, method, secret=None) -> Started:
        self._need_hosted()
        if method not in ("key", "secret"):
            raise AuthError("choose an access key or your own secret")
        if method == "secret":
            try:
                self.accounts.check_secret(secret)
            except AccountError as e:
                raise AuthError(str(e)) from None
        if not isinstance(login, str) or not LOGIN.fullmatch(login):
            raise AuthError("the account name may use letters, digits, '.', '_' and '-' (up to 39)")
        if not valid_email(email):
            raise AuthError("enter a valid email address for your commits")
        name = clean_text(name, 200) or login
        claim = None
        if invite or not self.cfg.open_registration:
            claim = self.accounts.claim_invite(invite)
            if not claim:
                raise AuthError("the invite code is unknown, used or expired", 403)
        ok, account = False, None
        try:
            self._refresh(None, "")
            if self._find_login(login):
                raise AuthError("that account name is taken", 409)
            user = User("server", secrets.token_hex(8), login, name, email, util.now())
            account = user.account

            def register(users):  # checked again here, under the users file's lock, against what is committed
                low = login.lower()
                if any(u.host == "server" and u.login.lower() == low for u in users):
                    raise AuthError("that account name is taken", 409)
                return add_user(user)(users)

            # The login first: once the record is on main the name is taken, so nothing may fail after it.
            key = self.accounts.issue_key(account) if method == "key" else None
            try:
                if method == "secret":
                    self.accounts.set_secret(account, secret)
                self.mirror.change_users(register, f"Register {login} in the docs editor", (name, email))
            except AccountError as e:
                raise AuthError(str(e), 503) from None
            except NameTaken as e:
                raise AuthError(str(e), 409) from None
            except (UsersError, GitError, OSError) as e:
                raise AuthError(f"registration failed: {e}", 502) from None
            self._mark(account)
            ok = True
        finally:
            if account and not ok:
                self.accounts.delete(account)
            if claim:
                self.accounts.release_invite(claim, ok)
        cookie, session = self.sessions.create(account, "editor", {"host": "server", "login": login, "name": name, "email": email})
        return Started(cookie, session, [], key)

    def login_key(self, key: str, expected: str | None = None) -> Started:
        self._need_hosted()
        account = self.accounts.login_key(key)
        self._same(account, expected)
        return self._start_local(account)

    def login_secret(self, login: str, secret: str, expected: str | None = None) -> Started:
        self._need_hosted()
        self._refresh(None, "")
        user = self._find_login(login) if isinstance(login, str) else None
        try:
            ok = self.accounts.login_secret(user.account if user else None, secret)
        except AccountError as e:
            raise AuthError(str(e), 503) from None
        if ok and user:
            self._same(user.account, expected)
        return self._start_local(user.account if ok and user else None)

    def _start_local(self, account) -> Started:
        if not account:
            raise AuthError("that login is not valid", 401)
        self._refresh(None, "")
        host, _, ident = account.partition("-")
        user = self._find(host, ident)
        if not user:
            if not self._ask_users(self.mirror.missing, [account]):
                raise AuthError(f"your record in {USERS_PATH} can't be read; a maintainer has to repair it", 502)
            self.purge(account)  # removed from the users file: removed completely
            raise AuthError("that login is not valid", 401)
        cookie, session = self.sessions.create(account, "editor", {"host": "server", "login": user.login, "name": user.name, "email": user.email})
        return Started(cookie, session, [])

    # ---- local mode ----------------------------------------------------------------------

    def new_launch_token(self) -> str:
        t = secrets.token_urlsafe(32)
        self._launch = (t, util.now() + LAUNCH_TTL)
        return t

    def claim_launch(self, t: str, name=lambda: "") -> Started:
        """The launch link works once and only for a minute. A wrong one doesn't use it up: any program
        or page on this machine can try one, and 256 random bits aren't guessed."""
        with self._lock:
            launch = self._launch
            good = launch and isinstance(t, str) and launch[1] >= util.now() and secrets.compare_digest(t.encode("utf-8", "replace"), launch[0].encode())
            if good:
                self._launch = None
        if not good:
            raise AuthError("this launch link is used or expired; restart the app for a new one", 403)
        cookie, session = self.sessions.create("local-user", "editor", {"host": "local", "login": os.environ.get("USER", "me"), "name": name(), "email": ""})
        return Started(cookie, session, [])

    # ---- shared ----------------------------------------------------------------------------

    def _refresh(self, token, username):
        try:
            fetched = self.mirror.refresh(token, username, force=True)
        except Exception as e:  # GitError or OSError: upstream unreachable or refused
            raise AuthError(f"could not read the repository: {e}", 502) from None
        if fetched:
            self.reconcile()

    @staticmethod
    def _ask_users(ask, *a):
        """An answer from the users file, for a login: without it nobody can log in, or be refused."""
        try:
            return ask(*a)
        except (UsersError, GitError) as e:
            raise AuthError(str(e), 502) from None

    def _find(self, host, ident):
        return self._ask_users(self.mirror.find, host, ident)

    def _find_login(self, login):
        return self._ask_users(self.mirror.find_login, "server", login)

    def _mark(self, account):
        util.atomic_write(os.path.join(self.marks, account), b"")
        self._marked = object()  # after it: compared again, should main have moved meanwhile

    def registered_accounts(self) -> list[str]:
        return sorted(n for n in os.listdir(self.marks) if util.valid_account_key(n))

    def logout(self, session, everywhere: bool = False) -> bool:
        """End this session, or all of the account's. Whether its stored pasted token went too: with the last one."""
        had = self.tokens.stored(session.account)
        if session.grant and session.p and self.provider:
            self._tell_host(session, everywhere)
        if everywhere:
            self.sessions.delete_account(session.account)
        else:
            self._end(session.id)
        left = self.forget_unused(session.account)
        self.drop_token(session.account)  # another open session brings it back with its next request
        self.on_drop(session.account)
        return had and not left

    def end(self, session) -> None:
        """End a session from another one of the same account. Its tokens can't be read without its own
        cookie, so a host they are from isn't told: they are deleted here."""
        self._end(session.id)
        self.forget_unused(session.account)
        self.drop_token(session.account)
        self.on_drop(session.account)

    def _tell_host(self, session, everywhere: bool) -> None:
        """Have the host forget the login of a session that ends: what is stored here is deleted anyway."""
        grant = self._grant(session.id, xor(session.s, session.p))
        if grant:
            self._take_back(grant, everywhere)

    def _take_back(self, grant: str | Grant, everywhere: bool = False) -> None:
        """Have the host forget a login, without waiting for it. A pasted token (str) is its owner's business."""
        if not isinstance(grant, Grant) or not self.provider:
            return

        def tell():
            try:
                g = grant if grant.lasts(0) or not grant.refresh else self.provider.renew(grant)  # it takes a token that works
                self.provider.revoke(g, everywhere)
            except Refused:
                pass  # forgotten already
            except HostError as e:
                log.warning("the host was not told of a logout: %s", e)

        threading.Thread(target=tell, name="revoke", daemon=True).start()

    def replaced(self, old, new) -> None:
        """Somebody logged in (`new`) in a browser that still had a session (`old`): that one is over."""
        if old.account == new.account:
            self._end(old.id)
            self.forget_unused(old.account)  # a pasted token it was the last one to use
        else:
            self.logout(old)

    def forget_unused(self, account: str) -> bool:
        """Delete what is stored and nobody can unlock any more: the account's pasted token when no
        session is left that uses it (the next login brings it again), and the tokens of logins at the
        host whose session is gone. Returns whether the pasted token is still in use."""
        self._forget_grants()
        with self._records:
            if any(s.account == account and not s.grant for s in self.sessions.all()):
                return True
            self.tokens.delete(account)
            return False

    def _forget_grants(self) -> None:
        with self._records:
            there = self.sessions.ids()
            for sid in self.grants.accounts():
                if sid not in there:
                    self.grants.delete(sid)

    def tidy(self) -> None:
        """Now and then: sessions whose time is over, and the stored tokens nobody has a session for."""
        self.sessions.prune()
        stored = self.tokens.accounts()  # before the sessions: one stored later isn't looked at
        used = {s.account for s in self.sessions.all() if not s.grant} if stored else set()
        for a in stored:
            if a not in used:
                self.forget_unused(a)
        self._forget_grants()

    def purge(self, account: str) -> None:
        """Remove everything the server keeps for an account: sessions, token, logins, working copy."""
        if not util.valid_account_key(account):
            return
        audit.warning("user removed: %s (sessions, logins and working copy deleted)", account)
        self.on_purge(account)
        self.sessions.delete_account(account)
        self.drop_token(account)
        self.on_drop(account)
        self.forget_unused(account)
        self.accounts.delete(account)
        util.remove(os.path.join(self.marks, account))
        work = os.path.join(self.cfg.data_dir, "users", account)
        with self.copy_lock(account) as lock:  # what is being saved or committed there finishes first
            if os.path.isdir(work) and not os.path.islink(work):
                shutil.rmtree(work)
            lock.delete_file()

    def reconcile(self) -> list[str]:
        """After a mirror refresh: registered accounts whose record is gone are removed (N5).
        Viewers have no record and are not affected. A users file that can't be read removes nobody."""
        if self.cfg.mode == "local":
            return []
        now = (self._marked, os.stat(self.marks).st_mtime_ns, self.mirror.head())  # before looking (the folder's time: another worker's)
        if not now[2] or now == self._reconciled:  # no upstream main yet, or the same one: nothing to compare
            return []
        try:
            gone = self.mirror.missing(self.registered_accounts())
        except UsersUnreadable as e:
            log.error("nobody is removed: %s", e)  # once: it is as it is until main changes
            self._reconciled = now
            return []
        except GitError as e:
            log.error("nobody is removed, the users file could not be read: %s", e)
            return []
        for a in gone:
            self.purge(a)
        self._reconciled = now
        return gone

    def remove_user(self, account: str, token: str | None = None, username: str = "") -> bool:
        """Admin removal: takes effect at once on this server, and removes the record upstream
        (server-hosted repos directly; token hosts need an editor's token)."""
        host, _, ident = account.partition("-")
        self.purge(account)
        if self.cfg.kind == "hosted" or token:
            return self.mirror.change_users(remove_user(host, ident), f"Remove {account} from the docs editor", ("docs-editor admin", "admin@docs-editor.invalid"), token, username)
        return False
