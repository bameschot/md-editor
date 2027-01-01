"""Host tokens at rest: one masked copy per account, never raw on disk.

How it works (the full write-up, threat model included, is app/docs/security/token-store.md):

    UK = random 256 bytes                          per account, never stored
    M  = HKDF(UK, salt: server key, info)          as long as the record, never stored
    C  = encode(token) XOR M                       stored on the server, one per account
    W  = UK XOR HKDF(token, salt: server key, info)  next to C
    P  = random 256 bytes                          per session, only in that browser's HttpOnly cookie
    S  = UK XOR P                                  stored on the server, one per session

`info` names the use, the account and the record's own random salt, so no two masks are ever the same.

A request rebuilds UK = S XOR P, then M, and then the token = C XOR M, and holds it only in memory.
Server disk alone (C, W and every S) or a cookie alone doesn't tell the token. The cookie holds a key
rather than a pad as long as the token because browsers take no cookie over 4 KB, and OAuth tokens can
be longer than that. Python's standard library has no cipher; the mask is HKDF-SHA256 (RFC 5869).
With the server key kept apart from the data folder (server.key_file), a copy of the data folder
doesn't open with a cookie either.

W is how a login with the token that is already stored finds UK, so that the other sessions go on.

The whole token goes into one mask made from UK. Never mask a part of it with UK itself: OAuth tokens
are often JWTs, whose first hundreds of bytes (issuer, audience, key id) can be guessed, and a guessed
part would give UK away, and with it the rest.

Integrity: HMAC-SHA256 with the server secret over each record, with the account id and a format
version bound in. `tag` is an HMAC of UK, which tells whether a pasted token is the one already
stored (then UK, and every session, stays valid) without keeping any fingerprint of the token.
"""

import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass

from . import util

PAD = 256  # bytes of UK, P and S
SIZE = 255 * 32  # bytes of a record, whatever the token's length: the most that HKDF-SHA256 gives
MAX_TOKEN = SIZE - 2
SALT = 16
VERSION = 3  # of a token's record
# Records of before, for tokens up to 254 bytes, with K = HKDF-Expand(server key, account and salt):
#   2: C = encode(token) XOR UK XOR K, no W    1: C = encode(token) XOR UK, no salt
# They hold for the sessions there are; the next login with the token writes the present version.
OLD_VERSION = 2
TAG_VERSION = 1  # of the tag, which only depends on UK
KEY_FILE = "server.key"


class TokenError(Exception):
    pass


def read_server_key(path: str) -> bytes:
    """A key file the administrator named: 32 bytes, or the same as 64 hexadecimal digits (some secret
    managers hold text only). It is never made here: a path that is wrong, or a folder that isn't
    mounted, would otherwise log everyone out without a word."""
    try:
        with open(path, "rb") as f:
            key = f.read(1000)
    except FileNotFoundError:
        raise TokenError(f"server.key_file: no file at {path}. Move data_dir's secrets/server.key there, or make a new one (everyone logs in again): "
                         "openssl rand -hex 32") from None
    except OSError as e:
        raise TokenError(f"server.key_file: cannot read {path}: {e.strerror or e}") from None
    if len(key) != 32:
        try:
            key = bytes.fromhex(key.decode("ascii").strip())
        except ValueError:
            pass
    if len(key) != 32:
        raise TokenError(f"server.key_file: {path} must hold 32 random bytes, or 64 hexadecimal digits")
    return key


def load_server_key(secrets_dir: str, key_file: str | None = None) -> bytes:
    """The server secret for every HMAC and every mask: in `key_file`, or else in the data folder, where it
    is created on first start. Another one (deleting the file) invalidates every stored token and
    session: users log in again."""
    util.ensure_dir(secrets_dir)
    if key_file:
        return read_server_key(key_file)
    path = os.path.join(secrets_dir, KEY_FILE)
    try:
        with open(path, "rb") as f:
            key = f.read()
    except FileNotFoundError:
        key = secrets.token_bytes(32)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, util.FILE_MODE)
        except FileExistsError:  # another process made it first
            with open(path, "rb") as f:
                key = f.read()
        else:
            with os.fdopen(fd, "wb") as f:
                f.write(key)
    if len(key) != 32:
        raise TokenError("server key is corrupt")
    return key


def mac(key: bytes, label: str, *parts) -> str:
    """HMAC over length-prefixed parts, so no two different part lists give the same input."""
    h = hmac.new(key, label.encode() + b"\0", hashlib.sha256)
    for p in parts:
        b = p if isinstance(p, (bytes, bytearray)) else str(p).encode("utf-8")
        h.update(len(b).to_bytes(4, "big"))
        h.update(b)
    return h.hexdigest()


