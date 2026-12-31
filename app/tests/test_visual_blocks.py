"""The Visual view's lists, tasks, quotes, callouts and code, Markdown typed as Markdown, and pasting.

Each case is a page, what is done to it, and the Markdown it must be then. In the real app with real keys, as
test_visual_view.py, whose helpers it uses. DE_BROWSER runs it in firefox or webkit.

    .venv-test/bin/python -m unittest app.tests.test_visual_blocks
"""

import unittest

from app.tests.test_visual_view import BROWSER, VisualPage, expect, sync_playwright

UNDO = "ControlOrMeta+z"


class Cases(VisualPage):
    def do(self, step):
        """A step: ("caret", text, …), ("keys", key, …), ("type", text), ("tool", command), ("menu", choice), ("note", type), ("paste", text, html) or ("click", selector)."""
        kind, *a = step
        if kind == "caret":
            self.caret(*a)
        elif kind == "keys":
            self.keys(*a)
        elif kind == "type":
            self.type(*a)
        elif kind == "tool":
            self.page.locator(f'#toolbar [data-cmd="{a[0]}"]').click()
        elif kind == "menu":
            self.page.locator(f'.menu [data-name="{a[0]}"]').click()
        elif kind == "note":
            self.do(("tool", "callout"))
            self.do(("menu", a[0]))
        elif kind == "paste":
            self.paste(*a)
        elif kind == "click":
            self.page.locator(f"#visual {a[0]}").first.click()

    def cases(self, *cases):
        """(name, Markdown before, steps, Markdown after). Undoing everything gives the page back."""
        for name, md, steps, want in cases:
            with self.subTest(name):
                self.write(md)
                for s in steps:
                    self.do(s)
                self.same(want)
                for _ in range(40):
                    if self.md() == md:
                        break
                    self.keys(UNDO)
                self.same(md)


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class VisualBlocksTest(Cases, unittest.TestCase):
    # ---------- lists ----------
    def test_typing_in_lists(self):
        self.cases(
            ("in an item", "* a\n* b\n\nend\n", [("caret", "b", 1), ("type", "x")], "* a\n* bx\n\nend\n"),
            ("a wrapped item", "- aa\n  b\n- c\n", [("caret", "aa", 2), ("type", "x")], "- aax\n  b\n- c\n"),
            ("a new item", "- a\n- b\n", [("caret", "a", 1), ("keys", "Enter"), ("type", "x")], "- a\n- x\n- b\n"),
            ("a parted item", "1. ab\n2. c\n", [("caret", "ab", 1), ("keys", "Enter")], "1. a\n2. b\n3. c\n"),
            ("its own list goes along", "- ab\n  - c\n", [("caret", "ab", 1), ("keys", "Enter")], "- a\n- b\n  - c\n"),
            ("an item before", "- a\n", [("caret", "a", 0), ("keys", "Enter", "ArrowUp"), ("type", "x")], "- x\n- a\n"),
            ("Enter twice leaves", "- a\n", [("caret", "a", 1), ("keys", "Enter", "Enter"), ("type", "x")], "- a\n\nx\n"),
            ("… in the middle", "- a\n- b\n", [("caret", "a", 1), ("keys", "Enter", "Enter"), ("type", "x")], "- a\n\nx\n\n- b\n"),
            ("… a nested one", "- a\n  - b\n", [("caret", "b", 1), ("keys", "Enter", "Enter"), ("type", "x")], "- a\n  - b\n- x\n"),
            ("a line break", "- a\n- b\n", [("caret", "a", 1), ("keys", "Shift+Enter"), ("type", "x")], "- a\\\n  x\n- b\n"),
            ("bold", "- a b\n- c\n", [("caret", "a b", 0, "c"), ("keys", "ControlOrMeta+b")], "- **a b**\n- **c**\n"),
        )

    def test_joining_in_lists(self):
        self.cases(
            ("Backspace takes the bullet", "- a\n- b\n- c\n", [("caret", "b", 0), ("keys", "Backspace")], "- a\n\nb\n\n- c\n"),
            ("… then joins", "- a\n- b\n- c\n", [("caret", "b", 0), ("keys", "Backspace", "Backspace")], "- ab\n- c\n"),
            ("… moves a nested item out", "- a\n  - b\n", [("caret", "b", 0), ("keys", "Backspace")], "- a\n- b\n"),
            ("… a task", "- [ ] a\n- [x] b\n", [("caret", "b", 0), ("keys", "Backspace")], "- [ ] a\n\nb\n"),
            ("Delete joins the next", "- a\n- b\n\nc\n", [("caret", "a", 1), ("keys", "Delete")], "- ab\n\nc\n"),
            ("… with its list", "- a\n- b\n  - c\n", [("caret", "a", 1), ("keys", "Delete")], "- ab\n  - c\n"),
            ("over items", "- one\n- two\n- three\n\nlast\n", [("caret", "one", 1, "thr"), ("keys", "Delete")], "- oee\n\nlast\n"),
            ("over a list into text", "- one\n- two\n\nlast\n", [("caret", "two", 1, "la"), ("type", "X")], "- one\n- tXst\n"),
        )

    def test_list_commands(self):
        self.cases(
            ("Tab", "- a\n- b\n- c\n", [("caret", "b", 0, "c"), ("keys", "Tab")], "- a\n  - b\n  - c\n"),
            ("Shift+Tab", "- a\n  - b\n  - c\n", [("caret", "b", 0), ("keys", "Shift+Tab")], "- a\n- b\n  - c\n"),
            ("the buttons", "1. a\n2. b\n", [("caret", "b", 0), ("tool", "indent")], "1. a\n   1. b\n"),
            ("a list of paragraphs", "a\n\n## b\n\nc\n", [("caret", "a", 0, "b"), ("tool", "ul")], "- a\n- b\n\nc\n"),
            ("one added to a list", "- a\n\nb\n", [("caret", "b", 0), ("tool", "ul")], "- a\n- b\n"),
            ("no list", "- a\n- b\n- c\n", [("caret", "b", 0), ("tool", "ul")], "- a\n\nb\n\n- c\n"),
            ("another kind", "- a\n- b\n", [("caret", "b", 0), ("keys", "ControlOrMeta+Shift+Digit7")], "1. a\n2. b\n"),
            ("a task of an item", "- a\n- b\n", [("caret", "b", 0), ("tool", "task")], "- a\n- [ ] b\n"),
            ("ticked by key", "- [ ] a\n- [ ] b\n", [("caret", "b", 0), ("keys", "ControlOrMeta+Enter")], "- [ ] a\n- [x] b\n"),
            ("ticked by click", "> - [ ] a\n> - [x] b\n", [("click", "input >> nth=1")], "> - [ ] a\n> - [ ] b\n"),
            # (what a list's items say is remembered by their HTML, which doesn't tell what is ticked)
            ("ticked, alike", "- [ ] a\n- [ ] a\n- [ ] a\n", [("click", "input >> nth=1"), ("click", "input >> nth=2"), ("click", "input >> nth=1")], "- [ ] a\n- [ ] a\n- [x] a\n"),
            ("ticked further in", "- a\n  - [ ] b\n- a\n  - [ ] b\n- [x] c\n  - [ ] b\n", [("click", "input >> nth=1"), ("click", "input >> nth=3"), ("caret", "c", 1), ("type", "d")], "- a\n  - [ ] b\n- a\n  - [x] b\n- [x] cd\n  - [x] b\n"),
            ("… and back", "- a\n  - [ ] b\n", [("click", "input"), ("caret", "b", 1), ("type", "c"), ("click", "input")], "- a\n  - [ ] bc\n"),
        )

    # ---------- quotes, callouts, code ----------
    def test_quotes(self):
        self.cases(
            ("typing", "> a\n> b\n", [("caret", "a", 1), ("type", "x")], "> ax\n> b\n"),
            ("Enter, and out", "> a\n", [("caret", "a", 1), ("keys", "Enter"), ("type", "b"), ("keys", "Enter", "Enter"), ("type", "c")], "> a\n>\n> b\n\nc\n"),
            ("on", "a\n\n- b\n", [("caret", "a", 0, "b"), ("tool", "quote")], "> a\n>\n> - b\n"),
            ("off", "> a\n>\n> b\n>\n> c\n", [("caret", "b", 0), ("tool", "quote")], "> a\n\nb\n\n> c\n"),
            ("Backspace", "> a\n", [("caret", "a", 0), ("keys", "Backspace")], "a\n"),
        )

    def test_callouts(self):
        self.cases(
            ("the text", "> [!NOTE]- T\n> a\n", [("caret", "a", 1), ("type", " x")], "> [!NOTE]- T\n> a x\n"),
            ("the title", "> [!NOTE] Ti *x*\n> a\n", [("caret", "Ti", 2), ("type", "tle")], "> [!NOTE] Title *x*\n> a\n"),
            ("no title", "> [!NOTE] T\n> a\n", [("caret", "T", 1), ("keys", "Backspace")], "> [!NOTE]\n> a\n"),
            ("Enter in the title", "> [!NOTE]\n> a\n", [("caret", "Note", 4), ("keys", "Enter"), ("type", "x")], "> [!NOTE]\n> x\n>\n> a\n"),
            ("out below", "> [!TIP]\n> a\n", [("caret", "a", 1), ("keys", "Enter", "Enter"), ("type", "x")], "> [!TIP]\n> a\n\nx\n"),
            ("another kind", "> [!NOTE] T\n> a\n", [("click", ".callout-title svg"), ("menu", "warning")], "> [!WARNING] T\n> a\n"),
            ("… by the button", "> [!NOTE]-\n> a\n", [("caret", "a", 1), ("note", "important"), ("type", "b")], "> [!IMPORTANT]-\n> ab\n"),
            ("a new one", "a *b*\n\nc\n", [("caret", "a ", 1), ("note", "tip"), ("type", "x")], "> [!TIP]\n> ax *b*\n\nc\n"),
            ("… of nothing yet", "a\n", [("caret", "a", 1), ("keys", "Enter"), ("note", "caution"), ("type", "x")], "a\n\n> [!CAUTION]\n> x\n"),
            ("none by the button", "> [!NOTE] T\n> a\n>\n> - b\n", [("caret", "a", 1), ("note", "off"), ("type", "x")], "T\n\nax\n\n- b\n"),
            ("none by its icon", "> [!NOTE]\n> a\n", [("click", ".callout-title svg"), ("menu", "off")], "a\n"),
            ("no callout", "> [!NOTE] T\n> a\n", [("caret", "T", 0), ("keys", "Backspace")], "T\n\na\n"),
        )

    def test_the_list_of_notes(self):
        button, menu = self.page.locator('#toolbar [data-cmd="callout"]'), self.page.locator(".menu")
        self.write("a\n\n> [!TIP]\n> b\n")
        self.caret("a", 1)
        button.click()
        self.assertEqual(menu.locator(".menu-item").all_inner_texts(), ["Note", "Tip", "Important", "Warning", "Caution"])
        expect(menu.locator('[aria-checked="true"]')).to_have_count(0)
        self.keys("Escape")
        self.caret("b", 1)
        self.assertEqual(button.get_attribute("aria-pressed"), "true")
        button.click()
        expect(menu.locator('[aria-checked="true"]')).to_have_text("Tip")
        expect(menu.locator(".menu-item")).to_have_count(6)
        self.keys("Escape")
        self.page.locator("#visual .callout-title svg").click()   # and from the icon, back into the text
        expect(menu.locator('[aria-checked="true"]')).to_have_text("Tip")
        self.keys("Escape")
        expect(self.page.locator("#visual")).to_be_focused()
        self.same("a\n\n> [!TIP]\n> b\n")
        self.do(("note", "warning"))
        self.keys(UNDO)
        self.same("a\n\n> [!TIP]\n> b\n")

    def test_notes_in_the_markdown_view(self):
        """`|` in the texts: the caret, or the ends of the selection."""
        self.write("x\n")
        self.view("edit")
        for name, text, kind, want in (
            ("a paragraph", "one\nt|wo\n\nend\n", "note", "> [!NOTE]\n> one\n> t|wo\n\nend\n"),
            ("several", "o|ne\ntwo\n\ne|nd\n", "tip", "> [!TIP]\n> o|ne\n> two\n>\n> e|nd\n"),
            ("with room around it", "x\n```\n|a\n```\ny\n", "tip", "x\n\n> [!TIP]\n> ```\n> |a\n> ```\n\ny\n"),
            ("a quote", "> |a\n> b\n", "caution", "> [!CAUTION]\n> |a\n> b\n"),
            ("of nothing yet", "a\n\n|", "tip", "a\n\n> [!TIP]\n> |"),
            ("another type", "> [!NOTE]- T\n> a|\n", "important", "> [!IMPORTANT]- T\n> a|\n"),
            ("the one inside", "> [!NOTE]\n> a\n>\n> > [!tip]\n> > |b\n", "caution", "> [!NOTE]\n> a\n>\n> > [!CAUTION]\n> > |b\n"),
            ("the one around", "> [!NOTE]\n> > [!TIP]\n> > b\n>\n> |c\n", "tip", "> [!TIP]\n> > [!TIP]\n> > b\n>\n> |c\n"),
            ("in a list", "- > [!TIP] T\n  > |a\n", "note", "- > [!NOTE] T\n  > |a\n"),
            ("none", "x\n\n> [!NOTE]\n> a|\n>\n> - b\n", "off", "x\n\na|\n\n- b\n"),
            ("none, with a title", "> [!NOTE]- T *t*\n> |a\n", "off", "T *t*\n\n|a\n"),
            ("none, inside", "> a\n>\n> > [!TIP] T\n> > |b\n", "off", "> a\n>\n> T\n>\n> |b\n"),
            ("not in front matter", "---\nt|itle: x\n---\na\n", "note", "---\nt|itle: x\n---\na\n"),
        ):
            with self.subTest(name):
                self.page.evaluate("""t => { const e = document.querySelector('#editor'), a = t.indexOf('|'), z = t.lastIndexOf('|'); e.focus(); e.value = t.replaceAll('|', '');
                  e.dispatchEvent(new Event('input', { bubbles: true })); e.setSelectionRange(a, z > a ? z - 1 : a); }""", text)
                self.do(("note", kind))
                got = self.page.evaluate("(({ value: v, selectionStart: a, selectionEnd: z }) => v.slice(0, a) + '|' + (z > a ? v.slice(a, z) + '|' : '') + v.slice(z))(document.querySelector('#editor'))")
                self.assertEqual(got, want)

    def test_code(self):
        self.cases(
            ("typing", "```js\nlet a;\n```\n", [("caret", "a;", 2), ("type", " **b**")], "```js\nlet a; **b**\n```\n"),
            ("new lines keep the indent", "```\n  a\n```\n", [("caret", "  a", 3), ("keys", "Enter"), ("type", "b")], "```\n  a\n  b\n```\n"),
            ("empty lines, and out", "```\na\n```\n", [("caret", "a", 1), ("keys", "Enter", "Enter"), ("type", "b"), ("keys", "Enter", "Enter", "Enter"), ("type", "c")], "```\na\n\nb\n```\n\nc\n"),
            ("out by key", "```\na\n```\n", [("caret", "a", 0), ("keys", "ControlOrMeta+Enter"), ("type", "c")], "```\na\n```\n\nc\n"),
            ("emptied and filled", "```\na\n```\n\nz\n", [("caret", "a", 1), ("keys", "Backspace"), ("type", "b")], "```\nb\n```\n\nz\n"),
            ("emptied and gone", "```\na\n```\n\nz\n", [("caret", "a", 1), ("keys", "Backspace", "Backspace"), ("type", "b")], "b\n\nz\n"),
            ("Tab", "```\na\nb\n```\n", [("caret", "a\nb", 0, "a\nb"), ("keys", "Tab")], "```\n  a\n  b\n```\n"),
            ("Shift+Tab", "```\n  a\n  b\n```\n", [("caret", "  a", 3), ("keys", "Shift+Tab")], "```\na\n  b\n```\n"),
            ("from text", "a **b**\n\nc\n", [("caret", "a ", 0, "c"), ("tool", "codeblock")], "```\na b\nc\n```\n"),
            ("to text", "```js\na\nb\n\nc\n```\n", [("caret", "a", 0), ("tool", "codeblock")], "a\\\nb\n\nc\n"),
            ("indented code stays so", "x\n\n    a\n    b\n", [("caret", "a", 1), ("type", "c")], "x\n\n    ac\n    b\n"),
        )

    def test_the_language_of_code(self):
        self.write("```\nlet a\n```\n\n```\npie\n```\n")
        lang = self.page.locator("#visual .cb-lang")
        lang.first.fill("js")
        self.keys("Enter")
        self.same("```js\nlet a\n```\n\n```\npie\n```\n")
        expect(self.page.locator("#visual .hl-kw")).to_have_count(1)         # and coloured
        self.type("x")                                                        # the caret is in the code
        self.same("```js\nxlet a\n```\n\n```\npie\n```\n")
        lang.nth(1).fill("mermaid")
        self.keys("Enter")
        self.same("```js\nxlet a\n```\n\n```mermaid\npie\n```\n")
        expect(self.page.locator("#visual .mmd")).to_have_count(1)            # drawn

    def test_what_stands_in_a_list_and_cannot_be_typed_in(self):
        self.write("- a\n\n  ```mermaid\n  pie\n  ```\n- b\n")
        self.page.locator("#visual .mmd").first.click()
        self.keys("Escape")
        expect(self.page.locator("#visual .mmd.v-picked")).to_have_count(1)
        self.keys("Backspace")
        self.assertRegex(self.md(), r"^- a\n+- b\n$")
        self.keys(UNDO)
        self.assertIn("  pie\n", self.md())

    def test_a_page_that_begins_with_a_block(self):
        self.write("- a\n")
        self.caret("a", 0)
        self.keys("ArrowUp")
        self.type("x")
        self.same("x\n\n- a\n")

    # ---------- Markdown typed ----------
    def test_markdown_typed(self):
        new = [("caret", "x", 1), ("keys", "Enter")]
        self.cases(
            ("bullets", "x\n", [*new, ("type", "- a"), ("keys", "Enter"), ("type", "b")], "x\n\n- a\n- b\n"),
            ("numbers", "x\n", [*new, ("type", "3. a"), ("keys", "Enter"), ("type", "b")], "x\n\n3. a\n4. b\n"),
            ("tasks", "x\n", [*new, ("type", "- [x] a"), ("keys", "Enter"), ("type", "b")], "x\n\n- [x] a\n- [ ] b\n"),
            ("a heading", "x\n", [*new, ("type", "## a"), ("keys", "Enter"), ("type", "b")], "x\n\n## a\n\nb\n"),
            ("a quote", "x\n", [*new, ("type", "> a")], "x\n\n> a\n"),
            ("a callout", "x\n", [*new, ("type", "> [!tip] a")], "x\n\n> [!TIP]\n> a\n"),
            ("code", "x\n", [*new, ("type", "```js"), ("keys", "Enter"), ("type", "- a")], "x\n\n```js\n- a\n```\n"),
            ("a divider", "x\n", [*new, ("type", "---"), ("keys", "Enter"), ("type", "a")], "x\n\n---\n\na\n"),
            ("marks", "x\n", [("caret", "x", 1), ("type", " **a b** c *d* `e*f*` ~~g~~ ==h== _i_ j")], "x **a b** c *d* `e*f*` ~~g~~ ==h== *i* j\n"),
            ("marks in marks", "x\n", [("caret", "x", 1), ("type", " **a *b* c** d")], "x **a *b* c** d\n"),
            ("links", "x\n", [("caret", "x", 1), ("type", " [a b](http://b.c/d) https://e.f, www.g.h i")], "x [a b](http://b.c/d) https://e.f, www.g.h i\n"),
            ("a tag", "x\n", [("caret", "x", 1), ("type", " #one-two #3 y")], "x #one-two #3 y\n"),
            ("a wiki link and a picture", "x\n", [("caret", "x", 1), ("type", " [[Page|p]] ![a](b.png) y")], "x [[Page|p]] ![a](b.png) y\n"),
            ("just text", "x\n", [("caret", "x", 1), ("type", " 2 * 3 * 4 a_b_c 5 ~ 6")], "x 2 * 3 * 4 a_b_c 5 ~ 6\n"),
        )

    def test_typed_markdown_taken_back(self):
        new = [("caret", "x", 1), ("keys", "Enter")]
        self.cases(
            ("bullets", "x\n", [*new, ("type", "- "), ("keys", "Backspace"), ("type", "a")], "x\n\n\\- a\n"),
            ("bold", "x\n", [("caret", "x", 1), ("type", " **a**"), ("keys", "Backspace"), ("type", "b")], "x \\*\\*a\\*\\*b\n"),
            ("by Undo", "x\n", [("caret", "x", 1), ("type", " `a`"), ("keys", UNDO)], "x \\`a\\`\n"),
        )

    def test_the_slash_menu(self):
        new = [("caret", "x", 1), ("keys", "Enter")]
        self.cases(
            ("a list", "x\n", [*new, ("type", "/num"), ("keys", "Enter"), ("type", "a")], "x\n\n1. a\n"),
            ("a callout", "x\n", [*new, ("type", "/warn"), ("keys", "Enter"), ("type", "a")], "x\n\n> [!WARNING]\n> a\n"),
            ("the second", "x\n", [*new, ("type", "/heading"), ("keys", "ArrowDown", "Enter"), ("type", "a")], "x\n\n## a\n"),
            ("contents", "x\n\n# H\n", [*new, ("type", "/toc"), ("keys", "Tab")], "x\n\n[TOC]\n\n# H\n"),
            ("in a line", "x\n", [("caret", "x", 1), ("type", " /bold"), ("keys", "Enter"), ("type", "a")], "x **a**\n"),
            ("closed", "x\n", [("caret", "x", 1), ("type", " /head"), ("keys", "Escape"), ("type", "er")], "x /header\n"),
            ("a link to a page", "x\n", [("caret", "x", 1), ("type", " [[New page"), ("keys", "Enter"), ("type", " y")], "x [[New page]] y\n"),
        )
        self.write("x\n")
        self.caret("x", 1)
        self.keys("Enter")
        self.type("/quo")
        self.page.locator("#visualAsk [role=option]").click()
        self.type("a")
        self.same("x\n\n> a\n")
        expect(self.page.locator("#visualAsk")).to_be_hidden()

    # ---------- pasting ----------
    @unittest.skipIf(BROWSER != "chromium", "only Chromium lets a script make a paste")
    def test_pasting_with_formatting(self):
        two = "<ul><li>one<li><b>two</b></ul>"
        self.cases(
            ("a list", "a\n", [("caret", "a", 1), ("keys", "Enter"), ("paste", "one two", two)], "a\n\n- one\n- **two**\n"),
            ("into a list", "- a\n- b\n", [("caret", "a", 1), ("keys", "Enter"), ("paste", "one two", two)], "- a\n- one\n- **two**\n- b\n"),
            ("a few words", "ab\n", [("caret", "ab", 1), ("paste", "x y", "<b>x</b> y")], "a**x** yb\n"),
            ("blocks in the middle", "ab\n", [("caret", "ab", 1), ("paste", "1 2 3", "<p>1</p><h2>2</h2><p>3</p>")], "a1\n\n## 2\n\n3b\n"),
            ("Markdown", "a\n", [("caret", "a", 1), ("keys", "Enter"), ("paste", "# T\n\n- x\n- [y](z)\n")], "a\n\n# T\n\n- x\n- [y](z)\n"),
            ("text", "a\n", [("caret", "a", 1), ("paste", "1 * 2 *3*")], "a1 * 2 \\*3\\*\n"),
            ("an address on text", "ab c\n", [("caret", "ab", 0, "ab"), ("paste", "https://x.y")], "[ab](https://x.y) c\n"),
            ("into code", "```\na\n```\n", [("caret", "a", 1), ("paste", "\n# x\n\n- y", "<b>x</b>")], "```\na\n# x\n\n- y\n```\n"),
            ("nothing that runs", "a\n", [("caret", "a", 1), ("paste", "x", '<b>x</b><img src=x onerror="window.__pwned=1"><a href="javascript:window.__pwned=1">l</a>')], "a**x**l\n"),
        )

    def test_cut_and_paste_here(self):
        self.write("- a [[P]] `b` c\n- d\n\nend\n")
        self.caret("a ", 0, " c")
        self.keys("ControlOrMeta+x")
        self.caret("end", 3)
        self.keys("ControlOrMeta+v")
        self.same("- \n- d\n\nenda [[P]] `b` c\n")
        self.page.evaluate("document.querySelector('#visual').addEventListener('paste', e => { const g = e.clipboardData.getData.bind(e.clipboardData); e.clipboardData.getData = t => t === 'text/markdown' ? '' : g(t); }, true)")
        self.keys("ControlOrMeta+v")                                          # a browser that keeps no Markdown
        self.same("- \n- d\n\nenda [[P]] `b` ca [[P]] `b` c\n")

    # ---------- the caret, and phones ----------
    def test_the_caret_goes_along_between_the_views(self):
        md = "# T\n\n- one\n  - two\n\n> [!NOTE]\n> text\n>\n> ```js\n> let x;\n> ```\n\n1. - [ ] end x\n"
        self.write(md)
        for word in ("one", "two", "text", "let", "end"):
            with self.subTest(word):
                self.caret(word, 1 if word != "let" else 2)
                off = 1 if word != "let" else 2
                self.view("edit")
                self.assertEqual(self.page.evaluate("document.querySelector('#editor').selectionStart"), md.index(word) + off)
                self.view("visual")
                self.type("Z")
                self.same(md.replace(word, word[:off] + "Z" + word[off:]))
                self.keys(UNDO)
                self.same(md)

    @unittest.skipIf(BROWSER != "chromium", "needs Chromium's input method controls")
    def test_input_methods_in_blocks(self):
        self.write("- a\n\n> q\n\n```\nc\n```\n")
        ime = self.context.new_cdp_session(self.page)

        def word(s):
            for k in range(1, len(s) + 1):
                ime.send("Input.imeSetComposition", {"text": s[:k], "selectionStart": k, "selectionEnd": k})
            ime.send("Input.insertText", {"text": s})
            self.page.wait_for_timeout(30)
        self.caret("a", 1)
        self.keys("Enter")
        word("日本")
        self.caret("q", 1)
        word("ab")
        self.caret("c", 1)
        self.keys("Enter")
        word("de")
        self.same("- a\n- 日本\n\n> qab\n\n```\nc\nde\n```\n")
        self.caret("qab", 3)
        word(" **b**")                                            # a keyboard that composes everything
        self.same("- a\n- 日本\n\n> qab **b**\n\n```\nc\nde\n```\n")

    @unittest.skipIf(BROWSER == "firefox", "Firefox can't stand in for a phone")
    def test_blocks_on_a_phone(self):
        self.context.close()
        self.start(viewport={"width": 360, "height": 740}, is_mobile=True, has_touch=True)
        self.write("- a\n\n> [!NOTE]\n> n\n\n```js\nlet a_very_long_name = another_very_long_name + yet_another_name;\n```\n\nend\n")
        self.assertLessEqual(self.page.evaluate("document.querySelector('#visualPane').scrollWidth"), 360)
        self.caret("end", 3)
        self.keys("Enter")
        self.type("/")
        box = self.page.locator("#visualAsk").bounding_box()
        self.assertGreaterEqual(box["x"], 0)
        self.assertLessEqual(box["x"] + box["width"], 360)
        self.page.locator("#visualAsk [role=option]", has_text="Task list").tap()
        self.type("t")
        self.assertTrue(self.md().endswith("end\n\n- [ ] t\n"), self.md())
        self.page.locator('#toolbar [data-cmd="heading"]').tap()    # the list of headings fits too
        box = self.page.locator(".menu").bounding_box()
        self.assertGreaterEqual(box["x"], 0)
        self.assertLessEqual(box["x"] + box["width"], 360)
        self.page.locator('.menu [data-name="h4"]').tap()
        self.type("u")
        self.assertIn("#### tu\n", self.md())


if __name__ == "__main__":
    unittest.main()
