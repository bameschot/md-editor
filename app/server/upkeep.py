"""What keeps the documentation right: pages due for a review, links and pictures that lead nowhere,
what changed on main lately, and where a page that is no longer at its old address went.

It all comes from the repository (the pages' front matter and git's history), nothing is stored.
Like the site's other data it is made for what one reader may see (site.View): main for viewers, an
editor's own working copy over it for editors. The history looked at is main's, and for an editor
their own branch's, never another person's draft.
"""

import re
import threading
from collections import Counter, OrderedDict

from . import gitdiff, mdindex
from .files import FileError, check_path

ENTRIES = 50  # changes in one answer
SCAN = 300  # commits looked at for them
MAX_PAGES = 200  # listed for one change
MAX_SAID = 100  # in a change of more pages than this nobody looks which had only comments
MAX_LISTED = 1000  # pages in one list of the health page
MAX_TARGETS = 50  # broken links of one page
HOPS = 20  # moves followed from an old address
CACHE = 8  # commits whose answers are kept
MOVED_CACHE = 5000
LANDINGS = ("README.md", "readme.md", "index.md")
COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def folder_of(path: str) -> str:
    return path.rpartition("/")[0]


def is_landing(path: str) -> bool:
    return path.rpartition("/")[2].lower() in ("readme.md", "index.md")


