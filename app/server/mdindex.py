"""What the site needs to know about a Markdown document, without rendering it: title, headings,
front matter (title, order, tags, description), outgoing links, tags and plain text for search.

The browser renders pages with the editor's own parser; this is only for nav, search, backlinks
and tags, so it follows the same rules where they matter (fences, front matter, tags) and is
forgiving elsewhere.
"""

import math
import posixpath
import re
from dataclasses import dataclass, field
from urllib.parse import unquote

MAX_TEXT = 200_000

RE_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
RE_ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
RE_LINK = re.compile(r"(?<!!)\[((?:[^\[\]]|\[[^\]]*\])*)\]\(\s*(<[^>]*>|[^)\s]+)(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
RE_REFDEF = re.compile(r"^ {0,3}\[[^\]]+\]:\s*<?([^\s>]+)>?")
RE_WIKI = re.compile(r"(?<!!)\[\[([^\]|#\n]*)(#[^\]|\n]*)?(?:\|[^\]\n]*)?\]\]")
RE_CODE_SPAN = re.compile(r"(`+)(.+?)\1")
RE_TAG = re.compile(r"(?<![\w&/#\]])#([\w/-]*[^\W\d_][\w/-]*)")
RE_SCHEME = re.compile(r"^[a-zA-Z][\w+.-]*:|^//")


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
    line = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", line)
    line = RE_LINK.sub(lambda m: m.group(1), line)
    line = RE_WIKI.sub(lambda m: (m.group(1) or "").strip(), line)
    line = re.sub(r"^\s{0,3}(?:#{1,6}\s+|>\s?|[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+)", "", line)
    line = re.sub(r"[*_~`|]+", "", line)
    return line.strip()


def parse(path: str, text: str) -> Doc:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    fm, skip = front_matter(lines)
    headings, links, wiki, tags, out = [], [], [], [], []
    fence = None
    for line in lines[skip:]:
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
        h = RE_ATX.match(line)
        if h:
            headings.append((len(h.group(1)), plain(h.group(2) or "")))
            out.append(plain(h.group(2) or ""))
            continue
        ref = RE_REFDEF.match(line)
        if ref:
            links.append(ref.group(1))
            continue
        bare = RE_CODE_SPAN.sub(" ", line)
        for lm in RE_LINK.finditer(bare):
            links.append(lm.group(2))
        for wm in RE_WIKI.finditer(bare):
            if (wm.group(1) or "").strip():
                wiki.append(wm.group(1).strip())
        no_urls = RE_LINK.sub(lambda lm: " " + lm.group(1) + " ", bare)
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
    resolved = []
    for t in links:
        r = resolve(path, t)
        if r is not None:
            resolved.append(r)
    desc = fm.get("description") if isinstance(fm.get("description"), str) else ""
    body = "\n".join(x for x in out if x)
    return Doc(path, title.strip()[:300], headings[:200], order, desc[:500], tags[:50], list(dict.fromkeys(resolved)), list(dict.fromkeys(wiki)), body[:MAX_TEXT])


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
        lm = RE_LINK.match(m.group(2).strip())
        node = {"title": plain(lm.group(1)) if lm else plain(m.group(2)), "path": resolve("SUMMARY.md", lm.group(2)) if lm and lm.group(2).strip() else None, "children": []}
        while len(stack) > 1 and stack[-1][0] >= indent:
            stack.pop()
        stack[-1][1].append(node)
        stack.append((indent, node["children"]))
    return root
