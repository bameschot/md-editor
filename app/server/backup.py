"""Backups of the data folder, made while the server runs, and putting one back.

A backup is one .tar.gz with everything that can't be made again: the repositories, every editor's
working copy, access-key and secret hashes. Left out on purpose:

- sessions, stored host tokens, the server key and open invite codes. A backup is copied to other
  places and kept for long: nobody can log in with what is in it, and putting it back brings no
  session back that was ended since. People log in again.
- what the server makes anew: locks, git's home, the askpass script.

What makes it right although people go on working:

- An editor's folder is read under the lock of their working copy (locks.py), one after the other:
  a save of theirs waits for as long as reading their folder takes, everyone else's doesn't.
- In a repository, refs are read before objects. git writes the objects first and then the refs that
  name them, so whatever a ref in the backup names is in it too. A branch that is deleted in between
  (a draft that was published) is left out: git may have cleared its objects away by then. Its
  editor's working copy, which was read before, has that work.
- The working copies borrow the mirror's objects, and the mirror has what the published repository
  had: they are read in that order, so the later ones have all the earlier ones need.
"""

import datetime
import gzip
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile

from . import util
from .gitrun import Git, GitError
from .locks import FileLock

VERSION = 1
MANIFEST = "docs-editor-backup.json"
NAME = re.compile(r"docs-editor-\d{8}-\d{6}\.tar\.gz")
ASIDE = "before-restore-"  # where restore() puts what was in the data folder
SKIP_TOP = {"locks", "git-home", "bin", "lost+found"}
SKIP_SECRETS = {"sessions", "tokens", "grants", "invites", "server.key"}
SMALL = 4 << 20  # files up to this size are read at once: one that is written to meanwhile stays whole
# What a restored repository keeps of git's settings: what the server sets, and a few harmless ones an
# admin may have. Many others name programs that git then runs.
SETTINGS = re.compile(r"core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|symlinks|hookspath|protecthfs|protectntfs|fsmonitor|sharedrepository|compression|bigfilethreshold)"
                      r"|extensions\.(objectformat|refstorage)|gc\.(auto|pruneexpire)|remote\.origin\.(url|fetch|mirror|tagopt)|branch\.[^\n]+\.(remote|merge)"
                      r"|receive\.(denynonfastforwards|denydeletes|fsckobjects)|transfer\.fsckobjects|http\.receivepack|user\.(name|email)", re.I)
OFF = {"core.hookspath": "/dev/null", "core.fsmonitor": "false"}  # these name programs: only as the server sets them
# Parts of a repository that run programs, or have git look for its settings elsewhere.
RISKY = ("hooks", "config.worktree", "commondir", "gitdir", "worktrees", "modules", os.path.join("info", "attributes"), os.path.join("info", "grafts"))
REPOS = ("mirror.git", "system.git", os.path.join("repos", "docs.git"))  # in this order (see above)


class BackupError(Exception):
    pass


def _passing(name: str) -> bool:
    """Files that are only there while something is being written."""
    return name.startswith((".tmp-", "tmp_")) or name.endswith((".lock", ".cloning")) or name in ("gc.pid", "FETCH_HEAD")


def check_owner(cfg) -> None:
    """As another user (root, most likely) it would leave files that the server can't read."""
    try:
        owner = os.stat(cfg.data_dir).st_uid
    except FileNotFoundError:
        raise BackupError(f"there is no data folder {cfg.data_dir}") from None
    if hasattr(os, "geteuid") and os.geteuid() != owner:
        raise BackupError("run this as the server's own user (sudo -u …), who owns the data folder")


# ---- making one -----------------------------------------------------------------------------------


