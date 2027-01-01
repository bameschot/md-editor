"""Login, self-registration and account removal.

Token hosts: the user pastes a host token; the host says who they are (immutable account id) and
what they may do (editor = write, viewer = read). Editors need a record in the users file and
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
from dataclasses import dataclass

from . import util
from .accounts import AccountError
from .gitrun import GitError
from .hosts import BadToken, HostError, Identity
from .locks import lock_at
from .tokenstore import MAX_TOKEN
from .users import LOGIN, USERS_PATH, ProtectedBranch, ReviewPending, User, UsersError, UsersUnreadable, add_user, clean_text, remove_user, valid_email

log = logging.getLogger("docs-editor")
audit = logging.getLogger("docs-editor.audit")

PENDING_TTL = 600
LIVE_FOR = 900  # seconds a token stays in memory after the account's last request or event-stream ping
LAUNCH_TTL = 60
SWEEP_EVERY = 60  # seconds between looks for tokens in memory whose sessions have all ended


class AuthError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


@dataclass
class Started:
    cookie: str
    session: object
    warnings: list
    access_key: str | None = None


class Auth:
    def __init__(self, cfg, tokens, sessions, accounts, mirror, adapter):
        self.cfg = cfg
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
        self._live = {}  # account -> (token, git user, expires): memory only (N3)
        self._checked = {}  # account -> when a viewer's token was last checked with the host
        self.on_purge = lambda account: None  # set by the app: forget the account's git state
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
            raise AuthError("this account has no access to the repository", 403)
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
    def _same(account: str | None, expected: str | None) -> None:
        """Logging in again in an open page is for the person whose page it is."""
        if expected is not None and account is not None and account != expected:
            raise AuthError("that is someone else's login; to change accounts, log out first", 403)

    def login_is_old(self, session) -> bool:
        """Whether publishing needs a new login first (server.publish_login_hours)."""
        hours = self.cfg.publish_login_hours
        return self.cfg.mode == "server" and hours > 0 and util.now() - session.created > hours * 3600

    def login_kind(self, session) -> str:
        return "token" if self.cfg.token_host else self.accounts.login_kind(session.account)

    def _git_user(self, check) -> str:
        return self.adapter.git_username(check.identity)

    def login_token(self, token: str, expected: str | None = None) -> Started | dict:
        token, check = self._check(token)
        ident = check.identity
        account = util.account_key(ident.host, ident.id)
        self._same(account, expected)
        if check.role == "editor":
            self._refresh(token, self._git_user(check))
            user = self._find(ident.host, ident.id)
            if not user:
                ticket = secrets.token_urlsafe(24)
                with self._lock:
                    self._prune_pending()
                    self._pending[ticket] = (util.now() + PENDING_TTL, token, check)
                return {"register": True, "ticket": ticket, "login": ident.login, "name": ident.name, "email": ident.email, "warnings": check.warnings}
            self._mark(account)
            info = {"host": ident.host, "login": user.login, "name": user.name, "email": user.email}
        else:
            info = {"host": ident.host, "login": ident.login, "name": ident.name, "email": ident.email}
        return self._start(account, check.role, info, token, check.warnings)

    def register_token(self, ticket: str, name: str, email: str) -> Started:
        with self._lock:
            self._prune_pending()
            entry = self._pending.pop(ticket, None) if isinstance(ticket, str) else None
        if not entry:
            raise AuthError("the registration expired; log in again", 410)
        _, token, check = entry
        ident = check.identity
        name = clean_text(name, 200) or ident.name
        if not valid_email(email):
            raise AuthError("enter a valid email address for your commits")
        user = User(ident.host, ident.id, ident.login, name, email, util.now())
        try:
            self.mirror.change_users(add_user(user), f"Register {ident.login} in the docs editor", (name, email), token, self._git_user(check), self.adapter)
        except ReviewPending as e:
            where = f" ({e.url})" if e.url else ""
            raise AuthError(f"The main branch is protected, so a pull request that adds you was opened{where}. Log in again once it is merged.", 409) from None
        except ProtectedBranch:
            raise AuthError("the main branch is protected, so registration cannot be committed yet; ask a maintainer to add you to .docs-editor/users.json", 409) from None
        except (UsersError, GitError, OSError) as e:
            raise AuthError(f"registration failed: {e}", 502) from None
        account = user.account
        self._mark(account)
        return self._start(account, "editor", {"host": ident.host, "login": ident.login, "name": name, "email": email}, token, check.warnings)

    def _start(self, account, role, info, token, warnings) -> Started:
        with self._lock:
            self._checked[account] = util.now()  # the host was just asked
        with self._records:
            uk, changed = self.tokens.put(account, token)
            if changed:
                self.sessions.delete_account(account)  # a new token ends the account's other sessions
            cookie, session = self.sessions.create(account, role, info, self.tokens.share(uk))
        if changed:
            self.drop_token(account)
            self.on_drop(account)
        return Started(cookie, session, warnings)

    def _prune_pending(self):
        t = util.now()
        for k in [k for k, v in self._pending.items() if v[0] < t]:
            del self._pending[k]

    def git_user(self, session) -> str:
        """The user name git sends with the session's token (some hosts want the login)."""
        if not self.adapter:
            return ""
        i = session.info
        return self.adapter.git_username(Identity(i.get("host", ""), "", i.get("login", ""), i.get("name", ""), i.get("email", "")))

    # ---- tokens kept in memory for background work (N3) ---------------------------------------

    def keep(self, session) -> None:
        """Called on every request of an editor session, and by its open event stream: keeps the
        rebuilt token in memory for LIVE_FOR seconds, so background fetches and backup pushes can
        use it. It is never written anywhere."""
        if not self.cfg.token_host or session.role != "editor":
            return
        token = self.token_for(session)
        if token:
            with self._lock:
                self._live[session.account] = (token, self.git_user(session), util.now() + LIVE_FOR)

    def live_token(self, account: str) -> tuple[str, str] | None:
        """(token, git user name) while the account is active, else None (and the copy is wiped)."""
        with self._lock:
            entry = self._live.get(account)
            if entry and entry[2] < util.now():
                del self._live[account]
                entry = None
        return (entry[0], entry[1]) if entry else None

    def sweep(self) -> None:
        """Called every few seconds: tokens whose time in memory is over go then, not when something
        next asks for them. Once a minute also those whose sessions were all ended meanwhile (by an
        admin command, which is another process)."""
        with self._lock:
            t = util.now()
            self._prune_pending()
            for a in [a for a, entry in self._live.items() if entry[2] < t]:
                del self._live[a]
            if t - self._swept < SWEEP_EVERY:
                return
            self._swept, live = t, list(self._live)
        for a in live:
            if not self.tokens.stored(a):
                self.drop_token(a)

    def drop_token(self, account: str) -> None:
        with self._lock:
            self._live.pop(account, None)

    def revoke(self, account: str, why: str = "write access removed on the host") -> None:
        """The host no longer accepts the token, or no longer gives this account the access it
        logged in with: end its sessions (S4). The stored token goes too; the working copy,
        draft branch and settings stay for when the person logs in with a new token."""
        audit.warning("%s: %s logged out", why, account)
        self.sessions.delete_account(account)
        self.drop_token(account)
        self.tokens.delete(account)

    def viewer_allowed(self, session) -> bool:
        """Viewers have no background fetch to check their access, so a request asks the host
        again, at most once per fetch interval per account. False: the host refused the token,
        or the account no longer has access, and its sessions have ended. A host that can't be
        reached changes nothing (that is not a refusal)."""
        if not self.adapter or session.role != "viewer":
            return True
        with self._lock:
            t = util.now()
            if t - self._checked.get(session.account, 0) < self.cfg.fetch_interval:
                return True
            self._checked[session.account] = t
        token = self.token_for(session)
        if not token:  # the stored token is gone or newer than this session
            self.sessions.delete(session.id)
            return False
        try:
            check = self.adapter.check(token)
        except BadToken:
            self.revoke(session.account, "the host no longer accepts the token")
            return False
        except HostError:
            return True
        ident = check.identity
        if util.account_key(ident.host, ident.id) != session.account or check.role is None:
            self.revoke(session.account, "read access removed on the host")
            return False
        return True

    def token_for(self, session) -> str | None:
        """The session's host token, rebuilt in memory from the cookie share (None without one)."""
        if not session.s or not session.p:
            return None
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

    def claim_launch(self, t: str) -> Started:
        """The launch link works once and only for a minute."""
        launch, self._launch = self._launch, None
        if not launch or not isinstance(t, str) or launch[1] < util.now() or not secrets.compare_digest(t, launch[0]):
            raise AuthError("this launch link is used or expired; restart the app for a new one", 403)
        cookie, session = self.sessions.create("local-user", "editor", {"host": "local", "login": os.environ.get("USER", "me"), "name": "", "email": ""})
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
        """End this session, or all of the account's. Whether its stored token went too: with the last one."""
        had = self.tokens.stored(session.account)
        if everywhere:
            self.sessions.delete_account(session.account)
        else:
            self.sessions.delete(session.id)
        left = self.forget_unused(session.account)
        self.drop_token(session.account)  # another open session brings it back with its next request
        self.on_drop(session.account)
        return had and not left

    def replaced(self, old, new) -> None:
        """Somebody logged in (`new`) in a browser that still had a session (`old`): that one is over."""
        if old.account == new.account:
            self.sessions.delete(old.id)
        else:
            self.logout(old)

    def forget_unused(self, account: str) -> bool:
        """Delete an account's stored token when it has no session left: nobody can unlock it any more,
        and the next login brings it again. Returns whether it has a session."""
        with self._records:
            if any(s.account == account for s in self.sessions.all()):
                return True
            self.tokens.delete(account)
            return False

    def tidy(self) -> None:
        """Now and then: sessions whose time is over, and the stored tokens nobody has a session for."""
        self.sessions.prune()
        stored = self.tokens.accounts()  # before the sessions: one stored later isn't looked at
        used = {s.account for s in self.sessions.all()} if stored else set()
        for a in stored:
            if a not in used:
                self.forget_unused(a)

    def purge(self, account: str) -> None:
        """Remove everything the server keeps for an account: sessions, token, logins, working copy."""
        if not util.valid_account_key(account):
            return
        audit.warning("user removed: %s (sessions, logins and working copy deleted)", account)
        self.on_purge(account)
        self.sessions.delete_account(account)
        self.drop_token(account)
        self.on_drop(account)
        self.tokens.delete(account)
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
