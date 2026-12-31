"""The Visual view with the keyboard alone and for screen readers, and pages made to do harm: that nothing
in them runs, that no other site is asked for anything, and that odd and huge ones can be opened, typed in and undone."""

import random
import time
import unittest

from app.tests.test_visual_view import BROWSER, HOSTILE, VisualPage, expect, sync_playwright

PARTS = "one\n\n---\n\n```mermaid\nflowchart LR\n  a --> b\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n![[None]]\n\nend\n"
EVIL = "https://evil.test/"
# What a page must never hold, wherever it came from.
SCAN = r"""() => {
  const bad = [];
  for (const e of document.querySelectorAll('#visual *, #preview *, .v-part *, #visualDetails *')) {
    if (/^(script|iframe|object|embed|base|link|meta|style|form)$/i.test(e.localName) && !(e.localName === 'style' && e.closest('svg'))) bad.push(e.outerHTML.slice(0, 200));
    for (const a of e.attributes) {
      if (/^on/i.test(a.name) || a.name === 'srcdoc') bad.push(a.name + '=' + a.value.slice(0, 80));
      if (/^(href|src|xlink:href|action|formaction)$/i.test(a.name) && /^\s*(javascript|vbscript|data:text)/i.test(a.value)) bad.push(a.name + '=' + a.value.slice(0, 80));
    }
  }
  return bad;
}"""


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class VisualReleaseTest(VisualPage, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.page.set_default_timeout(10000)
        self.asked = []
        self.page.on("request", lambda r: self.asked.append(r.url) if "evil.test" in r.url else None)

    def tearDown(self):
        self.assertEqual(self.asked, [])
        super().tearDown()

    def picked(self, want):
        """What is selected whole, by the class or name of its element."""
        expect(self.page.locator("#visual .v-picked")).to_have_count(1 if want else 0)
        if want:
            expect(self.page.locator(f"#visual {want}.v-picked")).to_have_count(1)

    # ---------- the keyboard ----------
    def test_the_arrows_stop_at_parts(self):
        self.write(PARTS)
        self.caret("one", 3)
        self.keys("ArrowDown")
        self.picked("hr")
        expect(self.page.locator("#visualSaid")).to_have_text("Divider selected. Delete removes it.")
        self.keys("ArrowRight")
        self.picked(".mmd")
        self.assertRegex(self.page.locator("#visualSaid").inner_text(), r"^Diagram selected\. \S+ opens its source\. Delete removes it\.$")
        self.keys("ArrowDown")
        self.picked(None)
        expect(self.page.locator("#visualSaid")).to_have_text("")
        self.keys("ArrowDown", "ArrowDown")
        self.picked(".embed")
        self.keys("ArrowDown")
        self.type("x")
        self.keys("Home", "ArrowUp")
        self.picked(".embed")
        self.keys("ArrowLeft")
        self.type("y")
        self.same(PARTS.replace("2 |", "2y |").replace("end", "xend"))

    def test_the_arrows_in_a_table(self):
        self.write(PARTS)
        self.caret("b", 1)
        self.keys("ArrowDown")
        self.type("x")                                            # the same column
        self.keys("ArrowUp")
        self.type("y")
        self.same(PARTS.replace("| a | b |", "| a | by |").replace("| 2 |", "| 2x |"))
        self.keys("ArrowUp")
        self.picked(".mmd")

    def test_the_arrows_inside_a_long_paragraph(self):
        text = "word " * 120
        self.write(f"{text.strip()} last\n\n---\n\nend\n")
        self.caret("word", 0)
        self.keys("ArrowDown")                                    # (only to its next line)
        self.picked(None)
        self.type("Q")
        self.assertRegex(self.md(), r"^(?:word )+\w*Q")
        self.keys("End", "Shift+ArrowDown")
        self.picked(None)

    def test_a_diagram_without_a_mouse(self):
        self.write(PARTS)
        self.caret("one", 3)
        self.keys("ArrowDown", "ArrowDown")
        self.picked(".mmd")
        self.keys("ControlOrMeta+Enter")
        area = self.page.locator(".v-part textarea")
        expect(area).to_be_focused()
        self.keys("ControlOrMeta+a")
        self.type("flowchart LR\nx --> y")
        self.keys("Escape")
        self.picked(".mmd")
        self.same(PARTS.replace("  a --> b", "x --> y"))
        self.keys("Enter")
        self.type("below")
        self.same(PARTS.replace("  a --> b\n```\n", "x --> y\n```\n\nbelow\n"))
        self.keys("Home", "ArrowUp", "Delete")
        self.same(PARTS.replace("```mermaid\nflowchart LR\n  a --> b\n```\n", "below\n"))

    @unittest.skipIf(BROWSER == "webkit", "Tab skips buttons there, by a setting of Safari's own")
    def test_the_bars_without_a_mouse(self):
        self.write("See [l](a.md) x\n\n" + PARTS)
        self.caret("1", 1)
        self.keys("Escape", "Tab")
        expect(self.page.locator('#visualTable [data-table="row"]')).to_be_focused()
        self.keys("Enter", "ArrowDown", "Enter")                  # Insert row below
        self.assertIn("| 1 | 2 |\n|   |   |\n", self.md())
        expect(self.page.locator("#visual")).to_be_focused()
        self.keys("Escape", "Tab", "Tab")
        expect(self.page.locator('#visualTable [data-table="col"]')).to_be_focused()
        self.keys("Escape")
        expect(self.page.locator("#visual")).to_be_focused()
        self.caret("l", 1)
        self.keys("Escape", "Tab")
        expect(self.page.locator('#visualLink [data-link="open"]')).to_be_focused()
        self.keys("Tab", "Enter")
        expect(self.page.locator("#linkHref")).to_be_focused()
        self.page.locator("#linkHref").fill("b.md")
        self.keys("Enter")
        expect(self.page.locator("#linkDialog")).to_be_hidden()
        self.page.wait_for_timeout(100)
        self.assertIn("See [l](b.md) x", self.md())
        # The buttons of a diagram are passed, not a trap.
        self.caret("one", 3)
        self.keys("Escape")
        for _ in range(12):
            self.keys("Tab")
            if self.page.evaluate("!document.querySelector('#visual').contains(document.activeElement)"):
                break
        else:
            self.fail("Tab never left the page")

    def test_named_and_described(self):
        self.write("---\ntitle: T\n---\n" + PARTS + "\n```js\nx\n```\n\n- [ ] t\n")
        self.page.locator(".v-details-head").click()
        self.page.locator("#visual .mmd-canvas").click()
        expect(self.page.locator(".v-part textarea")).to_be_visible()
        got = self.page.evaluate("""() => { const v = document.querySelector('#visual'), say = document.getElementById(v.getAttribute('aria-describedby'));
          return { role: v.getAttribute('role'), name: v.getAttribute('aria-label'), says: say.textContent,
            unnamed: [...document.querySelectorAll('#visualPane button, #visualPane input, #visualPane textarea, #visualPane [role=img]')]
              .filter(x => x.checkVisibility() && !(x.getAttribute('aria-label') || x.textContent.trim() || x.title || (x.labels && x.labels.length))).map(x => x.outerHTML.slice(0, 120)) }; }""")
        self.assertEqual((got["role"], got["name"], got["unnamed"]), ("textbox", "Document", []))
        self.assertIn("Escape, then Tab", got["says"])

    # ---------- pages made to do harm ----------
    def test_nothing_from_other_sites(self):
        self.write(f'![p]({EVIL}a.png) x\n\n![[{EVIL}b.png]]\n\n<img src={EVIL}c.png>\n\n```mermaid\nflowchart LR\n a["<img src={EVIL}d.png>"]-->b\n style a fill:url({EVIL}e)\n```\n\nend\n')
        self.caret("end", 3)
        self.type(f" ![q]({EVIL}f.png) ")                         # typed, it becomes a picture: still not fetched
        self.keys("Enter")
        self.page.wait_for_timeout(300)
        self.assertEqual(self.page.evaluate(SCAN), [])

    def test_hostile_pages_at_random(self):
        r = random.Random(7)
        bits = [HOSTILE, "<script>window.__pwned=1</script>", "[a](javascript:window.__pwned=1)", "[b](java\\script\\:window.__pwned=1)", "<javascript:window.__pwned=1>", "![i](javascript:window.__pwned=1)",
                f"![r]({EVIL}x.png)", "[[" + HOSTILE + "]]", "[[x|" + HOSTILE + "]]", "![[" + HOSTILE + "]]", "[^1]", "`" + HOSTILE + "`", "#tag" + HOSTILE, "**b", "*", "__proto__", "[constructor]", "[^__proto__]",
                "<svg onload=window.__pwned=1>", '" onfocus="window.__pwned=1" autofocus="', "&lt;img src=x onerror=window.__pwned=1&gt;", "\u202e", "\ufeff", "\u200d", "|", "\\", "word"]
        heads = ["", "", "# ", "- ", "- [ ] ", "1. ", "> ", "> [!TIP] ", "> [!" + "TIP]- ", ": ", "|a|b|\n|-|-|\n|", "    "]
        for k in range(40):
            md = "".join(r.choice(heads) + " ".join(r.choice(bits) for _ in range(r.randint(1, 4))) + r.choice(["\n", "\n\n"]) for _ in range(r.randint(2, 7)))
            lang = r.choice(["js", "mermaid", '"><img src=x onerror=window.__pwned=1>'])
            md += f"\n```{lang}\nflowchart LR\n a[{r.choice(bits)}] --> b\n click a \"javascript:window.__pwned=1\"\n```\n\n[^1]: {r.choice(bits)}\n[constructor]: javascript:window.__pwned=1\n\nEnd\n"
            with self.subTest(k=k, md=md):
                self.write(md)
                was = self.md()
                self.caret("End", 3)
                self.type("x")
                self.assertEqual(self.md(), was[:-1] + "x\n")     # only what was typed
                self.assertEqual(self.page.evaluate(SCAN), [])
                self.keys("ControlOrMeta+z")
                self.assertEqual(self.md(), was)
        self.view("split")

    def test_extreme_pages(self):
        pages = {
            "stars": "*" * 20000, "bold": "**a " * 4000, "brackets": "[" * 4000, "links": "[a](" * 4000, "pictures": "![a](" * 3000, "wiki": "[[a|" * 3000,
            "ticks": "".join("`" * (k % 50 + 1) + " " for k in range(3000)), "quotes": ">" * 3000 + " x", "lists": "- " * 2000 + "x", "steps": "\n".join("  " * k + "- a" for k in range(200)),
            "columns": "|" + "a|" * 1000 + "\n|" + "-|" * 1000 + "\n|" + "b|" * 1000, "rows": "|a|b|\n|-|-|\n" + "|1|2|\n" * 2000, "line": "word " * 30000,
            "notes": "".join(f"[^{k}] " for k in range(500)) + "\n\n" + "\n".join(f"[^{k}]: n" for k in range(500)), "round": "[^1]\n\n[^1]: a [^1] [^2]\n[^2]: b [^1]", "nul": "a\u0000b\u0002c",
        }
        for name, md in pages.items():
            with self.subTest(name):
                began = time.monotonic()
                self.view("edit")                                 # (fill() takes seconds for thousands of lines, in any text box)
                self.page.locator("#editor").evaluate("(e, s) => { e.value = s; e.dispatchEvent(new InputEvent('input', { inputType: 'insertText' })); }", f"Top\n\n{md}\n\nBottom\n")
                self.view("visual")
                was = self.md()
                self.keys("ControlOrMeta+Home", "End")
                self.type("q")
                self.assertEqual(self.md(), "Topq" + was[3:])
                self.keys("ControlOrMeta+z")
                self.assertEqual(self.md(), was)
                self.assertLess(time.monotonic() - began, 15)

    # ---------- what the documentation says ----------
    def test_typed_markdown_as_documented(self):
        for typed, want in [(["# ", "t"], "# t"), (["###### ", "t"], "###### t"), (["- ", "t"], "- t"), (["1. ", "t"], "1. t"), (["[] ", "t"], "- [ ] t"), (["> ", "t"], "> t"),
                            (["> [!tip] ", "t"], "> [!TIP]\n> t"), (["```js", "\n", "t"], "```js\nt\n```"), (["---", "\n", "t"], "---\n\nt"),
                            (["**bold**"], "**bold**"), (["*italic*"], "*italic*"), (["~~struck~~"], "~~struck~~"), (["==marked=="], "==marked=="), (["`code`"], "`code`")]:
            with self.subTest(typed=typed):
                self.write("a\n\nb\n")
                self.caret("b", 1)
                self.keys("Backspace")
                for x in typed:
                    self.keys("Enter") if x == "\n" else self.type(x)
                self.assertEqual(self.md().strip().removeprefix("a").strip(), want)
        self.assertEqual(self.page.locator("#visual code").count(), 1)

    def test_tables_as_documented(self):
        self.write("| a | b |\n|---|---|\n| 1 | 2 |\n")
        self.caret("2", 1)
        self.keys("Tab")
        self.type("x")
        self.same("| a | b |\n|---|---|\n| 1 | 2 |\n| x |   |\n")
        self.keys("Enter")
        self.type("y")
        self.same("| a | b |\n|---|---|\n| 1 | 2 |\n| x |   |\n| y |   |\n")
        self.keys("ControlOrMeta+Enter")
        self.type("below")
        self.assertTrue(self.md().endswith("|\n\nbelow\n"), self.md())


if __name__ == "__main__":
    unittest.main()
