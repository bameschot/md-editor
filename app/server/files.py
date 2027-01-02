"""Files in a user's working copy, for the editor's file API.

Every path from a client is checked (relative, no '..', no '.git' in any letter case or with
trailing dots/spaces, nothing under '.docs-editor/', no component starting with '-') and then
reached one component at a time through directory file descriptors opened with O_NOFOLLOW, so a
symlink, even one committed to the repo, can never lead outside the working copy. Writes are
atomic (temp file + rename in the same directory). Only Markdown and safe picture types may be
written (S1: no SVG or HTML), checked by content, not only by name.

The editor's trash (`.trash/…` to the client) lives in the repository's git directory
(`<git dir>/docs-editor-trash`): never tracked, on the same disk as the files (so a move is a rename),
and private to this working copy.
"""

import contextlib
import errno
import hashlib
import logging
import os
import secrets
import shutil
import stat
import zlib

log = logging.getLogger("docs-editor")

TRASH = ".trash"
TRASH_NAME = "docs-editor-trash"
TMP_NAME = "docs-editor-tmp"
MAX_PATH = 1024
MAX_ENTRIES = 50000
MAX_DEPTH = 24
MAX_MD = 5 << 20
MAX_IMAGE = 20 << 20
MAX_READ = 50 << 20
MAX_TEXTS = 32 << 20  # page text sent along with a listing

DOC_EXT = (".md",)
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".avif": "image/avif"}
# Listed so the editor can find pictures, but never served for display (S1).
LISTED_ONLY = (".svg", ".bmp", ".heic", ".heif", ".tif", ".tiff")

_O_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)


class FileError(Exception):
    def __init__(self, msg: str, status: int = 400, data: dict | None = None):
        super().__init__(msg)
        self.status = status
        self.data = data or {}  # more about it, for the page


# What macOS leaves out when it compares names. git refuses a ".git" with any of them in it.
_UNSEEN = dict.fromkeys([*range(0x200C, 0x2010), *range(0x202A, 0x202F), *range(0x206A, 0x2070), 0xFEFF])


def _norm(seg: str) -> str:
    """How Windows/macOS file systems may see a name: case-folded, without the characters macOS skips,
    what follows a colon (another stream of the same file) and trailing dots and spaces."""
    return seg.translate(_UNSEEN).split(":", 1)[0].rstrip(". ").casefold()


def check_path(p) -> list[str]:
    if not isinstance(p, str) or not p or len(p) > MAX_PATH or p.startswith("/") or "\\" in p or "\0" in p:
        raise FileError("bad path")
    parts = p.split("/")
    for s in parts:
        try:
            size = len(s.encode("utf-8"))
        except UnicodeEncodeError:  # half a character: JSON can hold it, a file name can't
            raise FileError("bad path") from None
        if s in ("", ".", "..") or size > 255 or s.startswith("-") or any(ord(c) < 32 or ord(c) == 127 for c in s):
            raise FileError("bad path")
        n = _norm(s)
        if n == ".git" or n.startswith("git~"):
            raise FileError("bad path")
    if _norm(parts[0]) == ".docs-editor":
        raise FileError("the editor's own files can't be changed here", 403)
    return parts


def blob_id(data: bytes) -> str:
    """The git blob id of some bytes (SHA-1, as git computes it)."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def image_type(data: bytes) -> str | None:
    """The picture type from the file's first bytes."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:12] in (b"ftypavif", b"ftypavis"):
        return "image/avif"
    return None


def ext_of(name: str) -> str:
    i = name.rfind(".")
    return name[i:].lower() if i > 0 else ""


