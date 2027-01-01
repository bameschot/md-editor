"""Comments on a page, on the server: two people's put together, the resolved ones gone when the page
is published, and none for who only reads. How they are written and shown: test_visual_comments.py."""

import os
import time
import unittest

from app.server import comments, mdindex
from app.tests import test_gitcore, test_server
from app.tests.test_gitcore import git, put

AT = "2027-01-04 10:%02d UTC"


def thread(tid, *said, on='"a line", in Docs', done=False, who="Ann"):
    return "\n".join([f"[{tid}] on {on}", *(f"{who}, {AT % (k + len(tid))}: {s}" for k, s in enumerate(said)), *([f"Resolved by {who}, {AT % 59}"] if done else [])])


def page(text, *threads):
    return text + ("\n<!-- comments\n" + "\n\n".join(threads) + "\n-->\n" if threads else "")


class BlockTest(unittest.TestCase):
    def test_what_is_a_comment_and_what_is_text(self):
        one = thread("a", "hi")
        for text, n in ((page("x\n", one), 1), ("```\n" + page("", one) + "```\n", 0), (page("", one) + "\nafter\n", 1), ("x <!-- comments\n-->\n", 0), ("<!-- comments\nnever closed\n", 0),
                        ("```js\nnot closed\n" + page("", one), 1), ("    <!-- comments\n-->\n", 0)):
            self.assertEqual(len(comments.blocks(text.split("\n"))), n, text)
            if not n:
                self.assertEqual(comments.without(text), text)
        self.assertEqual(comments.without(page("# Docs\r\n\r\nx\r\n", one.replace("\n", "\r\n")).replace("\r\n", "\n").replace("\n", "\r\n")), "# Docs\r\n\r\nx\r\n")

    def test_they_are_no_part_of_the_page(self):
        d = mdindex.parse("p.md", page("# Docs\n\nRead [b](b.md) #ops\n", thread("a", "see [c](c.md) #secret", "# no heading")))
        self.assertEqual((d.text, d.links, d.tags, d.headings), ("Docs\nRead b #ops", ["b.md"], ["ops"], [(1, "Docs")]))

    def test_resolved_ones_go(self):
        a, b = thread("a", "hi", done=True), thread("b", "still open\n    - really")
        self.assertEqual(comments.drop_resolved(page("x\n", a, b)), page("x\n", b))
        self.assertEqual(comments.drop_resolved(page("x\n", a)), "x\n")
        again = a + f"\nBo, {AT % 59}: not yet"
        self.assertEqual(comments.drop_resolved(page("x\n", again)), page("x\n", again), "answered after it was resolved")

    def test_what_is_not_understood_stays(self):
        a = thread("a", "hi")
        odd = "x\n\n<!-- comments\nby hand\n    and more\n" + a + "\n-->\n"
        body, threads = comments.split(odd)
        self.assertEqual((body, list(threads)), ("x\n", ["", "a"]))
        self.assertEqual(comments.joined(body, comments.merge(threads, threads, threads)), "x\n\n<!-- comments\nby hand\n    and more\n\n" + a + "\n-->\n")
        self.assertEqual(comments.drop_resolved(odd.replace(a, thread("a", "hi", done=True))), "x\n\n<!-- comments\nby hand\n    and more\n-->\n")

    def test_two_with_one_id(self):
        one, two = thread("a", "first"), thread("a", "second")
        self.assertEqual(list(comments.split(page("x\n", one, two))[1]), ["a", "a-2"])
        self.assertEqual(self.put_together([one, two], [one, two], [one, two]), page("x\n", one, two))
        self.assertEqual(comments.drop_resolved(page("x\n", thread("a", "first", done=True), two)), page("x\n", two))

    def test_many_at_once_take_no_time(self):
        for lines in (["```", *["<!-- comments", "-->"] * 20000, "```"], ["<!-- comments"] * 40000, ["~~~", "<!-- comments", "~~~"] * 12000 + ["x"] * 20000 + ["-->"]):
            t = time.perf_counter()
            comments.blocks(lines)
            self.assertLess(time.perf_counter() - t, 2)

    def put_together(self, base, ours, theirs):
        text = [comments.split(page("x\n", *t))[1] for t in (base, ours, theirs)]
        return comments.joined("x\n", comments.merge(*text))

    def test_two_versions_put_together(self):
        a, b, c = thread("a", "first"), thread("b", "second"), thread("c", "third")
        self.assertEqual(self.put_together([], [a], [b]), page("x\n", a, b))
        self.assertEqual(self.put_together([a], [a, b], [a, c]), page("x\n", a, b, c))
        self.assertEqual(self.put_together([a], [b], [a, c]), page("x\n", b, c), "what one took out is gone")
        said = thread("a", "first", "and more")
        self.assertEqual(self.put_together([a], [], [said]), page("x\n", said), "unless the other answered")
        mine, other = a + f"\nAnn, {AT % 30}: mine", a + f"\nBo, {AT % 20}: theirs\n    in two lines"
        self.assertEqual(self.put_together([a], [mine], [other]), page("x\n", a + f"\nBo, {AT % 20}: theirs\n    in two lines\nAnn, {AT % 30}: mine"))
        done = thread("a", "first", done=True)
        self.assertEqual(self.put_together([a], [done], [a]), page("x\n", done))
        self.assertEqual(self.put_together([a], [done], [other]), page("x\n", other), "answered meanwhile: open again")


