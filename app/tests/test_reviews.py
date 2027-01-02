"""The Reviews list: what is in it, how many wait for somebody, and what a page is compared with there."""

import json
import os
import unittest
from unittest import mock

from app.tests import test_asks, test_branches
from app.tests.test_gitcore import EventReader, git, put
from app.tests.test_publish import branches

GUIDE = b"# Guide\n\nHello.\n"


class ReviewsTest(unittest.TestCase):
    """On a host with pull requests."""
    B = test_branches.BranchesTest
    PEOPLE, setUp, tearDown = B.PEOPLE, B.setUp, B.tearDown
    login, repo, draft, push, look, open, nav, fetch = B.login, B.repo, B.draft, B.push, B.look, B.open, B.nav, B.fetch

    def reviews(self, c, branch="", want=200):
        st, _, d = c.get("/api/git/reviews" + (f"?branch={branch}" if branch else ""))
        self.assertEqual(st, want, d)
        return d

    def pull(self, branch, by=(2, "bo"), asked=()):
        """A pull request that somebody opened on the host."""
        self.host.prs[7] = {"number": 7, "head": branch, "base": "main", "title": branch.title(), "body": "", "state": "open", "merged": False, "by": by, "asked": list(asked)}

    def count(self, c):
        return c.get("/api/git/reviews?count=1")[2]["waiting"]

    def test_what_is_listed(self):
        ann, bo = self.login(), self.login("bo")
        secret = self.draft(ann)
        sent = self.draft(bo, "faq.md", b"# Questions\n", "Write the FAQ")
        self.push("feature/old", {"old.md": b"# Old\n"})
        self.push("topic", {"a.md": b"# A\n"})
        self.pull("topic", by=(3, "cy"))
        self.host.prs[1]["asked"] = [1]
        self.app.gitsvc.branches.news()
        d = self.reviews(ann)
        self.assertEqual([(r["branch"], r["title"], r["person"], r["waiting"], r["mine"]) for r in d["reviews"]], [(sent, "Write the FAQ", "Bo", True, False), ("topic", "Topic", "cy", False, False)])
        r = d["reviews"][0]
        self.assertEqual(r["pages"], [{"status": "added", "path": "faq.md", "from": None, "title": "Questions"}])
        self.assertEqual((r["count"], r["asked"], r["pr"]["number"], r["id"]), (1, ["Ann"], "1", sent))
        self.assertEqual((d["more"], d["error"], d["now"]), (0, "", ""))
        self.assertEqual((self.count(ann), self.count(bo)), (1, 0))
        # Bo's own is the one he goes home to.
        mine = self.reviews(bo)["reviews"]
        self.assertEqual([(x["branch"], x["mine"], x["id"]) for x in mine if x["mine"]], [(sent, True, "")])
        self.assertNotIn(secret, json.dumps(mine))
        # One alone, and the same answer for a draft that wasn't sent, a plain branch, main and nothing.
        self.assertEqual([x["title"] for x in self.reviews(ann, sent)["reviews"]], ["Write the FAQ"])
        # What Bo wrote with it, without the list of pages that is put under it there.
        self.host.prs[1]["body"] = "<!-- a template -->\r\nLook at the <b>order</b>.\r\n\r\nWhy: it was old.\n\nPages:\n- faq.md (added)"
        self.app.gitsvc.branches.news()
        self.assertEqual([x["note"] for x in self.reviews(ann, sent)["reviews"]], ["Look at the <b>order</b>.\n\nWhy: it was old."])
        answers = [self.reviews(bo, x) for x in (secret, "docs/nobody/2026-01-01", "feature/old", "main")]
        self.assertEqual(answers, [{"reviews": [], "more": 0, "error": "", "now": "", "over": None}] * 4)

    def test_not_for_viewers(self):
        cy = self.login("cy")
        self.assertEqual(cy.get("/api/git/reviews")[0], 403)
        self.assertEqual(cy.get("/api/git/reviews?count=1")[0], 403)

    def test_the_address_is_a_page(self):
        ann = self.login()
        for path in ("/reviews", "/reviews/docs/bo/2026-01-01"):
            st, h, _ = ann.get(path, headers={"Accept": "text/html"})
            self.assertEqual((st, h["content-type"]), (200, "text/html; charset=utf-8"))
        self.assertEqual(self.app.gitsvc.repo(ann.account), None, "an address alone opens nothing")

    def test_what_a_page_is_compared_with(self):
        ann, bo = self.login(), self.login("bo")
        self.push("topic", {"guide/new.md": b"# New\n", "README.md": b"# Docs\n\nOther words.\n"})
        main = self.app.mirror.head()
        self.push("main", {"later.md": b"# Later\n"})  # main goes on, which the branch doesn't know
        self.pull("topic", asked=[1])
        self.app.gitsvc.branches.news()
        self.assertEqual([(f["path"], f["status"]) for f in self.reviews(ann)["reviews"][0]["pages"]], [("README.md", "edited"), ("guide/new.md", "added")])
        put(ann, "mine.md", GUIDE)
        self.assertNotIn("was", ann.get("/api/site/page?path=mine.md")[2], "your own draft has the editor for that")
        self.open(ann, "topic")
        self.assertEqual(ann.get("/api/site/page?path=README.md")[2]["was"], {"since": main, "from": "README.md"})
        self.assertEqual(ann.get("/api/site/page?path=guide/new.md")[2]["was"], {"since": main, "from": None})
        self.assertIn(b"Docs", ann.get(f"/api/site/version?path=README.md&commit={main}", raw=True)[2])
        self.assertEqual(self.reviews(ann)["now"], "topic")
        self.assertNotIn("was", bo.get("/api/site/page?path=README.md")[2])

    def test_moved_and_gone(self):
        self.login()
        self.push("main", {"a.md": b"# A\n\n" + b"Words that stay.\n" * 20, "b.md": b"# B\n"})
        w = os.path.join(self.tmp.name, "dee")
        git("checkout", "-q", "-B", "work", "origin/main", cwd=w)
        git("mv", "a.md", "c.md", cwd=w)
        git("rm", "-q", "b.md", cwd=w)
        git("commit", "-q", "-m", "Work", cwd=w)
        git("push", "-q", "origin", "HEAD:refs/heads/topic", cwd=w)
        self.look()
        b = self.app.gitsvc.branches
        tip = b._upstream()["topic"]["tip"]
        self.assertEqual(b._left(self.app.mirror.head(), tip)["files"], [{"status": "deleted", "path": "b.md", "from": None, "title": "B"}, {"status": "moved", "path": "c.md", "from": "a.md", "title": "A"}])
        self.assertEqual(b.was(tip, "c.md")["from"], "a.md")
        self.assertIsNone(b.was(tip, "README.md"))

    def test_open_pages_hear_it(self):
        ann, bo = self.login(), self.login("bo")
        self.draft(ann)
        sent = self.draft(bo, "faq.md", b"# FAQ\n", "Write the FAQ")
        svc = self.app.gitsvc
        events = EventReader(self.run_.port, ann.cookie)
        self.addCleanup(events.close)
        self.assertEqual(events.next("status")[1]["reviews"], 0)
        svc.tick(wait=True)
        with mock.patch.object(svc, "publish_status") as told:
            svc.tick(wait=True)
            self.assertEqual(told.call_count, 0, "nothing is different")
        self.host.prs[1]["asked"] = [1]
        svc.branches.news()
        svc.tick(wait=True)
        seen = events.next("status")[1]
        while not seen["reviews"]:
            seen = events.next("status")[1]
        self.assertEqual(seen["reviews"], 1)
        self.repo(bo).withdraw()
        svc.tick(wait=True)
        while seen["reviews"]:
            seen = events.next("status")[1]
        self.assertEqual(self.reviews(ann, sent)["reviews"], [])

    def test_a_link_to_what_isnt_known_here_yet(self):
        """Pushed with git, and the pull request opened on the host: nothing here was told."""
        ann = self.login()
        put(ann, "mine.md", GUIDE)
        with mock.patch.object(self, "look"):
            self.push("topic", {"a.md": b"# A\n"})
        self.pull("topic", asked=[1])
        self.app.mirror.last_fetch = 0
        self.app.gitsvc.branches.news()
        self.assertEqual((self.reviews(ann, "topic")["reviews"], self.count(ann)), ([], 0))
        self.assertEqual([r["title"] for r in ann.get("/api/git/reviews?branch=topic&fresh=1")[2]["reviews"]], ["Topic"])
        self.assertEqual(self.count(ann), 1)

    def test_a_branch_from_elsewhere_is_fetched_for_the_count(self):
        ann = self.login()
        put(ann, "mine.md", GUIDE)
        with mock.patch.object(self, "look"):
            self.push("topic", {"a.md": b"# A\n"})
        self.pull("topic", asked=[1])
        self.app.mirror.last_fetch = 0
        self.app.gitsvc.branches.news()
        self.app.gitsvc.tick(wait=True)
        self.assertEqual(self.repo(ann).status()["reviews"], 1)

    def test_the_host_is_not_asked_by_every_page(self):
        ann, bo = self.login(), self.login("bo")
        self.draft(ann)
        self.draft(bo, "faq.md", b"# FAQ\n", "Write the FAQ")
        self.count(ann)
        with mock.patch.object(self.app.auth.adapter, "open_prs", side_effect=AssertionError("asked")) as ask:
            for c in (ann, bo):
                self.count(c)
                self.repo(c).status()
                self.reviews(c)
            self.app.gitsvc.tick(wait=True)
            self.assertEqual(ask.call_count, 0)


