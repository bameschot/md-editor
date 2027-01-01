"""Phase 5: conflicts are worked out without touching the working copy, resolved by the user and
committed as one merge; per-page history and old versions, only from what the user may read."""

import os
import unittest
from urllib.parse import quote

from app.server.site import blob_id
from app.tests import test_gitcore
from app.tests.test_gitcore import git, put


def read_text(work, path):
    with open(os.path.join(work, path), encoding="utf-8") as f:
        return f.read()


class MergeTest(unittest.TestCase):
    setUp, tearDown = test_gitcore.HostedGitTest.setUp, test_gitcore.HostedGitTest.tearDown
    register, repo, publish_upstream = test_gitcore.HostedGitTest.register, test_gitcore.HostedGitTest.repo, test_gitcore.HostedGitTest.publish_upstream

    def conflicted(self):
        """Ann and upstream both change guide.md; upstream also deletes gone.md (Ann edited it) and adds new.md."""
        self.publish_upstream({"guide.md": b"# Guide\n\nStep one.\n\nStep two.\n", "gone.md": b"# Gone\n", "pic.png": b"\x89PNG\r\n\x1a\nAAAA"})
        a = self.register("ann")
        put(a, "guide.md", b"# Guide\n\nStep one, by Ann.\n\nStep two.\n")
        put(a, "gone.md", b"# Gone\n\nAnn still needs this.\n")
        put(a, "pic.png", b"\x89PNG\r\n\x1a\nANNS")
        self.repo(a).commit()
        w = os.path.join(self.tmp.name, "other")
        git("rm", "-q", "gone.md", cwd=w)
        self.publish_upstream({"guide.md": b"# Guide\n\nStep one, by Bo.\n\nStep two.\n", "new.md": b"# New\n", "pic.png": b"\x89PNG\r\n\x1a\nBOBS"}, "Bo's edits")
        st, _, body = a.post("/api/git/update")
        self.assertEqual(st, 409, body)
        return a, body

    def test_conflicts_change_nothing_and_say_what_is_needed(self):
        a, body = self.conflicted()
        r = self.repo(a)
        work = r.work
        self.assertEqual(body["conflicts"], ["gone.md", "guide.md", "pic.png"])
        files = {f["path"]: f for f in body["files"]}
        self.assertEqual(files["guide.md"], {"path": "guide.md", "base": True, "ours": True, "theirs": True, "text": True})
        self.assertEqual((files["gone.md"]["ours"], files["gone.md"]["theirs"]), (True, False), "deleted upstream, changed here")
        self.assertFalse(files["pic.png"]["text"])
        self.assertEqual(body["ours"], r.head())
        self.assertEqual(body["theirs"], git("rev-parse", "main", cwd=self.cfg.hosted_repo))
        self.assertEqual(read_text(work, "guide.md"), "# Guide\n\nStep one, by Ann.\n\nStep two.\n")
        self.assertFalse(os.path.exists(os.path.join(work, "new.md")))
        self.assertEqual(git("status", "--porcelain", cwd=work), "")
        # The three versions, for the resolution view.
        for commit, want in ((body["base"], "Step one.\n"), (body["ours"], "by Ann"), (body["theirs"], "by Bo")):
            st, _, text = a.get(f"/api/site/version?path=guide.md&commit={commit}", raw=True)
            self.assertEqual(st, 200)
            self.assertIn(want.encode(), text)

    def test_resolving_takes_disk_room_too(self):
        a, body = self.conflicted()
        quota, head = self.run_.app.quota, self.repo(a).head()
        ask = lambda text: a.post("/api/git/resolve", {"ours": body["ours"], "theirs": body["theirs"], "choices": {
            "guide.md": {"content": text}, "gone.md": {"delete": True}, "pic.png": {"take": "theirs"}}})
        quota.limit = quota.usage(a.account) + 100_000
        st, _, out = ask("x" * 200_000)
        self.assertEqual(st, 507, out)
        self.assertEqual(self.repo(a).head(), head, "nothing was merged")
        self.assertEqual(ask("# Guide\n")[0], 200)

    def test_resolve(self):
        a, body = self.conflicted()
        r = self.repo(a)
        merged = "# Guide\n\nStep one, by Ann and Bo.\n\nStep two.\n"
        st, _, out = a.post("/api/git/resolve", {"ours": body["ours"], "theirs": body["theirs"], "choices": {
            "guide.md": {"content": merged}, "gone.md": {"delete": True}, "pic.png": {"take": "theirs"}}})
        self.assertEqual(st, 200, out)
        self.assertTrue(out["merged"])
        self.assertEqual(out["status"]["behind"], 0)
        work = r.work
        self.assertEqual(read_text(work, "guide.md"), merged)
        self.assertEqual(read_text(work, "new.md"), "# New\n", "the rest of upstream came along")
        self.assertFalse(os.path.exists(os.path.join(work, "gone.md")))
        with open(os.path.join(work, "pic.png"), "rb") as f:
            self.assertEqual(f.read(), b"\x89PNG\r\n\x1a\nBOBS")
        self.assertEqual(git("log", "-1", "--format=%P", cwd=work).split(), [body["ours"], body["theirs"]])
        self.assertEqual(git("log", "-1", "--format=%an", cwd=work), "Ann")
        self.assertEqual(git("status", "--porcelain", cwd=work), "")

    def test_take_ours_keeps_a_page_deleted_upstream(self):
        a, body = self.conflicted()
        st, _, out = a.post("/api/git/resolve", {"ours": body["ours"], "theirs": body["theirs"], "choices": {
            "guide.md": {"take": "ours"}, "gone.md": {"take": "ours"}, "pic.png": {"take": "ours"}}})
        self.assertEqual(st, 200, out)
        work = self.repo(a).work
        self.assertEqual(read_text(work, "gone.md"), "# Gone\n\nAnn still needs this.\n")
        self.assertIn("by Ann", read_text(work, "guide.md"))

    def test_more_conflicts_than_a_list_shows_can_be_resolved(self):
        from app.server.gitcore import MAX_LISTED

        names = [f"p{i:03}.md" for i in range(MAX_LISTED + 10)]
        self.publish_upstream({n: b"# P\n\nBase.\n" for n in names})
        a = self.register("ann")
        for n in names:
            put(a, n, b"# P\n\nAnn's.\n")
        self.repo(a).commit()
        self.publish_upstream({n: b"# P\n\nBo's.\n" for n in names}, "Bo's edits")
        st, _, body = a.post("/api/git/update")
        self.assertEqual(st, 409, body)
        self.assertEqual(body["conflicts"], names, "every one, or Finish can never match them")
        self.assertEqual(len(body["files"]), len(names))
        choices = {n: {"take": "ours"} for n in names}
        st, _, out = a.post("/api/git/resolve", {"ours": body["ours"], "theirs": body["theirs"], "choices": choices})
        self.assertEqual(st, 200, out)
        self.assertEqual(read_text(self.repo(a).work, names[-1]), "# P\n\nAnn's.\n")

    def test_resolutions_must_match_the_conflicts(self):
        a, body = self.conflicted()
        base = {"ours": body["ours"], "theirs": body["theirs"]}
        ok = {"guide.md": {"take": "ours"}, "gone.md": {"take": "ours"}, "pic.png": {"take": "ours"}}
        # Missing one, or an extra path (no writing elsewhere through a resolution).
        st, _, out = a.post("/api/git/resolve", {**base, "choices": {"guide.md": {"take": "ours"}}})
        self.assertEqual((st, out["conflicts"]), (409, body["conflicts"]))
        st, _, _ = a.post("/api/git/resolve", {**base, "choices": {**ok, ".docs-editor/users.json": {"content": "[]"}}})
        self.assertEqual(st, 409)
        # Text for a picture, or nonsense.
        self.assertEqual(a.post("/api/git/resolve", {**base, "choices": {**ok, "pic.png": {"content": "x"}}})[0], 400)
        self.assertEqual(a.post("/api/git/resolve", {**base, "choices": {**ok, "guide.md": "x"}})[0], 400)
        # A made-up "ours" commit.
        self.assertEqual(a.post("/api/git/resolve", {**base, "ours": "0" * 40, "choices": ok})[0], 409)
        # Upstream moved on (and was fetched): look again. (Resolving doesn't fetch: it merges the
        # main the user looked at.)
        self.publish_upstream({"later.md": b"# Later\n"}, "later")
        a.post("/api/git/fetch")
        st, _, out = a.post("/api/git/resolve", {**base, "choices": ok})
        self.assertEqual(st, 409)
        work = self.repo(a).work
        self.assertFalse(os.path.exists(os.path.join(work, "later.md")))
        self.assertEqual(git("status", "--porcelain", cwd=work), "")

    def test_edits_meanwhile_to_a_conflicted_page_are_not_lost(self):
        a, body = self.conflicted()
        put(a, "guide.md", b"# Guide\n\nStep one, by Ann, edited again.\n\nStep two.\n")
        st, _, out = a.post("/api/git/resolve", {"ours": body["ours"], "theirs": body["theirs"], "choices": {
            "guide.md": {"take": "theirs"}, "gone.md": {"take": "ours"}, "pic.png": {"take": "ours"}}})
        self.assertEqual(st, 409, out)
        self.assertIn("edited again", read_text(self.repo(a).work, "guide.md"))

    def test_a_clean_update_still_just_merges(self):
        self.publish_upstream({"a.md": b"# A\n"})
        a = self.register("ann")
        put(a, "b.md", b"# B\n")
        self.repo(a).commit()
        self.publish_upstream({"c.md": b"# C\n"})
        st, _, out = a.post("/api/git/update")
        self.assertEqual((st, out["merged"]), (200, True))
        self.assertTrue(os.path.exists(os.path.join(self.repo(a).work, "c.md")))


