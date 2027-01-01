"""The Visual view (app/web/editor/visual.js): the rendered page typed in, with the Markdown following.

Real keys in the real app (the standalone build, which needs no server), with Playwright (a test-only
dependency; skipped when missing). DE_BROWSER runs them in another browser: firefox or webkit.

    .venv-test/bin/python -m unittest app.tests.test_visual_view
    DE_BROWSER=firefox .venv-test/bin/python -m unittest app.tests.test_visual_view
"""

import functools
import http.server
import os
import tempfile
import threading
import unittest
from pathlib import Path

from app.tools import build_standalone as bs

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover
    expect = sync_playwright = None

BROWSER = os.environ.get("DE_BROWSER", "chromium")
SEED, STEPS = int(os.environ.get("DE_SEED", 7)), int(os.environ.get("DE_STEPS", 150))     # of the random edits
HOSTILE = '"><img src=x onerror="window.__pwned=1">'

# caret(text, at, to): the caret in the Visual view after `at` characters of the first text that holds
# `text`, or a selection from there to the end of `to`.
LIB = """() => {
  window.caret = (text, at = 0, to = null) => {
    const find = s => { const w = document.createTreeWalker(document.querySelector('#visual'), 4); while (w.nextNode()) { const i = w.currentNode.data.indexOf(s); if (i >= 0 && w.currentNode.parentElement.isContentEditable) return [w.currentNode, i]; } throw new Error('no text ' + s); };
    const [n, i] = find(text), [m, j] = to === null ? [n, i + at] : find(to);
    document.querySelector('#visual').focus();
    getSelection().setBaseAndExtent(n, i + at, m, to === null ? j : j + to.length);
  };
  // (Firefox empties the data of a ClipboardEvent that a script makes, so it is put on a plain one)
  window.clip = (type, d) => { const e = new Event(type, { bubbles: true, cancelable: true }); Object.defineProperty(e, 'clipboardData', { value: d }); document.querySelector('#visual').dispatchEvent(e); };
  window.where = () => { const s = getSelection(), r = document.createRange(); let b = s.focusNode; if (!b || b.id === 'visual') return '|'; while (b.parentNode.id !== 'visual') b = b.parentNode; r.setStart(b, 0); r.setEnd(s.focusNode, s.focusOffset); return r.toString().replace(/\\ufeff/g, '') + '|' + b.textContent.replace(/\\ufeff/g, '').slice(r.toString().replace(/\\ufeff/g, '').length); };
}"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


class VisualPage:
    """The app in a browser with the Visual view on, and what its tests do there."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name) / "app"
        bs.build(cls.out)
        (cls.out / "sw.js").unlink()                             # (each test a fresh page, nothing kept)
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(cls.out)))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.pw = sync_playwright().start()
        cls.browser = getattr(cls.pw, BROWSER).launch(executable_path=os.environ.get("DE_CHROMIUM") or None)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        self.start()

    def start(self, **kw):
        self.context = self.browser.new_context(**{"viewport": {"width": 1200, "height": 800}, **kw})
        self.page = self.context.new_page()
        self.problems = []
        self.page.on("pageerror", lambda e: self.problems.append(e.stack or str(e)))
        self.page.goto(f"http://127.0.0.1:{self.server.server_port}/")
        self.page.wait_for_selector("html[data-ready]", state="attached")
        self.page.evaluate(LIB)

    def tearDown(self):
        self.assertIsNone(self.page.evaluate("window.__pwned ?? null"))
        self.assertEqual(self.problems, [])
        self.context.close()

    def view(self, name):
        self.page.locator(f'.seg button[data-view="{name}"]').click()
        self.page.evaluate("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")      # (the caret goes along a frame later)

    def write(self, md):
        """A page with this Markdown, shown in the Visual view."""
        self.view("edit")
        self.page.locator("#editor").fill(md)
        self.view("visual")
        self.page.wait_for_selector('#app[data-view="visual"]' if self.page.locator("#app").count() else '[data-view="visual"]')
        self.page.wait_for_timeout(60)

    def md(self):
        return self.page.evaluate("document.querySelector('#editor').value")

    def same(self, want):
        """The Markdown is this (soon: dialogs close and compositions end a moment later)."""
        for _ in range(40):
            if self.md() == want:
                return
            self.page.wait_for_timeout(25)
        self.assertEqual(self.md(), want)

    def caret(self, *a):
        self.page.evaluate("a => caret(...a)", list(a))
        self.page.wait_for_timeout(20)

    def where(self):
        return self.page.evaluate("where()")

    def at(self, want):
        for _ in range(40):
            if self.where() == want:
                return
            self.page.wait_for_timeout(25)
        self.assertEqual(self.where(), want)

    def keys(self, *keys):
        for k in keys:
            self.page.keyboard.press(k)

    def type(self, text):
        self.page.keyboard.type(text)

    def shown(self):
        return self.page.evaluate("[...document.querySelectorAll('#visual > *')].map(e => e.tagName + ':' + e.textContent.replace(/\\ufeff/g, '').replace(/\\u00a0/g, ' ').trim())")

    def paste(self, text, html="", rtf=""):
        self.page.evaluate("""([t, h, r]) => { const d = new DataTransfer(); d.setData('text/plain', t); if (h) d.setData('text/html', h); if (r) d.setData('text/rtf', r);
          clip('paste', d); }""", [text, html, rtf])


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class VisualViewTest(VisualPage, unittest.TestCase):
    # ---------- typing ----------
    def test_typing_changes_only_what_is_typed(self):
        md = "Title\n=====\n\nSome _wrapped_ text\nover two  lines with __bold__.\n\n* one\n* two\n\n| a | b |\n|---|:-:|\n| 1 | 2 |\n"
        self.write(md)
        self.caret("wrapped", 4)
        self.type("XY")
        self.same(md.replace("wrapped", "wrapXYped"))
        self.caret("lines with ", 5)
        self.type(" more")
        self.same(md.replace("wrapped", "wrapXYped").replace("lines with ", "lines more with "))
        self.caret("Title", 5)
        self.type("s 2")
        self.assertTrue(self.md().startswith("Titles 2\n=====\n\nSome"), self.md())

    def test_a_document_from_nothing(self):
        self.write("")
        self.page.locator("#visual").click()
        self.type("Hello world")
        self.keys("Enter")
        self.type("Second  one")
        self.keys("Shift+Enter")
        self.type("next line")
        self.keys("Enter", "Enter")
        self.type("Third")
        self.assertEqual(self.md().rstrip("\n"), "Hello world\n\nSecond  one\\\nnext line\n\nThird")
        self.assertEqual([s for s in self.shown() if not s.endswith(":")], ["P:Hello world", "P:Second  onenext line", "P:Third"])

    def test_text_that_looks_like_markdown_stays_text(self):
        self.write("x\n")
        self.caret("x", 1)
        self.keys("Backspace")
        self.type("2 * 3 * 4 and [a](b)")
        self.keys("Backspace")                                    # (it had become a link)
        self.type(" `c`")
        self.keys("Backspace")
        self.type(" <d>")
        self.view("preview")
        self.assertEqual(self.page.locator("#preview > p").inner_html(), "2 * 3 * 4 and [a](b) `c` &lt;d&gt;")

    def test_a_caret_beside_the_blocks(self):
        for at, want in ((0, "XOne\n\nTwo\n"), (1, "One\n\nXTwo\n"), (2, "One\n\nTwoX\n")):
            with self.subTest(at):
                self.write("One\n\nTwo\n")
                self.page.evaluate("k => { const v = document.querySelector('#visual'); v.focus(); getSelection().collapse(v, k); }", at)
                self.type("X")
                self.same(want)

    def test_enter_splits_and_backspace_joins(self):
        self.write("## A **bold head** here\n\nOne two\n\nLast\n")
        self.caret("two", 0)
        self.keys("Enter")
        self.same("## A **bold head** here\n\nOne\n\ntwo\n\nLast\n")
        self.at("|two")
        self.keys("Backspace")
        self.assertEqual(self.md().replace("One  two", "One two"), "## A **bold head** here\n\nOne two\n\nLast\n")
        self.caret(" here", 5)
        self.keys("Enter")
        self.type("new")                                          # after a heading comes a paragraph
        self.assertEqual(self.md().split("\n")[:3], ["## A **bold head** here", "", "new"])
        self.caret("bold head", 4)
        self.keys("Enter")
        self.assertEqual(self.md().split("\n")[:3], ["## A **bold**", "", "## **head** here"])
        self.caret("Last", 0)
        self.keys("Backspace")
        self.assertIn("twoLast\n", self.md())
        self.caret("new", 3)
        self.keys("Delete")
        self.assertIn("newOne", self.md())

    def test_a_selection_over_blocks_is_replaced(self):
        self.write("First one\n\n- a\n- b\n\nSecond two\n\nThird\n")
        self.caret("one", 0, "Second")
        self.type("X")
        self.same("First X two\n\nThird\n")
        self.keys("ControlOrMeta+a")
        self.keys("Backspace")
        self.assertEqual(self.md().strip(), "")
        self.type("Again")
        self.assertEqual(self.md().strip(), "Again")

    def test_blocks_that_cannot_be_typed_in(self):
        md = "Before\n\nTerm\n: What it is\n\nBetween\n\n- c\n\n```mermaid\npie\n```\n"
        self.write(md)
        self.page.locator("#visual dd").click()                   # (its source opens)
        self.keys("Escape")
        self.type("zz")                                           # selected whole: typing goes in a new paragraph
        self.same(md.replace("What it is\n", "What it is\n\nzz\n"))
        self.keys("ControlOrMeta+z", "ControlOrMeta+z")
        self.same(md)
        self.caret("Between", 0)
        self.keys("Backspace")                                    # first selects the block, then deletes it
        self.same(md)
        expect(self.page.locator("#visual > .v-picked")).to_have_count(1)
        self.keys("Backspace")
        self.same("Before\n\nBetween\n\n- c\n\n```mermaid\npie\n```\n")
        self.assertEqual(self.shown()[-1], "P:")                  # somewhere to go on after the diagram
        self.page.locator("#visual > p").last.click()
        self.type("After")
        self.assertTrue(self.md().endswith("```\n\nAfter\n"), self.md())

    def test_what_stood_between_two_lists_goes(self):
        self.write("- a\n\nBetween\n\n- b\n")
        self.caret("Between", 0, "Between")
        self.keys("Backspace")
        self.assertRegex(self.md(), r"^- a\n+- b\n$")
        self.keys("ControlOrMeta+z")
        self.same("- a\n\nBetween\n\n- b\n")

    # ---------- formatting ----------
    def test_marks(self):
        self.write("one two three\n")
        self.caret("two", 0, "two")
        self.keys("ControlOrMeta+b")
        self.same("one **two** three\n")
        expect(self.page.locator('#toolbar [data-cmd="bold"]')).to_have_attribute("aria-pressed", "true")
        self.keys("ControlOrMeta+i")
        self.same("one ***two*** three\n")
        self.keys("ControlOrMeta+b")
        self.same("one *two* three\n")
        self.caret("one", 0, "three")
        self.keys("ControlOrMeta+b")
        self.same("**one *two* three**\n")
        self.keys("ControlOrMeta+b")
        self.same("one *two* three\n")
        self.caret("three", 0, "three")
        self.keys("ControlOrMeta+e")
        self.keys("ControlOrMeta+Shift+x")
        self.same("one *two* ~~`three`~~\n")
        self.caret("one", 0, "one")
        self.keys("ControlOrMeta+Shift+h")
        self.same("==one== *two* ~~`three`~~\n")

    def test_marks_over_paragraphs(self):
        self.write("aa bb\n\n- x\n\ncc dd\n")
        self.caret("bb", 0, "cc")
        self.keys("ControlOrMeta+b")
        self.same("aa **bb**\n\n- **x**\n\n**cc** dd\n")
        self.keys("ControlOrMeta+z")
        self.same("aa bb\n\n- x\n\ncc dd\n")

    def test_bold_turned_on_and_off_while_typing(self):
        self.write("x\n")
        self.caret("x", 1)
        self.type(" a ")
        self.keys("ControlOrMeta+b")
        self.type("bold")
        self.keys("ControlOrMeta+b")
        self.type(" end")
        self.same("x a **bold** end\n")
        self.keys("Enter", "ControlOrMeta+i")
        self.type("it")
        self.same("x a **bold** end\n\n*it*\n")
        self.assertNotIn("\ufeff", self.md())

    def test_headings(self):
        self.write("One\n\nTwo\n")
        self.caret("One", 1)
        button, menu = self.page.locator('#toolbar [data-cmd="heading"]'), self.page.locator(".menu")
        button.click()
        self.assertEqual(menu.locator(".menu-item span").all_inner_texts(), ["Text", *(f"Heading {n}" for n in range(1, 7))])
        menu.locator('[data-name="h1"]').click()
        self.same("# One\n\nTwo\n")
        self.at("O|ne")
        self.keys("ControlOrMeta+Alt+2")
        self.same("## One\n\nTwo\n")
        self.keys("ControlOrMeta+Alt+0")
        self.same("One\n\nTwo\n")
        self.page.locator('#toolbar [data-cmd="hr"]').click()
        self.type("n")
        self.same("One\n\n---\n\nnTwo\n")

    def test_the_list_of_headings(self):
        self.write("One\n\n- Two\n\nThree\n")
        button, menu = self.page.locator('#toolbar [data-cmd="heading"]'), self.page.locator(".menu")
        ticked = menu.locator('[aria-checked="true"]')
        def pick(name, was):
            button.click()
            expect(ticked).to_have_attribute("data-name", was)
            menu.locator(f'[data-name="{name}"]').click()
            expect(menu).to_have_count(0)
        self.caret("One", 1)
        for n in (6, 5, 4, 3, 2, 1):
            pick(f"h{n}", f"h{n + 1}" if n < 6 else "h0")
            self.same("#" * n + " One\n\n- Two\n\nThree\n")
            self.at("O|ne")
        pick("h1", "h1")                      # the same again stays
        self.same("# One\n\n- Two\n\nThree\n")
        self.type("x")                                            # and one goes on typing there
        self.same("# Oxne\n\n- Two\n\nThree\n")
        pick("h0", "h1")
        self.same("Oxne\n\n- Two\n\nThree\n")
        self.keys("ControlOrMeta+z")
        self.same("# Oxne\n\n- Two\n\nThree\n")
        self.caret("Oxne", 0, "Three")          # several, of which the first is one already
        pick("h1", "h1")
        self.assertIn("# Three\n", self.md())
        self.assertTrue(self.md().startswith("# Oxne\n"), self.md())
        self.write("a\n")                                         # by key
        self.caret("a", 1)
        button.focus()
        self.keys("Enter", "ArrowDown", "ArrowDown", "Enter")
        self.type("b")
        self.same("## ab\n")
        button.click()                                            # closed again: nothing changed
        button.click()
        expect(menu).to_have_count(0)
        self.same("## ab\n")

    def test_the_list_of_headings_in_the_markdown_view(self):
        self.write("One\n\nTwo\n\nThree\n")
        self.view("edit")
        button, menu, area = self.page.locator('#toolbar [data-cmd="heading"]'), self.page.locator(".menu"), self.page.locator("#editor")
        put = "([a, z]) => { const e = document.querySelector('#editor'); e.focus(); e.setSelectionRange(a, z); }"
        def pick(n, was, a=None, z=None):
            if a is not None:
                self.page.evaluate(put, [a, a if z is None else z])
            button.click()
            expect(menu.locator('[aria-checked="true"]')).to_have_attribute("data-name", f"h{was}")
            menu.locator(f'[data-name="h{n}"]').click()
            expect(menu).to_have_count(0)
            expect(area).to_be_focused()
        pick(4, 0, 1)
        self.assertEqual(area.input_value(), "#### One\n\nTwo\n\nThree\n")
        pick(4, 4)                                                # the same again stays
        self.type("x")                                            # and one goes on typing there
        self.assertEqual(area.input_value(), "#### Oxne\n\nTwo\n\nThree\n")
        pick(2, 4, 6, 13)                                         # several
        self.assertEqual(area.input_value(), "## Oxne\n\n## Two\n\nThree\n")
        self.keys("ControlOrMeta+z")
        self.assertEqual(area.input_value(), "#### Oxne\n\nTwo\n\nThree\n")
        pick(0, 4, 6)
        self.assertEqual(area.input_value(), "Oxne\n\nTwo\n\nThree\n")
        pick(6, 0, 5)                                             # an empty line
        self.type("new")
        self.assertEqual(area.input_value(), "Oxne\n###### new\nTwo\n\nThree\n")



    def test_links(self):
        self.write("See the guide now. A [[Page]] too.\n")
        self.caret("guide", 0, "guide")
        self.keys("ControlOrMeta+k")
        expect(self.page.locator("#linkText")).to_have_value("guide")
        self.page.locator("#linkHref").fill("example.com/a b")
        self.keys("Enter")
        self.same("See the [guide](<https://example.com/a b>) now. A [[Page]] too.\n")
        self.type("!")                                            # what follows doesn't belong to it
        self.same("See the [guide](<https://example.com/a b>)! now. A [[Page]] too.\n")
        self.caret("guide", 2)
        expect(self.page.locator("#visualLink")).to_be_visible()
        self.page.locator('#visualLink [data-link="edit"]').click()
        self.page.locator("#linkHref").fill("javascript:window.__pwned=1")
        self.page.locator("#linkText").fill("bad")
        self.keys("Enter")
        self.same("See the [bad](javascript:window.__pwned=1)! now. A [[Page]] too.\n")
        self.assertEqual(self.page.locator("#visual a").first.get_attribute("href"), "#")
        self.caret("bad", 1)
        self.page.locator('#visualLink [data-link="remove"]').click()
        self.same("See the bad! now. A [[Page]] too.\n")
        self.caret("Page", 2)
        self.page.locator('#visualLink [data-link="edit"]').click()
        expect(self.page.locator("#linkHref")).to_have_value("[[Page]]")
        self.keys("Escape")
        self.same("See the bad! now. A [[Page]] too.\n")

    # ---------- undo and the other views ----------
    def test_undo_and_redo(self):
        self.write("One\n\nTwo\n")
        self.caret("One", 3)
        self.type(" more")
        self.keys("Enter")
        self.type("new")
        self.caret("Two", 0, "Two")
        self.keys("ControlOrMeta+b")
        full = "One more\n\nnew\n\n**Two**\n"
        self.same(full)
        self.keys("ControlOrMeta+z")
        self.same("One more\n\nnew\n\nTwo\n")
        self.keys("ControlOrMeta+z")
        self.same("One more\n\nTwo\n")
        self.keys("ControlOrMeta+z")
        self.same("One\n\nTwo\n")
        self.at("One|")
        for _ in range(3):
            self.keys("ControlOrMeta+Shift+z")
        self.same(full)

    def test_the_markdown_view_undoes_it_in_one_step(self):
        self.write("One\n\nTwo\n")
        self.caret("One", 3)
        self.type("!")
        self.caret("Two", 1)
        self.type("?")
        self.view("edit")
        self.same("One!\n\nT?wo\n")
        self.assertEqual(self.page.evaluate("document.querySelector('#editor').selectionStart"), 8)
        self.page.locator("#editor").focus()
        self.keys("ControlOrMeta+z")
        self.same("One\n\nTwo\n")

    def test_the_caret_and_the_choice_of_view_are_kept(self):
        self.write("# Head\n\nSome **bold** text\n")
        self.view("edit")
        self.page.evaluate("document.querySelector('#editor').focus(); document.querySelector('#editor').setSelectionRange(17, 17)")   # bo|ld
        self.view("visual")
        self.page.wait_for_timeout(60)
        self.at("Some bo|ld text")
        self.type("X")
        expect(self.page.locator("#saveState")).to_have_text("Saved")
        self.page.reload()
        self.page.wait_for_selector("html[data-ready]", state="attached")
        expect(self.page.locator('.seg button[data-view="visual"]')).to_have_attribute("aria-pressed", "true")
        expect(self.page.locator("#visual strong")).to_have_text("boXld")

    def test_a_task_is_ticked(self):
        self.write("Intro\n\n1. x\n   - [ ] do\n   - [x] done\n")
        self.caret("Intro", 5)
        self.keys("Enter")
        self.type("more")
        self.page.locator("#visual input[type=checkbox]").first.click()
        self.same("Intro\n\nmore\n\n1. x\n   - [x] do\n   - [x] done\n")
        self.keys("ControlOrMeta+z")
        self.assertIn("- [ ] do", self.md())

    def test_other_parts_follow(self):
        self.write("[TOC]\n\n## First\n\nA note[^a] and[^b].\n\n[^a]: Note a\n[^b]: Note b\n")
        self.caret("First", 5)
        self.type(" part")
        expect(self.page.locator("#visual .toc")).to_contain_text("First part")
        self.assertEqual(self.page.locator("#visual .v-notes li").count(), 2)

    # ---------- the app around it ----------
    def test_it_is_offered_and_not_forced(self):
        expect(self.page.locator(".topbar .seg [data-view]")).to_have_text(["Visual", "Markdown", "Split", "Preview"])
        expect(self.page.locator("#changesBtn")).to_be_hidden()               # (nothing to compare with here)
        expect(self.page.locator("#editor")).to_be_visible()                  # (who never chose it starts as before)
        expect(self.page.locator("#visual")).to_be_hidden()

    def test_other_documents(self):
        self.write("# First page\n\nabc\n")
        self.caret("abc", 3)
        self.type("d")
        self.page.locator("#newBtn").click()                      # a new one opens in the same view, ready to type in
        self.page.wait_for_timeout(80)
        self.type("Second")
        self.same("Second")
        self.keys("ControlOrMeta+z", "ControlOrMeta+z", "ControlOrMeta+z")
        self.same("")
        self.type("Again")
        self.page.locator(".doc-list .doc-title", has_text="First page").click()
        expect(self.page.locator("#visual p")).to_have_text("abcd")
        self.keys("ControlOrMeta+z")
        self.same("# First page\n\nabcd\n")                      # (another document's changes aren't undone here)
        self.page.locator(".doc-list .doc-title", has_text="Again").click()
        expect(self.page.locator("#visual p").first).to_have_text("Again")

    def test_a_picture_is_added(self):
        self.write("One\n\nTwo\n")
        self.caret("One", 3)
        self.keys("Enter")
        png = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000000020001e221bc330000000049454e44ae426082")
        self.page.locator("#imgInput").set_input_files({"name": "dot.png", "mimeType": "image/png", "buffer": png})
        expect(self.page.locator("#visual img")).to_have_count(1)
        self.assertRegex(self.md(), r"^One\n\n!\[dot\]\(\S+\)\n\nTwo\n$")
        self.keys("ControlOrMeta+z")
        self.same("One\n\nTwo\n")

    def test_commands_from_elsewhere(self):
        md = "One\n\n|a|b|\n|-|-|\n|1|2|\n"
        self.write(md)
        self.caret("One", 3)
        self.type("s")
        self.page.locator("#docName").click()
        self.page.evaluate("document.activeElement.blur()")
        self.keys("Shift+Alt+f")                                  # Format document
        formatted = "Ones\n\n| a   | b   |\n| --- | --- |\n| 1   | 2   |\n"
        self.same(formatted)
        self.caret("Ones", 4)
        self.type("!")
        self.same(formatted.replace("Ones", "Ones!"))
        for _ in range(3):
            self.keys("ControlOrMeta+z")
        self.same(md)

    def test_focus_mode_and_preview_and_back(self):
        self.write("One two\n")
        self.caret("One", 3)
        self.keys("ControlOrMeta+Shift+f")
        self.type("x")
        self.same("Onex two\n")
        self.keys("Escape")
        expect(self.page.locator("#app.focus")).to_have_count(0)              # (Firefox leaves full screen a little later)
        self.keys("ControlOrMeta+Alt+p")
        expect(self.page.locator("#preview p")).to_be_visible()
        expect(self.page.locator("#preview p")).to_have_text("Onex two")
        self.keys("ControlOrMeta+Alt+p")
        expect(self.page.locator("#visual")).to_be_visible()

    # ---------- pasting, hostile text ----------
    @unittest.skipIf(BROWSER != "chromium", "only Chromium lets a script make a paste")
    def test_pasting(self):
        self.write("ab\n")
        self.caret("ab", 1)
        self.paste("one\ntwo\n\nthree *x* " + HOSTILE)
        self.assertEqual(self.shown()[0], "P:aonetwo")
        self.view("preview")
        self.assertEqual(self.page.locator("#preview > p").count(), 2)
        self.assertIn("three *x* " + HOSTILE + "b", self.page.locator("#preview > p").nth(1).inner_text())

    def test_hostile_pages(self):
        self.write(f"# {HOSTILE}\n\n{HOSTILE} text\n\n- {HOSTILE}\n\n[l](javascript:window.__pwned=1) end\n")
        self.caret(" text", 5)
        self.type(HOSTILE)
        self.caret(" end", 4)
        self.type(".")
        self.assertIn("](javascript:window.__pwned=1) end.", self.md())
        self.assertEqual(self.page.locator("#visual img").count(), 0)

    # ---------- phones ----------
    @unittest.skipIf(BROWSER != "chromium", "needs Chromium's input method controls")
    def test_input_methods(self):
        """Words composed as phones' keyboards and input methods do it."""
        self.write("ab\n\n- x\n\ncd\n")
        ime = self.context.new_cdp_session(self.page)
        compose = lambda s: ime.send("Input.imeSetComposition", {"text": s, "selectionStart": len(s), "selectionEnd": len(s)})
        self.caret("ab", 2)
        for s in ("に", "にほ", "日本"):
            compose(s)
        self.same("ab日本\n\n- x\n\ncd\n")       # already in the text: nothing is lost if the app goes away
        ime.send("Input.insertText", {"text": "日本"})
        self.page.wait_for_timeout(30)
        self.same("ab日本\n\n- x\n\ncd\n")
        self.keys("ControlOrMeta+z")
        self.same("ab\n\n- x\n\ncd\n")
        self.caret("ab", 2)
        self.keys("Enter", "ControlOrMeta+b")
        compose("wo")
        compose("word")
        ime.send("Input.insertText", {"text": "word"})
        self.page.wait_for_timeout(30)
        self.same("ab\n\n**word**\n\n- x\n\ncd\n")
        self.caret("word", 0, "cd")                               # composed over several blocks
        compose("n")
        ime.send("Input.insertText", {"text": "new"})
        self.page.wait_for_timeout(30)
        self.assertRegex(self.md(), r"^ab\n\n(\*\*new\*\*|new)\n$")

    @unittest.skipIf(BROWSER == "firefox", "Firefox can't stand in for a phone")
    def test_on_a_phone(self):
        self.tearDown()
        self.start(viewport={"width": 390, "height": 780}, is_mobile=True, has_touch=True)
        self.write("Hello there\n")
        for v in ("visual", "edit", "preview"):
            box = self.page.locator(f'.seg button[data-view="{v}"]').bounding_box()
            self.assertGreaterEqual(box["x"], 0)
            self.assertLessEqual(box["x"] + box["width"], 390)
        self.page.locator("#visual p").tap()
        self.keys("End")
        self.type(" you")
        self.same("Hello there you\n")
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 390)

    # ---------- anything at all ----------
    def test_random_editing_never_leaves_page_and_source_apart(self):
        """Many random edits: after each, the page shows what its Markdown shows, and undoing all of them gives the page back."""
        md = "# Head *one*\n\nPara `code` and **bold** text\nwrapped.\n\n- a\n- b\n\n> quote\n\nMore [link](x.md) here.\n\n```\ncode\n```\n\nLast\\\nline\n"
        md += "\n- [ ] do\n- [x] done\n  - in *side*\n\n    more\n\n> [!TIP]- T `c`\n> body\n>\n> 1. q\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\nA __b *c* d__ e ~~f~~ ==g== #tag <https://a.b> [r][ref] n[^1]\n\n[ref]: r.md 'T'\n\n[^1]: note\n\n1. one\n2. two\n\nSetext\n---\n\n*x* **y** `z`\n"
        self.write(md)
        check = """async () => {
          const W = await import('/editor/mdwrite.js'), { MD } = await import('/editor/md.js');
          const c = document.querySelector('#visual').cloneNode(true);
          for (const x of c.querySelectorAll('.v-notes')) x.remove();
          const w = document.createTreeWalker(c, 4); while (w.nextNode()) w.currentNode.data = w.currentNode.data.replace(/\\u00a0/g, ' ');
          const page = W.shape([...c.children].filter(e => e.textContent.replace(/\\ufeff/g, '').trim() || !/^(P|H\\d)$/.test(e.tagName)));
          const src = document.querySelector('#editor').value;
          const text = W.shape(W.elements(MD.parse(src, { edit: true, wiki: () => null }).blocks.map(b => b.html).join('')));
          return page === text ? '' : page + '\\n' + text + '\\n' + JSON.stringify(src);
        }"""
        rnd = self.page.evaluate_handle(f"() => {{ let s = {SEED}; " + "return n => { s = (s * 1103515245 + 12345) % 2147483648; return Math.floor(s / 65536) % n; }; }")
        place = """(rnd) => { const r = document.querySelector('#visual'), spot = () => { const w = document.createTreeWalker(r, 4), a = []; while (w.nextNode()) if (w.currentNode.parentElement.isContentEditable) a.push(w.currentNode); const n = a[rnd(a.length)]; return n ? [n, rnd(n.length + 1)] : [r, 0]; };
          r.focus(); const a = spot(), b = rnd(4) ? a : rnd(5) ? [a[0], rnd((a[0].length || 0) + 1)] : spot(); getSelection().setBaseAndExtent(...a, ...b); return rnd(39); }"""

        def press(cmd):                                           # (some are off while the caret is in a table)
            b = self.page.locator(f'#toolbar [data-cmd="{cmd}"]')
            return b.click() if b.is_enabled() else None
        acts = [lambda: self.type("x y"), lambda: self.type("*_"), lambda: self.keys("Enter"), lambda: self.keys("Backspace"), lambda: self.keys("Delete"),
                lambda: self.keys("ControlOrMeta+b"), lambda: self.keys("ControlOrMeta+i"), lambda: self.keys("Shift+Enter"), lambda: self.keys("ControlOrMeta+e"),
                lambda: self.keys("ControlOrMeta+Alt+2"), lambda: self.keys("Backspace", "Backspace"), lambda: self.keys("Enter", "a"),
                lambda: self.page.locator('#toolbar [data-cmd="hr"]').click(), lambda: self.keys("ControlOrMeta+z"), lambda: self.keys("ControlOrMeta+Shift+x"),
                lambda: self.keys("Tab"), lambda: self.keys("Shift+Tab"), lambda: press("ul"), lambda: self.keys("ControlOrMeta+Shift+Digit7"),
                lambda: self.keys("ControlOrMeta+Shift+Digit9"), lambda: self.keys("ControlOrMeta+Shift+Period"), lambda: self.keys("ControlOrMeta+Alt+c"),
                lambda: self.keys("Enter", "Enter"), lambda: self.type("- z"), lambda: self.type("**k** `j` "), lambda: self.keys("ControlOrMeta+x"),
                lambda: self.keys("ControlOrMeta+v"), lambda: (self.keys("Enter"), self.type("> [!NOTE] n")),
                lambda: self.table(), lambda: self.table(), lambda: self.table(), lambda: self.keys("Shift+ArrowDown", "z"), lambda: self.keys("ArrowDown", "ArrowDown", "x"), lambda: self.keys("End", "ArrowRight", "Delete"), lambda: self.keys("ArrowUp", "Enter", "y"), lambda: self.keys("Shift+ArrowRight", "Shift+ArrowRight", "Delete"),
                lambda: self.part(), lambda: self.part(), lambda: self.part(), lambda: self.keys("Backspace", "Backspace", "x"),
                lambda: self.replace(), lambda: self.replace()]
        words = iter([("e", "e_", "All"), ("o", "*o", "One"), ("t", "", "One"), ("a", "a b", "All"), ("x y", "y", "All"), ("*", "", "One"), ("e_", "e", "All"), ("a b", "a", "All"), ("n", "[n", "One"), ("'", "`", "All")] * STEPS)
        more = iter(["part", "footnote", "part", "note", "drop", "diagram", "details", "fold", "part", "note", "turn", "below", "fold", "turn"] * STEPS)
        kinds = iter(["h2", "quote", "p", "ul", "p", "task", "quote", "ol", "h3", "p"] * STEPS)
        done = iter(["rowBelow", "colRight", "alignCenter", "colAfter", "rowUp", "rowDelete", "colDelete", "rowAbove", "rowDown", "colBefore", "colLeft", "sortUp", "alignRight", "sortDown"] * STEPS)

        def table():
            """What the bar of the table the caret is in offers, one after another; elsewhere a new table."""
            if not self.page.locator("#visualTable").is_visible():
                return press("table") if self.md().count("---|") + self.md().count("--- |") < 9 else None
            name = next(done)
            self.page.locator(f'#visualTable [data-table="{"row" if name.startswith("row") else "col"}"]').click()
            item = self.page.locator(f'.menu [data-name="{name}"]')
            return item.click() if item.count() else self.keys("Escape")
        self.table = table

        def part():
            """The source of what isn't typed in: a diagram, a footnote; the page's details."""
            what, box = next(more), self.page.locator(".v-part")
            if what == "turn":
                self.keys("Shift+Home")
                self.page.wait_for_timeout(220)                    # (the bar over the selection waits for its end)
                if self.page.locator('#visualText [data-pick="type"]').is_visible():
                    self.page.locator('#visualText [data-pick="type"]').click()
                    self.page.locator(f'.menu [data-name="{next(kinds)}"]').click()
                return None
            if what == "fold":
                return self.keys("ControlOrMeta+Shift+BracketLeft")
            if what == "diagram" and self.md().count("mermaid") < 4 and self.page.locator('#toolbar [data-cmd="diagram"]').is_enabled():
                self.page.locator('#toolbar [data-cmd="diagram"]').click()
                self.page.locator(".menu .menu-item").last.press("ArrowUp")
                self.page.locator(".menu .menu-item", has_text="Pie").click()
            elif what == "footnote" and self.md().count("[^") < 9:
                self.type(" /footn")
                self.keys(*(["Enter"] if self.page.locator("#visualAsk").is_visible() else []))
            elif what == "details":
                self.page.evaluate("document.querySelector('#visualDetails').hidden || document.querySelector('.v-details-head').click()")
            else:
                sel = {"note": "#visual > :not(.v-notes) .fnref", "below": "#visual .v-notes li"}.get(what, "#visual .mmd, #visual dl")
                self.page.evaluate("s => { const a = [...document.querySelectorAll(s)]; if (a.length) a[Math.floor(a.length / 2)].click(); }", sel)
            if box.is_visible():
                field = box.locator("textarea:visible, input:visible")
                field.press("ControlOrMeta+End")
                self.page.keyboard.type({"note": " w *k*", "below": "\n\nq"}.get(what, "\n  \"n\" : 3"))
                if what == "drop":
                    box.locator('[data-part="delete"]').click()
                elif self.page.evaluate(check):
                    self.fail(self.page.evaluate(check))
                self.keys("Escape")
        self.part = part

        def replace():
            q, put, which = next(words)
            self.keys("ControlOrMeta+f")
            self.page.locator("#findInput").fill(q)
            if not self.page.locator("#replInput").is_visible():
                self.page.locator("#findReplToggle").click()
            self.page.locator("#replInput").fill(put)
            if self.page.locator(f"#repl{which}").is_enabled():
                self.page.locator(f"#repl{which}").click()
            self.page.locator("#findInput").press("Escape")
        self.replace = replace
        self.page.evaluate("""() => { window.refused = 0; const t = document.querySelector('#toast');
          new MutationObserver(l => { if (l.some(r => r.addedNodes.length) && t.textContent.includes('can’t hold')) window.refused++; }).observe(t, { childList: true }); }""")
        self.page.evaluate("document.activeElement.blur()")
        for step in range(STEPS):
            k = self.page.evaluate(place, rnd)
            before, at = self.md(), self.page.evaluate("[getSelection().toString(), where()]")
            n = self.page.evaluate("refused")
            acts[k]()
            if STEPS > 200 and self.page.evaluate("refused") > n:
                print("refused:", k, repr(before), at)
            self.assertEqual(self.page.evaluate(check), "", f"step {step}, act {k}, from {before!r}")
        if STEPS > 200:
            print(SEED, 'refused:', self.page.evaluate('refused'), 'left:', len(self.md()))
        for _ in range(4 * STEPS):
            if self.md() == md:
                break
            self.keys("ControlOrMeta+z")
        self.same(md)
        self.assertEqual(self.page.evaluate(check), "")


if __name__ == "__main__":
    unittest.main()
