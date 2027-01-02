"""What somebody answers when they were asked for a review: Looks good, or Please change something. Where
it is kept (a review on the host, or a commit in a repository the server hosts), who waits for whom after
it, and how its author hears of it."""

import unittest

from app.server import asks, hosts
from app.server.hosts import Answer, Person, PullRequest, Review
from app.tests import test_asks
from app.tests.test_asks import GUIDE, ask
from app.tests.test_gitcore import git, put
from app.tests.test_publish import show

A, B = "a" * 40, "b" * 40


def answer(c, branch, good=True, note="", want=200, **more):
    st, _, d = c.post("/api/git/answer", {"branch": branch, "good": good, "note": note, **more})
    assert st == want, (st, d)
    return d


def review(c, branch):
    return c.get(f"/api/git/reviews?branch={branch}&fresh=1")[2]["reviews"][0]


def said(answers):
    return [(a["name"], a["good"], a["note"], a["again"], a["changed"]) for a in answers]


class MessageTest(unittest.TestCase):
    def test_there_and_back(self):
        for a in (Answer("local-2", "", True, "", 0, A), Answer("local-2", "", False, "The numbers.\n\nReview-Answer: good\n\nReview: withdrawn", 0, B)):
            self.assertEqual(asks.parse_answer(asks.answer_message(a)), a)
            self.assertIsNone(asks.parse(asks.answer_message(a)))
        for other in ("Review-Answer: good", f"Looks good\n\nReview-Answer: good\nReview-By: local-2\nReview-Of: {A}\nMore", "Words\n\nReview-Answer: good", ""):
            self.assertIsNone(asks.parse_answer(other), other)


