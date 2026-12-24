"""Phase 4: the read-mode site. The index parser, nav order (order:, SUMMARY.md), pages, backlinks,
tags, search, raw files, and the S2 rule: one shared index of main, with each editor's own changes
laid over it as drafts, never anyone else's."""

import contextlib
import json
import os
import unittest
from unittest import mock
from urllib.parse import quote

from app.server import mdindex, relink
from app.server.site import blob_id, doc_url
from app.tests.support import Running, bare_repo_with_users, make_config, tempdir
from app.tests import test_gitcore, test_server
from app.tests.test_gitcore import put


class IndexTest(unittest.TestCase):
    def test_title_headings_links_tags(self):
        d = mdindex.parse("guide/setup.md", "---\ntitle: Set up\norder: 2\ntags: [Ops, install]\n---\n# Ignored for title\n\n"
                          "See [intro](../intro.md#start) and [[Glossary]] and <x>.\n\n## Install it\n\n```\n[not](a-link.md) #nottag\n```\n\n"
                          "Text with #Deploy tag and [web](https://example.com) and [same](#here).\n")
        self.assertEqual((d.title, d.order), ("Set up", 2.0))
        self.assertEqual(d.headings, [(1, "Ignored for title"), (2, "Install it")])
        self.assertEqual(d.links, ["intro.md"])
        self.assertEqual(d.wiki, ["Glossary"])
        self.assertEqual(d.tags, ["ops", "install", "deploy"])
        self.assertIn("not", d.text)  # code is searchable text, but not links or tags

    def test_an_order_that_is_no_number_is_ignored(self):
        # float() takes nan and inf, which are no JSON (the nav would not load) and nan breaks sorting.
        for v in ("nan", "inf", "-Infinity", "x"):
            d = mdindex.parse("a.md", f"---\norder: {v}\n---\n# A\n")
            self.assertIsNone(d.order, v)
            json.dumps({"order": d.order}, allow_nan=False)

    def test_titles_fall_back_to_heading_then_name(self):
        self.assertEqual(mdindex.parse("a.md", "# Alpha\n").title, "Alpha")
        self.assertEqual(mdindex.parse("getting-started.md", "text").title, "Getting started")
        self.assertEqual(mdindex.parse("guide/README.md", "text").title, "Guide")

    def test_links_never_leave_the_repo(self):
        self.assertIsNone(mdindex.resolve("a.md", "../../etc/passwd"))
        self.assertIsNone(mdindex.resolve("a.md", "mailto:x@y"))
        self.assertEqual(mdindex.resolve("x/a.md", "/b.md"), "b.md")
        self.assertEqual(mdindex.resolve("x/a.md", "b%20c.md"), "x/b c.md")

    def test_summary(self):
        tree = mdindex.parse_summary("# Summary\n\n[Intro](README.md)\n\n# Guide\n\n- [Setup](guide/setup.md)\n  - [Deep](guide/deep.md)\n- [Draft]()\n")
        self.assertEqual(tree[0], {"title": "Intro", "path": "README.md", "children": []})
        self.assertEqual(tree[1]["title"], "Guide")
        setup = tree[1]["children"][0]
        self.assertEqual((setup["path"], setup["children"][0]["path"]), ("guide/setup.md", "guide/deep.md"))
        self.assertIsNone(tree[1]["children"][1]["path"])

    def test_urls(self):
        self.assertEqual(doc_url("guide/setup.md"), "/docs/guide/setup")
        self.assertEqual(doc_url("guide/README.md"), "/docs/guide/")
        self.assertEqual(doc_url("README.md"), "/docs/")
        self.assertEqual(doc_url("a b/c#d.md"), "/docs/a%20b/c%23d")

    def test_blob_id_is_gits(self):
        self.assertEqual(blob_id(b"hello\n"), "ce013625030ba8dba906f756967f9e9ca394464a")