class TogetherTest(unittest.TestCase):
    setUp, tearDown = test_gitcore.HostedGitTest.setUp, test_gitcore.HostedGitTest.tearDown
    register, repo, publish_upstream = test_gitcore.HostedGitTest.register, test_gitcore.HostedGitTest.repo, test_gitcore.HostedGitTest.publish_upstream
    TEXT = "# Docs\n\na line\n\nanother\n\nand the last\n"

    def start(self):
        self.publish_upstream({"p.md": self.TEXT.encode()})
        return self.register("ann")

    def read(self, c, path="p.md"):
        with open(os.path.join(self.repo(c).work, path), encoding="utf-8") as f:
            return f.read()

    def test_both_commented(self):
        a = self.start()
        put(a, "p.md", page(self.TEXT.replace("a line", "a longer line"), thread("a", "mine")).encode())
        self.publish_upstream({"p.md": page(self.TEXT.replace("and the last", "and the very last"), thread("b", "theirs")).encode(), "q.md": b"# Q\n"})
        st, _, body = a.post("/api/git/update")
        self.assertEqual((st, body["merged"]), (200, True), body)
        self.assertEqual(self.read(a), page(self.TEXT.replace("a line", "a longer line").replace("and the last", "and the very last"), thread("a", "mine"), thread("b", "theirs")))
        self.assertEqual(self.read(a, "q.md"), "# Q\n")
        self.assertEqual(git("status", "--porcelain", cwd=self.repo(a).work), "")
        self.assertEqual(a.post("/api/git/update")[2]["reason"], "already up to date")

    def settle(self, choice, line):
        a = self.start()
        put(a, "p.md", page(self.TEXT.replace("a line", "my line"), thread("a", "mine")).encode())
        self.publish_upstream({"p.md": page(self.TEXT.replace("a line", "their line"), thread("b", "theirs")).encode()})
        st, _, body = a.post("/api/git/update")
        self.assertEqual((st, body["conflicts"]), (409, ["p.md"]), body)
        st, _, body = a.post("/api/git/resolve", {"ours": body["ours"], "theirs": body["theirs"], "choices": {"p.md": choice}})
        self.assertEqual(st, 200, body)
        self.assertEqual(self.read(a), page(self.TEXT.replace("a line", line), thread("a", "mine"), thread("b", "theirs")))

    def test_a_text_to_settle_keeps_the_comments_of_both(self):
        self.settle({"take": "theirs"}, "their line")

    def test_a_text_written_anew_keeps_them_too(self):
        self.settle({"content": self.TEXT.replace("a line", "our line")}, "our line")

    def test_publishing_takes_the_resolved_ones_out(self):
        a = self.start()
        put(a, "p.md", page(self.TEXT, thread("a", "done", done=True), thread("b", "open")).encode())
        put(a, "q.md", page("# Q\n", thread("c", "done", done=True)).encode())
        st, _, body = a.post("/api/git/publish", {"title": "Comments"})
        self.assertEqual((st, body["published"]), (200, True), body)
        main = lambda p: git("--git-dir", self.cfg.hosted_repo, "show", f"main:{p}")
        self.assertEqual(main("p.md").strip(), page(self.TEXT, thread("b", "open")).strip())
        self.assertEqual(main("q.md").strip(), "# Q")
        self.assertEqual(self.read(a), page(self.TEXT, thread("b", "open")))
        # Resolved and nothing else: that is a change of its own.
        put(a, "p.md", page(self.TEXT, thread("b", "open", done=True)).encode())
        self.assertTrue(a.post("/api/git/publish", {"title": "Resolved"})[2]["published"])
        self.assertEqual(main("p.md").strip(), self.TEXT.strip())
        # Commented and resolved since: nothing is left to publish.
        put(a, "p.md", page(self.TEXT, thread("d", "never mind", done=True)).encode())
        st, _, body = a.post("/api/git/publish", {"title": "Nothing"})
        self.assertEqual((st, body["published"]), (200, False), body)


