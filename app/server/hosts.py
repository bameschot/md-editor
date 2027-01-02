"""Host adapters: with a user's token, ask the upstream's host who the user is (a stable account
id) and what they may do on the repo. The host decides the role, so nothing in the repo can
grant more than the host does.

They also open and merge pull requests for publishing (phase 6): find the open one for a
branch, open one, merge it with squash, and read its state; and for reviews: list the open ones
and the people who can be asked, ask them on a pull request, and close one. Links to a pull request
are kept only when they point at the upstream's own host.

API base URLs come only from the server config (S11). Requests never follow redirects, so a
token is never sent to another address, and responses are capped in size.
"""

import base64
import datetime
import json
import logging
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field, replace
from urllib.parse import quote, unquote, urlencode, urlsplit

log = logging.getLogger("docs-editor")

TIMEOUT = 15
MAX_RESPONSE = 1 << 20
TEXT_MAX = 200
SAID_MAX = 4000  # of what somebody wrote with a pull request


class HostError(Exception):
    """The host could not be asked (network, unexpected answer). Not the same as 'no access'."""


class BadToken(HostError):
    """The host rejected the token."""


class NotMergeable(HostError):
    """The host won't merge the pull request as it is: main moved on, or the two conflict."""


class NeedsReview(HostError):
    """Branch protection asks for something first: approvals, passing checks, merge rights."""


@dataclass
class PullRequest:
    number: str  # GitHub and Gitea number, GitLab iid, Azure DevOps id
    url: str  # its page on the host, or "" when the host gave none we trust
    state: str  # "open", "merged" or "closed"
    head: str = ""  # the commit the host has for the branch

    def to_json(self) -> dict:
        return {"number": self.number, "url": self.url, "state": self.state, "head": self.head}


@dataclass
class Review:
    """An open pull request, as a list of them has it: whose branch waits for whom."""
    pr: PullRequest
    branch: str
    title: str
    author_id: str  # as in Identity
    author: str
    asked: dict  # {id: name} of those who were asked to review it
    text: str = ""  # what its author wrote with it
    ended: int = 0  # when it was merged or closed
    turn: str = ""  # another one when somebody may have answered since
    votes: dict = field(default_factory=dict)  # Azure DevOps: {id: (name, vote)} of those who did
    answers: tuple = ()  # of Answer: the last one of everybody who gave one (Branches.reviews)


@dataclass(frozen=True)
class Answer:
    """What somebody said about a draft in review."""
    who: str  # as in Identity; in a repository this server hosts, the account
    name: str
    good: bool  # or: please change something
    note: str = ""
    at: int = 0  # 0: the host doesn't say
    commit: str = ""  # what they had before them, where it is known
    again: bool = False  # they were asked again since


@dataclass
class Person:
    """Somebody who can be asked for a review."""
    id: str  # as in Identity
    login: str
    name: str


@dataclass
class Identity:
    host: str  # adapter kind
    id: str  # the host's immutable account id
    login: str
    name: str
    email: str  # default commit email (the host's no-reply address where there is one)


@dataclass
class Check:
    identity: Identity
    role: str | None  # "editor", "viewer" or None (no access)
    warnings: list
    expires: int | None = None  # when the token ends by itself. None: never, or the host doesn't say:
    expiry_told: bool = False  # whether the host says so
    classic: bool = False  # GitHub's older kind, which reaches every repository


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


class Bearer(str):
    """A token from a login at the host (oauth.py) rather than a pasted one. Some hosts want it in
    another header, and the advice about pasted tokens isn't for it. Only in this process's memory."""


def http_send(method: str, url: str, headers: dict, data=None, form=None) -> tuple[int, dict, bytes]:
    """A request without redirects, `data` sent as JSON, or `form` as a form. Returns (status, headers,
    body) and never raises for HTTP statuses; an error answer's body is kept (hosts explain refusals there)."""
    body = None if data is None else json.dumps(data).encode()
    h = {"User-Agent": "docs-editor", **headers}
    if form is not None:
        body = urlencode(form).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with _opener.open(req, timeout=TIMEOUT) as r:
            body = r.read(MAX_RESPONSE + 1)
            status, hdrs = r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        try:
            err = e.read(MAX_RESPONSE)
        except OSError:
            err = b""
        return e.code, dict(e.headers or {}), err
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise HostError(f"could not reach the host: {e.__class__.__name__}") from None
    if len(body) > MAX_RESPONSE:
        raise HostError("host answer too large")
    return status, hdrs, body


def http_form(url: str, headers: dict, fields: dict) -> tuple[int, dict, bytes]:
    return http_send("POST", url, headers, form=fields)


def http_get(url: str, headers: dict) -> tuple[int, dict, bytes]:
    """GET without redirects. Returns (status, headers, body); never raises for HTTP statuses."""
    return http_send("GET", url, headers)


def _text(v, default="") -> str:
    v = v if isinstance(v, str) else default
    v = "".join(c for c in v if c.isprintable())
    return v[:TEXT_MAX]


def _said(v) -> str:
    """What somebody wrote with a pull request, without the list of pages this app puts under it (gitcore.Draft)
    and what a template hides."""
    v = re.sub(r"<!--.*?(?:-->|\Z)", "", v.replace("\r\n", "\n") if isinstance(v, str) else "", flags=re.S)
    v = re.split(r"(?:\A|\n\n)Pages:\n- ", v)[0]
    v = re.sub(r"\n{3,}", "\n\n", "".join(c for c in v if c.isprintable() or c in "\n\t")).strip()
    return v if len(v) <= SAID_MAX else v[:SAID_MAX].rstrip() + "…"


GOOD, CHANGES = "Looks good", "Please change something"
_MARK = re.compile(r"<!-- docs-editor (good|changes) ([0-9a-f]{40,64}) -->\s*\Z")


def _own(body) -> str:
    """What was written with an answer, and not the words that stand there when nothing was."""
    text = _said(body)
    return "" if text == CHANGES else text


def _answer_text(good: bool, note: str, commit: str) -> str:
    """An answer as a comment, on the hosts whose approvals have no text and say nothing of a commit."""
    return f"**{GOOD if good else CHANGES}**\n\n{note}".strip() + f"\n\n<!-- docs-editor {'good' if good else 'changes'} {commit} -->"


def _answer_in(body) -> tuple[bool, str, str] | None:
    """(good, note, commit) from such a comment."""
    m = _MARK.search(body) if isinstance(body, str) else None
    return (m[1] == "good", _said(re.sub(r"\A\*\*.*?\*\*", "", body, count=1)), m[2]) if m else None


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _ids(people) -> list[str]:
    return [str(x.get("id")).lower() for x in people if isinstance(x, dict) and x.get("id")] if isinstance(people, list) else []


def _names(people) -> dict[str, str]:
    """{id: name} of the people in an answer, whatever this host calls a name."""
    found = {}
    for x in people if isinstance(people, list) else []:
        if isinstance(x, dict) and x.get("id"):
            found[str(x["id"]).lower()] = next((n for n in (_text(x.get(k)) for k in ("displayName", "name", "full_name", "login", "username")) if n), "")
    return found


