"""What the site remembers between requests (an editor's changes, page texts, last changes) must never
show: after everything that can change a working copy, the answers are those of a fresh look."""

import os
import threading
import unittest
from unittest import mock
from urllib.parse import quote

from app.server import site as site_mod
from app.server.files import FileError
from app.server.gitcore import reads_only
from app.tests import test_gitcore
from app.tests.test_gitcore import put

PNG = b"\x89PNG\r\n\x1a\n"


class RememberedTest(unittest.TestCase):
    setUp, tearDown = test_gitcore.HostedGitTest.setUp, test_gitcore.HostedGitTest.tearDown
    register, repo, publish_upstream = test_gitcore.HostedGitTest.register, test_gitcore.HostedGitTest.repo, test_gitcore.HostedGitTest.publish_upstream

    def seen(self, c):
        """Everything the site shows this person: the nav, and each page and file."""
        st, _, nav = c.get("/api/site/nav")
        self.assertEqual(st, 200, nav)
        pages = {p: c.get("/api/site/page?path=" + quote(p))[2] for p in nav["pages"]}
        return {"nav": {k: v for k, v in nav.items() if k != "synced"}, "pages": pages,
                "pic": c.get("/api/site/raw?path=pic.png", raw=True)[::2], "search": c.get("/api/site/search?q=text")[2]}

    def forget(self):
        s = self.app.site
        for cache in (s._overlays, s._texts, s._updated, s._navs):
            cache.clear()
        s._texts_size = 0

    def check(self, c, what):
        """Call it after each step: the first look may use what the one before remembered."""
        remembered = self.seen(c)
        self.forget()
        self.assertEqual(remembered, self.seen(c), f"after {what}")
        self.assertTrue(self.app.site._overlays, "and the next step starts with something remembered")
        return remembered

    def post(self, c, path, body=None, want=200):
        st, _, out = c.post(path, body)
        self.assertEqual(st, want, out)
        return out

    def test_every_way_to_change_a_copy(self):
        self.publish_upstream({"README.md": b"# Home\n\ntext\n", "guide/setup.md": b"# Setup\n\nOne text.\n\nTwo.\n", "gone.md": b"# Gone\n",
                               "intro.md": b"# Intro\n\n[s](guide/setup.md)\n", "pic.png": PNG + b"1"})
        a, b = self.register("ann"), self.register("bo")
        r = self.repo(a)
        self.assertIsNone(r)
        before = self.check(a, "the copy was made")
        r = self.repo(a)
        put(a, "new.md", b"# New\n\ntext\n")
        self.assertIn("new.md", self.check(a, "a new page")["pages"])
        put(a, "new.md", b"# Newer\n\ntext\n")
        self.assertEqual(self.check(a, "an edit")["pages"]["new.md"]["title"], "Newer")
        put(a, "guide/setup.md", b"# Setup\n\nOne text, Ann.\n\nTwo.\n")
        self.assertTrue(self.check(a, "an edit of a page on main")["pages"]["guide/setup.md"]["draft"])
        put(a, "pic.png", PNG + b"ann")
        self.assertEqual(self.check(a, "a picture")["pic"][1], PNG + b"ann")
        self.post(a, "/api/fs/mkdir", {"path": "plans"})
        self.assertIn("plans/README.md", self.check(a, "a new folder")["pages"])
        r.commit()
        self.check(a, "a commit")
        self.post(a, "/api/fs/move", {"from": "guide/setup.md", "to": "start.md"})
        s = self.check(a, "a move")
        self.assertIn("start.md", s["pages"]["intro.md"]["text"], "with its links")
        self.post(a, "/api/fs/move", {"from": "plans", "to": "ideas"})
        self.check(a, "a folder's move")
        self.post(a, "/api/fs/move", {"from": "gone.md", "to": ".trash/gone.md"})
        self.assertNotIn("gone.md", self.check(a, "the trash")["pages"])
        self.post(a, "/api/fs/move", {"from": ".trash/gone.md", "to": "gone.md"})
        self.assertIn("gone.md", self.check(a, "and back")["pages"])
        self.post(a, "/api/fs/remove", {"path": "gone.md"})
        self.assertNotIn("gone.md", self.check(a, "a deletion")["pages"])
        self.post(a, "/api/fs/remove", {"path": "ideas", "recursive": True})
        self.check(a, "a folder's deletion")
        self.assertEqual(self.check(b, "all that, for someone else")["pages"], before["pages"])

        self.publish_upstream({"up.md": b"# Up\n\ntext\n"})
        self.post(a, "/api/git/fetch")
        self.assertFalse(self.check(a, "main moved")["pages"]["up.md"]["draft"])
        self.post(a, "/api/git/update")
        self.check(a, "taking main in")
        out = self.post(a, "/api/git/publish", {"title": "Ann's"})
        self.assertTrue(out["published"])
        s = self.check(a, "publishing")
        self.assertFalse(any(p["draft"] for p in s["pages"].values()))
        self.assertEqual(s["pages"]["start.md"]["updated"]["name"], "Ann")

        put(a, "intro.md", b"# Intro\n\nAnn's.\n")
        put(b, "start.md", b"# Setup\n\nBo's.\n")
        self.publish_upstream({"intro.md": b"# Intro\n\nTheirs.\n"})
        self.check(a, "an edit both made")
        body = self.post(a, "/api/git/update", want=409)
        self.check(a, "a merge that was called off")
        self.post(a, "/api/git/resolve", {"ours": body["ours"], "theirs": body["theirs"], "choices": {"intro.md": {"content": "# Both\n"}}})
        self.assertEqual(self.check(a, "a resolution")["pages"]["intro.md"]["title"], "Both")
        r.maintain()
        self.check(a, "housekeeping")

    def test_a_failed_change_counts_as_one(self):
        self.publish_upstream({"d/a.md": b"# A\n", "d/b.md": b"# B\n"})
        a = self.register("ann")
        self.check(a, "the start")
        tree = self.app.spaces.tree(a.account)

        def half(name, dir_fd):
            os.unlink(os.path.join(tree.root, "d", "a.md"))
            raise PermissionError(name)

        with mock.patch("app.server.files.shutil.rmtree", side_effect=half), self.assertRaises(PermissionError):
            tree.remove("d", recursive=True)
        self.assertNotIn("d/a.md", self.check(a, "half a deletion")["pages"])
        with self.assertRaises(FileError):
            tree.move("missing.md", "deep/er/x.md")
        self.check(a, "a move of nothing")

    def test_whoever_hears_of_a_change_sees_it(self):
        self.publish_upstream({"a.md": b"# A\n"})
        a = self.register("ann")
        self.check(a, "the start")
        titles = []
        real = self.app.events.publish

        def told(account, kind, data=None):
            if kind == "changed":
                tree = self.app.spaces.tree(a.account)
                titles.append(self.app.site._editor_view(tree).docs["a.md"].title)
            real(account, kind, data)

        with mock.patch.object(self.app.events, "publish", side_effect=told):
            put(a, "a.md", b"# Changed\n")
        self.assertEqual(titles, ["Changed"])

    def test_a_change_while_looking_is_not_missed(self):
        self.publish_upstream({"a.md": b"# A\n"})
        a = self.register("ann")
        put(a, "a.md", b"# One\n")
        site, real = self.app.site, self.app.site._read_drafts

        def slow(tree, paths):
            out = real(tree, paths)
            t = threading.Thread(target=put, args=(a, "a.md", b"# Two\n"))  # saved after it was read here
            t.start()
            t.join(20)
            return out

        with mock.patch.object(site, "_read_drafts", side_effect=slow):
            a.get("/api/site/nav")
        self.assertEqual(self.check(a, "a save in between")["pages"]["a.md"]["title"], "Two")

    def test_how_many_git_calls_a_page_takes(self):
        self.publish_upstream({"a.md": b"# A\n", "b.md": b"# B\n"})
        a = self.register("ann")
        put(a, "mine.md", b"# Mine\n")

        def calls():
            g = self.app.git
            with mock.patch.object(g, "run", wraps=g.run) as run:
                self.assertEqual(a.get("/api/site/page?path=a.md")[0], 200)
            return [c.args[0][0] for c in run.call_args_list]

        calls()
        self.assertEqual(calls(), [], "where main is, is remembered too")
        with mock.patch.object(site_mod, "OVERLAY_FOR", 0):
            self.assertIn("diff", calls(), "looked at again after a while, whatever happened")
        put(a, "mine.md", b"# Mine 2\n")
        self.assertEqual(sorted(calls()), ["diff", "ls-files", "merge-base"], "after a save the page of main is still known")

    def test_the_backup_timer_starts_no_git_while_nothing_changes(self):
        self.publish_upstream({"README.md": b"# Home\n"})
        c = self.register("ann")
        put(c, "a.md", b"# A\n")
        r = self.repo(c)
        r.commit()
        r.backup = {}
        self.assertTrue(r.backup_due())
        calls, run = [], type(r.git).run
        with mock.patch.object(type(r.git), "run", lambda git, args, **kw: calls.append(args) or run(git, args, **kw)):
            for _ in range(20):
                self.assertTrue(r.backup_due())
            self.assertEqual(calls, [])
            r.backup_push()
            r.backup["at"] = 0
            self.assertFalse(r.backup_due(), "pushed")
            calls.clear()
            self.assertFalse(r.backup_due())
            self.assertEqual(calls, [])
        put(c, "a.md", b"# A2\n")
        r.commit()
        self.assertTrue(r.backup_due(), "a new commit is seen at once")
        r.g(["checkout", "-q", "main"])
        self.assertFalse(r.backup_due(), "and so is another branch")

    def test_someone_reading_hears_of_a_change_on_main_when_the_editor_opens(self):
        self.publish_upstream({"README.md": b"# Home\n"})
        c = self.register("ann")
        self.seen(c)
        r = self.repo(c)
        self.publish_upstream({"README.md": b"# Home 2\n"})
        self.app.mirror.last_try = 0
        r.fetch()   # in the background, with no event stream open

        def kinds():
            resp = self.app.api_events(mock.Mock(session=next(s for s in self.app.sessions.all()), method="GET", cookies={}, gone=lambda: True))
            out = [next(resp.stream) for _ in range(2)]
            with mock.patch("app.server.app.EVENT_CHECK", 0.01):
                out += list(resp.stream)
            return b"".join(out)
        self.assertIn(b"event: upstream", kinds())
        self.assertNotIn(b"event: upstream", kinds(), "once")

    def test_nothing_of_a_removed_person_is_kept(self):
        a = self.register("ann")
        put(a, "a.md", b"# A\n")
        self.seen(a)
        self.assertEqual(len(self.app.site._overlays), 1)
        self.app.auth.purge(a.account)
        self.assertEqual(len(self.app.site._overlays), 0)

    def test_the_texts_kept_have_a_limit(self):
        s = self.app.site
        with mock.patch.object(site_mod, "TEXT_CACHE", 1000):
            for i in range(50):
                s._keep_text(str(i), b"x" * 100)
            s._keep_text("big", b"x" * 500)
        self.assertEqual((s._texts_size, len(s._texts)), (1000, 10))
        self.assertNotIn("big", s._texts)

    def test_git_commands_count_as_changes_unless_known(self):
        a = self.register("ann")
        put(a, "a.md", b"# A\n")
        r = self.repo(a)
        for args, reads in ((["status"], True), (["symbolic-ref", "-q", "--short", "HEAD"], True), (["add", "-A"], False),
                            (["symbolic-ref", "HEAD", "refs/heads/x"], False), (["-c", "a.b=c", "merge", "x"], False), (["something-new"], False)):
            self.assertEqual(reads_only(args), reads, args)
        v = r.lock.version
        r.status()
        self.assertIs(r.lock.version, v)
        r.g(["something-new"], check=False)
        self.assertIsNot(r.lock.version, v, "even one that fails")


if __name__ == "__main__":
    unittest.main()
