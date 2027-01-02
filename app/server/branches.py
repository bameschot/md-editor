"""Which branches an editor may open, for the branch menu and for opening one (UserRepo.open).

On a server: main, your own draft, the drafts that were sent for review (an open pull request says
so, whoever opened it, or asks.py in a repository this server hosts), and the ordinary branches of the repository. Somebody's draft that was not
sent is theirs alone: it is never listed, and asking for it by name gets the same answer as a name
that doesn't exist. In your own checkout: the branches it has, and those of its remote; there too,
without the drafts of others, which their editors push there as backups.

What a branch changed is worked out once per commit of it and of main, for everyone together.
"""

import logging
import math
import re
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from . import asks, gitdiff, util
from .asks import ASKED, WITHDRAWN, Asks
from .gitrun import GitError
from .hosts import Answer, BadToken, HostError, Person, Review

log = logging.getLogger("docs-editor")

# The name of a draft: docs/<who>/<day>, on a server and in a checkout (gitcore.branch_slug).
DRAFT = re.compile(r"docs/[^/]+/\d{4}-\d\d-\d\d(-\d+)?")
OURS = "docs-editor/"  # what the server itself puts up for a moment (users.py)
MAX_LISTED = 200  # branches in one answer, the newest first
MAX_PAGES = 200  # changed pages named for each
ASK_EVERY = 60  # seconds the host's list of open pull requests is good for
ASK_AGAIN = 15  # the same when somebody looks for what is new
CHANGES_CACHE = 2000
MAX_REVIEWS = 100  # drafts in review in one answer
FEW_PAGES = 6  # changed pages named for each of them; all (MAX_PAGES) when it is about one


