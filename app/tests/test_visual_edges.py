"""The Visual view where things meet: code in lists, everything selected, focus coming back, notes in notes,
addresses without a space after them. Each was once wrong, and lost text or put it elsewhere.

In the real app with real keys, as test_visual_blocks.py, whose helpers it uses. DE_BROWSER runs it in firefox or webkit.

    .venv-test/bin/python -m unittest app.tests.test_visual_edges
"""

import unittest

from app.tests.test_visual_blocks import Cases
from app.tests.test_visual_view import expect, sync_playwright

PIE = '```mermaid\npie\n"a" : 1\n```\n'
ALL = "ControlOrMeta+a"
LINK = "ControlOrMeta+k"
# Copies what is selected and gives its text and Markdown; what was copied stays for `REPASTE`.
COPY = """() => { const d = window.clip = new DataTransfer(); document.querySelector('#visual').dispatchEvent(new ClipboardEvent('copy', { clipboardData: d, bubbles: true, cancelable: true }));
  return [d.getData('text/plain'), d.getData('text/markdown')]; }"""
REPASTE = "() => document.querySelector('#visual').dispatchEvent(new ClipboardEvent('paste', { clipboardData: clip, bubbles: true, cancelable: true }))"
IDLE = "() => [...document.querySelectorAll('#toolbar [data-cmd]')].filter(b => b.disabled).map(b => b.dataset.cmd)"


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class VisualEdgesTest(Cases, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.page.set_default_timeout(10000)

    def link(self, href):
        self.keys(LINK)
        self.page.locator("#linkHref").fill(href)
        self.page.locator("#linkHref").press("Enter")

    # ---------- nothing typed is lost or moved ----------
    def test_code_in_a_list_keeps_its_spaces(self):
        md = "- a\n\n  ```\n  def f():\n      x = 1\n  ```\n"
        self.cases(
            ("Enter in an indented line", md, [("caret", "x = 1", 5), ("keys", "Enter"), ("type", "y = 2")], "- a\n\n  ```\n  def f():\n      x = 1\n      y = 2\n  ```\n"),
            ("twice", md, [("caret", "x = 1", 5), ("keys", "Enter", "Enter"), ("type", "y")], "- a\n\n  ```\n  def f():\n      x = 1\n      \n      y\n  ```\n"),
            ("Tab in an empty line", "- a\n\n  ```\n  b\n  ```\n", [("caret", "b", 1), ("keys", "Enter", "Tab"), ("type", "c")], "- a\n\n  ```\n  b\n    c\n  ```\n"),
        )
        self.assertEqual(self.problems, [])

    def test_everything_can_be_selected(self):
        for name, md in (("a footnote", "aa[^1]\n\nend\n\n[^1]: note\n"), ("a diagram first", PIE + "\naa\n"), ("a diagram last", "aa\n\n" + PIE),
                         ("contents first", "[toc]\n\n# aa\n\nb\n"), ("a page first", "![[None]]\n\naa\n"), ("only a diagram", PIE), ("text", "x\n\naa\n")):
            for key, want in (("Delete", "Q"), (None, "Q")):
                with self.subTest(name, key=key):
                    self.write(md)
                    self.page.locator("#visual").focus()
                    self.keys("ControlOrMeta+Home", ALL)
                    if key:
                        self.keys(key)
                    self.type("Q")
                    self.assertEqual(self.md().replace("[^1]: note", "").strip(), want)

    def test_the_caret_is_where_it_was(self):
        """Back from what opened over the page."""
        for keys in (["ControlOrMeta+Shift+p"], ["ControlOrMeta+p"], ["ControlOrMeta+f"], [LINK]):
            with self.subTest(keys):
                self.write("aa\n\nbb\n")
                self.caret("bb", 1)
                self.keys(*keys)
                self.page.wait_for_function("document.activeElement.matches('input')")
                self.keys("Escape")
                self.page.wait_for_function("document.activeElement.id === 'visual'")
                self.type("Q")
                self.same("aa\n\nbQb\n")

    def test_everything_stays_in_its_order(self):
        table = "| h |\n| --- |\n| c |\n"
        self.cases(
            ("code of a selection over a table", f"one\n\n{table}\ntwo\n\nend\n", [("caret", "one", 0, "two"), ("tool", "codeblock")], f"```\none\n```\n\n{table}\n```\ntwo\n```\n\nend\n"),
            ("over code", "one\n\n```\nx\n```\n\ntwo\n", [("caret", "one", 0, "two"), ("tool", "codeblock")], "```\none\n```\n\n```\nx\n```\n\n```\ntwo\n```\n"),
            ("out of an item that goes on", "- aa\n  - bb\n\n  cc\n", [("caret", "bb", 0), ("keys", "Shift+Tab")], "- aa\n- bb\n\n  cc\n"),
            ("… by Backspace", "- aa\n  - bb\n\n  cc\n", [("caret", "bb", 0), ("keys", "Backspace")], "- aa\n- bb\n\n  cc\n"),
        )

    # ---------- addresses and tags ----------
    def test_an_address_ends_with_its_line(self):
        at = ("caret", "aa", 2)
        self.cases(
            ("Enter", "aa\n", [at, ("type", " https://x.y/z"), ("keys", "Enter"), ("type", "b")], "aa https://x.y/z\n\nb\n"),
            ("the caret elsewhere", "aa\n\nbb\n", [at, ("type", " https://x.y/z"), ("caret", "bb", 1), ("type", "Q")], "aa https://x.y/z\n\nbQb\n"),
            ("no dot in it", "aa\n", [at, ("type", " http://localhost:80/x b")], "aa http://localhost:80/x b\n"),
            ("a tag", "aa\n", [at, ("type", " #tag"), ("keys", "Enter"), ("type", "b")], "aa #tag\n\nb\n"),
            ("pasted", "aa\n", [at, ("type", " "), ("paste", "https://x.y/z")], "aa https://x.y/z\n"),
            ("pasted in a text", "aa\n", [at, ("paste", " see https://x.y/a_b. Or www.q.com, ok")], "aa see https://x.y/a_b. Or www.q.com, ok\n"),
            ("pasted in code", "```\naa\n```\n", [at, ("paste", "https://x.y/z")], "```\naahttps://x.y/z\n```\n"),
        )
        self.write("aa\n")                                        # left while the caret is still behind it
        self.do(at)
        self.type(" https://x.y/z")
        self.page.locator('[data-view="edit"]').click()
        expect(self.page.locator("#editor")).to_have_value("aa https://x.y/z\n")

    def test_links_keep_what_they_have(self):
        for name, md, caret, href, want in (
            ("its title", 'a [bb](http://u.v "Tip") c\n', ("bb", 1), "http://x.y", 'a [bb](http://x.y "Tip") c\n'),
            ("nothing changed", 'a [b **c**](http://u.v "Tip") d\n', ("b ", 1), "http://u.v", 'a [b **c**](http://u.v "Tip") d\n'),
            ("a site", "aa\n", ("aa", 0, "aa"), "claude.ai", "[aa](https://claude.ai)\n"),
            ("a file", "aa\n", ("aa", 0, "aa"), "guide.md", "[aa](guide.md)\n"),
        ):
            with self.subTest(name):
                self.write(md)
                self.caret(*caret)
                self.link(href)
                self.same(want)

    def test_a_picture_and_a_paragraph_are_linked(self):
        self.write("a ![i](x.png) c\n")
        pick = "() => { const x = document.querySelector('#visual p img'), p = x.parentNode, k = [...p.childNodes].indexOf(x); getSelection().setBaseAndExtent(p, k, p, k + 1); }"
        self.page.locator("#visual").focus()
        self.page.evaluate(pick)
        self.page.wait_for_timeout(50)
        self.paste("https://x.y")
        self.same("a [![i](x.png)](https://x.y) c\n")
        for by in ("paste", "keys"):
            with self.subTest(by):
                self.write("aa\n\nbb\n")
                self.page.locator("#visual p").first.click(click_count=3)
                if by == "paste":
                    self.paste("https://x.y")
                else:
                    self.link("https://x.y")
                self.same("[aa](https://x.y)\n\nbb\n")
        self.assertEqual(self.problems, [])

    # ---------- notes ----------
    def test_notes_in_notes(self):
        note = "> [!NOTE]\n> aa\n"
        self.cases(
            ("typed", note, [("caret", "aa", 2), ("keys", "Enter"), ("type", "> [!TIP] b")], "> [!NOTE]\n> aa\n>\n> > [!TIP]\n> > b\n"),
            ("Backspace before the text", note, [("caret", "aa", 0), ("keys", "Backspace"), ("type", "b")], "baa\n"),
            ("a title of its own is text", "> [!NOTE] Mine\n> aa\n", [("caret", "aa", 0), ("keys", "Backspace")], "> [!NOTE] Mineaa\n"),
            ("the button changes the one around", note, [("caret", "aa", 1), ("note", "tip")], "> [!TIP]\n> aa\n"),
        )
        self.write("> [!TIP]\n> a tip\n")
        self.keys("ControlOrMeta+f")
        self.page.locator("#findInput").fill("tip")
        expect(self.page.locator("#findCount")).to_have_text("1 of 1")

    # ---------- copied ----------
    def test_what_is_copied(self):
        for name, md, caret, text, copied in (
            ("a ticked task", "- [x] aa\n- [ ] bb\n", ("aa", 0, "bb"), None, "- [x] aa\n- [ ] bb"),
            ("a line break", "aa\\\nbb\n", ("aa", 0, "bb"), "aa\nbb", None),
            ("over code", "aa\n\n```js\nx\n```\n\nbb\n", ("aa", 0, "bb"), None, "aa\n\n```js\nx\n```\n\nbb"),
        ):
            with self.subTest(name):
                self.write(md)
                self.caret(*caret)
                self.page.wait_for_timeout(50)
                got = self.page.evaluate(COPY)
                self.assertNotIn("Copy", got[0])
                if text:
                    self.assertEqual(got[0], text)
                if copied:
                    self.assertEqual(got[1].strip(), copied)
        self.write("aa[^1] bb\n\n[^1]: note\n\nend\n")            # a footnote is still one where it is pasted
        self.caret("aa", 0, " bb")
        self.page.wait_for_timeout(50)
        self.page.evaluate(COPY)
        self.caret("end", 3)
        self.page.evaluate(REPASTE)
        self.same("aa[^1] bb\n\n[^1]: note\n\nendaa[^1] bb\n")

    # ---------- lists ----------
    def test_lists_stay_one_and_numbered(self):
        ol = "1. aa\n2. bb\n3. cc\n"
        self.cases(
            ("a task among numbers", ol, [("caret", "bb", 2), ("tool", "task")], "1. aa\n2. [ ] bb\n3. cc\n"),
            ("in and out again", ol, [("caret", "bb", 2), ("keys", "Tab", "Shift+Tab"), ("type", "x")], "1. aa\n2. bbx\n3. cc\n"),
            ("all alike stay so", "1. aa\n1. bb\n", [("caret", "bb", 2), ("keys", "Enter"), ("type", "c")], "1. aa\n1. bb\n1. c\n"),
            ("text of an item with items", "- aa\n- bb\n  - cc\n- dd\n", [("caret", "bb", 1), ("tool", "ul")], "- aa\n\nbb\n\n- cc\n- dd\n"),
        )

    # ---------- buttons ----------
    def test_buttons_that_can_do_nothing_say_so(self):
        md = f"aa\n\n> [!TIP] Mine\n> bb\n\n```\ncc\n```\n\n| dd |\n| --- |\n| ee |\n\n- ff\n\n{PIE}\nend\n"
        self.write(md)
        for text, off, on in (("aa", ["indent", "outdent"], ["heading", "bold", "table", "codeblock"]), ("Mine", ["heading", "ul", "codeblock"], ["bold", "link", "callout"]),
                              ("cc", ["heading", "bold", "link", "image"], ["codeblock", "indent"]), ("ee", ["heading", "ul", "table", "diagram"], ["bold", "link"]), ("ff", [], ["indent", "heading"])):
            with self.subTest(text):
                self.caret(text, 1)
                for x, dead in [(x, True) for x in off] + [(x, False) for x in on]:
                    b = self.page.locator(f'#toolbar [data-cmd="{x}"]')
                    (expect(b).to_be_disabled if dead else expect(b).to_be_enabled)()
        self.caret("ff", 2)
        self.keys("ArrowDown")                                    # the diagram, selected whole
        expect(self.page.locator('#toolbar [data-cmd="heading"]')).to_be_disabled()
        expect(self.page.locator('#toolbar [data-cmd="table"]')).to_be_enabled()
        self.page.locator('[data-view="edit"]').click()
        self.page.locator("#editor").focus()
        self.assertEqual(self.page.evaluate(IDLE), [])

    # ---------- Markdown typed and pasted ----------
    def test_more_markdown_is_understood(self):
        new = [("caret", "aa", 2), ("keys", "Enter")]
        table = "| a | b |\n| --- | --- |\n| 1 | 2 |\n"
        self.cases(
            ("bold italic", "aa\n", [("caret", "aa", 2), ("type", " ***b*** c")], "aa ***b*** c\n"),
            ("not a sum", "aa\n", [("caret", "aa", 2), ("type", " 2***3")], "aa 2\\*\\*\\*3\n"),
            ("a footnote", "aa\n\nbb[^1]\n\n[^1]: note\n", [("caret", "aa", 2), ("type", "[^1] c")], "aa[^1] c\n\nbb[^1]\n\n[^1]: note\n"),
            ("contents", "aa\n", [*new, ("type", "[toc]"), ("keys", "Enter"), ("type", "c")], "aa\n\n[TOC]\n\nc\n"),
            ("a page", "aa\n", [*new, ("type", "![[None]]"), ("keys", "Enter"), ("type", "c")], "aa\n\n![[None]]\n\nc\n"),
            ("a table", "aa\n", [*new, ("paste", table)], "aa\n\n" + table),
            ("a link", "aa\n", [("caret", "aa", 2), ("type", " "), ("paste", "[b](http://x.y)")], "aa [b](http://x.y)\n"),
            ("footnotes below a line that begins with code", "- a\n- ```` ``` ````\n\nx[^1]\n\n[^1]: note\n", [("caret", "```", 0), ("tool", "ul")], "- a\n\n```` ``` ````\n\nx[^1]\n\n[^1]: note\n"),
            ("text with bars", "aa\n", [("caret", "aa", 2), ("paste", " a | b")], "aa a | b\n"),
        )

    def test_slash_only_adds(self):
        self.cases(
            ("a heading", "## aa\n", [("caret", "aa", 0), ("type", "/h2"), ("keys", "Enter")], "## aa\n"),
            ("a list", "- aa\n- bb\n", [("caret", "bb", 0), ("type", "/bullet"), ("keys", "Enter")], "- aa\n- bb\n"),
            ("a quote", "> aa\n", [("caret", "aa", 0), ("type", "/quote"), ("keys", "Enter")], "> > aa\n"),
        )

    def test_the_caret_stays_with_the_text(self):
        self.cases(
            ("code off", "```\naabb\n```\n", [("caret", "aabb", 2), ("tool", "codeblock"), ("type", "Q")], "aaQbb\n"),
            ("code on", "aabb\n", [("caret", "aabb", 2), ("tool", "codeblock"), ("type", "Q")], "```\naaQbb\n```\n"),
            ("a line break in it", "aa\\\nbb\n", [("caret", "bb", 1), ("tool", "codeblock"), ("type", "Q")], "```\naa\nbQb\n```\n"),
        )
        self.write("aa\n\n```\npie\n```\n\nbb\n")
        self.page.locator("#visual .cb-lang").click()
        self.type("mermaid")
        self.keys("Enter", "Enter")                               # the diagram is selected: Enter writes on below it
        self.type("Q")
        self.same("aa\n\n```mermaid\npie\n```\n\nQ\n\nbb\n")


if __name__ == "__main__":
    unittest.main()
