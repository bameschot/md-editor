"""Helping with somebody's draft that is in review: what is written there is the author's, under the
name of who wrote it, and what didn't get there isn't lost."""

import os
import unittest
from unittest import mock

from app.server import gitcore
from app.server.gitcore import UserRepo
from app.tests import test_branches, test_publish
from app.tests.test_gitcore import EventReader, git, put
from app.tests.test_publish import branches, show

PAGE = b"# Guide\n\nOne.\n\nTwo.\n\nThree.\n"
FAQ = b"# FAQ\n"


def write(c, path, text, want=201, **headers):
    st, _, d = c.request("PUT", "/api/fs/file?path=" + path, text, {"Content-Type": "application/octet-stream", **{k.replace("_", "-"): v for k, v in headers.items()}})
    assert st in (200, 201) if want == 201 else st == want, (st, d)
    return d


class GuestsTest(unittest.TestCase):
    """On a host with pull requests. Ann asks for a review, Bo helps."""
    T = test_branches.BranchesTest
    PEOPLE = {"tok-ann-1": (1, "ann", "editor"), "tok-bo-1": (2, "bo", "editor"), "tok-cy-1": (3, "cy", "editor")}
    setUp, tearDown, login, repo, draft, push, look, open, nav, fetch, listing = T.setUp, T.tearDown, T.login, T.repo, T.draft, T.push, T.look, T.open, T.nav, T.fetch, T.listing

    def begin(self, own=True):
        """(ann, bo, Ann's draft, Bo's repo), with it open at Bo's."""
        ann, bo = self.login(), self.login("bo")
        sent = self.draft(ann, "guide.md", PAGE, review="Guide")
        if own:
            self.draft(bo, "faq.md", FAQ)
        self.open(bo, sent)
        return ann, bo, sent, self.repo(bo)

    def text(self, r, path="guide.md"):
        with open(os.path.join(r.work, path), "rb") as f:
            return f.read()

    def files(self, r):
        return sorted(x for x in os.listdir(r.work) if not x.startswith("."))

    def send(self, r):
        r.commit()
        r._note(r.on, backup=None)
        self.assertTrue(r.backup_due())
        return r.backup_push()

    def over(self, sent, merged=True):
        """Ann's request ends on the host."""
        if merged:
            self.assertTrue(self.host.merge(1))
            git("--git-dir", self.bare, "update-ref", "-d", f"refs/heads/{sent}")
        else:
            self.host.prs[1]["state"] = "closed"
        self.look()

    # ---- writing there ------------------------------------------------------------------------------

    def test_a_fix_reaches_the_author(self):
        ann, bo, sent, r = self.begin()
        self.assertEqual((r.current_branch(), r.draft() != sent, r.status()["unsent"]), (sent, True, False))
        write(bo, "guide.md", PAGE.replace(b"Two.", b"Two, by Bo."), X_Work=sent)
        self.assertTrue(r.status()["unsent"])
        r.first_change -= gitcore.REVIEW_COMMIT
        self.assertTrue(r.commit_due())
        self.assertTrue(self.send(r))
        s = r.status()
        self.assertEqual((s["unsent"], s["behind"], s["pr"], s["backup"]["ok"]), (False, 0, None, True))
        self.assertFalse(r.backup_due())
        self.assertEqual(git("--git-dir", self.bare, "log", "-1", "--format=%an <%ae>", sent), "Bo <bo@example.com>")
        # Ann has it, next to what she wrote meanwhile.
        put(ann, "guide.md", PAGE.replace(b"Three.", b"Three, by Ann."))
        a = self.repo(ann)
        ev = EventReader(self.run_.port, ann.cookie)
        ev.next("status")
        self.fetch(a)
        d = ev.next("draft")[1]
        ev.close()
        self.assertEqual((d["authors"], d["of"]), (["Bo"], ""))
        both = PAGE.replace(b"Two.", b"Two, by Bo.").replace(b"Three.", b"Three, by Ann.")
        self.assertEqual(self.text(a), both)
        # And hers comes back to him.
        self.assertTrue(self.send(a))
        self.fetch(r)
        self.assertEqual((self.text(r), r.status()["unsent"]), (both, False))
        # Bo's own draft never had any of it.
        self.open(bo, "")
        self.assertEqual(self.files(r), ["README.md", "faq.md"])
        self.assertEqual((r._guests(), r.ref_exists(f"refs/heads/{sent}")), ([], False))

    def test_credit(self):
        ann, bo, sent, r = self.begin()
        put(bo, "guide.md", PAGE.replace(b"Two.", b"Two, by Bo."))
        self.assertTrue(self.send(r))
        a = self.repo(ann)
        self.fetch(a)
        self.assertEqual(ann.post("/api/git/publish/preview", {})[2]["helped"], ["Bo"])
        self.assertTrue(a.publish("Guide", "For all")["published"])
        said = git("--git-dir", self.bare, "log", "-1", "--format=%B", "main")
        self.assertTrue(said.endswith("\n\nCo-authored-by: Bo <bo@example.com>"), said)
        self.assertNotIn("Ann", said)

    def test_who_only_commented(self):
        """No credit for a question, and the author's page says that it was one."""
        ann, bo, sent, r = self.begin()
        said = PAGE + b"\n<!-- comments\n[k3fa] on \"Two.\"\nBo, 2027-01-04 10:12 UTC: Is it?\n-->\n"
        self.assertFalse(r.status()["wrote"])
        put(bo, "guide.md", said)
        self.assertTrue(self.send(r))
        self.assertTrue(r.status()["wrote"])
        a = self.repo(ann)
        ev = EventReader(self.run_.port, ann.cookie)
        ev.next("status")
        self.fetch(a)
        d = ev.next("draft")[1]
        self.assertEqual((d["authors"], d["files"], d["talk"], d["title"]), (["Bo"], [], ["guide.md"], "Guide"))
        self.assertEqual(ann.post("/api/git/publish/preview", {})[2]["helped"], [])
        # Then a word too.
        put(bo, "guide.md", said.replace(b"Three.", b"Three, by Bo."))
        self.assertTrue(self.send(r))
        self.fetch(a)
        d = ev.next("draft")[1]
        ev.close()
        self.assertEqual((d["files"], d["talk"]), (["guide.md"], []))
        self.assertEqual(ann.post("/api/git/publish/preview", {})[2]["helped"], ["Bo"])

    def test_only_the_author_publishes(self):
        _, bo, sent, r = self.begin()
        put(bo, "guide.md", PAGE + b"\nMore.\n")
        r.commit()
        for path, body in (("publish/preview", {}), ("publish", {"title": "x"}), ("publish", {"title": "x", "review": {"people": []}}), ("withdraw", {}), ("discard", {"path": "guide.md"})):
            st, _, d = bo.post("/api/git/" + path, body)
            self.assertEqual(st, 409, (path, d))
            self.assertIn("go back to your own pages first", d["error"])
        self.assertNotIn("guide.md", git("--git-dir", self.bare, "ls-tree", "--name-only", "main").split())

    def test_main_is_not_taken_into_it(self):
        _, bo, sent, r = self.begin()
        self.push("main", {"news.md": b"# News\n"})
        self.fetch(r)
        self.assertEqual(r.status()["behind"], 0)
        self.assertFalse(bo.post("/api/git/update", {})[2]["merged"])
        self.assertNotIn("news.md", os.listdir(r.work))

    def test_what_is_late_for_the_own_draft(self):
        _, bo, sent, r = self.begin()
        self.assertEqual(write(bo, "faq.md", b"late", 409, X_Work="")["work"], sent)
        self.open(bo, "")
        self.assertEqual(write(bo, "guide.md", b"late", 409, X_Work=sent)["work"], "")

    def test_what_changed_there(self):
        ann, bo = self.login(), self.login("bo")
        self.push("main", {"old.md": b"# Old\n", "same.md": b"# Same\n"})
        ann.post("/api/git/fetch", {})
        ann.post("/api/git/update", {})
        put(ann, "old.md", b"# Old\n\nNew words.\n")
        sent = self.draft(ann, "guide.md", PAGE, review="Guide")
        self.open(bo, sent)
        base = git("--git-dir", self.bare, "merge-base", "main", sent)

        def was(path):
            return bo.get("/api/site/page?path=" + path)[2].get("was")
        self.assertEqual([was(x) for x in ("old.md", "guide.md", "same.md")], [{"since": base, "from": "old.md"}, {"since": base, "from": None}, None])
        put(bo, "same.md", b"# Same\n\nNot quite.\n")  # not committed yet
        self.assertEqual(was("same.md"), {"since": base, "from": "same.md"})
        self.assertEqual(sorted(bo.get("/api/git/status")[2]["paths"]), ["guide.md", "old.md", "same.md"])

    def test_two_helpers(self):
        ann, bo, sent, r = self.begin(own=False)
        cy = self.login("cy")
        self.open(cy, sent)
        c = self.repo(cy)
        put(bo, "guide.md", PAGE.replace(b"One.", b"One, by Bo."))
        put(cy, "guide.md", PAGE.replace(b"Three.", b"Three, by Cy."))
        self.assertTrue(self.send(r))
        self.assertTrue(self.send(c), "taken in, and sent with it")
        both = PAGE.replace(b"One.", b"One, by Bo.").replace(b"Three.", b"Three, by Cy.")
        self.assertEqual((show(self.bare, sent, "guide.md").encode() + b"\n", self.text(c)), (both, both))

    def test_the_same_lines(self):
        ann, bo, sent, r = self.begin()
        put(bo, "guide.md", PAGE.replace(b"Two.", b"Two, by Bo."))
        r.commit()
        self.push(sent, {"guide.md": PAGE.replace(b"Two.", b"Two, by Dee.")}, start=sent)
        self.fetch(r)
        self.assertEqual(r.status()["clash"], {"authors": ["Dee"]})
        self.assertFalse(r.backup_due())
        st, _, d = bo.post("/api/git/update", {})
        self.assertEqual((st, d["conflicts"], d["shared"], d["upstream"]), (409, ["guide.md"], True, "Dee"))
        st, _, d = bo.post("/api/git/resolve", {"ours": d["ours"], "theirs": d["theirs"], "choices": {"guide.md": {"content": PAGE.replace(b"Two.", b"Two, by both.").decode()}}})
        self.assertEqual((st, d.get("merged")), (200, True))
        self.assertTrue(self.send(r))
        self.assertIn("Two, by both.", show(self.bare, sent, "guide.md"))

    def test_send_now(self):
        _, bo, sent, r = self.begin()
        put(bo, "guide.md", PAGE + b"\nMore.\n")
        d = bo.post("/api/git/commit", {})[2]
        self.assertEqual((d["sent"], d["status"]["unsent"]), (True, False))
        self.assertIn("More.", show(self.bare, sent, "guide.md"))
        self.open(bo, "")
        self.assertIsNone(bo.post("/api/git/commit", {})[2]["sent"])

    # ---- leaving ----------------------------------------------------------------------------------

    def test_leaving_sends_it(self):
        _, bo, sent, r = self.begin()
        put(bo, "guide.md", PAGE + b"\nMore.\n")  # not committed yet
        self.open(bo, "")
        self.assertIn("More.", show(self.bare, sent, "guide.md"))
        self.assertEqual(r._guests(), [])

    def test_left_while_the_host_was_away(self):
        ann, bo, sent, r = self.begin()
        put(bo, "guide.md", PAGE.replace(b"Two.", b"Two, by Bo."))
        with mock.patch.object(UserRepo, "_push_branch", return_value="could not connect"):
            self.open(bo, "")
        self.assertEqual(r._guests(), [sent])
        self.assertEqual(r.current_branch(), r.draft())
        # It is still there when that draft is opened again, before or after it was sent.
        self.open(bo, sent)
        self.assertIn(b"Two, by Bo.", self.text(r))
        with mock.patch.object(UserRepo, "_push_branch", return_value="could not connect"):
            self.open(bo, "")
        self.push(sent, {"guide.md": PAGE.replace(b"Three.", b"Three, by Dee.")}, start=sent)
        r._note(sent, backup=None)
        self.assertTrue(r.backup_due())
        self.assertTrue(r.backup_push())
        self.assertEqual(show(self.bare, sent, "guide.md").encode() + b"\n", PAGE.replace(b"Two.", b"Two, by Bo.").replace(b"Three.", b"Three, by Dee."))
        self.assertFalse(r.backup_due())
        self.open(bo, sent)
        self.assertIn(b"Three, by Dee.", self.text(r))

    def test_after_a_restart(self):
        _, bo, sent, r = self.begin()
        put(bo, "guide.md", PAGE + b"\nMore.\n")
        again = UserRepo(self.app.gitsvc, r.account, r.work, False)
        again.look()
        self.assertEqual((again.opened()["branch"], again.guest()["person"], again.commit_due()), (sent, "Ann", True))
        # What was open is no longer known: back to the own work, and nothing is thrown away.
        again.commit()
        st = gitcore.util.read_json(r.state_path)
        for k in ("away", "drafts"):
            st.pop(k)
        gitcore.util.write_json(r.state_path, st)
        lost = UserRepo(self.app.gitsvc, r.account, r.work, False)
        lost.look()
        self.assertTrue(lost.on_bundle(lost.current_branch()))
        self.assertIn(sent, git("for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads", cwd=r.work).splitlines())

    def test_a_name_that_cant_be_here(self):
        """A branch "docs" and one "docs/…" can't be in one repository: that one is there to read."""
        ann, bo = self.login(), self.login("bo")
        put(bo, "faq.md", FAQ)
        self.repo(bo).commit()
        self.push("docs", {"a.md": b"# A\n"})
        ann.get("/api/fs/tree")
        self.host.prs[7] = {"number": 7, "head": "docs", "base": "main", "title": "Docs", "body": "", "state": "open", "merged": False, "by": (1, "ann"), "asked": []}
        self.app.gitsvc.branches.news()
        on = self.open(bo, "docs")["status"]["on"]
        self.assertEqual((on["branch"], on["readonly"]), ("docs", True))
        self.open(bo, "")

    # ---- the review ends --------------------------------------------------------------------------

    def test_published_with_all_of_it(self):
        ann, bo, sent, r = self.begin()
        put(bo, "guide.md", PAGE + b"\nMore.\n")
        self.assertTrue(self.send(r))
        self.over(sent)
        ev = EventReader(self.run_.port, bo.cookie)
        ev.next("status")
        self.fetch(r)
        d = ev.next("guest")[1]
        ev.close()
        self.assertEqual((d["how"], d["person"], d["moved"], d["check"]), ("published", "Ann", [], []))
        self.assertEqual((r.away(), r.draft(), r.status()["over"], r._guests()), (None, r.current_branch(), [sent], []))
        self.assertEqual(self.text(r, "faq.md"), FAQ)

    def test_published_without_the_last_of_it(self):
        for own in (True, False):
            with self.subTest(own_draft=own):
                self.tearDown()
                self.setUp()
                ann, bo, sent, r = self.begin(own)
                put(bo, "guide.md", PAGE.replace(b"One.", b"One, by Bo."))
                self.assertTrue(self.send(r))
                put(bo, "guide.md", PAGE.replace(b"One.", b"One, by Bo.").replace(b"Three.", b"Three, too late."))  # not committed yet
                put(bo, "new.md", b"# New\n")
                self.over(sent)
                ev = EventReader(self.run_.port, bo.cookie)
                ev.next("status")
                self.fetch(r)
                d = ev.next("guest")[1]
                ev.close()
                self.assertEqual((d["moved"], d["check"]), (["guide.md", "new.md"], []))
                self.assertEqual(self.text(r), PAGE.replace(b"One.", b"One, by Bo.").replace(b"Three.", b"Three, too late."))
                self.assertTrue(r.on_bundle(r.current_branch()))
                self.assertEqual(sorted(f["path"] for f in bo.post("/api/git/publish/preview", {})[2]["files"]), ["faq.md", "guide.md", "new.md"] if own else ["guide.md", "new.md"])
                self.assertNotIn(sent, branches(self.bare), "nothing is put up again")

    def test_the_same_lines_in_the_own_draft(self):
        ann, bo = self.login(), self.login("bo")
        self.push("main", {"guide.md": PAGE})
        for c in (ann, bo):
            c.post("/api/git/fetch", {})
            c.post("/api/git/update", {})
        put(bo, "guide.md", PAGE.replace(b"Two.", b"Two, in Bo's own."))
        self.repo(bo).commit()
        sent = self.draft(ann, "guide.md", PAGE.replace(b"One.", b"One, by Ann."), review="Guide")
        self.open(bo, sent)
        r = self.repo(bo)
        put(bo, "guide.md", PAGE.replace(b"One.", b"One, by Ann.").replace(b"Two.", b"Two, in Ann's."))
        self.over(sent)
        ev = EventReader(self.run_.port, bo.cookie)
        ev.next("status")
        self.fetch(r)
        d = ev.next("guest")[1]
        ev.close()
        self.assertEqual((d["moved"], d["check"]), (["guide.md"], ["guide.md"]))
        self.assertEqual(self.text(r), PAGE.replace(b"One.", b"One, by Ann.").replace(b"Two.", b"Two, in Ann's."))
        self.assertIn("Bo's own", git("log", "-p", "--format=%s", "--", "guide.md", cwd=r.work), "the other one is in the history")

    def test_taken_back(self):
        """It is Ann's alone again: what Bo had not sent yet goes there, not into his pages."""
        ann, bo, sent, r = self.begin()
        put(bo, "guide.md", PAGE + b"\nMore.\n")
        self.over(sent, merged=False)
        self.fetch(r)
        self.assertIsNone(r.away())
        self.assertIn("More.", show(self.bare, sent, "guide.md"))
        self.assertEqual((self.files(r), r.status()["over"]), (["README.md", "faq.md"], []))
        self.fetch(self.repo(ann))
        self.assertIn(b"More.", self.text(self.repo(ann)))

    def test_back_again_at_once(self):
        """Left and opened again before the host was asked anew: what was just sent is there, and what was
        deleted stays away."""
        ann, bo, sent, r = self.begin()
        two = PAGE.replace(b"Two.", b"Two, by Bo.")
        write(bo, "guide.md", two, X_Work=sent)
        write(bo, "more.md", b"# More\n", X_Work=sent)
        self.open(bo, "")
        # Who reads it sees it already.
        self.assertEqual(sorted(p["path"] for p in bo.get("/api/git/reviews?branch=" + sent)[2]["reviews"][0]["pages"]), ["guide.md", "more.md"])
        self.open(bo, sent)
        self.assertEqual(self.text(r), two)
        self.assertEqual(bo.post("/api/fs/move", {"from": "more.md", "to": ".trash/more.md"})[0], 200)
        self.open(bo, "")
        # The same where the mirror couldn't be told.
        with mock.patch.object(type(self.app.mirror), "take"):
            self.open(bo, sent)
            self.assertEqual(self.files(r), ["README.md", "guide.md"])
            write(bo, "guide.md", two + b"\nAnd on.\n", X_Work=sent)
            self.open(bo, "")
            self.assertEqual(r._guests(), [sent])
            self.open(bo, sent)
            self.assertIn(b"And on.", self.text(r))
            self.open(bo, "")
        self.look()
        self.fetch(r)
        self.assertEqual((r._guests(), r.ref_exists(f"refs/heads/{sent}")), ([], False))
        self.assertIn("And on.", show(self.bare, sent, "guide.md"))

    def test_left_with_a_conflict(self):
        """It can't be sent, and doesn't get there by itself: that is said, also when it was left."""
        ann, bo, sent, r = self.begin()
        write(bo, "guide.md", PAGE.replace(b"Two.", b"Two, by Bo."), X_Work=sent)
        r.commit()
        put(ann, "guide.md", PAGE.replace(b"Two.", b"Two, by Ann."))
        self.send(self.repo(ann))
        self.look()
        st, _, d = bo.post("/api/git/answer", {"branch": sent, "good": True, "note": ""})
        self.assertEqual(st, 409)
        self.assertIn("Ann changed this draft in the same places as you did", d["error"])
        self.open(bo, "")
        stuck, = r.status()["stuck"]
        self.assertEqual((stuck["branch"], stuck["person"], stuck["title"], stuck["why"], stuck["who"]), (sent, "Ann", "Guide", "clash", ["Ann"]))
        self.assertEqual(r._to_send(), [])  # as long as nothing changed there
        st, _, d = bo.post("/api/git/answer", {"branch": sent, "good": True, "note": ""})
        self.assertIn("Ann changed this draft", d["error"])
        # Opened again, it is the open draft's to say.
        s = self.open(bo, sent)["status"]
        self.assertEqual((s["stuck"], s["clash"]), ([], {"authors": ["Ann"]}))
        self.open(bo, "")
        # Ann takes her words back: now it goes.
        put(ann, "guide.md", PAGE + b"\nMore.\n")
        self.send(self.repo(ann))
        self.look()
        self.fetch(r)
        r._note(sent, backup=None)
        self.assertEqual(r._to_send(), [sent])
        self.assertTrue(r.backup_push())
        self.assertEqual(r.status()["stuck"], [])
        self.assertIn("Two, by Bo.", show(self.bare, sent, "guide.md"))

    def test_left_without_a_login(self):
        ann, bo, sent, r = self.begin()
        write(bo, "guide.md", PAGE + b"\nMore.\n", X_Work=sent)
        with mock.patch.object(UserRepo, "_remote", lambda s: None):
            self.open(bo, "")
            self.assertEqual([x["why"] for x in r.status()["stuck"]], ["login"])
        self.assertEqual(r.status()["stuck"], [])
        with mock.patch.object(UserRepo, "_push_branch", return_value="could not connect"):
            self.assertFalse(r.backup_push())
        self.assertEqual([(x["why"], x["error"]) for x in r.status()["stuck"]], [("error", "could not connect")])

    def test_the_record_is_lost(self):
        """What was sent isn't known any more: nothing passes for sent."""
        ann, bo, sent, r = self.begin()
        two = PAGE.replace(b"Two.", b"Two, by Bo.")
        write(bo, "guide.md", two, X_Work=sent)
        with mock.patch.object(UserRepo, "_remote", lambda s: None):
            self.open(bo, "")
        r.drafts[sent].pop("had")
        with mock.patch.object(UserRepo, "_remote", lambda s: None):
            self.open(bo, sent)
            self.assertEqual(self.text(r), two)
            r.drafts[sent].pop("had")
            self.over(sent)
            self.fetch(r)
        self.assertIn("guide.md", r.ended["moved"])
        self.assertIn(b"Two, by Bo.", self.text(r))

    def test_too_late_for_what_was_published(self):
        """Sent after the host merged it: it is in no published page, and the author may be done with the draft."""
        ann, bo, sent, r = self.begin()
        self.assertTrue(self.host.merge(1))  # (its branch stays)
        self.look()
        self.fetch(self.repo(ann))
        write(bo, "guide.md", PAGE.replace(b"Two.", b"Two, by Bo."), X_Work=sent)
        self.assertTrue(self.send(r))
        self.fetch(r)
        self.assertEqual((r.ended["how"], r.ended["moved"], r.ended["check"]), ("published", ["guide.md"], []))
        self.assertEqual(self.text(r), PAGE.replace(b"Two.", b"Two, by Bo."))

    def test_over_after_it_was_left(self):
        ann, bo, sent, r = self.begin()
        put(bo, "guide.md", PAGE + b"\nToo late.\n")
        with mock.patch.object(UserRepo, "_push_branch", return_value="could not connect"):
            self.open(bo, "")
        self.over(sent)
        self.fetch(r)
        self.assertIn(b"Too late.", self.text(r))
        self.assertEqual((r._guests(), self.text(r, "faq.md")), ([], FAQ))

    def test_the_host_cant_say(self):
        _, bo, sent, r = self.begin()
        put(bo, "guide.md", PAGE + b"\nMore.\n")
        self.over(sent)
        adapter = self.app.auth.adapter
        with mock.patch.object(adapter, "pr_state", side_effect=gitcore.HostError("busy")):
            self.fetch(r)
            self.assertEqual(r.guest()["branch"], sent)
        self.fetch(r)
        self.assertIsNone(r.guest())
        self.assertIn(b"More.", self.text(r))

    def test_merged_on_the_host_while_it_is_sent(self):
        """Nothing is put onto a branch that was made anew, or is gone."""
        _, bo, sent, r = self.begin()
        put(bo, "guide.md", PAGE + b"\nMore.\n")
        r.commit()
        self.assertTrue(self.host.merge(1))
        git("--git-dir", self.bare, "update-ref", "-d", f"refs/heads/{sent}")
        r._note(sent, backup=None)
        self.assertFalse(r.backup_push())
        self.assertNotIn(sent, branches(self.bare))

    def test_the_branch_was_deleted(self):
        """The host still says the request is open, but there is nowhere to send anything."""
        _, bo, sent, r = self.begin()
        put(bo, "guide.md", PAGE + b"\nMore.\n")
        git("--git-dir", self.bare, "update-ref", "-d", f"refs/heads/{sent}")
        self.look()
        self.fetch(r)
        self.assertIsNone(r.guest())
        self.assertNotIn(sent, branches(self.bare))
        d = r.status()["on"]["ended"]
        self.assertEqual((d["how"], d["moved"]), ("withdrawn", ["guide.md"]))
        self.assertIn(b"More.", self.text(r))


