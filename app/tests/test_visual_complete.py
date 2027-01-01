"""Suggestions and closing pairs in the box with a diagram's source, in the Visual view: what the Markdown view
gives at the same spot, and what is the box's own (its keys, clicks, Undo, where the list is)."""
import re
import unittest

from app.tests.test_visual_view import BROWSER, VisualPage

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = sync_playwright = None

SPACE = "Control+Space"
# A diagram with the caret at §, and what is done there: text to type, or [keys].
FLOW = "flowchart LR\n  ship[Ship it] --> test{Ok?}\n  classDef hot fill:#f00\n  §\n  test -- yes --> live\n"
SEQUENCE = "sequenceDiagram\n  participant Ann\n  actor Bo\n  Ann->>Bo: hi\n  §\n"
STATE = "stateDiagram-v2\n  [*] --> Idle\n  Idle --> Busy: go\n  §\n"
CLASS = "classDiagram\n  class Animal {\n    +String name\n  }\n  Animal <|-- Duck\n  §\n"
ER = "erDiagram\n  CUSTOMER ||--o{ ORDER : places\n  §\n"
SPOTS = (
    ("§", [["s"], ["fl", ["Tab"], [SPACE], ["ArrowDown", "Enter"]], ["---"], ["%%"]]),
    (FLOW, [[[SPACE]], ["su", ["Enter"], "x"], ["di", ["Tab", "ArrowDown", "Tab"]], ["ship -", ["Enter"]], ["new[", ["Tab"]], ["new{"], ["new@{", ["Tab"]],
            ["ship:::", ["Tab"]], ["style ship fill:", [SPACE]], ["linkStyle 0 ", [SPACE]], ["sub", ["Shift+Enter"]], ["sub", ["Backspace"]], ["sub", ["ArrowLeft"]],
            ['a["'], ["a(", ["Backspace"]], ["a()"], ["ship", ["Shift+ArrowLeft"], "("]]),
    (SEQUENCE, [["A", ["Tab"]], ["Ann-", ["Tab", "Tab"]], ["No", ["Tab", "Tab"]], ["al", ["Enter"]], ["rect ", ["Tab"]], ["participant C@{"]]),
    (STATE, [[[SPACE]], ["Idle -", ["Enter"]], ["sta", ["Enter"]], ["note right of ", [SPACE]]]),
    (CLASS, [["Animal <", ["Tab"]], ["Duck : +", [SPACE, "Tab"]], ["namesp", ["Enter"]], ["<<", [SPACE]]]),
    (ER, [["CUSTOMER |", ["Tab"]], ["CUSTOMER one or more to ", [SPACE]], ["ITEM {\nstring id ", [SPACE]]]),
    ("pie title Pets\n  §\n", [["s"], ['"Cats"']]),
)
BEFORE, AFTER = "x\n\n```mermaid\n", "\n```\n\nend\n"
# The text, the selection in it and the list: its entries, the chosen one marked.
SEEN = """s => { const e = document.querySelector(s), m = document.querySelector('.mc-pop');
  return [e.value, e.selectionStart, e.selectionEnd, !m.getClientRects().length ? null : [...m.querySelectorAll('.mc-item')].map(b => (b.getAttribute('aria-selected') === 'true' ? '>' : '') + b.innerText.replace(/\\s+/g, ' '))]; }"""
