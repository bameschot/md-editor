"""A draft that others add to: on the host, or with git. Nothing they push is lost, whenever it comes."""

import json
import os
import time
import unittest
from unittest import mock

from app.server import config, gitcore, util
from app.server.gitcore import GitCoreError, UserRepo
from app.tests import test_gitcore, test_publish
from app.tests.support import Running, tempdir
from app.tests.test_gitcore import TODAY, EventReader, git, put
from app.tests.test_publish import branches, show

PAGE = b"# Guide\n\nOne.\n\nTwo.\n\nThree.\n"


def note(key, who, text, at="2027-01-04 10:12"):
    return f'[{key}] on the page\n{who}, {at} UTC: {text}'


def noted(page, *threads):
    return (page.decode().rstrip() + "\n\n<!-- comments\n" + "\n\n".join(threads) + "\n-->\n").encode()


class TogetherTest(unittest.TestCase):
    """On a host with pull requests. Ann writes in the editor; Bo pushes to her branch."""
    T = test_publish.TokenPublishTest
    PEOPLE, setUp, tearDown, login, draft, upstream, trips = T.PEOPLE, T.setUp, T.tearDown, T.login, T.draft, T.upstream, T.trips

    def bo(self, branch, files: dict, message="Bo helps"):
        w = os.path.join(self.tmp.name, "bo")
        if not os.path.isdir(w):
            git("clone", "-q", self.bare, w)
        git("fetch", "-q", "--prune", "origin", cwd=w)
        git("checkout", "-q", "-B", "work", f"origin/{branch}", cwd=w)
        for path, text in files.items():
            if callable(text):  # a change of what is there
                with open(os.path.join(w, path), "rb") as f:
                    text = text(f.read())
            with open(os.path.join(w, path), "wb") as f:
                f.write(text)
        git("add", "-A", cwd=w)
        git("commit", "-q", "--author", "Bo <bo@example.com>", "-m", message, cwd=w)
        git("push", "-q", "origin", f"HEAD:refs/heads/{branch}", cwd=w)
        return git("rev-parse", "HEAD", cwd=w)

    def review(self, page=PAGE):
        """A draft of Ann's that waits for a review."""
        c = self.login()
        r = self.draft(c, "guide.md", page)
        self.assertTrue(r.publish("Write the guide", "", True)["review"])
        return c, r, r.current_branch()

    def text(self, r, path="guide.md"):
        with open(os.path.join(r.work, path), "rb") as f:
            return f.read()

    def fetch(self, r):
        """The background fetch, with what upstream has now."""
        self.app.mirror.last_try = 0
        return r.fetch()

    # ---- taking it in --------------------------------------------------------------------------

    def test_what_others_push_comes_back(self):
        c, r, branch = self.review()
        ev = EventReader(self.run_.port, c.cookie)
        ev.next("status")
        put(c, "guide.md", PAGE.replace(b"One.", b"One, by Ann."))  # not committed yet
        self.bo(branch, {"guide.md": PAGE.replace(b"Three.", b"Three, by Bo."), "faq.md": b"# FAQ\n"})
        self.fetch(r)
        both = PAGE.replace(b"One.", b"One, by Ann.").replace(b"Three.", b"Three, by Bo.")
        self.assertEqual((self.text(r), self.text(r, "faq.md")), (both, b"# FAQ\n"))
        said = ev.next("draft")[1]
        self.assertEqual((said["authors"], said["files"]), (["Bo"], ["faq.md", "guide.md"]))
        ev.close()
        self.assertEqual(r.status()["pending"], 0)
        # And it goes back with Ann's part: a plain push, on top of his.
        r._note(branch, backup={**r.backup, "at": 0})
        self.assertTrue(r.backup_due() and r.backup_push())
        self.assertEqual(show(self.bare, branch, "guide.md").encode() + b"\n", both)
        self.assertIn("Bo helps", git("--git-dir", self.bare, "log", "--format=%s", branch))

    def test_comments_of_both(self):
        c, r, branch = self.review(noted(PAGE, note("a", "Ann", "Right?")))
        put(c, "guide.md", noted(PAGE, note("a", "Ann", "Right?"), note("b", "Ann", "And this?")))
        self.bo(branch, {"guide.md": noted(PAGE, note("a", "Ann", "Right?") + "\nBo, 2027-01-04 11:00 UTC: Yes.", note("c", "Bo", "A typo"))})
        self.fetch(r)
        got = self.text(r).decode()
        for words in ("Right?\nBo, 2027-01-04 11:00 UTC: Yes.", "And this?", "A typo"):
            self.assertIn(words, got)
        self.assertEqual(got.count("<!-- comments"), 1)
        self.assertIsNone(r.status()["clash"])

    def test_the_same_lines(self):
        c, r, branch = self.review()
        put(c, "guide.md", PAGE.replace(b"Two.", b"Two, says Ann."))
        tip = self.bo(branch, {"guide.md": PAGE.replace(b"Two.", b"Two, says Bo.")})
        self.fetch(r)
        self.assertIn(b"says Ann", self.text(r), "nothing changed by itself")
        self.assertEqual(r.status()["clash"], {"authors": ["Bo"]})
        r._note(branch, backup={**r.backup, "at": 0})
        self.assertFalse(r.backup_due(), "no push that can only be refused")
        st, _, d = c.post("/api/git/update")
        self.assertEqual((st, d["upstream"], d["shared"], d["conflicts"]), (409, "Bo", True, ["guide.md"]))
        self.assertEqual(d["theirs"], tip)
        st, _, out = c.post("/api/git/resolve", {"ours": d["ours"], "theirs": d["theirs"], "choices": {"guide.md": {"content": PAGE.replace(b"Two.", b"Two, say both.").decode()}}})
        self.assertEqual(st, 200, out)
        self.assertEqual((out["status"]["clash"], r.backup_due()), (None, True))
        self.assertTrue(r.backup_push())
        self.assertIn("Two, say both.", show(self.bare, branch, "guide.md"))
        self.assertIn("what Bo added to", git("--git-dir", self.bare, "log", "-1", "--format=%s", branch))

    def test_a_clash_when_publishing(self):
        c, r, branch = self.review()
        put(c, "guide.md", PAGE.replace(b"Two.", b"Two, says Ann."))
        self.bo(branch, {"guide.md": PAGE.replace(b"Two.", b"Two, says Bo.")})
        st, _, d = c.post("/api/git/publish", {"title": "T"})
        self.assertEqual((st, d["shared"], d["publishing"]), (409, True, True))
        # He goes on meanwhile: what was chosen is for something that is not the newest any more.
        self.bo(branch, {"guide.md": PAGE.replace(b"Two.", b"Two, says Bo again.")})
        r.fetch(force=True)
        st, _, e = c.post("/api/git/resolve", {"ours": d["ours"], "theirs": d["theirs"], "choices": {"guide.md": {"take": "theirs"}}})
        self.assertEqual((st, e["conflicts"], e["shared"]), (409, ["guide.md"], True))
        self.assertNotEqual(e["theirs"], d["theirs"])
        st, _, out = c.post("/api/git/resolve", {"ours": e["ours"], "theirs": e["theirs"], "choices": {"guide.md": {"take": "theirs"}}})
        self.assertEqual(st, 200, out)
        st, _, out = c.post("/api/git/publish", {"title": "T"})
        self.assertEqual((st, out["published"]), (200, True))
        self.assertIn("says Bo again", show(self.bare, "main", "guide.md"))

    # ---- publishing ----------------------------------------------------------------------------

    def test_publishing_takes_it_along(self):
        c, r, branch = self.review()
        put(c, "guide.md", PAGE.replace(b"One.", b"One, by Ann."))
        self.bo(branch, {"guide.md": PAGE.replace(b"Three.", b"Three, by Bo.")})
        st, _, out = c.post("/api/git/publish", {"title": "T"})
        self.assertEqual((st, out["published"], out["kept_draft"]), (200, True, False), out)
        got = show(self.bare, "main", "guide.md")
        self.assertIn("One, by Ann.", got)
        self.assertIn("Three, by Bo.", got)
        self.assertEqual(branches(self.bare), ["main"])

    def test_asking_again_overwrites_nothing(self):
        c, r, branch = self.review()
        put(c, "guide.md", PAGE.replace(b"One.", b"One, by Ann."))
        his = self.bo(branch, {"guide.md": PAGE.replace(b"Three.", b"Three, by Bo.")})
        self.assertTrue(r.publish("T", "", True)["review"])
        self.assertEqual(git("--git-dir", self.bare, "merge-base", his, branch), his, "still in the branch")

    def test_somebody_pushing_at_any_step(self):
        """Just before each trip to the host: what Bo adds is published too, or goes on in the draft, or
        is still on his branch there."""
        for what in ("fetch", "push", "GET pull", "PUT merge", "delete"):
            with self.subTest(what):
                self.tearDown(), self.setUp()
                c, r, branch = self.review()
                put(c, "guide.md", PAGE.replace(b"One.", b"One, by Ann."))
                came = []
                st, out, _ = self.trips(c, {what: lambda: came.append(self.bo(branch, {"guide.md": lambda t: t.replace(b"Three.", b"Three, by Bo."), "bo.md": b"# Bo\n"}))})
                self.assertEqual((st, out["published"], len(came)), (200, True, 1), out)
                self.assertIn("One, by Ann.", show(self.bare, "main", "guide.md"))
                if "bo.md" in git("--git-dir", self.bare, "ls-tree", "--name-only", "main").split():
                    self.assertFalse(out["kept_draft"])
                    self.assertEqual(r.current_branch(), "main")
                else:
                    self.assertTrue(out["kept_draft"], "his is the next draft")
                    self.assertIn(b"Three, by Bo.", self.text(r))
                    self.assertIn(b"One, by Ann.", self.text(r))
                    self.assertEqual({f["path"] for f in r.publish_preview()["files"]}, {"guide.md", "bo.md"})
                    self.assertTrue(r.publish("Bo's part", "")["published"])
                    self.assertIn("Three, by Bo.", show(self.bare, "main", "guide.md"))

    def test_merged_on_the_host_with_their_part(self):
        c, r, branch = self.review()
        self.bo(branch, {"guide.md": PAGE.replace(b"Three.", b"Three, by Bo.")})
        self.assertTrue(self.host.merge(1))
        r.fetch(force=True)
        self.assertEqual((r.current_branch(), r.pr, r.status()["changed"]), ("main", None, 0))
        self.assertIn(b"Three, by Bo.", self.text(r))

    # ---- pace ------------------------------------------------------------------------------------

    def test_a_review_goes_faster(self):
        c = self.login()
        r = self.draft(c, "guide.md", PAGE)
        put(c, "guide.md", PAGE + b"\nMore.\n")
        r.fetched_at = now = time.time()

        def due(after):
            with mock.patch.object(util, "now", lambda: now + after):
                return r.commit_due(), r.fetch_due()

        self.assertEqual(due(70), (False, False))
        self.assertTrue(r.publish("T", "", True)["review"])
        put(c, "guide.md", PAGE + b"\nEven more.\n")
        r.fetched_at = now = time.time()
        self.assertEqual((due(20), due(70)), ((False, False), (True, True)))
        # Whether she may still be here is not asked every time.
        asked = []
        r.checked_at = now
        with mock.patch.object(self.app.gitsvc, "recheck", lambda account, token: asked.append(1) or token):
            with mock.patch.object(util, "now", lambda: now + 70):
                self.fetch(r)
            self.assertEqual(len(asked), 0)
            with mock.patch.object(util, "now", lambda: now + 400):
                self.fetch(r)
            self.assertEqual(len(asked), 1)

    # ---- names and records -------------------------------------------------------------------------

    def test_a_name_is_used_once(self):
        c = self.login()
        names = []
        for n in range(3):
            r = self.draft(c, "guide.md", PAGE + b"%d\n" % n)
            names.append(r.current_branch())
            self.assertTrue(r.publish("T", "")["published"])
        self.assertEqual([n.rsplit("/", 1)[1] for n in names], [TODAY, TODAY + "-2", TODAY + "-3"])

    def test_a_name_that_is_taken_on_the_host(self):
        """By a draft from before this copy was made anew: that is not overwritten, nor mixed in."""
        c = self.login()
        r = self.draft(c, "guide.md", PAGE)
        name = r.current_branch()
        git("--git-dir", self.bare, "update-ref", f"refs/heads/{name}", "main")
        self.bo(name, {"old.md": b"# Old\n"})
        self.assertTrue(r.backup_push())
        self.assertEqual(r.current_branch(), name + "-2")
        self.assertIn("old.md", git("--git-dir", self.bare, "ls-tree", "--name-only", name))
        self.assertNotIn("old.md", git("--git-dir", self.bare, "ls-tree", "--name-only", name + "-2"))
        self.assertTrue(r.status()["backup"]["ok"])

    def test_the_record_from_before(self):
        c, r, branch = self.review()
        with open(r.state_path, encoding="utf-8") as f:
            d = json.load(f)
        mine = d["drafts"][branch]
        self.assertEqual((d["branch"], sorted(mine)), (branch, ["asked", "backup", "had", "pr"]))
        old = {**{k: v for k, v in d.items() if k not in ("drafts", "branch", "done")}, "backup": mine["backup"], "pr": mine["pr"]}
        util.write_json(r.state_path, old)
        again = UserRepo(self.app.gitsvc, r.account, r.work, False)
        self.assertEqual((again.pr, again.backup, again.drafts), (r.pr, r.backup, {branch: {k: v for k, v in r.drafts[branch].items() if k != "asked"}}))
        for junk in ({"drafts": [], "backup": 1, "pr": "x"}, {"drafts": {"x": 1}, "branch": 7, "done": 3}):
            util.write_json(r.state_path, junk)
            again = UserRepo(self.app.gitsvc, r.account, r.work, False)
            self.assertEqual((again.pr, again.backup, again.done), (None, {}, []))

    def test_a_push_that_keeps_losing(self):
        c, r, branch = self.review()
        put(c, "guide.md", PAGE + b"\nMore.\n")
        with mock.patch.object(r, "_push_branch", side_effect=gitcore.Raced("somebody else is adding to this draft")), self.assertRaisesRegex(GitCoreError, "somebody else"):
            r.publish("T", "")
        self.assertEqual(r.current_branch(), branch)
        self.assertTrue(r.publish("T", "")["published"])


