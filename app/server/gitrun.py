"""Running git safely on behalf of a user (server mode).

Every call gets an environment built from scratch: no system or global config of the server's OS
user, hooks off, fsmonitor off, no symlinks, HFS/NTFS-unsafe names refused, no submodules, only
https and file transports, no redirects, literal pathspecs. Arguments are always a list (never a
shell). A user's token reaches git only through GIT_ASKPASS reading it from that one process's
environment; it is never in argv (visible in `ps`), a URL, a config file or a log. The askpass
script answers only for the expected host.

LocalGit is the local-mode variant (E2): it runs as you, in your own checkout, with your own git
config and credential helper, and only turns hooks and fsmonitor off for the editor's own commands.

git gets no open file or connection of the server's: Python opens every one so that the system closes
it when another program starts, and keep_files_private() does the same for those the server was
started with. So subprocess need not close them one by one (close_fds), which takes milliseconds for
every git process when a thousand pages are connected.
"""

import os
import shutil
import subprocess
import time

from . import util

FORCED = [
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.fsmonitor=false",
    "-c", "core.symlinks=false",
    "-c", "core.protectHFS=true",
    "-c", "core.protectNTFS=true",
    "-c", "submodule.recurse=false",
    "-c", "credential.helper=",
    "-c", "http.followRedirects=false",
    "-c", "protocol.allow=never",
    "-c", "init.defaultBranch=main",
    "-c", "advice.detachedHead=false",
]

# For `diff` and `status` of a working copy. Without it they read .gitmodules as soon as the repository
# has a submodule, and one that git can't make sense of would stop every editor.
NO_SUBMODULES = "--ignore-submodules=all"

ASKPASS = """#!/bin/sh
# Answers git's credential prompts from this process's environment, and only for the expected host.
case "$1" in
  *"//$DE_GIT_HOST'"*|*"@$DE_GIT_HOST'"*) ;;
  *) exit 1 ;;
esac
[ -n "$DE_GIT_TOKEN" ] || exit 1
case "$1" in
  Username*) printf '%s\\n' "$DE_GIT_USER" ;;
  *) printf '%s\\n' "$DE_GIT_TOKEN" ;;
esac
"""


def keep_files_private() -> None:
    """Files this process was started with (a service manager's, a shell's) don't go on to git."""
    try:
        fds = [int(n) for n in os.listdir("/dev/fd")]
    except (OSError, ValueError):  # Windows: a program gets only what it is given
        return
    for fd in fds:
        if fd > 2:
            try:
                os.set_inheritable(fd, False)
            except OSError:  # the one the listing itself used
                pass


class GitError(Exception):
    def __init__(self, msg: str, stderr: str = "", code: int = 0):
        super().__init__(msg)
        self.stderr = stderr
        self.code = code


