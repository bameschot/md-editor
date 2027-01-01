"""Server-side sessions.

The cookie holds base64url(sid || P): a 256-bit random session id plus, for token accounts, the
256-byte pad P of the token store. The server keeps the record under SHA-256(sid), so a copy of
the server's disk holds no usable session id. Records survive a restart (the token is rebuilt
from the cookie's P), carry an HMAC with the server secret, and expire after an idle time and an
absolute lifetime.
"""

import hashlib
import hmac
import os
import secrets
import threading
from contextvars import ContextVar
from dataclasses import dataclass

from . import util
from .tokenstore import PAD, mac

SID = 32
VERSION = 1
SEEN_EVERY = 60  # seconds between updates of "last seen"
MAX_PER_ACCOUNT = 20  # sessions (browsers, devices) per account


# What the browser whose request is being answered is called ("Firefox on Windows"): for the list of
# their sessions that people see (device(), set by app._auth).
DEVICE: ContextVar[str] = ContextVar("device", default="")

_BROWSERS = (("Edg", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"), ("Firefox/", "Firefox"), ("FxiOS", "Firefox"),
             ("CriOS", "Chrome"), ("Chrome/", "Chrome"), ("Safari/", "Safari"))
_SYSTEMS = (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"), ("CrOS", "ChromeOS"), ("Mac OS", "Mac"), ("Linux", "Linux"))


def device(agent: str) -> str:
    """A browser's User-Agent in a few words, of ours: nothing of what it sent is kept."""
    browser = next((name for mark, name in _BROWSERS if mark in agent), "")
    system = next((name for mark, name in _SYSTEMS if mark in agent), "")
    return f"{browser or 'A browser'} on {system}" if system else browser


@dataclass
class Session:
    id: str  # SHA-256 of the sid, hex: the record's name, never the secret itself
    account: str
    role: str  # "editor" or "viewer"
    info: dict  # display data: login, name, email, host
    csrf: str
    created: int
    seen: int
    s: bytes | None  # S share, None for accounts without a host token
    p: bytes | None  # P share from the cookie
    grant: bool = False  # logged in at the host: its tokens are the session's own (tokenstore.GrantStore)


class SessionStore:
    def __init__(self, secrets_dir: str, key: bytes, idle_s: int, max_s: int):
        self.dir = util.ensure_dir(os.path.join(secrets_dir, "sessions"))
        self.key = key
        self.idle_s = idle_s
        self.max_s = max_s
        self._lock = threading.Lock()
        self._ids: dict[str, set[str]] | None = None  # account -> its sessions, read from the folder once

    def _mac(self, sid_hash, rec) -> str:
        return mac(self.key, "session", VERSION, sid_hash, rec["account"], rec["role"], rec["created"], rec.get("S") or "", rec["csrf"], *(["grant"] if rec.get("grant") else []))

    def create(self, account: str, role: str, info: dict, share=None, grant: bool = False) -> tuple[str, Session]:
        """Returns (cookie value, session). `share` is the token store's (P, S) or None."""
        if role not in ("editor", "viewer") or not util.valid_account_key(account):
            raise ValueError("bad session")
        sid = secrets.token_bytes(SID)
        sid_hash = hashlib.sha256(sid).hexdigest()
        p, s = share if share else (b"", None)
        t = util.now()
        rec = {
            "v": VERSION,
            "account": account,
            "role": role,
            "info": {**info, "device": DEVICE.get()},
            "csrf": secrets.token_urlsafe(32),
            "created": t,
            "seen": t,
            "S": util.b64e(s) if s else None,
        }
        if grant:
            rec["grant"] = True
        rec["mac"] = self._mac(sid_hash, rec)
        util.write_json(os.path.join(self.dir, sid_hash + ".json"), rec)
        # A cap per account (quota): logging in again and again can't fill the disk; the sessions
        # used longest ago go first.
        mine = sorted((s for s in self._of(account, sid_hash) if s.id != sid_hash), key=lambda s: s.seen)
        for s in mine[:max(0, len(mine) + 1 - MAX_PER_ACCOUNT)]:
            self.delete(s.id)
        return util.b64e(sid + p), self._session(sid_hash, rec, p or None)

    def _of(self, account: str, new: str) -> list[Session]:
        """The account's sessions, `new` (just made) included. Only this process makes them, so it can
        keep count: reading everyone's at every login would take longer the more people there are.
        Ending sessions (delete_account) goes by the folder itself."""
        with self._lock:
            if self._ids is None:
                self._ids = {}
                for s in self.all():
                    self._ids.setdefault(s.account, set()).add(s.id)
            ids = self._ids.setdefault(account, set())
            ids.add(new)
            found = [s for s in map(self._load, sorted(ids)) if s]
            self._ids[account] = {s.id for s in found}  # without those that ended meanwhile
        return found

    def _read(self, sid_hash: str) -> dict | None:
        """The record. When it was last seen is the file's time (in the record: when it was made, or
        an older version of the server wrote it). Not covered by the MAC: only the idle clock."""
        path = os.path.join(self.dir, sid_hash + ".json")
        rec = util.read_json(path)
        if rec:
            try:
                rec["seen"] = max(rec["seen"], int(os.stat(path).st_mtime))
            except FileNotFoundError:
                return None
        return rec

    def _load(self, sid_hash: str) -> Session | None:
        rec = self._read(sid_hash)
        if rec and rec.get("v") == VERSION and hmac.compare_digest(rec.get("mac", ""), self._mac(sid_hash, rec)):
            return self._session(sid_hash, rec, None)
        return None

    def _session(self, sid_hash, rec, p) -> Session:
        return Session(
            id=sid_hash,
            account=rec["account"],
            role=rec["role"],
            info=rec.get("info") or {},
            csrf=rec["csrf"],
            created=rec["created"],
            seen=rec["seen"],
            s=util.b64d(rec["S"]) if rec.get("S") else None,
            p=p,
            grant=rec.get("grant") is True,
        )

    def get(self, sid_hash: str) -> Session | None:
        """A session by its id, without its cookie (so without P)."""
        return self._load(sid_hash) if util.valid_session_id(sid_hash) else None

    def ids(self) -> set[str]:
        """Every session there is a record of, without reading any."""
        return {n[:-5] for n in os.listdir(self.dir) if n.endswith(".json")}

    def lookup(self, cookie: str | None, use: bool = True) -> Session | None:
        """The session of a cookie. `use`: this is somebody using it, which keeps it from ending."""
        if not cookie or len(cookie) > 600:
            return None
        try:
            raw = util.b64d(cookie)
        except ValueError:
            return None
        if len(raw) not in (SID, SID + PAD):
            return None
        sid, p = raw[:SID], raw[SID:]
        sid_hash = hashlib.sha256(sid).hexdigest()
        path = os.path.join(self.dir, sid_hash + ".json")
        rec = self._read(sid_hash)
        if not rec or rec.get("v") != VERSION:
            return None
        try:
            if not hmac.compare_digest(rec.get("mac", ""), self._mac(sid_hash, rec)):
                return None
        except KeyError:
            return None
        if bool(rec.get("S")) != bool(p):
            return None
        t = util.now()
        if t - rec["created"] > self.max_s or t - rec["seen"] > self.idle_s:
            util.remove(path)
            return None
        if use and t - rec["seen"] > SEEN_EVERY:
            # On the file that is there, never by writing it anew: a logout may just have removed it,
            # and the session would be back.
            try:
                os.utime(path, (t, t))
            except FileNotFoundError:
                return None
            rec["seen"] = t
        return self._session(sid_hash, rec, p or None)

    def left(self, s: Session) -> int:
        """Seconds until the session is over at the latest, however much it is used."""
        return s.created + self.max_s - util.now()

    def idle_left(self, s: Session) -> int:
        """Seconds until it is over if nobody uses it."""
        return s.seen + self.idle_s - util.now()

    def of(self, account: str) -> list[Session]:
        """The account's sessions, the one used last first."""
        t = util.now()
        mine = [s for s in self.all() if s.account == account and t - s.created <= self.max_s and t - s.seen <= self.idle_s]
        return sorted(mine, key=lambda s: -s.seen)

    def delete(self, sid_hash: str) -> None:
        if util.valid_session_id(sid_hash):
            util.remove(os.path.join(self.dir, sid_hash + ".json"))

    def all(self) -> list[Session]:
        found = (self._load(name[:-5]) for name in sorted(os.listdir(self.dir)) if name.endswith(".json"))
        return [s for s in found if s]

    def delete_account(self, account: str, keep: str | None = None, pasted: bool = False) -> int:
        """End every session of an account, except `keep` (a session id). `pasted`: only those that
        use the account's pasted token, not the logins at the host. Returns how many."""
        n = 0
        for s in self.all():
            if s.account == account and s.id != keep and not (pasted and s.grant):
                self.delete(s.id)
                n += 1
        return n

    def prune(self) -> int:
        """Remove expired records (called now and then; lookups also drop them)."""
        t, n = util.now(), 0
        for s in self.all():
            if t - s.created > self.max_s or t - s.seen > self.idle_s:
                self.delete(s.id)
                n += 1
        return n