class HostedReviewsTest(unittest.TestCase):
    """A repository this server hosts: the requests are commits."""
    H = test_asks.HostedAskTest
    setUp, tearDown, register = H.setUp, H.tearDown, H.register

    def test_the_whole_way(self):
        ann, bo = self.register("ann"), self.register("bo")
        put(ann, "guide.md", GUIDE)
        self.assertEqual(ann.post("/api/git/publish", {"title": "Guide", "review": {"people": [bo.account], "note": "Is it\n\nright?"}})[0], 200)
        branch = self.app.gitsvc.repo(ann.account).current_branch()
        r = bo.get("/api/git/reviews")[2]["reviews"][0]
        self.assertEqual((r["title"], r["person"], r["note"], r["waiting"], r["asked"], r["pr"]), ("Guide", "Ann", "Is it\n\nright?", True, ["Bo"], None))
        self.assertEqual([p["path"] for p in r["pages"]], ["guide.md"])
        self.assertEqual(self.app.gitsvc.repo(bo.account).status()["reviews"], 1)
        self.assertEqual(ann.get("/api/git/reviews?count=1")[2], {"waiting": 0, "answers": [], "stuck": []})
        ann.post("/api/git/withdraw")
        over = bo.get("/api/git/reviews?branch=" + branch)[2]
        self.assertEqual((over["reviews"], over["over"]["how"], over["over"]["person"]), ([], "withdrawn", "Ann"))
        # A draft that was never sent is as good as none, by its name too.
        put(bo, "own.md", b"# Own\n")
        r = self.app.gitsvc.repo(bo.account)
        r.commit()
        r.backup_push()
        self.assertIn(r.current_branch(), branches(self.app.cfg.hosted_repo))
        self.assertEqual(ann.get("/api/git/reviews?branch=" + r.current_branch())[2], ann.get("/api/git/reviews?branch=docs/x-12345678/2027-01-01")[2])
        # Asked again and published: its commit says which draft it was, and only for one that was in review.
        ann.post("/api/git/publish", {"title": "Guide", "review": {"people": [], "note": ""}})
        self.assertEqual(ann.post("/api/git/publish", {"title": "", "description": ""})[0], 200)
        over = bo.get("/api/git/reviews?branch=" + branch)[2]["over"]
        self.assertEqual((over["how"], over["title"], over["person"]), ("published", "Guide", "Ann"))
        self.assertIsNone(bo.get("/api/git/reviews?branch=" + branch + "-2")[2]["over"])
        self.assertEqual(bo.post("/api/git/publish", {"title": "Own", "description": ""})[0], 200)
        bodies = git("--git-dir", self.app.cfg.hosted_repo, "log", "-2", "--format=%B", "main")
        self.assertEqual(bodies.count("Reviewed-Draft: "), 1)
        self.assertEqual(self.app.gitsvc.repo(bo.account).status()["reviews"], 0)