class _Writer:
    def __init__(self, tar, base: str):
        self.tar, self.base = tar, base
        self.held = None  # a list: files go there, to be written later

    def add(self, path: str) -> bool:
        """One file or folder (not what is in it). False: it is gone. Links and the like have no
        business in the data folder, and restore() wouldn't take them."""
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        except FileNotFoundError:
            return False
        except OSError:
            if os.path.islink(path):
                return True
            raise
        try:
            st = os.fstat(fd)
            info = tarfile.TarInfo(os.path.relpath(path, self.base))
            info.mode, info.mtime = stat.S_IMODE(st.st_mode) & 0o700, int(st.st_mtime)
            if stat.S_ISDIR(st.st_mode):
                info.type = tarfile.DIRTYPE
                self._put(info, b"")
            elif stat.S_ISREG(st.st_mode):
                with open(fd, "rb", closefd=False) as f:
                    data = f.read() if st.st_size <= SMALL or self.held is not None else None
                    if data is None:
                        info.size = st.st_size
                        self.tar.addfile(info, f)
                    else:
                        self._put(info, data)
        finally:
            os.close(fd)
        return True

    def _put(self, info, data: bytes) -> None:
        if self.held is not None:
            self.held.append((info, data))
            return
        info.size = len(data)
        self.tar.addfile(info, io.BytesIO(data))

    def tree(self, path: str, skip=(), pages: bool = False) -> None:
        """A folder with everything in it. `pages`: an editor's own files, whatever they are called
        (a yarn.lock is one of them), and their .git."""
        if not self.add(path):
            return
        try:
            entries = sorted(os.scandir(path), key=lambda e: e.name)
        except (FileNotFoundError, NotADirectoryError):
            return
        for e in entries:
            if e.name in skip or (not pages and _passing(e.name)):
                continue
            if pages and e.name == ".git":
                self.repo(e.path)
            elif e.is_dir(follow_symlinks=False):
                self.tree(e.path, pages=pages)
            else:
                self.add(e.path)

    def repo(self, path: str) -> None:
        if not self.add(path):
            return
        # Single refs before the file that has them packed: a ref only moves from here to there.
        first = ("logs", "refs", "HEAD", "packed-refs")
        self.held = refs = []
        for name in [*first, *sorted(set(os.listdir(path)) - {*first, "objects"})]:
            p = os.path.join(path, name)
            if not _passing(name):
                self.tree(p) if os.path.isdir(p) and not os.path.islink(p) else self.add(p)
        self.held = None
        objects = os.path.join(path, "objects")
        self.tree(objects, skip={"pack"})
        # git's housekeeping replaces packs by a new one, which is there before the old ones go: look
        # until there is nothing new.
        pack, seen = os.path.join(objects, "pack"), set()
        self.add(pack)
        while os.path.isdir(pack) and (new := sorted(n for n in os.listdir(pack) if n not in seen and not _passing(n))):
            for name in new:
                if self.add(os.path.join(pack, name)):  # one that is gone may come back under its name
                    seen.add(name)
        for info, data in _still_there(path, os.path.relpath(path, self.base), refs):
            self._put(info, data)


def _ref(line: bytes) -> str:
    """The ref a line of packed-refs is about."""
    return os.fsdecode(line.split(b" ", 1)[-1].strip())


def _still_there(path: str, name: str, held: list):
    """What was read of a repository before its objects, without the refs that were deleted since."""
    refs = [os.path.relpath(info.name, name) for info, _ in held] + [
        _ref(line) for info, data in held if os.path.relpath(info.name, name) == "packed-refs" for line in data.splitlines()]
    there = {ref for ref in refs if ref.startswith("refs" + os.sep) and os.path.isfile(os.path.join(path, ref))}
    try:  # after the single ones, as above
        with open(os.path.join(path, "packed-refs"), "rb") as f:
            there |= {_ref(line) for line in f}
    except FileNotFoundError:
        pass
    for info, data in held:
        rel = os.path.relpath(info.name, name)
        if rel.startswith("refs" + os.sep) and info.isfile() and rel not in there:
            continue
        if rel == "packed-refs":
            lines, keep = [], True
            for line in data.splitlines(keepends=True):
                if line[:1] not in b"#^":  # "^…" belongs to the ref above it
                    keep = _ref(line) in there
                if keep or line[:1] == b"#":
                    lines.append(line)
            data = b"".join(lines)
        yield info, data