class HostedGuestsTest(unittest.TestCase):
    """The repository is on this server: no pull requests."""
    T = test_publish.HostedPublishTest
    setUp, tearDown, register, repo = T.setUp, T.tearDown, T.register, T.repo

    def begin(self):
        ann, bo = self.register("ann"), self.register("bob")
        put(ann, "guide.md", PAGE)
        put(bo, "faq.md", FAQ)
        a, r = self.repo(ann), self.repo(bo)
        a.commit(), r.commit()
        st, _, d = ann.post("/api/git/publish", {"title": "Guide", "review": {"people": []}})
        self.assertEqual(st, 200, d)
        sent = a.current_branch()
        self.assertEqual(bo.post("/api/git/open", {"branch": sent})[0], 200)
        return ann, bo, a, r, sent

    def fetch(self, r):
        self.app.mirror.last_try = 0
        return r.fetch()

    def test_help_and_publish(self):
        ann, bo, a, r, sent = self.begin()
        put(bo, "guide.md", PAGE.replace(b"Two.", b"Two, by Bob."))
        self.assertTrue(bo.post("/api/git/commit", {})[2]["sent"])
        self.fetch(a)
        self.assertTrue(a.in_review())
        put(bo, "guide.md", PAGE.replace(b"Two.", b"Two, by Bob.") + b"\nToo late.\n")
        self.assertTrue(ann.post("/api/git/publish", {"title": "Guide"})[2]["published"])
        self.assertIn("Co-authored-by: ", git("--git-dir", self.cfg.hosted_repo, "log", "-1", "--format=%B", "main"))
        self.fetch(r)
        self.assertIsNone(r.away())
        self.assertEqual(r.status()["over"], [sent])
        self.assertEqual([f["path"] for f in r.publish_preview()["files"]], ["faq.md", "guide.md"])

    def test_taken_back(self):
        ann, bo, a, r, sent = self.begin()
        put(bo, "guide.md", PAGE + b"\nMore.\n")
        self.assertEqual(ann.post("/api/git/withdraw", {})[0], 200)
        self.fetch(r)
        self.assertIsNone(r.away())
        self.assertEqual([f["path"] for f in r.publish_preview()["files"]], ["faq.md"])
        self.assertIn("More.", show(self.cfg.hosted_repo, sent, "guide.md"))
        self.assertFalse(a.in_review())
        self.fetch(a)
        self.assertEqual([f["path"] for f in a.publish_preview()["files"]], ["guide.md"])


if __name__ == "__main__":
    unittest.main()
