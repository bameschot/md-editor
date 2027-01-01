"""Logins for upstreams without host tokens (server-hosted repos): invite codes, server-issued
access keys and user-chosen secrets. Everything here lives in data/secrets (N2), never in the
repo's users file, which holds only the public record.
"""

import base64
import hashlib
import hmac
import os
import secrets
import threading

from . import util

INVITE_BYTES = 20
KEY_BYTES = 32
SECRET_MIN = 16
SECRET_MAX = 1024
SCRYPT = {"n": 2**15, "r": 8, "p": 1}
SCRYPT_MAXMEM = 64 * 1024 * 1024


class AccountError(Exception):
    pass


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _scrypt(secret: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(secret.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=SCRYPT_MAXMEM, dklen=32)


class Accounts:
    # Each scrypt check takes ~32 MB; a flood of logins must not exhaust memory (S7).
    _scrypt_slots = threading.BoundedSemaphore(2)

    def __init__(self, secrets_dir: str):
        self.invites = util.ensure_dir(os.path.join(secrets_dir, "invites"))
        self.keys = util.ensure_dir(os.path.join(secrets_dir, "keys"))
        self.logins = util.ensure_dir(os.path.join(secrets_dir, "logins"))
        self._dummy_salt = secrets.token_bytes(16)

    # Invite codes: single use, stored only as SHA-256 (high entropy, so a plain hash suffices).

    def create_invite(self, hours: int = 72) -> str:
        code = base64.b32encode(secrets.token_bytes(INVITE_BYTES)).decode().rstrip("=")
        code = "-".join(code[i : i + 4] for i in range(0, len(code), 4))
        util.write_json(os.path.join(self.invites, _sha(code) + ".json"), {"expires": util.now() + hours * 3600})
        return code

    def claim_invite(self, code: str) -> str | None:
        """Take the invite out of the pool (atomically, so two registrations can't both use it).
        Returns a claim handle for release_invite(), or None when it is unknown or expired."""
        if not isinstance(code, str) or len(code) > 100:
            return None
        norm = code.strip().upper()
        path = os.path.join(self.invites, _sha(norm) + ".json")
        claimed = path + ".claimed-" + secrets.token_hex(8)
        try:
            os.rename(path, claimed)
        except FileNotFoundError:
            return None
        rec = util.read_json(claimed) or {}
        if rec.get("expires", 0) < util.now():
            util.remove(claimed)
            return None
        return claimed

    def release_invite(self, claim: str, used: bool) -> None:
        """After registration: delete a used invite, or put it back when registration failed."""
        if used:
            util.remove(claim)
        else:
            os.rename(claim, claim.split(".claimed-")[0])

    def invite_count(self) -> int:
        t = util.now()
        return sum(1 for n in os.listdir(self.invites) if n.endswith(".json") and (util.read_json(os.path.join(self.invites, n)) or {}).get("expires", 0) >= t)

    # Server-issued access keys: 256 bits, shown once, stored only as SHA-256.

    def issue_key(self, account: str) -> str:
        key = util.b64e(secrets.token_bytes(KEY_BYTES))
        h = _sha(key)
        util.write_json(os.path.join(self.keys, h + ".json"), {"account": account})
        util.write_json(os.path.join(self.logins, account + ".json"), {"kind": "key", "key": h})
        return key

    def login_key(self, key: str) -> str | None:
        if not isinstance(key, str) or not 20 <= len(key) <= 100:
            return None
        rec = util.read_json(os.path.join(self.keys, _sha(key.strip()) + ".json"))
        account = rec and rec.get("account")
        if not util.valid_account_key(account):
            return None
        login = util.read_json(os.path.join(self.logins, account + ".json")) or {}
        return account if login.get("kind") == "key" and hmac.compare_digest(login.get("key", ""), _sha(key.strip())) else None

    # User-chosen secrets: may be guessable, so scrypt with a per-user salt, and the login is
    # account name + secret (one scrypt per attempt).

    @staticmethod
    def check_secret(secret) -> None:
        if not isinstance(secret, str) or not SECRET_MIN <= len(secret) <= SECRET_MAX:
            raise AccountError(f"the secret must be {SECRET_MIN} to {SECRET_MAX} characters")

    def set_secret(self, account: str, secret: str) -> None:
        self.check_secret(secret)
        salt = secrets.token_bytes(16)
        with self._slot():
            h = _scrypt(secret, salt, **SCRYPT)
        util.write_json(os.path.join(self.logins, account + ".json"), {"kind": "secret", "salt": util.b64e(salt), "hash": util.b64e(h), **SCRYPT})

    def login_secret(self, account: str | None, secret: str) -> bool:
        if not isinstance(secret, str) or len(secret) > SECRET_MAX:
            return False
        rec = util.read_json(os.path.join(self.logins, account + ".json")) if util.valid_account_key(account) else None
        with self._slot():
            if not rec or rec.get("kind") != "secret":
                _scrypt(secret, self._dummy_salt, **SCRYPT)  # same time for unknown accounts
                return False
            h = _scrypt(secret, util.b64d(rec["salt"]), rec["n"], rec["r"], rec["p"])
        return hmac.compare_digest(h, util.b64d(rec["hash"]))

    def _slot(self):
        sem = self._scrypt_slots

        class _Slot:
            def __enter__(self_):
                if not sem.acquire(timeout=10):
                    raise AccountError("the server is busy, try again")

            def __exit__(self_, *a):
                sem.release()

        return _Slot()

    def login_kind(self, account: str) -> str:
        """How the account logs in: "key" or "secret"."""
        rec = util.read_json(os.path.join(self.logins, account + ".json")) if util.valid_account_key(account) else None
        return "secret" if rec and rec.get("kind") == "secret" else "key"

    def has_login(self, account: str) -> bool:
        return util.valid_account_key(account) and os.path.exists(os.path.join(self.logins, account + ".json"))

    def delete(self, account: str) -> None:
        if not util.valid_account_key(account):
            return
        rec = util.read_json(os.path.join(self.logins, account + ".json")) or {}
        if rec.get("kind") == "key" and isinstance(rec.get("key"), str) and len(rec["key"]) == 64:
            util.remove(os.path.join(self.keys, rec["key"] + ".json"))
        util.remove(os.path.join(self.logins, account + ".json"))