def backup(cfg, folder: str, keep: int | None = None) -> str:
    """Write a backup into `folder` and return its path. `keep`: how many to have there afterwards;
    the oldest go, and only once the new one is complete."""
    check_owner(cfg)
    data, folder = os.path.realpath(cfg.data_dir), os.path.realpath(folder)
    if os.path.commonpath([data, folder]) == data:
        raise BackupError("keep backups outside the data folder: they would be in the next one, and lost with it")
    if not os.path.isdir(folder):
        raise BackupError(f"there is no folder {folder}")
    lock = FileLock(cfg.lock_path("backup"))
    if not lock.acquire(blocking=False):
        raise BackupError("another backup is running")
    tmp = None
    try:
        for name in os.listdir(folder):  # of one that was cut short
            if name.startswith(".docs-editor-") and name.endswith(".partial"):
                util.remove(os.path.join(folder, name))
        now = datetime.datetime.now(datetime.UTC)
        path = os.path.join(folder, f"docs-editor-{now:%Y%m%d-%H%M%S}.tar.gz")
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".docs-editor-", suffix=".partial")  # 0600
        with os.fdopen(fd, "wb") as f:
            with tarfile.open(fileobj=f, mode="w:gz", compresslevel=1, format=tarfile.PAX_FORMAT) as tar:
                _write(cfg, tar, data, now)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        tmp = None
        if keep:
            for name in sorted((n for n in os.listdir(folder) if NAME.fullmatch(n)), reverse=True)[keep:]:
                os.unlink(os.path.join(folder, name))
        return path
    except OSError as e:
        raise BackupError(f"no backup was made: {e.strerror or e}" + (f" ({e.filename})" if e.filename else "")) from None
    finally:
        if tmp:
            util.remove(tmp)
        lock.release()


def _write(cfg, tar, data: str, now) -> None:
    about = json.dumps({"version": VERSION, "made": now.isoformat(timespec="seconds"), "data_dir": data, "kind": cfg.kind, "upstream": cfg.upstream_url}).encode()
    info = tarfile.TarInfo(MANIFEST)
    info.size, info.mode, info.mtime = len(about), 0o600, int(now.timestamp())
    tar.addfile(info, io.BytesIO(about))
    w = _Writer(tar, data)
    # Who is registered comes before the repository that lists them: someone who registers meanwhile is
    # then in the list only, and logs in again as after any restore.
    w.tree(cfg.secrets_dir, skip=SKIP_SECRETS)
    users = os.path.join(data, "users")
    w.add(users)
    for account in sorted(os.listdir(users)) if os.path.isdir(users) else []:
        if util.valid_account_key(account):
            home = os.path.join(users, account)
            with FileLock(cfg.lock_path("copy-" + account)) as lock:
                if not os.path.isdir(home):  # removed just now, their lock too
                    lock.delete_file()
                    continue
                w.tree(home, skip={"work"})
                if os.path.isdir(os.path.join(home, "work")):
                    w.tree(os.path.join(home, "work"), pages=True)
    done = {"secrets", "users"}
    for name in REPOS:
        if os.path.isdir(os.path.join(data, name)):
            if os.sep in name:
                w.add(os.path.join(data, os.path.dirname(name)))
            w.repo(os.path.join(data, name))
        done.add(name.split(os.sep)[0])
    for name in sorted(os.listdir(data)):  # whatever else a later version keeps there
        if name not in done | SKIP_TOP and not _passing(name) and not name.startswith(ASIDE):
            w.tree(os.path.join(data, name))


# ---- putting one back ---------------------------------------------------------------------------------


def restore(cfg, archive: str, replace: bool = False) -> str:
    """Put a backup into the data folder, which has to be empty, unless `replace`: what is there is
    then moved aside, in the folder itself, and stays until someone deletes it. The server must not run."""
    if os.path.isdir(cfg.data_dir):
        check_owner(cfg)
    from .workers import claim_data  # here: workers.py needs the whole server

    lock = claim_data(cfg)
    aside = None
    try:
        there = [n for n in os.listdir(cfg.data_dir) if n not in ("locks", "lost+found") and not n.startswith(ASIDE)]
        if there and not replace:
            raise BackupError(f"{cfg.data_dir} is not empty. With --replace, what is there is moved aside first, and kept")
        new = tempfile.mkdtemp(dir=cfg.data_dir, prefix=".tmp-restore-")
        try:  # unpacked and looked through before anything there is touched
            about = _unpack(archive, new)
            if (about.get("kind"), about.get("upstream")) != (cfg.kind, cfg.upstream_url):
                raise BackupError(f"the backup is of another repository ({about.get('kind')} {about.get('upstream') or ''}) than the configuration's")
            left_out = _only_data(new)
            _move_to(new, os.path.realpath(cfg.data_dir))
            told = _look_through(new, about, real=os.path.realpath(cfg.data_dir)) + left_out
            if there:
                aside = os.path.join(cfg.data_dir, f"{ASIDE}{datetime.datetime.now(datetime.UTC):%Y%m%d-%H%M%S}")
                os.mkdir(aside, 0o700)
                for n in there:
                    os.rename(os.path.join(cfg.data_dir, n), os.path.join(aside, n))
            for n in os.listdir(new):
                os.rename(os.path.join(new, n), os.path.join(cfg.data_dir, n))
        finally:
            shutil.rmtree(new, ignore_errors=True)
        return told + (f"\nWhat was there before is in {aside}: delete it when you no longer need it." if aside else "")
    except OSError as e:
        raise BackupError(f"not restored: {e.strerror or e}" + (f" ({e.filename})" if e.filename else "")
                          + (f"; what was there before is in {aside}" if aside else "")) from None
    finally:
        lock.release()


