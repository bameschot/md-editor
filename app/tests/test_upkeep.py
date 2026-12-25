"""Keeping the documentation right: owners and review dates, the health page's lists, what changed on
main, and the way from an old address to where the page is now."""

import os
import time
import unittest
from urllib.parse import quote

from app.server import mdindex
from app.tests import test_gitcore, test_server
from app.tests.test_gitcore import git


class FrontMatterTest(unittest.TestCase):
    def parse(self, *lines):
        return mdindex.parse("a.md", "\n".join(("---", *lines, "---", "# A")))

    def test_owner_and_review_date(self):
        d = self.parse("owner: Ann Example", "review: 2027-06-30", "reviewed: 2026-12-25")
        self.assertEqual((d.owners, d.review, d.reviewed, d.odd_dates), (["Ann Example"], "2027-06-30", "2026-12-25", []))
        self.assertEqual(self.parse("owner: [ann, '@bo', ann]").owners, ["ann", "bo"])
        self.assertEqual(self.parse("owner: ann, bo").owners, ["ann", "bo"])
        self.assertEqual(self.parse("owner:", "  - ann", "  - bo").owners, ["ann", "bo"])
        self.assertEqual(self.parse("title: x").owners, [])

    def test_dates(self):
        for given, want in (("2027-06", "2027-06-30"), ("2028-2", "2028-02-29"), ('"2027-06-01"', "2027-06-01"), ("2027-06 # after the move", "2027-06-30")):
            with self.subTest(given):
                self.assertEqual(self.parse(f"review: {given}").review, want)
        for given in ("soon", "2027-13", "2027-02-30", "2027", "30-06-2027", "0000-01", "[2027-06]"):
            with self.subTest(given):
                d = self.parse(f"review: {given}")
                self.assertEqual(d.review, "")
                self.assertEqual(len(d.odd_dates), 1, "said, not ignored")

    def test_pictures_embeds_and_what_is_only_an_example(self):
        d = mdindex.parse("guide/a.md", "\n".join((
            "# A", "![one](assets/one.png) and ![two](<assets/two 2.png> \"Title\")", "![three](assets/three(1).png)", "![far](https://example.com/x.png)",
            "![[Other page#Part]]", "![[picture.png|300]]", "[out](../../elsewhere.md) [mail](mailto:a@example.com) [here](#part)",
            "`![no](code.png)`", "", "    [no](indented-code.md)", "", "- item", "", "    [yes](in-a-list.md)", "", "[^1]: a note with [a link](note.md)", "",
            "```", "![no](fenced.png)", "```", "[ref]: ref.md")))
        self.assertEqual(d.pictures, ["guide/assets/one.png", "guide/assets/two 2.png", "guide/assets/three(1).png"])
        self.assertEqual(d.embeds, ["Other page"])
        self.assertEqual(d.outside, ["../../elsewhere.md"])
        self.assertEqual(d.links, ["guide/in-a-list.md", "guide/note.md", "guide/ref.md"])


    def test_no_line_takes_long(self):
        n = 200_000
        for bit in ("![a](" + " " * 990, "![a](b" + " " * 990 + ")", "![a](((((", "![[a#", "[^", "    ", "1.", "- "):
            with self.subTest(bit=bit[:12]):
                t = time.perf_counter()
                mdindex.parse("a.md", "# A\n\n" + bit * (n // len(bit)) + ")")
                self.assertLess(time.perf_counter() - t, 5)


class UpkeepTest(unittest.TestCase):
    """On a server-hosted repository, over the API."""

    setUp, tearDown = test_gitcore.HostedGitTest.setUp, test_gitcore.HostedGitTest.tearDown
    register, repo, publish_upstream = test_gitcore.HostedGitTest.register, test_gitcore.HostedGitTest.repo, test_gitcore.HostedGitTest.publish_upstream

    def get(self, c, what, want=200, **args):
        st, _, body = c.get(f"/api/site/{what}?" + "&".join(f"{k}={quote(v)}" for k, v in args.items()))
        self.assertEqual(st, want, body)
        return body

    def upstream(self, *commands, message, who="Bo"):
        """git commands on main, as someone else."""
        w = os.path.join(self.tmp.name, "other")
        git("pull", "-q", "origin", "main", cwd=w)
        for c in commands:
            git(*c, cwd=w)
        git("commit", "-q", "-a", "--author", f"{who} <x@example.com>", "-m", message, cwd=w)
        git("push", "-q", "origin", "HEAD:refs/heads/main", cwd=w)

    def moved(self, c, address):
        r = self.get(c, "moved", address=address)
        return r["path"], r["url"]

    def test_health(self):
        self.publish_upstream({
            "README.md": b"# Home\n\n[guide](guide/) [plan](files/plan.pdf) [old](guide/old.md) [[Nowhere]] [[setting UP]]\n",
            "guide/README.md": b"---\nreview: 2020-01\nowner: Ann\n---\n# Guide\n\n![there](assets/a.png) ![gone](assets/b.png)\n",
            "guide/setup.md": b"---\nreview: 2099-12-31\nreviewed: 2026-01-02\nowner: [bo, ann]\n---\n# Setting up\n",
            "guide/lonely.md": b"---\nreview: soon\n---\n# Lonely\n\n[out](../../x.md) ![[Setting up]]\n",
            "guide/assets/a.png": b"\x89PNG\r\n\x1a\n" + b"0" * 20,
            "files/plan.pdf": b"%PDF",
            "templates/note.md": b"# Note\n\n[example](page.md)\n",
        })
        a = self.register("ann")
        h = self.get(a, "health")
        self.assertEqual({x["path"]: x["missing"] for x in h["links"]}, {"README.md": ["guide/old.md", "[[Nowhere]]"], "guide/lonely.md": ["../../x.md"]})
        self.assertEqual({x["path"]: x["missing"] for x in h["pictures"]}, {"guide/README.md": ["guide/assets/b.png"]})
        self.assertEqual([(x["path"], x["review"], x["owners"]) for x in h["review"]], [("guide/README.md", "2020-01-31", ["Ann"]), ("guide/setup.md", "2099-12-31", ["bo", "ann"])])
        self.assertEqual([(x["path"], x["missing"]) for x in h["dates"]], [("guide/lonely.md", ["review: soon"])])
        self.assertEqual([x["path"] for x in h["alone"]], ["guide/lonely.md"])
        self.assertEqual((h["pages"], h["links"][0]["draft"]), (4, False))
        page = self.get(a, "page", path="guide/setup.md")
        self.assertEqual((page["owners"], page["review"], page["reviewed"]), (["bo", "ann"], "2099-12-31", "2026-01-02"))
        # What someone repairs is gone from their own list at once, and still in everyone else's.
        self.assertEqual(a.request("PUT", "/api/fs/file?path=guide/lonely.md", b"# Lonely\n", raw=True)[0], 200)
        self.assertEqual(a.request("PUT", "/api/fs/file?path=README.md", b"# Home\n\n[l](guide/lonely.md) [g](guide/) [x](new.md)\n", raw=True)[0], 200)
        mine, others = self.get(a, "health"), self.get(self.register("bo"), "health")
        self.assertEqual([(x["path"], x["missing"], x["draft"]) for x in mine["links"]], [("README.md", ["new.md"], True)])
        self.assertEqual((mine["dates"], [x["path"] for x in mine["alone"]]), ([], ["guide/setup.md"]))
        self.assertEqual(others["links"], h["links"])

    def test_changes(self):
        self.publish_upstream({"README.md": b"# Home\n", "a.md": b"# First\n\nSome text that stays the same when it moves.\n"}, "Begin")
        self.publish_upstream({"files/x.pdf": b"%PDF", "templates/t.md": b"# T\n"}, "No pages")
        self.publish_upstream({"a.md": b"# First\n\nSome text that stays the same when it moves.\nMore.\n", "b.md": b"# Second\n"}, "Two pages")
        self.upstream(("mv", "a.md", "c.md"), ("rm", "-q", "b.md"), message="Move and delete")
        a = self.register("ann")
        r = self.get(a, "changes")
        self.assertEqual([c["message"] for c in r["changes"]], ["Move and delete", "Two pages", "Begin"], "registrations and commits without pages are left out")
        self.assertIsNone(r["next"])
        first, second, third = r["changes"]
        self.assertEqual(first["name"], "Bo")
        self.assertEqual({(p["path"], p["change"], p.get("from"), p["title"], p["url"]) for p in first["pages"]},
                         {("c.md", "moved", "a.md", "First", "/docs/c"), ("b.md", "deleted", None, "B", None)})
        self.assertEqual({(p["path"], p["change"]) for p in second["pages"]}, {("c.md", "changed"), ("b.md", "new")}, "under the name it has today")
        self.assertIn(("c.md", "new"), {(p["path"], p["change"]) for p in third["pages"]})
        # Drafts are nobody's news.
        self.assertEqual(a.request("PUT", "/api/fs/file?path=secret.md", b"# Secret\n", raw=True)[0], 200)
        self.repo(a).commit()
        self.assertNotIn("secret", str(self.get(self.register("bo"), "changes")))
        self.assertNotIn("secret", str(self.get(a, "changes")))
        # Older ones, from a commit on main only.
        self.assertEqual([c["message"] for c in self.get(a, "changes", before=second["commit"])["changes"]], ["Two pages", "Begin"])
        for bad in ("HEAD", "--all", "0" * 40, self.repo(a).head()):
            self.get(a, "changes", want=404, before=bad)

    def test_changes_page_by_page(self):
        from unittest import mock

        from app.server import upkeep

        for i in range(5):
            self.publish_upstream({"a.md": b"# A\n%d\n" % i}, f"Change {i}")
        a = self.register("ann")
        with mock.patch.object(upkeep, "ENTRIES", 2):
            seen, before = [], None
            while True:
                r = self.get(a, "changes", **({"before": before} if before else {}))
                seen += [c["message"] for c in r["changes"]]
                before = r["next"]
                if not before:
                    break
        self.assertEqual(seen, [f"Change {i}" for i in (4, 3, 2, 1, 0)])

    def test_a_merged_pull_request_is_one_change(self):
        self.publish_upstream({"a.md": b"# A\n"}, "Begin")
        w = os.path.join(self.tmp.name, "other")
        git("checkout", "-q", "-b", "topic", cwd=w)
        for n in ("b.md", "d.md"):
            with open(os.path.join(w, n), "w") as f:
                f.write("# X\n")
            git("add", "-A", cwd=w)
            git("commit", "-q", "-m", "wip", cwd=w)
        git("checkout", "-q", "main", cwd=w)
        git("merge", "-q", "--no-ff", "-m", "Merge pull request #12 from bo/topic\n\nTwo more pages", "topic", cwd=w)
        git("push", "-q", "origin", "HEAD:refs/heads/main", cwd=w)
        r = self.get(self.register("ann"), "changes")["changes"]
        self.assertEqual([(c["message"], [p["path"] for p in c["pages"]]) for c in r], [("Two more pages", ["b.md", "d.md"]), ("Begin", ["a.md"])])

    def test_old_addresses(self):
        text = b"# Setting up\n\nA page with enough text to be known again.\nOne more line of it.\nAnd another one.\n"
        self.publish_upstream({"README.md": b"# Home\n", "guide/setup.md": text, "guide/README.md": b"# The guide\n\nIts own text, not like the others.\n",
                               "plain/one.md": b"# One\n\nThe first of two pages.\n", "plain/two.md": b"# Two\n\nThe second, quite different, of them.\n", "short.md": b"# Short lived\n"})
        self.upstream(("mv", "guide", "manual"), message="Rename the folder")
        self.upstream(("mv", "manual/setup.md", "manual/install.md"), ("mv", "plain", "simple"), message="Again")
        self.upstream(("rm", "-q", "short.md"), message="Gone", who="Cy")
        a = self.register("ann")
        self.assertEqual(self.moved(a, "guide/setup"), ("manual/install.md", "/docs/manual/install"), "over two moves")
        self.assertEqual(self.moved(a, "guide/setup.md"), ("manual/install.md", "/docs/manual/install"))
        self.assertEqual(self.moved(a, "manual/setup"), ("manual/install.md", "/docs/manual/install"))
        self.assertEqual(self.moved(a, "guide/"), ("manual/README.md", "/docs/manual/"))
        self.assertEqual(self.moved(a, "guide"), ("manual/README.md", "/docs/manual/"))
        self.assertEqual(self.moved(a, "plain/"), ("simple/", "/docs/simple/"), "a folder without a page of its own")
        self.assertEqual(self.moved(a, "never/was"), (None, None))
        self.assertEqual(self.get(a, "moved", address="short")["gone"]["name"], "Cy")
        self.assertIsNone(self.get(a, "moved", address="never/was")["gone"])
        for bad in ("../x", ".git/config", "a//b", "--all"):
            self.get(a, "moved", want=400, address=bad)
        self.get(a, "moved", want=403, address=".docs-editor/users")
        self.get(a, "moved", want=404, address=".hidden/x")

    def test_a_page_moved_in_a_draft(self):
        """Its new address is the editor's own business until it is published."""
        self.publish_upstream({"README.md": b"# Home\n", "old.md": b"# Old\n\nA page with enough text to be known again.\n"})
        a, b = self.register("ann"), self.register("bo")
        self.assertEqual(a.post("/api/fs/move", {"from": "old.md", "to": "secret-plan.md"})[0], 200)
        self.repo(a).commit()
        self.assertEqual(self.moved(a, "old"), ("secret-plan.md", "/docs/secret-plan"))
        self.assertEqual(self.moved(b, "old"), ("old.md", "/docs/old"))
        self.assertEqual(self.moved(b, "secret-plan"), (None, None))
        self.assertIsNone(self.get(b, "moved", address="secret-plan")["gone"])

    def test_the_addresses_serve_the_shell(self):
        a = self.register("ann")
        for u in ("/changes", "/health"):
            st, _, page = a.get(u, raw=True)
            self.assertEqual(st, 200)
            self.assertIn(b"/static/site/site.js", page)
        self.assertEqual(a.get("/healthz")[2], {"ok": True})

    def test_an_empty_repository(self):
        a = self.register("ann")
        self.assertEqual(self.get(a, "changes")["changes"], [])
        self.assertEqual(self.get(a, "health")["links"], [])
        self.assertEqual(self.moved(a, "x"), (None, None))


class ViewerUpkeepTest(unittest.TestCase):
    PEOPLE = test_server.TokenServerTest.PEOPLE
    setUp, tearDown, login = test_server.TokenServerTest.setUp, test_server.TokenServerTest.tearDown, test_server.TokenServerTest.login

    def test_viewers_see_main(self):
        c, st, body = self.login("tok-vic-1")
        self.assertEqual(st, 200, body)
        for what in ("health", "changes", "moved?address=x"):
            self.assertEqual(c.get("/api/site/" + what)[0], 200, what)
        self.assertFalse(os.path.exists(os.path.join(self.cfg.data_dir, "users")) and os.listdir(os.path.join(self.cfg.data_dir, "users")), "nothing is kept for a viewer")

    def test_nobody_else_does(self):
        for what in ("health", "changes", "moved?address=x"):
            self.assertEqual(self.run_.client().get("/api/site/" + what)[0], 401, what)


if __name__ == "__main__":
    unittest.main()
