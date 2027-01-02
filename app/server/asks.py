"""Asking for a review: who can be asked, and the request as it stands in git.

On a git host the request is the pull request with its reviewers. On a repository this server hosts
itself there is none, and a host may refuse somebody (without a paid plan GitLab takes one reviewer):
there the request is an empty commit on the draft's branch, whose last lines say who was asked. The
newest one counts, so a request is changed or taken back with another. What somebody answers to it
there, Looks good or Please change something, is one more, by them. Nothing about it is kept
outside git; what UserRepo remembers is a copy for the person who asked.
"""

import logging
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass, field, replace

from . import util
from .gitrun import GitError
from .hosts import CHANGES, GOOD, Answer, BadToken, HostError
from .users import UsersError, clean_text

log = logging.getLogger("docs-editor")

ASKED, WITHDRAWN, PUBLISHED = "asked", "withdrawn", "published"
_STATE = re.compile(r"Review: (asked|withdrawn|published)")
_PERSON = re.compile(r"Review-Asked: ([a-z]+-[A-Za-z0-9_-]{1,64}) (.+)")
_AGAIN = re.compile(r"Review-Again: ([a-z]+-[A-Za-z0-9_-]{1,64})")
_ANSWER = re.compile(r"Review-Answer: (good|changes)")
_BY = re.compile(r"Review-By: ([a-z]+-[A-Za-z0-9_-]{1,64})")
_OF = re.compile(r"Review-Of: ([0-9a-f]{40,64})")
MAX_ASKED = 15  # people at once: GitHub takes no more
PEOPLE_FOR = 300  # seconds the host's list of people is good for
ASK_AGAIN = 15  # the same after it failed
CACHE = 2000


@dataclass
class Ask:
    state: str
    title: str = ""
    note: str = ""
    people: list = field(default_factory=list)  # [(account, name)]
    by: str = ""  # who asked, and when
    at: int = 0
    again: dict = field(default_factory=dict)  # {account: when they were asked again, after an answer}
    answers: tuple = ()  # of hosts.Answer, the last one of everybody


def message(ask: Ask) -> str:
    first = {ASKED: f"Ask for review: {ask.title}", WITHDRAWN: "Take back the request for a review", PUBLISHED: "Published: no review is asked for any more"}[ask.state]
    last = [f"Review: {ask.state}", *(f"Review-Asked: {account} {name}" for account, name in ask.people), *(f"Review-Again: {account}" for account in ask.again)]
    return "\n\n".join(x for x in (first, ask.note, "\n".join(last)) if x)


def answer_message(a: Answer) -> str:
    return "\n\n".join(x for x in (GOOD if a.good else CHANGES, a.note, f"Review-Answer: {'good' if a.good else 'changes'}\nReview-By: {a.who}\nReview-Of: {a.commit}") if x)


def parse_answer(text: str) -> Answer | None:
    """The answer in a commit message, as parse() finds a request."""
    parts = text.strip().split("\n\n")
    lines = parts[-1].split("\n")
    m = [x.fullmatch(line) for x, line in zip((_ANSWER, _BY, _OF), lines, strict=False)]
    if len(parts) < 2 or len(lines) != 3 or not all(m):
        return None
    return Answer(m[1][1], "", m[0][1] == "good", "\n\n".join(parts[1:-1]), 0, m[2][1])


def published(branch: str) -> str:
    """The line in the commit on main that says which draft it was."""
    return f"Reviewed-Draft: {branch}"


def parse(text: str) -> Ask | None:
    """The request in a commit message, or None. Only the last paragraph counts, which the server
    writes: a note can say what it likes."""
    parts = text.strip().split("\n\n")
    lines = parts[-1].split("\n")
    m = _STATE.fullmatch(lines[0])
    if len(parts) < 2 or not m:
        return None
    people = [(p[1], clean_text(p[2], 200)) for p in map(_PERSON.fullmatch, lines[1:]) if p]
    return Ask(m[1], clean_text(parts[0].removeprefix("Ask for review: "), 200), "\n\n".join(parts[1:-1]), people[:MAX_ASKED],
               again={m[1]: 0 for m in map(_AGAIN.fullmatch, lines[1:]) if m})