def expand(key: bytes, info: bytes, size: int) -> bytes:
    """HKDF-Expand with SHA-256 (RFC 5869, 2.3). `key` is uniformly random, so it needs no extracting."""
    out, t = b"", b""
    for i in range(1, -(-size // 32) + 1):
        t = hmac.digest(key, t + info + bytes([i]), "sha256")
        out += t
    return out[:size]


def hkdf(secret: bytes, salt: bytes, info: bytes, size: int) -> bytes:
    """HKDF with SHA-256 (RFC 5869). Asked for less, it gives the beginning of the same bytes."""
    return expand(hmac.digest(salt, secret, "sha256"), info, size)


def xor(a: bytes, b: bytes) -> bytes:
    if len(a) != len(b):
        raise TokenError("length mismatch")
    return (int.from_bytes(a, "big") ^ int.from_bytes(b, "big")).to_bytes(len(a), "big")


def encode(token: str, size: int = SIZE) -> bytes:
    """Always `size` bytes: 2-byte length, the token, zero fill. The fill is masked like the rest,
    so the stored record never shows the token's length."""
    if not isinstance(token, str) or not token or any(c.isspace() for c in token):
        raise TokenError("empty or malformed token")
    raw = token.encode("utf-8")
    if len(raw) > size - 2:
        raise TokenError("token too long")
    return len(raw).to_bytes(2, "big") + raw + bytes(size - 2 - len(raw))


def decode(buf: bytes) -> str:
    n = int.from_bytes(buf[:2], "big")
    if not 0 < n <= len(buf) - 2:
        raise TokenError("bad token record")
    return bytes(buf[2 : 2 + n]).decode("utf-8")


@dataclass
class Record:
    v: int
    c: bytes
    w: bytes  # empty in version 2
    salt: bytes
    tag: str


class TokenStore:
    """One pasted token per account."""

    FOLDER = "tokens"
    valid_name = staticmethod(util.valid_account_key)

    def __init__(self, secrets_dir: str, key: bytes):
        self.dir = util.ensure_dir(os.path.join(secrets_dir, self.FOLDER))
        self.key = key

    def _path(self, account: str) -> str:
        if not self.valid_name(account):
            raise TokenError("bad account")
        return os.path.join(self.dir, account + ".json")

    def _tag(self, account: str, uk) -> str:
        return mac(self.key, "uk", TAG_VERSION, account, bytes(uk))

    def _hkdf(self, use: str, secret: bytes, account: str, salt: bytes, size: int) -> bytes:
        """Needs both `secret` and the server key. `use` keeps the two masks of a record apart."""
        return hkdf(secret, self.key, f"docs-editor {use}\0{account}\0".encode() + salt, size)

    def _seal(self, account: str, uk: bytes, token: str, salt: bytes) -> tuple[bytes, bytes]:
        """(C, W) of a record."""
        c = xor(encode(token), self._hkdf("token", uk, account, salt, SIZE))
        return c, xor(uk, self._hkdf("user key", token.encode("utf-8"), account, salt, PAD))

    def _write(self, account: str, uk: bytes, token: str) -> None:
        salt = secrets.token_bytes(SALT)
        c, w = self._seal(account, uk, token, salt)
        tag = self._tag(account, uk)
        util.write_json(self._path(account), {"v": VERSION, "C": util.b64e(c), "W": util.b64e(w), "salt": util.b64e(salt), "tag": tag,
                                              "mac": mac(self.key, "C", VERSION, account, c, w, salt, tag)})

    def _load(self, account: str) -> Record | None:
        rec = util.read_json(self._path(account))
        if not rec or rec.get("v") not in (VERSION, OLD_VERSION):
            return None
        try:
            r = Record(rec["v"], util.b64d(rec["C"]), util.b64d(rec["W"]) if rec["v"] == VERSION else b"", util.b64d(rec["salt"]), rec["tag"])
        except (KeyError, ValueError):
            return None
        sizes, parts = ((SIZE, PAD), (r.c, r.w, r.salt, r.tag)) if r.v == VERSION else ((PAD, 0), (r.c, r.salt, r.tag))
        if (len(r.c), len(r.w)) != sizes or len(r.salt) != SALT or not hmac.compare_digest(rec.get("mac", ""), mac(self.key, "C", r.v, account, *parts)):
            return None
        return r

    def _user_key(self, account: str, rec: Record, token: str) -> bytes | None:
        """UK, when `rec` was made from this very token."""
        if rec.v == VERSION:
            uk = xor(rec.w, self._hkdf("user key", token.encode("utf-8"), account, rec.salt, PAD))
        elif len(token.encode("utf-8")) <= PAD - 2:
            uk = xor(xor(rec.c, self._old_mask(account, rec.salt)), encode(token, PAD))
        else:
            return None
        return uk if hmac.compare_digest(self._tag(account, uk), rec.tag) else None

    def _old_mask(self, account: str, salt: bytes) -> bytes:
        """K of a record of version 2."""
        return expand(self.key, b"docs-editor token record\0" + account.encode() + b"\0" + salt, PAD)

    def upgrade(self) -> int:
        """Records of version 1 become version 2, which doesn't open without the server key. That can be
        done without UK, so every session goes on. Only the server does this, before it serves: an admin
        command may meet an older server still running. How many."""
        n = 0
        for account in self.accounts():
            rec = util.read_json(self._path(account))
            if not rec or rec.get("v") != 1:
                continue
            try:
                c, tag = util.b64d(rec["C"]), rec["tag"]
            except (KeyError, ValueError):
                continue
            if len(c) == PAD and hmac.compare_digest(rec.get("mac", ""), mac(self.key, "C", 1, account, c, tag)):
                salt = secrets.token_bytes(SALT)
                c = xor(c, self._old_mask(account, salt))
                util.write_json(self._path(account), {"v": OLD_VERSION, "C": util.b64e(c), "salt": util.b64e(salt), "tag": tag,
                                                      "mac": mac(self.key, "C", OLD_VERSION, account, c, salt, tag)})
                n += 1
        return n

    def has(self, account: str) -> bool:
        return self._load(account) is not None

    def stored(self, account: str) -> bool:
        """Whether there is a record, without reading it. (Local and server-hosted accounts have none.)"""
        return os.path.exists(self._path(account))

    def put(self, account: str, token: str) -> tuple[bytes, bool]:
        """Store the account's token. Returns (UK, changed). When the stored copy was made from
        the same token, UK is the existing one and changed is False, so other sessions stay
        valid; otherwise a new UK replaces the old record and every older session is dead."""
        encode(token)  # raises when it can't be kept
        old = self._load(account)
        uk = self._user_key(account, old, token) if old else None
        if uk and old.v == VERSION:
            return uk, False
        changed = uk is None
        uk = uk or secrets.token_bytes(PAD)
        self._write(account, uk, token)
        return uk, changed

    @staticmethod
    def share(uk) -> tuple[bytes, bytes]:
        """A new session's pair: P (for the cookie) and S = UK XOR P (for the server)."""
        p = secrets.token_bytes(PAD)
        return p, bytes(xor(uk, p))

    def token(self, account: str, s: bytes, p: bytes) -> str | None:
        """Rebuild the token from a session's S and the cookie's P, or None when the record is
        gone, tampered with, or belongs to an older token."""
        rec = self._load(account)
        if not rec or len(s) != PAD or len(p) != PAD:
            return None
        uk = xor(s, p)
        if not hmac.compare_digest(self._tag(account, uk), rec.tag):
            return None
        try:
            if rec.v == OLD_VERSION:
                return decode(xor(xor(rec.c, self._old_mask(account, rec.salt)), uk))
            # No more of the mask than the token is long: this is done for every request.
            head = xor(rec.c[:2], self._hkdf("token", uk, account, rec.salt, 2))
            n = 2 + int.from_bytes(head, "big")
            return decode(xor(rec.c[:n], self._hkdf("token", uk, account, rec.salt, n))) if n <= SIZE else None
        except (TokenError, UnicodeDecodeError):
            return None

    def delete(self, account: str) -> None:
        util.remove(self._path(account))

    def accounts(self) -> list[str]:
        return sorted(n[:-5] for n in os.listdir(self.dir) if n.endswith(".json") and self.valid_name(n[:-5]))


class GrantStore(TokenStore):
    """What a login at the host gave (oauth.Grant, as text), one per session and named after it. The
    record is as a token's. It is written again under the same UK when the host gives new tokens: with a
    new salt, so the masks are others."""

    FOLDER = "grants"
    valid_name = staticmethod(util.valid_session_id)

    def write(self, session: str, uk: bytes, text: str) -> None:
        self._write(session, uk, text)

    def read(self, session: str, uk: bytes) -> str | None:
        zero = bytes(PAD)
        return self.token(session, uk, zero)