class RelinkTest(unittest.TestCase):
    def test_links_to_a_moved_page(self):
        text = "See [setup](guide/setup.md#install), ![p](guide/assets/p.png), [web](https://x.y/guide/setup.md),\n" \
               "`[code](guide/setup.md)` and [ref].\n\n```\n[fenced](guide/setup.md)\n```\n[ref]: guide/setup.md\n"
        out = relink.rewrite(text, "intro.md", "intro.md", "guide/setup.md", "start/set up.md")
        self.assertIn("[setup](start/set%20up.md#install)", out)
        self.assertIn("![p](guide/assets/p.png)", out, "pictures that did not move stay")
        self.assertIn("[web](https://x.y/guide/setup.md)", out)
        self.assertIn("`[code](guide/setup.md)`", out)
        self.assertIn("[fenced](guide/setup.md)", out)
        self.assertIn("[ref]: start/set%20up.md", out)

    def test_a_moved_pages_own_links(self):
        text = "[up](../README.md) [sib](other.md#x) ![p](assets/p.png) [self](#top) [<b>](<my page.md>)\n"
        out = relink.rewrite(text, "guide/setup.md", "ops/deep/setup.md", "guide/setup.md", "ops/deep/setup.md")
        self.assertEqual(out, "[up](../../README.md) [sib](../../guide/other.md#x) ![p](../../guide/assets/p.png) [self](#top) [<b>](<../../guide/my page.md>)\n")

    def test_folder_moves(self):
        out = relink.rewrite("[a](guide/a.md) [g](guide/) [x](guidebook/a.md)\n", "README.md", "README.md", "guide", "handbook/guide")
        self.assertEqual(out, "[a](handbook/guide/a.md) [g](handbook/guide/) [x](guidebook/a.md)\n")


def read_text(work, path):
    with open(os.path.join(work, path), encoding="utf-8") as f:
        return f.read()


def nav_titles(items):
    return [(it["title"], nav_titles(it["children"])) if it["children"] else it["title"] for it in items]


