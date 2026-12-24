"""Keeping relative links working when documents or folders move (repo format: "Renaming or moving
a document rewrites links pointing to it, in the same commit").

After a move from `src` to `dst` (a file or a folder) in a working copy:
- every Markdown file whose links point at something that moved gets those links rewritten;
- every Markdown file that itself moved gets its own relative links (to other pages, pictures)
  rewritten for its new folder.

Only the link destination changes; the text, the #fragment and the rest of the line stay as they
were. Code blocks and code spans are left alone. External links, in-page anchors and [[wiki links]]
(the editor renames those by title) are not touched. Moves into or out of the trash are not
relinks: a deleted page's links just stop resolving, as they would in git.
"""

import posixpath
import re
from urllib.parse import quote, unquote

from .mdindex import RE_FENCE, RE_SCHEME

# An inline link or picture destination: ](dest) or ](dest "title"); dest may be <in brackets>.
RE_DEST = re.compile(r"(\]\(\s*)(<[^>\n]*>|[^)\s]+)")
RE_DEST_PLAIN = re.compile(r"(\]\(\s*)([^)\s]+)")
RE_REF = re.compile(r"^( {0,3}\[[^\]]+\]:\s*)(<[^>\n]*>|\S+)")


def moved(path: str, src: str, dst: str) -> str:
    if path == src:
        return dst
    if path.startswith(src + "/"):
        return dst + path[len(src):]
    return path


def link_path(path: str) -> str:
    return quote(path, safe="/-_.~!$&'*+,;=:@")


def relative(from_dir: str, to: str) -> str:
    rel = posixpath.relpath(to, from_dir or ".")
    return link_path(rel)


def _target(doc_path: str, dest: str):
    """(repo path, suffix) for a relative destination, else None."""
    raw = dest[1:-1] if dest.startswith("<") else dest
    if not raw or raw.startswith("#") or RE_SCHEME.match(raw):
        return None
    cut = min([i for i in (raw.find("#"), raw.find("?")) if i >= 0], default=len(raw))
    path, suffix = raw[:cut], raw[cut:]
    if not path:
        return None
    path = unquote(path)
    base = "" if path.startswith("/") else posixpath.dirname(doc_path)
    joined = posixpath.normpath(posixpath.join(base, path.lstrip("/")))
    if joined.startswith("../") or joined in ("..", "."):
        return None
    return joined, suffix, path.endswith("/"), raw.startswith("/") or path.startswith("/")


def _code_spans(line: str) -> list[tuple[int, int]]:
    """The code spans of a line as (start, end): backticks up to the next ones, when those are as
    many or more. (A regular expression tries every number of them: too slow for a long row.)"""
    runs = [(m.start(), m.end()) for m in re.finditer("`+", line)]
    out, k, i = [], 0, 0
    while k < len(runs):
        i = max(i, runs[k][0])
        n = runs[k][1] - i
        if k + 1 < len(runs) and n and runs[k + 1][1] - runs[k + 1][0] >= n:
            end = runs[k + 1][0] + n
            k += 1
        elif n > 1:  # nothing to close it: pairs with nothing in them
            end = i + n // 2 * 2
        else:
            k += 1
            continue
        out.append((i, end))
        i = end
    return out


def _fix_links(text: str, fix) -> str:
    """The text with every link destination replaced by `fix(destination)`."""
    last = text.rfind(">")  # a <destination> after it has no end: not looked for again from each "<"
    out, at = [], 0
    while m := (RE_DEST if at <= last else RE_DEST_PLAIN).search(text, at):
        out += (text[at:m.start()], m.group(1), fix(m.group(2)))
        at = m.end()
    return "".join(out) + text[at:]


def rewrite(text: str, old_doc: str, new_doc: str, src: str, dst: str) -> str:
    """The text of a document that was at `old_doc` and is now at `new_doc`, its links fixed."""
    new_dir = posixpath.dirname(new_doc)

    def fix(dest: str) -> str:
        t = _target(old_doc, dest)
        if t is None:
            return dest
        path, suffix, slash, absolute = t
        target = moved(path, src, dst)
        if target == path and old_doc == new_doc:
            return dest
        new = ("/" + link_path(target) if absolute else relative(new_dir, target)) + ("/" if slash and not target.endswith("/") else "") + suffix
        if dest.startswith("<"):
            return "<" + unquote(new) + ">"
        return new

    out, fence = [], None
    for line in text.split("\n"):
        m = RE_FENCE.match(line)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not m.group(2).strip():
                fence = None
            out.append(line)
            continue
        if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
            fence = m.group(1)
            out.append(line)
            continue
        ref = RE_REF.match(line)
        if ref:
            line = ref.group(1) + fix(ref.group(2)) + line[ref.end():]
            out.append(line)
            continue
        # Leave code spans as they are: rewrite only the parts between them.
        parts, last = [], 0
        for start, end in _code_spans(line):
            parts.append(_fix_links(line[last:start], fix))
            parts.append(line[start:end])
            last = end
        parts.append(_fix_links(line[last:], fix))
        out.append("".join(parts))
    return "\n".join(out)


def relink(tree, src: str, dst: str, find=None) -> list[str]:
    """Rewrite links in the working copy after `src` moved to `dst`. Returns the files changed.

    `find(names, dst)`, when given, returns (files that mention one of the names, files at or under
    dst) in one or two git calls, or None; without it every page is opened. Either way every page
    is covered, however many (skipping some would leave links broken without a word)."""
    from .files import TRASH, FileError

    if src.startswith(TRASH) or dst.startswith(TRASH) or src == dst:
        return []
    names = {posixpath.basename(src), link_path(posixpath.basename(src))}
    needles = [n.encode("utf-8") for n in names]
    found = find(sorted(names), dst) if find else None
    if found is None:
        paths = [e["p"] for e in tree.tree() if not e["d"]]
    else:  # a busy server would otherwise make thousands of file calls (each waiting its turn)
        mention, under = found
        paths = sorted(set(mention) | {p for p in under if p == dst or p.startswith(dst + "/")})
    changed = []
    for new_doc in paths:
        if not new_doc.lower().endswith(".md") or new_doc.startswith(TRASH):
            continue
        old_doc = moved_back(new_doc, src, dst)
        try:
            data, _, _ = tree.read(new_doc)
        except FileError:
            continue
        if old_doc == new_doc and not any(n in data for n in needles):
            continue  # can't point at what moved
        text = data.decode("utf-8", "replace")
        fixed = rewrite(text, old_doc, new_doc, src, dst)
        if fixed != text:
            try:
                tree.write(new_doc, fixed.encode("utf-8"))
            except FileError:
                continue
            changed.append(new_doc)
    return changed


def moved_back(path: str, src: str, dst: str) -> str:
    """Where a file now at `path` was before the move."""
    if path == dst:
        return src
    if path.startswith(dst + "/"):
        return src + path[len(dst):]
    return path