class OnHostsTest(unittest.TestCase):
    """What is sent to each host, and what is read there."""
    PR = PullRequest("7", "", "open")
    adapter = test_asks.HostsAskTest.adapter
    BO, CY = Person("6", "bo", "Bo"), Person("8", "cy", "Cy")

    def review(self, asked=None, **more):
        return Review(self.PR, "docs/ann/2026-01-01", "T", "1", "Ann", asked or {}, **more)

    def test_github(self):
        def one(uid, login, state, body="", at="2026-01-02T10:00:00Z"):
            return {"user": {"id": uid, "login": login}, "state": state, "body": body, "submitted_at": at, "commit_id": A}
        a = self.adapter("github", "https://github.com/o/r.git", "https://api.github.com", {"/pulls/7/reviews?per_page=100&page=1": [
            one(6, "bo", "CHANGES_REQUESTED", "No"), one(6, "bo", "APPROVED", "Fine\r\nnow"), one(6, "bo", "COMMENTED", "By the way"), one(8, "cy", "CHANGES_REQUESTED", hosts.CHANGES), one(9, "dee", "DISMISSED"), one(5, "eve", "PENDING")]})
        self.assertEqual(a.answers("t", self.review({"8": "cy"})), [Answer("6", "bo", True, "Fine\nnow", 1767348000, A), Answer("8", "cy", False, "", 1767348000, A, True)])
        a.answer("t", self.PR, "6", True, "", A)
        a.answer("t", self.PR, "6", False, "", A)
        self.assertEqual(self.sent, [("POST", "/repos/o/r/pulls/7/reviews", {"event": "APPROVE", "body": "", "commit_id": A}),
                                     ("POST", "/repos/o/r/pulls/7/reviews", {"event": "REQUEST_CHANGES", "body": "Please change something", "commit_id": A})])

    def test_gitlab(self):
        bo, cy = {"id": 6, "username": "bo", "name": "Bo"}, {"id": 8, "username": "cy.x", "name": "Cy"}
        n = iter(range(1, 50))

        def note(who, body, system=False):
            return {"id": next(n), "author": who, "body": body, "system": system, "created_at": "2026-01-02T10:00:00.000Z"}
        notes = [note({"id": 1, "username": "ann"}, "requested review from @bo and @cy.x", True), note(bo, "approved this merge request", True), note(bo, hosts._answer_text(True, "Fine", A)),
                 note(cy, hosts._answer_text(False, "**No**", B)), note(cy, "a word"), note({"id": 1, "username": "ann"}, "requested review from @cy.x and removed review request for @bo", True)]
        a = self.adapter("gitlab", "https://gitlab.com/g/p.git", "https://gitlab.com/api/v4", {"/merge_requests/7/notes?": notes[::-1], "/merge_requests/7": {"iid": 7, "state": "opened", "reviewers": [{"id": 6}, {"id": 8}]}},
                         lambda m, url, d: (404, {}) if "approve" in url else (201, {}) if m == "POST" else (200, {"reviewers": [{"id": x} for x in d["reviewer_ids"]]}))
        self.assertEqual(a.answers("t", self.review()), [Answer("6", "Bo", True, "Fine", 1767348000, A), Answer("8", "Cy", False, "**No**", 1767348000, B, True)])
        # Taken back there, or said there without a word.
        notes.append(note(bo, "unapproved this merge request", True))
        a = self.adapter("gitlab", "https://gitlab.com/g/p.git", "https://gitlab.com/api/v4", {"/notes?": [*notes, note(cy, "approved this merge request", True)]})
        self.assertEqual(a.answers("t", self.review()), [Answer("8", "Cy", True, "", 1767348000, "")])
        a = self.adapter("gitlab", "https://gitlab.com/g/p.git", "https://gitlab.com/api/v4", {"/merge_requests/7": {"iid": 7, "state": "opened", "reviewers": [{"id": 6}, {"id": 8}]}},
                         lambda m, url, d: (404, {}) if "approve" in url else (201, {}) if m == "POST" else (200, {"reviewers": [{"id": x} for x in d["reviewer_ids"]]}))
        mr = "/projects/g%2Fp/merge_requests/7"
        a.answer("t", self.PR, "6", True, "Fine", A)  # who may not approve says it anyway
        a.answer("t", self.PR, "6", False, "No", A)
        self.assertEqual(self.sent, [("POST", mr + "/approve", {"sha": A}), ("POST", mr + "/notes", {"body": f"**Looks good**\n\nFine\n\n<!-- docs-editor good {A} -->"}),
                                     ("POST", mr + "/unapprove", {}), ("POST", mr + "/notes", {"body": f"**Please change something**\n\nNo\n\n<!-- docs-editor changes {A} -->"})])
        self.sent.clear()
        a.ask_again("t", self.PR, self.CY)
        self.assertEqual(self.sent[0], ("PUT", mr, {"reviewer_ids": [6]}))

    def test_gitea(self):
        def one(n, uid, login, state, **more):
            return {"id": n, "user": {"id": uid, "login": login, "full_name": login.title()}, "state": state, "body": "x", "submitted_at": f"2026-01-02T10:00:0{n}Z", "commit_id": A, **more}
        a = self.adapter("gitea", "https://git.example/o/r.git", "https://git.example/api/v1", {"/pulls/7/reviews?limit=50&page=1": [
            one(1, 6, "bo", "REQUEST_REVIEW"), one(2, 6, "bo", "APPROVED"), one(4, 8, "cy", "REQUEST_REVIEW"), one(3, 8, "cy", "REQUEST_CHANGES"), one(5, 9, "dee", "APPROVED", dismissed=True)], "&page=2": []})
        self.assertEqual(a.answers("t", self.review()), [Answer("6", "Bo", True, "x", 1767348002, A), Answer("8", "Cy", False, "x", 1767348003, A, True)])
        a.answer("t", self.PR, "6", True, "Fine", A)
        a.ask_again("t", self.PR, self.BO)
        self.assertEqual(self.sent, [("POST", "/repos/o/r/pulls/7/reviews", {"event": "APPROVED", "body": "Fine", "commit_id": A}), ("POST", "/repos/o/r/pulls/7/requested_reviewers", {"reviewers": ["bo"]})])

    def test_azure(self):
        bo, cy, dee = (f"{n}" * 8 + "-d9cb-469f-a165-70867728950e" for n in (6, 7, 8))

        def who(uid, name, **more):
            return {"id": uid.upper(), "displayName": name, **more}

        def thread(uid, text, at, **more):
            return {"comments": [{"author": who(uid, "?"), "content": text, "publishedDate": f"2026-01-02T10:00:0{at}.123Z", **more}]}
        pr = {"pullRequestId": 7, "status": "active", "sourceRefName": "refs/heads/docs/ann/x", "targetRefName": "refs/heads/main", "createdBy": who(dee, "Dee"),
              "reviewers": [who(bo, "Bo", vote=10), who(cy, "Cy", vote=-5, isRequired=True), who(dee, "Dee", vote=0), who(A[:8] + bo[8:], "[Docs]\\Team", vote=10, isContainer=True)]}
        a = self.adapter("azure", "https://dev.azure.com/org/pro/_git/re", "https://dev.azure.com", {
            "/pullrequests/7/threads?": {"value": [thread(bo, hosts._answer_text(True, "Old", B), 1), thread(bo, hosts._answer_text(True, "Fine", A), 3), thread(cy, hosts._answer_text(True, "Was fine", A), 2), {"comments": None}]},
            "/pullrequests/7?": pr})
        r = a._review(pr, "main")
        self.assertEqual(a.answers("t", r), [Answer(bo, "Bo", True, "Fine", 1767348003, A), Answer(cy, "Cy", False)], "Cy voted on the host since")
        self.assertNotEqual(r.turn, a._review({**pr, "reviewers": pr["reviewers"][1:]}, "main").turn)
        at, v = "/org/pro/_apis/git/repositories/re/pullrequests/7", "?api-version=7.1"
        a.answer("t", self.PR, cy, False, "No", A)
        self.assertEqual(self.sent, [("PUT", f"{at}/reviewers/{cy}{v}", {"id": cy, "vote": -5, "isRequired": True}),
                                     ("POST", f"{at}/threads{v}", {"comments": [{"parentCommentId": 0, "content": hosts._answer_text(False, "No", A), "commentType": 1}], "status": 4})])
        self.sent.clear()
        a.ask_again("t", self.PR, Person(bo, "bo", "Bo"))
        self.assertEqual(self.sent, [("PATCH", f"{at}/reviewers{v}", [{"id": bo, "vote": 0}])])