def _json(body: bytes):
    try:
        return json.loads(body)
    except ValueError:
        raise HostError("host answered with something other than JSON") from None


def _path_parts(url: str, n_min: int) -> list[str]:
    path = urlsplit(url).path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    parts = [unquote(p) for p in path.split("/") if p]  # "Our%20Docs": quoted again where it goes into an address
    if len(parts) < n_min:
        raise HostError(f"cannot read the repository from {url!r}")
    return parts


def web_root(api_url: str, upstream_url: str) -> str:
    """The host's front page, without the last slash. That a GitLab or a Gitea lives under a path
    (https://example.com/gitlab) can only be seen from its API's address."""
    up, api = urlsplit(upstream_url), urlsplit(api_url)
    m = re.fullmatch(r"(/.+)/api/v\d+/?", api.path)
    under = m[1] if m and api.netloc == up.netloc and up.path.startswith(m[1] + "/") else ""
    return f"https://{up.netloc}{under}"


def _message(body: bytes) -> str:
    """The reason in a host's error answer, as plain short text."""
    try:
        d = json.loads(body or b"{}")
    except ValueError:
        return ""
    if isinstance(d, dict):
        for k in ("message", "error", "errorMessage"):
            v = d.get(k)
            if isinstance(v, list):
                v = "; ".join(str(x) for x in v)
            if isinstance(v, str) and v:
                return _text(v)
    return ""


def _time(text) -> int | None:
    """A point in time as hosts write them: a date (its start, in UTC), or date, time and zone."""
    m = re.fullmatch(r"(\d{4}-\d\d-\d\d)(?:[ T](\d\d:\d\d:\d\d)(?:\.\d+)?)?\s*(?:UTC|Z|([+-]\d\d):?(\d\d))?", str(text).strip())
    if not m:
        return None
    zone = f"{m[3]}:{m[4]}" if m[3] else "+00:00"
    try:
        return int(datetime.datetime.fromisoformat(f"{m[1]}T{m[2] or '00:00:00'}{zone}").timestamp())
    except (ValueError, OverflowError):
        return None


NO_EXPIRY = "The token has no expiry date: if it ever leaks, it works until somebody notices. One that expires is safer."


def _wait_asked(status: int, headers: dict, body: bytes) -> bool:
    """Whether the host refuses because it was asked too often (GitHub says so with a 403): that says
    nothing about what the token may do."""
    h = {k.lower(): v for k, v in headers.items()}
    return status == 429 or status == 403 and ("retry-after" in h or h.get("x-ratelimit-remaining") == "0" or "rate limit" in _message(body).lower())


BUSY = "the host answers no more requests for now (rate limit); try again later"
_REVIEW = re.compile(r"review|approv|status check|required|protected|polic|pipeline|permission|not allowed to merge", re.I)


class Adapter:
    kind = ""
    WAIT = 1.0  # seconds between looks while the host is still working something out

    def __init__(self, api_url: str, upstream_url: str, get=http_get, send=None):
        self.api = api_url.rstrip("/")
        self.upstream = upstream_url
        self.get = get
        self.send = send or (http_send if get is http_get else None)
        self.netloc = urlsplit(upstream_url).netloc
        self.sleep = time.sleep

    def _call(self, url: str, token: str, auth: dict | None = None):
        status, hdrs, body = self.get(url, auth or self.auth(token))
        if status in (401,):
            raise BadToken("the host rejected the token")
        if _wait_asked(status, hdrs, body):
            raise HostError(BUSY)
        return status, {k.lower(): v for k, v in hdrs.items()}, body

    MAY_NOT_MERGE_IS_401 = False  # GitLab, to somebody whose token is good

    def _write(self, method: str, url: str, token: str, data: dict | None) -> tuple[int, bytes]:
        if not self.send:
            raise HostError("this server cannot send requests to the host")
        status, hdrs, body = self.send(method, url, self.auth(token), data)
        if _wait_asked(status, hdrs, body):
            raise HostError(BUSY)
        if status == 401:  # the token is over, or hasn't the right to do this (Azure DevOps says 401 to both)
            self.check(token)  # BadToken: it is over
            if not self.MAY_NOT_MERGE_IS_401:
                raise HostError(f"the host doesn't let {'this app' if isinstance(token, Bearer) else 'your token'} open, change or merge pull requests: a permission is missing")
        return status, body

    @property
    def web(self) -> str:
        return web_root(self.api, self.upstream)

    def _path(self, n_min: int) -> list[str]:
        """The repository's path on the host: ["acme", "handbook"]."""
        return _path_parts(self.upstream.removeprefix(self.web), n_min)

    def _web(self, url) -> str:
        """A page link from the host, kept only if it is https on the upstream's own host."""
        u = _text(url, "")
        parts = urlsplit(u)
        return u if parts.scheme == "https" and parts.netloc == self.netloc and not parts.username else ""

    def _refused(self, status: int, body: bytes, what: str):
        msg = _message(body)
        if status in (401, 403) or _REVIEW.search(msg):
            raise NeedsReview(msg or f"the host does not allow merging this {what} yet")
        raise NotMergeable(msg or f"the host could not merge the {what} ({status})")

    def auth(self, token: str) -> dict:
        return {"Authorization": f"Bearer {token}"}

    def git_username(self, identity: Identity) -> str:
        return "oauth2"

    def token_page(self, days: int) -> str:
        """Where a person makes a token, filled in as far as the host allows; `days` is how long it may last."""
        raise NotImplementedError

    def check(self, token: str) -> Check:
        raise NotImplementedError

    def no_access(self) -> tuple[str, str]:
        """Somebody logged in at the host, which shows them no repository: (what may be the matter, a page for it)."""
        return "the host shows your account no access to the repository", ""

    # Pull requests: `branch` into `base`, both plain branch names.
    def find_pr(self, token: str, branch: str, base: str) -> PullRequest | None:
        raise NotImplementedError

    def open_prs(self, token: str, base: str) -> list[Review]:
        """Every open one into `base`, of branches in this repository: never one of a fork, whose branch
        can have the name of somebody's draft here."""
        return [r for r in (self._review(d, base) for d in self._pages(lambda page: self._list_url(base, page), token, "pull requests")) if r]

    def ended_pr(self, token: str, branch: str, base: str) -> Review | None:
        """The newest pull request of a branch that was merged or closed."""
        status, _, body = self._call(self._ended_url(branch, base), token)
        if status != 200:
            raise HostError(f"the host's list of closed pull requests answered {status}")
        found = _json(body)
        found = found.get("value") if isinstance(found, dict) else found
        for d in found if isinstance(found, list) else []:
            r = self._review(self._named(d), base) if isinstance(d, dict) else None
            if r and r.pr.state != "open" and r.branch == branch:
                r.ended = next((t for t in (_time(d.get(k)) for k in ("merged_at", "closed_at", "closedDate")) if t), 0)
                return r
        return None

    def _ended_url(self, branch: str, base: str) -> str:
        raise NotImplementedError

    def _named(self, d: dict) -> dict:
        """One of that list, with the name of its branch as the open ones have it."""
        return d

    def _pages(self, url, token: str, what: str) -> list[dict]:
        """All of a list that comes in pages; `url`: the address of a page, by its number."""
        out = []
        for page in range(1, self.PAGES + 1):
            status, _, body = self._call(url(page), token)
            if status != 200:
                raise HostError(f"the host's list of {what} answered {status}")
            found = _json(body)
            found = found.get("value") if isinstance(found, dict) else found
            found = found if isinstance(found, list) else []
            out += [d for d in found if isinstance(d, dict)]
            if not found or self.FULL_PAGES and len(found) < self.PER_PAGE:
                break
        return out

    PAGES, PER_PAGE = 5, 100
    FULL_PAGES = True  # one that isn't full is the last (Gitea's administrator may allow fewer than asked for)

    def _list_url(self, base: str, page: int) -> str:
        raise NotImplementedError

    def _review(self, d: dict, base: str) -> Review | None:
        raise NotImplementedError

    # Asking people to review.
    ALL_PEOPLE = True  # whether people() has everybody who can be asked

    def people(self, token: str) -> list[Person]:
        """Those who can be asked."""
        raise NotImplementedError

    def ask(self, token: str, pr: PullRequest, add: list[Person], drop: list[Person]) -> dict[str, str]:
        """Ask `add` for a review, and those in `drop` no longer: {id: why not} for the ones of `add` that
        the host didn't ask. What others did there is left as it is."""
        refused = {}
        for p in drop:
            try:
                self._unask(token, pr, p)
            except BadToken:
                raise
            except HostError:  # they gave their review already, or are gone
                continue
        for p in add:
            try:
                self._ask(token, pr, p)
            except BadToken:
                raise
            except HostError as e:
                refused[p.id] = str(e)
        return refused

    def _ask(self, token: str, pr: PullRequest, person: Person) -> None:
        """Raises HostError when the host won't."""
        raise NotImplementedError

    def _unask(self, token: str, pr: PullRequest, person: Person) -> None:
        raise NotImplementedError

    def ask_again(self, token: str, pr: PullRequest, person: Person) -> None:
        """Somebody who answered: what they said was about an earlier text."""
        self._ask(token, pr, person)

    # What they answer. Everybody's last one counts, whether it was given here or on the host's own pages.
    def answers(self, token: str, review: Review) -> list[Answer]:
        raise NotImplementedError

    def answer(self, token: str, pr: PullRequest, me: str, good: bool, note: str, commit: str) -> None:
        """The answer of `me`, whose token it is, about the draft as it was at `commit`."""
        raise NotImplementedError

    CHANGE, WORDS, CLOSED, LONGEST = "PATCH", "body", {"state": "closed"}, 60000  # how a pull request is changed: with what, its text, closing it

    def _one(self, pr: PullRequest) -> str:
        """A pull request's address."""
        raise NotImplementedError

    def _change(self, token: str, pr: PullRequest, what: dict) -> bytes:
        status, body = self._write(self.CHANGE, self._one(pr), token, what)
        if status not in (200, 201):  # (Gitea says 201)
            raise HostError(_message(body) or f"the pull request could not be changed ({status})")
        return body

    def _look(self, token: str, pr: PullRequest) -> dict:
        status, _, body = self._call(self._one(pr), token)
        if status != 200:
            raise HostError(f"the pull request answered {status}")
        return _dict(_json(body))

    def close_pr(self, token: str, pr: PullRequest) -> None:
        self._change(token, pr, self.CLOSED)

    def note_pr(self, token: str, pr: PullRequest, was: str, note: str) -> None:
        """Put `note` where `was` is in the pull request's text, or at its top. The rest of it, which
        somebody may have edited there, stays."""
        text = str(self._look(token, pr).get(self.WORDS) or "").replace("\r\n", "\n")
        new = text.replace(was, note, 1) if was and was in text else f"{note}\n\n{text}" if note else text
        if new != text:
            self._change(token, pr, {self.WORDS: new.strip()[:self.LONGEST]})

    def create_pr(self, token: str, branch: str, base: str, title: str, body: str) -> PullRequest:
        raise NotImplementedError

    def merge_pr(self, token: str, pr: PullRequest, title: str, message: str, head: str) -> None:
        """Squash-merge. Raises NeedsReview or NotMergeable when the host refuses."""
        raise NotImplementedError

    def pr_state(self, token: str, pr: PullRequest) -> PullRequest:
        return self._pr(self._look(token, pr))

    def _pr(self, d) -> PullRequest:
        raise NotImplementedError