def send(c, path, data, work=None, **q):
    """A page saved as the editor does it."""
    args = "".join(f"&{k}={v}" for k, v in q.items())
    head = {"Content-Type": "application/octet-stream", **({} if work is None else {"X-Work": work})}
    return c.request("PUT", f"/api/fs/file?path={path}{args}", data, headers=head)


class SaveTest(unittest.TestCase):
    """What a save says: the version it was made from, and whose work it is for."""
    setUp, tearDown = test_gitcore.HostedGitTest.setUp, test_gitcore.HostedGitTest.tearDown
    register, repo = test_gitcore.HostedGitTest.register, test_gitcore.HostedGitTest.repo

    def test_onto_the_version_it_was_made_from(self):
        a = self.register("ann")
        first = send(a, "guide.md", PAGE)[2]["blob"]
        theirs = PAGE.replace(b"Three.", b"Three, there.")
        now = send(a, "guide.md", theirs, base=first)[2]["blob"]
        mine = PAGE.replace(b"One.", b"One, here.").replace(b"Three.", b"Three, here.")
        st, _, d = send(a, "guide.md", mine, base=first)
        self.assertEqual((st, d["blob"], d["text"]), (409, now, theirs.decode()))
        # A page that closes doesn't hear the answer: both are put together here, and its words win.
        st, _, d = send(a, "guide.md", mine, base=first, merge=1)
        self.assertEqual((st, "merged" in d), (200, False))
        self.assertEqual(a.get("/api/fs/file?path=guide.md", raw=True)[2], mine)
        other = PAGE.replace(b"Two.", b"Two, there.")
        send(a, "guide.md", noted(other, note("a", "Ann", "There")))
        st, _, d = send(a, "guide.md", noted(mine, note("b", "Ann", "Here")), base=first, merge=1)
        self.assertEqual((st, d["merged"]), (200, True))
        for words in ("One, here.", "Two, there.", "Three, here.", "There", "Here"):
            self.assertIn(words, d["text"])
        win = [x.replace(b"\n", b"\r\n") for x in (PAGE, other, mine)]
        first = send(a, "win.md", win[0])[2]["blob"]
        send(a, "win.md", win[1])
        self.assertEqual(send(a, "win.md", win[2], base=first, merge=1)[2]["text"].encode(), win[2].replace(b"Two.", b"Two, there."))
        st, _, d = send(a, "guide.md", mine, base="0" * 40, merge=1)
        self.assertEqual((st, a.get("/api/fs/file?path=guide.md", raw=True)[2]), (200, mine), "from a version nobody knows: as it is")
        a.post("/api/fs/remove", {"path": "guide.md"})
        st, _, d = send(a, "guide.md", mine, base=first, merge=1)
        self.assertEqual((st, d["blob"], d["text"]), (409, "none", None))

    def test_for_the_work_that_is_open(self):
        a = self.register("ann")
        self.assertEqual(a.get("/api/fs/tree")[2]["work"], "")
        self.assertEqual(send(a, "guide.md", PAGE, work="")[0], 200)
        r = self.repo(a)
        r.commit()
        self.assertEqual((a.get("/api/fs/tree")[2]["work"], send(a, "guide.md", PAGE + b"x", work="")[0]), ("", 200), "main, and the draft it became")
        for st, _, d in (send(a, "guide.md", b"# Late\n", work="docs%2Fbo-1%2F2027-01-01"), a.request("POST", "/api/fs/remove", {"path": "guide.md"}, headers={"X-Work": "x"}),
                         a.request("POST", "/api/fs/move", {"from": "guide.md", "to": "g.md"}, headers={"X-Work": "x"}), a.request("POST", "/api/fs/mkdir", {"path": "new"}, headers={"X-Work": "x"}),
                         a.request("POST", "/api/git/publish", {"title": "T"}, headers={"X-Work": "x"}), a.request("POST", "/api/git/discard", {"path": "guide.md"}, headers={"X-Work": "x"})):
            self.assertEqual((st, d["work"]), (409, ""), d)
        self.assertEqual(a.get("/api/fs/file?path=guide.md", raw=True)[2], PAGE + b"x")
        self.assertEqual(a.request("GET", "/api/git/status", headers={"X-Work": "x"})[0], 200, "looking is no change")


