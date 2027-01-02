"""What differs between two commits, and the pages' titles: for the publish window (gitcore.py) and for
the drafts in review (branches.py). `run(args, **kw)` runs git in the repository it is about."""

import posixpath
import re

from . import mdindex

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
