"""The branch menu: what somebody may open, going there and back, and what is then there to read."""

import json
import os
import unittest

from app.server import config, hosts
from app.tests import test_publish
from app.tests.support import Running, tempdir
from app.tests.test_gitcore import TODAY, EventReader, git, put
from app.tests.test_publish import branches, show

GUIDE = b"# Guide\n\nHello.\n"


class BranchesTest(unittest.TestCase):
    """On a host with pull requests: Ann, Bo and Cy are editors."""
    T = test_publish.TokenPublishTest
    PEOPLE = {"tok-ann-1": (1, "ann", "editor"), "tok-bo-1": (2, "bo", "editor"), "tok-cy-1": (3, "cy", "viewer")}
    setUp, tearDown = T.setUp, T.tearDown

    def login(self, who="ann"):
        c = self.run_.client()
        st, _, body = c.post("/api/login/token", {"token": f"tok-{who}-1"})
        if body.get("register"):
            st, _, body = c.post("/api/register/token", {"ticket": body["ticket"], "name": who.title(), "email": f"{who}@example.com"})
        self.assertEqual(st, 200, body)
        c.refresh_csrf()
        c.account = body["user"]["account"]
        return c

    def repo(self, c):
        return self.app.gitsvc.repo(c.account)

    def draft(self, c, path="guide.md", text=GUIDE, review=""):
        """A draft with a page; `review`: sent for a review under that title. Returns its branch."""
        put(c, path, text)
        r = self.repo(c)
        r.commit()
        if review:
            self.assertTrue(r.publish(review, "", True)["review"])
        else:
            self.assertTrue(r.backup_push())
        self.look()
        return r.current_branch()

    def push(self, branch, files, start="main", by="Dee"):
        """Somebody pushes a branch with git."""
        w = os.path.join(self.tmp.name, "dee")
        if not os.path.isdir(w):
            git("clone", "-q", self.bare, w)
        git("fetch", "-q", "--prune", "origin", cwd=w)
        git("checkout", "-q", "-B", "work", f"origin/{start}", cwd=w)
        for path, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(w, path)) or w, exist_ok=True)
            with open(os.path.join(w, path), "wb") as f:
                f.write(text)
        git("add", "-A", cwd=w)
        git("commit", "-q", "--author", f"{by} <{by.lower()}@example.com>", "-m", "Work", cwd=w)
        git("push", "-q", "origin", f"HEAD:refs/heads/{branch}", cwd=w)
        self.look()
        return git("rev-parse", "HEAD", cwd=w)

    def look(self):
        """The server sees what upstream has."""
        self.app.mirror.refresh("tok-ann-1", "ann", force=True)
        self.app.gitsvc.branches.news()

    def listing(self, c, **q):
        st, _, d = c.get("/api/git/branches" + ("?" + "&".join(f"{k}={v}" for k, v in q.items()) if q else ""))
        self.assertEqual(st, 200, d)
        return d

    def names(self, c, **q):
        return [b["branch"] for b in self.listing(c, **q)["branches"]]

    def open(self, c, branch, want=200):
        st, _, d = c.post("/api/git/open", {"branch": branch})
        self.assertEqual(st, want, d)
        return d

    def nav(self, c):
        return c.get("/api/site/nav")[2]

    def fetch(self, r):
        self.app.mirror.last_try = 0
        return r.fetch()

    # ---- what there is -------------------------------------------------------------------------

    def test_what_is_listed(self):
        ann, bo = self.login(), self.login("bo")
        secret, sent = self.draft(ann), self.draft(bo, "faq.md", b"# FAQ\n", "Write the FAQ")
        self.push("feature/api", {"api.md": b"# API\n", "img/a.txt": b"x"})
        self.push("docs-editor/users-123", {"x.md": b"# X\n"})
        self.host.prs[1]["asked"] = [1]
        self.app.gitsvc.branches.news()
        d = self.listing(ann)
        self.assertEqual([b["branch"] for b in d["branches"]], [secret, "main", sent, "feature/api"])
        own, main, faq, api = d["branches"]
        self.assertEqual((own["id"], own["kind"], own["mine"], own["readonly"], own["pages"]), ("", "draft", True, False, ["guide.md"]))
        self.assertEqual((main["kind"], main["pages"]), ("main", []))
        self.assertEqual((faq["kind"], faq["title"], faq["person"], faq["waiting"], faq["mine"], faq["pages"]), ("review", "Write the FAQ", "Bo", True, False, ["faq.md"]))
        self.assertEqual((api["kind"], api["person"], api["waiting"], api["pages"], api["count"]), ("branch", "Dee", False, ["api.md", "img/a.txt"], 2))
        self.assertEqual((d["now"], d["more"], d["error"]), ("", 0, ""))
        # Bo sees neither Ann's draft nor that there is one.
        self.assertEqual(self.names(bo), [sent, "main", "feature/api"])
        self.assertNotIn("guide", json.dumps(self.listing(bo)))
        self.assertEqual(self.names(ann, q="dee%20API"), [secret, "main", "feature/api"])

    def test_without_a_draft_main_is_your_own(self):
        ann = self.login()
        main, = self.listing(ann)["branches"]
        self.assertEqual((main["id"], main["kind"], main["readonly"]), ("", "main", False))

    def test_an_unsent_draft_is_as_if_it_was_not_there(self):
        ann, bo = self.login(), self.login("bo")
        secret = self.draft(ann)
        self.draft(bo, "faq.md", b"# FAQ\n")
        there = bo.post("/api/git/open", {"branch": secret})
        nowhere = bo.post("/api/git/open", {"branch": "docs/ann-00000000/2027-01-01"})
        self.assertEqual((there[0], there[2]), (nowhere[0], nowhere[2]))
        self.assertEqual(there[0], 404)
        for name in ("docs-editor/users-1", "HEAD", "-f", "refs/heads/main", f"origin/{secret}", f"{secret}^", ""):
            self.assertEqual(bo.post("/api/git/open", {"branch": name})[0], 404 if name else 200, name)
        self.assertEqual(bo.post("/api/git/open", {"branch": 3})[0], 400)

    def test_a_fork_with_the_same_name_shows_nothing(self):
        ann, bo = self.login(), self.login("bo")
        secret = self.draft(ann)
        self.host.prs[7] = {"number": 7, "head": secret, "base": "main", "title": "Mine", "state": "open", "merged": False, "by": (9, "eve"), "from": 99}
        self.host.prs[8] = {"number": 8, "head": secret, "base": "other", "title": "Mine", "state": "open", "merged": False, "by": (9, "eve")}
        self.app.gitsvc.branches.news()
        self.assertEqual(self.names(bo), ["main"])
        self.open(bo, secret, 404)

    def test_viewers_have_no_menu(self):
        self.draft(self.login(), review="Guide")
        cy = self.login("cy")
        self.assertEqual(cy.get("/api/git/branches")[0], 403)
        self.assertEqual(cy.post("/api/git/open", {"branch": "main"})[0], 403)
        self.assertNotIn("on", self.nav(cy))

    def test_the_host_is_asked_once_for_everyone(self):
        ann, bo = self.login(), self.login("bo")
        self.draft(ann, review="Guide")
        n = self.host.listed
        for c in (ann, bo, ann):
            self.listing(c)
        self.assertEqual(self.host.listed, n + 1)
        self.app.gitsvc.branches._reviews = (self.app.gitsvc.branches._reviews[0] - 20, *self.app.gitsvc.branches._reviews[1:])
        self.listing(bo)
        self.assertEqual(self.host.listed, n + 1)
        self.listing(bo, fresh=1)
        self.assertEqual(self.host.listed, n + 2)

    def test_the_host_cant_say_what_is_in_review(self):
        ann, bo = self.login(), self.login("bo")
        sent = self.draft(ann, review="Guide")
        self.draft(bo, "faq.md", b"# FAQ\n")
        self.open(bo, sent)
        self.host.down = True
        self.app.gitsvc.branches._reviews = (0.0, {}, "")
        self.assertEqual(self.open(bo, sent, 502)["error"][:8], "the host")
        self.assertIn("502", self.listing(bo)["error"])
        self.fetch(self.repo(bo))
        self.assertEqual(self.repo(bo).opened()["branch"], sent, "and nobody is sent home for that")

    # ---- going there, and back -----------------------------------------------------------------

    def test_there_and_back(self):
        ann, bo = self.login(), self.login("bo")
        sent = self.draft(ann, review="Guide")
        put(bo, "faq.md", b"# FAQ\n")  # not committed yet
        r = self.repo(bo)
        ev = EventReader(self.run_.port, bo.cookie)
        ev.next("status")
        on = self.open(bo, sent)["status"]["on"]
        self.assertEqual((on["branch"], on["kind"], on["title"], on["person"], on["readonly"], on["draft"]), (sent, "review", "Guide", "Ann", False, True))
        self.assertTrue(on["away"])
        ev.next("files")
        ev.close()
        mine = r.draft()
        self.assertEqual(git("show", f"{mine}:faq.md", cwd=r.work), "# FAQ", "what was written is safe in the draft")
        nav = self.nav(bo)
        self.assertEqual((nav["on"]["branch"], nav["pages"]["guide.md"]["draft"], "faq.md" in nav["pages"]), (sent, True, False))
        page = bo.get("/api/site/page?path=guide.md")[2]
        self.assertEqual((page["text"], page["draft"], page["updated"]["name"]), (GUIDE.decode(), True, "Ann"))
        self.assertEqual(len(bo.get("/api/site/history?path=guide.md")[2]["versions"]), 1)
        self.assertEqual(self.listing(bo)["now"], sent)
        on = self.open(bo, "")["status"]["on"]
        self.assertEqual((on["branch"], on["kind"], on["readonly"]), (mine, "draft", False))
        self.assertTrue(self.nav(bo)["mine"])
        self.assertEqual(sorted(self.nav(bo)["pages"]), ["README.md", "faq.md"])
        put(bo, "faq.md", b"# FAQ\n\nMore.\n")
        r.commit()
        self.assertEqual((r.current_branch(), git("rev-list", "--count", "main..HEAD", cwd=r.work)), (mine, "2"))

    def test_your_own_draft_by_its_name(self):
        ann = self.login()
        name = self.draft(ann, review="Guide")
        for start in ("main", ""):
            self.open(ann, start)
            on = self.open(ann, name)["status"]["on"]
            self.assertEqual((on["branch"], on["readonly"], on["title"], on["pr"]["number"]), (name, False, "Guide", "1"))

    def test_main_without_what_you_wrote(self):
        ann = self.login()
        self.draft(ann)
        self.open(ann, "main")
        nav = self.nav(ann)
        self.assertEqual((nav["on"]["kind"], nav["on"]["readonly"], list(nav["pages"]), nav["mine"]), ("main", True, ["README.md"], False))
        self.open(ann, "")
        self.assertIn("guide.md", self.nav(ann)["pages"])

    def test_from_one_to_the_other(self):
        ann, bo = self.login(), self.login("bo")
        sent = self.draft(ann, review="Guide")
        self.push("feature/api", {"api.md": b"# API\n"})
        mine = self.draft(bo, "faq.md", b"# FAQ\n")
        for name in (sent, "feature/api", sent, "feature/api"):
            self.open(bo, name)
        self.assertIn("api.md", self.nav(bo)["pages"])
        self.open(bo, "")
        self.assertEqual(self.repo(bo).current_branch(), mine)

    def test_without_a_draft_you_come_back_to_main(self):
        ann, bo = self.login(), self.login("bo")
        sent = self.draft(ann, review="Guide")
        bo.get("/api/fs/tree")
        self.assertFalse(self.open(bo, sent)["status"]["on"]["draft"])
        self.open(bo, "")
        put(bo, "faq.md", b"# FAQ\n")
        r = self.repo(bo)
        r.commit()
        self.assertTrue(r.current_branch().endswith(TODAY))
        self.assertEqual(git("rev-list", "--count", "main..HEAD", cwd=r.work), "1")

    def test_nothing_is_changed_there(self):
        """In a branch that isn't in review."""
        bo, sent = self.login("bo"), "feature/api"
        self.push(sent, {"guide.md": GUIDE})
        self.draft(bo, "faq.md", b"# FAQ\n")
        self.open(bo, sent)
        r = self.repo(bo)
        before = r.head(), sorted(os.listdir(r.work))
        self.assertEqual(bo.request("PUT", "/api/fs/file?path=guide.md", b"no", {"Content-Type": "application/octet-stream"})[0], 403)
        for path, body in (("fs/move", {"from": "guide.md", "to": "x.md"}), ("fs/mkdir", {"path": "x"}), ("fs/remove", {"path": "guide.md"})):
            self.assertEqual(bo.post("/api/" + path, body)[0], 403, path)
        self.assertEqual(bo.request("PUT", "/api/fs/file?path=guide.md&merge=1&base=" + "0" * 40, b"no", {"Content-Type": "application/octet-stream"})[0], 403)
        # What was still on its way for the own draft is told where it is (the page keeps it).
        st, _, d = bo.request("PUT", "/api/fs/file?path=faq.md", b"late", {"Content-Type": "application/octet-stream", "X-Work": ""})
        self.assertEqual((st, d["work"]), (409, sent))
        for path, body in (("publish/preview", {}), ("publish", {"title": "x"}), ("update", {}), ("discard", {"path": "guide.md"}),
                           ("resolve", {"ours": "0" * 40, "theirs": "0" * 40, "choices": {}})):
            st, _, d = bo.post("/api/git/" + path, body)
            self.assertEqual(st, 409, (path, d))
            self.assertIn("go back to your own pages first", d["error"])
        self.assertIsNone(r.commit())
        self.assertEqual((r.head(), sorted(os.listdir(r.work))), before)
        self.assertEqual(branches(self.bare).count(sent), 1)
        self.assertEqual(show(self.bare, sent, "guide.md").encode() + b"\n", GUIDE)

    def test_the_editor_is_not_given_other_pages(self):
        bo = self.login("bo")
        self.push("feature/api", {"api.md": b"# API\n"})
        self.open(bo, "feature/api")
        self.assertEqual(bo.get("/api/fs/tree?texts=1")[2], {"entries": [], "away": True})

    def test_the_first_thing_somebody_does(self):
        ann = self.login()
        self.push("feature/api", {"api.md": b"# API\n"})
        self.open(ann, "feature/api")
        self.open(ann, "")
        self.assertEqual(self.repo(ann).current_branch(), "main")

    # ---- what happens meanwhile ----------------------------------------------------------------

    def test_the_draft_that_waits_is_backed_up(self):
        ann, bo = self.login(), self.login("bo")
        sent = self.draft(ann, review="Guide")
        put(bo, "faq.md", b"# FAQ\n")
        self.open(bo, sent)
        r = self.repo(bo)
        mine = r.draft()
        self.assertNotIn(mine, branches(self.bare))
        self.assertTrue(r.backup_due())
        self.assertTrue(r.backup_push())
        self.assertEqual(show(self.bare, mine, "faq.md"), "# FAQ")
        self.assertFalse(r.backup_due())
        self.assertEqual(r.opened()["branch"], sent)

    def test_what_is_added_there_comes_in(self):
        ann, bo = self.login(), self.login("bo")
        sent = self.draft(ann, review="Guide")
        self.draft(bo, "faq.md", b"# FAQ\n")
        self.open(bo, sent)
        self.push(sent, {"guide.md": GUIDE + b"\nMore.\n"}, start=sent)
        ev = EventReader(self.run_.port, bo.cookie)
        ev.next("status")
        self.fetch(self.repo(bo))
        ev.next("files")
        ev.close()
        self.assertIn("More.", bo.get("/api/site/page?path=guide.md")[2]["text"])

    def test_published_while_you_read_it(self):
        ann, bo = self.login(), self.login("bo")
        sent = self.draft(ann, review="Guide")
        mine = self.draft(bo, "faq.md", b"# FAQ\n")
        self.open(bo, sent)
        self.assertTrue(self.host.merge(1))
        git("--git-dir", self.bare, "update-ref", "-d", f"refs/heads/{sent}")
        self.look()
        ev = EventReader(self.run_.port, bo.cookie)
        ev.next("status")
        self.fetch(self.repo(bo))
        ev.next("files")
        on = ev.next("status")[1]["on"]
        ev.close()
        self.assertEqual((on["branch"], on["readonly"]), (mine, False))
        self.assertEqual(sorted(self.nav(bo)["pages"]), ["README.md", "faq.md", "guide.md"], "main has it now")

    def test_taken_back_while_you_read_it(self):
        """The pull request was closed: the draft is its author's alone again."""
        ann, bo = self.login(), self.login("bo")
        sent = self.draft(ann, review="Guide")
        self.draft(bo, "faq.md", b"# FAQ\n")
        self.open(bo, sent)
        self.host.prs[1]["state"] = "closed"
        self.app.gitsvc.branches.news()
        self.fetch(self.repo(bo))
        self.assertFalse(self.repo(bo).opened()["readonly"])
        self.open(bo, sent, 404)

    def test_your_own_was_published_meanwhile(self):
        ann, bo = self.login(), self.login("bo")
        sent, mine = self.draft(ann, review="Guide"), self.draft(bo, "faq.md", b"# FAQ\n", "Write the FAQ")
        r = self.repo(bo)
        self.open(bo, sent)
        self.assertTrue(self.host.merge(2))
        self.look()
        self.fetch(r)
        self.assertEqual(r.opened()["branch"], sent)
        self.open(bo, "")
        self.fetch(r)
        self.assertEqual((r.current_branch(), r.pr), ("main", None))
        self.assertNotIn(mine, [b["branch"] for b in self.listing(bo)["branches"] if b["id"] == ""])

    def test_after_a_restart(self):
        ann, bo = self.login(), self.login("bo")
        sent = self.draft(ann, review="Guide")
        mine = self.draft(bo, "faq.md", b"# FAQ\n")
        self.open(bo, sent)
        svc, work = self.app.gitsvc, self.repo(bo).work
        svc.repos.clear()
        r = self.repo(bo)
        r.look()
        self.assertEqual((r.opened()["branch"], r.draft()), (sent, mine))
        # Stopped between the two steps of going there: what was remembered doesn't hold.
        git("switch", "-q", mine, cwd=work)
        svc.repos.clear()
        r = self.repo(bo)
        r.look()
        self.assertEqual((r.opened()["branch"], r._away), (mine, None))
        # And when nothing is known, it is your own again.
        git("switch", "-q", "--detach", "HEAD", cwd=work)
        svc.repos.clear()
        r = self.repo(bo)
        r.look()
        self.assertEqual((r.current_branch(), r.opened()["readonly"]), (mine, False))

    def test_not_while_it_is_published(self):
        ann = self.login()
        self.draft(ann)
        self.repo(ann).publishing = True
        self.open(ann, "main", 409)
        self.repo(ann).publishing = False

    # ---- reading the rest ------------------------------------------------------------------------

    def test_whats_new_stays_about_main(self):
        ann, bo = self.login(), self.login("bo")
        put(ann, "first.md", b"# First\n")
        r = self.repo(ann)
        self.assertTrue(r.publish("The first page", "")["published"])
        bo.get("/api/fs/tree")
        sent = self.draft(ann, review="Guide")
        self.open(bo, sent)
        said = json.dumps(bo.get("/api/site/changes")[2])
        self.assertIn("The first page", said)
        self.assertNotIn("uide", said)
        self.assertEqual(bo.get("/api/site/health")[0], 200)
        self.assertEqual([x["path"] for x in bo.get("/api/site/search?q=hello")[2]["results"]], ["guide.md"])

    def test_versions_of_others_stay_out_of_reach(self):
        ann, bo = self.login(), self.login("bo")
        self.draft(ann)
        secret = git("--git-dir", self.bare, "rev-parse", self.repo(ann).current_branch())
        self.push("feature/api", {"api.md": b"# API\n"})
        self.open(bo, "feature/api")
        self.assertEqual(bo.get(f"/api/site/version?path=guide.md&commit={secret}")[0], 404)