class HostedSiteTest(unittest.TestCase):
    """Editors on the server-hosted repo: main for everyone, plus their own drafts."""

    setUp, tearDown = test_gitcore.HostedGitTest.setUp, test_gitcore.HostedGitTest.tearDown
    register, repo, publish_upstream = test_gitcore.HostedGitTest.register, test_gitcore.HostedGitTest.repo, test_gitcore.HostedGitTest.publish_upstream

    def nav(self, c):
        st, _, body = c.get("/api/site/nav")
        self.assertEqual(st, 200, body)
        return body

    def page(self, c, path):
        return c.get("/api/site/page?path=" + quote(path))

    def test_nav_follows_folders_order_and_readmes(self):
        self.publish_upstream({
            "README.md": b"# Handbook\n",
            "guide/README.md": b"# The guide\n",
            "guide/zeta.md": b"---\norder: 1\n---\n# Zeta\n",
            "guide/alpha.md": b"# Alpha\n",
            "guide/assets/pic.png": b"\x89PNG\r\n\x1a\n" + b"0" * 20,
            "templates/note.md": b"# Note template\n",
            ".hidden/x.md": b"# Hidden\n",
            "node_modules/y.md": b"# Mod\n",
            "files/plan.pdf": b"%PDF-1.4",
            "loose/only.md": b"# Only\n",
        })
        a = self.register("ann")
        n = self.nav(a)
        self.assertEqual(nav_titles(n["tree"]), ["Handbook", ("Loose", ["Only"]), ("The guide", ["Zeta", "Alpha"])])
        self.assertEqual(n["tree"][2]["path"], "guide/README.md")
        self.assertIsNone(n["tree"][1]["path"], "a folder without a README has a generated listing")
        self.assertNotIn(".hidden/x.md", n["pages"])
        self.assertNotIn("node_modules/y.md", n["pages"])
        self.assertFalse(n["pages"]["templates/note.md"]["nav"])
        self.assertNotIn(".docs-editor/users.json", n["pages"])
        self.assertEqual(n["downloads"], ["files/plan.pdf"])
        self.assertEqual(n["pages"]["guide/README.md"]["url"], "/docs/guide/")

    def test_summary_wins(self):
        self.publish_upstream({"SUMMARY.md": b"- [B](b.md)\n- [A](a.md)\n- [Gone](gone.md)\n", "a.md": b"# A\n", "b.md": b"# B\n"})
        n = self.nav(self.register("ann"))
        self.assertTrue(n["summary"])
        self.assertEqual([(i["title"], i["path"]) for i in n["tree"]], [("B", "b.md"), ("A", "a.md"), ("Gone", None)])

    def test_page_backlinks_tags_and_last_change(self):
        self.publish_upstream({"guide/setup.md": b"# Setup\n\n#ops\n", "intro.md": b"# Intro\n\nRead [setup](guide/setup.md#install).\n",
                               "faq.md": b"# FAQ\n\nSee [[Setup]].\n", "other.md": b"# Other\n"})
        a = self.register("ann")
        st, _, p = self.page(a, "guide/setup.md")
        self.assertEqual(st, 200, p)
        self.assertEqual((p["title"], p["text"], p["tags"], p["draft"]), ("Setup", "# Setup\n\n#ops\n", ["ops"], False))
        self.assertEqual([b["path"] for b in p["backlinks"]], ["faq.md", "intro.md"])
        self.assertEqual(p["updated"]["name"], "Outsider")
        for bad in ("../x.md", ".docs-editor/users.json", ".git/config", "missing.md"):
            self.assertIn(self.page(a, bad)[0], (400, 403, 404), bad)

    def test_search(self):
        self.publish_upstream({"a.md": b"# Deploying\n\nHow to roll out the service.\n", "b.md": b"# Notes\n\nWe deploy on Fridays.\n", "c.md": b"# Else\n"})
        a = self.register("ann")
        st, _, body = a.get("/api/site/search?q=" + quote("deploy"))
        self.assertEqual([r["path"] for r in body["results"]], ["a.md", "b.md"], "title matches rank first")
        self.assertIn("deploy", body["results"][1]["snippet"])
        self.assertEqual(a.get("/api/site/search?q=" + quote("deploy fridays"))[2]["results"][0]["path"], "b.md")
        self.assertEqual(a.get("/api/site/search?q=" + "x" * 300)[0], 400)

    def test_the_nav_of_a_commit_is_built_once_and_never_holds_drafts(self):
        self.publish_upstream({"a.md": b"# A\n", "b.md": b"# B \xc3\xa9\n"})
        a, b, c = self.register("ann"), self.register("bo"), self.register("cy")
        site = self.app.site
        with mock.patch.object(site, "nav", wraps=site.nav) as built:
            first = self.nav(a)
            self.assertEqual(self.nav(b), first)
            self.assertEqual(built.call_count, 1)
            self.assertEqual((first["pages"]["b.md"]["title"], first["synced"]), ("B \u00e9", self.app.mirror.last_fetch))
            put(a, "secret.md", b"# Secret\n")
            b.post("/api/fs/remove", {"path": "a.md"})
            self.assertIn("secret.md", self.nav(a)["pages"])
            self.assertNotIn("a.md", self.nav(b)["pages"], "a deleted page is a change too")
            self.assertEqual(self.nav(c), first, "the shared nav has neither")
        self.publish_upstream({"new.md": b"# New\n"})
        self.app.mirror.refresh(force=True)
        self.assertIn("new.md", self.nav(c)["pages"], "another commit, another nav")

    def test_reading_drafts_takes_the_lock_once(self):
        self.publish_upstream({"main.md": b"# Main\n"})
        a = self.register("ann")
        for i in range(6):
            put(a, f"d{i}.md", f"# D{i}\n".encode())
        lock = self.app.spaces.lock(a.account)
        with mock.patch.object(lock, "_lock_file", wraps=lock._lock_file) as taken:
            self.assertEqual(self.page(a, "main.md")[0], 200)
        self.assertLessEqual(taken.call_count, 2, "however many drafts there are")
        self.assertEqual(len([p for p in self.nav(a)["pages"].values() if p["draft"]]), 6)

    def test_drafts_are_only_the_users_own(self):
        self.publish_upstream({"shared.md": b"# Shared\n\nOld text.\n", "keep.md": b"# Keep\n"})
        a, b = self.register("ann"), self.register("bo")
        put(a, "shared.md", b"# Shared\n\nAnn's secret rewrite.\n")
        put(a, "new.md", b"# Ann's new page\n")
        a.post("/api/fs/remove", {"path": "keep.md"})
        na, nb = self.nav(a), self.nav(b)
        self.assertTrue(na["pages"]["shared.md"]["draft"])
        self.assertTrue(na["pages"]["new.md"]["draft"])
        self.assertNotIn("keep.md", na["pages"])
        self.assertEqual(self.page(a, "shared.md")[2]["text"], "# Shared\n\nAnn's secret rewrite.\n")
        # Bo sees main only: none of Ann's drafts, in nav, pages or search.
        self.assertFalse(nb["pages"]["shared.md"]["draft"])
        self.assertNotIn("new.md", nb["pages"])
        self.assertIn("keep.md", nb["pages"])
        self.assertEqual(self.page(b, "shared.md")[2]["text"], "# Shared\n\nOld text.\n")
        self.assertEqual(self.page(b, "new.md")[0], 404)
        self.assertEqual(b.get("/api/site/search?q=secret")[2]["results"], [])
        self.assertEqual([r["path"] for r in a.get("/api/site/search?q=secret")[2]["results"]], ["shared.md"])
        self.assertTrue(a.get("/api/site/search?q=secret")[2]["results"][0]["draft"])
        # Committed drafts stay drafts until they are on main.
        self.repo(a).commit()
        self.assertTrue(self.nav(a)["pages"]["shared.md"]["draft"])

    def test_last_changes_in_one_walk_match_one_by_one(self):
        # The export asks for every page's last change at once (one walk over the history); it is
        # the same answer as asking page by page.
        w = os.path.join(self.tmp.name, "other")
        self.publish_upstream({"a.md": b"# A\n", "b.md": b"# B\n", "old name.md": b"# Old\n", "gone.md": b"# Gone\n", "x/c.md": b"# C\n"}, "one")
        self.publish_upstream({"b.md": b"# B2\n"}, "two")
        test_gitcore.git("mv", "old name.md", "new name.md", cwd=w)
        test_gitcore.git("rm", "-q", "gone.md", cwd=w)
        self.publish_upstream({"x/c.md": b"# C2\n"}, "three")
        self.publish_upstream({"a.md": b"# A2\n", "d.md": b"# D\n"}, "four")
        a = self.register("ann")
        put(a, "draft.md", b"# Draft\n")
        for who in (a, self.register("bo")):
            st, _, body = who.get("/api/site/export")
            self.assertEqual(st, 200, body)
            v = self.app.site.view(self.app.sessions.lookup(who.cookie.split("=", 1)[1]), self.app.spaces.tree(who.account))
            one_by_one = {p: self.app.site.updated(v, p) for p in body["pages"]}
            self.assertEqual({p: d["updated"] for p, d in body["pages"].items()}, one_by_one)
            self.assertEqual(sorted(p for p, u in one_by_one.items() if u), ["a.md", "b.md", "d.md", "new name.md", "x/c.md"])
            self.assertIsNone(one_by_one.get("draft.md"), "a draft has no last change on main")

    def test_export_has_every_page_the_reader_sees(self):
        """The static HTML export's data: the nav, each page in it with text, last change and backlinks."""
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
        self.publish_upstream({"README.md": b"# Home\n\nSee [the guide](guide/).\n", "guide/README.md": b"# Guide\n",
                               "guide/setup.md": b"# Setup\n\n![x](assets/p.png)\n", "guide/assets/p.png": png,
                               "faq.md": b"# FAQ\n\nSee [[Setup]] and [setup](guide/setup.md).\n", "templates/t.md": b"# T\n",
                               ".hidden/h.md": b"# H\n"})
        a, b = self.register("ann"), self.register("bo")
        put(a, "faq.md", b"# FAQ\n\nAnn's draft.\n")
        put(a, "new.md", b"# New\n\nLinks to [setup](guide/setup.md).\n")
        st, _, ea = a.get("/api/site/export")
        self.assertEqual(st, 200, ea)
        self.assertEqual(sorted(ea["pages"]), ["README.md", "faq.md", "guide/README.md", "guide/setup.md", "new.md"], "no templates or hidden files")
        self.assertEqual(ea["pages"]["faq.md"]["text"], "# FAQ\n\nAnn's draft.\n")
        self.assertEqual(ea["pages"]["guide/setup.md"]["text"], "# Setup\n\n![x](assets/p.png)\n")
        self.assertEqual(ea["pages"]["guide/setup.md"]["backlinks"], ["new.md"], "her draft no longer links there; her new page does")
        self.assertEqual(ea["pages"]["guide/README.md"]["backlinks"], ["README.md"], "a link to a folder reaches its README")
        self.assertEqual(ea["pages"]["guide/setup.md"]["updated"]["name"], "Outsider")
        self.assertIn("guide/assets/p.png", ea["files"])
        self.assertTrue(ea["nav"]["pages"]["faq.md"]["draft"])
        # Bo exports main: none of Ann's drafts.
        eb = b.get("/api/site/export")[2]
        self.assertNotIn("new.md", eb["pages"])
        self.assertEqual(eb["pages"]["faq.md"]["text"], "# FAQ\n\nSee [[Setup]] and [setup](guide/setup.md).\n")
        self.assertEqual(eb["pages"]["guide/setup.md"]["backlinks"], ["faq.md"])
        self.assertNotIn("Ann's draft", json.dumps(eb))
        self.assertEqual(self.run_.client().get("/api/site/export")[0], 401)

    def test_upstream_changes_are_not_stale_drafts(self):
        self.publish_upstream({"a.md": b"# A\n", "b.md": b"# B\n"})
        a = self.register("ann")
        put(a, "a.md", b"# A by Ann\n")
        self.publish_upstream({"b.md": b"# B, newer\n"}, "B changed")
        self.app.mirror.refresh(force=True)
        n = self.nav(a)
        self.assertEqual((n["pages"]["a.md"]["draft"], n["pages"]["b.md"]["draft"]), (True, False))
        self.assertEqual(self.page(a, "b.md")[2]["text"], "# B, newer\n", "main's newer version, not the user's stale copy")

    def test_raw_files(self):
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
        self.publish_upstream({"img/p.png": png, "img/fake.png": b"<svg onload=alert(1)>", "doc.pdf": b"%PDF", "a.md": b"# A\n"})
        a = self.register("ann")
        st, h, body = a.get("/api/site/raw?path=img/p.png", raw=True)
        self.assertEqual((st, h["content-type"], h["content-disposition"], body), (200, "image/png", "inline", png))
        self.assertIn("sandbox", h["content-security-policy"])
        st, h, _ = a.get("/api/site/raw?path=img/fake.png", raw=True)
        self.assertEqual((h["content-type"], h["content-disposition"]), ("application/octet-stream", 'attachment; filename="fake.png"'), "a picture in name only is a download")
        st, h, _ = a.get("/api/site/raw?path=doc.pdf", raw=True)
        self.assertEqual(h["content-disposition"], 'attachment; filename="doc.pdf"')
        for bad in (".docs-editor/users.json", "../secrets", ".git/HEAD", "nope.png"):
            self.assertIn(a.get("/api/site/raw?path=" + quote(bad), raw=True)[0], (400, 403, 404), bad)

    def test_moves_rewrite_links_in_the_working_copy(self):
        self.publish_upstream({"README.md": b"# Home\n\n[Setup](guide/setup.md#install)\n", "guide/setup.md": b"# Setup\n\n[Home](../README.md)\n",
                               "other.md": b"# Other\n"})
        a = self.register("ann")
        st, _, body = a.post("/api/fs/move", {"from": "guide/setup.md", "to": "ops/setup.md"})
        self.assertEqual(st, 200, body)
        self.assertEqual(body["relinked"], ["README.md"], "the moved page's own ../README.md still resolves from ops/")
        work = self.repo(a).work
        self.assertEqual(read_text(work, "README.md"), "# Home\n\n[Setup](ops/setup.md#install)\n")
        self.assertEqual(read_text(work, "ops/setup.md"), "# Setup\n\n[Home](../README.md)\n")
        info = self.repo(a).commit()
        self.assertIn("README.md", test_gitcore.git("show", "--name-only", "--format=", "HEAD", cwd=work), "the link fix is in the same commit")
        self.assertIsNotNone(info)
        # Into the trash: no relinking.
        self.assertEqual(a.post("/api/fs/move", {"from": "other.md", "to": ".trash/other.md"})[2]["relinked"], [])

    def test_relinking_finds_every_page_that_links(self):
        # The pages to fix are found with git (fast on a busy server) or, failing that, by opening
        # every page: both find the same ones, committed or not, kept local (ignored) or not.
        self.publish_upstream({".gitignore": b"local/\n", "README.md": b"# Home\n\n[Setup](guide/setup.md)\n",
                               "guide/setup.md": b"# Setup\n\n[Home](../README.md)\n", "x/deep.md": b"# Deep\n\n[s](../guide/setup.md)\n",
                               "plain.md": b"# Plain\n\nThe word setup.md, but no link.\n", "other.md": b"# Other\n"})
        found = {}
        for login, git_finds in (("ann", True), ("bo", False)):
            c = self.register(login)
            put(c, "draft.md", b"# Draft\n\n[s](guide/setup.md)\n")
            put(c, "local/mine.md", b"# Mine\n\n[s](../guide/setup.md)\n")
            with mock.patch.object(type(self.app), "_finder", return_value=None) if not git_finds else contextlib.nullcontext():
                st, _, body = c.post("/api/fs/move", {"from": "guide", "to": "handbook/guide"})
            self.assertEqual(st, 200, body)
            found[login] = body["relinked"]
            work = self.repo(c).work
            self.assertEqual(read_text(work, "local/mine.md"), "# Mine\n\n[s](../handbook/guide/setup.md)\n")
            self.assertEqual(read_text(work, "handbook/guide/setup.md"), "# Setup\n\n[Home](../../README.md)\n")
        self.assertEqual(found["ann"], ["README.md", "draft.md", "handbook/guide/setup.md", "local/mine.md", "x/deep.md"])
        self.assertEqual(found["bo"], found["ann"])

    def test_new_folders_get_a_readme(self):
        a = self.register("ann")
        self.assertTrue(a.post("/api/fs/mkdir", {"path": "getting-started"})[2]["readme"])
        work = self.repo(a).work
        self.assertEqual(read_text(work, "getting-started/README.md"), "# Getting started\n")
        self.assertFalse(a.post("/api/fs/mkdir", {"path": "getting-started"})[2]["readme"], "only new folders")
        self.assertFalse(a.post("/api/fs/mkdir", {"path": "getting-started/assets"})[2]["readme"])
        self.assertFalse(os.path.exists(os.path.join(work, "getting-started/assets/README.md")))
        # Renamed before anything was written in it (the editor makes "New folder", then renames it).
        a.post("/api/fs/mkdir", {"path": "New folder"})
        a.post("/api/fs/move", {"from": "New folder", "to": "Reference"})
        self.assertEqual(read_text(work, "Reference/README.md"), "# Reference\n")
        # A README someone wrote keeps its title.
        test_gitcore.put(a, "Reference/README.md", b"# API reference\n")
        a.post("/api/fs/move", {"from": "Reference", "to": "API"})
        self.assertEqual(read_text(work, "API/README.md"), "# API reference\n")

    def test_site_addresses_serve_the_shell(self):
        a = self.register("ann")
        for p in ("/docs/", "/docs/guide/setup", "/tags/ops", "/search?q=x"):
            st, h, body = a.get(p, raw=True)
            self.assertEqual(st, 200, p)
            self.assertIn(b"/static/site/site.js", body)
        self.assertEqual(self.run_.client().get("/api/site/nav")[0], 401)


