"""What differs between two commits, and the pages' titles: for the publish window (gitcore.py) and for
the drafts in review (branches.py). `run(args, **kw)` runs git in the repository it is about."""

import posixpath
import re

from . import comments, mdindex

WORDS = {"A": "added", "D": "deleted", "R": "moved", "C": "copied"}


def _split(data: bytes) -> list[str]:
    return [x for x in data.decode("utf-8", "replace").split("\0") if x]


def name_status(run, args: list) -> list[tuple[str, list[str]]]:
    """[(letter, [path] or [from, to])] of git diff --name-status -z (and of log and status alike)."""
    items, out, i = _split(run(args).stdout), [], 0
    while i < len(items):
        code = items[i]
        n = 2 if code[0] in "RC" else 1
        out.append((code[0], items[i + 1:i + 1 + n]))
        i += 1 + n
    return out


def between(run, base: str, head: str) -> list[tuple[str, list[str]]]:
    return name_status(run, ["diff", "--name-status", "-z", "-M", "--no-rename-empty", base, head])


def files(run, changes: list, base: str | None, head: str) -> list[dict]:
    """The same for a page to show: [{status, path, from, title}]."""
    names = titles(run, [(base if c == "D" and base else head, p[-1]) for c, p in changes])
    return [{"status": WORDS.get(c, "edited"), "path": p[-1], "from": p[0] if len(p) > 1 else None, "title": t}
            for (c, p), t in zip(changes, names, strict=True)]


def count_open(run, commit: str, found: list) -> None:
    """Puts `open` in each of files() that has open comments: how many."""
    pages = {f["path"]: f for f in found if f["status"] != "deleted" and f["path"].lower().endswith(".md") and "\n" not in f["path"]}
    some = {n.split(":", 1)[-1] for n in _split(run(["grep", "-l", "-z", "--full-name", "-e", "^<!-- comments", commit], check=False).stdout)} & set(pages) if pages else set()
    for path, text in zip(sorted(some), blobs(run, [f"{commit}:{p}" for p in sorted(some)]), strict=True):
        if n := comments.open_ones(text.decode("utf-8", "replace")):
            pages[path]["open"] = n


_HELPED = re.compile(r"(?im)^co-authored-by:[ \t]*([^<\n]*[^<\s])[ \t]*<")


def helped(text: str) -> list[str]:
    """The names of those who wrote a commit on main together with its author."""
    return list(dict.fromkeys(name[:200] for name in _HELPED.findall(text)))[:20]


def titles(run, pages: list) -> list[str]:
    """The title of each (commit, path)."""
    out = []
    for i in range(0, len(pages), 200):  # so many in memory at a time
        some = pages[i:i + 200]
        read = [(c, p) for c, p in some if p.lower().endswith(".md") and "\n" not in p]
        texts = dict(zip(read, blobs(run, [f"{c}:{p}" for c, p in read]), strict=True))
        for c, p in some:
            text = texts.get((c, p), b"")[:200_000].decode("utf-8", "replace")
            out.append(mdindex.parse(p, text).title if text else mdindex.title_from_name(p) if p.lower().endswith(".md") else posixpath.basename(p))
    return out


RAW = re.compile(r":\d+ \d+ ([0-9a-f]{40,64}) ([0-9a-f]{40,64}) [A-Z]")  # a file's blobs before and after, in git's --raw


def _talk(run, pairs: list) -> list[bool]:
    """Of each (blob before, blob after), whether only the comments on the page are others."""
    texts = blobs(run, [b for x in pairs for b in x])
    return [b"<!-- comments" in was + now and len({comments.without(b.decode("utf-8", "replace")).rstrip() for b in (was, now)}) == 1
            for was, now in zip(texts[::2], texts[1::2], strict=True)]


def talk(run, base: str, head: str, paths=()) -> list[str]:
    """Of what changed between two commits (of `paths`), the pages where that is only what was said in the comments."""
    found = _split(run(["diff", "--raw", "--no-abbrev", "--no-renames", "-z", base, head, *(["--", *paths] if paths else [])]).stdout)
    pages = [(m.groups(), p) for m, p in zip(map(RAW.match, found[::2]), found[1::2], strict=True) if m and p.lower().endswith(".md")]
    return [p for (_, p), yes in zip(pages, _talk(run, [x for x, _ in pages]), strict=True) if yes]


def wrote(run, args: list, not_by: set) -> list[tuple[str, str]]:
    """Who wrote the commits of git log `args`: [(name, address)], the first one first, without those at the
    addresses `not_by`, and without who only commented on pages (or approved of them)."""
    out, last = {}, {}
    for c in run(["log", "--no-merges", "--reverse", "-n", "2000", "--format=%x01%aN%x00%aE%x00", "--raw", "--no-abbrev", "--no-renames", "-z", *args]).stdout.decode("utf-8", "replace").split("\x01")[1:]:
        name, at, *rest = c.split("\0")
        name, at = (" ".join("".join(x for x in s if x.isprintable() and x not in "<>").split())[:200] for s in (name, at))
        key = at.lower()
        if not name or not key or key in not_by:
            continue
        last.setdefault(key, len(last))
        pairs = [m.groups() for m in map(RAW.search, rest) if m]
        if key not in out and pairs and not all(_talk(run, pairs)):
            out[key] = (name, at)
    return [out[k] for k in sorted(out, key=last.get)]


def blobs(run, names: list) -> list[bytes]:
    """The contents of these blobs, in one git call; b"" for what is none."""
    if not names:
        return []
    out = run(["cat-file", "--batch"], stdin="".join(n + "\n" for n in names).encode("utf-8", "surrogateescape")).stdout
    found, i = [], 0
    for _ in names:
        nl = out.index(b"\n", i)
        head = out[i:nl].rsplit(b" ", 2)
        if len(head) == 3 and head[1] == b"blob" and head[2].isdigit():
            size = int(head[2])
            found.append(out[nl + 1:nl + 1 + size])
            i = nl + 2 + size
        else:  # "<name> missing"
            found.append(b"")
            i = nl + 1
    return found