class HostedBranchesTest(unittest.TestCase):
    """The repository is on this server: no pull requests."""
    T = test_publish.HostedPublishTest
    setUp, tearDown, register, repo = T.setUp, T.tearDown, T.register, T.repo

    def test_branches(self):
        a, b = self.register("ann"), self.register("bob")
        put(a, "guide.md", GUIDE)
        put(b, "faq.md", b"# FAQ\n")
        for c in (a, b):
            self.repo(c).commit()
            self.assertTrue(self.repo(c).backup_push())
        main = git("--git-dir", self.cfg.hosted_repo, "rev-parse", "main")
        git("--git-dir", self.cfg.hosted_repo, "branch", "other", main)
        self.app.mirror.last_fetch = 0
        st, _, d = b.get("/api/git/branches?fresh=1")
        self.assertEqual([x["branch"] for x in d["branches"]], [self.repo(b).current_branch(), "main", "other"])
        self.assertEqual(b.post("/api/git/open", {"branch": self.repo(a).current_branch()})[0], 404)
        self.assertEqual(b.post("/api/git/open", {"branch": "other"})[0], 200)
        self.assertEqual(b.get("/api/site/nav")[2]["pages"], {})
        self.assertEqual(b.post("/api/git/open", {"branch": ""})[0], 200)
        self.assertIn("faq.md", b.get("/api/site/nav")[2]["pages"])


