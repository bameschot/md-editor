"""Host tokens at rest: one masked copy per account, never raw on disk.

How it works (the full write-up, threat model included, is app/docs/security/token-store.md):

    UK = random 256 bytes                 per account, never stored
    K  = HKDF-Expand(server key, salt)    256 bytes, a new salt per record, never stored
    C  = encode(token) XOR UK XOR K       stored on the server, one per account
    P  = random 256 bytes                 per session, only in that browser's HttpOnly cookie
    S  = UK XOR P                         stored on the server, one per session

A request rebuilds UK = S XOR P and then the token = C XOR UK XOR K, and holds it only in memory.
Server disk alone (C and every S) or a cookie alone tells nothing about the token. XOR with a
fresh random pad is a one-time pad, so no cipher has to be written: Python's standard library
has none. Pads are never reused: a new P per session, a new UK whenever the token changes.
K only adds to that: with the server key kept apart from the data folder (server.key_file), a copy
of the data folder doesn't open with a cookie either.

Integrity: HMAC-SHA256 with the server secret over each record, with the account id and a format
version bound in. `tag` is an HMAC of UK, which tells whether a pasted token is the one already
stored (then UK, and every session, stays valid) without keeping any fingerprint of the token.
"""

import hashlib
import hmac
import os
import secrets

from . import util

PAD = 256
SALT = 16
VERSION = 2  # of a token's record. 1: without K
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
    """The server secret for every HMAC and for K: in `key_file`, or else in the data folder, where it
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
        t = hmac.new(key, t + info + bytes([i]), hashlib.sha256).digest()
        out += t
    return out[:size]


def xor(a: bytes, b: bytes) -> bytearray:
    if len(a) != len(b):
        raise TokenError("length mismatch")
    return bytearray(x ^ y for x, y in zip(a, b))


def encode(token: str) -> bytearray:
    """Fixed 256 bytes: 2-byte length, the token, zero fill. The fill is masked like the rest,
    so the stored record never shows the token's length."""
    if not isinstance(token, str) or not token or any(c.isspace() for c in token):
        raise TokenError("empty or malformed token")
    raw = token.encode("utf-8")
    if len(raw) > PAD - 2:
        raise TokenError("token too long")
    return bytearray(len(raw).to_bytes(2, "big") + raw + bytes(PAD - 2 - len(raw)))


def decode(buf: bytes) -> str:
    n = int.from_bytes(buf[:2], "big")
    if not 0 < n <= PAD - 2:
        raise TokenError("bad token record")
    return bytes(buf[2 : 2 + n]).decode("utf-8")


class TokenStore:
    def __init__(self, secrets_dir: str, key: bytes):
        self.dir = util.ensure_dir(os.path.join(secrets_dir, "tokens"))
        self.key = key

    def _path(self, account: str) -> str:
        if not util.valid_account_key(account):
            raise TokenError("bad account")
        return os.path.join(self.dir, account + ".json")

    def _tag(self, account: str, uk) -> str:
        return mac(self.key, "uk", TAG_VERSION, account, bytes(uk))

    def _mask(self, account: str, salt: bytes) -> bytes:
        """K of one record."""
        return expand(self.key, b"docs-editor token record\0" + account.encode() + b"\0" + salt, PAD)

    def _write(self, account: str, masked: bytes, tag: str) -> None:
        """`masked`: encode(token) XOR UK, which gets K on top."""
        salt = secrets.token_bytes(SALT)
        c = bytes(xor(masked, self._mask(account, salt)))
        util.write_json(self._path(account), {"v": VERSION, "C": util.b64e(c), "salt": util.b64e(salt), "tag": tag,
                                              "mac": mac(self.key, "C", VERSION, account, c, salt, tag)})

    def _load(self, account: str):
        """(encode(token) XOR UK, tag), or None."""
        rec = util.read_json(self._path(account))
        if not rec or rec.get("v") != VERSION:
            return None
        try:
            c, salt = util.b64d(rec["C"]), util.b64d(rec["salt"])
        except (KeyError, ValueError):
            return None
        if len(c) != PAD or len(salt) != SALT or not hmac.compare_digest(rec.get("mac", ""), mac(self.key, "C", VERSION, account, c, salt, rec.get("tag", ""))):
            return None
        return xor(c, self._mask(account, salt)), rec["tag"]

    def upgrade(self) -> int:
        """Records of version 1 get K on top; UK stays, so every session goes on. Only the server does
        this, before it serves: an admin command may meet an older server still running. How many."""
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
                self._write(account, c, tag)
                n += 1
        return n

    def has(self, account: str) -> bool:
        return self._load(account) is not None

    def stored(self, account: str) -> bool:
        """Whether there is a record, without reading it. (Local and server-hosted accounts have none.)"""
        return os.path.exists(self._path(account))

    def put(self, account: str, token: str) -> tuple[bytearray, bool]:
        """Store the account's token. Returns (UK, changed). When the stored copy was made from
        the same token, UK is the existing one and changed is False, so other sessions stay
        valid; otherwise a new UK replaces the old record and every older session is dead."""
        enc = encode(token)
        old = self._load(account)
        if old:
            c, tag = old
            uk = xor(c, enc)
            if hmac.compare_digest(self._tag(account, uk), tag):
                return uk, False
        uk = bytearray(secrets.token_bytes(PAD))
        self._write(account, bytes(xor(enc, uk)), self._tag(account, uk))
        return uk, True

    @staticmethod
    def share(uk) -> tuple[bytes, bytes]:
        """A new session's pair: P (for the cookie) and S = UK XOR P (for the server)."""
        p = secrets.token_bytes(PAD)
        return p, bytes(xor(uk, p))

    def token(self, account: str, s: bytes, p: bytes) -> str | None:
        """Rebuild the token from a session's S and the cookie's P, or None when the record is
        gone, tampered with, or belongs to an older token."""
        old = self._load(account)
        if not old or len(s) != PAD or len(p) != PAD:
            return None
        c, tag = old
        uk = xor(s, p)
        if not hmac.compare_digest(self._tag(account, uk), tag):
            return None
        try:
            return decode(xor(c, uk))
        except (TokenError, UnicodeDecodeError):
            return None

    def delete(self, account: str) -> None:
        util.remove(self._path(account))

    def accounts(self) -> list[str]:
        return sorted(n[:-5] for n in os.listdir(self.dir) if n.endswith(".json") and util.valid_account_key(n[:-5]))