class LocalSaveTest(unittest.TestCase):
    def test_a_branch_of_your_own(self):
        with tempdir() as tmp:
            checkout = os.path.join(tmp, "docs")
            git("init", "-q", "-b", "main", checkout)
            git("commit", "-q", "--allow-empty", "-m", "Start", cwd=checkout)
            git("branch", "feature/x", cwd=checkout)
            with Running(config.local(checkout, os.path.join(tmp, "data"), 0)) as run:
                c = run.client()
                c.get(f"/launch?t={run.app.auth.new_launch_token()}", raw=True)
                c.refresh_csrf()
                self.assertEqual((c.get("/api/fs/tree")[2]["work"], send(c, "a.md", b"# A\n", work="")[0]), ("", 200))
                git("switch", "-q", "feature/x", cwd=checkout)
                self.assertEqual(c.get("/api/fs/tree")[2]["work"], "feature/x")
                st, _, d = send(c, "a.md", b"# Late\n", work="")
                self.assertEqual((st, d["work"]), (409, "feature/x"))
                self.assertIn("your own draft", d["error"])
                self.assertEqual(send(c, "a.md", b"# A!\n", work="feature%2Fx")[0], 200)
                git("switch", "-q", "--detach", cwd=checkout)
                self.assertEqual(send(c, "a.md", b"# Late\n", work="feature%2Fx")[0], 409)


if __name__ == "__main__":
    unittest.main()