class Tree:
    """One working copy. All operations of one user run under its lock (Workspaces.lock), which git
    commands on it take too: no interleaved writes.
    `on_change(paths)` hears about every change (still under the lock), for autocommits.
    `check()` is asked before every change (under it too), and raises when it may not be made."""

    def __init__(self, root: str, lock, git_dir: str | None = None, on_change=None):
        self.root = os.path.realpath(root)
        gd = os.path.realpath(git_dir or os.path.join(root, ".git"))
        self.trash = os.path.join(gd, TRASH_NAME)
        self.tmp = os.path.join(gd, TMP_NAME)  # temp files stay out of the tracked tree
        self.objects = os.path.join(gd, "objects")
        self.config = os.path.join(gd, "config")
        self.lock = lock
        self.on_change = on_change or (lambda paths: None)
        self.check = lambda: None

    @contextlib.contextmanager
    def _changing(self):
        """Under the lock, for whatever changes files: also one that fails halfway counts as a change."""
        with self.lock:
            self.check()
            try:
                yield
            finally:
                self.lock.changed(files_only=True)

    def _tell(self, paths) -> None:
        self.lock.changed(files_only=True)  # first: whoever hears of the change may look at once
        self.on_change(paths)

    # ---- descriptor walking -------------------------------------------------------------------

    def _root_fd(self, parts) -> tuple[int, list[str]]:
        """The descriptor to start from and the remaining parts (the trash has its own root)."""
        if parts and parts[0] == TRASH:
            return self._trash_fd(), parts[1:]
        try:
            return os.open(self.root, _O_DIR), parts
        except FileNotFoundError:  # the person was removed while this request waited
            raise FileError("log in again", 401) from None

    def _trash_fd(self) -> int:
        os.makedirs(self.trash, 0o700, exist_ok=True)
        return os.open(self.trash, _O_DIR)

    def _walk(self, fd: int, parts, create=False) -> int:
        """Open nested directories without following symlinks. Returns a new descriptor."""
        cur = os.dup(fd)
        try:
            for s in parts:
                try:
                    nxt = os.open(s, _O_DIR, dir_fd=cur)
                except FileNotFoundError:
                    if not create:
                        raise FileError("not found", 404) from None
                    os.mkdir(s, 0o755, dir_fd=cur)
                    nxt = os.open(s, _O_DIR, dir_fd=cur)
                except OSError:  # a file, or a symlink (O_NOFOLLOW refuses it)
                    raise FileError("not a folder (or a link)", 409) from None
                os.close(cur)
                cur = nxt
            return cur
        except BaseException:
            os.close(cur)
            raise

    def _parent(self, p: str, create=False) -> tuple[int, str]:
        parts = check_path(p)
        root, rest = self._root_fd(parts)
        if not rest:  # the trash folder itself
            os.close(root)
            raise FileError("bad path")
        try:
            return self._walk(root, rest[:-1], create), rest[-1]
        finally:
            os.close(root)

    @staticmethod
    def _lstat(fd: int, name: str):
        try:
            return os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return None

    # ---- listing ----------------------------------------------------------------------------------

    def tree(self, texts: bool = False) -> list[dict]:
        """Folders, Markdown files and pictures: [{p, d, s, m}] (path, is folder, size, mtime ms).
        `texts`: documents come with their text and version too (t, b: the blob id), up to MAX_TEXTS
        bytes in all; one without them is to be read on its own."""
        out = []
        left = [MAX_TEXTS] if texts else None
        with self.lock:
            fd = os.open(self.root, _O_DIR)
            try:
                self._list(fd, "", 0, out, True, left)
                tfd = self._trash_fd()
                try:
                    out.append({"p": TRASH, "d": True, "s": 0, "m": 0})
                    self._list(tfd, TRASH, 1, out, False, left)
                finally:
                    os.close(tfd)
            finally:
                os.close(fd)
        return out

    def _list(self, fd, prefix, depth, out, top, left=None):
        if depth > MAX_DEPTH:
            return
        with os.scandir(fd) as it:
            entries = sorted(it, key=lambda e: e.name)
        for e in entries:
            if len(out) >= MAX_ENTRIES:
                raise FileError("too many files in the repository", 507)
            name = e.name
            if name.startswith(".") or name == "node_modules" or e.is_symlink():
                continue
            p = f"{prefix}/{name}" if prefix else name
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISDIR(st.st_mode):
                out.append({"p": p, "d": True, "s": 0, "m": st.st_mtime_ns // 1_000_000})
                try:
                    sub = os.open(name, _O_DIR, dir_fd=fd)
                except OSError:
                    continue
                try:
                    self._list(sub, p, depth + 1, out, False, left)
                finally:
                    os.close(sub)
            elif stat.S_ISREG(st.st_mode):
                ext = ext_of(name)
                if ext in DOC_EXT or ext in IMAGE_TYPES or ext in LISTED_ONLY:
                    e = {"p": p, "d": False, "s": st.st_size, "m": st.st_mtime_ns // 1_000_000}
                    if left and ext in DOC_EXT and st.st_size <= min(left[0], MAX_MD):
                        self._add_text(fd, name, e, left)
                    out.append(e)

    @staticmethod
    def _add_text(fd, name, e, left) -> None:
        try:
            f = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0), dir_fd=fd)
            with os.fdopen(f, "rb") as f:
                data = f.read(e["s"] + 1)
            if len(data) != e["s"] or data.startswith(b"\xef\xbb\xbf"):  # changed just now; or a browser reads it otherwise
                return
            e["t"], e["b"] = data.decode("utf-8"), blob_id(data)
            left[0] -= len(data)
        except (OSError, UnicodeDecodeError):
            pass

    # ---- files ------------------------------------------------------------------------------------

    def read(self, p: str) -> tuple[bytes, int, str]:
        """(bytes, mtime ms, content type). Pictures other than the safe types come back as plain bytes."""
        with self.lock:
            pfd, name = self._parent(p)
            try:
                try:
                    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0), dir_fd=pfd)
                except FileNotFoundError:
                    raise FileError("not found", 404) from None
                except OSError:
                    raise FileError("not a file", 409) from None
                try:
                    st = os.fstat(fd)
                    if not stat.S_ISREG(st.st_mode):
                        raise FileError("not a file", 409)
                    if st.st_size > MAX_READ:
                        raise FileError("file too large", 413)
                    with os.fdopen(os.dup(fd), "rb") as f:
                        data = f.read(MAX_READ + 1)
                finally:
                    os.close(fd)
            finally:
                os.close(pfd)
        ext = ext_of(name)
        ctype = "text/markdown; charset=utf-8" if ext in DOC_EXT else IMAGE_TYPES.get(ext) if image_type(data) == IMAGE_TYPES.get(ext) else "application/octet-stream"
        return data, st.st_mtime_ns // 1_000_000, ctype

    @staticmethod
    def check_content(name: str, data: bytes) -> None:
        ext = ext_of(name)
        if ext in DOC_EXT:
            if len(data) > MAX_MD:
                raise FileError("document too large", 413)
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                raise FileError("documents must be UTF-8 text") from None
            return
        if ext in IMAGE_TYPES:
            if len(data) > MAX_IMAGE:
                raise FileError("picture too large", 413)
            if data and image_type(data) != IMAGE_TYPES[ext]:
                raise FileError("the picture's content does not match its type")
            return
        raise FileError("only Markdown files and PNG, JPEG, GIF, WebP or AVIF pictures can be saved", 415)

    def write(self, p: str, data: bytes) -> int:
        """Write a file atomically (creating folders above it). Returns the new mtime in ms."""
        with self._changing():
            pfd, name = self._parent(p, create=True)
            try:
                self.check_content(name, data)
                st = self._lstat(pfd, name)
                if st and not stat.S_ISREG(st.st_mode):
                    raise FileError("a folder or link is in the way", 409)
                os.makedirs(self.tmp, 0o700, exist_ok=True)
                tfd = os.open(self.tmp, _O_DIR)
                tmp = f"w-{secrets.token_hex(8)}"
                try:
                    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=tfd)
                    try:
                        with os.fdopen(fd, "wb") as f:
                            f.write(data)
                            f.flush()
                            os.fsync(f.fileno())
                        try:
                            os.replace(tmp, name, src_dir_fd=tfd, dst_dir_fd=pfd)
                        except OSError as e:
                            if e.errno != errno.EXDEV:
                                raise
                            raise FileError("the repository's git folder is on another disk", 500) from None
                    except BaseException:
                        try:
                            os.unlink(tmp, dir_fd=tfd)
                        except FileNotFoundError:
                            pass
                        raise
                finally:
                    os.close(tfd)
                mtime = os.stat(name, dir_fd=pfd, follow_symlinks=False).st_mtime_ns // 1_000_000
            finally:
                os.close(pfd)
            if not p.startswith(TRASH + "/"):
                self._tell([p])
            return mtime

    def store(self, data: bytes) -> bool:
        """Keep these bytes as a git object, as `git hash-object -w` does, without starting git (every
        save comes here). False: this repository's objects are not SHA-1 ones; ask git."""
        with open(self.config, "rb") as f:
            if b"objectformat" in f.read().lower():
                return False
        blob = blob_id(data)
        folder = os.path.join(self.objects, blob[:2])
        path = os.path.join(folder, blob[2:])
        content = b"blob %d\0" % len(data) + data
        try:
            with open(path, "rb") as f:
                whole = zlib.decompress(f.read()) == content
            if whole:
                os.utime(path)  # there already: as good as new, for the housekeeping that drops old ones
                return True
            log.warning("a damaged git object was written anew: %s", path)
        except FileNotFoundError:
            pass
        except zlib.error:  # cut short or emptied, as after a power cut
            log.warning("a damaged git object was written anew: %s", path)
        try:
            os.mkdir(folder)
        except FileExistsError:
            pass
        tmp = os.path.join(folder, f"tmp_obj_{secrets.token_hex(8)}")  # a name git's own cleaning knows
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o444)
            with os.fdopen(fd, "wb") as f:
                f.write(zlib.compress(content, 1))
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return True

    def exists(self, p: str) -> bool:
        with self.lock:
            try:
                pfd, name = self._parent(p)
            except FileError:
                return False
            try:
                return self._lstat(pfd, name) is not None
            finally:
                os.close(pfd)

    def size(self, p: str) -> int:
        """The size of the file at `p`; 0 if there is none (or something else is there)."""
        with self.lock:
            try:
                pfd, name = self._parent(p)
            except FileError:
                return 0
            try:
                st = self._lstat(pfd, name)
                return st.st_size if st and stat.S_ISREG(st.st_mode) else 0
            finally:
                os.close(pfd)

    def mkdir(self, p: str) -> None:
        with self._changing():
            parts = check_path(p)
            root, rest = self._root_fd(parts)
            try:
                os.close(self._walk(root, rest, create=True))
            finally:
                os.close(root)

    def move(self, src: str, dst: str) -> None:
        """Move a file or folder (the trash included). Never overwrites."""
        with self._changing():
            if check_path(dst)[:len(check_path(src))] == check_path(src) and src != dst:
                raise FileError("a folder can't be moved into itself", 409)
            sfd, sname = self._parent(src)
            try:
                dfd, dname = self._parent(dst, create=True)
                try:
                    st = self._lstat(sfd, sname)
                    if st is None:
                        raise FileError("not found", 404)
                    if stat.S_ISLNK(st.st_mode):
                        raise FileError("links can't be moved", 409)
                    # What the repository brought (an SVG) may be moved too, as what it is.
                    if not stat.S_ISDIR(st.st_mode) and not ext_of(sname) == ext_of(dname) in LISTED_ONLY:
                        self.check_content(dname, b"")
                    if self._lstat(dfd, dname) is not None and not self._same_name(sfd, sname, dfd, dname):
                        raise FileError("something with that name exists already", 409)
                    try:
                        os.rename(sname, dname, src_dir_fd=sfd, dst_dir_fd=dfd)
                    except OSError as e:
                        if e.errno != errno.EINVAL:
                            raise
                        raise FileError("a folder can't be moved into itself", 409) from None  # on a disk that ignores case
                finally:
                    os.close(dfd)
            finally:
                os.close(sfd)
            self._tell([q for q in (src, dst) if not q.startswith(TRASH + "/")])

    @staticmethod
    def _same_name(sfd, sname, dfd, dname) -> bool:
        """A rename that only changes letter case on a case-insensitive disk finds 'itself'."""
        a = os.stat(sname, dir_fd=sfd, follow_symlinks=False)
        b = os.stat(dname, dir_fd=dfd, follow_symlinks=False)
        return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)

    @staticmethod
    def _size_below(pfd: int, name: str) -> int:
        total = 0
        for _, _, files, fd in os.fwalk(name, dir_fd=pfd, follow_symlinks=False):
            for f in files:
                try:
                    total += os.stat(f, dir_fd=fd, follow_symlinks=False).st_size
                except OSError:
                    pass
        return total

    def remove(self, p: str, recursive: bool = False) -> int:
        """Returns how many bytes of files are gone."""
        freed = 0
        with self._changing():
            pfd, name = self._parent(p)
            try:
                st = self._lstat(pfd, name)
                if st is None:
                    raise FileError("not found", 404)
                if stat.S_ISDIR(st.st_mode):
                    if recursive:
                        freed = self._size_below(pfd, name)
                        shutil.rmtree(name, dir_fd=pfd)
                    else:
                        try:
                            os.rmdir(name, dir_fd=pfd)
                        except OSError:
                            raise FileError("the folder is not empty", 409) from None
                else:
                    os.unlink(name, dir_fd=pfd)
                    freed = st.st_size
            finally:
                os.close(pfd)
            if not p.startswith(TRASH + "/"):
                self._tell([p])
        return freed