class LocalBranchesTest(unittest.TestCase):
    """In your own checkout it is git switch, and you go on writing there."""

    def setUp(self):
        self.tmp = tempdir()
        self.up, self.work = os.path.join(self.tmp.name, "up.git"), os.path.join(self.tmp.name, "work")
        git("init", "-q", "--bare", "-b", "main", self.up)
        git("clone", "-q", self.up, self.work)
        git("config", "user.name", "Me", cwd=self.work)
        git("config", "user.email", "me@example.com", cwd=self.work)
        git("checkout", "-q", "-b", "main", cwd=self.work)
        self.commit({"README.md": b"# Home\n"})
        git("push", "-q", "-u", "origin", "main", cwd=self.work)
        for name, page in (("far", b"# Far\n"), ("docs/eve-12345678/2027-01-01", b"# Eve\n"), ("docs-editor/users-1", b"# U\n")):
            git("checkout", "-q", "-b", name, "main", cwd=self.work)
            self.commit({"README.md": page})
            git("push", "-q", "origin", name, cwd=self.work)
            git("checkout", "-q", "main", cwd=self.work)
            git("branch", "-q", "-D", name, cwd=self.work)
        git("branch", "near", cwd=self.work)
        self.cfg = config.local(self.work, os.path.join(self.tmp.name, "data"), 0)
        self.run_ = Running(self.cfg).__enter__()
        self.c = self.run_.client()
        self.c.get(f"/launch?t={self.run_.app.auth.new_launch_token()}", raw=True)
        self.c.refresh_csrf()

    def tearDown(self):
        self.run_.app.gitsvc.stop()
        self.run_.__exit__()
        self.tmp.cleanup()

    def commit(self, files):
        for path, text in files.items():
            with open(os.path.join(self.work, path), "wb") as f:
                f.write(text)
        git("add", "-A", cwd=self.work)
        git("commit", "-q", "-m", "Work", cwd=self.work)

    def now(self):
        return git("symbolic-ref", "--short", "HEAD", cwd=self.work)

    def open(self, name):
        st, _, d = self.c.post("/api/git/open", {"branch": name})
        return st, d

    def test_menu(self):
        st, _, d = self.c.get("/api/git/branches?fresh=1")
        self.assertEqual(st, 200, d)
        self.assertEqual(sorted((b["branch"], b["far"], b["readonly"]) for b in d["branches"]), [("far", True, False), ("main", False, False), ("near", False, False)])
        self.assertEqual((d["now"], d["branches"][0]["branch"]), ("main", "main"))
        self.assertEqual({b["branch"]: b["pages"] for b in d["branches"]}["far"], ["README.md"])

    def test_switching(self):
        put(self.c, "new.md", b"# New\n")
        st, d = self.open("far")
        self.assertEqual((st, self.now()), (200, "far"), d)
        self.assertEqual(git("rev-parse", "--abbrev-ref", "far@{u}", cwd=self.work), "origin/far")
        self.assertEqual((d["status"]["on"]["kind"], d["status"]["on"]["readonly"]), ("branch", False))
        put(self.c, "README.md", b"# Far away\n")
        st, d = self.open("main")
        self.assertEqual((st, self.now()), (200, "main"))
        self.assertEqual(git("show", "far:README.md", cwd=self.work), "# Far away", "committed where it was written")
        draft, = [b["branch"] for b in self.c.get("/api/git/branches")[2]["branches"] if b["kind"] == "draft"]
        self.assertEqual(git("show", f"{draft}:new.md", cwd=self.work), "# New")
        self.assertEqual(self.open("docs/eve-12345678/2027-01-01")[0], 404)

    def test_what_git_refuses(self):
        with open(os.path.join(self.work, "README.md"), "wb") as f:
            f.write(b"# Changed in another program\n")
        st, d = self.open("far")
        self.assertEqual((st, self.now()), (409, "main"))
        self.assertIn("README.md", d["error"])


