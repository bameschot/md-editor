"""The read-mode site's data: nav, pages, search, backlinks, tags and raw files.

S2/G2: one shared index is built from upstream main (the mirror), cached per commit, with each
document's parse cached by its git blob id (so every user shares them). Viewers read main. An
editor reads their own working copy: the files that differ from main (`git diff <main>` plus
untracked files) are read from disk, parsed and laid over the shared index, and marked as drafts.
Local mode does the same with the checkout, over its upstream branch.

Paths from the client go through files.check_path (no `..`, `.git` or `.docs-editor/`), and
working-copy files are read through the guarded Tree. Hidden paths, node_modules, the templates
folder and SUMMARY.md are left out of the nav; `.docs-editor/` never appears anywhere.
"""

import hashlib
import json
import os
import posixpath
import re
import threading
import time
from collections import OrderedDict
from urllib.parse import quote

from . import comments, gitdiff, mdindex
from .files import IMAGE_TYPES, FileError, blob_id, check_path, ext_of, image_type
from .gitrun import NO_SUBMODULES

PARSE_CACHE = 20000
MAX_RESULTS = 50
NAV_CACHE = 4  # commits whose finished nav is kept
BASE_CACHE = 32  # commits whose index is kept: main, and the branches people have open
UPDATED_CACHE = 20000  # pages (at a commit) whose last change is remembered
TEXT_CACHE = 32 << 20  # bytes of page text kept, by blob id
OVERLAY_CACHE = 1000  # editors whose changes to main are remembered
OVERLAY_FOR = 60  # seconds at most, should anything but this server change a working copy
DOC_EXT = ".md"


def doc_url(path: str) -> str:
    """`guide/setup.md` -> /docs/guide/setup, `guide/README.md` -> /docs/guide/."""
    d, base = posixpath.split(path)
    if base.lower() in ("readme.md", "index.md"):
        return folder_url(d)
    return "/docs/" + quote(re.sub(r"\.md$", "", path, flags=re.I))


def folder_url(folder: str) -> str:
    return "/docs/" + (quote(folder) + "/" if folder else "")


RE_RAW = re.compile(r":\d+ \d+ ([0-9a-f]{40,64}) ([0-9a-f]{40,64}) [A-Z]")  # a file's blobs before and after, in git log --raw


class View:
    """What one user sees: {path: entry} for documents and other files, and where they come from."""

    def __init__(self, base: str | None, docs: dict, files: dict, drafts: set, source, plain: bool = False, ids: dict | None = None):
        self.base = base
        self.docs = docs  # path -> mdindex.Doc
        self.files = files  # path -> size, for non-document files (pictures, downloads)
        self.drafts = drafts  # paths that differ from main (editors only)
        self.source = source
        self.plain = plain  # exactly the base commit: nothing added, changed or deleted on top
        self.ids = ids or {}  # path -> blob id of the base commit's documents (shared: read only)