# Where the list is: the line of the caret (top, bottom), the list's edges, and those of what is in sight.
WHERE = """() => { const r = e => e.getBoundingClientRect(), a = document.querySelector('.v-part textarea'), p = r(document.querySelector('.mc-pop')), v = r(document.querySelector('#visualPane')), c = getComputedStyle(a);
  const lh = parseFloat(c.lineHeight), y = r(a).top + 1 + parseFloat(c.paddingTop) - a.scrollTop + lh * (a.value.slice(0, a.selectionStart).split('\\n').length - 1);
  return { top: y, bottom: y + lh, list: [p.left, p.top, p.right, p.bottom], sight: [v.left, v.top, v.right, v.bottom] }; }"""


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class DiagramBoxTest(VisualPage, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.page.set_default_timeout(10000)

    @property
    def pop(self):
        return self.page.locator(".mc-pop")

    @property
    def area(self):
        return self.page.locator(".v-part textarea")

    def options(self):
        return self.pop.locator("[role=option]")

    def box(self, src, before=BEFORE, after=AFTER):
        """The diagram's box open, the caret at § of its source."""
        self.write(before + src + after)
        self.page.locator("#visual .mmd").first.click()
        expect(self.area).to_be_visible()
        self.to_mark(".v-part textarea")

    def to_mark(self, field):
        self.page.evaluate("s => { const e = document.querySelector(s), i = e.value.indexOf('§'); e.focus(); e.setSelectionRange(i, i + 1); }", field)
        self.keys("Delete")

    def do(self, steps):
        for s in steps:
            self.type(s) if isinstance(s, str) else self.keys(*s)
        self.page.wait_for_timeout(15)

    def test_as_in_the_markdown_view(self):
        for src, runs in SPOTS:
            for steps in runs:
                with self.subTest(src.split("\n")[0], steps=steps):
                    self.view("edit")
                    self.page.locator("#editor").fill(BEFORE + src + AFTER)
                    self.to_mark("#editor")
                    self.do(steps)
                    self.page.wait_for_timeout(40)                        # (an arrow key closes the list a moment later)
                    text, a, b, want = self.page.evaluate(SEEN, "#editor")
                    self.box(src)
                    self.do(steps)
                    want = [text[len(BEFORE):-len(AFTER)], a - len(BEFORE), b - len(BEFORE), want]
                    for _ in range(20):
                        if (got := self.page.evaluate(SEEN, ".v-part textarea")) == want:
                            break
                        self.page.wait_for_timeout(25)
                    self.assertEqual(got, want)
                    self.same(text)                                       # (and the page has it)
                    self.view("edit")

    def test_escape_and_clicks(self):
        self.box(FLOW)
        self.type("di")
        expect(self.pop).to_be_visible()
        self.keys("Escape")                                               # the list only
        expect(self.pop).to_be_hidden()
        expect(self.area).to_be_focused()
        self.keys("Backspace", "Backspace")
        self.type("di")
        self.options().first.click()                                      # what follows is offered at once
        expect(self.options().first).to_contain_text("TB")
        expect(self.area).to_be_focused()
        self.options().filter(has_text=re.compile("^BT")).click()
        self.assertIn("\n  direction BT\n", self.md())
        expect(self.pop).to_be_hidden()
        self.type(" ")
        self.keys(SPACE, "Escape", "Escape")
        expect(self.area).to_be_hidden()
        self.box(FLOW)
        self.type("st")
        self.page.locator(".v-part [data-part=done]").click()             # closed with the list open
        expect(self.pop).to_be_hidden()
        self.view("edit")                                                 # and the list is the Markdown view's again
        self.page.locator("#editor").fill("")
        self.type("/tab")
        expect(self.options().first).to_contain_text("Table")
        self.keys("Enter")
        self.assertIn("| Column 1", self.md())

    def test_undo(self):
        src = "flowchart LR\n  a --> b\n  §\n"
        self.box(src)
        self.type("sub")
        self.keys("Enter")
        self.type("Mine")
        self.assertIn("subgraph Mine", self.md())
        self.keys("Escape", "ControlOrMeta+z")                            # all that was done in the box is one step
        if self.area.is_visible():
            self.keys("Escape")
        self.same(BEFORE + src + AFTER)

    def test_undo_in_the_box(self):
        self.box("flowchart LR\n  a --> b\n  §\n")
        self.type("dir")
        self.keys("Enter")
        self.assertIn("\n  direction ", self.area.input_value())
        self.keys("Escape", "ControlOrMeta+z")
        self.assertNotIn("direction", self.area.input_value())
        self.same(BEFORE + self.area.input_value() + AFTER)

    def test_in_a_list_and_a_quote(self):
        for before, pre in (("- a\n\n  ```mermaid\n", "  "), ("> x\n>\n> ```mermaid\n", "> ")):
            with self.subTest(before):
                self.box("\n".join(x if i == 0 else pre + x for i, x in enumerate("flowchart LR\n  a --> b\n  §".split("\n"))), before + pre, "\n" + pre + "```\n")
                self.type("sub")
                self.keys("Enter")
                self.type("g")
                self.assertIn(f"\n{pre}  subgraph g\n", self.md())
                self.assertIn(f"\n{pre}  end\n{pre}```", self.md())

    def test_no_pairs_when_they_are_off_nor_in_other_boxes(self):
        self.box(FLOW)
        self.type("n(")
        self.assertIn("\n  n()\n", self.md())
        self.keys("Escape")
        self.page.locator("#moreBtn").click()
        self.page.locator(".menu .menu-item", has_text="Auto-close brackets: on").click()
        self.box(FLOW)
        self.type("n(")
        self.assertIn("\n  n(\n", self.md())
        self.keys("Escape")
        self.write("x[^1]\n\n[^1]: note\n")
        self.page.locator("#visual .fnref").first.click()
        expect(self.area).to_be_visible()
        self.keys("End")
        self.type(" (/")
        self.keys(SPACE)
        self.assertIn("note (/", self.md())
        self.assertNotIn("(/)", self.md())
        expect(self.pop).to_be_hidden()

    def test_where_the_list_is(self):
        long = "flowchart TD\n" + "".join(f"  n{i} --> n{i + 1}\n" for i in range(30))
        for size in ((1200, 800), (1200, 420), (390, 780), (844, 390)):
            for name, src, before in (("short", "flowchart LR\n  a --> b\n  §\n", BEFORE), ("long", long + "  §\n", "text\n\n" * 20 + BEFORE), ("wide", "flowchart LR\n  alpha[" + "wide " * 60 + "] --> §\n", BEFORE)):
                with self.subTest(name, size=size):
                    self.page.set_viewport_size({"width": size[0], "height": size[1]})
                    self.box(src, before)
                    self.type("n" if name == "long" else "al" if name == "wide" else "s")
                    expect(self.pop).to_be_visible()
                    self.page.wait_for_timeout(120)                       # (the page scrolls with what is typed)
                    w = self.page.evaluate(WHERE)
                    left, top, right, bottom = w["list"]
                    self.assertTrue(left >= w["sight"][0] and right <= w["sight"][2] and top >= w["sight"][1] - 1 and bottom <= w["sight"][3] + 1, w)
                    self.assertTrue(0 <= top - w["bottom"] < 9 or 0 <= w["top"] - bottom < 9, w)      # right under or above its line
                    self.assertGreater(bottom - top, 30)
                    self.view("edit")

    def in_place(self):
        """The list is beside its line, and in sight."""
        self.page.wait_for_timeout(100)
        w = self.page.evaluate(WHERE)
        _, top, _, bottom = w["list"]
        self.assertTrue(top >= w["sight"][1] - 1 and bottom <= w["sight"][3] + 1, w)
        self.assertTrue(0 <= top - w["bottom"] < 9 or 0 <= w["top"] - bottom < 9, w)

    def test_the_list_goes_along(self):
        self.box(FLOW, "para " * 20 + "\n\n" + ("word " * 30 + "\n\n") * 220 + BEFORE)      # so long that the page follows a moment later
        self.type("x[y]")
        self.keys("Enter")
        self.type("s")
        self.in_place()
        self.page.wait_for_timeout(500)                                   # the diagram above it grew
        self.in_place()
        self.box(FLOW)
        self.type("s")
        for height in (480, 700):                                         # as when a phone's keyboard comes and goes
            self.page.set_viewport_size({"width": 1200, "height": height})
            self.in_place()
        self.box(FLOW, "text\n\n" * 30 + BEFORE, AFTER + "text\n\n" * 30)
        self.type("s")
        self.in_place()
        self.page.evaluate("() => { const p = document.querySelector('#visualPane'); p.scrollTop += 60; }")
        self.in_place()
        self.page.evaluate("() => { const p = document.querySelector('#visualPane'); p.scrollTop = 0; }")      # out of sight
        expect(self.pop).to_be_hidden()

    def test_the_box_makes_its_own_room(self):
        """Made higher, by its handle or by a line, the box still covers nothing, and no size is changed while sizes are watched."""
        self.page.evaluate("() => { window.loops = 0; addEventListener('error', e => { if (/ResizeObserver/.test(e.message)) loops++; }); }")
        covers = """() => { const b = document.querySelector('.v-part').getBoundingClientRect(), d = document.querySelector('#visual .v-open');
          return b.top - d.getBoundingClientRect().bottom > 0 && b.bottom < d.nextElementSibling.getBoundingClientRect().top; }"""
        for before in (BEFORE, ("word " * 30 + "\n\n") * 220 + BEFORE):
            self.box(FLOW, before, AFTER + "text\n\n" * 9)
            for n in range(5):
                self.type(f"k{n}")
                self.keys("Escape") if self.pop.is_visible() else None
                self.keys("Enter")
                self.assertTrue(self.page.evaluate(covers), n)
            self.area.evaluate("e => { e.style.height = '330px'; }")
            # (the browser tells of the new size when it draws, which on a busy machine takes more than a moment)
            for _ in range(100):
                if self.page.evaluate(covers):
                    break
                self.page.wait_for_timeout(50)
            self.page.wait_for_timeout(100)
            self.assertTrue(self.page.evaluate(covers), "and it stays so")
            self.area.evaluate("e => { e.style.height = ''; }")
            self.view("edit")
        self.assertEqual(self.page.evaluate("loops"), 0)

    def test_asking_where_there_is_nothing(self):
        self.box(FLOW)
        for key in ("Alt+Escape", SPACE):
            self.keys("Shift+Home", key)                                  # (with text selected)
            expect(self.pop).to_be_hidden()
            expect(self.area).to_be_focused()

    def test_scrolling_the_source(self):
        self.box("flowchart TD\n" + "".join(f"  n{i} --> n{i + 1}\n" for i in range(40)) + "  §\n")
        self.type("n")
        expect(self.pop).to_be_visible()
        self.area.evaluate("e => { e.scrollTop = 0; }")
        expect(self.pop).to_be_hidden()

    @unittest.skipIf(BROWSER != "chromium", "needs Chromium's input method controls")
    def test_with_the_keyboard_of_a_phone(self):
        """It composes: the word at the caret is handed over anew with every letter, and is only then written."""
        self.context.close()
        self.start(viewport={"width": 390, "height": 780}, has_touch=True, is_mobile=True)
        ime = self.context.new_cdp_session(self.page)
        self.box("flowchart LR\n  a --> b\n  §\n")
        for field in (".v-part textarea", "#editor"):
            with self.subTest(field):
                if field == "#editor":
                    self.view("edit")
                    self.page.locator("#editor").fill(BEFORE + "flowchart LR\n  a --> b\n  §\n" + AFTER)
                    self.to_mark("#editor")
                for k in (1, 2, 3):
                    ime.send("Input.imeSetComposition", {"text": "sub"[:k], "selectionStart": k, "selectionEnd": k})
                expect(self.options().first).to_contain_text("subgraph")
                self.options().first.tap()
                self.page.wait_for_timeout(50)
                self.assertIn("\n  subgraph ", self.md())
                self.assertIn("\n  end\n", self.md())
                self.assertNotIn("subsub", self.md())


if __name__ == "__main__":
    unittest.main()