class OpenRequestsTest(unittest.TestCase):
    """The list of open pull requests, as each host gives it."""

    def ask(self, kind, upstream, api, answers, ended=None):
        asked = []

        def get(url, headers):
            asked.append(url)
            for part, body in answers.items():
                if part in url:
                    return 200, {}, json.dumps(body).encode()
            return 404, {}, b""

        if ended:
            r = hosts.ADAPTERS[kind](api, upstream, get, None).ended_pr("tok", ended, "main")
            return r and (r.branch, r.title, r.author, r.pr.state, r.ended), asked
        found = hosts.ADAPTERS[kind](api, upstream, get, None).open_prs("tok", "main")
        return [(r.branch, r.title, r.author_id, r.author, list(r.asked), r.pr.number, r.pr.state, r.pr.url) for r in found], asked

    def test_github(self):
        def pr(n, **more):
            return {"number": n, "state": "open", "title": f"T{n}", "html_url": f"https://github.com/o/r/pull/{n}", "user": {"id": 5, "login": "ann"},
                    "head": {"ref": f"b{n}", "sha": "a" * 40, "repo": {"id": 1}}, "base": {"ref": "main", "repo": {"id": 1}}, "requested_reviewers": [{"id": 6}, {"id": 7}], **more}
        many = [pr(n) for n in range(100)]
        gone = pr(200, head={"ref": "x", "repo": None})
        found, asked = self.ask("github", "https://github.com/o/r.git", "https://api.github.com", {"&page=1": many, "&page=2": [gone, pr(201, base={"ref": "v2", "repo": {"id": 1}}), pr(202)]})
        self.assertEqual(len(found), 101)
        self.assertEqual(found[-1], ("b202", "T202", "5", "ann", ["6", "7"], "202", "open", "https://github.com/o/r/pull/202"))
        self.assertEqual(asked[0], "https://api.github.com/repos/o/r/pulls?state=open&base=main&per_page=100&page=1")

    def test_gitlab(self):
        def mr(n, here=3):
            return {"iid": n, "state": "opened", "title": f"T{n}", "web_url": f"https://gitlab.com/g/p/-/merge_requests/{n}", "author": {"id": 5, "username": "ann", "name": "Ann"},
                    "source_branch": f"b{n}", "target_branch": "main", "source_project_id": here, "target_project_id": 3, "sha": "a" * 40, "reviewers": [{"id": 6}]}
        found, asked = self.ask("gitlab", "https://gitlab.com/g/p.git", "https://gitlab.com/api/v4", {"/merge_requests?": [mr(1), mr(2, 4)]})
        self.assertEqual(found, [("b1", "T1", "5", "Ann", ["6"], "1", "open", "https://gitlab.com/g/p/-/merge_requests/1")])
        self.assertIn("state=opened&target_branch=main", asked[0])

    def test_gitea(self):
        def pr(n, here=3, **more):
            return {"number": n, "state": "open", "title": f"T{n}", "html_url": f"https://git.example/o/r/pulls/{n}", "user": {"id": 5, "login": "ann", "full_name": ""},
                    "head": {"ref": f"b{n}", "sha": "a" * 40, "repo_id": here}, "base": {"ref": "main", "repo_id": 3}, "requested_reviewers": None, **more}
        # Its administrator may allow fewer on a page than were asked for.
        found, asked = self.ask("gitea", "https://git.example/o/r.git", "https://git.example/api/v1", {"&page=1": [pr(1), pr(2, 4)], "&page=2": [pr(3, requested_reviewers=[{"id": 6}])], "&page=3": []})
        self.assertEqual([x[0] for x in found], ["b1", "b3"])
        self.assertEqual((found[1][3], found[1][4], len(asked)), ("ann", ["6"], 3))

    def test_azure(self):
        who = "ABCDEF00-0000-0000-0000-000000000001"
        def pr(n, **more):
            return {"pullRequestId": n, "status": "active", "title": f"T{n}", "createdBy": {"id": who, "displayName": "Ann"}, "sourceRefName": f"refs/heads/b/{n}",
                    "targetRefName": "refs/heads/main", "reviewers": [{"id": who}], **more}
        found, asked = self.ask("azure", "https://dev.azure.com/o/p/_git/r", "https://dev.azure.com", {"/pullrequests?": {"value": [pr(1), pr(2, forkSource={"repository": {"id": "x"}})]}})
        self.assertEqual(found, [("b/1", "T1", who.lower(), "Ann", [who.lower()], "1", "open", "https://dev.azure.com/o/p/_git/r/pullrequest/1")])
        self.assertIn("searchCriteria.targetRefName=refs%2Fheads%2Fmain", asked[0])

    def test_what_became_of_one(self):
        """The newest pull request of a branch that isn't open any more."""
        at, when = "2027-01-04T10:12:00", 1799057520
        gh = {"number": 3, "state": "closed", "title": "T", "user": {"id": 5, "login": "ann"}, "head": {"ref": "b", "repo": {"id": 1}}, "base": {"ref": "main", "repo": {"id": 1}}, "merged_at": at + "Z", "closed_at": at + "Z"}
        args = "github", "https://github.com/o/r.git", "https://api.github.com"
        found, asked = self.ask(*args, {"?": [{**gh, "head": {"ref": "b", "repo": {"id": 9}}}, gh]}, "b")
        self.assertEqual((found, asked), (("b", "T", "ann", "merged", when), ["https://api.github.com/repos/o/r/pulls?state=closed&head=o%3Ab&base=main"]))
        self.assertEqual(self.ask(*args, {"?": [{**gh, "merged_at": None}]}, "b")[0][3], "closed")
        self.assertIsNone(self.ask(*args, {"?": []}, "b")[0])
        gl = {"iid": 3, "state": "opened", "title": "T", "author": {"id": 5, "name": "Ann"}, "source_branch": "b", "target_branch": "main", "source_project_id": 3, "target_project_id": 3}
        found, asked = self.ask("gitlab", "https://gitlab.com/g/p.git", "https://gitlab.com/api/v4", {"?": [gl, {**gl, "state": "merged", "merged_at": "2027-01-04T12:12:00.123+02:00", "closed_at": None}]}, "b")
        self.assertEqual((found, "state=all&source_branch=b&target_branch=main" in asked[0]), (("b", "T", "Ann", "merged", when), True))
        # Once the branch is gone, only the label has its name.
        gt = {"number": 3, "state": "closed", "title": "T", "user": {"id": 5, "login": "ann"}, "merged": True, "merged_at": at + "Z", "head": {"ref": "refs/pull/3/head", "label": "docs/a/1", "repo_id": 3}, "base": {"ref": "main", "repo_id": 3}}
        other = {**gt, "head": {**gt["head"], "label": "docs/a/2"}}
        self.assertEqual(self.ask("gitea", "https://git.example/o/r.git", "https://git.example/api/v1", {"state=closed": [other, gt]}, "docs/a/1")[0], ("docs/a/1", "T", "ann", "merged", when))
        az = {"pullRequestId": 3, "status": "abandoned", "title": "T", "createdBy": {"id": "x", "displayName": "Ann"}, "sourceRefName": "refs/heads/b", "targetRefName": "refs/heads/main", "closedDate": at + ".1234567Z"}
        found, asked = self.ask("azure", "https://dev.azure.com/o/p/_git/r", "https://dev.azure.com", {"?": {"value": [az]}}, "b")
        self.assertEqual((found, "sourceRefName=refs%2Fheads%2Fb&" in asked[0]), (("b", "T", "Ann", "closed", when), True))

    def test_an_answer_that_makes_no_sense(self):
        for kind, up in (("github", "https://github.com/o/r.git"), ("gitlab", "https://gitlab.com/o/r.git"), ("gitea", "https://git.example/o/r.git")):
            for body in ({}, [], [3, None, {}], {"value": "x"}):
                self.assertEqual(self.ask(kind, up, "https://api.test", {"?": body})[0], [], (kind, body))


if __name__ == "__main__":
    unittest.main()