class SiteService:
    url, folder_url = staticmethod(doc_url), staticmethod(folder_url)

    def __init__(self, cfg, git, local_git, mirror, spaces, templates: str = "templates"):
        self.cfg = cfg
        self.git = git
        self.local_git = local_git
        self.mirror = mirror
        self.spaces = spaces
        self.templates = templates
        self._parsed: OrderedDict = OrderedDict()  # (blob id, path) -> Doc
        self._bases: OrderedDict = OrderedDict()  # (git dir, commit) -> (docs, files, blob ids)
        self._navs: OrderedDict = OrderedDict()  # commit -> its nav as JSON
        self._overlays: OrderedDict = OrderedDict()  # working copy -> (its version, base, when, what differs)
        self._texts: OrderedDict = OrderedDict()  # blob id -> bytes
        self._texts_size = 0
        self._updated: OrderedDict = OrderedDict()  # (commit, path) -> who changed the page last
        self._lock = threading.Lock()
        self._nav_lock = threading.Lock()  # one nav is built at a time: the others asking for it wait

    # ---- parsing with the shared cache ---------------------------------------------------------

    def _parse(self, bid: str, path: str, data: bytes) -> mdindex.Doc:
        key = (bid, path)
        with self._lock:
            doc = self._parsed.get(key)
            if doc:
                self._parsed.move_to_end(key)
                return doc
        doc = mdindex.parse(path, data.decode("utf-8", "replace"))
        with self._lock:
            self._parsed[key] = doc
            while len(self._parsed) > PARSE_CACHE:
                self._parsed.popitem(last=False)
        return doc

    # ---- the base (main) -------------------------------------------------------------------------

    def _git(self, local: bool):
        return self.local_git if local else self.git

    def _base_index(self, commit: str, git_dir: str | None, cwd: str | None, local: bool):
        key = (git_dir or cwd, commit)
        with self._lock:
            hit = self._bases.get(key)
            if hit:
                return hit
        g = self._git(local)
        out = g.run(["ls-tree", "-r", "-z", "--long", commit], git_dir=git_dir, cwd=cwd).stdout
        docs, files, want = {}, {}, []
        for rec in out.split(b"\0"):
            if not rec:
                continue
            meta, path = rec.split(b"\t", 1)
            mode, kind, bid, size = meta.split()
            path = path.decode("utf-8", "replace")
            if kind != b"blob" or mode == b"120000" or not self.public(path):
                continue
            if path.lower().endswith(DOC_EXT):
                want.append((bid.decode(), path))
            else:
                files[path] = int(size) if size != b"-" else 0
        missing = []
        with self._lock:
            for bid, path in want:
                doc = self._parsed.get((bid, path))
                if doc:
                    docs[path] = doc
                else:
                    missing.append((bid, path))
        if missing:
            for (bid, path), data in zip(missing, self._cat_blobs(g, [b for b, _ in missing], git_dir, cwd)):
                docs[path] = self._parse(bid, path, data)
        result = (docs, files, {path: bid for bid, path in want})
        with self._lock:
            self._bases[key] = result
            while len(self._bases) > BASE_CACHE:
                self._bases.popitem(last=False)
        return result

    @staticmethod
    def _cat_blobs(g, bids, git_dir, cwd) -> list[bytes]:
        out = g.run(["cat-file", "--batch"], git_dir=git_dir, cwd=cwd, stdin=("\n".join(bids) + "\n").encode()).stdout
        blobs, i = [], 0
        for _ in bids:
            nl = out.index(b"\n", i)
            header = out[i:nl].split()
            if len(header) < 3 or header[1] != b"blob":
                blobs.append(b"")
                i = nl + 1
                continue
            size = int(header[2])
            blobs.append(out[nl + 1:nl + 1 + size])
            i = nl + 1 + size + 1
        return blobs

    def only_comments(self, g, loc: dict, pairs: list) -> set:
        """Of these (blob before, blob after) of pages, those where only the comments on the page are others."""
        out, pairs = set(), [x for x in dict.fromkeys(pairs) if x[0].strip("0") and x[1].strip("0")]
        for i in range(0, len(pairs), 500):
            part = pairs[i:i + 500]
            blobs = self._cat_blobs(g, [b for x in part for b in x], loc.get("git_dir"), loc.get("cwd"))
            for k, x in enumerate(part):
                two = blobs[2 * k:2 * k + 2]
                if any(b"<!-- comments" in b for b in two):
                    was, now = (comments.without(b.decode("utf-8", "replace")).rstrip() for b in two)
                    if was == now:
                        out.add(x)
        return out

    def public(self, path: str) -> bool:
        parts = path.split("/")
        if any(p.startswith(".") for p in parts) or "node_modules" in parts:
            return False
        try:
            check_path(path)
        except FileError:
            return False
        return True

    def in_nav(self, path: str) -> bool:
        parts = path.split("/")
        return parts[0] != self.templates and path != "SUMMARY.md" and "assets" not in parts[:-1]

    # ---- views ---------------------------------------------------------------------------------

    def view(self, session, tree=None) -> View:
        """`tree`: the editor's working copy (the app makes it, with the user's token if needed)."""
        if self.cfg.mode == "local":
            return self._local_view(tree)
        if session.role == "editor" and tree is not None:
            return self._editor_view(tree)
        return self._main_view()

    def _main_view(self) -> View:
        head = self.mirror.head()
        if not head:
            return View(None, {}, {}, set(), ("mirror", self.mirror.dir))
        docs, files, ids = self._base_index(head, self.mirror.dir, None, False)
        return View(head, dict(docs), dict(files), set(), ("mirror", self.mirror.dir), plain=True, ids=ids)

    def branch_view(self, commit: str, changed) -> View:
        """Another branch, as it is at `commit`; `changed`: what differs there from main, which is marked."""
        docs, files, ids = self._base_index(commit, self.mirror.dir, None, False)
        return View(commit, dict(docs), dict(files), {p for p in changed if p in docs or p in files}, ("mirror", self.mirror.dir), ids=ids)

    def main_paths(self):
        """The paths of the pages on main (read only: it is the shared index itself)."""
        head = self.mirror.head()
        return self._base_index(head, self.mirror.dir, None, False)[0] if head else {}

    def _editor_view(self, tree) -> View:
        head = self.mirror.head()
        return self._overlay(tree, head, tree.root, False, git_dir_for_base=self.mirror.dir)

    def _local_view(self, tree) -> View:
        g = self.local_git
        base = None
        for ref in (f"refs/remotes/origin/{self.cfg.branch}", f"refs/heads/{self.cfg.branch}", "refs/remotes/origin/main", "refs/heads/main",
                    "refs/remotes/origin/master", "refs/heads/master", "HEAD"):
            p = g.run(["rev-parse", "--verify", "-q", ref + "^{commit}"], cwd=tree.root, check=False)
            if p.returncode == 0:
                base = p.stdout.decode().strip()
                break
        return self._overlay(tree, base, tree.root, True, git_dir_for_base=None)

    def _overlay(self, tree, base, work, local, git_dir_for_base) -> View:
        docs, files, ids = {}, {}, {}
        if base:
            docs, files, ids = self._base_index(base, git_dir_for_base, None if git_dir_for_base else work, local)
            docs, files = dict(docs), dict(files)
        gone, my_docs, my_files, plain = self._changes(tree, base, work, local)
        for path in gone:
            docs.pop(path, None)
            files.pop(path, None)
        docs.update(my_docs)
        files.update(dict.fromkeys(my_files, 0))
        return View(base, docs, files, my_docs.keys() | my_files, ("work", tree), plain, ids)

    def _changes(self, tree, base, work, local) -> tuple:
        """_find_changes(), remembered until the working copy or main changes. Only on the server:
        a local checkout is also changed by whatever else you use."""
        if local or not base:
            return self._find_changes(tree, base, work, local)
        version, now = tree.lock.version, time.monotonic()  # the version from before looking
        with self._lock:
            hit = self._overlays.get(work)
            if hit and hit[0] is version and hit[1] == base and 0 <= now - hit[2] < OVERLAY_FOR:
                self._overlays.move_to_end(work)
                return hit[3]
        found = self._find_changes(tree, base, work, local)
        with self._lock:
            self._overlays[work] = (version, base, now, found)
            self._overlays.move_to_end(work)
            while len(self._overlays) > OVERLAY_CACHE:
                self._overlays.popitem(last=False)
        return found

    def forget(self, account: str) -> None:
        with self._lock:
            self._overlays.pop(os.path.realpath(self.spaces.work_dir(account)), None)

    def _find_changes(self, tree, base, work, local) -> tuple:
        """What differs from main in a working copy: (paths deleted, {path: Doc} of the documents and
        the set of the other files added or changed, whether it is nothing at all)."""
        g = self._git(local)
        if base:
            # The user's own changes: against where their branch left main (files that only changed
            # upstream show main's newer version, not a stale copy marked as a draft).
            mb = g.run(["merge-base", "HEAD", base], cwd=work, check=False)
            since = mb.stdout.decode().strip() if mb.returncode == 0 and mb.stdout.strip() else base
            changed = g.run(["diff", "--name-status", "-z", "--no-renames", NO_SUBMODULES, since], cwd=work).stdout.decode("utf-8", "replace").split("\0")
            changes = [(changed[i], changed[i + 1]) for i in range(0, len(changed) - 1, 2)]
        else:
            changes = []
            for e in tree.tree():
                if not e["d"] and not e["p"].startswith(".trash"):
                    changes.append(("A", e["p"]))
        untracked = g.run(["ls-files", "-z", "--others", "--exclude-standard"], cwd=work).stdout.decode("utf-8", "replace").split("\0")
        changes += [("A", p) for p in untracked if p]
        gone, my_docs, my_files = set(), {}, set()
        changes = [(code, path) for code, path in changes if self.public(path)]
        plain = base is not None and not changes
        texts = self._read_drafts(tree, [p for code, p in changes if code != "D" and p.lower().endswith(DOC_EXT)])
        for code, path in changes:
            if code == "D":
                gone.add(path)
                continue
            if path.lower().endswith(DOC_EXT):
                data = texts.get(path)
                if data is None:
                    continue
                my_docs[path] = self._parse(blob_id(data), path, data)
            else:
                my_files.add(path)
        return gone, my_docs, my_files, plain

    @staticmethod
    def _read_drafts(tree, paths) -> dict:
        """{path: bytes} of the files that can be read. Under the lock once for all of them: taking
        it for each made a page view slower with every draft someone has."""
        out = {}
        if paths:
            with tree.lock:
                for p in paths:
                    try:
                        out[p] = tree.read(p)[0]
                    except FileError:
                        pass
        return out

    # ---- what the API returns -------------------------------------------------------------------

    def nav(self, v: View) -> dict:
        pages = {p: {"title": d.title, "url": doc_url(p), "draft": p in v.drafts, "tags": d.tags, "order": d.order, "nav": self.in_nav(p)}
                 for p, d in v.docs.items()}
        summary = v.docs.get("SUMMARY.md")
        if summary is not None:
            tree = self._summary_tree(v)
        else:
            tree = self._folder_tree(v)
        downloads = sorted(p for p in v.files if ext_of(p) not in IMAGE_TYPES and self.in_nav(p))
        return {"pages": pages, "tree": tree, "downloads": downloads, "base": v.base, "summary": summary is not None,
                "mine": v.source[0] == "work" and not v.plain}  # whether there is something to publish

    def nav_json(self, v: View) -> str:
        """nav() as JSON. Everyone who sees a commit as it is (viewers, and editors without drafts)
        gets the same one, built once per commit."""
        if not v.plain or not v.base:
            return json.dumps(self.nav(v), ensure_ascii=False)
        with self._nav_lock:
            text = self._navs.get(v.base)
            if text is None:
                text = self._navs[v.base] = json.dumps(self.nav(v), ensure_ascii=False)
                while len(self._navs) > NAV_CACHE:
                    self._navs.popitem(last=False)
            else:
                self._navs.move_to_end(v.base)
            return text

    def _summary_tree(self, v: View) -> list:
        text = self._read(v, "SUMMARY.md").decode("utf-8", "replace")

        def walk(nodes):
            out = []
            for n in nodes:
                path = n["path"] if n["path"] in v.docs else None
                out.append({"title": n["title"] or (v.docs[path].title if path else ""), "path": path, "children": walk(n["children"])})
            return out

        return walk(mdindex.parse_summary(text))

    def _folder_tree(self, v: View) -> list:
        """Folders and documents; a folder's README.md (or index.md) is its page. Sorted by `order:`,
        then title."""
        root = {"children": {}, "docs": []}
        for p in v.docs:
            if not self.in_nav(p):
                continue
            parts = p.split("/")
            node = root
            for part in parts[:-1]:
                node = node["children"].setdefault(part, {"children": {}, "docs": []})
            node["docs"].append(p)

        def landing(dirpath, node):
            for name in ("README.md", "readme.md", "index.md"):
                cand = f"{dirpath}/{name}" if dirpath else name
                if cand in node["docs"]:
                    return cand
            return None

        def key(item):
            order = item.get("_order")
            return (order is None, order if order is not None else 0, item["title"].lower())

        def build(dirpath, node):
            items = []
            land = landing(dirpath, node)
            for name, child in node["children"].items():
                sub = f"{dirpath}/{name}" if dirpath else name
                cl = landing(sub, child)
                kids = build(sub, child)
                title = v.docs[cl].title if cl else mdindex.title_from_name(sub + "/README.md")
                items.append({"title": title, "path": cl, "folder": sub, "children": kids, "_order": v.docs[cl].order if cl else None})
            for p in node["docs"]:
                if p == land:
                    continue
                items.append({"title": v.docs[p].title, "path": p, "children": [], "_order": v.docs[p].order})
            items.sort(key=key)
            for it in items:
                it.pop("_order", None)
            if not dirpath and land:  # the repo's README is the home page, first in the nav
                items.insert(0, {"title": v.docs[land].title, "path": land, "children": []})
            return items

        return build("", root)

    def _read(self, v: View, path: str) -> bytes:
        kind, src = v.source
        if kind == "work" and (path in v.drafts or v.base is None):
            data, _, _ = src.read(path)
            return data
        if v.base is None:
            raise FileError("not found", 404)
        bid = v.ids.get(path)
        if bid:
            with self._lock:
                data = self._texts.get(bid)
                if data is not None:
                    self._texts.move_to_end(bid)
                    return data
        g = self.local_git if self.cfg.mode == "local" else self.git
        loc = {"git_dir": src} if kind == "mirror" else ({"cwd": src.root} if self.cfg.mode == "local" else {"git_dir": self.mirror.dir})
        p = g.run(["cat-file", "blob", f"{v.base}:{path}"], check=False, **loc)
        if p.returncode != 0:
            raise FileError("not found", 404)
        if bid:
            self._keep_text(bid, p.stdout)
        return p.stdout

    def _keep_text(self, bid: str, data: bytes) -> None:
        with self._lock:
            if bid in self._texts or len(data) > TEXT_CACHE // 8:
                return
            self._texts[bid] = data
            self._texts_size += len(data)
            while self._texts_size > TEXT_CACHE:
                self._texts_size -= len(self._texts.popitem(last=False)[1])

    def page(self, v: View, path: str) -> dict:
        check_path(path)
        doc = v.docs.get(path)
        if doc is None or not self.public(path):
            raise FileError("no such page", 404)
        data = self._read(v, path)
        text = data.decode("utf-8", "replace")
        backlinks = sorted(({"path": p, "title": d.title, "draft": p in v.drafts} for p, d in v.docs.items()
                            if p != path and (path in d.links or self._links_by_title(d, doc) or self._links_dir(d, path))),
                           key=lambda x: x["title"].lower())
        return {"path": path, "url": doc_url(path), "title": doc.title, "text": text, "draft": path in v.drafts,
                "description": doc.description, "tags": doc.tags, "updated": self.updated(v, path), "backlinks": backlinks,
                "owners": doc.owners, "review": doc.review, "reviewed": doc.reviewed,
                "blob": blob_id(data) if text.encode("utf-8") == data else None}  # what a comment on it is written onto

    @staticmethod
    def _links_by_title(d, target) -> bool:
        low = target.title.lower()
        return any(w.lower() == low for w in d.wiki)

    @staticmethod
    def _links_dir(d, path) -> bool:
        """A link to a folder reaches its README."""
        folder, base = posixpath.split(path)
        return base.lower() in ("readme.md", "index.md") and (folder in d.links or (folder + "/") in d.links)

    def updated(self, v: View, path: str, base: str | None = None) -> dict | None:
        """Who changed the page last on main (or the user's own branch for a draft); comments on it are
        no change of it. `base`: another commit of this copy to look from."""
        base = base or v.base
        if base is None:
            return None
        key = (base, path)  # a commit's history never changes
        with self._lock:
            hit = self._updated.get(key)
            if hit:
                self._updated.move_to_end(key)
                return hit
        kind, src = v.source
        g = self.local_git if self.cfg.mode == "local" else self.git
        loc = {"git_dir": src} if kind == "mirror" else ({"cwd": src.root})
        info = None
        for n in ("-1", "-20"):  # (to look for more than one is a longer walk, and hardly ever needed)
            p = g.run(["log", n, "--format=%x1e%an%x00%at%x00%H%x00", "--raw", "--no-abbrev", "--no-renames", "-z", base, "--", path], check=False, **loc)
            found = [r.split("\0") for r in p.stdout.decode("utf-8", "replace").split("\x1e")[1:]]
            if p.returncode != 0 or not found or len(found[0]) < 3:
                return None
            blobs = [RE_RAW.search(" ".join(r[3:])) for r in found]
            said = self.only_comments(g, loc, [m.groups() for m in blobs if m])
            hit = next((r for r, m in zip(found, blobs, strict=True) if not (m and m.groups() in said)), None)
            info = dict(zip(("name", "at", "commit"), hit or found[0], strict=False))
            info["at"] = int(info["at"])
            if hit:
                break
        with self._lock:
            self._updated[key] = info
            while len(self._updated) > UPDATED_CACHE:
                self._updated.popitem(last=False)
        return info

    def updated_many(self, v: View, paths) -> dict:
        """updated() for many pages in one walk over the history (one git call, not one per page):
        each page's newest commit that changed it."""
        if v.base is None:
            return {}
        kind, src = v.source
        g = self.local_git if self.cfg.mode == "local" else self.git
        loc = {"git_dir": src} if kind == "mirror" else ({"cwd": src.root})
        p = g.run(["log", "--format=%x01%an%x00%at%x00%H", "--name-only", "-z", "--no-renames", v.base], check=False, **loc)
        if p.returncode != 0:
            return {}
        want, out = set(paths), {}
        for chunk in p.stdout.decode("utf-8", "replace").split("\x01")[1:]:
            fields = chunk.split("\0")
            if len(fields) < 3:
                continue
            info = None
            for path in fields[3:]:
                path = path.lstrip("\n")
                if path in want and path not in out:
                    info = info or {"name": fields[0], "at": int(fields[1]), "commit": fields[2]}
                    out[path] = info
            if len(out) == len(want):
                break
        return out

    # ---- the static HTML export --------------------------------------------------------------

    def export(self, v: View) -> dict:
        """Everything the static HTML export needs in one answer: the nav, every page in it with its
        text, last change and backlinks, and the other files (pictures and downloads it may copy).
        The same view as reading: viewers get main, editors their own working copy."""
        landing, by_title = {}, {}
        for p, d in v.docs.items():
            folder, base = posixpath.split(p)
            if base.lower() in ("readme.md", "index.md"):
                landing.setdefault(folder, []).append(p)
            by_title.setdefault(d.title.lower(), []).append(p)
        back = {p: set() for p in v.docs}
        for p, d in v.docs.items():
            targets = set()
            for t in d.links:
                targets.add(t)
                targets.update(landing.get(t.rstrip("/"), ()))  # a link to a folder reaches its README
            for w in d.wiki:
                targets.update(by_title.get(w.lower(), ()))
            for t in targets:
                if t != p and t in back:
                    back[t].add(p)
        wanted = [p for p in v.docs if self.in_nav(p)]
        texts = self._read_many(v, wanted)
        last = self.updated_many(v, wanted)
        pages = {}
        for p in wanted:
            pages[p] = {"text": texts[p].decode("utf-8", "replace"), "updated": last.get(p),
                        "backlinks": sorted(back[p], key=lambda x: v.docs[x].title.lower())}
        return {"nav": self.nav(v), "pages": pages, "files": sorted(v.files)}

    def _read_many(self, v: View, paths: list) -> dict:
        """{path: bytes}: drafts from the working copy, the rest from the base in one git call."""
        kind, src = v.source
        out, base = {}, paths
        if kind == "work":
            mine = [p for p in paths if p in v.drafts or v.base is None]
            read = self._read_drafts(src, mine)
            out = {p: read.get(p, b"") for p in mine}
            base = [p for p in paths if p not in out]
        if base and v.base:
            g = self.local_git if self.cfg.mode == "local" else self.git
            loc = {"git_dir": src} if kind == "mirror" else ({"cwd": src.root} if self.cfg.mode == "local" else {"git_dir": self.mirror.dir})
            blobs = self._cat_blobs(g, [f"{v.base}:{p}" for p in base], loc.get("git_dir"), loc.get("cwd"))
            out.update(zip(base, blobs))
        return out

    # ---- history (Q13) -------------------------------------------------------------------------

    def repo_loc(self, v: View) -> tuple:
        """(git, location kwargs, refs a commit must be reachable from). Viewers: main on the mirror;
        who has another branch open: that one and main.
        Editors: their own branch, what others added to that one on the host, and upstream main, in
        their working copy (never other people's draft branches, though their objects may share the
        mirror's store)."""
        kind, src = v.source
        g = self.local_git if self.cfg.mode == "local" else self.git
        if kind == "mirror":
            return g, {"git_dir": src}, list(dict.fromkeys(x for x in (v.base, self.mirror.head()) if x))  # (main too, for another branch)
        loc = {"cwd": src.root}
        refs = []
        if g.run(["rev-parse", "--verify", "-q", "HEAD^{commit}"], check=False, **loc).returncode == 0:
            refs.append("HEAD")
        branch = g.run(["symbolic-ref", "-q", "--short", "HEAD"], check=False, **loc).stdout.decode("utf-8", "replace").strip()
        shared = f"refs/remotes/origin/{branch}"
        if branch and shared != v.base and g.run(["rev-parse", "--verify", "-q", shared + "^{commit}"], check=False, **loc).returncode == 0:
            refs.append(shared)
        if v.base:
            refs.append(v.base)
        return g, loc, refs

    def history(self, v: View, path: str) -> list:
        """The commits that changed a page, newest first, following renames: an editor's own, and
        those on main, which their branch may not have yet although the page is shown as it is there."""
        check_path(path)
        if not self.public(path):
            raise FileError("not found", 404)
        g, loc, refs = self.repo_loc(v)
        if not refs:
            return []
        out = g.run(["log", "--follow", "-n", "200", "--format=%x1e%H%x1f%an%x1f%at%x1f%s%x1f%(trailers:key=Co-authored-by,separator=%x0a)", "--name-only", "-z", *refs, "--", path],
                    check=False, **loc).stdout.decode("utf-8", "replace")
        items = []
        for rec in out.split("\x1e")[1:]:
            head, _, rest = rec.partition("\0")
            fields = head.split("\x1f")
            if len(fields) != 5:
                continue
            names = [n for n in rest.strip("\n\0").split("\0") if n]
            items.append({"commit": fields[0], "name": fields[1], "at": int(fields[2]), "message": fields[3][:300], "helped": gitdiff.helped(fields[4]),
                          "path": names[0].strip() if names else path})
        return items

    def version(self, v: View, path: str, commit: str) -> bytes:
        """A page's text at a commit reachable from what this user may read."""
        check_path(path)
        if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit) or not self.public(path):
            raise FileError("not found", 404)
        g, loc, refs = self.repo_loc(v)
        if not any(g.run(["merge-base", "--is-ancestor", commit, r], check=False, **loc).returncode == 0 for r in refs):
            raise FileError("not found", 404)
        p = g.run(["cat-file", "blob", f"{commit}:{path}"], check=False, **loc)
        if p.returncode != 0:
            raise FileError("not found", 404)
        return p.stdout

    def search(self, v: View, q: str) -> list:
        terms = [t for t in re.split(r"\s+", (q or "").lower().strip()) if t][:10]
        if not terms:
            return []
        results = []
        for p, d in v.docs.items():
            if not self.in_nav(p) and not p.startswith(self.templates + "/"):
                continue
            title, body = d.title.lower(), d.text.lower()
            heads = " ".join(h for _, h in d.headings).lower()
            tags = " ".join(d.tags).lower()
            if not all(t in title or t in body or t in tags for t in terms):
                continue
            score = sum(8 * title.count(t) + 3 * heads.count(t) + 4 * tags.count(t) + min(body.count(t), 20) for t in terms)
            results.append((score, p, d))
        results.sort(key=lambda r: (-r[0], r[2].title.lower()))
        return [{"path": p, "url": doc_url(p), "title": d.title, "draft": p in v.drafts, "snippet": self._snippet(d.text, terms)}
                for _, p, d in results[:MAX_RESULTS]]

    @staticmethod
    def _snippet(text: str, terms) -> str:
        low = text.lower()
        at = min((low.find(t) for t in terms if low.find(t) >= 0), default=0)
        start = max(0, at - 70)
        s = text[start:start + 220].replace("\n", " ")
        return ("…" if start else "") + s.strip() + ("…" if start + 220 < len(text) else "")

    def raw(self, v: View, path: str) -> tuple[bytes, str, bool]:
        """(bytes, content type, inline). Only the safe picture types are shown inline (S1)."""
        check_path(path)
        if not self.public(path) or (path not in v.files and path not in v.docs):
            raise FileError("not found", 404)
        data = self._read(v, path)
        want = IMAGE_TYPES.get(ext_of(path))
        if want and image_type(data) == want:
            return data, want, True
        return data, "application/octet-stream", False