class Branches:
    def __init__(self, cfg, git, local_git, mirror, auth):
        self.cfg = cfg
        self.git = git
        self.local_git = local_git
        self.mirror = mirror
        self.auth = auth
        self._lock = threading.Lock()
        self._asking = threading.Lock()  # one request for the list at a time: the others get its answer
        self._reviews = (0.0, {}, "")  # (when, {branch: Review}, what went wrong)
        self._version = 0  # of that list
        self._looked = 0.0  # when look() last was
        self._refs = (None, {})  # (the mirror's state, its branches)
        self._changed: OrderedDict = OrderedDict()  # (main, commit) -> the paths changed
        self._files: OrderedDict = OrderedDict()  # (main, commit) -> files()
        self._ended: OrderedDict = OrderedDict()  # branch -> (when asked, state(), over())
        self._waits = (None, {})  # (state(), {account: the branches that wait for them})
        self.asks = Asks()

    # ---- what there is ---------------------------------------------------------------------------

    def _read_refs(self, g, loc: dict, *under) -> dict:
        """{ref: {tip, at, name}}"""
        out = {}
        p = g.run(["for-each-ref", "--sort=-committerdate", "--format=%(refname)%00%(objectname)%00%(committerdate:unix)%00%(authorname)%00%(symref)", *under], **loc)
        for line in p.stdout.decode("utf-8", "replace").splitlines():
            f = line.split("\0")
            if len(f) == 5 and not f[4]:  # (not origin/HEAD)
                out[f[0]] = {"tip": f[1], "at": int(f[2] or 0), "name": f[3]}
        return out

    def _upstream(self) -> dict:
        """The mirror's branches: {name: …}, newest first."""
        moved = self.mirror.moved
        was = self._refs
        if was[0] == moved:
            return was[1]
        refs = {ref.removeprefix("refs/heads/"): x for ref, x in self._read_refs(self.git, {"git_dir": self.mirror.dir}, "refs/heads").items()}
        self._refs = (moved, refs)
        return refs

    def reviews(self, account: str, within: float = ASK_EVERY) -> tuple[dict, str]:
        """({branch: Review} of the open pull requests, what went wrong when it was last asked). One
        answer for everyone: whoever is here as an editor may see them all on the host."""
        adapter = self.auth.adapter
        if self.cfg.kind == "hosted" and self.cfg.mode != "local":
            asked = ((name, self.asked(x["tip"])) for name, x in self._upstream().items() if DRAFT.fullmatch(name))
            return {name: Review(None, name, a.title, "", a.by, {}, answers=a.answers) for name, a in asked if a}, ""
        if not adapter or self.cfg.mode == "local":
            return {}, ""
        if util.now() - self._reviews[0] < within:
            return self._reviews[1:]
        with self._asking:
            if util.now() - self._reviews[0] < within:
                return self._reviews[1:]
            live = self.auth.live_token(account)
            if not live:
                return self._reviews[1], "you are not logged in at the host"
            try:
                found = {r.branch: r for r in reversed(adapter.open_prs(live[0], self.cfg.branch)) if r.pr.state == "open"}
                self._read_answers(adapter, live[0], found)
                self._version += found != self._reviews[1]
                self._reviews = (util.now(), found, "")
            except BadToken:  # this person's, which the next fetch deals with: no answer about the list
                return self._reviews[1], "your login at the host is over"
            except HostError as e:  # as it was, until it can be asked again
                log.warning("the open pull requests could not be listed: %s", e)
                self._reviews = (util.now() - ASK_EVERY + ASK_AGAIN, self._reviews[1], str(e))
            return self._reviews[1:]

    def _read_answers(self, adapter, token: str, found: dict) -> None:
        """What was answered to those pull requests, asked for where something happened since the last time."""
        was = self._reviews[1]

        def read(r):
            old = was.get(r.branch)
            same = old and old.pr.number == r.pr.number
            if same and r.turn and old.turn == r.turn:
                r.answers = old.answers
                return
            try:
                r.answers = tuple(sorted((a for a in adapter.answers(token, r) if a.who != r.author_id), key=lambda a: (a.at, a.who)))
            except (HostError, NotImplementedError) as e:
                log.warning("the answers to pull request %s could not be read: %s", r.pr.number, e)
                r.answers, r.turn = old.answers if same else (), ""

        with ThreadPoolExecutor(8, thread_name_prefix="answers") as pool:
            list(pool.map(read, list(found.values())[-MAX_REVIEWS:]))

    def due(self) -> bool:
        """Whether it is time to look() again."""
        if self.auth.adapter:
            return util.now() - self._reviews[0] >= ASK_EVERY and util.now() - self._looked >= ASK_AGAIN
        return self.cfg.workers > 1 and util.now() - self._looked >= ASK_EVERY

    def look(self, r) -> None:
        """What is in review now, for everyone who is here (GitService.tick), asked as the person of `r`."""
        self._looked = util.now()
        reviews = self.reviews(r.account)[0]
        # (Another worker put it there, or the pull request is of a branch that isn't known here yet.)
        if not self.auth.adapter or any(name not in self._upstream() for name in reviews):
            r.look_upstream()

    def state(self) -> tuple:
        """Another one when something may be in review that was not, or not any more."""
        return self.mirror.moved, self._version

    def waiting(self, r) -> int:
        """How many drafts wait for this person's review, as far as is known: the host isn't asked for it."""
        key = self.state()
        if self._waits[0] != key:
            waits, reviews = {}, self.reviews(r.account, math.inf)[0]
            refs = self._upstream() if reviews else {}
            for name, review in reviews.items():
                for account in self._waits_for(review, refs[name]["tip"]) if name in refs else ():
                    waits.setdefault(account, set()).add(name)
            self._waits = (key, waits)
        return sum(not r.on_bundle(name) for name in self._waits[1].get(r.account, ()))

    def _asked(self, review: Review, tip: str) -> dict:
        """{account: name} of those who were asked: the host's reviewers, and whom the request on the
        branch names (asks.py: everyone where there is no host, or those whom it refused)."""
        ask = self.asked(tip)
        return {f"{self.cfg.kind}-{x}": name for x, name in review.asked.items()} | dict(ask.people if ask else [])

    def _waits_for(self, review: Review, tip: str) -> set:
        """Those of them who didn't answer yet, or were asked again after they did."""
        ask, done = self.asked(tip), {self._account(a.who): a for a in review.answers}
        again = ask.again if ask and review.pr else {}  # (on a host its answers and that request are in two places)
        return {x for x in self._asked(review, tip) if x not in done or done[x].again or again.get(x, 0) > done[x].at}

    def _account(self, who: str) -> str:
        return f"{self.cfg.kind}-{who}" if self.auth.adapter else who

    def said(self, answers: tuple, g, loc: dict, main: str | None, tip: str) -> list[dict]:
        """The answers for the pages: [{account, name, good, note, at, again, changed}]. `changed`: the draft
        is another one than they had before them (what was only commented is no change)."""
        names = self._people()
        return [{"account": self._account(a.who), "name": names.get(self._account(a.who)) or a.name, "good": a.good, "note": a.note, "at": a.at, "again": a.again,
                 "changed": self._moved_on(g, loc, main, a.commit, tip)} for a in answers]

    def _moved_on(self, g, loc: dict, main: str | None, was: str, tip: str) -> bool:
        if not was or was == tip:
            return False
        key = ("since", main, was, tip)
        with self._lock:
            hit = self._changed.get(key)
        if hit is not None:
            return bool(hit)
        if g.run(["cat-file", "-e", f"{was}^{{commit}}"], check=False, **loc).returncode != 0:  # not here yet
            return False
        # Of what the draft changes, then or now: what others published meanwhile and came in with main is not its.
        own = set(self.changed(g, loc, main, was)) | set(self.changed(g, loc, main, tip))

        def run(args, **kw):
            return g.run(args, **loc, **kw)
        other = own & set(run(["diff", "--name-only", "-z", "--no-renames", was, tip]).stdout.decode("utf-8", "replace").split("\0"))
        found = sorted(other - set(gitdiff.talk(run, was, tip))) if other else []
        with self._lock:
            self._changed[key] = found
        return bool(found)

    def answers_to(self, r, branch: str, tip: str) -> list[dict]:
        """What was said about this person's own draft, as far as is known; `tip`: its newest commit in their copy."""
        found = self.answers(branch)
        return self.said(found, r.git, {"cwd": r.work}, (self._upstream().get(self.cfg.branch) or {}).get("tip"), tip) if found else []

    def answers(self, branch: str) -> tuple:
        """Those to one draft, as far as is known: no host is asked."""
        if self.auth.adapter:
            review = self._reviews[1].get(branch)
            return review.answers if review else ()
        ref = self._upstream().get(branch)
        ask = self.asked(ref["tip"]) if ref else None
        return ask.answers if ask else ()

    def holds(self, branch: str, commit) -> bool:
        """Whether `commit` is one of that branch, as it is upstream."""
        ref = self._upstream().get(branch)
        return bool(ref) and isinstance(commit, str) and bool(re.fullmatch(r"[0-9a-f]{40,64}", commit)) and self._run(["merge-base", "--is-ancestor", commit, ref["tip"]], check=False).returncode == 0

    def answered(self, branch: str, answer: Answer) -> None:
        """An answer was given here: known at once, and the host is asked again soon."""
        with self._asking:
            when, reviews, error = self._reviews
            if review := reviews.get(branch):
                mine = replace(review, turn="", asked={k: v for k, v in review.asked.items() if k != answer.who},
                               answers=(*(a for a in review.answers if a.who != answer.who), answer))
                self._reviews = (when, {**reviews, branch: mine}, error)
                self._version += 1

    def asked_again(self, branch: str, who: list[Person]) -> None:
        """These were asked just now to look again: known at once, like an answer."""
        with self._asking:
            when, reviews, error = self._reviews
            if (review := reviews.get(branch)) and who:
                ids = {p.id for p in who}
                mine = replace(review, turn="", asked={**review.asked, **{p.id: p.name for p in who}},
                               answers=tuple(replace(a, again=True) if a.who in ids else a for a in review.answers))
                self._reviews = (when, {**reviews, branch: mine}, error)
                self._version += 1

    def asked(self, tip: str):
        """The request for a review that stands at a commit of the mirror (asks.Ask), or None."""
        ask = self.asks.newest(self.git, {"git_dir": self.mirror.dir}, (self._upstream().get(self.cfg.branch) or {}).get("tip"), tip)
        return ask if ask and ask.state == ASKED else None

    def withdrawn(self, name: str) -> bool:
        """In a repository this server hosts: whether a draft was taken back from review, not published."""
        refs = self._upstream()
        ask = self.asks.newest(self.git, {"git_dir": self.mirror.dir}, (refs.get(self.cfg.branch) or {}).get("tip"), refs[name]["tip"]) if name in refs else None
        return bool(ask) and ask.state == WITHDRAWN

    def over(self, r, name: str) -> dict | None:
        """What became of a draft that was in review, for who has the link to it: {how: "published" or
        "withdrawn", title, person, at}. None for any other name, and so for a draft that was never sent."""
        if len(name) > 250:
            return None
        key, now = self.state(), util.now()
        with self._lock:
            hit = self._ended.get(name)
        if hit and hit[1] == key and now - hit[0] < ASK_EVERY:
            return hit[2]
        try:
            found = self._over_there(r, name) if self.auth.adapter else self._over_here(name)
        except HostError as e:  # (BadToken too: the next fetch deals with it)
            log.warning("whether %s was merged could not be asked: %s", name, e)
            return None
        with self._lock:
            self._ended[name] = (now, key, found)
            while len(self._ended) > CHANGES_CACHE:
                self._ended.popitem(last=False)
        return found

    def _over_there(self, r, name: str) -> dict | None:
        live = self.auth.live_token(r.account)
        review = self.auth.adapter.ended_pr(live[0], name, self.cfg.branch) if live else None
        if not review:
            return None
        who = self._people().get(f"{self.cfg.kind}-{review.author_id}") or review.author
        return {"how": "published" if review.pr.state == "merged" else "withdrawn", "title": review.title, "person": who, "at": review.ended}

    def _over_here(self, name: str) -> dict | None:
        refs, line = self._upstream(), asks.published(name)
        if not DRAFT.fullmatch(name) or self.cfg.branch not in refs:
            return None
        if self.withdrawn(name):
            return {"how": "withdrawn", "title": "", "person": refs[name]["name"], "at": refs[name]["at"]}
        p = self._run(["log", "-n", "20", "-F", f"--grep={line}", "--format=%ct%x00%an%x00%s%x00%B%x01", refs[self.cfg.branch]["tip"], "--"], check=False)
        for c in p.stdout.decode("utf-8", "replace").split("\x01") if p.returncode == 0 else []:
            f = c.strip("\n").split("\0", 3)
            if len(f) == 4 and line in f[3].split("\n"):  # (docs/…-2 begins the same)
                return {"how": "published", "title": f[2][:200], "person": f[1][:200], "at": int(f[0] or 0)}
        return None

    def news(self) -> None:
        """A pull request was opened, merged or closed from here: the list is asked for again."""
        self._reviews, self._looked = (0.0, *self._reviews[1:]), 0.0

    def changed(self, g, loc: dict, main: str | None, tip: str) -> list[str]:
        """The paths a commit's branch changed since it left main."""
        if not main or main == tip:
            return []
        key = (main, tip)
        with self._lock:
            hit = self._changed.get(key)
            if hit is not None:
                self._changed.move_to_end(key)
                return hit
        p = g.run(["diff", "--name-only", "-z", "--no-renames", f"{main}...{tip}"], check=False, **loc)
        found = [x for x in p.stdout.decode("utf-8", "replace").split("\0") if x] if p.returncode == 0 else []  # (nothing in common with main)
        with self._lock:
            self._changed[key] = found
            while len(self._changed) > CHANGES_CACHE:
                self._changed.popitem(last=False)
        return found

    # ---- what one person may open ------------------------------------------------------------------

    def _entry(self, r, name: str, ref: dict, reviews: dict) -> dict | None:
        """A branch upstream as this person sees it, None when it is not for them."""
        review, own = reviews.get(name), r.on_bundle(name)
        out = {"id": name, "branch": name, "kind": "branch", "title": name, "person": ref["name"], "at": ref["at"], "tip": ref["tip"],
               "mine": own, "waiting": False, "pr": None, "review": bool(review), "note": "", "readonly": True}
        if name.startswith(OURS):
            return None
        if review:
            author = f"{self.cfg.kind}-{review.author_id}"
            ask = self.asked(ref["tip"])
            out["note"] = review.text or (ask.note if ask else "")
            names = self._people()
            out.update(kind="review", title=review.title or name, person=names.get(author) or review.author or ref["name"], mine=own or author == r.account,
                       waiting=r.account in self._waits_for(review, ref["tip"]) and not own, pr=review.pr and {"number": review.pr.number, "url": review.pr.url})
            out.update(readonly=own, guest=not own)  # whoever may write can help with it (UserRepo.guest)
        elif own:
            out.update(kind="draft", title="An earlier draft of yours")
        elif DRAFT.fullmatch(name):
            return None
        return out

    def _people(self) -> dict:
        return {u.account: u.name for u in self.mirror.remembered()}

    def find(self, r, name) -> dict | None:
        """The one named `name`, if there is one that this person may open."""
        if not isinstance(name, str) or not name:
            return None
        if r.local:
            return next((x for x in self._local(r) if x["id"] == name), None)
        ref = self._upstream().get(name)
        if not ref:
            return None
        if name == self.cfg.branch:
            return self._main(ref)
        return self._entry(r, name, ref, self.reviews(r.account)[0])

    def unsure(self, r, name: str) -> bool:
        """Whether find() said no only because the host couldn't say what is in review."""
        return not r.local and name in self._upstream() and bool(self.reviews(r.account)[1])

    def _main(self, ref: dict | None) -> dict:
        ref = ref or {"name": "", "at": 0, "tip": None}
        return {"id": self.cfg.branch, "branch": self.cfg.branch, "kind": "main", "title": self.cfg.branch, "person": "", "at": ref["at"], "tip": ref["tip"],
                "mine": False, "waiting": False, "pr": None, "review": False, "note": "", "readonly": True}

    def _home(self, r, refs: dict, reviews: dict) -> dict | None:
        """This person's own draft, when there is one."""
        draft = r.draft()
        if not draft:
            return None
        review, ref = reviews.get(draft), refs.get(draft)
        known = r.drafts.get(draft) or {}
        pr, ask = known.get("pr"), known.get("asked")  # (the host may not have been asked since)
        if review and review.pr:
            pr = review.pr.to_json()
        return {"id": "", "branch": draft, "kind": "draft", "title": review.title if review else (pr or ask or {}).get("title") or "", "person": "", "at": ref["at"] if ref else 0, "tip": r.draft_head(),
                "mine": True, "waiting": False, "pr": pr and {"number": pr["number"], "url": pr.get("url", "")}, "review": bool(review or pr or ask), "note": "", "readonly": False}

    def _local(self, r) -> list[dict]:
        loc, main = {"cwd": r.work}, r.base_branch()
        refs = self._read_refs(self.local_git, loc, "refs/heads", "refs/remotes/origin")
        out, seen = [], set()
        for ref, x in refs.items():
            if ref.startswith("refs/heads/"):
                seen.add(ref.removeprefix("refs/heads/"))
        for ref, x in refs.items():
            far = ref.startswith("refs/remotes/")
            name = ref.removeprefix("refs/remotes/origin/" if far else "refs/heads/")
            own = r.on_bundle(name)
            if far and (name in seen or DRAFT.fullmatch(name) or name.startswith(OURS)):
                continue
            out.append({"id": name, "branch": name, "kind": "main" if name == main else "draft" if own else "branch", "title": "" if own else name, "person": x["name"],
                        "at": x["at"], "tip": x["tip"], "mine": own, "waiting": False, "pr": None, "review": False, "note": "", "readonly": False, "far": far})
        return out

    def listing(self, r, q: str = "", fresh: bool = False) -> dict:
        """What the menu shows: {branches, more, error, now}. `q`: only those with these words in their
        name, title or person (the page looks through the changed pages itself). `fresh`: ask upstream first."""
        error = ""
        if fresh:
            r.look_upstream()
        if r.local:
            g, loc = self.local_git, {"cwd": r.work}
            found = self._local(r)
            main = next((x["tip"] for x in found if x["kind"] == "main"), None)
            top, found = [x for x in found if x["kind"] == "main"], [x for x in found if x["kind"] != "main"]
            now = r.current_branch() or ""
        else:
            g, loc = self.git, {"git_dir": self.mirror.dir}
            reviews, error = self.reviews(r.account, ASK_AGAIN if fresh else ASK_EVERY)
            refs = self._upstream()
            main = (refs.get(self.cfg.branch) or {}).get("tip")
            home, top = self._home(r, refs, reviews), [self._main(refs.get(self.cfg.branch))]
            if home:
                top.insert(0, home)
            else:
                top[0].update(id="", readonly=False)
            found = [x for x in (self._entry(r, n, ref, reviews) for n, ref in refs.items() if n != self.cfg.branch and not (home and n == home["branch"])) if x]
            on = r.opened()
            now = on["branch"] if on["away"] else ""
        words = [w for w in q.lower().split() if w][:10]
        found = [x for x in found if all(w in f"{x['branch']} {x['title']} {x['person']}".lower() for w in words)]
        found.sort(key=lambda x: (not x["waiting"], x["kind"] != "review", -x["at"]))
        listed = top + found[:MAX_LISTED]

        def pages(x):
            try:  # (your own draft is looked at in your copy: it may not be upstream yet)
                return self.changed(*((r.git, {"cwd": r.work}) if x["id"] == "" else (g, loc)), main, x["tip"]) if x["tip"] and x["kind"] != "main" else []
            except GitError:
                return []

        with ThreadPoolExecutor(4, thread_name_prefix="branches") as pool:
            for x, paths in zip(listed, list(pool.map(pages, listed)), strict=True):
                x.update(pages=paths[:MAX_PAGES], count=len(paths))
                del x["tip"]
        return {"branches": listed, "more": max(0, len(found) - MAX_LISTED), "error": error, "now": now}

    # ---- what is in review ---------------------------------------------------------------------------

    def _run(self, args, **kw):
        return self.git.run(args, git_dir=self.mirror.dir, **kw)

    def _left(self, main: str | None, tip: str) -> dict:
        """What a branch changed since it left main, renames followed, and the pages' titles:
        {since, changes: gitdiff.between(), files: the first ones with their titles, open: comments on them}. Worked out once per
        commit of it and of main."""
        key = (main, tip)
        with self._lock:
            hit = self._files.get(key)
            if hit is not None:
                self._files.move_to_end(key)
                return hit
        since = self._run(["merge-base", main, tip], check=False).stdout.decode().strip() if main else ""
        changes = gitdiff.between(self._run, since, tip) if since else []
        found = {"since": since, "changes": changes, "files": gitdiff.files(self._run, changes[:MAX_PAGES], since, tip)}
        gitdiff.count_open(self._run, tip, found["files"])
        found["open"] = sum(f.get("open", 0) for f in found["files"])
        with self._lock:
            self._files[key] = found
            while len(self._files) > CHANGES_CACHE // 10:
                self._files.popitem(last=False)
        return found

    def was(self, tip: str, path: str) -> dict | None:
        """What a page of a branch is compared with for who reads it there: {since, from}, `from` None
        for a new one. None: it is as on main."""
        left = self._left(self.mirror.head(), tip)
        code, paths = next(((c, p) for c, p in left["changes"] if p[-1] == path), (None, None))
        return code and {"since": left["since"], "from": None if code in "AC" else paths[0]}

    def in_review(self, r, name: str = "", fresh: bool = False) -> dict:
        """The drafts in review, this person's own too: {reviews, more, error, now}. Those that wait for
        them first, then the newest. `name`: only that branch, with all its pages. `fresh`: upstream is
        asked first."""
        if r.local:
            return {"reviews": [], "more": 0, "error": "", "now": ""}
        if fresh:
            r.look_upstream()
        reviews, error = self.reviews(r.account, ASK_AGAIN if fresh else ASK_EVERY)
        refs, names = self._upstream(), self._people()
        main = (refs.get(self.cfg.branch) or {}).get("tip")
        found = [x for x in (self._entry(r, n, refs[n], reviews) for n in ([name] if name else reviews) if n in refs and n in reviews and n != self.cfg.branch) if x]
        found.sort(key=lambda x: (not x["waiting"], -x["at"]))
        home, on = r.draft(), r.opened()
        out = []
        for x in found[:MAX_REVIEWS]:
            try:
                left = self._left(main, x["tip"])
            except GitError as e:
                log.warning("what %s changed could not be read: %s", x["branch"], e)
                left = {"files": [], "changes": []}
            review = reviews[x["branch"]]
            waits = self._waits_for(review, x["tip"])
            out.append({"id": "" if x["branch"] == home else x["branch"], **{k: x[k] for k in ("branch", "title", "person", "at", "mine", "waiting", "pr", "note", "tip")},
                        "asked": [names.get(a) or n for a, n in self._asked(review, x["tip"]).items() if a in waits and (names.get(a) or n)],
                        "answers": self.said(review.answers, self.git, {"git_dir": self.mirror.dir}, main, x["tip"]), "open": left.get("open", 0),
                        "since": left.get("since"), "pages": left["files"][:MAX_PAGES if name else FEW_PAGES], "count": len(left["changes"])})
        return {"reviews": out, "more": max(0, len(found) - MAX_REVIEWS), "error": error, "now": on["branch"] if on["away"] else "",
                **({"over": self.over(r, name)} if name and not out and not error else {})}