class GitHub(Adapter):
    kind = "github"
    BROAD = {"delete_repo", "admin:org", "admin:enterprise", "admin:repo_hook", "admin:org_hook", "site_admin", "workflow"}

    def auth(self, token):
        return {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}

    def git_username(self, identity):
        return "x-access-token"

    def token_page(self, days):
        owner, repo = self._path(2)[:2]
        name = f"Docs editor {time.strftime('%Y-%m-%d')} {repo}"[:40]  # GitHub wants another name for each, of at most 40
        return f"https://{self.netloc}/settings/personal-access-tokens/new?" + urlencode(
            {"name": name.strip(), "target_name": owner, "expires_in": min(days or 90, 366), "contents": "write", "pull_requests": "write"}, quote_via=quote)

    def check(self, token):
        owner, repo = self._path(2)[:2]
        status, hdrs, body = self._call(f"{self.api}/user", token)
        if status != 200:
            raise HostError(f"GitHub /user answered {status}")
        u = _json(body)
        uid, login = str(u.get("id", "")), _text(u.get("login"))
        if not uid.isdigit() or not login:
            raise HostError("GitHub returned no account id")
        domain = "users.noreply.github.com" if self.netloc == "github.com" else f"users.noreply.{self.netloc}"
        ident = Identity("github", uid, login, _text(u.get("name"), login) or login, f"{uid}+{login}@{domain}")
        warnings = []
        scopes = hdrs.get("x-oauth-scopes")
        ends = hdrs.get("github-authentication-token-expiration")  # left out when the token never expires
        expires = _time(ends) if ends else None
        about = {"expires": expires, "expiry_told": expires is not None or not ends, "classic": scopes is not None}
        if isinstance(token, Bearer):  # not one that somebody made and has to look after
            scopes, about = None, {}
        elif not ends:
            warnings.append(NO_EXPIRY)
        if scopes is not None:
            got = {s.strip() for s in scopes.split(",") if s.strip()}
            warnings.append("This is a classic token: it reaches every repository you can access. A fine-grained token limited to this repository is safer.")
            if got & self.BROAD:
                warnings.append("The token has broad scopes (" + ", ".join(sorted(got & self.BROAD)) + ") that this app never needs.")
        status, _, body = self._call(f"{self.api}/repos/{quote(owner)}/{quote(repo)}", token)
        if status in (403, 404):
            return Check(ident, None, warnings, **about)
        if status != 200:
            raise HostError(f"GitHub repository check answered {status}")
        perms = _json(body).get("permissions") or {}
        # Note: for fine-grained tokens GitHub reports the user's permissions; a token that lacks
        # write rights is caught when a push is refused.
        role = "editor" if perms.get("push") or perms.get("admin") or perms.get("maintain") else "viewer" if perms.get("pull") else None
        return Check(ident, role, warnings, **about)

    def no_access(self):
        owner = self._path(2)[0]
        msg = ("GitHub shows your account no access to the repository. Does your organisation use single sign-on? "
               "Then sign in there first, and log in here again. Otherwise ask the administrator for access, and whether the app is installed on the repository")
        cloud = self.netloc == "github.com" or self.netloc.endswith(".ghe.com")  # a server of your own has one sign-on for all of it
        return msg, f"https://{self.netloc}/orgs/{quote(owner)}/sso" if cloud else ""

    def _repo(self):
        owner, repo = self._path(2)[:2]
        return owner, f"{self.api}/repos/{quote(owner)}/{quote(repo)}"

    def _pr(self, d) -> PullRequest:
        if not isinstance(d, dict) or not str(d.get("number", "")).isdigit():
            raise HostError("GitHub returned no pull request")
        state = "merged" if d.get("merged") or d.get("merged_at") else "open" if d.get("state") == "open" else "closed"
        return PullRequest(str(d["number"]), self._web(d.get("html_url")), state, _text((d.get("head") or {}).get("sha")))

    def find_pr(self, token, branch, base):
        owner, repo = self._repo()
        status, _, body = self._call(f"{repo}/pulls?state=open&head={quote(owner + ':' + branch, safe='')}&base={quote(base, safe='')}", token)
        if status != 200:
            raise HostError(f"GitHub pull request list answered {status}")
        found = _json(body)
        return self._pr(found[0]) if isinstance(found, list) and found else None

    def _list_url(self, base, page):
        return f"{self._repo()[1]}/pulls?state=open&base={quote(base, safe='')}&per_page={self.PER_PAGE}&page={page}"

    def _ended_url(self, branch, base):
        owner, repo = self._repo()
        return f"{repo}/pulls?state=closed&head={quote(owner + ':' + branch, safe='')}&base={quote(base, safe='')}"

    def _review(self, d, base):
        head, to = _dict(d.get("head")), _dict(d.get("base"))
        here = _dict(head.get("repo")).get("id")
        if not here or here != _dict(to.get("repo")).get("id") or to.get("ref") != base:
            return None
        who = _dict(d.get("user"))
        return Review(self._pr(d), _text(head.get("ref")), _text(d.get("title")), str(who.get("id", "")), _text(who.get("login")), _names(d.get("requested_reviewers")), _said(d.get("body")), turn=_text(d.get("updated_at")))

    def answers(self, token, review):
        url, out = f"{self._one(review.pr)}/reviews?per_page={self.PER_PAGE}&page=", {}
        for d in self._pages(lambda page: f"{url}{page}", token, "reviews"):  # the oldest first
            who, state = _dict(d.get("user")), d.get("state")
            uid = str(who.get("id", ""))
            if state == "DISMISSED":
                out.pop(uid, None)
            elif state in ("APPROVED", "CHANGES_REQUESTED") and uid:  # (who is asked again is among those asked again)
                out[uid] = Answer(uid, _text(who.get("login")), state == "APPROVED", _own(d.get("body")), _time(d.get("submitted_at")) or 0, _text(d.get("commit_id")), uid in review.asked)
        return list(out.values())

    def answer(self, token, pr, me, good, note, commit):
        status, body = self._write("POST", f"{self._one(pr)}/reviews", token, {"event": "APPROVE" if good else "REQUEST_CHANGES", "body": note if good else note or CHANGES, "commit_id": commit})
        if status not in (200, 201):
            raise HostError(_message(body) or f"GitHub didn't take the answer ({status})")

    def people(self, token):
        url = f"{self._repo()[1]}/collaborators?permission=push&per_page={self.PER_PAGE}&page="
        return [Person(str(d["id"]), _text(d.get("login")), _text(d.get("name")) or _text(d.get("login")))
                for d in self._pages(lambda page: f"{url}{page}", token, "collaborators") if d.get("id") and d.get("login") and d.get("type") != "Bot"]

    def _ask(self, token, pr, person, method="POST"):
        status, body = self._write(method, f"{self._one(pr)}/requested_reviewers", token, {"reviewers": [person.login]})
        if status not in (200, 201):
            raise HostError(_message(body) or f"GitHub answered {status}")
        # A plan that allows one reviewer only says nothing about the others.
        if method == "POST" and person.id not in _ids(_dict(_json(body)).get("requested_reviewers")):
            raise HostError("GitHub didn't take the request")

    def _unask(self, token, pr, person):
        self._ask(token, pr, person, "DELETE")

    def _one(self, pr):
        return f"{self._repo()[1]}/pulls/{pr.number}"

    def create_pr(self, token, branch, base, title, body):
        _, repo = self._repo()
        status, answer = self._write("POST", f"{repo}/pulls", token, {"title": title, "head": branch, "base": base, "body": body})
        if status != 201:
            raise HostError(_message(answer) or f"GitHub could not open the pull request ({status})")
        return self._pr(_json(answer))

    def merge_pr(self, token, pr, title, message, head):
        _, repo = self._repo()
        status, answer = self._write("PUT", f"{repo}/pulls/{pr.number}/merge", token,
                                     {"merge_method": "squash", "commit_title": title, "commit_message": message, "sha": head})
        if status == 200:
            return
        if status == 409:  # the branch moved on since `head`
            raise NotMergeable(_message(answer) or "the branch changed while merging")
        self._refused(status, answer, "pull request")