def try_restore(archive: str) -> str:
    """Unpack a backup beside itself, look through it as restore() does, and delete that again."""
    try:
        with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.realpath(archive)), prefix=".docs-editor-test-") as tmp:
            about = _unpack(archive, tmp)
            left_out = _only_data(tmp)
            _move_to(tmp, tmp)
            return _look_through(tmp, about, real=tmp) + left_out
    except OSError as e:
        raise BackupError(f"it could not be tried: {e.strerror or e}" + (f" ({e.filename})" if e.filename else "")) from None


def _unpack(archive: str, target: str) -> dict:
    try:
        with gzip.open(archive) as z, tarfile.open(fileobj=z, mode="r:") as tar:
            first = tar.next()
            if first is None or first.name != MANIFEST or first.size > 65536:
                raise BackupError(f"{archive} is not a backup of this server")
            about = json.loads(tar.extractfile(first).read())
            if about.get("version") != VERSION:
                raise BackupError("the backup was made by another version of the docs editor, which this one can't read")
            for info in tar:  # "data": nothing outside the folder
                if not (info.isfile() or info.isdir()):  # backup() writes no links or devices
                    raise BackupError(f"the backup is damaged, or someone changed it: {info.name} is no file or folder")
                tar.extract(info, target, filter="data")
            while z.read(SMALL):  # up to the checksum, which comes after the archive's own end
                pass
        return about
    except (tarfile.TarError, EOFError, ValueError) as e:
        raise BackupError(f"the backup is damaged ({e})") from None
    except OSError as e:
        if e.errno is None:  # gzip's: a wrong checksum, or no gzip file
            raise BackupError(f"the backup is damaged ({e})") from None
        raise


def _only_data(root: str) -> str:
    """Take out of an unpacked backup what could run a program here, should someone have got at the
    file: git's settings beyond those the server makes, hooks, and what backup() never puts in.
    Returns a line for the admin when that was anything."""
    gone = []

    def drop(path, tell=True):
        if os.path.lexists(path):
            shutil.rmtree(path) if os.path.isdir(path) else os.unlink(path)
            if tell:
                gone.append(os.path.relpath(path, root))

    for name in os.listdir(root):
        if name in SKIP_TOP or name == ".git" or name.startswith(ASIDE):
            drop(os.path.join(root, name))
    for name in SKIP_SECRETS:
        drop(os.path.join(root, "secrets", name))
    users = os.path.join(root, "users")
    drop(os.path.join(users, ".git"))
    for account in sorted(os.listdir(users)) if os.path.isdir(users) else []:
        home = os.path.join(users, account)
        if not util.valid_account_key(account) or not os.path.isdir(home):
            drop(home)
            continue
        drop(os.path.join(home, ".git"))
        # Without a repository of its own in it, git would look for one further up, or take the pages for one.
        if os.path.isdir(os.path.join(home, "work")) and not os.path.isdir(os.path.join(home, "work", ".git")):
            raise BackupError(f"the backup is damaged: {os.path.join('users', account, 'work')} is no working copy")
    for d in {*_repos(root), *(os.path.join(root, name) for name in REPOS)}:
        if not os.path.isdir(d):
            continue
        for name in RISKY:
            path = os.path.join(d, name)
            samples = name == "hooks" and os.path.isdir(path) and all(n.endswith(".sample") for n in os.listdir(path))
            drop(path, tell=not samples)
        gone += [f"{os.path.relpath(d, root)}: {key}" for key in _plain_config(os.path.join(d, "config"))]
    if not gone:
        return ""
    gone.sort()
    return ("\nLeft out, because it could run programs here: " + ", ".join(gone[:20]) + (f" and {len(gone) - 20} more" if len(gone) > 20 else "")
            + ". If you put it there yourself, set it again. If not, someone changed the backup: use another one.")


