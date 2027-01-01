"""`admin check`: whether anything needs attention, for whatever tells the admin (cron, a monitoring
service). It looks from outside, as another process, so it also notices a server that hangs, and
changes nothing. The dashboard shows more, but only to someone who looks at it."""

import datetime
import http.client
import os
import shutil
import ssl

from . import util
from .backup import NAME
from .dashboard import certificate_ends
from .hosts import HostError
from .oauth import read_secret, secret_ends

DISK = 0.1  # of the disk: less room than this is worth telling (as on the dashboard)
CERTIFICATE = 14  # days


def answers(cfg) -> bool:
    """Whether the server on this machine says that it is well (GET /healthz)."""
    host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(cfg.bind, cfg.bind)
    if cfg.tls:
        # Its own server on its own machine, and only whether it is up: the certificate is for another name.
        conn = http.client.HTTPSConnection(host, cfg.port, timeout=8, context=ssl._create_unverified_context())
    else:
        conn = http.client.HTTPConnection(host, cfg.port, timeout=8)
    try:
        conn.request("GET", "/healthz")
        return conn.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def _room(path: str, what: str) -> list[str]:
    try:
        disk = shutil.disk_usage(path)
        vfs = os.statvfs(path) if hasattr(os, "statvfs") else None
    except OSError as e:
        return [f"{what} {path} can't be read: {e.strerror}"]
    out = []
    if disk.free < DISK * disk.total:
        out.append(f"the disk with {what} is nearly full: {disk.free / (1 << 30):.1f} GB of {disk.total / (1 << 30):.1f} GB left")
    if vfs and vfs.f_files and vfs.f_favail < DISK * vfs.f_files:
        out.append(f"the disk with {what} has little room for more files: {vfs.f_favail} of {vfs.f_files} left")
    return out


def _last_backup(folder: str, hours: float) -> list[str]:
    try:
        names = [n for n in os.listdir(folder) if NAME.fullmatch(n)]
    except OSError as e:
        return [f"the backups in {folder} can't be read: {e.strerror}"]
    if not names:
        return [f"there is no backup in {folder}"]
    made = datetime.datetime.strptime(max(names)[12:27], "%Y%m%d-%H%M%S").replace(tzinfo=datetime.UTC).timestamp()
    old = (util.now() - made) / 3600
    return [f"the last backup is {old:.0f} hours old"] if old > hours else []


def problems(cfg, backups: str | None = None, hours: float = 26) -> list[str]:
    out = [] if answers(cfg) else ["the server does not answer"]
    out += _room(cfg.data_dir, "the data folder")
    if backups:
        out += _last_backup(backups, hours)
        if os.path.isdir(backups) and os.path.isdir(cfg.data_dir) and os.stat(backups).st_dev != os.stat(cfg.data_dir).st_dev:
            out += _room(backups, "the backups")
    if cfg.tls:
        ends = certificate_ends(cfg.tls_cert)
        if ends is None:
            out.append(f"the certificate {cfg.tls_cert} can't be read")
        elif ends < util.now():
            out.append("the certificate has expired")
        elif ends - util.now() < CERTIFICATE * 86400:
            out.append(f"the certificate expires in {(ends - util.now()) // 86400} days")
    if "oauth" in cfg.login_methods:
        try:
            read_secret(cfg.client_secret_file)
        except HostError as e:
            out.append(str(e))
        if w := secret_ends(cfg):
            out.append(w)
    return out