class GitLab(Adapter):
    kind = "gitlab"
    MAY_NOT_MERGE_IS_401 = True

    def token_page(self, days):
        return f"{self.web}/-/user_settings/personal_access_tokens?" + urlencode({"name": "Docs editor", "scopes": "api,write_repository"}, quote_via=quote)

    def check(self, token):
        path = "/".join(self._path(2))
        status, _, body = self._call(f"{self.api}/user", token)
        if status != 200:
            raise HostError(f"GitLab /user answered {status}" + (": is upstream.api its API's address?" if status == 404 else ""))
        u = _json(body)
        uid, login = str(u.get("id", "")), _text(u.get("username"))
        if not uid.isdigit() or not login:
            raise HostError("GitLab returned no account id")
        email = _text(u.get("commit_email")) or f"{uid}-{login}@users.noreply.{self.netloc}"
        ident = Identity("gitlab", uid, login, _text(u.get("name"), login) or login, email)
        warnings = []
        about = {}
        status = 0
        if not isinstance(token, Bearer):
            status, _, body = self._call(f"{self.api}/personal_access_tokens/self", token)
        if status == 200:
            d = _json(body)
            scopes = set(d.get("scopes") or [])
            if scopes & {"sudo", "admin_mode"}:
                warnings.append("The token has admin scopes (sudo / admin_mode) that this app never needs.")
            ends = d.get("expires_at")
            about = {"expires": _time(ends) if ends else None, "expiry_told": "expires_at" in d and (not ends or _time(ends) is not None)}
            if about["expiry_told"] and not ends:
                warnings.append(NO_EXPIRY)
        status, _, body = self._call(f"{self.api}/projects/{quote(path, safe='')}", token)
        if status in (403, 404):
            return Check(ident, None, warnings, **about)
        if status != 200:
            raise HostError(f"GitLab project check answered {status}")
        p = _json(body)
        perms = p.get("permissions") or {}
        level = max((perms.get(k) or {}).get("access_level", 0) or 0 for k in ("project_access", "group_access"))
        role = "editor" if level >= 30 else "viewer" if level >= 20 or p.get("visibility") in ("public", "internal") else None
        return Check(ident, role, warnings, **about)

    BUSY = {"checking", "unchecked", "preparing", "approvals_syncing", "cannot_be_merged_recheck"}

    def _project(self):
        return f"{self.api}/projects/{quote('/'.join(self._path(2)), safe='')}"

    def _pr(self, d) -> PullRequest:
        if not isinstance(d, dict) or not str(d.get("iid", "")).isdigit():
            raise HostError("GitLab returned no merge request")
        st = d.get("state")
        state = "merged" if st == "merged" else "open" if st == "opened" else "closed"
        return PullRequest(str(d["iid"]), self._web(d.get("web_url")), state, _text(d.get("sha")))

    def find_pr(self, token, branch, base):
        q = f"state=opened&source_branch={quote(branch, safe='')}&target_branch={quote(base, safe='')}"
        status, _, body = self._call(f"{self._project()}/merge_requests?{q}", token)
        if status != 200:
            raise HostError(f"GitLab merge request list answered {status}")
        found = _json(body)
        return self._pr(found[0]) if isinstance(found, list) and found else None

    def _list_url(self, base, page):
        return f"{self._project()}/merge_requests?state=opened&target_branch={quote(base, safe='')}&per_page={self.PER_PAGE}&page={page}"

    def _ended_url(self, branch, base):
        return f"{self._project()}/merge_requests?state=all&source_branch={quote(branch, safe='')}&target_branch={quote(base, safe='')}"

    def _review(self, d, base):
        here = d.get("source_project_id")
        if not here or here != d.get("target_project_id") or d.get("target_branch") != base:
            return None
        who = _dict(d.get("author"))
        return Review(self._pr(d), _text(d.get("source_branch")), _text(d.get("title")), str(who.get("id", "")), _text(who.get("name")) or _text(who.get("username")), _names(d.get("reviewers")), _said(d.get("description")), turn=_text(d.get("updated_at")))

    def answers(self, token, review):
        """From its comments: GitLab writes there too who approved and who was asked, and an approval
        itself has no text."""
        status, _, body = self._call(f"{self._one(review.pr)}/notes?sort=desc&order_by=created_at&per_page={self.PER_PAGE}", token)
        if status != 200:
            raise HostError(f"GitLab's comments on a merge request answered {status}")
        found, out = _json(body), {}
        for d in sorted((d for d in found if isinstance(d, dict)) if isinstance(found, list) else (), key=lambda d: d.get("id") or 0):
            who, text = _dict(d.get("author")), d.get("body") if isinstance(d.get("body"), str) else ""
            uid, said = str(who.get("id", "")), _answer_in(text)
            if d.get("system"):
                if text.startswith("requested review from "):
                    for login in re.findall(r"@([\w.-]*\w)", text.split("removed review request")[0]):
                        if login in out:
                            out[login] = replace(out[login], again=True)
                said = {"approved this merge request": (True, "", ""), "requested changes": (False, "", "")}.get(text)
                if text == "unapproved this merge request":
                    out.pop(_text(who.get("username")), None)
            if said and uid:
                out[_text(who.get("username"))] = Answer(uid, _text(who.get("name")) or _text(who.get("username")), said[0], said[1], _time(d.get("created_at")) or 0, said[2])
        return list(out.values())

    def answer(self, token, pr, me, good, note, commit):
        # Not everybody may approve, and not a text that was changed meanwhile: the comment says it in any case.
        self._write("POST", f"{self._one(pr)}/{'approve' if good else 'unapprove'}", token, {"sha": commit} if good else {})
        status, body = self._write("POST", f"{self._one(pr)}/notes", token, {"body": _answer_text(good, note, commit)})
        if status not in (200, 201):
            raise HostError(_message(body) or f"GitLab didn't take the answer ({status})")

    def ask_again(self, token, pr, person):
        self.ask(token, pr, [], [person])
        if refused := self.ask(token, pr, [person], []):
            raise HostError(refused[person.id])

    def people(self, token):
        url = f"{self._project()}/members/all?per_page={self.PER_PAGE}&page="
        return [Person(str(d["id"]), _text(d.get("username")), _text(d.get("name")) or _text(d.get("username")))
                for d in self._pages(lambda page: f"{url}{page}", token, "members")
                if d.get("id") and d.get("username") and d.get("state", "active") == "active" and isinstance(d.get("access_level"), int) and d["access_level"] >= 30]

    CHANGE, WORDS, CLOSED, LONGEST = "PUT", "description", {"state_event": "close"}, 500000

    def ask(self, token, pr, add, drop):
        """(GitLab takes the whole list at once, and without a paid plan keeps the first of it.)"""
        now, gone = _ids(self._look(token, pr).get("reviewers")), {p.id for p in drop}
        want = [x for x in now if x not in gone] + [p.id for p in add if p.id not in now]
        if want == now:
            return {}
        try:
            kept = _ids(_dict(_json(self._change(token, pr, {"reviewer_ids": [int(x) for x in want] or [0]}))).get("reviewers"))
        except BadToken:
            raise
        except HostError as e:
            return {p.id: str(e) for p in add if p.id not in now}
        why = "without a paid plan, GitLab takes one reviewer" if len(kept) == 1 else "GitLab didn't take the request"
        return {p.id: why for p in add if p.id not in kept}

    def _one(self, pr):
        return f"{self._project()}/merge_requests/{pr.number}"

    def create_pr(self, token, branch, base, title, body):
        status, answer = self._write("POST", f"{self._project()}/merge_requests", token,
                                     {"source_branch": branch, "target_branch": base, "title": title, "description": body,
                                      "squash": True, "remove_source_branch": True})
        if status != 201:
            raise HostError(_message(answer) or f"GitLab could not open the merge request ({status})")
        return self._pr(_json(answer))

    def merge_pr(self, token, pr, title, message, head):
        url = f"{self._project()}/merge_requests/{pr.number}"
        for _ in range(10):  # a new merge request is checked for mergeability first
            status, _, body = self._call(url, token)
            if status != 200 or (_json(body).get("detailed_merge_status") or _json(body).get("merge_status")) not in self.BUSY:
                break
            self.sleep(self.WAIT)
        status, answer = self._write("PUT", f"{url}/merge", token,
                                     {"squash": True, "squash_commit_message": f"{title}\n\n{message}".strip(), "should_remove_source_branch": True, "sha": head})
        if status == 200:
            return
        if status in (406, 409, 422):
            raise NotMergeable(_message(answer) or "the merge request cannot be merged as it is")
        if status == 405:  # GitLab's answer for approvals, pipelines and draft merge requests
            raise NeedsReview(_message(answer) or "the merge request needs approval or a passing pipeline first")
        self._refused(status, answer, "merge request")


