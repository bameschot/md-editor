"""What the Visual view shows but doesn't let one type in: diagrams, embedded pages, definition lists and
footnotes, whose source opens under them, and the page's front matter as fields.

Cases as in test_visual_blocks.py. DE_BROWSER runs it in firefox or webkit.

    .venv-test/bin/python -m unittest app.tests.test_visual_parts
"""

import unittest

from app.server import mdindex
from app.tests.test_visual_blocks import UNDO, Cases
from app.tests.test_visual_view import BROWSER, HOSTILE, expect, sync_playwright

D = "x\n\n```mermaid\nflowchart TD\n  A --> B\n```\n\nend\n"
DL = "x\n\nTerm\n: What\n\nend\n"
N = "One[^a] two.\n\n[^a]: The note\n\nend\n"
FM = "---\n# c\ntitle: Old # n\nTags: [a, b]\nweird:\n  k: v\nstatus: 'draft'\nreview: 2026-01-02\n---\n\n# H\n\ntext\n"


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class VisualPartsTest(Cases, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.page.set_default_timeout(10000)

    @property
    def box(self):
        return self.page.locator(".v-part")

    @property
    def area(self):
        return self.box.locator("textarea")

    def do(self, step):
        """Also: ("open", selector, new source), ("add", text at the end of the open source), ("part", its button)."""
        kind, *a = step
        if kind == "open":
            self.page.locator(f"#visual {a[0]}").first.click()
            expect(self.box).to_be_visible()
            if len(a) > 1:
                self.box.locator("textarea:visible, input:visible").fill(a[1])
        elif kind == "add":
            self.area.press("ControlOrMeta+End")
            self.page.keyboard.type(a[0])
        elif kind == "part":
            self.box.locator(f'[data-part="{a[0]}"]').click()
        else:
            super().do(step)

    # ---------- diagrams ----------
    def test_a_diagram(self):
        done = ("keys", "Escape")
        self.cases(
            ("typed in", D, [("open", ".mmd"), ("add", "\nB --> C"), done], D.replace("B\n", "B\n  B --> C\n", 1)),
            ("and on after it", D, [("open", ".mmd"), ("add", "C"), done, ("type", "y")], D.replace("--> B\n```\n", "--> BC\n```\n\ny\n")),
            ("done", D, [("open", ".mmd", "pie"), ("part", "done")], "x\n\n```mermaid\npie\n```\n\nend\n"),
            ("a click elsewhere", D, [("open", ".mmd", "pie"), ("click", "p"), ("type", "y")], "xy\n\n```mermaid\npie\n```\n\nend\n"),
            ("in a list and a quote", "- a\n\n  > ```mermaid\n  > pie\n  > ```\n- b\n", [("open", ".mmd"), ("add", '\n\n"b" : 2'), done], '- a\n\n  > ```mermaid\n  > pie\n  >\n  > "b" : 2\n  > ```\n- b\n'),
            ("on an item's first line", "1. ~~~mermaid\n   pie\n   ~~~\n", [("open", ".mmd", 'pie\n"a" : 1'), done], '1. ~~~mermaid\n   pie\n   "a" : 1\n   ~~~\n'),
            ("a fence in it", D, [("open", ".mmd", "```"), done], "x\n\n````mermaid\n```\n````\n\nend\n"),
            ("not closed", "x\n\n```mermaid\npie", [("open", ".mmd", 'pie\n"a" : 1'), done], 'x\n\n```mermaid\npie\n"a" : 1\n```'),
            ("nothing in it", "```mermaid\n```\n\nx\n", [("open", ".mmd", "pie"), done], "```mermaid\npie\n```\n\nx\n"),
            ("deleted by its button", D, [("open", ".mmd"), ("part", "delete"), ("type", "y")], "x\n\ny\n\nend\n"),
            ("deleted by key", D, [("open", ".mmd"), done, ("keys", "Backspace"), ("type", "y")], "x\n\ny\n\nend\n"),
            ("a new one", "a\n", [("caret", "a", 1), ("keys", "Enter"), ("type", "/pie"), ("keys", "Enter"), ("open", ".mmd", 'pie\n"z" : 1'), done], 'a\n\n```mermaid\npie\n"z" : 1\n```\n'),
        )

    def test_the_type_of_a_typed_diagram(self):
        new, ask = [("caret", "a", 1), ("keys", "Enter"), ("type", "```mermaid")], self.page.locator("#visualAsk")
        for keys, first in ((["ArrowDown", "Enter"], "sequenceDiagram"), (["ArrowUp", "Tab"], "pie title Pets adopted"), (["Escape", "Enter"], "flowchart TD")):
            self.write("a\n")
            for step in new:
                self.do(step)
            self.assertEqual(ask.locator("[role=option]").all_inner_texts(), ["Flowchart", "Sequence diagram", "Class diagram", "State diagram", "ER diagram", "Pie chart"])
            self.keys(*keys)
            expect(self.box).to_be_visible()                      # its source, to go on with
            self.assertTrue(self.md().startswith(f"a\n\n```mermaid\n{first}\n"), self.md())
            self.keys("Escape")
        self.write("x\n")                                         # the Markdown view
        self.view("edit")
        area, pop = self.page.locator("#editor"), self.page.locator(".mc-pop")
        for text, keys, first in (("```mermaid", ["ArrowDown", "Enter"], "sequenceDiagram"), ("```", ["m-e-r", "Enter"], "flowchart TD"), ("- a\n\n  ```merm", ["ArrowUp", "Enter"], "pie title Pets adopted")):
            area.fill("")
            area.focus()
            self.type(text)
            expect(pop).to_be_visible()
            for k in keys:
                self.type(k.replace("-", "")) if "-" in k else self.keys(k)
            ind = "  " if text[0] == "-" else ""
            self.assertIn(f"{ind}```mermaid\n{ind}{first}\n{ind}  ", area.input_value())
            self.assertTrue(area.input_value().endswith(f"\n{ind}```"), area.input_value())
        area.fill("")                                             # picked among the languages: its types follow
        self.type("```")
        for _ in range(10):
            self.keys("ArrowDown")
        self.keys("Enter")
        self.assertEqual(area.input_value(), "```mermaid\n\n```")
        self.keys("ArrowDown", "ArrowDown", "Enter")
        self.assertTrue(area.input_value().startswith("```mermaid\nclassDiagram\n    Animal"), area.input_value())
        self.assertTrue(area.input_value().endswith("}\n```"), area.input_value())

    def test_a_mistake_in_a_diagram(self):
        self.write(D)
        self.do(("open", ".mmd", "flowchart TD\n  A --> "))
        mmd = self.page.locator("#visual .mmd")
        expect(mmd).to_contain_text("Line 2:")                    # its own line, and the last good drawing
        expect(mmd.locator("svg.mm-svg")).to_have_count(1)
        self.area.fill("flowchart TD\n  A --> Zed")
        expect(mmd.locator("svg.mm-svg")).to_contain_text("Zed")
        expect(mmd.locator(".mmd-err")).to_have_count(0)
        self.keys("Escape")
        expect(self.box).to_be_hidden()
        self.assertIsNone(mmd.get_attribute("style"))
        self.keys(UNDO)                                           # all of it one step
        self.same(D)
        self.keys("ControlOrMeta+Shift+z")
        self.assertIn("A --> Zed", self.md())

    def test_a_diagrams_box_keeps_to_it(self):
        self.write("text\n\n" * 12 + D)
        self.do(("open", ".mmd"))
        def rects():
            return self.page.evaluate("['.mmd', '+p'].map(s => document.querySelector('#visual .mmd' + (s === '+p' ? ' + p' : '')).getBoundingClientRect()).map(b => [b.top, b.bottom])"), self.box.bounding_box()
        for _ in range(2):
            (mmd, after), box = rects()
            self.assertGreaterEqual(box["y"], mmd[1])
            self.assertLessEqual(box["y"] + box["height"], after[0])
            pane = self.page.locator("#visualPane").bounding_box()
            self.assertLessEqual(box["y"] + box["height"], pane["y"] + pane["height"])
            self.do(("add", "\nB --> C\nC --> D\nD --> E"))
        self.page.locator('#toolbar [data-cmd="hr"]').click()     # a command: after the diagram
        expect(self.box).to_be_hidden()
        self.assertIn("```\n\n---\n\nend", self.md())
        self.do(("open", ".mmd", "pie"))
        self.page.locator('#toolbar [data-cmd="heading"]').click()    # the list of headings: the box is done with
        expect(self.box).to_be_hidden()
        expect(self.page.locator(".menu")).to_be_visible()
        self.assertIn("```mermaid\npie\n```", self.md())

    def test_views_and_documents_change_with_a_box_open(self):
        self.write(D)
        self.do(("open", ".mmd", "pie"))
        self.view("edit")
        expect(self.box).to_be_hidden()
        self.same("x\n\n```mermaid\npie\n```\n\nend\n")
        self.view("visual")
        self.do(("open", ".mmd", "pie title Q"))
        self.page.locator("#newBtn").click()
        self.page.wait_for_timeout(200)
        expect(self.box).to_be_hidden()
        self.assertNotIn("title Q", self.md())

    # ---------- definition lists, and other blocks as source ----------
    def test_definition_lists(self):
        done = ("keys", "Escape")
        self.cases(
            ("changed", DL, [("open", "dl", "Term\n: Else\n: More"), done], DL.replace("What", "Else\n: More")),
            ("made text", DL, [("open", "dl", "a\n\nb"), done, ("type", "c")], "x\n\na\n\nbc\n\nend\n"),
            ("emptied", DL, [("open", "dl", ""), done], "x\n\nend\n"),
            ("in a list", "- a\n\n  T\n  : w\n- b\n", [("open", "dl", "T\n: v\n: u"), done], "- a\n\n  T\n  : v\n  : u\n- b\n"),
            ("that would take what follows", DL, [("open", "dl", "```"), done], DL),
            ("a new one", "a\n", [("caret", "a", 1), ("keys", "Enter"), ("type", "/defin"), ("keys", "Enter"), ("open", "dl", "T\n: d"), done], "a\n\nT\n: d\n"),
        )

    def test_what_does_not_fit_waits(self):
        self.write(DL)
        self.do(("open", "dl", "```"))
        expect(self.box.locator(".v-part-msg")).to_contain_text("Not in the page yet")
        self.same(DL)
        self.area.fill("```\nx\n```")
        expect(self.box.locator(".v-part-msg")).to_have_text("")
        self.same("x\n\n```\nx\n```\n\nend\n")
        self.area.fill("```")
        self.keys("Escape")
        expect(self.page.locator("#toast")).to_contain_text("left out")
        self.same("x\n\n```\nx\n```\n\nend\n")

    # ---------- embedded pages ----------
    def test_embedded_pages(self):
        e = "x\n\n![[Nothing|as]]\n\ny\n"
        done = ("keys", "Escape")
        self.cases(
            ("another", e, [("open", ".embed-note", "Other#Head"), ("keys", "Enter"), ("type", "z")], "x\n\n![[Other#Head|as]]\n\nz\n\ny\n"),
            ("not a name", e, [("open", ".embed-note", ""), done], e),
            ("not a name either", e, [("open", ".embed-note", "a]b"), done], e),
        )
        self.write("# Shown here\n\nIts text.\n")
        self.page.locator("#newBtn").click()
        self.page.wait_for_timeout(200)
        self.write("x\n")
        self.caret("x", 1)
        self.keys("Enter")
        self.type("/embed")
        self.keys("Enter")
        self.type("Shown")
        self.keys("Enter")
        self.same("x\n\n![[Shown here]]\n")
        expect(self.page.locator("#visual .embed")).to_contain_text("Its text.")
        self.page.locator("#visual .embed-body p").click()
        self.box.locator("input").fill("Show")
        expect(self.box.locator("option")).to_have_count(1)
        self.assertEqual(self.box.locator("option").get_attribute("value"), "Shown here")

    # ---------- footnotes ----------
    def test_footnotes(self):
        done = ("keys", "Escape")
        ref, below = "> :not(.v-notes) .fnref", ".v-notes li p"
        self.cases(
            ("typed in", N, [("open", ref), ("add", " *more*\nand\n\nnew"), done, ("type", "!")], "One[^a]! two.\n\n[^a]: The note *more*\n    and\n\n    new\n\nend\n"),
            ("from below", N, [("open", below, "Q"), done], N.replace("The note", "Q")),
            ("deleted", N, [("open", ref), ("part", "delete"), ("type", "!")], "One! two.\n\nend\n"),
            ("deleted at the end", "a[^1] b[^1]\n\n[^1]: x\n", [("open", ref), ("part", "delete")], "a b\n"),
            ("in a table", "|a[^1]|\n|-|\n\n[^1]: x\n", [("open", ref, "y"), done, ("type", "b")], "|a[^1]b|\n|-|\n\n[^1]: y\n"),
            ("a new one", "One two.\n", [("caret", "One", 3), ("type", "x /foot"), ("keys", "Enter"), ("add", "Hi"), done, ("type", "!")], "Onex [^1]! two.\n\n[^1]: Hi\n"),
            ("one more", N + "\n[^3]: c\n", [("caret", "two", 3), ("type", " /foot"), ("keys", "Enter"), ("add", "Hi"), done], N.replace("two", "two [^4]") + "\n[^3]: c\n[^4]: Hi\n"),
            ("no longer than its lines", N, [("open", ref, "a\n\n\n"), done], N.replace("The note", "a")),
        )

    def test_footnotes_are_numbered_as_they_come(self):
        self.write("a b[^x] c\n\nd[^y]\n\n[^x]: 1\n[^y]: 2\n")
        self.caret("a", 1)
        self.type(" /foot")
        self.keys("Enter")
        self.page.keyboard.type("New *one*")
        expect(self.box.locator(".v-part-show")).to_have_text("New one")
        self.keys("Escape")
        self.assertEqual(self.page.locator("#visual > p .fnref").all_inner_texts(), ["1", "2", "3"])
        self.page.locator("#visual .v-notes .fn-back").last.click()
        self.type("!")
        self.assertIn("d[^y]!", self.md())
        self.keys("ControlOrMeta+Enter")                          # (not beside it any more)
        expect(self.box).to_be_hidden()
        self.keys("Backspace", "ControlOrMeta+Enter")
        expect(self.area).to_have_value("2")

    # ---------- the page's details ----------
    def details(self, md, **values):
        self.write(md)
        head = self.page.locator(".v-details-head")
        if head.get_attribute("aria-expanded") == "false":
            head.click()
        for k, v in values.items():
            self.page.locator(f'#visualDetails [data-key="{k}"]').fill(v)

    def test_details(self):
        for name, values, want in (
            ("a title", {"title": "Old: new"}, FM.replace("Old", '"Old: new"')),
            ("tags", {"Tags": "a, c, #d"}, FM.replace("[a, b]", "[a, c, d]")),
            ("one of its own", {"status": "final"}, FM.replace("draft", "final")),
            ("a date", {"review": "2027-03-04"}, FM.replace("2026-01-02", "2027-03-04")),
            ("a new field", {"owner": "Ann, Bo"}, FM.replace("02\n---", "02\nowner: [Ann, Bo]\n---")),
            ("several", {"order": "3", "title": ""}, FM.replace("02\n---", "02\norder: 3\n---").replace("title: Old # n\n", "")),
        ):
            with self.subTest(name):
                self.details(FM, **values)
                self.same(want)
                self.page.locator("#visual > p").first.click()
                for _ in values:
                    self.keys(UNDO)
                self.same(FM)
        expect(self.page.locator("#visualDetails")).to_contain_text("weirdKept as it is")
        self.page.locator('[data-details="remove"]').click()
        self.same("# H\n\ntext\n")
        expect(self.page.locator("#visualDetails")).to_be_hidden()
        self.keys(UNDO)
        self.same(FM)
        expect(self.page.locator("#visualDetails")).to_be_visible()

    def test_details_of_a_page_without(self):
        self.write("text\n")
        expect(self.page.locator("#visualDetails")).to_be_hidden()
        self.caret("text", 4)
        self.type(" /details")
        self.keys("Enter")
        self.same("text\n")
        self.page.keyboard.type("My page")
        self.same("---\ntitle: My page\n---\n\ntext\n")
        self.page.locator('#visualDetails [data-key="title"]').fill("")       # none left: gone, but the fields stay
        self.same("text\n")
        self.page.locator('#visualDetails [data-key="tags"]').fill("a, b c")
        self.same("---\ntags: [a, b c]\n---\n\ntext\n")
        self.keys("Escape")
        self.type("Z")
        self.assertIn("Z", self.md().split("---\n")[-1])

    def test_front_matter_means_the_same_to_the_server(self):
        """What a field is given is what the editor and the server read again, whatever it is."""
        self.write("x\n")
        values = ["plain", "a: b", "# x", "it's", 'say "hi"', "- a", "[x]", "{y}", "true", "null", "2024", "a #b", "@ann", "*b*", "ends:", "back\\slash", "é 日本", "&amp;", "'", "a, b", HOSTILE]
        got = self.page.evaluate("""async values => {
          const F = await import('/editor/frontmatter.js'), { MD } = await import('/editor/md.js'), out = [];
          for (const v of values) for (const base of ['x\\n', '---\\nt: "q"\\n---\\n', "---\\nt: 'q' # c\\n---\\n", '---\\nt: >\\n  a\\n  b\\nz: 1\\n---\\n']) {
            const text = F.setField(base, 't', v, { text: true });
            out.push([v, F.readFields(text).fields.find(f => f.key === 't').v, text]);
          }
          for (const base of ['x\\n', '---\\nt: [q]\\n---\\n', '---\\nt:\\n  - q # c\\n  - r\\nz: 1\\n---\\n']) for (const v of [['a'], ['q', 'b c'], ['#x', "it's", '@y'], ['r', 'q']]) {
            const text = F.setField(base, 't', v, { list: true });
            out.push([v, F.readFields(text).fields.find(f => f.key === 't').v, text]);
          }
          return out;
        }""", values)
        for v, editor, text in got:
            with self.subTest(v, text=text):
                self.assertEqual(editor, v)
                read = mdindex.front_matter(text.split("\n"))[0]["t"]
                if not any(s in text for s in (" # c", '\\"', "''", "\\\\")):     # (the server keeps comments and escapes as they are)
                    self.assertEqual(read, v)

    # ---------- phones, hostile text ----------
    def test_nothing_in_a_source_runs(self):
        self.write(D)
        self.do(("open", ".mmd", f"flowchart TD\n  A[\"{HOSTILE}\"] --> B\n  click A \"javascript:window.__pwned=1\""))
        self.keys("Escape")
        self.write(N)
        self.do(("open", "> p .fnref", HOSTILE + " [x](javascript:window.__pwned=1)"))
        self.keys("Escape")
        self.write(f"---\ntitle: '{HOSTILE}'\n{HOSTILE[2:]}: a\nq<b>: [\n---\nx\n")
        self.page.wait_for_timeout(100)

    @unittest.skipIf(BROWSER == "firefox", "Firefox can't stand in for a phone")
    def test_on_a_phone(self):
        self.context.close()
        self.start(viewport={"width": 360, "height": 740}, is_mobile=True, has_touch=True)
        self.write(FM + "\n" + D + "\n" + N)
        self.page.locator("#visual .mmd").tap()
        for b in (self.box, self.area, self.box.locator('[data-part="done"]')):
            r = b.bounding_box()
            self.assertTrue(r["x"] >= 0 and r["x"] + r["width"] <= 360, r)
        self.area.fill("pie")
        self.box.locator('[data-part="done"]').tap()
        self.assertIn("```mermaid\npie\n```", self.md())
        self.page.locator(".v-details-head").tap()
        self.assertLessEqual(self.page.evaluate("document.querySelector('#visualPane').scrollWidth"), 360)


if __name__ == "__main__":
    unittest.main()
