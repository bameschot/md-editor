"""Comments on a page, in the editor: written, answered and resolved in both views, found again in a page that
changes, and kept in the page's own file. What the server does with them: test_comments.py."""
import json
import re
import unittest

from app.tests.test_visual_view import HOSTILE, LIB, VisualPage

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = sync_playwright = None

PAGE = """# Plan

Intro with **bold words** and a [link](https://example.com/x) in it.

## Release

We ship on Friday, if the tests pass.

- one item
- two items

```mermaid
flowchart LR
  a --> b
```

## Later

We ship on Friday again. The last line.
"""
# Everything a page can have, to see that the views read the same words.
ALL = """---
title: All of it
---

# All *of* it

> [!TIP]
> A tip with `code` & more
>
> > quoted

| a | b |
|---|:-:|
| 1 | two **words** |

1. one
   - sub [x](y.md)

     para in it
2. two\\
   lines

- [ ] task [[Wiki]] #tag
- [x] done

```js
const a = 1;

// <b>
```

Term
: what it means

Text[^1] with a note, ![pic](https://example.com/a.png) ~~gone~~ ==marked== <https://example.com> and a*b*c.
Second line

---

Setext
======

![[Other]]

[toc]

[^1]: The note, *here*.
"""
MARKS = """k => { const h = CSS.highlights.get(k); return !h ? [] : [...h].map(r => { const q = document.createRange(); q.setStart(r.startContainer, r.startOffset); q.setEnd(r.endContainer, r.endOffset); return q.toString().replace(/\\ufeff/g, ''); }); }"""


def thread(tid, on, *said, done=False):
    return "\n".join([f"[{tid}] on {on}", *(f"{who}, 2027-01-04 10:1{k} UTC: {s}" for k, (who, s) in enumerate(said)), *(["Resolved by Bo, 2027-01-05 09:00 UTC"] if done else [])])


