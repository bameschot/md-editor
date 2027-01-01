"""What a screen reader is told of the lists of suggestions, in both views: which entry is chosen, and how many there are.

The keyboard stays in the text, so the text names the chosen entry (aria-activedescendant)."""
import unittest

from app.tests.test_visual_view import BROWSER, VisualPage

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = sync_playwright = None

D = "x\n\n```mermaid\nflowchart LR\n  ship --> live\n```\n"
# The field with the keyboard: the name of the entry it says is chosen, and that of the one shown as chosen.
CHOSEN = """() => { const f = document.activeElement, id = f.getAttribute('aria-activedescendant'), list = document.getElementById(f.getAttribute('aria-controls') || '-');
  if (!id && !list) return null;
  const at = document.getElementById(id), name = e => e && (e.getAttribute('aria-label') || e.textContent);
  return { said: name(at), shown: name(list.querySelector('[aria-selected="true"]')), inList: list.contains(at), role: list.getAttribute('role'), name: !!list.getAttribute('aria-label'),
    visible: !!list.getClientRects().length, ids: new Set([...document.querySelectorAll('[id]')].map(e => e.id)).size === document.querySelectorAll('[id]').length }; }"""


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class SuggestionsSaidTest(VisualPage, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.page.set_default_timeout(10000)

    @property
    def said(self):
        return self.page.locator("#listSaid")

    def chosen(self, want):
        for _ in range(40):
            got = self.page.evaluate(CHOSEN)
            if got and got["said"] == want:
                break
            self.page.wait_for_timeout(25)
        self.assertEqual(got, {"said": want, "shown": want, "inList": True, "role": "listbox", "name": True, "visible": True, "ids": True})

    def nothing(self):
        for _ in range(40):
            if self.page.evaluate(CHOSEN) is None:
                return
            self.page.wait_for_timeout(25)
        self.fail(self.page.evaluate(CHOSEN))

    def in_markdown(self, text):
        self.view("edit")
        self.page.locator("#editor").fill(text)
        self.page.locator("#editor").press("ControlOrMeta+End")

    def in_box(self):
        self.write(D)
        self.page.locator("#visual .mmd").first.click()
        area = self.page.locator(".v-part textarea")
        expect(area).to_be_visible()
        area.press("ControlOrMeta+End")
        self.type("\n")

    def test_in_a_diagram_in_both_views(self):
        for name, start in (("Markdown", lambda: self.in_markdown(D[:-4])), ("box", self.in_box)):
            with self.subTest(name):
                start()
                self.nothing()
                self.type("s")
                self.chosen("subgraph, group … end")
                expect(self.said).to_contain_text("3 suggestions")
                self.keys("ArrowDown")
                self.chosen("style, style one item")
                self.keys("ArrowDown")
                self.chosen("ship, node")
                self.keys("Backspace")
                self.type("su")                                           # (a shorter list)
                self.chosen("subgraph, group … end")
                expect(self.said).to_contain_text("1 suggestion")
                self.keys("Escape")
                self.nothing()
                expect(self.said).to_have_text("")

    def test_arrows_and_colours_by_what_they_are(self):
        self.in_box()
        self.type("ship -")
        self.assertRegex(self.page.evaluate(CHOSEN)["said"], r"^[a-z ]+, -")
        self.keys("Escape", "Backspace")
        for _ in range(5):
            self.keys("Backspace")
        self.type("style ship ")
        self.keys("Control+Space")
        self.chosen("blue tint, fill:#3b82f626,stroke:#3b82f6")

    def test_commands_and_pages(self):
        self.in_markdown("# One\n\n## Two\n\n")
        self.type("/tab")
        self.chosen("Table, 3 columns × 2 rows")
        self.keys("ArrowDown")
        self.chosen("Table of contents, [TOC]")
        self.keys("Escape")
        self.nothing()
        for _ in range(4):
            self.keys("Backspace")
        self.page.wait_for_timeout(600)                                   # (the page's headings are known once typing pauses)
        self.type("[[#two")
        self.chosen("Two, heading level 2")
        self.keys("Enter")
        self.nothing()
        self.type(" [[new page")
        self.chosen("Link to new “new page”, creates it when you follow the link")
        self.write("a\n")                                                 # the Visual view's own lists
        self.caret("a", 1)
        self.keys("Enter")
        self.type("/tab")
        for _ in range(2):
            self.page.wait_for_timeout(100)
            now = self.page.evaluate(CHOSEN)
            self.assertEqual((now["said"], now["inList"], now["ids"]), (now["shown"], True, True))
            self.assertIn("able", now["said"])
            self.keys("ArrowUp")
        expect(self.said).to_contain_text("suggestion")
        self.keys("Escape")
        self.nothing()

    def test_another_first_entry_has_another_id(self):
        """A screen reader only reads a chosen entry out when the id the field names changes."""
        at = lambda: self.page.evaluate("document.activeElement.getAttribute('aria-activedescendant')")
        self.in_markdown(D[:-4])
        self.type("s")
        self.chosen("subgraph, group … end")
        first = at()
        self.type("t")
        self.chosen("style, style one item")
        self.assertNotEqual(at(), first)
        second = at()
        self.type("y")                                                    # (the same one: not read out again)
        self.chosen("style, style one item")
        self.assertEqual(at(), second)

    def test_how_many_and_the_keys(self):
        self.in_markdown(D[:-4])
        self.type("s")
        expect(self.said).to_have_text("3 suggestions. Up and Down to choose, Tab or Enter to take one, Escape to close.")
        self.keys("Escape", "Control+Space")                              # (the keys are told once)
        expect(self.said).to_have_text("3 suggestions")
        self.keys("Escape", "Shift+Home", "Control+Space")
        expect(self.said).to_have_text("No suggestions here")

    def test_typing_isnt_talked_over(self):
        self.in_markdown(D[:-4])
        self.page.evaluate("() => { window.told = []; new MutationObserver(() => { const t = document.querySelector('#listSaid').textContent; if (t) told.push(t); }).observe(document.querySelector('#listSaid'), { childList: true }); }")
        self.page.keyboard.type("subgraph", delay=40)
        self.page.wait_for_timeout(900)
        self.assertLessEqual(len(self.page.evaluate("told")), 1)

    @unittest.skipIf(BROWSER != "chromium", "asks Chromium what it hands to screen readers")
    def test_what_the_browser_hands_over(self):
        self.in_box()
        self.type("s")
        self.keys("ArrowDown")
        tree = self.context.new_cdp_session(self.page).send("Accessibility.getFullAXTree")["nodes"]
        of = lambda n, k: next((p["value"] for p in n.get("properties", []) if p["name"] == k), {})
        field = next(n for n in tree if of(n, "focused").get("value") and of(n, "activedescendant"))
        at = of(field, "activedescendant")["relatedNodes"][0]["backendDOMNodeId"]
        option = next(n for n in tree if n.get("backendDOMNodeId") == at)
        self.assertEqual((option["role"]["value"], option["name"]["value"]), ("option", "style, style one item"))
        self.assertEqual(of(field, "autocomplete").get("value"), "list")


if __name__ == "__main__":
    unittest.main()