class Asks:
    """The newest request on a branch and the answers to it, looked for once per commit of the branch."""

    def __init__(self):
        self._lock = threading.Lock()
        self._seen: OrderedDict = OrderedDict()

    def newest(self, g, loc: dict, main: str | None, tip: str) -> Ask | None:
        with self._lock:
            if tip in self._seen:
                self._seen.move_to_end(tip)
                return self._seen[tip]
        # Children before their parents, whatever their clocks said.
        p = g.run(["log", "--topo-order", "-n", "500", "-E", "--grep=^Review: (asked|withdrawn|published)$", "--grep=^Review-Answer: (good|changes)$", "--format=%ct%x00%an%x00%B%x01", tip, *([f"^{main}"] if main else []), "--"], check=False, **loc)
        found, answers, again = None, {}, {}
        for c in p.stdout.decode("utf-8", "replace").split("\x01") if p.returncode == 0 else []:
            f = c.strip("\n").split("\0", 2)
            if len(f) != 3:
                continue
            at, by = int(f[0] or 0), clean_text(f[1], 200)
            if (a := parse_answer(f[2])) and a.who not in answers:
                answers[a.who] = replace(a, name=by, at=at, again=a.who in again)
            elif ask := parse(f[2]):
                if found and ask.state != ASKED:  # what was said before is about another review
                    break
                if not found:
                    found, found.at, found.by = ask, at, by
                    if ask.state != ASKED:
                        break
                for account in ask.again:
                    again.setdefault(account, at)
        if found and found.state == ASKED:
            found.answers, found.again = tuple(answers.values()), again
        if p.returncode == 0:
            with self._lock:
                self._seen[tip] = found
                while len(self._seen) > CACHE:
                    self._seen.popitem(last=False)
        return found


class People:
    """Who can be asked: those the host names, or the editors who registered here. One list for
    everybody who writes, as each of them can see it on the host."""

    def __init__(self, cfg, mirror, auth):
        self.cfg = cfg
        self.mirror = mirror
        self.auth = auth
        self._asking = threading.Lock()
        self._host = (0.0, [], "")  # (good until, [Person], what went wrong)

    def _from_host(self, account: str) -> tuple[list, str]:
        adapter = self.auth.adapter
        if not adapter:
            return [], ""
        with self._asking:
            if util.now() < self._host[0]:
                return self._host[1:]
            live = self.auth.live_token(account)
            if not live:
                return self._host[1], "you are not logged in at the host"
            try:
                self._host = (util.now() + PEOPLE_FOR, adapter.people(live[0]), "")
            except BadToken:  # this person's: the next fetch deals with it
                return self._host[1], "your login at the host is over"
            except HostError as e:
                log.warning("the people who can review could not be listed: %s", e)
                self._host = (util.now() + ASK_AGAIN, self._host[1], str(e))
            return self._host[1:]

    def listing(self, account: str) -> dict:
        """{people: [{account, name, login}], error}, without `account` itself."""
        if self.cfg.mode == "local":
            return {"people": [], "error": ""}
        there, error = self._from_host(account)
        try:
            here = {u.account: u for u in self.mirror.users()}
        except (UsersError, GitError):
            here = {}
        out = {}
        for p in there:
            key = util.account_key(self.cfg.kind, p.id)
            name = here[key].name if key in here else clean_text(p.name, 200)
            out[key] = {"account": key, "name": name or key, "login": clean_text(p.login, 100)}
        # Who registered here and is not in a whole list from the host has no access any more.
        if not there or not self.auth.adapter.ALL_PEOPLE:
            for key, u in here.items():
                out.setdefault(key, {"account": key, "name": u.name, "login": u.login})
        out.pop(account, None)
        return {"people": sorted(out.values(), key=lambda p: (p["name"].lower(), p["account"])), "error": error}

    def named(self, account: str, wanted, asked: list) -> list[dict] | None:
        """Those of `wanted` (account ids) as they are in the list, or in `asked`, who were asked before;
        None when one of them is in neither."""
        if not isinstance(wanted, list) or len(wanted) > MAX_ASKED or not all(isinstance(x, str) for x in wanted):
            return None
        if not wanted:
            return []
        known = {p["account"]: {k: p.get(k, "") for k in ("account", "name", "login")} for p in asked + self.listing(account)["people"]}
        return [known[x] for x in dict.fromkeys(wanted)] if all(x in known for x in wanted) else None