class ReaderTest(unittest.TestCase):
    PEOPLE = test_server.TokenServerTest.PEOPLE
    setUp, tearDown, login = test_server.TokenServerTest.setUp, test_server.TokenServerTest.tearDown, test_server.TokenServerTest.login
    register_ann = test_server.TokenServerTest.register_ann

    def test_readers_get_the_page_without_them(self):
        w = os.path.join(self.tmp.name, "w")
        git("clone", "-q", "-b", "main", self.bare, w)
        with open(os.path.join(w, "p.md"), "w", encoding="utf-8") as f:
            f.write(page("# P\n\na line\n", thread("a", "a private remark")))
        git("add", "-A", cwd=w)
        git("commit", "-q", "-m", "p", cwd=w)
        git("push", "-q", "origin", "main", cwd=w)
        commit = git("rev-parse", "HEAD", cwd=w).strip()
        for token, sees in (("tok-vic-1", False), ("tok-ann-1", True)):
            with self.subTest(token=token):
                if sees:
                    c = self.register_ann()
                else:
                    c, st, body = self.login(token)
                    self.assertEqual(st, 200, body)
                    c.refresh_csrf()
                got = {"page": c.get("/api/site/page?path=p.md")[2]["text"].encode(), "version": c.get(f"/api/site/version?path=p.md&commit={commit}", raw=True)[2], "raw": c.get("/api/site/raw?path=p.md", raw=True)[2]}
                for k, text in got.items():
                    self.assertIn(b"a line", text, k)
                    self.assertEqual(b"remark" in text, sees, k)
                self.assertEqual(c.get("/api/site/export")[2]["pages"]["p.md"]["text"], "# P\n\na line\n")
                self.assertEqual(c.get("/api/site/search?q=remark")[2]["results"], [])

    def test_a_comment_is_no_news_for_readers(self):
        w = os.path.join(self.tmp.name, "w")
        git("clone", "-q", "-b", "main", self.bare, w)
        for name, text in (("The page", "# P\n\na line\n"), ("Only a comment", page("# P\n\na line\n", thread("a", "hm"))), ("Both", page("# P\n\nanother line\n", thread("a", "hm", "yes"))), ("Answered", page("# P\n\nanother line\n", thread("a", "hm", "yes", "no")))):
            with open(os.path.join(w, "p.md"), "w", encoding="utf-8") as f:
                f.write(text)
            git("add", "-A", cwd=w)
            git("-c", f"user.name={name}", "commit", "-q", "-m", name, cwd=w)
        git("push", "-q", "origin", "main", cwd=w)
        both = git("rev-parse", "HEAD~1", cwd=w).strip()
        ann = self.register_ann()
        c, st, body = self.login("tok-vic-1")
        self.assertEqual(st, 200, body)
        c.refresh_csrf()
        def news(who):
            return [(x["message"], x["pages"][0]["change"]) for x in who.get("/api/site/changes")[2]["changes"] if x["pages"][0]["path"] == "p.md"]
        self.assertEqual(news(c), [("Both", "changed"), ("The page", "new")])
        self.assertEqual(news(ann), [("Answered", "comments"), ("Both", "changed"), ("Only a comment", "comments"), ("The page", "new")])
        self.assertEqual(c.get("/api/site/page?path=p.md")[2]["updated"]["commit"], both)


if __name__ == "__main__":
    unittest.main()