class OnAHostTest(unittest.TestCase):
    """Ann, Bo and Dee are editors, Cy is a viewer."""
    H = test_asks.HostAskTest
    PEOPLE = H.PEOPLE
    setUp, tearDown, login, repo, look, listing, fetch, open, begin = H.setUp, H.tearDown, H.login, H.repo, H.look, H.listing, H.fetch, H.open, H.begin

    def test_the_whole_way(self):
        ann, bo = self.begin()
        self.login("dee")
        ask(ann, [bo, "github-4"], "Right?")
        r, branch = self.repo(ann), self.repo(ann).current_branch()
        self.assertEqual(review(bo, branch)["answers"], [])
        d = answer(bo, branch, False, "The numbers are of last year.")
        self.assertEqual((d["status"]["reviews"], self.host.prs[1]["reviews"][0]["state"], self.host.prs[1]["reviews"][0]["commit_id"]), (0, "CHANGES_REQUESTED", r.head()))
        v = review(bo, branch)
        self.assertEqual((v["waiting"], v["asked"], said(v["answers"])), (False, ["Dee"], [("Bo", False, "The numbers are of last year.", False, False)]))
        # Its author's pages hear of it, and the publish window has it.
        self.assertNotEqual(r.news_of_reviews(), r.told)
        s = ann.get("/api/git/status")[2]
        self.assertEqual((said(s["answers"]), s["answers"][0]["account"]), ([("Bo", False, "The numbers are of last year.", False, False)], "github-2"))
        self.assertEqual(r.news_of_reviews(), r.told)
        # A comment is no change of what Bo saw, and other words are.
        put(ann, "guide.md", GUIDE + b'\n<!-- comments\n[abc] on "Hello."\nAnn, 2026-01-02 10:00 UTC: Here?\n-->\n')
        p = ann.post("/api/git/publish/preview")[2]
        self.assertEqual((said(p["answers"])[0][-1], p["files"][0].get("open")), (False, 1))
        put(ann, "guide.md", GUIDE + b"This year's.\n")
        p = ann.post("/api/git/publish/preview")[2]
        self.assertEqual((said(p["answers"])[0][-1], p["files"][0].get("open")), (True, None))
        # Asked again: it waits for Bo again, until he answers.
        ask(ann, [bo, "github-4"], "Right?", title="", again=None)
        self.assertEqual(self.host.prs[1]["asked"], [4], "the same request again asks nobody anew")
        st, _, d = ann.post("/api/git/publish", {"title": "", "review": {"people": [bo.account, "github-4"], "note": "Right?", "again": [bo.account]}})
        self.assertEqual((st, self.host.prs[1]["asked"]), (200, [4, 2]), d)
        v = review(bo, branch)
        self.assertEqual((v["waiting"], [a["again"] for a in v["answers"]]), (True, [True]))
        answer(bo, branch, True, seen=v["tip"])
        v = review(bo, branch)
        self.assertEqual((v["waiting"], said(v["answers"])), (False, [("Bo", True, "", False, False)]))
        # Nobody asks the host for the answers again while nothing happens there.
        self.app.gitsvc.branches.news()
        self.listing(bo, fresh=1)
        self.host.looked.clear()
        for _ in range(3):
            self.app.gitsvc.branches.news()
            self.listing(bo, fresh=1)
        self.assertEqual(self.host.looked, [])

    def test_it_lets_the_host_merge(self):
        ann, bo = self.begin()
        self.host.require_review = True
        ask(ann, [bo])
        d = ann.post("/api/git/publish", {"title": ""})[2]
        self.assertEqual((d["published"], "approving review" in d["reason"]), (False, True))
        answer(bo, self.repo(ann).current_branch())
        self.assertTrue(ann.post("/api/git/publish", {"title": ""})[2]["published"])

    def test_who_cannot_answer(self):
        ann, bo = self.begin()
        r = self.repo(ann)
        r.commit()
        r.backup_push()
        branch = r.current_branch()
        answer(bo, branch, want=404)  # not in review, and so it is not said that there is one
        ask(ann, [bo])
        answer(ann, branch, want=409)
        self.assertEqual(self.login("cy").post("/api/git/answer", {"branch": branch, "good": True})[0], 403)
        for wrong in ({"branch": 5, "good": True}, {"branch": branch}, {"branch": branch, "good": "yes"}, {"branch": branch, "good": True, "note": 5}):
            self.assertEqual(bo.post("/api/git/answer", wrong)[0], 400, wrong)
        # What he had before him is a commit of this draft, or else its newest counts.
        for seen in (git("--git-dir", self.bare, "rev-parse", "main"), "x", 5, None, "0" * 40):
            answer(bo, branch, seen=seen)
            self.assertIn(self.host.prs[1]["reviews"][-1]["commit_id"], (r.head(), git("--git-dir", self.bare, "rev-parse", "main")))

    def test_what_was_written_goes_first(self):
        ann, bo = self.begin()
        ask(ann, [bo])
        branch = self.repo(ann).current_branch()
        self.open(bo, branch)
        put(bo, "guide.md", GUIDE + b"Bo's words.\n")
        d = answer(bo, branch, True, "With a few words of mine")
        self.assertIn("Bo's words.", show(self.bare, branch, "guide.md"))
        self.assertEqual(self.host.prs[1]["reviews"][0]["commit_id"], git("--git-dir", self.bare, "rev-parse", branch))
        self.assertEqual((d["status"]["answer"]["good"], d["status"]["unsent"]), (True, False))