def noted(text, *threads):
    return text + "\n<!-- comments\n" + "\n\n".join(threads) + "\n-->\n"


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class CommentsTest(VisualPage, unittest.TestCase):
    def start(self, **kw):
        super().start(**kw)
        self.page.set_default_timeout(10000)
        self.named("Ann")

    def named(self, name):
        self.page.evaluate("n => localStorage.setItem('docs-editor:settings', JSON.stringify(n ? { commentName: n } : {}))", name)
        self.page.reload()
        self.page.wait_for_selector("html[data-ready]", state="attached")
        self.page.evaluate(LIB)

    @property
    def cards(self):
        return self.page.locator("#commentsPane .cm")

    def pane(self, on=True):
        b = self.page.locator("#commentsBtn")
        if (b.get_attribute("aria-pressed") == "true") != on:
            b.click()

    def comment(self, words, on=None):
        """A comment on what is selected."""
        self.keys("Control+Alt+m")
        box = self.page.get_by_label("Comment", exact=True).and_(self.page.locator("textarea"))
        expect(box).to_be_focused()
        if on is not None:
            expect(self.cards.filter(has=box).locator(".cm-on")).to_have_text(on)
        self.type(words)
        self.keys("Control+Enter")
        now = self.page.locator("#commentsPane .cm.is-at")
        expect(now).to_be_focused()
        expect(now.locator("li p").last).to_have_text(words)

    def heads(self):
        """What the threads in the page's file are about."""
        return re.findall(r"^\[\w+\] on (.*)$", self.md(), re.MULTILINE)

    def marks(self, k="c-open"):
        return self.page.evaluate(MARKS, k)

    def marked(self, *want):
        for _ in range(60):
            got = sorted(self.marks("c-open") + self.marks("c-now"))
            if got == sorted(want):
                return
            self.page.wait_for_timeout(25)
        self.assertEqual(got, sorted(want))

    def select(self, text, to=None):
        """Selected in the Markdown view: from `text` to the end of it, or of `to`."""
        self.page.evaluate("""([a, b]) => { const e = document.querySelector('#editor'), i = e.value.indexOf(a), j = b ? e.value.indexOf(b, i) + b.length : i + a.length; if (i < 0) throw new Error('no ' + a); e.focus(); e.setSelectionRange(i, j); }""", [text, to])

    # ---- writing ----------------------------------------------------------------------------------

    def test_written_answered_resolved(self):
        self.write(PAGE)
        self.caret("We ship on Friday, if", 0, "Friday")
        self.comment("Is that\nright? -->", "We ship on Friday")
        md = self.md()
        self.assertTrue(md.startswith(PAGE + "\n<!-- comments\n["), md)
        self.assertEqual(self.heads(), ['"We ship on Friday", in Release'])
        self.assertRegex(md, r"\nAnn, \d{4}-\d\d-\d\d \d\d:\d\d UTC: Is that\n    right\? --\\>\n-->\n$")
        expect(self.cards.locator("p")).to_have_text("Is that\nright? -->")
        self.marked("We ship on Friday")
        expect(self.page.locator("#commentsBtn")).to_have_attribute("aria-label", "Comments, 1 open")
        self.cards.locator("textarea").click()
        self.type("No: Monday")
        self.cards.get_by_role("button", name="Reply").click()
        expect(self.cards.locator("li p")).to_have_count(2)
        self.assertIn("UTC: No: Monday\n-->", self.md())
        self.cards.get_by_role("button", name="Resolve").click()
        expect(self.cards).to_have_count(0)
        self.assertRegex(self.md(), r"\nResolved by Ann, \S+ \S+ UTC\n-->\n$")
        self.marked()
        expect(self.page.locator("#commentsBtn")).to_have_attribute("aria-label", "Comments")
        self.page.get_by_role("button", name="Show 1 resolved comment").click()
        self.cards.get_by_role("button", name="Open again").click()
        self.marked("We ship on Friday")
        self.assertNotIn("Resolved", self.md())
        # Deleted, with the last one the comment in the file too, and back.
        had = self.md()
        self.cards.get_by_role("button", name="More").click()
        self.page.get_by_role("menuitem", name="Delete this comment").click()
        self.same(PAGE)
        self.page.locator("#toast").get_by_role("button", name="Undo").click()
        self.same(had)

    def test_what_you_wrote_can_be_changed(self):
        self.write(noted(PAGE, thread("a", "the page", ("Bo", "one"), ("Ann", "two"), ("Ann", "three"))))
        self.pane()
        own = self.cards.get_by_role("button", name="Change or delete what you wrote")
        expect(own).to_have_count(2)
        own.first.focus()
        self.keys("Enter")
        self.page.get_by_role("menuitem", name="Change").click()
        self.keys("Control+a")
        self.type("2")
        self.keys("Control+Enter")
        expect(self.cards.locator("li p")).to_have_text(["one", "2", "three"])
        own.last.focus()
        self.keys("Enter")
        self.page.get_by_role("menuitem", name="Delete").click()
        expect(self.cards.locator("li p")).to_have_text(["one", "2"])
        self.same(noted(PAGE, thread("a", "the page", ("Bo", "one"), ("Ann", "2"))))

    def test_undo_takes_a_comment_back(self):
        for view in ("visual", "edit"):
            with self.subTest(view=view):
                self.write(PAGE)
                if view == "visual":
                    self.caret("one item", 3)
                    self.type("X")
                else:
                    self.view("edit")
                    self.select("one")
                    self.type("X")
                typed = self.md()
                self.comment("hm")
                self.assertNotEqual(self.md(), typed)
                if view == "visual":
                    self.caret("two items", 0)
                else:
                    self.page.locator("#editor").focus()
                self.keys("Control+z")
                self.same(typed)
                expect(self.cards).to_have_count(0)
                self.keys("Control+z")
                self.same(PAGE)
                self.keys("Control+Shift+z", "Control+Shift+z")
                self.assertEqual(len(self.heads()), 1)
                expect(self.cards).to_have_count(1)
                self.pane(False)

    def test_what_it_is_about(self):
        self.write(PAGE)
        for (a, to), on in ((("We ship on Friday again", "Friday again"), '"We ship on Friday again", in Later'), (("Intro", "bold"), '"Intro with bold", in Plan'), (("one", "two"), '"one item two", in Release')):
            self.caret(a, 0, to)
            self.comment("x")
            self.assertEqual(self.heads()[-1], on)
        self.caret("The last line", 4)                            # nothing selected: the line
        self.comment("x", "We ship on Friday again. The last line.")
        self.page.locator("#visual .mmd").click()
        self.keys("Escape")
        self.comment("x", "Diagram 1, in Release")
        self.assertEqual(self.heads()[-1], "diagram 1, in Release")
        self.assertEqual(self.md().split("\n<!-- comments")[0], PAGE)
        # In the order of the page, whenever they were written.
        expect(self.cards.locator(".cm-on")).to_have_text(["Intro with bold", "one item two", "Diagram 1, in Release", "We ship on Friday again", "We ship on Friday again. The last line."])
        self.page.get_by_role("button", name="Next comment").click()

    def test_about_the_same_in_the_markdown(self):
        self.write(PAGE)
        self.view("edit")
        for a, to, on, shown in (("bold words", "[link](http", '"bold words and a link", in Plan', "bold words** and a [link"), ("We ship on Friday again", None, '"We ship on Friday again", in Later', "We ship on Friday again"),
                                 ("- two items", None, '"two items", in Release', "two items"), ("flowchart LR", None, "diagram 1, in Release", "```mermaid"), ("on Friday,", None, '"on Friday", in Release', "on Friday")):
            self.select(a, to)
            self.comment("x")
            self.assertEqual(self.heads()[-1], on)
            self.assertEqual(self.marks("c-now"), [shown])
        self.page.evaluate("() => { const e = document.querySelector('#editor'); e.focus(); e.setSelectionRange(e.value.indexOf('## Later') - 1, e.value.indexOf('## Later') - 1); }")
        self.comment("x", "The whole page")
        self.assertEqual(self.heads()[-1], "the page")
        self.assertEqual(self.md().split("\n<!-- comments")[0], PAGE)
        # Shown where it is, also in a section that is folded.
        self.page.evaluate("() => { const e = document.querySelector('#editor'), i = e.value.indexOf('## Later'); e.focus(); e.setSelectionRange(i, i); }")
        self.keys("Control+Shift+[")
        self.assertNotIn("Friday again. The", self.md())
        self.cards.filter(has_text="We ship on Friday again").locator(".cm-on").click()
        self.assertIn("Friday again. The", self.md())
        self.marked("bold words** and a [link", "We ship on Friday again", "two items", "```mermaid", "on Friday")

    def test_a_folded_end_stays_folded(self):
        self.write(PAGE)
        self.view("edit")
        self.page.evaluate("() => { const e = document.querySelector('#editor'), i = e.value.indexOf('## Later'); e.focus(); e.setSelectionRange(i, i); }")
        self.keys("Control+Shift+[")
        self.select("two items")
        self.comment("x")
        self.assertNotIn("Friday again", self.md())
        self.keys("Control+Alt+m", "Escape")
        self.view("visual")
        self.view("edit")
        self.select("## Later")
        self.keys("Control+Shift+]")
        self.assertEqual(self.md().split("\n<!-- comments")[0], PAGE)

    def test_from_the_bar_the_menu_and_the_toolbar(self):
        self.write(PAGE)
        self.caret("We ship on Friday, if", 0, "Friday")
        self.page.locator("#visualText [data-pick=comment]").click()
        expect(self.cards.locator("textarea")).to_be_focused()
        self.keys("Escape")
        expect(self.cards).to_have_count(0)
        self.page.locator("#visual h2").first.click(button="right")
        self.page.locator(".menu [data-name=comment]").click()
        expect(self.cards.locator(".cm-on")).to_have_text("Release")
        self.type("kept")
        self.keys("Escape")
        expect(self.cards).to_have_count(1)                       # (not thrown away at once)
        self.keys("Escape")
        expect(self.cards).to_have_count(0)
        self.caret("two items", 2)
        self.page.locator("#commentBtn").click()
        expect(self.cards.locator(".cm-on")).to_have_text("two items")
        self.assertEqual(self.md(), PAGE)

    def test_a_name_is_asked_once(self):
        self.named(None)
        self.write(PAGE)
        self.caret("one item", 1)
        self.keys("Control+Alt+m")
        self.type("hello")
        self.keys("Control+Enter")
        self.page.locator("#promptInput").wait_for()
        self.keys("Escape")
        expect(self.cards.locator("textarea")).to_have_value("hello")
        self.assertEqual(self.md(), PAGE)
        self.cards.locator("textarea").focus()
        self.keys("Control+Enter")
        self.page.locator("#promptInput").wait_for()
        # At once again: the first one is only just called off.
        self.page.evaluate("""() => { document.querySelector('#promptDialog').close(); const b = [...document.querySelectorAll('#commentsPane .cm .btn.primary')].pop(); b.click(); b.click(); }""")
        self.page.locator("#promptInput").fill("Cy, of [docs]")
        self.keys("Enter")
        expect(self.cards.locator("b")).to_have_text("Cy, of [docs]")
        self.caret("two items", 1)
        self.comment("again")
        self.assertEqual(self.md().count("\nCy, of [docs], "), 2)
        # Another one from now on.
        expect(self.page.locator("#commentsPane .cm-you")).to_contain_text("You comment as Cy, of [docs]")
        self.page.get_by_role("button", name="Change your name").click()
        expect(self.page.locator("#promptInput")).to_have_value("Cy, of [docs]")
        self.page.locator("#promptInput").fill("Di")
        self.keys("Enter")
        expect(self.page.locator("#commentsPane .cm-you")).to_contain_text("You comment as Di")
        self.caret("The last line", 1)
        self.comment("mine")
        self.assertEqual((self.md().count("\nCy, of [docs], "), self.md().count("\nDi, ")), (2, 1))

    # ---- a page that changes ------------------------------------------------------------------------

    def test_they_stay_with_their_words(self):
        self.write(noted(PAGE, thread("a", '"We ship on Friday", in Release', ("Bo", "x")), thread("b", '"two items", in Release', ("Bo", "y")), thread("c", "diagram 1, in Release", ("Bo", "z"))))
        self.pane()
        self.marked("We ship on Friday", "two items")
        # (each change by itself, as somebody types) The same words before it, other words in it, and another diagram before that one.
        self.caret("Release", 7)
        self.type("s")
        self.page.wait_for_timeout(250)
        self.caret("We ship on Friday, if", 3)
        self.keys("Home", "Enter", "ArrowUp")
        self.type("We ship on Friday.")
        self.page.wait_for_timeout(250)
        self.caret("We ship on Friday, if", 11)
        self.type("next ")
        self.page.wait_for_timeout(250)
        self.caret("two items", 3)
        self.keys("Backspace", "Backspace")
        self.type("hree")
        self.marked("We ship on next Friday", "three items")
        expect(self.cards.locator("small")).to_have_count(0)
        self.caret("one item", 0)
        self.comment("new")
        self.assertEqual(self.heads(), ['"We ship on next Friday", in Releases', '"three items", in Releases', "diagram 1, in Releases", '"one item", in Releases'])

    def test_their_words_are_gone(self):
        self.write(noted(PAGE, thread("a", '"We ship on Friday", in Release', ("Bo", "x")), thread("b", '"Intro with bold words and a link", in Plan', ("Bo", "y")), thread("c", '"nowhere to be found here", in Plan', ("Bo", "z"))))
        self.pane()
        expect(self.cards.locator("small")).to_have_text(["These words are gone from the page"])
        self.view("edit")
        self.page.locator("#editor").fill(self.md().replace("We ship on Friday, if the tests pass.", "Nothing.").replace("Intro with **bold words** and a", "An intro with bold words, not a"))
        expect(self.cards.locator("small")).to_have_count(3)
        self.assertEqual(sorted(self.cards.locator("small").all_inner_texts()), ["In another place on the page now", "These words are gone from the page", "These words changed since"])
        # (Friday is still there, under the other heading; nobody typed that here, so the file says what it said)
        self.assertIn('"We ship on Friday", in Release\n', self.md())

    def test_under_headings_with_the_same_title(self):
        self.write("# Setup\n\n## Windows\n\n### Steps\n\nRun it once.\n\n## Linux\n\n### Steps\n\nRun it once.\n\n### Steps\n\nRun it once.\n")
        self.page.evaluate("window.runs = () => [...document.querySelectorAll('#visual p')].filter(p => p.textContent.startsWith('Run'))")
        for k, name in enumerate(("Windows › Steps", "Linux › Steps", "Linux › Steps (2)")):
            self.page.evaluate("k => { const p = runs()[k]; document.querySelector('#visual').focus(); getSelection().setBaseAndExtent(p.firstChild, 0, p.firstChild, 6); }", k)
            self.comment(f"c{k}")
            self.assertEqual(self.heads()[-1], f'"Run it", in {name}')
        self.page.wait_for_timeout(1500)                          # (saved)
        where = "() => { const all = [...document.querySelectorAll('#visual p')].filter(p => p.textContent.startsWith('Run')), r = [...CSS.highlights.get('c-now')][0]; return all.findIndex(p => p.contains(r.startContainer)); }"
        self.page.reload()
        self.page.wait_for_selector("html[data-ready]", state="attached")
        self.pane()
        expect(self.cards.locator("small")).to_have_count(0)
        for k in range(3):
            self.cards.nth(k).locator(".cm-on").click()
            self.assertEqual(self.page.evaluate(where), k)
        # The others go, and it is the only one with that title.
        self.view("edit")
        self.page.locator("#editor").fill(self.md().replace("## Linux\n\n### Steps\n\nRun it once.\n\n### Steps\n\nRun it once.\n", "## Linux\n"))
        self.page.wait_for_timeout(700)
        self.pane()
        self.cards.filter(has_text="c0").locator(".cm-on").click()
        expect(self.cards.filter(has_text="c0").locator("small")).to_have_count(0)
        self.cards.filter(has_text="c0").locator("textarea").fill("the only one")
        self.keys("Control+Enter")
        self.assertIn('"Run it", in Steps\n', self.md())

    def test_kept_when_the_window_is_left(self):
        """What is commented gets other words, and the page is loaded again before anything else is done."""
        self.write(noted(PAGE, thread("a", '"one item", in Release', ("Bo", "x"))))
        expect(self.page.locator("#commentsBtn")).to_have_attribute("aria-label", "Comments, 1 open")
        self.page.wait_for_timeout(200)
        self.caret("one item", 0, "one")
        self.type("first")
        self.page.wait_for_timeout(1500)                          # (the text is saved; nothing was done that is a step for Undo)
        self.assertIn('"one item", in Release', self.md())
        self.page.reload()
        self.page.wait_for_selector("html[data-ready]", state="attached")
        self.pane()
        self.marked("first item")
        expect(self.cards.locator("small")).to_have_count(0)
        self.cards.locator("textarea").fill("still there")
        self.keys("Control+Enter")
        expect(self.cards.locator(".cm-on")).to_have_text("first item")
        self.assertIn('"first item", in Release', self.md())

    def test_over_the_next_heading(self):
        self.write("# Plan\n\n## One\n\nThe last words here.\n\n## Two\n\nThe first words there.\n")
        self.page.evaluate("""() => { const [a, b] = document.querySelectorAll('#visual p'); document.querySelector('#visual').focus(); getSelection().setBaseAndExtent(a.firstChild, 4, b.firstChild, 9); }""")
        self.comment("both")
        self.assertEqual(self.heads(), ['"last words here. Two The first", in One'])
        expect(self.cards.locator("small")).to_have_count(0)

    # ---- not sent yet -------------------------------------------------------------------------------

    def test_what_is_not_sent_stays(self):
        self.write(noted(PAGE, thread("a", '"two items", in Release', ("Bo", "x"))))
        self.caret("one item", 0, "item")
        self.keys("Control+Alt+m")
        self.type("half a")
        self.cards.filter(has_text="two items").locator("textarea").fill("a reply")
        box, other = self.cards.filter(has_text="one item").locator("textarea"), self.cards.filter(has_text="two items").locator("textarea")
        self.page.get_by_role("button", name="Close comments").click()
        self.marked("two items")                                  # (what isn't sent is not shown in the page)
        self.page.locator("#toast").get_by_role("button", name="Open").click()
        expect(box).to_have_value("half a")
        expect(other).to_have_value("a reply")
        self.view("split")
        self.view("visual")
        self.pane()
        expect(box).to_have_value("half a")
        # On another page, and back.
        self.keys("Control+Alt+n")
        expect(self.cards).to_have_count(0)
        self.page.locator("#tabList [role=tab]").first.click()
        expect(box).to_have_value("half a")
        expect(other).to_have_value("a reply")
        # The browser asks before it goes, until it is sent.
        asks = "() => { const e = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(e); return e.defaultPrevented; }"
        self.assertTrue(self.page.evaluate(asks))
        box.focus()
        self.keys("Control+Enter")
        expect(self.cards.locator("li p")).to_have_text(["half a", "x"])
        other.focus()
        self.keys("Control+Enter")
        expect(self.cards.locator("li p")).to_have_text(["half a", "x", "a reply"])
        self.assertEqual(self.heads(), ['"two items", in Release', '"one item", in Release'])
        self.assertFalse(self.page.evaluate(asks))

    def test_a_page_that_opens_slowly_leaves_the_keyboard(self):
        """Its text gets the keyboard a frame later: not when somebody is in a comment by then."""
        self.write(noted(PAGE, thread("a", '"two items", in Release', ("Bo", "x"))))
        self.pane()
        self.keys("Control+Alt+n")
        expect(self.cards).to_have_count(0)
        self.page.evaluate("() => { const r = window.requestAnimationFrame; window.requestAnimationFrame = f => r(() => setTimeout(() => f(performance.now()), 400)); }")
        self.page.locator("#tabList [role=tab]").first.click()
        box = self.cards.locator("textarea")
        box.focus()
        self.page.wait_for_timeout(700)
        expect(box).to_be_focused()
        self.type("a reply")
        self.keys("Control+Enter")
        expect(self.cards.locator("li p")).to_have_text(["x", "a reply"])

    def test_a_reply_survives_undo_in_the_text(self):
        self.write(noted(PAGE, thread("a", '"two items", in Release', ("Bo", "x"))))
        self.pane()
        self.view("edit")
        self.select("one")
        self.type("X")
        self.cards.locator("textarea").focus()
        self.type("half")
        self.page.locator("#editor").focus()
        self.keys("Control+z")
        self.assertIn("- one item", self.md())
        expect(self.cards.locator("textarea")).to_have_value("half")
        self.keys("Control+Shift+z")
        self.assertIn("- X item", self.md())

    # ---- the rest of the editor ---------------------------------------------------------------------

    def test_two_threads_with_one_id(self):
        self.write(noted(PAGE, thread("a", '"one item", in Release', ("Bo", "first")), thread("a", '"two items", in Release', ("Bo", "second"))))
        self.pane()
        expect(self.cards.locator("li p")).to_have_text(["first", "second"])
        self.cards.nth(1).locator("textarea").fill("to the second")
        self.keys("Control+Enter")
        expect(self.cards.locator("li p")).to_have_text(["first", "second", "to the second"])
        self.cards.nth(0).get_by_role("button", name="Resolve").click()
        expect(self.cards.locator("li p")).to_have_text(["second", "to the second"])
        self.assertEqual(self.md().count("Resolved by"), 1)

    def test_an_older_version_keeps_the_comments_of_now(self):
        first = self.md()
        self.write(PAGE)
        self.caret("one item", 0, "item")
        self.comment("keep me")
        self.caret("two items", 9)
        self.type(" and more")
        self.page.locator("#moreBtn").click()
        self.page.get_by_role("menuitem", name="Version history").click()
        items = self.page.locator("#histList .hist-item")
        expect(items.first).to_be_visible()
        expect(self.page.locator("#histContent")).not_to_contain_text("keep me")
        self.page.locator("#histRestore").click()
        expect(self.page.locator("#histDialog")).to_be_hidden()
        self.assertTrue(self.md().startswith(first.rstrip() + "\n\n<!-- comments\n["), self.md())
        self.assertIn("keep me", self.md())

    def test_found_and_replaced_only_in_the_text(self):
        self.write(noted(PAGE, thread("a", '"one item", in Release', ("Friday", "not Friday"))))
        self.view("edit")
        self.keys("Control+f")
        self.page.locator("#findInput").fill("Friday")
        expect(self.page.locator("#findCount")).to_have_text("1 of 2")
        self.page.evaluate("document.querySelector('#replInput').value = 'Monday'; document.querySelector('#replAll').click()")
        self.same(noted(PAGE.replace("Friday", "Monday"), thread("a", '"one item", in Release', ("Friday", "not Friday"))))

    def test_a_copy_of_the_page_has_none(self):
        self.write(noted(PAGE, thread("a", '"one item", in Release', ("Bo", "x"))))
        self.page.locator("#moreBtn").click()
        self.page.get_by_role("menuitem", name="Duplicate").click()
        self.same(PAGE.replace("# Plan", "# Plan (copy)"))

    def test_the_end_of_the_page_is_typed_in(self):
        own = noted("", thread("a", "the page", ("Bo", "x")), thread("b", "the page", ("Bo", "--\\>\n    y")))
        for end in ("The last line.", "- a\n- list", "```js\ncode\n```", "| a |\n| - |\n| b |", "> quote", "text[^1]\n\n[^1]: note", "# head", "---"):
            with self.subTest(end=end):
                self.write("# T\n\nfirst\n\n" + end + "\n" + own)
                self.assertNotIn("comments", self.page.locator("#visual").inner_text())
                self.page.locator("#visual").focus()
                self.keys("Control+End")
                self.type("Z")
                self.keys("Enter")
                self.type("more")
                md = self.md()
                self.assertTrue(md.endswith(own), md)
                self.assertIn("more", md[:-len(own)])
                self.keys("Control+a", "Delete")
                self.type("only this")
                self.assertEqual(self.md().split("<!--")[0].strip().split("\n")[-1].lstrip("# "), "only this")
                self.assertIn(own.strip(), self.md())
        self.caret("only this", 0)
        self.page.locator('#toolbar [data-cmd="quote"]').click()
        self.assertIn(own.strip(), self.md())

    def test_both_views_read_the_same(self):
        self.write(noted(ALL, thread("a", '"The note", in Setext', ("Bo", "x"))))
        self.pane()
        pick = {"A tip with code & more": None, "two words": None, "para in it": None, "done": None, "const a = 1; // <b>": None, "what it means": None, "gone marked": None}
        self.marked("The note")
        for a in pick:
            first, last = a.split()[0], a.split()[-1]
            with self.subTest(text=a):
                self.page.evaluate("""([a, z]) => { const w = document.createTreeWalker(document.querySelector('#visual'), 4); let s = null, e = null;
                  while (w.nextNode()) { const n = w.currentNode, i = n.data.indexOf(a); if (!s && i >= 0) s = [n, i]; const j = s ? n.data.indexOf(z, n === s[0] ? s[1] : 0) : -1; if (s && !e && j >= 0) e = [n, j + z.length]; }
                  document.querySelector('#visual').focus(); getSelection().setBaseAndExtent(...s, ...e); }""", [first, last])
                self.keys("Control+Alt+m")
                got = self.cards.filter(has=self.page.locator("textarea:focus")).locator(".cm-on").inner_text()
                self.assertTrue(got.startswith(first) and got.endswith(last), got)
                self.type("x")
                self.keys("Control+Enter")
                expect(self.cards.filter(has_text=got).first).to_be_visible()
        n = len(self.marks("c-open") + self.marks("c-now"))
        self.view("edit")
        self.page.wait_for_timeout(300)
        self.assertGreaterEqual(len(self.marks("c-open") + self.marks("c-now")), n)
        self.pane(False)
        self.view("preview")
        self.page.wait_for_timeout(300)
        self.assertEqual(len(self.marks("c-open")), n)
        self.assertEqual(self.md().split("\n<!-- comments")[0], ALL)

    # ---- around it ------------------------------------------------------------------------------------

    def test_nothing_in_a_comment_runs(self):
        bad = f'[a] on "{HOSTILE.replace(chr(34), chr(92) + chr(34))}", in <b>x</b>\n{HOSTILE}, 2027-01-04 10:10 UTC: {HOSTILE}\nResolved by {HOSTILE}, 2027-01-04 10:10 UTC'
        self.write(noted(PAGE, bad, thread("b", "the page", ("<i>x</i>", "<script>window.__pwned=2</script>"))))
        self.pane()
        self.page.get_by_role("button", name="Show 1 resolved comment").click()
        expect(self.cards).to_have_count(2)
        expect(self.cards.locator("img, script, i")).to_have_count(0)
        self.page.evaluate("() => { window.print = () => { window.printed = document.querySelector('#preview').textContent; }; }")
        self.page.locator("#moreBtn").click()
        self.page.get_by_role("menuitem", name="Print with the comments").click()
        self.page.wait_for_timeout(300)
        self.assertIn("<script>", self.page.evaluate("window.printed"))

    def test_exported_with_and_without(self):
        self.write(noted(PAGE, thread("a", '"We ship on Friday", in Release', ("Bo", "Is that right?"))))
        for name, there in (("Export as HTML", False), ("Export as HTML, with the comments", True), ("Download .md", True)):
            self.page.locator("#moreBtn").click()
            with self.page.expect_download() as d:
                self.page.get_by_role("menuitem", name=name, exact=True).click()
            with open(d.value.path(), encoding="utf-8") as f:
                self.assertEqual("Is that right?" in f.read(), there, name)
        words = self.page.locator("#stats").inner_text()
        self.write(PAGE)
        self.page.wait_for_timeout(300)
        self.assertEqual(self.page.locator("#stats").inner_text(), words, "they are not counted")
        self.page.locator("#moreBtn").click()
        expect(self.page.get_by_role("menuitem", name="Print with the comments")).to_have_count(0)

    def test_on_a_phone(self):
        self.context.close()
        self.start(viewport={"width": 390, "height": 760}, has_touch=True)
        self.page.locator('.seg button[data-view="edit"]').click()
        self.page.locator("#editor").fill(PAGE)
        self.page.locator('.seg button[data-view="visual"]').click()
        self.caret("We ship on Friday, if", 0, "Friday")
        # (Waited for, as anybody does who taps it: a click on what isn't there yet makes Playwright scroll the page
        # about to find it, and with the words out of sight their bar goes.)
        expect(self.page.locator("#visualText")).to_be_visible()
        self.page.locator("#visualText [data-pick=comment]").click()
        expect(self.cards.locator("textarea")).to_be_focused()
        expect(self.page.locator("#visualPane")).to_be_hidden()
        self.type("From here")
        self.cards.get_by_role("button", name="Comment", exact=True).click()
        expect(self.cards.locator("p")).to_have_text("From here")
        self.assertEqual(self.heads(), ['"We ship on Friday", in Release'])
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 390)
        self.cards.locator(".cm-on").click()                      # shown in the page
        expect(self.page.locator("#visualPane")).to_be_visible()
        expect(self.page.locator("#commentsPane")).to_be_hidden()
        self.marked("We ship on Friday")
        more = self.page.get_by_role("button", name="More actions 1 open comment", exact=True)
        expect(more.locator("b")).to_be_visible()
        more.click()
        self.page.get_by_role("menuitem", name="Comments (1 open)", exact=True).click()
        expect(self.cards).to_have_count(1)
        self.cards.get_by_role("button", name="Resolve").click()
        expect(self.page.locator("#moreBtn b")).to_be_hidden()

    def test_one_page_after_the_other(self):
        self.write(noted(PAGE, thread("a", '"one item", in Release', ("Bo", "first page"))))
        self.pane()
        expect(self.cards).to_have_count(1)
        self.caret("one item", 3)
        self.type(" good")
        self.keys("Control+Alt+n")
        expect(self.cards).to_have_count(0)
        expect(self.page.locator("#commentsPane")).to_contain_text("No comments on this page")
        self.page.locator("#tabList [role=tab]").first.click()
        expect(self.cards.locator(".cm-on")).to_have_text("one good item")
        self.assertIn('"one good item", in Release', self.md())

    def test_beside_the_text_like_the_changes(self):
        self.write(noted(PAGE, thread("a", "the page", ("Bo", "x"))))
        self.pane()
        expect(self.page.locator("#preview")).to_be_hidden()
        self.view("split")                                        # the preview has that place
        expect(self.page.locator("#commentsPane")).to_be_hidden()
        self.view("preview")
        self.pane()
        expect(self.page.locator("#commentsPane")).to_be_visible()
        self.assertNotEqual(self.page.locator("#app").get_attribute("data-view"), "preview")
        self.pane(False)
        expect(self.page.locator("#preview")).to_be_visible()

    def test_the_last_ones_line_numbers(self):
        """What is before the page's comments, after a code block that isn't closed, and behind them."""
        out = self.page.evaluate("""async docs => { const { MD } = await import(new URL('editor/md.js', document.querySelector('script[type=module][src*="editor"]')?.src || location.href).href).catch(() => ({})); return MD ? docs.map(d => MD.parse(d).html) : null; }""",
                                 ["a\n\n```js\nx\n\n<!-- comments\n[a] on the page\n-->\n", "a\n\n<!-- comments\n[a] on the page\n-->\n\nb\n"])
        if out is not None:
            self.assertNotIn("comments", json.dumps(out))
            self.assertIn('data-line="6"', out[1])


if __name__ == "__main__":
    unittest.main()
