"""Small shared helpers: files written atomically with private permissions, base64url, time."""

import base64
import datetime
import json
import os
import re
import tempfile
import time

DIR_MODE = 0o700
FILE_MODE = 0o600

# Account keys name files and directories, so they are restricted to a safe alphabet.
_ACCOUNT_RE = re.compile(r"^[a-z]+-[A-Za-z0-9_-]{1,64}$")


def now() -> int:
    return int(time.time())


def day(text: str) -> int:
    """The start (UTC) of a day written as 2027-12-31. ValueError when it is none."""
    return int(datetime.datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc).timestamp())


def sentence(text: str) -> str:
    """An error message as people read it."""
    text = text.strip()
    return text[:1].upper() + text[1:] + ("" if text.endswith((".", "!", "?")) else ".") if text else ""


def b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64d(text: str) -> bytes:
    if not isinstance(text, str) or not re.fullmatch(r"[A-Za-z0-9_-]*", text):
        raise ValueError("bad base64url")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def ensure_dir(path: str) -> str:
    """Create a directory (and parents) readable only by the server's OS user."""
    os.makedirs(path, mode=DIR_MODE, exist_ok=True)
    os.chmod(path, DIR_MODE)
    return path


def atomic_write(path: str, data: bytes) -> None:
    """Write a file so readers never see a partial file: temp file in the same dir, fsync, replace."""
    d = os.path.dirname(path)
    ensure_dir(d)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-")
    try:
        os.fchmod(fd, FILE_MODE)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def write_json(path: str, obj) -> None:
    atomic_write(path, json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def read_json(path: str):
    """The parsed file, or None when it does not exist."""
    try:
        with open(path, "rb") as f:
            return json.loads(f.read())
    except FileNotFoundError:
        return None


def remove(path: str) -> None:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def account_key(host: str, ident: str) -> str:
    """`<host>-<id>`: the one key every per-user thing is stored under (N4)."""
    key = f"{host}-{ident}"
    if not _ACCOUNT_RE.fullmatch(key):
        raise ValueError("unsafe account key")
    return key


def valid_session_id(name) -> bool:
    return isinstance(name, str) and re.fullmatch(r"[0-9a-f]{64}", name) is not None


def valid_account_key(key) -> bool:
    return isinstance(key, str) and bool(_ACCOUNT_RE.fullmatch(key))
