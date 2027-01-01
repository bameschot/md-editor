"""What the site needs to know about a Markdown document, without rendering it: title, headings,
front matter (title, order, tags, description, owner and review date), outgoing links, pictures,
tags and plain text for search.

The browser renders pages with the editor's own parser; this is only for nav, search, backlinks
and tags, so it follows the same rules where they matter (fences, front matter, tags) and is
forgiving elsewhere.
"""

import calendar
import datetime
import math
import posixpath
import re
from bisect import bisect_left
from dataclasses import dataclass, field
from urllib.parse import unquote

from . import comments

MAX_TEXT = 200_000

RE_FENCE = comments.RE_FENCE
RE_ATX = re.compile(r"^ {0,3}(#{1,6})(?=[ \t]|$)(.*)$")
RE_LINK = re.compile(r"(?<!!)\[((?:[^\[\]]|\[[^\]]*\])*)\]\(\s*(<[^>]*>|[^)\s]+)(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
RE_REFDEF = re.compile(r"^ {0,3}\[(?!\^)[^\]]+\]:\s*<?([^\s>]+)>?")  # not a [^footnote]: that is text
RE_TAG = re.compile(r"(?<![\w&/#\]])#([\w/-]*[^\W\d_][\w/-]*)")
RE_SCHEME = re.compile(r"^[a-zA-Z][\w+.-]*:|^//")
RE_SPACES = re.compile(r"\s*")
RE_ITEM = re.compile(r"^\s*(?:[-*+]|\d{1,9}[.)]|:)\s|^ {0,3}\[\^")  # what indented lines after it belong to: a list item, a definition, a footnote
RE_EMBED = re.compile(r"^!\[\[([^\[\]|#\n]+)(?:[#|][^\[\]\n]*)?\]\]\s*$")
RE_DATE = re.compile(r"^(\d{4})-(\d{1,2})(?:-(\d{1,2}))?(?:\s+#.*)?$")
MAX_PICTURES = 1000  # of a page whose files are looked for, and how long a destination may be
MAX_DEST = 1000

# A page is whatever someone typed or pasted, up to 5 MB, on one line if they like. A regular
# expression that looks for an end which isn't there does so again from every possible beginning:
# seconds for some kilobytes of brackets, with everyone waiting (it holds Python's one lock). So
# whatever has a beginning and an end is found by the functions below, in time that grows with the
# line and no faster.
FEW = 16  # beginnings in a line up to which RE_LINK is used after all: quicker, and it can't get far


def links(line: str) -> list[tuple[int, int, str, str]]:
    """The [text](destination "title") links of a line as (start, end, text, destination): what
    RE_LINK finds, pictures not included."""
    if "](" not in line:
        return []
    if line.count("[") <= FEW:
        return [(m.start(), m.end(), m.group(1), m.group(2)) for m in RE_LINK.finditer(line)]
    at = [m.start() for m in re.finditer(r"[\[\]]", line)]
    # From each bracket on: the "]" that ends a text it is in. A "[" there is skipped with its own "]"
    # (one level, as in RE_LINK), so its answer is that of the bracket after that.
    ends, close = [None] * (len(at) + 1), None
    for k in range(len(at) - 1, -1, -1):
        if line[at[k]] == "]":
            ends[k] = at[k]
            close = k
        elif close is not None:
            ends[k] = ends[close + 1]
    gt = [m.start() for m in re.finditer(">", line)]
    stops = [m.start() for m in re.finditer(r"[)\s]", line)]
    tails, closings = {}, {}

    def following(where: list, p: int) -> int | None:
        i = bisect_left(where, p)
        return where[i] if i < len(where) else None

    def closing(p: int) -> int | None:
        """The end of the link when its destination ends at `p`: a title perhaps, and the ")"."""
        if p not in closings:
            closings[p] = None
            q = RE_SPACES.match(line, p).end()
            if q > p and line[q:q + 1] in ('"', "'"):
                e = line.find(line[q], q + 1)
                r = RE_SPACES.match(line, e + 1).end() if e >= 0 else -1
                if e >= 0 and line[r:r + 1] == ")":
                    closings[p] = r + 1
            if closings[p] is None and line[q:q + 1] == ")":
                closings[p] = q + 1
        return closings[p]

    def tail(e: int) -> tuple[int, str] | None:
        """(end, destination) of the link whose text ends with the "]" at `e`."""
        if line[e + 1:e + 2] != "(":
            return None
        p = RE_SPACES.match(line, e + 2).end()
        if line[p:p + 1] == "<":
            g = following(gt, p + 1)
            if g is not None and closing(g + 1):
                return closing(g + 1), line[p:g + 1]
        q = following(stops, p)
        return (closing(q), line[p:q]) if q is not None and q > p and closing(q) else None

    out, done = [], 0
    for k, i in enumerate(at):
        e = ends[k + 1]
        if i < done or line[i] == "]" or e is None or (i and line[i - 1] == "!"):
            continue
        if e not in tails:
            tails[e] = tail(e)
        if tails[e]:
            done, dest = tails[e]
            out.append((i, done, line[i + 1:e], dest))
    return out


def wiki_links(line: str) -> list[tuple[int, int, str]]:
    """The [[title#part|label]] links of a line as (start, end, title)."""
    out, i = [], line.find("[[")
    while i >= 0:
        if i and line[i - 1] == "!":
            i = line.find("[[", i + 1)
            continue
        e = line.find("]", i + 2)
        if e < 0:
            break
        if line[e + 1:e + 2] == "]":
            out.append((i, e + 2, re.split(r"[|#]", line[i + 2:e], maxsplit=1)[0]))
            e += 1
        i = line.find("[[", e + 1)  # whatever begins before this "]" ends with it too
    return out


def pictures(line: str) -> list[tuple[int, int, str]]:
    """The ![alt](…) pictures of a line as (start, end, alt)."""
    out, i = [], line.find("![")
    while i >= 0:
        e = line.find("]", i + 2)
        if e < 0:
            break
        if line[e + 1:e + 2] == "(":
            z = line.find(")", e + 2)
            if z < 0:
                break
            out.append((i, z + 1, line[i + 2:e]))
            e = z
        i = line.find("![", e + 1)
    return out


def picture_files(line: str) -> list[str]:
    """The destinations of the ![alt](destination "title") pictures of a line."""
    out = []
    for start, _, alt in pictures(line)[:MAX_PICTURES]:
        rest = line[start + len(alt) + 4:start + len(alt) + 4 + MAX_DEST].lstrip()
        if rest.startswith("<"):
            dest = rest[1:].partition(">")[0]
        else:
            depth = 0  # a file's name may have (brackets) of its own
            for i, c in enumerate(rest):
                depth += (c == "(") - (c == ")")
                if depth < 0:
                    rest = rest[:i]
                    break
            dest = re.split(r"(?<!\s)\s+[\"']", rest, maxsplit=1)[0].strip()
        if dest:
            out.append(dest)
    return out


def code_spans(line: str) -> list[tuple[int, int]]:
    """The `code spans` of a line as (start, end): some backticks, something, as many backticks. With
    no match for all the backticks there are, for as many of them as there is one."""
    runs = [(m.start(), m.end()) for m in re.finditer("`+", line)]
    longest = [0] * (len(runs) + 1)  # the longest run from here on
    for k in range(len(runs) - 1, -1, -1):
        longest[k] = max(longest[k + 1], runs[k][1] - runs[k][0])
    out, k, i = [], 0, 0
    while k < len(runs):
        i = max(i, runs[k][0])
        have = runs[k][1] - i
        n = max(min(have, longest[k + 1]), (have - 1) // 2)  # the second: closed within the run itself
        if n < 1:
            k += 1
            continue
        if 2 * n + 1 <= have:
            end = i + 2 * n + 1
        else:
            k += 1
            while runs[k][1] - runs[k][0] < n:
                k += 1
            end = runs[k][0] + n
        out.append((i, end))
        i = end
        if i >= runs[k][1]:
            k += 1
    return out


def _replace(line: str, found, text) -> str:
    """The line with everything found in it, (start, end, …), replaced by `text(it)`."""
    if not found:
        return line
    out, at = [], 0
    for f in found:
        out += (line[at:f[0]], text(f))
        at = f[1]
    return "".join(out) + line[at:]


def heading(line: str) -> tuple[int, str] | None:
    """(level, text) of a # heading, without the #s that may close it."""
    m = RE_ATX.match(line)
    if not m:
        return None
    text = m.group(2).strip(" \t")
    bare = text.rstrip("#")
    if bare != text and bare and bare[-1] in " \t":
        text = bare.rstrip(" \t")
    return len(m.group(1)), text


@dataclass
class Doc:
    path: str
    title: str
    headings: list = field(default_factory=list)  # (level, text)
    order: float | None = None
    description: str = ""
    tags: list = field(default_factory=list)
    links: list = field(default_factory=list)  # repo paths this document links to (resolved, may not exist)
    wiki: list = field(default_factory=list)  # [[titles]]
    text: str = ""  # plain text for search
    pictures: list = field(default_factory=list)  # repo paths of the pictures it shows (may not exist)
    embeds: list = field(default_factory=list)  # ![[titles]]
    outside: list = field(default_factory=list)  # targets that lead out of the repository, as written
    owners: list = field(default_factory=list)  # who looks after it, as written
    review: str = ""  # when it is to be looked at again, YYYY-MM-DD
    reviewed: str = ""  # when somebody last did
    odd_dates: list = field(default_factory=list)  # `review: soon`: what can't be read as a date


def front_matter(lines: list[str]) -> tuple[dict, int]:
    """(fields, number of lines it takes) for YAML front matter on line 1, as the editor reads it."""
    if not lines or lines[0].strip() != "---":
        return {}, 0
    for i in range(1, min(len(lines), 200)):
        if lines[i].strip() in ("---", "..."):
            body = lines[1:i]
            if body and not re.match(r"^[\w-]+\s*:", body[0].strip()):
                return {}, 0
            return parse_yaml(body), i + 1
    return {}, 0


def _scalar(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    return v


def parse_yaml(lines: list[str]) -> dict:
    """The few top-level keys the site uses: strings, numbers and lists (inline or "- item")."""
    out, key = {}, None
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"^([\w-]+)\s*:\s*(.*)$", line)
        if m and not line[0].isspace():
            key, val = m.group(1).lower(), m.group(2).strip()
            if val.startswith("[") and val.endswith("]"):
                out[key] = [_scalar(x) for x in val[1:-1].split(",") if x.strip()]
            elif val in ("", "|", ">", "|-", ">-"):
                out[key] = [] if val == "" else ""
            else:
                out[key] = _scalar(val)
            continue
        item = re.match(r"^\s+-\s+(.*)$", line)
        if item and key and isinstance(out.get(key), list):
            out[key].append(_scalar(item.group(1)))
        elif key and isinstance(out.get(key), str) and line[0].isspace():
            out[key] = (out[key] + " " + line.strip()).strip()
    return out


def date_of(v) -> str | None:
    """A date in front matter as YYYY-MM-DD: 2027-06-30, or 2027-06 for the end of that month."""
    m = RE_DATE.match(v) if isinstance(v, str) else None
    if not m:
        return None
    y, mo, d = int(m[1]), int(m[2]), m[3]
    try:
        return datetime.date(y, mo, int(d) if d else calendar.monthrange(y, mo)[1]).isoformat()
    except (ValueError, calendar.IllegalMonthError):
        return None


def _names(v) -> list[str]:
    """`owner: Ann`, `owner: Ann, Bo` or a list of them."""
    names = v if isinstance(v, list) else str(v or "").split(",")
    return list(dict.fromkeys(n.strip().lstrip("@")[:80] for n in names if isinstance(n, str) and n.strip().lstrip("@")))[:10]


def title_from_name(path: str) -> str:
    base = posixpath.basename(path)
    if base.lower() in ("readme.md", "index.md"):
        base = posixpath.basename(posixpath.dirname(path)) or "Home"
    stem = re.sub(r"\.md$", "", base, flags=re.I)
    words = re.sub(r"[-_]+", " ", stem).strip()
    return (words[:1].upper() + words[1:]) or "Untitled"


def resolve(doc_path: str, target: str) -> str | None:
    """A link target as a repo path (no fragment), or None for external links and in-page anchors."""
    target = target.strip("<>").strip()
    if not target or target.startswith("#") or RE_SCHEME.match(target):
        return None
    target = unquote(target.split("#", 1)[0].split("?", 1)[0])
    if not target:
        return None
    base = "" if target.startswith("/") else posixpath.dirname(doc_path)
    joined = posixpath.normpath(posixpath.join(base, target.lstrip("/")))
    if joined.startswith("..") or joined == ".":
        return None if joined != "." else ""
    return joined


def plain(line: str) -> str:
    line = _replace(line, pictures(line), lambda f: f[2])
    line = _replace(line, links(line), lambda f: f[2])
    line = _replace(line, wiki_links(line), lambda f: f[2].strip())
    line = re.sub(r"^\s{0,3}(?:#{1,6}\s+|>\s?|[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+)", "", line)
    line = re.sub(r"[*_~`|]+", "", line)
    return line.strip()


def parse(path: str, text: str) -> Doc:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    fm, skip = front_matter(lines)
    lines = comments.blanked(lines)
    headings, targets, wiki, tags, out, shown, embeds = [], [], [], [], [], [], []
    fence = None
    listed = blank = indented = False  # in a list (its items' lines are indented too); after an empty line; in indented code
    for line in lines[skip:]:
        if not fence:
            if not line.strip():
                blank = True
                continue
            indented = line.startswith("    ") and not listed and (blank or indented)
            blank = False
            if indented:  # code
                out.append(line.strip())
                continue
            if RE_ITEM.match(line):
                listed = True
            elif not line[0].isspace():
                listed = False
        m = RE_FENCE.match(line)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not m.group(2).strip():
                fence = None
            else:
                out.append(line.strip())
            continue
        if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
            fence = m.group(1)
            continue
        h = heading(line)
        if h:
            text = plain(h[1])
            headings.append((h[0], text))
            out.append(text)
            continue
        ref = RE_REFDEF.match(line)
        if ref:
            targets.append(ref.group(1))
            continue
        bare = _replace(line, code_spans(line), lambda f: " ")
        found = links(bare)
        targets += [f[3] for f in found]
        wiki += [f[2].strip() for f in wiki_links(bare) if f[2].strip()]
        if len(shown) < MAX_PICTURES:
            shown += picture_files(bare)
        embed = RE_EMBED.match(bare)
        if embed and not re.search(r"\.\w{2,5}$", embed[1].strip()):  # ![[picture.png]] is a picture
            embeds.append(embed[1].strip())
        no_urls = _replace(bare, found, lambda f: f" {f[2]} ")
        tags += [t.rstrip("/-") for t in RE_TAG.findall(no_urls)]
        out.append(plain(line))
    fm_tags = fm.get("tags")
    if isinstance(fm_tags, str):
        fm_tags = [t for t in re.split(r"[,\s]+", fm_tags) if t]
    tags = list(dict.fromkeys(t.lower() for t in [t.strip().lstrip("#") for t in (fm_tags or []) if isinstance(t, str) and t.strip()] + tags if t))
    title = fm.get("title") if isinstance(fm.get("title"), str) and fm.get("title").strip() else None
    if not title:
        title = next((t for lvl, t in headings if lvl == 1 and t), None) or title_from_name(path)
    order = None
    try:
        if "order" in fm and str(fm["order"]).strip():
            order = float(fm["order"])
            if not math.isfinite(order):  # nan/inf: not JSON, and nan breaks sorting
                order = None
    except (TypeError, ValueError):
        order = None
    resolved, files, outside = [], [], []
    for found, into in ((targets, resolved), (shown, files)):
        for t in found:
            r = resolve(path, t)
            if r is not None:
                into.append(r)
            elif not RE_SCHEME.match(t.strip("<>").strip()) and not t.startswith(("#", "<#", "?")):
                outside.append(t[:300])
    dates, odd = {}, []
    for k in ("review", "reviewed"):
        dates[k] = date_of(fm.get(k)) or ""
        if fm.get(k) and not dates[k]:
            odd.append(f"{k}: {fm[k]}"[:100])
    desc = fm.get("description") if isinstance(fm.get("description"), str) else ""
    body = "\n".join(x for x in out if x)
    return Doc(path, title.strip()[:300], headings[:200], order, desc[:500], tags[:50], list(dict.fromkeys(resolved)), list(dict.fromkeys(wiki)), body[:MAX_TEXT],
               pictures=list(dict.fromkeys(files)), embeds=list(dict.fromkeys(embeds)), outside=list(dict.fromkeys(outside)),
               owners=_names(fm.get("owner") or fm.get("owners")), odd_dates=odd, **dates)


SUMMARY_DEPTH = 50  # levels of chapters; deeper ones go into the deepest (what reads the tree recurses)


def parse_summary(text: str) -> list:
    """SUMMARY.md (mdBook style) as a tree: [{title, path, children}] ("# Part" lines start groups)."""
    root: list = []
    stack = [(-1, root)]
    for line in text.replace("\r\n", "\n").split("\n"):
        part = re.match(r"^#{1,6}\s+(.*)$", line)
        if part and part.group(1).strip().lower() != "summary":
            node = {"title": plain(part.group(1)), "path": None, "children": []}
            root.append(node)
            stack = [(-1, root), (-1, node["children"])]
            continue
        m = re.match(r"^(\s*)[-*+]\s+(.*)$", line)
        if not m:
            m2 = re.match(r"^\s*\[([^\]]+)\]\(([^)]*)\)\s*$", line)  # prefix/suffix chapters
            if m2:
                stack[-1][1].append({"title": m2.group(1), "path": resolve("SUMMARY.md", m2.group(2)) if m2.group(2) else None, "children": []})
            continue
        indent = len(m.group(1).replace("\t", "    "))
        first = links(m.group(2).strip())[:1]
        title, dest = (first[0][2], first[0][3]) if first and first[0][0] == 0 else (m.group(2), "")
        node = {"title": plain(title), "path": resolve("SUMMARY.md", dest) if dest.strip() else None, "children": []}
        while len(stack) > 1 and (stack[-1][0] >= indent or len(stack) > SUMMARY_DEPTH):
            stack.pop()
        stack[-1][1].append(node)
        stack.append((indent, node["children"]))
    return root