class Gitea(Adapter):
    kind = "gitea"

    def auth(self, token):
        return {"Authorization": f"{'Bearer' if isinstance(token, Bearer) else 'token'} {token}"}

    def git_username(self, identity):
        return identity.login

    def token_page(self, days):
        return f"{self.web}/user/settings/applications"

    def check(self, token):
        owner, repo = self._path(2)[:2]
        status, _, body = self._call(f"{self.api}/user", token)
        if status != 200:
            raise HostError(f"Gitea /user answered {status}" + (": is upstream.api its API's address?" if status == 404 else ""))
        u = _json(body)
        uid, login = str(u.get("id", "")), _text(u.get("login"))
        if not uid.isdigit() or not login:
            raise HostError("Gitea returned no account id")
        ident = Identity("gitea", uid, login, _text(u.get("full_name"), login) or login, f"{login}@noreply.{self.netloc}")
        status, _, body = self._call(f"{self.api}/repos/{quote(owner)}/{quote(repo)}", token)
        if status in (403, 404):
            return Check(ident, None, [])
        if status != 200:
            raise HostError(f"Gitea repository check answered {status}")
        perms = _json(body).get("permissions") or {}
        role = "editor" if perms.get("push") or perms.get("admin") else "viewer" if perms.get("pull") else None
        return Check(ident, role, [])

    def _repo(self):
        owner, repo = self._path(2)[:2]
        return f"{self.api}/repos/{quote(owner)}/{quote(repo)}"

    def _pr(self, d) -> PullRequest:
        if not isinstance(d, dict) or not str(d.get("number", "")).isdigit():
            raise HostError("Gitea returned no pull request")
        state = "merged" if d.get("merged") else "open" if d.get("state") == "open" else "closed"
        return PullRequest(str(d["number"]), self._web(d.get("html_url")), state, _text((d.get("head") or {}).get("sha")))

    def find_pr(self, token, branch, base):
        for page in range(1, 6):
            status, _, body = self._call(f"{self._repo()}/pulls?state=open&limit=50&page={page}", token)
            if status != 200:
                raise HostError(f"Gitea pull request list answered {status}")
            found = _json(body)
            if not isinstance(found, list) or not found:
                return None
            for d in found:
                if isinstance(d, dict) and (d.get("head") or {}).get("ref") == branch and (d.get("base") or {}).get("ref") == base:
                    return self._pr(d)
        return None

    PAGES, PER_PAGE, FULL_PAGES = 10, 50, False

    def _list_url(self, base, page):
        return f"{self._repo()}/pulls?state=open&limit={self.PER_PAGE}&page={page}"

    def _ended_url(self, branch, base):  # (it can't be asked for one branch: the latest ones will do)
        return f"{self._repo()}/pulls?state=closed&sort=recentupdate&limit={self.PER_PAGE}"

    def _named(self, d):
        head = _dict(d.get("head"))  # (once the branch is gone, `ref` is refs/pull/<n>/head)
        return {**d, "head": {**head, "ref": _text(head.get("label")) or head.get("ref")}}

    def _review(self, d, base):
        head, to = _dict(d.get("head")), _dict(d.get("base"))
        if not head.get("repo_id") or head.get("repo_id") != to.get("repo_id") or to.get("ref") != base:
            return None
        who = _dict(d.get("user"))
        return Review(self._pr(d), _text(head.get("ref")), _text(d.get("title")), str(who.get("id", "")), _text(who.get("full_name")) or _text(who.get("login")), _names(d.get("requested_reviewers")), _said(d.get("body")), turn=_text(d.get("updated_at")))

    def answers(self, token, review):
        url, out = f"{self._one(review.pr)}/reviews?limit={self.PER_PAGE}&page=", {}
        found = self._pages(lambda page: f"{url}{page}", token, "reviews")
        for d in sorted(found, key=lambda d: (_time(d.get("submitted_at")) or 0, d.get("id") or 0)):
            who, state = _dict(d.get("user")), d.get("state")
            uid, at = str(who.get("id", "")), _time(d.get("submitted_at")) or 0
            if state == "REQUEST_REVIEW" and uid in out:
                out[uid] = replace(out[uid], again=True)
            elif state in ("APPROVED", "REQUEST_CHANGES") and uid:
                if d.get("dismissed"):
                    out.pop(uid, None)
                else:
                    out[uid] = Answer(uid, _text(who.get("full_name")) or _text(who.get("login")), state == "APPROVED", _own(d.get("body")), at, _text(d.get("commit_id")))
        return list(out.values())

    def answer(self, token, pr, me, good, note, commit):
        status, body = self._write("POST", f"{self._one(pr)}/reviews", token, {"event": "APPROVED" if good else "REQUEST_CHANGES", "body": note if good else note or CHANGES, "commit_id": commit})
        if status not in (200, 201):
            raise HostError(_message(body) or f"Gitea didn't take the answer ({status})")

    def people(self, token):
        status, _, body = self._call(f"{self._repo()}/reviewers", token)
        if status != 200:
            raise HostError(f"Gitea's list of reviewers answered {status}")
        found = _json(body)
        return [Person(str(d["id"]), _text(d.get("login")), _text(d.get("full_name")) or _text(d.get("login")))
                for d in (found if isinstance(found, list) else []) if isinstance(d, dict) and d.get("id") and d.get("login")]

    def _ask(self, token, pr, person, method="POST"):
        status, body = self._write(method, f"{self._one(pr)}/requested_reviewers", token, {"reviewers": [person.login]})
        if status not in (200, 201, 204):
            raise HostError(_message(body) or f"Gitea answered {status}")

    def _unask(self, token, pr, person):
        self._ask(token, pr, person, "DELETE")

    def _one(self, pr):
        return f"{self._repo()}/pulls/{pr.number}"

    def create_pr(self, token, branch, base, title, body):
        status, answer = self._write("POST", f"{self._repo()}/pulls", token, {"head": branch, "base": base, "title": title, "body": body})
        if status != 201:
            raise HostError(_message(answer) or f"Gitea could not open the pull request ({status})")
        return self._pr(_json(answer))

    def merge_pr(self, token, pr, title, message, head):
        status, answer = self._write("POST", f"{self._repo()}/pulls/{pr.number}/merge", token,
                                     {"Do": "squash", "MergeTitleField": title, "MergeMessageField": message,
                                      "head_commit_id": head, "delete_branch_after_merge": True})
        if status == 200:
            return
        if status == 409:
            raise NotMergeable(_message(answer) or "the pull request conflicts with the base branch")
        self._refused(status, answer, "pull request")