class Git:
    def __init__(self, data_dir: str):
        exe = shutil.which("git")
        if not exe:
            raise GitError("git is not installed or not on PATH")
        self.exe = os.path.realpath(exe)
        self.running = {}  # what runs now: (command, folder, since when), for the dashboard
        self.data_dir = os.path.realpath(data_dir)
        self.home = util.ensure_dir(os.path.join(data_dir, "git-home"))
        bindir = util.ensure_dir(os.path.join(data_dir, "bin"))
        self.askpass = os.path.join(bindir, "askpass.sh")
        util.atomic_write(self.askpass, ASKPASS.encode())
        os.chmod(self.askpass, 0o700)
        self.global_config = os.path.join(self.home, "gitconfig")
        if not os.path.exists(self.global_config):
            util.atomic_write(self.global_config, b"")

    def env(self, home: str | None = None) -> dict:
        home = home or self.home
        return {
            "PATH": os.pathsep.join([os.path.dirname(self.exe), "/usr/bin", "/bin"]),
            "HOME": home,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": self.global_config,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ASKPASS": self.askpass,
            "GIT_ALLOW_PROTOCOL": "https:file",
            "GIT_LITERAL_PATHSPECS": "1",
            "GIT_NO_REPLACE_OBJECTS": "1",
            "LC_ALL": "C",
        }

    def check_local_url(self, url: str) -> None:
        """A file transport may only point inside the server's data directory (E3)."""
        if "://" in url and not url.startswith("file://"):
            return
        path = os.path.realpath(url.removeprefix("file://"))
        if os.path.commonpath([path, self.data_dir]) != self.data_dir:
            raise GitError("local repositories must live inside the data directory")

    def run(self, args: list, *, git_dir: str | None = None, cwd: str | None = None, token: str | None = None,
            username: str = "", host: str = "", stdin: bytes | None = None, env: dict | None = None,
            timeout: int = 300, check: bool = True) -> subprocess.CompletedProcess:
        if any(not isinstance(a, str) or "\0" in a for a in args):
            raise GitError("bad git argument")
        e = self.env()
        if token:
            if not host:
                raise GitError("a token needs the host it is meant for")
            e.update({"DE_GIT_TOKEN": token, "DE_GIT_USER": username, "DE_GIT_HOST": host})
        if env:
            e.update(env)
        cmd = [self.exe, *FORCED]
        if git_dir:
            cmd += ["--git-dir", git_dir]
        cmd += args
        me = object()
        self.running[me] = (args[2] if args[0] == "-c" else args[0], cwd or git_dir or self.home, time.monotonic())
        try:
            p = subprocess.run(cmd, cwd=cwd or self.home, env=e, input=stdin, capture_output=True, timeout=timeout, close_fds=False)
        except subprocess.TimeoutExpired:
            raise GitError(f"git {args[0]} timed out") from None
        finally:
            del self.running[me]
        if check and p.returncode != 0:
            err = p.stderr.decode("utf-8", "replace").strip()
            raise GitError(f"git {args[0]} failed", err[-2000:], p.returncode)
        return p

    def out(self, args: list, **kw) -> str:
        return self.run(args, **kw).stdout.decode("utf-8", "replace").strip()


REPO_VARS = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
             "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES", "GIT_PREFIX", "GIT_QUARANTINE_PATH"}

LOCAL_FORCED = [
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.fsmonitor=false",
    "-c", "submodule.recurse=false",
    "-c", "advice.detachedHead=false",
]


class LocalGit(Git):
    """git as the user running the local server: their config and credentials (E2)."""

    def env(self, home: str | None = None) -> dict:
        # Your own settings stay (GIT_SSH_COMMAND, identity variables …); only variables that would
        # point git at another repository, index or object store are dropped.
        e = {k: v for k, v in os.environ.items() if k not in REPO_VARS and not k.startswith("DE_")}
        e.update({"GIT_TERMINAL_PROMPT": "0", "GIT_LITERAL_PATHSPECS": "1", "LC_ALL": "C"})
        return e

    def run(self, args: list, *, git_dir: str | None = None, cwd: str | None = None, token: str | None = None,
            username: str = "", host: str = "", stdin: bytes | None = None, env: dict | None = None,
            timeout: int = 300, check: bool = True) -> subprocess.CompletedProcess:
        if token:
            raise GitError("local mode uses your own git credentials")
        if any(not isinstance(a, str) or "\0" in a for a in args):
            raise GitError("bad git argument")
        e = self.env()
        e.update(env or {})
        cmd = [self.exe, *LOCAL_FORCED] + (["--git-dir", git_dir] if git_dir else []) + args
        try:
            p = subprocess.run(cmd, cwd=cwd or self.home, env=e, input=stdin, capture_output=True, timeout=timeout, close_fds=False)
        except subprocess.TimeoutExpired:
            raise GitError(f"git {args[0]} timed out") from None
        if check and p.returncode != 0:
            raise GitError(f"git {args[0]} failed", p.stderr.decode("utf-8", "replace").strip()[-2000:], p.returncode)
        return p


def lost_push_race(err: str) -> bool:
    """Whether a push was refused because the branch moved on the remote meanwhile (someone else
    published first), so it is worth merging the new head in and trying again. Besides the plain
    non-fast-forward, two pushes in the same instant leave the loser with "cannot lock ref" /
    "incorrect old value provided" (git) or "failed to update ref" (hosts) as a remote rejection."""
    low = err.lower()
    if "protected" in low or "gh006" in low or "gh013" in low:
        return False
    return any(s in low for s in ("non-fast-forward", "fetch first", "[rejected]", "incorrect old value", "cannot lock ref",
                                  "failed to update ref", "failed to lock"))
