"""The comments on a page, as they are kept in the page's own file (see app/web/editor/comments.js,
which writes them): an HTML comment at its end, from a line `<!-- comments` to a line `-->`.

They are no part of the page's text: the site's readers don't get them and search doesn't look in
them. What was resolved goes when the page is published, and where two people commented on the same
page their threads are put together one by one, so that is no conflict.
"""

import re

RE_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
WHEN = r"\d{4}-\d\d-\d\d \d\d:\d\d"
RE_HEAD = re.compile(r'^\[([\w-]{1,20})\] on (?:"(?:[^"\\]|\\.)*"(?: \(\d{1,6}\))?|(?:diagram|picture) \d{1,6}|the page)(?:, in .*)?$', re.ASCII)
RE_SAID = re.compile(rf"^.{{1,200}}?, ({WHEN}) UTC:(?: .*)?$", re.ASCII)
RE_DONE = re.compile(rf"^Resolved by .{{1,200}}?, {WHEN} UTC$", re.ASCII)


def blocks(lines: list[str]) -> list[tuple[int, int]]:
    """(first, last) line of each such HTML comment, outside of code, as the editor's commentBlocks()
    finds them."""
    out, fence, i = [], None, 0
    if not any(line.startswith("<!-- comments") for line in lines):
        return out
    b, last = -1, {}  # the next line that closes one; by kind of fence the last line that closes one

    def ends(line: str) -> bool:
        m = RE_FENCE.match(line)
        return bool(m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not m.group(2).strip())

    def closed() -> int:
        if fence not in last:
            last[fence] = next((k for k in range(len(lines) - 1, -1, -1) if ends(lines[k])), -1)
        return last[fence]

    while i < len(lines):
        m = RE_FENCE.match(lines[i])
        if lines[i].rstrip(" \t") == "<!-- comments":
            if b <= i:
                b = next((k for k in range(i + 1, len(lines)) if lines[k].rstrip(" \t") == "-->"), len(lines))
            # (a code block only just begun above it, and not closed below, doesn't make it code)
            if b < len(lines) and not (fence and closed() > i):
                out.append((i, b))
                i, fence = b + 1, None
                continue
        if fence:
            fence = None if ends(lines[i]) else fence
        elif m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
            fence = m.group(1)
        i += 1
    return out


def blanked(lines: list[str]) -> list[str]:
    """The lines with the comments left empty."""
    found = blocks(lines)
    if not found:
        return lines
    out = list(lines)
    for a, b in found:
        out[a:b + 1] = [""] * (b + 1 - a)
    return out


def split(text: str) -> tuple[str, dict]:
    """(the text without its comments, {thread's id: its parts}). A part is a list of lines: the
    thread's first line, then each thing said, `Resolved by`, and whatever isn't understood. What
    stands before the first thread is under "", its first part empty. Two threads with one id, as a
    copy can leave them, are both kept, the second as `id-2`."""
    if "<!-- comments" not in text:
        return text, {}
    lines = re.split(r"\r\n?|\n", text)
    found, threads = blocks(lines), {}
    if not found:
        return text, {}
    for a, b in found:
        parts = None
        for line in lines[a + 1:b]:
            head = RE_HEAD.match(line)
            if head:
                key, n = head[1], 2
                while key in threads:
                    key, n = f"{head[1][:14]}-{n}", n + 1
                threads[key] = parts = [[line]]
            elif parts is None:
                if line.strip():
                    parts = threads.setdefault("", [[]])
                    parts.append([line])
            elif line.startswith("    ") or not line.strip():
                parts[-1].append(line)
            else:
                parts.append([line])
    for parts in threads.values():
        for p in parts:
            while len(p) > 1 and not p[-1].strip():
                p.pop()
    for a, b in reversed(found):
        del lines[a:b + 1]
    eol = "\r\n" if "\r\n" in text else "\n"
    return eol.join(lines).rstrip() + eol, threads


def joined(text: str, threads: dict) -> str:
    """The text with these threads at its end."""
    if not threads:
        return text
    eol = "\r\n" if "\r\n" in text else "\n"
    body = "\n\n".join("\n".join(line for p in threads[k] for line in p) for k in sorted(threads, key=bool))
    kept = text.rstrip()
    return eol.join([*([kept, ""] if kept else []), "<!-- comments", *body.split("\n"), "-->", ""])


def without(text: str) -> str:
    return split(text)[0]


def resolved(parts: list) -> bool:
    done = False
    for p in parts[1:]:
        done = bool(RE_DONE.match(p[0])) or (done and not RE_SAID.match(p[0]))
    return done


def open_ones(text: str) -> int:
    """How many threads wait for an answer."""
    return sum(bool(k) and not resolved(t) for k, t in split(text)[1].items())


def drop_resolved(text: str) -> str:
    """Without the threads that were resolved; the same text when there are none."""
    body, threads = split(text)
    left = {k: t for k, t in threads.items() if not k or not resolved(t)}
    return text if len(left) == len(threads) else joined(body, left)


def merge(base: dict, ours: dict, theirs: dict) -> dict:
    """The threads of two versions of a page put together. What one side took out is gone, unless the
    other side wrote in it since."""
    out = {}
    for k in [*ours, *(k for k in theirs if k not in ours)]:
        b, o, t = base.get(k), ours.get(k), theirs.get(k)
        if o == t or t == b or t is None:
            got = None if t is None and b is not None and o == b else o
        elif o == b or o is None:
            got = None if o is None and b is not None and t == b else t
        else:
            got = _thread(b or [[]], o, t)
        if got:
            out[k] = got
    return out


def _thread(b: list, o: list, t: list) -> list:
    said = [p for p in o[1:] if not (p in b and p not in t)]
    came = [p for p in t[1:] if p not in b and p not in o]
    talk = said + came
    when = [RE_SAID.match(p[0]) for p in talk]
    done = [p for p in talk if RE_DONE.match(p[0])]
    words = [p for p, m in zip(talk, when, strict=True) if m]
    rest = [p for p, m in zip(talk, when, strict=True) if not m and p not in done]
    words.sort(key=lambda p: RE_SAID.match(p[0])[1])
    # Somebody wrote in it while the other resolved it: it is open again, or nobody would see that.
    mine, other = [p for p in o[1:] if p not in b], [p for p in t[1:] if p not in b]
    for x, y in ((mine, other), (other, mine)):
        if any(RE_DONE.match(p[0]) for p in x) and any(RE_SAID.match(p[0]) for p in y) and not any(RE_DONE.match(p[0]) for p in y):
            done = []
    return [o[0] if o[0] != b[0] else t[0], *words, *done[-1:], *rest]