class HistoryTest(unittest.TestCase):
    setUp, tearDown = test_gitcore.HostedGitTest.setUp, test_gitcore.HostedGitTest.tearDown
    register, repo, publish_upstream = test_gitcore.HostedGitTest.register, test_gitcore.HostedGitTest.repo, test_gitcore.HostedGitTest.publish_upstream

    def test_history_follows_renames_and_versions_are_readable(self):
        self.publish_upstream({"setup.md": b"# Setup\n\nv1\n"}, "Add setup")
        self.publish_upstream({"setup.md": b"# Setup\n\nv2\n"}, "Improve setup")
        a = self.register("ann")
        a.post("/api/fs/move", {"from": "setup.md", "to": "guide/setup.md"})
        self.repo(a).commit()
        st, _, body = a.get("/api/site/history?path=" + quote("guide/setup.md"))
        self.assertEqual(st, 200, body)
        vs = body["versions"]
        self.assertEqual([v["message"] for v in vs], ["Rename setup.md → guide/setup.md", "Improve setup", "Add setup"])
        self.assertEqual([v["path"] for v in vs], ["guide/setup.md", "setup.md", "setup.md"])
        self.assertEqual(vs[2]["name"], "Outsider")
        st, h, text = a.get(f"/api/site/version?path=setup.md&commit={vs[2]['commit']}", raw=True)
        self.assertEqual((st, text, h["content-type"]), (200, b"# Setup\n\nv1\n", "text/plain; charset=utf-8"))
        self.assertIn("sandbox", h["content-security-policy"])
        self.assertEqual(a.get("/api/site/version?path=setup.md&commit=HEAD", raw=True)[0], 404, "commit ids only")

    def test_other_peoples_drafts_stay_unreadable(self):
        self.publish_upstream({"a.md": b"# A\n"})
        a, b = self.register("ann"), self.register("bo")
        put(b, "a.md", b"# A\n\nBo's secret draft.\n")
        rb = self.repo(b)
        rb.commit()
        rb.backup_push()  # Bo's branch is upstream now, so its objects reach the shared mirror
        self.app.mirror.refresh(force=True)
        secret = rb.head()
        self.assertEqual(a.get(f"/api/site/version?path=a.md&commit={secret}", raw=True)[0], 404)
        self.assertEqual(b.get(f"/api/site/version?path=a.md&commit={secret}", raw=True)[0], 200)
        self.assertNotIn("secret", str(a.get("/api/site/history?path=a.md")[2]))
        st, _, _ = a.post("/api/git/resolve", {"ours": secret, "theirs": secret, "choices": {}})
        self.assertEqual(st, 409)

    def test_saves_return_their_blob(self):
        a = self.register("ann")
        data = b"# Page\n"
        st, _, out = put(a, "page.md", data)
        self.assertEqual(out["blob"], blob_id(data))
        self.assertEqual(git("cat-file", "-p", out["blob"], cwd=self.repo(a).work), "# Page")


if __name__ == "__main__":
    unittest.main()