class HostedTest(unittest.TestCase):
    """In a repository the server hosts."""
    H = test_asks.HostedAskTest
    setUp, tearDown, register, repo = H.setUp, H.tearDown, H.register, H.repo
    listing, open, entry, begin, log = H.listing, H.open, H.entry, H.begin, H.log

    def test_the_whole_way(self):
        ann, bo, cy = self.begin()
        ask(ann, [bo, cy], "Right?")
        r, branch = self.repo(ann), self.repo(ann).current_branch()
        seen = r.head()
        d = answer(bo, branch, False, "The numbers")
        self.assertEqual(self.log(branch), f"Bo|Please change something\n\nThe numbers\n\nReview-Answer: changes\nReview-By: {bo.account}\nReview-Of: {seen}")
        self.assertEqual(git("--git-dir", self.cfg.hosted_repo, "diff", "--name-only", f"{branch}^", branch), "")
        self.assertEqual(d["status"]["reviews"], 0)
        v = review(cy, branch)
        self.assertEqual((v["waiting"], v["asked"], said(v["answers"])), (True, ["Cy"], [("Bo", False, "The numbers", False, False)]))
        self.assertNotEqual(r.news_of_reviews(), r.told)
        # Ann goes on meanwhile; his commit comes in with the next look, and nobody helped with the text.
        put(ann, "guide.md", GUIDE + b"Better.\n")
        r.commit()
        r.fetch(force=True)
        p = ann.post("/api/git/publish/preview")[2]
        self.assertEqual((said(p["answers"]), p["helped"]), ([("Bo", False, "The numbers", False, True)], []))
        self.assertEqual(said(ann.get("/api/git/status")[2]["answers"]), [("Bo", False, "The numbers", False, True)])
        # Cy says something else twice, and the last one counts.
        answer(cy, branch, False)
        answer(cy, branch, True, "Ah, I see")
        self.assertEqual(said(review(bo, branch)["answers"]), [("Cy", True, "Ah, I see", False, False), ("Bo", False, "The numbers", False, False)], "(she didn't send hers yet)")
        # Another name in the list asks Bo nothing; asking him again does.
        ask(ann, [bo, cy], "Right now?", title="")
        self.assertFalse(self.entry(bo, branch)["waiting"])
        self.assertTrue(said(review(bo, branch)["answers"])[1][-1])
        for _ in range(2):
            d = ann.post("/api/git/publish", {"title": "", "review": {"people": [bo.account, cy.account], "note": "Right now?", "again": [bo.account, "local-77"]}})[2]
            self.assertIn(f"Review-Again: {bo.account}", self.log(branch))
            self.assertTrue(self.entry(bo, branch)["waiting"], d)
            self.assertFalse(self.entry(cy, branch)["waiting"])
            answer(bo, branch)
            self.assertFalse(self.entry(bo, branch)["waiting"])
        # Taken back and asked anew: what was said before is about another review.
        self.assertEqual(ann.post("/api/git/withdraw")[0], 200)
        answer(bo, branch, want=404)
        ask(ann, [bo, cy])
        v = review(cy, branch)
        self.assertEqual((v["waiting"], v["answers"]), (True, []))
        answer(cy, branch)
        st, _, d = ann.post("/api/git/publish", {"title": "", "review": False})
        self.assertTrue(d["published"], d)
        self.assertNotIn("Cy", git("--git-dir", self.cfg.hosted_repo, "log", "-1", "--format=%B", "main"))

    def test_from_within_the_draft(self):
        ann, bo, _ = self.begin()
        ask(ann, [bo])
        branch = self.repo(ann).current_branch()
        self.open(bo, branch)
        put(bo, "guide.md", GUIDE + b"Bo's words.\n")
        d = answer(bo, branch, True)
        self.assertEqual((d["status"]["answer"]["good"], d["status"]["answer"]["changed"], d["status"]["unsent"]), (True, False, False))
        self.assertEqual(self.open(bo, "")["status"]["on"]["kind"], "main")
        self.repo(ann).fetch(force=True)
        self.assertIn("Bo's words.", open(f"{self.repo(ann).work}/guide.md").read())
        self.assertEqual(said(ann.get("/api/git/status")[2]["answers"]), [("Bo", True, "", False, False)])

    def test_main_moves_meanwhile(self):
        ann, bo, cy = self.begin()
        ask(ann, [bo])
        r, branch = self.repo(ann), self.repo(ann).current_branch()
        answer(bo, branch)
        put(cy, "other.md", b"# Other\n")
        self.assertTrue(cy.post("/api/git/publish", {"title": "Other", "description": ""})[2]["published"])
        self.assertEqual(ann.post("/api/git/update")[0], 200)
        self.assertTrue(ann.get("/api/fs/file?path=other.md")[0] == 200)
        r.backup_push()
        self.assertEqual(said(ann.get("/api/git/status")[2]["answers"]), [("Bo", True, "", False, False)], "what others published is no change of hers")


if __name__ == "__main__":
    unittest.main()