def _plain_config(path: str) -> list[str]:
    """Write a repository's settings again with only SETTINGS in them. Returns the others' names."""
    if not os.path.isfile(path):
        return []
    with tempfile.TemporaryDirectory() as nowhere:  # git reads the file and nothing else; includes are not followed
        p = subprocess.run([shutil.which("git") or "git", "config", "--file", os.path.abspath(path), "--no-includes", "--list", "-z"], cwd=nowhere, capture_output=True, timeout=60,
                           env={"PATH": os.environ.get("PATH", ""), "HOME": nowhere, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CEILING_DIRECTORIES": nowhere, "LC_ALL": "C"})
    if p.returncode:
        raise BackupError(f"the backup is damaged: git can't read {os.path.basename(os.path.dirname(path))}/config")
    lines, gone = [], []
    quote = lambda v: '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    for item in p.stdout.decode("utf-8", "surrogateescape").split("\0"):
        if not item:
            continue
        key, _, value = item.partition("\n")
        if not SETTINGS.fullmatch(key) or not value.isprintable() or "::" in value or value != OFF.get(key, value):
            gone.append("".join(c if c.isprintable() else "?" for c in key)[:100])
            continue
        section, _, rest = key.partition(".")
        sub, _, name = rest.rpartition(".")
        lines.append(f"[{section} {quote(sub)}]" if sub else f"[{section}]")
        lines.append(f"\t{name} = {quote(value)}")
    util.atomic_write(path, ("\n".join(lines) + "\n").encode("utf-8", "surrogateescape"))
    return gone


def _repos(root: str):
    """The git folder of every repository below `root` that borrows the mirror's objects."""
    users = os.path.join(root, "users")
    dirs = [os.path.join(users, a, "work", ".git") for a in (sorted(os.listdir(users)) if os.path.isdir(users) else [])]
    return [d for d in [*dirs, os.path.join(root, "system.git")] if os.path.isdir(d)]


def _move_to(root: str, real: str) -> None:
    """The paths in a restored folder, which will be at `real`: where copies borrow their objects and
    fetch from."""
    mirror = os.path.join(real, "mirror.git")
    git = Git(root)  # as the server runs it; its own files are made anew at every start
    for d in _repos(root):
        util.atomic_write(os.path.join(d, "objects", "info", "alternates"), (os.path.join(mirror, "objects") + "\n").encode())
        if os.path.basename(d) == ".git":
            git.run(["config", "remote.origin.url", mirror], git_dir=d)


def _whole(git: Git, repo: str) -> bool:
    """git's own check, for what is missing or broken only. It also finds fault with how some old
    programs wrote their commits ("error in tree …"): such a repository works, and is backed up as it is."""
    p = git.run(["fsck", "--full", "--no-dangling", "--no-progress", "--no-reflogs"], git_dir=repo, check=False, timeout=3600)
    said = (p.stdout + p.stderr).decode("utf-8", "replace").splitlines()
    return p.returncode == 0 or (bool(said) and all(line.startswith(("error in ", "warning in ", "notice: ")) for line in said))


def _look_through(root: str, about: dict, real: str) -> str:
    """Whether every repository is whole: each object that a branch needs is there. `real`: where the
    folder will be, which the copies' alternates name already."""
    git = Git(root)
    mirror = os.path.join(root, "mirror.git")
    # The copies name a mirror that isn't there yet: tell git where it is for now.
    env = {"GIT_ALTERNATE_OBJECT_DIRECTORIES": os.path.join(mirror, "objects")} if real != root else {}
    bad = []
    for name in ("mirror.git", os.path.join("repos", "docs.git")):
        d = os.path.join(root, name)
        if os.path.isdir(d) and not _whole(git, d):
            bad.append(name)
    copies = 0
    for d in _repos(root):
        if os.path.basename(d) != ".git":
            continue
        copies += 1
        # Only what isn't in the mirror, which was looked at above.
        try:
            git.run(["rev-list", "--quiet", "--objects", "--all", "--not", "--glob=refs/remotes/origin/*"], git_dir=d, env=env, timeout=3600)
        except GitError:
            bad.append(os.path.relpath(os.path.dirname(os.path.dirname(d)), root))
    if bad:
        raise BackupError("the backup is damaged: git objects are missing or broken in " + ", ".join(bad))
    return f"The backup of {about.get('made')} is whole: the repository and {copies} working cop{'y' if copies == 1 else 'ies'}."
