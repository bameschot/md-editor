"""The Visual view with the rest of the app: find and replace, the outline, focus mode, the word goal, presenting,
and pages that change elsewhere while they are open.

DE_BROWSER runs it in firefox or webkit.

    .venv-test/bin/python -m unittest app.tests.test_visual_app
"""

import unittest

from app.tests.test_visual_blocks import UNDO, Cases
from app.tests.test_visual_view import BROWSER, expect, sync_playwright

M = """Some **cat** words and `a cat
runs` here.

- a cat
  - [cat](cat.md) one

| cat | x |
|---|---|
| y | *cat* |

```js
let cat = 1;
```

Term
: a cat thing

```mermaid
flowchart LR
  A[cat] --> B[x]
```

Note[^1] end.

[^1]: The cat note
"""
LONG = "".join(f"## H{i}\n\ntext {i} here\n\n" for i in range(40))
# Another program (or tab) changes the page: `a` in it becomes `b`.
OUTSIDE = r"""async ([a, b]) => {
  const F = await import('/editor/idbfs.js'), root = await F.openBrowserFolder('');
  for await (const h of root.values()) {
    if (h.kind !== 'file' || !/\.md$/.test(h.name)) continue;
    const t = await (await h.getFile()).text();
    if (!t.includes(a)) continue;
    const w = await h.createWritable(); await w.write(t.replace(a, b)); await w.close();
    return true;
  }
  return false;
}"""
MARKS = """n => CSS.highlights.has(n) ? [...CSS.highlights.get(n)].map(r => { const x = document.createRange(); x.setStart(r.startContainer, r.startOffset); x.setEnd(r.endContainer, r.endOffset); return x.toString(); }) : []"""


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class VisualAppTest(Cases, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.page.set_default_timeout(10000)

    # ---------- find and replace ----------
    def find(self, q, put=None, option=None):
        """The find bar opened from the top of the page, with this in it."""
        self.page.evaluate("document.querySelector('#visual').focus()")
        self.keys("ControlOrMeta+Home", "ControlOrMeta+f")
        if option:
            self.page.locator(f'[data-opt="{option}"]').click()
        self.page.locator("#findInput").fill(q)
        if put is not None:
            if not self.page.locator("#replInput").is_visible():
                self.page.locator("#findReplToggle").click()
            self.page.locator("#replInput").fill(put)

    def count(self, want):
        expect(self.page.locator("#findCount")).to_have_text(want)

    def test_what_is_read_is_found(self):
        self.write(M)
        self.find("cat")
        self.count("1 of 10")                                     # (not the address of the link)
        self.assertEqual(self.page.evaluate(MARKS, "v-find"), ["cat"] * 9)
        self.assertEqual(self.page.evaluate(MARKS, "v-find-cur"), ["cat"])
        for q, n in (("some cat words and a cat runs here", "1 of 1"), ("**", "No results"), ("[^1]", "No results"), ("flowchart", "No results")):
            self.page.locator("#findInput").fill(q)
            self.count(n)
        self.same(M)
        self.keys("Escape")
        expect(self.page.locator("#find")).to_be_hidden()
        self.assertEqual(self.page.evaluate(MARKS, "v-find"), [])

    def test_going_through_what_is_found(self):
        self.write(LONG)
        self.caret("text 30", 7)
        self.keys("ControlOrMeta+f")
        self.page.locator("#findInput").fill("here")
        self.count("31 of 40")                                    # from the caret on
        self.keys("Enter", "Enter")
        self.count("33 of 40")
        self.keys("Shift+Enter", "Shift+Enter", "Shift+Enter")
        self.count("30 of 40")
        bar, at = self.page.locator("#find").bounding_box(), self.page.evaluate("CSS.highlights.get('v-find-cur') && (r => { const x = document.createRange(); x.setStart(r.startContainer, r.startOffset); x.setEnd(r.endContainer, r.endOffset); return x.getBoundingClientRect().top; })([...CSS.highlights.get('v-find-cur')][0])")
        self.assertGreater(at, bar["y"] + bar["height"])
        self.keys("Escape")                                       # and the caret is there
        self.assertEqual(self.page.evaluate("[getSelection().toString(), where()]"), ["here", "text 29 here|"])
        self.type("now")
        self.assertIn("text 29 now\n", self.md())
        self.keys("ControlOrMeta+f")
        self.count("30 of 39")
        self.caret("text 3 ", 0)                                  # from the page, with F3
        self.keys("F3")
        self.count("4 of 39")
        self.type("x")                                            # typed while the bar is open
        self.count("4 of 38")

    def test_a_long_search_waits_for_a_pause(self):
        """Thousands of matches aren't looked for with every key, but what uses them never sees old ones."""
        self.write("top\n\n" + "".join(f"## H{i}\n\n{'a cat ' * 40}\n\n" for i in range(60)) + "cat end\n")
        self.find("cat")
        self.count("1 of 2401")
        # As if it took long, however fast this computer is; the clock of the wait is held.
        slow = """() => { const v = window.now0 ||= performance.now.bind(performance); let n = 0; performance.now = () => v() + 100 * n++;
          const st = window.st0 ||= window.setTimeout; window.held = []; window.setTimeout = (f, ms, ...a) => (ms === 250 ? (held.push(f), 0x7ffffff) : st(f, ms, ...a)); }"""
        type_ = "t => { getSelection().setPosition(document.querySelector('#visual p').firstChild, 3); document.querySelector('#visual').focus(); document.execCommand('insertText', false, t); }"
        self.page.evaluate(slow)
        self.page.locator("#findInput").fill("cat ")
        self.page.locator("#findInput").fill("cat")
        self.count("1 of 2401")
        self.page.evaluate(type_, " cat")
        self.page.wait_for_timeout(80)
        self.count("1 of 2401")
        self.assertTrue(self.page.evaluate("held.length > 0"))
        self.page.evaluate("held.pop()()")
        self.count("2 of 2402")
        self.page.evaluate(type_, " cat")                         # replaced before the pause: all, the new ones too
        self.page.wait_for_timeout(80)
        self.count("2 of 2402")
        self.page.locator("#findReplToggle").click()
        self.page.locator("#replInput").fill("dog")
        self.page.locator("#replAll").click()
        self.assertNotIn("cat", self.md())
        self.assertTrue(self.md().startswith("top dog dog\n"), self.md()[:40])

    def test_find_where_the_view_changes(self):
        self.write("a *cat*\n\ncat\n")
        self.find("cat")
        self.count("1 of 2")
        self.view("edit")
        self.count("1 of 2")
        self.assertTrue(self.page.locator("#find").is_visible())
        self.page.locator("#findInput").press("Enter")
        self.view("visual")
        expect(self.page.locator("#find")).to_be_visible()
        self.count("2 of 2")
        self.view("preview")
        expect(self.page.locator("#find")).to_be_hidden()

    def test_the_caret_comes_back(self):
        self.write("One two\n\nThree\n")
        self.caret("Three", 3)
        self.keys("ControlOrMeta+f")
        self.page.locator("#findInput").fill("nothing")
        self.count("No results")
        self.keys("Escape")
        self.type("x")
        self.same("One two\n\nThrxee\n")
        self.caret("One", 4, "two")                               # what is selected is searched for
        self.keys("ControlOrMeta+f")
        expect(self.page.locator("#findInput")).to_have_value("two")

    def test_replace(self):
        one, all_ = (lambda: self.page.locator("#replOne").click()), (lambda: self.page.locator("#replAll").click())
        for name, md, q, put, how, want, option in (
            ("everywhere", M, "cat", "dog", all_, M.replace("cat", "dog").replace("dog.md", "cat.md"), None),
            ("across marks", M, "some cat words", "X y", one, M.replace("Some **cat** words", "X y"), None),
            ("in the marks it has", "a **bold cat** b\n", "cat", "dog", one, "a **bold dog** b\n", None),
            ("to nothing", "a **cat** b\n\ncat\n\n- cat\n- z\n", "cat", "", all_, None, None),
            ("text is text", "a cat\n", "cat", "*b* `c`", all_, "a \\*b\\* \\`c\\`\n", None),
            ("beside a picture", "a ![cat](x.png) cat\n", "cat", "dog", all_, "a ![cat](x.png) dog\n", None),
            ("a pattern", "2024-05 and *2025-06*\n", r"(\d+)-(\d+)", "$2/$1", all_, "05/2024 and *06/2025*\n", "findRegex"),
            ("a line break", "a, b\n", ", ", r"\n", all_, "a\\\nb\n", "findRegex"),
            ("much", "x cat *y*\n\n" * 30, "cat", "dog", all_, "x dog *y*\n\n" * 30, None),
            ("much, and a note", "cat[^1]\n\n" + "- cat\n\nz\n\n" * 12 + "[^1]: cat\n", "cat", "dog", all_, "dog[^1]\n\n" + "- dog\n\nz\n\n" * 12 + "[^1]: dog\n", None),
        ):
            with self.subTest(name):
                self.write(md)
                self.find(q, put, option)
                how()
                if want is None:
                    self.assertNotIn("cat", self.md())
                else:
                    self.same(want)
                if option:
                    self.page.locator(f'[data-opt="{option}"]').click()
                self.page.locator("#findInput").press("Escape")
                self.page.evaluate("document.querySelector('#visual').focus()")
                self.keys(UNDO)                                   # one step
                self.same(md)

    def test_replacing_much_keeps_plain_spaces(self):
        self.write("x cat\n\n" * 12)
        self.caret("x cat", 5)
        self.type(" ")                                            # (browsers put a no-break space here)
        self.type("y")
        self.find("cat", "dog")
        self.page.locator("#replAll").click()
        self.same(("x cat\n\n" * 12).replace("cat", "cat y", 1).replace("cat", "dog"))

    def test_replace_one_after_another(self):
        self.write("a cat, a cat and a cat\n")
        self.find("cat", "cat cat")
        self.page.locator("#replInput").press("Enter")
        self.count("3 of 4")                                      # past what was just put there
        self.page.locator("#replInput").press("Enter")
        self.count("5 of 5")
        self.page.locator("#replInput").press("Enter")
        self.same("a cat cat, a cat cat and a cat cat\n")

    def test_what_cannot_be_replaced_stays(self):
        md = "cat\n\n```mermaid\nflowchart LR\n  cat[cat] --> B[x]\n```\n\nDocs\n: [cat](cat.md)\n"
        self.write(md)
        self.find("cat", "dog")
        self.count("1 of 3")
        self.page.locator("#replAll").click()
        self.same(md.replace("cat", "dog", 1))
        expect(self.page.locator("#toast")).to_contain_text("Replaced 1 occurrence · 2 left")
        self.page.locator("#replOne").click()
        expect(self.page.locator("#toast")).to_contain_text("Click it to change its source")
        self.same(md.replace("cat", "dog", 1))

    def test_words_searched_for_in_the_sidebar(self):
        self.write("A *cat* and a dog\n")
        self.page.locator("#search").fill("cat")
        self.page.wait_for_timeout(300)
        self.assertEqual(self.page.evaluate(MARKS, "v-terms"), ["cat"])
        self.page.locator("#search").fill("")
        self.page.wait_for_timeout(300)
        self.assertEqual(self.page.evaluate(MARKS, "v-terms"), [])

    # ---------- outline, focus mode, goal, presenting ----------
    def test_the_outline(self):
        self.write(LONG + "> # In a quote\n\n- # In a list\n")
        self.page.locator('.sb-tabs [data-tab="outline"]').click()
        self.page.locator(".ol-item", has_text="H20").click()
        self.page.wait_for_timeout(100)
        y = self.page.evaluate("[...document.querySelectorAll('#visual h2')][20].getBoundingClientRect().top - document.querySelector('#visualPane').getBoundingClientRect().top")
        self.assertTrue(0 < y < 60, y)
        self.type("My ")
        self.assertIn("## My H20\n", self.md())
        expect(self.page.locator(".ol-item").nth(20)).to_have_text("My H20")
        self.page.locator(".ol-item", has_text="In a list").click()
        self.type("x")
        self.assertIn("- # xIn a list\n", self.md())

    def box_done(self):
        self.page.locator('.v-part [data-part="done"]').click()

    def opacity(self, want):
        for _ in range(40):
            got = self.page.evaluate("[...document.querySelector('#visual').children].map(e => +getComputedStyle(e).opacity === 1 ? 1 : 0).join('')")
            if got == want:
                return
            self.page.wait_for_timeout(50)
        self.assertEqual(got, want)

    def test_focus_mode_dims_the_rest(self):
        self.write("One\n\nTwo\n\n- a\n- b\n\n```mermaid\npie\n```\n\nEnd[^1]\n\n[^1]: n\n")
        self.caret("Two", 1)
        self.keys("ControlOrMeta+Shift+f")
        self.opacity("010000")
        self.caret("a", 1)
        self.opacity("001000")
        self.type("z")
        self.keys("Enter")
        self.opacity("001000")
        self.page.locator("#visual .mmd").click()
        expect(self.page.locator(".v-part")).to_be_visible()
        self.opacity("000100")
        self.box_done()                                           # (Esc also ends the full screen, and with it focus mode, in some browsers)
        self.caret("One", 0, "Two")
        self.opacity("110000")
        self.keys("ControlOrMeta+f")
        self.page.locator("#findInput").fill("End")
        self.count("1 of 1")
        self.page.locator("#findClose").click()
        self.opacity("000010")
        self.keys("Escape")
        expect(self.page.locator("#app.focus")).to_have_count(0)
        self.opacity("111111")
        expect(self.page.locator("#visual .v-now")).to_have_count(0)

    def test_a_word_goal(self):
        self.write("a b\n")
        self.page.locator("#goalBtn").click()
        self.page.locator("dialog[open] input").fill("4")
        self.keys("Enter")
        self.caret("a b", 3)
        self.type(" c **d** ")
        expect(self.page.locator("#goalLabel")).to_have_text("4 / 4")
        expect(self.page.locator("#toast")).to_contain_text("Goal reached")

    def test_presenting_from_the_caret(self):
        self.write("# A\n\nx\n\n# B\n\n- p\n- q\n\n```mermaid\npie\n```\n\n# C\n")
        self.caret("q", 1)
        self.keys("Shift+F5")
        expect(self.page.locator(".pr-count")).to_have_text("2 / 3")
        self.keys("Escape")
        expect(self.page.locator(".pr-count")).to_have_count(0)
        self.page.wait_for_timeout(100)
        self.type("!")
        self.assertIn("- q!\n", self.md())
        self.page.locator("#moreBtn").click()                     # from the menu too
        self.page.locator(".menu .menu-item", has_text="Present from this slide").click()
        expect(self.page.locator(".pr-count")).to_have_text("2 / 3")
        self.keys("Escape")
        expect(self.page.locator(".pr-count")).to_have_count(0)
        self.page.locator("#visual .mmd").click()                 # also from a diagram's source
        self.keys("Shift+F5")
        expect(self.page.locator(".pr-count")).to_have_text("2 / 3")

    def test_slides_fit_any_screen(self):
        rows = [f"| Task {i} | Somebody |" for i in range(1, 41)]
        self.write("# A\n\nSome words.\n\n# B\n\n| What | Who |\n|---|---|\n" + "\n".join(rows) + "\n")
        self.caret("Some words.", 1)
        # Where the slide is, whether all it holds is on it, and the size its text has on the screen.
        seen = """() => { const s = document.querySelector('.pr-slide'), b = s.getBoundingClientRect(), all = [...s.querySelectorAll('h1,p,td')].map(x => x.getBoundingClientRect());
          return { mid: [b.left + b.right - innerWidth, b.top + b.bottom - innerHeight].every(x => Math.abs(x) < 2), on: b.left > -1 && b.top > -1 && all.length > 1 && all.every(r => r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight),
            size: parseFloat(getComputedStyle(s).fontSize) * b.width / s.offsetWidth }; }"""
        for w, h in ((390, 780), (844, 390), (820, 1180), (1100, 700), (1920, 1080)):
            with self.subTest(f"{w} x {h}"):
                self.page.set_viewport_size({"width": w, "height": h})
                self.page.locator("#moreBtn").click()
                self.page.locator(".menu .menu-item", has_text="Present").first.click()
                count = self.page.locator(".pr-count")
                expect(count).to_contain_text("1 / ")
                shown = set()
                for i in range(n := int(count.text_content().split("/")[1])):
                    expect(count).to_have_text(f"{i + 1} / {n}")
                    got = self.page.evaluate(seen)
                    self.assertTrue(got["mid"] and got["on"] and got["size"] > 11, (i, got))
                    shown |= set(self.page.locator(".pr-slide td:first-child").all_text_contents())
                    self.page.keyboard.press("ArrowRight")
                self.assertEqual(len(shown), 40)
                self.keys("Escape")
                expect(count).to_have_count(0)

    def test_turning_a_phone_while_presenting(self):
        self.write("# A\n\n# B\n\n| What | Who |\n|---|---|\n" + "\n".join(f"| Task {i} | Somebody |" for i in range(1, 81)) + "\n\n# C\n")
        self.page.evaluate("delete Element.prototype.requestFullscreen")      # (as on an iPhone; and a full-screen window can't be resized)
        self.page.set_viewport_size({"width": 844, "height": 390})
        self.page.locator("#moreBtn").click()
        self.page.locator(".menu .menu-item", has_text="Present").first.click()
        cells, count = self.page.locator(".pr-slide td:first-child"), self.page.locator(".pr-count")
        for _ in range(4):
            self.keys("ArrowRight")
        first, before = cells.first.text_content(), count.text_content()
        self.turn(390, 844)
        self.assertIn(first, cells.all_text_contents())
        self.assertNotEqual(count.text_content(), before)
        top, upright = cells.first.text_content(), count.text_content()
        self.page.set_viewport_size({"width": 390, "height": 800})     # (the address bar came: the same slides)
        self.page.wait_for_timeout(100)
        self.assertEqual(count.text_content(), upright)
        self.turn(844, 390)
        self.assertIn(top, cells.all_text_contents())
        self.assertEqual(count.text_content().split("/")[1], before.split("/")[1])

    def turn(self, w, h):
        self.page.set_viewport_size({"width": w, "height": h})
        self.page.wait_for_function("t => { const s = document.querySelector('.pr-slide'); return (s.offsetHeight > s.offsetWidth) === t; }", arg=h > w)

    # ---------- changed elsewhere ----------
    def outside(self, a, b, until=True):
        self.page.wait_for_timeout(300)
        expect(self.page.locator("#saveState")).to_have_text("Saved")
        self.assertTrue(self.page.evaluate(OUTSIDE, [a, b]))
        for _ in range(80 if until else 0):                       # (it looks every three seconds)
            if b in self.md():
                break
            self.page.wait_for_timeout(100)
        else:
            self.page.wait_for_timeout(4500 if not until else 0)
        self.page.wait_for_timeout(100)

    def test_a_change_above(self):
        self.write(LONG)
        self.caret("text 20", 5)
        self.page.evaluate("document.querySelector('#visualPane').scrollTop = 2000")
        top = "[...document.querySelectorAll('#visual h2')].find(e => e.textContent === 'H20').getBoundingClientRect().top"
        y = self.page.evaluate(top)
        self.outside("## H1\n", "## New\n\nadded\n\nmore\n\n## H1\n")
        self.assertLess(abs(self.page.evaluate(top) - y), 3)      # what is read stays where it is
        self.type("Z")
        self.assertIn("text Z20 here", self.md())
        self.keys(UNDO, UNDO)                                     # what came from elsewhere isn't undone
        self.assertIn("added", self.md())
        self.assertNotIn("Z", self.md())

    def test_a_change_of_the_line_the_caret_is_in(self):
        self.write("One\n\nSome text here\n")
        self.caret("Some", 5)
        self.outside("text here", "text was here")
        self.type("Y")
        self.same("One\n\nSome Ytext was here\n")

    def test_a_change_with_a_box_open(self):
        self.write("x\n\n```mermaid\nflowchart TD\n  A --> B\n```\n\nend\n")
        self.page.locator("#visual .mmd").click()
        area = self.page.locator(".v-part textarea")
        area.press("ControlOrMeta+End")
        self.page.keyboard.type("\nB --> C")
        self.outside("x\n", "x\n\nnew\n")
        expect(area).to_be_focused()
        self.page.keyboard.type("D")
        self.keys("Escape")
        self.type("after")
        self.same("x\n\nnew\n\n```mermaid\nflowchart TD\n  A --> B\n  B --> CD\n```\n\nafter\n\nend\n")
        self.page.locator("#visual .mmd").click()
        self.outside("B --> CD", "B --> Z")                       # the same diagram: the box can't stay
        expect(area).to_be_hidden()
        expect(self.page.locator("#toast")).to_contain_text("changed elsewhere")
        expect(self.page.locator("#visual .v-open")).to_have_count(0)
        self.assertIn("B --> Z\n", self.md())

    @unittest.skipUnless(BROWSER == "chromium", "only Chromium lets a test compose")
    def test_a_change_while_a_word_is_composed(self):
        ime = self.context.new_cdp_session(self.page)
        for a, b, want in (("Three", "Three!\n\nFour", "One word two\n\nThree!\n\nFour\n"), ("two", "2", "One word two\n\nThree\n")):
            with self.subTest(b):
                self.write("One two\n\nThree\n")
                self.caret("One", 3)
                self.type(" ")
                ime.send("Input.imeSetComposition", {"text": "wo", "selectionStart": 2, "selectionEnd": 2})
                self.outside(a, b, until=False)
                ime.send("Input.imeSetComposition", {"text": "wor", "selectionStart": 3, "selectionEnd": 3})
                ime.send("Input.insertText", {"text": "word"})
                self.same(want)
                self.page.wait_for_timeout(200)
                self.assertEqual(self.shown()[0], "P:One word two")
        expect(self.page.locator("#toast")).to_contain_text("Yours is kept")

    @unittest.skipIf(BROWSER == "firefox", "Firefox can't stand in for a phone")
    def test_on_a_phone(self):
        self.context.close()
        self.start(viewport={"width": 360, "height": 740}, is_mobile=True, has_touch=True)
        self.write("The first cat\n\n" + LONG + "cat\n")
        self.page.locator("#moreBtn").tap()                       # (a phone has no Ctrl+F)
        self.page.locator(".menu .menu-item", has_text="Find and replace").tap()
        expect(self.page.locator("#findInput")).to_be_focused()
        self.page.locator("#findInput").fill("cat")
        self.page.locator("#replInput").fill("dog")
        self.count("1 of 2")
        bar, p = self.page.locator("#find").bounding_box(), self.page.locator("#visual > p").first.bounding_box()
        self.assertTrue(bar["x"] >= 0 and bar["x"] + bar["width"] <= 360, bar)
        self.assertGreaterEqual(p["y"], bar["y"] + bar["height"])         # the first line isn't behind the bar
        self.page.locator("#replAll").tap()
        self.assertEqual(self.md().count("dog"), 2)
        self.page.evaluate("mdBack()")
        expect(self.page.locator("#find")).to_be_hidden()
        self.assertLessEqual(self.page.evaluate("document.querySelector('#visualPane').scrollWidth"), 360)


if __name__ == "__main__":
    unittest.main()