class ViewerSiteTest(unittest.TestCase):
    """Viewers read main from the mirror, with no working copy, and only the site page."""

    PEOPLE = test_server.TokenServerTest.PEOPLE
    setUp, tearDown, login = test_server.TokenServerTest.setUp, test_server.TokenServerTest.tearDown, test_server.TokenServerTest.login

    def test_viewer_reads_main(self):
        c, st, body = self.login("tok-vic-1")
        self.assertEqual(st, 200, body)
        c.refresh_csrf()
        st, _, page = c.get("/", raw=True)
        self.assertIn(b"/static/site/site.js", page)
        self.assertNotIn(b"/static/editor/editor.js", page)
        st, _, n = c.get("/api/site/nav")
        self.assertEqual(st, 200, n)
        self.assertIn("README.md", n["pages"])
        self.assertIsNotNone(n["synced"])
        self.assertEqual(c.get("/api/site/page?path=README.md")[2]["text"], "# Docs\n")
        st, _, e = c.get("/api/site/export")
        self.assertEqual((st, e["pages"]["README.md"]["text"]), (200, "# Docs\n"), "viewers can export main too")
        self.assertFalse(os.path.exists(os.path.join(self.cfg.data_dir, "users")) and os.listdir(os.path.join(self.cfg.data_dir, "users")),
                         "no working copy for a viewer")
        self.assertEqual(c.get("/api/fs/tree")[0], 403)


class LocalSiteTest(unittest.TestCase):
    def test_local_checkout_drafts(self):
        from app.server import config
        from app.tests.test_gitcore import git

        tmp = tempdir()
        self.addCleanup(tmp.cleanup)
        bare = bare_repo_with_users(tmp.name, files={"README.md": b"# Home\n", "a.md": b"# A\n"})
        work = os.path.join(tmp.name, "checkout")
        git("clone", "-q", bare, work)
        with open(os.path.join(work, "a.md"), "wb") as f:
            f.write(b"# A, edited outside\n")
        with Running(config.local(work, os.path.join(tmp.name, "data"), 0)) as run:
            c = run.client()
            c.request("GET", "/api/config")
            c.get(f"/launch?t={run.app.auth.new_launch_token()}", raw=True)
            st, _, n = c.get("/api/site/nav")
            self.assertEqual(st, 200, n)
            self.assertTrue(n["pages"]["a.md"]["draft"], "differs from origin/main")
            self.assertFalse(n["pages"]["README.md"]["draft"])
            self.assertEqual(c.get("/api/site/page?path=a.md")[2]["text"], "# A, edited outside\n")


if __name__ == "__main__":
    unittest.main()