class Upkeep:
    def __init__(self, site):
        self.site = site
        self._health: OrderedDict = OrderedDict()  # main's commit -> health()
        self._changes: OrderedDict = OrderedDict()  # (folder, commit) -> _read_changes()
        self._moved: OrderedDict = OrderedDict()  # (main's commit, address) -> moved()
        self._lock = threading.Lock()

    def _cached(self, cache: OrderedDict, key, make, size: int = CACHE):
        with self._lock:
            if key in cache:
                cache.move_to_end(key)
                return cache[key]
        made = make()
        with self._lock:
            cache[key] = made
            while len(cache) > size:
                cache.popitem(last=False)
        return made

    # ---- health ----------------------------------------------------------------------------------

    def health(self, v) -> dict:
        """The pages that ask for attention. Dates are given, not judged: what is overdue depends on
        the reader's day, and the answer for a commit is kept."""
        return self._cached(self._health, v.base, lambda: self._look(v)) if v.plain and v.base else self._look(v)

    def _look(self, v) -> dict:
        site, docs = self.site, v.docs
        titles = {}
        for p, d in docs.items():
            titles.setdefault(d.title.lower(), []).append(p)
        there = set(docs) | set(v.files) | {""}
        landing = {}
        for p in list(there):
            folder = folder_of(p)
            while folder and folder not in there:
                there.add(folder)
                folder = folder_of(folder)
        for p in docs:
            if is_landing(p):
                landing.setdefault(folder_of(p), []).append(p)
        linked, links, pictures, dates, due = set(), [], [], [], []

        def about(p, d, **more):
            return {"path": p, "title": d.title, "url": site.url(p), "draft": p in v.drafts, "owners": d.owners, **more}

        for p, d in docs.items():
            nav = site.in_nav(p)
            if not nav and p != "SUMMARY.md":  # templates have example links; what is in assets isn't a page
                continue
            to = set(d.links)
            for t in d.links:
                to.update(landing.get(t, ()))  # a link to a folder reaches its README
            missing = [t for t in d.links if t not in there] + d.outside
            for t in d.wiki + d.embeds:
                found = titles.get(t.lower())
                to.update(found or ())
                if not found:
                    missing.append(f"[[{t}]]")
            linked |= to - {p}
            if missing:
                links.append(about(p, d, missing=missing[:MAX_TARGETS]))
            gone = [t for t in d.pictures if t not in v.files]
            if gone:
                pictures.append(about(p, d, missing=gone[:MAX_TARGETS]))
            if d.review:
                due.append(about(p, d, review=d.review, reviewed=d.reviewed))
            if d.odd_dates:
                dates.append(about(p, d, missing=d.odd_dates))
        alone = [about(p, d) for p, d in docs.items() if site.in_nav(p) and not is_landing(p) and p not in linked]
        out = {"base": v.base, "pages": sum(site.in_nav(p) for p in docs)}
        for name, found in (("links", links), ("pictures", pictures), ("dates", dates), ("alone", alone)):
            out[name] = sorted(found, key=lambda x: x["title"].lower())[:MAX_LISTED]
        out["review"] = sorted(due, key=lambda x: (x["review"], x["title"].lower()))[:MAX_LISTED]
        return out

    # ---- what changed on main ------------------------------------------------------------------------

    def _history(self, v) -> tuple:
        """(git, where, refs) to look through: main's history, and an editor's own branch when it differs."""
        if v.plain and v.base and self.site.cfg.mode != "local":
            return self.site.git, {"git_dir": self.site.mirror.dir}, [v.base]
        return self.site.repo_loc(v)

    def changes(self, v, before: str | None = None, editor: bool = True) -> dict:
        """What was published on main, newest first: each with who, when, what for, and the pages.
        `before`: older ones, from this commit on (the last answer's `next`). Pages on which only the
        comments changed are for editors: who reads the site doesn't see comments."""
        if not v.base:
            return {"changes": [], "next": None}
        local = self.site.cfg.mode == "local"
        g = self.site.local_git if local else self.site.git
        loc = {"cwd": v.source[1].root} if local else {"git_dir": self.site.mirror.dir}
        start = v.base
        if before:
            if not COMMIT.fullmatch(before) or g.run(["merge-base", "--is-ancestor", before, v.base], check=False, **loc).returncode != 0:
                raise FileError("not found", 404)
            start = before
        found, after = self._cached(self._changes, (loc.get("cwd"), start), lambda: self._read_changes(g, loc, start))
        out = []
        for c in found:
            pages = []
            for p in c["pages"]:
                if p["change"] == "comments" and not editor:
                    continue
                d = v.docs.get(p["path"])
                pages.append({**p, "title": d.title if d else mdindex.title_from_name(p["path"]), "url": self.site.url(p["path"]) if d else None})
            if pages:
                out.append({**c, "pages": pages})
        return {"changes": out, "next": after}

    def _read_changes(self, g, loc, start: str) -> tuple:
        # Along main only: a merged pull request is one change, with everything it brought.
        text = g.run(["log", "--first-parent", "-m", "-M", "-n", str(SCAN), "-z", "--raw", "--no-abbrev",
                      "--format=%x1e%H%x00%P%x00%an%x00%ct%x00%s%x00%b%x00", start], **loc).stdout.decode("utf-8", "replace")
        read, now = [], {}  # now: what a path of back then is called today
        for rec in re.split(r"(?:^|\0)\x1e", text)[1:]:  # no message can hold a \0
            f = rec.split("\0")
            if len(f) < 6 or not COMMIT.fullmatch(f[0]):
                continue
            commit, parents, name, at, subject, body = f[:6]
            after = parents.split()[0] if parents else None
            read.append((None, after))
            names, i, pages, listed = [n.lstrip("\n") for n in f[6:]], 0, [], set()
            while i < len(names):
                raw = names[i].rpartition(" ")  # ":100644 100644 <blob> <blob> M"
                code = raw[2][:1] if names[i][:1] == ":" else ""
                if code not in ("A", "M", "D", "T", "R", "C") or i + 1 >= len(names):
                    i += 1
                    continue
                two = code in ("R", "C")
                path, old = (names[i + 2] if two and i + 2 < len(names) else names[i + 1]), names[i + 1]
                i += 3 if two else 2
                today = now.get(path, path)
                if code == "R":
                    now[old] = today
                if not self._is_page(path) or today in listed:
                    continue
                listed.add(today)
                page = {"path": today, "change": {"A": "new", "C": "new", "D": "deleted", "R": "moved"}.get(code, "changed")}
                if code == "R" and self._is_page(old):
                    page["from"] = old
                if code == "M":
                    page["blobs"] = tuple(raw[0].split(" ")[2:4])
                pages.append(page)
            if not pages:
                continue
            if len(parents.split()) > 1 and body.strip():  # "Merge pull request #12 …": its title comes after
                subject = body.strip().splitlines()[0]
            read[-1] = ({"commit": commit, "name": name, "at": int(at), "message": subject[:300], "helped": gitdiff.helped(body), "pages": pages[:MAX_PAGES], "more": max(0, len(pages) - MAX_PAGES)}, after)
        out, after = [], None
        for c, parent in read:
            after = parent
            if not c:
                continue
            out.append(c)
            if len(out) == ENTRIES:
                break
        pages = [p for c in out for p in c["pages"] if len(c["pages"]) <= MAX_SAID]
        said = self.site.only_comments(g, loc, [p["blobs"] for p in pages if "blobs" in p])
        for c in out:
            for p in c["pages"]:
                if p.pop("blobs", None) in said:
                    p["change"] = "comments"
        return out, after

    def _is_page(self, path: str) -> bool:
        return path.lower().endswith(".md") and self.site.public(path) and self.site.in_nav(path)

    # ---- old addresses ---------------------------------------------------------------------------

    def moved(self, v, address: str) -> dict:
        """Where the page or folder went that was at /docs/<address>: {path, url} of what it is now
        (a folder ends in "/"), else `gone` (who deleted it, and when) if there ever was one."""
        address = (address or "").lstrip("/")
        check_path(address.rstrip("/") or "x")
        if not self.site.public(address.rstrip("/") or "x"):
            raise FileError("not found", 404)
        if v.plain and v.base:
            return self._cached(self._moved, (v.base, address), lambda: self._find(v, address), MOVED_CACHE)
        return self._find(v, address)

    def _find(self, v, address: str) -> dict:
        g, loc, refs = self._history(v)
        nothing = {"path": None, "url": None, "gone": None}
        if not refs or not address.strip("/"):
            return nothing
        folder = address.rstrip("/")
        gone = None
        if not address.endswith("/"):
            page = address if address.lower().endswith(".md") else address + ".md"
            path, gone = self._follow(v, g, loc, refs, page)
            if path:
                return {"path": path, "url": self.site.url(path), "gone": None}
        for name in LANDINGS:
            path, last = self._follow(v, g, loc, refs, f"{folder}/{name}")
            if path:
                return {"path": path, "url": self.site.url(path), "gone": None}
            gone = gone or last
        to = self._follow_folder(v, g, loc, refs, folder)
        if to:
            return {"path": to + "/", "url": self.site.folder_url(to), "gone": None}
        return {**nothing, "gone": gone}

    @staticmethod
    def _deleted(g, loc, refs, path) -> list | None:
        """[commit, who, when] of the last commit that took a path away."""
        p = g.run(["log", "-1", "--no-renames", "--diff-filter=D", "--format=%H%x00%an%x00%at", *refs, "--", path], check=False, **loc)
        f = p.stdout.decode("utf-8", "replace").strip().split("\0")
        return f if p.returncode == 0 and len(f) == 3 else None

    @staticmethod
    def _renames(g, loc, commit) -> list:
        p = g.run(["diff-tree", "-r", "-M", "--no-commit-id", "--name-status", "--diff-filter=R", "-z", commit + "^", commit], check=False, **loc)
        f = p.stdout.decode("utf-8", "replace").split("\0") if p.returncode == 0 else []
        return [(f[i + 1], f[i + 2]) for i in range(0, len(f) - 2, 3)]

    def _follow(self, v, g, loc, refs, path) -> tuple:
        """(the page's path today, or None; who deleted it, if that is what happened)."""
        for _ in range(HOPS):
            if path in v.docs and self.site.public(path):
                return path, None
            last = self._deleted(g, loc, refs, path)
            if not last:
                return None, None
            to = dict(self._renames(g, loc, last[0])).get(path)
            if not to:
                return None, {"name": last[1], "at": int(last[2])}
            path = to
        return None, None

    def _follow_folder(self, v, g, loc, refs, folder) -> str | None:
        """Where a folder without a page of its own went: where most of what was in it went."""
        folders = {folder_of(p) for p in v.docs if self.site.in_nav(p)}
        for _ in range(HOPS):
            if any(f == folder or f.startswith(folder + "/") for f in folders):
                return folder if self.site.public(folder) else None
            last = self._deleted(g, loc, refs, folder)
            if not last:
                return None
            to = Counter()
            for old, new in self._renames(g, loc, last[0]):
                rest = old[len(folder):]
                if old.startswith(folder + "/") and new.endswith(rest):
                    to[new[:-len(rest)]] += 1
            if not to or not to.most_common(1)[0][0]:
                return None
            folder = to.most_common(1)[0][0]
        return None