class Azure(Adapter):
    """Azure DevOps Services: https://dev.azure.com/{org}/{project}/_git/{repo}. Personal access
    tokens, and tokens of Microsoft Entra ID (which git sends as a password too, as Git Credential
    Manager does). Who somebody is comes from the organisation itself: the profile service on another
    host refuses tokens made for one organisation, and those with the right Code only."""

    kind = "azure"
    ANONYMOUS = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"  # everybody who isn't logged in, where projects are public
    GIT_NAMESPACE = "2e9eb7ed-3c0a-47d4-87c1-0ffdcd5b4d33"  # Git Repositories security namespace
    CONTRIBUTE = 4  # GenericContribute: push

    def auth(self, token):
        if isinstance(token, Bearer):
            return {"Authorization": f"Bearer {token}"}
        return {"Authorization": "Basic " + base64.b64encode(b":" + token.encode()).decode()}

    def git_username(self, identity):
        return "pat"

    def token_page(self, days):
        return f"https://{self.netloc}/{quote(self._path(4)[0])}/_usersSettings/tokens"

    def check(self, token):
        org, project, repo = self._parts()
        status, _, body = self._call(f"{self.api}/{quote(org)}/_apis/connectionData?api-version=7.1-preview.1", token)
        if status in (203, 302):  # Azure answers an invalid PAT with a sign-in page
            raise BadToken("the host rejected the token")
        if status != 200:
            raise HostError(f"Azure DevOps answered {status} when asked who this is")
        u = _json(body).get("authenticatedUser")
        u = u if isinstance(u, dict) else {}
        uid = _text(u.get("id"))
        if uid.lower() == self.ANONYMOUS or _text(u.get("descriptor")).lower().startswith("system:"):
            raise BadToken("the host rejected the token")
        if not re.fullmatch(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", uid) or not uid.strip("0-"):  # all zeros: nobody
            raise HostError("Azure DevOps returned no account id")
        account = u.get("properties")
        account = account.get("Account") if isinstance(account, dict) else None
        account = _text(account.get("$value")) if isinstance(account, dict) else ""  # the address they log in with
        name = _text(u.get("customDisplayName")) or _text(u.get("providerDisplayName")) or account or uid
        ident = Identity("azure", uid.lower(), account or uid, name, account if "@" in account else f"{uid}@users.noreply.dev.azure.com")
        status, _, body = self._call(f"{self.api}/{quote(org)}/{quote(project)}/_apis/git/repositories/{quote(repo)}?api-version=7.1", token)
        if status in (203, 403, 404):
            return Check(ident, None, [])
        if status != 200:
            raise HostError(f"Azure DevOps repository check answered {status}")
        r = _json(body)
        repo_id, project_id = _text(r.get("id")), _text((r.get("project") or {}).get("id"))
        if not repo_id or not project_id:
            raise HostError("Azure DevOps returned no repository id")
        tok = quote(f"repoV2/{project_id}/{repo_id}", safe="")
        try:
            status, _, body = self._call(f"{self.api}/{quote(org)}/_apis/permissions/{self.GIT_NAMESPACE}/{self.CONTRIBUTE}?tokens={tok}&alwaysAllowAdministrators=true&api-version=7.1", token)
        except BadToken:
            # It was good for the two questions before, so it isn't the login that is refused.
            raise HostError(f"Azure DevOps doesn't let this {'app' if isinstance(token, Bearer) else 'token'} ask whether you may push: does it have the permission Code (read and write)?") from None
        if status not in (200, 203, 403, 404):  # an outage is no answer, and not the answer "may not push"
            raise HostError(f"Azure DevOps permission check answered {status}")
        can_push = status == 200 and (_json(body).get("value") or [False])[0] is True
        return Check(ident, "editor" if can_push else "viewer", [])

    def no_access(self):
        return ("Azure DevOps shows your account no access to the repository. Did you sign in with the account you use there? "
                "Otherwise ask the administrator for access"), ""

    def _parts(self):
        parts = self._path(4)
        if parts[2] != "_git":
            raise HostError("Azure DevOps URLs look like https://dev.azure.com/org/project/_git/repo")
        return parts[0], parts[1], parts[3]

    def _prs(self):
        org, project, repo = self._parts()
        return f"{self.api}/{quote(org)}/{quote(project)}/_apis/git/repositories/{quote(repo)}/pullrequests"

    def _pr(self, d) -> PullRequest:
        if not isinstance(d, dict) or not str(d.get("pullRequestId", "")).isdigit():
            raise HostError("Azure DevOps returned no pull request")
        st = d.get("status")
        state = "merged" if st == "completed" else "open" if st == "active" else "closed"
        # The API gives no web link; the page lives under the upstream URL itself.
        url = self._web(self.upstream.removesuffix("/").removesuffix(".git") + f"/pullrequest/{d['pullRequestId']}")
        return PullRequest(str(d["pullRequestId"]), url, state, _text((d.get("lastMergeSourceCommit") or {}).get("commitId")))

    def find_pr(self, token, branch, base):
        q = (f"searchCriteria.sourceRefName={quote('refs/heads/' + branch, safe='')}&searchCriteria.targetRefName={quote('refs/heads/' + base, safe='')}"
             "&searchCriteria.status=active&api-version=7.1")
        status, _, body = self._call(f"{self._prs()}?{q}", token)
        if status != 200:
            raise HostError(f"Azure DevOps pull request list answered {status}")
        found = _json(body).get("value") or []
        return self._pr(found[0]) if found else None

    def _list_url(self, base, page):
        return (f"{self._prs()}?searchCriteria.targetRefName={quote('refs/heads/' + base, safe='')}&searchCriteria.status=active"
                f"&$top={self.PER_PAGE}&$skip={(page - 1) * self.PER_PAGE}&api-version=7.1")

    def _ended_url(self, branch, base):
        return (f"{self._prs()}?searchCriteria.sourceRefName={quote('refs/heads/' + branch, safe='')}&searchCriteria.targetRefName={quote('refs/heads/' + base, safe='')}"
                "&searchCriteria.status=all&api-version=7.1")

    def _review(self, d, base):
        ref = _text(d.get("sourceRefName"))
        if d.get("forkSource") or not ref.startswith("refs/heads/") or d.get("targetRefName") != f"refs/heads/{base}":
            return None
        who = _dict(d.get("createdBy"))
        reviewers = d.get("reviewers") if isinstance(d.get("reviewers"), list) else []
        votes = {_text(x.get("id")).lower(): (_text(x.get("displayName")), x["vote"]) for x in map(_dict, reviewers) if x.get("vote") and isinstance(x["vote"], int) and not x.get("isContainer")}  # (a group's vote is that of somebody in it)
        return Review(self._pr(d), ref.removeprefix("refs/heads/"), _text(d.get("title")), _text(who.get("id")).lower(), _text(who.get("displayName")), _names(reviewers), _said(d.get("description")), turn=repr(sorted(votes.items())), votes=votes)

    def answers(self, token, review):
        """The votes count; what was said with one is in a comment."""
        said = {}
        if review.votes:
            status, _, body = self._call(self._one(review.pr).replace("?", "/threads?", 1), token)
            if status != 200:
                raise HostError(f"Azure DevOps answered {status} to the comments on a pull request")
            found = _dict(_json(body)).get("value")
            for thread in map(_dict, found if isinstance(found, list) else []):
                for c in map(_dict, thread["comments"] if isinstance(thread.get("comments"), list) else []):
                    uid, at, text = _text(_dict(c.get("author")).get("id")).lower(), _time(c.get("publishedDate")) or 0, _answer_in(c.get("content"))
                    if text and not c.get("isDeleted") and at >= said.get(uid, (0,))[0]:
                        said[uid] = (at, *text)
        out = []
        for uid, (name, vote) in review.votes.items():
            at, good, note, commit = said.get(uid, (0, vote > 0, "", ""))
            out.append(Answer(uid, name, vote > 0, *((note, at, commit) if good == (vote > 0) else ())))
        return out

    def answer(self, token, pr, me, good, note, commit):
        was = next((x for x in self._look(token, pr).get("reviewers") or [] if str(_dict(x).get("id")).lower() == me), {})
        status, body = self._write("PUT", self._one(pr).replace("?", f"/reviewers/{quote(me)}?", 1), token,
                                   {"id": me, "vote": 10 if good else -5, **({"isRequired": True} if was.get("isRequired") else {})})
        if status not in (200, 201):
            raise HostError(_message(body) or f"Azure DevOps didn't take the answer ({status})")
        # Closed: where a policy wants every comment to be settled, the vote is what counts.
        status, body = self._write("POST", self._one(pr).replace("?", "/threads?", 1), token,
                                   {"comments": [{"parentCommentId": 0, "content": _answer_text(good, note, commit), "commentType": 1}], "status": 4})
        if status not in (200, 201):
            raise HostError(_message(body) or f"Azure DevOps took the vote, and not what you wrote with it ({status})")

    def ask_again(self, token, pr, person):
        if person.id not in _ids(self._look(token, pr).get("reviewers")):
            self._ask(token, pr, person)
            return
        status, body = self._write("PATCH", self._one(pr).replace("?", "/reviewers?", 1), token, [{"id": person.id, "vote": 0}])
        if status not in (200, 204):
            raise HostError(_message(body) or f"Azure DevOps answered {status}")

    ALL_PEOPLE = False

    MAX_LOOKS = 20  # requests for one list of the project's people

    def people(self, token):
        """Who is in the project's teams, and who took part in the latest pull requests (somebody can be in
        the project through a group, without a team). The teams take the right Project and Team (read);
        without it the last list somebody could get is used, if any."""
        try:
            self._in_teams = self._teams(token)
        except (HostError, ValueError) as e:  # (BadToken too: 401 is also what it says to a missing right)
            log.info("the project's teams could not be read, so the list has who took part in pull requests: %s", e)
        out = {p.id: p for p in self._in_teams}
        for p in self._took_part(token):
            out.setdefault(p.id, p)
        return list(out.values())

    _in_teams: list[Person] = []

    @staticmethod
    def _person(who) -> Person | None:
        who = _dict(who)
        uid, name = _text(who.get("id")).lower(), _text(who.get("displayName"))
        ok = re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", uid) and name and not who.get("isContainer") and not who.get("inactive")  # (a container: a team or group)
        return Person(uid, _text(who.get("uniqueName")), name) if ok else None

    def _teams(self, token) -> list[Person]:
        org, project, _ = self._parts()
        base, looks = f"{self.api}/{quote(org)}/_apis/projects/{quote(project)}/teams", 0

        def pages(url):
            nonlocal looks
            for page in range(self.MAX_LOOKS):
                if looks >= self.MAX_LOOKS:
                    return
                looks += 1
                status, _, body = self._call(f"{url}?$top={self.PER_PAGE}&$skip={page * self.PER_PAGE}&api-version=7.1", token)
                if status != 200:  # (203, 302: a page to sign in)
                    raise HostError(f"Azure DevOps answered {status} to who is in the project; does the login have the permission Project and Team (read)?")
                found = _dict(_json(body)).get("value")
                found = [x for x in found if isinstance(x, dict)] if isinstance(found, list) else []
                yield from found
                if len(found) < self.PER_PAGE:
                    return
        out = {}
        for team in list(pages(base)):
            if _text(team.get("id")):
                for member in pages(f"{base}/{quote(team['id'], safe='')}/members"):
                    if p := self._person(member.get("identity")):
                        out[p.id] = p
        return list(out.values())

    def _took_part(self, token) -> list[Person]:
        status, _, body = self._call(f"{self._prs()}?searchCriteria.status=all&$top={self.PER_PAGE}&api-version=7.1", token)
        if status != 200:
            raise HostError(f"Azure DevOps pull request list answered {status}")
        found = _dict(_json(body)).get("value")
        out = {}
        for d in found if isinstance(found, list) else []:
            reviewers = _dict(d).get("reviewers")
            for who in (_dict(d).get("createdBy"), *(reviewers if isinstance(reviewers, list) else [])):
                if p := self._person(who):
                    out.setdefault(p.id, p)
        return list(out.values())

    CLOSED, WORDS, LONGEST = {"status": "abandoned"}, "description", 4000

    def _ask(self, token, pr, person):
        if person.id in _ids(self._look(token, pr).get("reviewers")):
            return  # asking again would take back what they said
        url = self._one(pr).replace("?", f"/reviewers/{quote(person.id)}?", 1)
        status, body = self._write("PUT", url, token, {"id": person.id, "vote": 0})
        if status not in (200, 201):
            raise HostError(_message(body) or f"Azure DevOps answered {status}")

    def _unask(self, token, pr, person):
        status, body = self._write("DELETE", self._one(pr).replace("?", f"/reviewers/{quote(person.id)}?", 1), token, None)
        if status not in (200, 204):
            raise HostError(_message(body) or f"Azure DevOps answered {status}")

    def _one(self, pr):
        return f"{self._prs()}/{pr.number}?api-version=7.1"

    def create_pr(self, token, branch, base, title, body):
        status, answer = self._write("POST", f"{self._prs()}?api-version=7.1", token,
                                     {"sourceRefName": f"refs/heads/{branch}", "targetRefName": f"refs/heads/{base}", "title": title, "description": body[:4000]})
        if status not in (200, 201):
            raise HostError(_message(answer) or f"Azure DevOps could not open the pull request ({status})")
        return self._pr(_json(answer))

    def merge_pr(self, token, pr, title, message, head):
        url = f"{self._prs()}/{pr.number}?api-version=7.1"
        status, answer = self._write("PATCH", url, token, {
            "status": "completed", "lastMergeSourceCommit": {"commitId": head},
            "completionOptions": {"mergeStrategy": "squash", "deleteSourceBranch": True, "mergeCommitMessage": f"{title}\n\n{message}".strip()}})
        if status != 200:
            if status == 409:
                raise NotMergeable(_message(answer) or "the pull request changed while completing it")
            self._refused(status, answer, "pull request")
        for _ in range(15):  # completing runs in the background
            status, _, body = self._call(url, token)
            d = _json(body) if status == 200 else {}
            if d.get("status") == "completed":
                return
            if d.get("mergeStatus") in ("conflicts", "failure"):
                raise NotMergeable("the pull request conflicts with the base branch")
            if d.get("mergeStatus") == "rejectedByPolicy":
                raise NeedsReview("the branch policies ask for more before this can be merged")
            self.sleep(self.WAIT)
        raise NeedsReview("Azure DevOps did not complete the pull request; it is waiting for its policies")


ADAPTERS = {a.kind: a for a in (GitHub, GitLab, Gitea, Azure)}


def adapter_for(cfg, get=http_get, send=None) -> Adapter | None:
    cls = ADAPTERS.get(cfg.kind)
    return cls(cfg.api_url, cfg.upstream_url, get, send) if cls else None
