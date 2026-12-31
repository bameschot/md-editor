"""The tools beside the page of the Visual view (vtools.js): the bars over selected text and pictures, a table's
handles, folded sections, the menu of the right mouse button, and finding a page in the link dialog.

In the real app with a real pointer and keys. DE_BROWSER runs it in firefox or webkit.

    .venv-test/bin/python -m unittest app.tests.test_visual_tools
"""

import base64
import unittest

from app.tests.test_visual_view import BROWSER, VisualPage, expect, sync_playwright

UNDO = "ControlOrMeta+z"
TABLE = "| n | v |\n|---|--:|\n| b10 | 2 |\n| b9 | 10 |\n| a | 1 |\n"
FOLDS = "# Title\n\nintro\n\n## One\n\naaa\n\n### Sub\n\nbbb\n\n## Two\n\nccc\n"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAIAAAACUFjqAAAAEklEQVR42mNocDiABzGMSmNDAL98lgF2iXUEAAAAAElFTkSuQmCC")


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class VisualToolsTest(VisualPage, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.page.set_default_timeout(10000)

    def see(self, s, yes=True):
        (expect(self.page.locator(s)).to_be_visible if yes else expect(self.page.locator(s)).to_be_hidden)()

    def select(self, text, at=0, to=None):
        """Text selected, with the bar over it."""
        self.caret(text, at, to or text)
        self.see("#visualText")

    def menu(self):
        """The commands in the open menu."""
        return self.page.evaluate("[...document.querySelectorAll('.menu [data-name]')].map(b => b.dataset.name)")

    def pick(self, name):
        self.page.locator(f'.menu [data-name="{name}"]').click()

    def right(self, s):
        self.page.locator("#visual " + s).first.click(button="right")
        return self.menu()

    def palette(self, name):
        self.keys("ControlOrMeta+Shift+p")
        self.page.locator("dialog[open] input").first.fill(">" + name)
        self.keys("Enter")
        self.page.wait_for_timeout(80)

    def menu_key(self):
        self.page.keyboard.press("Shift+F10")
        self.page.evaluate("""() => { if (!document.querySelector('.menu')) document.querySelector('#visual').dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, shiftKey: true })); }""")     # (only Chromium says it of a key from a test)

    def visible(self):
        return self.page.evaluate("[...document.querySelectorAll('#visual > *')].filter(x => x.offsetHeight && x.textContent.trim()).map(x => x.textContent.trim()).join('|')")

    def drag(self, grip, to, after=False):
        """A row's or column's handle dragged before (or `after`) the cell `to`, whose row or column it goes beside."""
        g, b, row = self.page.locator(f".v-grip-{grip}").bounding_box(), self.page.locator(to).bounding_box(), grip == "row"
        x, y = g["x"] + g["width"] / 2, g["y"] + g["height"] / 2
        end = (x, b["y"] + (b["height"] - 3 if after else 3)) if row else (b["x"] + (b["width"] - 3 if after else 3), y)
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move((x + end[0]) / 2, (y + end[1]) / 2)
        self.page.mouse.move(*end, steps=3)
        return end

    def shot(self, fn, *a):
        fn(*a)
        self.page.mouse.up()

    # ---------- the bar over selected text ----------
    def test_the_bar_over_selected_text(self):
        self.write("Some words here\n\nAnother one\n")
        self.see("#visualText", False)
        self.select("words")
        self.page.locator('[data-pick="highlight"]').click()
        self.same("Some ==words== here\n\nAnother one\n")
        expect(self.page.locator('[data-pick="highlight"]')).to_have_attribute("aria-pressed", "true")
        self.page.locator('[data-pick="highlight"]').click()
        self.same("Some words here\n\nAnother one\n")
        self.page.locator('[data-pick="type"]').click()
        self.pick("h2")
        self.same("## Some words here\n\nAnother one\n")
        self.see("#visualText")                                    # the text is still selected
        self.page.locator('[data-pick="type"]').click()
        self.pick("ul")
        self.same("- Some words here\n\nAnother one\n")
        self.keys("ArrowRight")
        self.see("#visualText", False)

    def test_the_bar_is_over_the_page_and_not_over_the_text(self):
        self.write("a\n\n" * 8 + "Some words here\n\nend\n")
        self.select("words")
        b, r = self.page.locator("#visualText").bounding_box(), self.page.evaluate("(() => { const b = getSelection().getRangeAt(0).getBoundingClientRect(); return [b.top, b.bottom]; })()")
        self.assertLessEqual(b["y"] + b["height"], r[0])
        self.page.keyboard.press("ControlOrMeta+a")
        self.see("#visualText")
        p = self.page.locator("#visualPane").bounding_box()
        b = self.page.locator("#visualText").bounding_box()
        self.assertGreaterEqual(b["y"], p["y"])

    def test_the_bar_from_the_keyboard(self):
        self.write("Some words here\n")
        self.select("words")
        self.keys("Escape", "Tab")
        self.assertEqual(self.page.evaluate("document.activeElement.dataset.pick"), "bold")
        self.keys("ArrowRight", "Enter")
        self.same("Some *words* here\n")
        self.keys("Escape", "Tab", "Escape")
        self.assertEqual(self.page.evaluate("document.activeElement.id"), "visual")
        self.assertEqual(self.page.evaluate("getSelection().toString()"), "words")

    def test_no_bar_where_it_can_do_nothing(self):
        self.write("text\n\n```js\nsome code\n```\n\n" + TABLE)
        self.caret("some code", 0, "some")
        self.page.wait_for_timeout(300)
        self.see("#visualText", False)
        self.select("b10")
        self.see('[data-pick="type"]', False)
        self.select("text")
        self.view("edit")
        self.see("#visualText", False)

    # ---------- pictures ----------
    def test_the_bar_over_cells(self):
        self.write("x\n\n" + TABLE)
        self.caret("b10", 0, "a")
        self.see("#visualText")
        self.see('[data-pick="type"]', False)                      # (a cell can't be a heading or a list)
        self.page.locator('[data-pick="bold"]').click()
        self.assertIn("**b10**", self.md())

    def test_turn_into(self):
        """What is picked is what the line is afterwards, also if it was that before."""
        def ticked():
            return self.page.evaluate("[...document.querySelectorAll('.menu [aria-checked=true]')].map(b => b.dataset.name).join()")
        was = {"one\n": "p", "- one\n": "ul", "1. one\n": "ol", "- [ ] one\n": "task", "> one\n": "quote", "## one\n": "h2", "> ## one\n": "h2"}
        want = {"p": "one\n", "h2": "## one\n", "ul": "- one\n", "ol": "1. one\n", "task": "- [ ] one\n", "quote": "> one\n"}
        for md, now in was.items():
            for name, out in want.items():
                with self.subTest(md=md, to=name):
                    self.write(md)
                    self.select("one")
                    self.page.locator('[data-pick="type"]').click()
                    self.assertEqual(ticked(), now)
                    self.pick(name)
                    if md.startswith("> ") and name != "p" and name != "quote":
                        out = "> " + out                           # (a quote can hold it)
                    if now == "ol" and name == "task":
                        out = "1. [ ] one\n"                       # (as with the toolbar's button)
                    self.same(out)
                    self.assertEqual(self.page.evaluate("getSelection().toString()"), "one")
        self.write("- a\n- b\n  - c\n- d\n")
        self.caret("b", 0, "d")
        self.see("#visualText")
        self.page.locator('[data-pick="type"]').click()
        self.pick("p")
        self.same("- a\n\nb\n\nc\n\nd\n")
        self.keys(UNDO)
        self.same("- a\n- b\n  - c\n- d\n")

    def test_the_bar_goes_and_comes_with_what_is_selected(self):
        self.write("Some words\n\n" + "para\n\n" * 80)
        scroll = "y => { document.querySelector('#visualPane').scrollTop = y; }"
        self.page.evaluate(scroll, 0)
        self.select("words")
        self.page.evaluate(scroll, 1500)
        self.see("#visualText", False)
        self.page.evaluate(scroll, 0)
        self.see("#visualText")

    def test_a_picture(self):
        md = 'Text ![old](assets/a.png "T") more\n'
        self.write(md)
        img = self.page.locator("#visual img")
        img.click()
        self.see("#visualImage")
        self.page.locator('[data-pic="describe"]').click()
        expect(self.page.locator("#promptInput")).to_have_value("old")
        self.page.locator("#promptInput").fill("new [one]")
        self.keys("Enter")
        self.same('Text ![new \\[one\\]](assets/a.png "T") more\n')
        self.see("#visualImage")                                   # it is still selected
        self.page.locator('[data-pic="replace"]').click()
        self.pick("url")
        self.page.locator("#promptInput").fill("b c.png")
        self.keys("Enter")
        self.same('Text ![new \\[one\\]](<b c.png> "T") more\n')
        self.page.locator('[data-pic="link"]').click()
        self.see("#linkText", False)
        self.page.locator("#linkHref").fill("https://x.y")
        self.keys("Enter")
        self.same('Text [![new \\[one\\]](<b c.png> "T")](https://x.y) more\n')
        self.page.locator('[data-pic="link"]').click()
        self.assertEqual(self.menu(), ["linkOpen", "linkEdit", "linkRemove"])
        self.pick("linkRemove")
        self.same('Text ![new \\[one\\]](<b c.png> "T") more\n')
        self.page.locator('[data-pic="remove"]').click()
        self.same("Text  more\n")
        for _ in range(5):
            self.keys(UNDO)
        self.same(md)

    def test_another_picture_from_a_file(self):
        self.write("![what it shows](a.png)\n")
        self.page.locator("#visual img").click()
        self.page.locator('[data-pic="replace"]').click()
        with self.page.expect_file_chooser() as f:
            self.pick("upload")
        self.assertFalse(f.value.is_multiple())                    # (one takes its place)
        f.value.set_files({"name": "dot.png", "mimeType": "image/png", "buffer": PNG})
        self.page.wait_for_function(r"() => document.querySelector('#editor').value.match(/^!\[what it shows\]\((?!a\.png)\S+\)\n$/)")
        self.page.wait_for_function("() => (document.querySelector('#visual img') || {}).naturalWidth === 10")
        self.keys("ArrowRight")
        self.page.locator("#imgInput").set_input_files({"name": "two.png", "mimeType": "image/png", "buffer": PNG})
        self.page.wait_for_function("() => document.querySelectorAll('#visual img').length === 2")      # (this one is a new one again)

    def test_a_picture_from_the_keyboard(self):
        for name, md, at in (("before it", "x ![a](a.png) y\n", ("x ", 2)), ("behind it", "x ![a](a.png) y\n", (" y", 0))):
            with self.subTest(name):
                self.write(md)
                self.caret(*at)
                self.keys("ControlOrMeta+Enter")
                self.assertEqual(self.page.evaluate("document.activeElement.dataset.pic"), "describe")
                self.keys("ArrowLeft", "Enter")                    # Remove
                self.same("x  y\n")

    def test_a_picture_keeps_its_size_and_its_link(self):
        self.write("[![a](a.png)](http://x.y)\n\n![[b.png|two|300]]\n\nend\n")
        for i, want in ((0, "[![new](a.png)](http://x.y)\n\n![[b.png|two|300]]\n\nend\n"), (1, "[![new](a.png)](http://x.y)\n\n![[b.png|new|300]]\n\nend\n")):
            self.caret("end", 0)                                   # (the bar of the first one stands over the second)
            self.page.locator("#visual img").nth(i).click()
            self.page.locator('[data-pic="describe"]').click()
            self.page.locator("#promptInput").fill("new")
            self.keys("Enter")
            self.same(want)

    def test_a_picture_linked_to_a_page_stays(self):
        md = "# Setup part\n\n%s x\n"
        for name, was, want in (("new", "![a](a.png)", "[![a](a.png)](#setup-part)"), ("changed", "[![a](a.png)](http://x.y)", "[![a](a.png)](#setup-part)")):
            with self.subTest(name):
                self.write(md % was)
                self.page.locator("#visual img").click()
                self.page.locator('[data-pic="link"]').click()
                if name == "changed":
                    self.pick("linkEdit")
                self.page.locator("#linkHref").fill("setup")
                self.keys("Enter", "Enter")
                self.same(md % want)
        self.write("# Setup part\n\none ![a](a.png) two\n")          # a picture among selected text
        self.caret("one ", 0, " two")
        self.keys("ControlOrMeta+k")
        self.page.locator("#linkHref").fill("setup")
        self.keys("Enter", "Enter")
        self.same("# Setup part\n\n[one ![a](a.png) two](#setup-part)\n")

    def test_a_description_that_a_size_leaves_no_room_for(self):
        self.write("![[b.png|two|300]] ![x](a.png)\n")
        for i, want in ((0, "![[b.png|a/b (c)|300]] ![x](a.png)\n"), (1, "![[b.png|a/b (c)|300]] ![a|b \\[c\\]](a.png)\n")):
            self.page.keyboard.press("ControlOrMeta+Home")
            self.page.locator("#visual img").nth(i).click(button="right")
            self.pick("describe")
            self.page.locator("#promptInput").fill("a|b [c]")
            self.keys("Enter")
            self.same(want)
            if not i:
                expect(self.page.locator("#toast")).to_contain_text("set size")

    def test_a_task_beside_a_picture_is_ticked(self):
        self.write("- [ ] do ![a](a.png) it\n")
        self.caret("do ", 3)
        self.keys("ControlOrMeta+Enter")
        self.same("- [x] do ![a](a.png) it\n")
        self.menu_key()                                            # the menu has what the picture's bar has
        self.assertLessEqual({"describe", "replace", "link", "remove", "paste"}, set(self.menu()))
        self.pick("link")
        self.page.locator("#linkHref").fill("http://x.y")
        self.keys("Enter")
        self.same("- [x] do [![a](a.png)](http://x.y) it\n")
        self.caret("do ", 3)
        self.keys("Shift+ArrowRight", "ControlOrMeta+Enter")       # selected, it has its bar
        self.assertEqual(self.page.evaluate("document.activeElement.dataset.pic"), "describe")

    # ---------- finding a page to link to ----------
    def test_the_link_dialog_finds_pages_and_headings(self):
        self.write("# Setup guide\n\n## First steps\n")
        self.page.locator("#newBtn").click()
        md = "## Own part\n\nlink me\n\nand this\n"
        self.write(md)
        href, found = self.page.locator("#linkHref"), self.page.locator("#linkFind [role=option]")
        self.caret("link me", 0, "link")
        self.keys("ControlOrMeta+k")
        href.fill("setu")
        expect(found).to_have_count(1)
        self.keys("Enter")
        expect(href).to_have_value("welcome-to-docs-editor.md")
        self.see("#linkFind", False)
        self.keys("Enter")
        self.same(md.replace("link me", "[link](welcome-to-docs-editor.md) me"))
        self.caret("and this", 0, "this")
        self.keys("ControlOrMeta+k")
        href.fill("own")
        expect(found).to_have_count(1)
        found.first.click()
        self.assertEqual(href.input_value(), "#own-part")
        href.fill("Setup guide#")
        expect(found).to_have_count(2)
        self.keys("ArrowDown", "Enter")
        expect(href).to_have_value("welcome-to-docs-editor.md#first-steps")
        self.keys("Enter")
        self.same(md.replace("link me", "[link](welcome-to-docs-editor.md) me").replace("and this", "[and this](welcome-to-docs-editor.md#first-steps)"))

    def test_an_address_is_no_page(self):
        self.write("x.example guide\n\nsee\n")
        self.caret("see", 0, "see")
        self.keys("ControlOrMeta+k")
        for s in ("https://x", "x.example/a", "www.x", "./x.md", "me@x.example"):
            self.page.locator("#linkHref").fill(s)
            self.see("#linkFind", False)
        self.page.locator("#linkHref").fill("https://x.y")
        self.keys("Enter")
        self.same("x.example guide\n\n[see](https://x.y)\n")

    # ---------- tables ----------
    def test_a_page_that_is_named_like_an_address(self):
        self.write("# Node.js guide\n\nword\n")
        self.caret("word", 0, "word")
        self.keys("ControlOrMeta+k")
        self.page.locator("#linkHref").fill("node.js")
        expect(self.page.locator("#linkFind [role=option]")).to_have_count(1)
        expect(self.page.locator("#linkFind [aria-selected=true]")).to_have_count(0)
        self.keys("Enter")                                         # typed as an address, it is one
        self.same("# Node.js guide\n\n[word](node.js)\n")
        self.keys(UNDO, "ControlOrMeta+k")
        self.page.locator("#linkHref").fill("node.js")
        self.keys("ArrowDown", "Enter", "Enter")
        self.same("# Node.js guide\n\n[word](#nodejs-guide)\n")

    def test_a_row_and_a_column_are_dragged(self):
        self.write("Before\n\n" + TABLE + "\nAfter\n")
        td = self.page.locator("#visual td")
        td.nth(2).hover()
        self.shot(self.drag, "row", "#visual tbody tr:nth-child(3) td:first-child", True)
        moved = "Before\n\n| n | v |\n|---|--:|\n| b10 | 2 |\n| a | 1 |\n| b9 | 10 |\n\nAfter\n"
        self.same(moved)
        td.nth(1).hover()
        self.shot(self.drag, "col", "#visual th:first-child")
        self.same("Before\n\n| v | n |\n|--:|---|\n| 2 | b10 |\n| 1 | a |\n| 10 | b9 |\n\nAfter\n")
        self.keys(UNDO)
        self.same(moved)
        self.keys(UNDO)
        self.same("Before\n\n" + TABLE + "\nAfter\n")

    def test_a_drag_that_is_given_up_or_goes_nowhere(self):
        self.write(TABLE)
        self.page.locator("#visual td").nth(4).hover()
        self.drag("row", "#visual tbody tr:nth-child(1) td:first-child")
        self.see(".v-drop")
        self.keys("Escape")
        self.page.mouse.up()
        self.see(".v-drop", False)
        self.same(TABLE)
        self.page.locator("#visual td").nth(4).hover()
        end = self.drag("row", "#visual th:first-child")                       # above the header: the first row under it
        self.page.mouse.move(end[0], end[1] - 20)
        self.page.mouse.up()
        self.same("| n | v |\n|---|--:|\n| a | 1 |\n| b10 | 2 |\n| b9 | 10 |\n")
        self.page.locator("#visual th").first.hover()
        self.see(".v-grip-row", False)

    def test_escape_ends_a_drag_and_opens_nothing(self):
        self.write(TABLE)
        self.page.locator("#visual td").nth(4).hover()
        self.drag("row", "#visual td >> nth=0")
        self.keys("Escape")
        self.page.mouse.up()
        self.page.wait_for_timeout(60)
        self.assertEqual(self.menu(), [])
        self.same(TABLE)
        self.page.locator("#visual td").nth(4).hover()
        self.page.locator(".v-grip-row").click()                   # the next click does
        self.assertIn("rowAbove", self.menu())

    def test_rows_and_columns_at_the_edges(self):
        self.write("x\n\n" + TABLE)
        self.caret("x", 1)
        self.see(".v-add-row", False)
        self.page.locator("#visual td").first.hover()
        self.page.locator(".v-add-row").click()
        self.type("new")
        self.page.locator(".v-add-col").click()
        self.type("H")
        self.same("x\n\n| n | v | H |\n|---|--:|---|\n| b10 | 2 |  |\n| b9 | 10 |  |\n| a | 1 |  |\n| new |  |  |\n")
        self.page.mouse.move(5, 5)
        self.caret("x", 1)
        self.see(".v-add-row", False)

    def test_sorting(self):
        def table(*cells):
            return "| h | k |\n|---|---|\n" + "".join(f"| {c} | {i} |\n" for i, c in enumerate(cells))

        for name, cells, up in (
            ("words", ["b", "", "C", "a"], [3, 0, 2, 1]), ("numbers in words", ["v10", "v9", "v1"], [2, 1, 0]),
            ("numbers", ["10", "9", "-1", "1,000", "2.5"], [2, 4, 1, 0, 3]), ("with a comma", ["1.000,5", "2,25", "30"], [1, 2, 0]),
            ("money", ["$12.50", "$9", "$1,200"], [1, 0, 2]), ("dates", ["2024-02-01", "2023-12-31", "2024-01-15"], [1, 2, 0]), ("equal ones stay", ["b", "a", "b", "a"], [1, 3, 0, 2]),
        ):
            with self.subTest(name):
                md = table(*cells)
                self.write(md)
                self.caret("h", 1)
                self.page.locator('[data-table="col"]').click()
                self.pick("sortUp")
                self.same("| h | k |\n|---|---|\n" + "".join(f"| {cells[i]} | {i} |\n" for i in up))
                self.keys(UNDO)
                self.same(md)
                self.page.locator('[data-table="col"]').click()
                self.pick("sortDown")
                got = [int(x.split("|")[2]) for x in self.md().split("\n")[2:-1]]
                self.assertEqual([cells[i] for i in got if cells[i]], [cells[i] for i in reversed(up) if cells[i]])
                self.assertEqual([cells[i] for i in got][len([c for c in cells if c]):], [""] * cells.count(""))

    def test_a_handle_clicked_has_the_commands(self):
        self.write(TABLE)
        self.page.locator("#visual td").nth(1).hover()
        self.page.locator(".v-grip-col").click()
        self.assertIn("sortUp", self.menu())
        self.pick("alignCenter")
        self.same(TABLE.replace("--:", ":-:"))

    # ---------- folding ----------
    def test_folding_a_section(self):
        self.write(FOLDS)
        self.page.locator("#visual h2").first.hover()
        self.page.locator(".v-foldbtn").click()
        self.assertEqual(self.visible(), "Title|intro|One|Two|ccc")
        self.same(FOLDS)
        self.caret("One", 3)
        self.keys("ArrowDown")
        self.type("z")
        self.assertIn("## ", self.md())
        self.assertEqual(self.visible().count("|"), 4)             # the arrows go past what is folded
        self.keys(UNDO)
        self.same(FOLDS)
        b = self.page.evaluate("(() => { const r = document.createRange(); r.selectNodeContents(document.querySelector('.v-fold')); const b = [...r.getClientRects()].pop(); return [b.right + 22, (b.top + b.bottom) / 2]; })()")
        self.page.mouse.click(*b)                                  # its ⋯
        self.assertEqual(self.visible(), "Title|intro|One|aaa|Sub|bbb|Two|ccc")

    def test_folding_from_the_keyboard(self):
        self.write(FOLDS)
        self.caret("bbb", 1)
        self.keys("ControlOrMeta+Shift+BracketLeft")
        self.assertEqual(self.visible(), "Title|intro|One|aaa|Sub|Two|ccc")
        expect(self.page.locator("#visualSaid")).to_have_text("Section folded: Sub")
        self.at("Sub|")
        self.caret("aaa", 1)
        self.keys("ControlOrMeta+Shift+BracketLeft")
        self.assertEqual(self.visible(), "Title|intro|One|Two|ccc")
        self.keys("ControlOrMeta+Shift+BracketRight")
        self.assertEqual(self.visible(), "Title|intro|One|aaa|Sub|Two|ccc")

    def test_what_is_folded_is_never_changed_unseen(self):
        fold = lambda: (self.caret("One", 3), self.keys("ControlOrMeta+Shift+BracketLeft"))
        for name, at, keys, want in (
            ("delete ahead", ("One", 3), ["Delete"], FOLDS), ("backspace from below", ("Two", 0), ["Backspace"], FOLDS),
            ("enter", ("One", 3), ["Enter", "x"], FOLDS.replace("## One\n", "## One\n\nx\n")),
        ):
            with self.subTest(name):
                self.write(FOLDS)
                fold()
                self.assertEqual(self.visible(), "Title|intro|One|Two|ccc")
                self.caret(*at)
                self.keys(*keys)
                self.same(want)
                self.assertIn("aaa", self.visible())
        self.write(FOLDS)
        fold()
        self.type("s")                                             # the heading itself is typed in
        self.same(FOLDS.replace("One", "Ones"))
        self.assertEqual(self.visible(), "Title|intro|Ones|Two|ccc")

    def test_the_arrow_and_the_handles_go_with_the_page(self):
        self.write("intro\n\n## One\n\n" + TABLE + "\n## Two\n\nb\n")
        self.page.locator("#visual h2").first.hover()
        self.see(".v-foldbtn")
        self.caret("intro", 5)
        self.keys("Enter")
        self.type("more")
        a, b = (self.page.locator(s).first.bounding_box() for s in (".v-foldbtn", "#visual h2"))
        self.assertTrue(b["y"] <= a["y"] + a["height"] / 2 <= b["y"] + b["height"], (a, b))
        self.page.locator("#visual td").first.hover()
        self.see(".v-grip-row")
        self.caret("One", 3)
        self.keys("ControlOrMeta+Shift+BracketLeft")
        self.see(".v-grip-row", False)
        self.see(".v-add-row", False)

    def test_altgr_types(self):
        """AltGr is Ctrl+Alt on Windows; where it types a character, that isn't a shortcut."""
        key = """([s, code, key, altGr]) => { const e = new KeyboardEvent('keydown', { key, code, ctrlKey: true, altKey: true, modifierAltGraph: altGr, bubbles: true, cancelable: true });
          document.querySelector(s).dispatchEvent(e); return e.defaultPrevented; }"""
        for view, s in (("visual", "#visual"), ("edit", "#editor")):
            self.write(FOLDS)
            self.view(view)
            if view == "visual":
                self.caret("aaa", 1)
            else:
                self.page.evaluate("document.querySelector('#editor').setSelectionRange(22, 22)")
            for code, typed in (("BracketRight", "~"), ("BracketLeft", "["), ("KeyC", "ć"), ("Digit2", "²"), ("KeyN", "ń"), ("KeyP", "Dead")):
                self.assertFalse(self.page.evaluate(key, [s, code, typed, True]), (view, code))
            self.assertTrue(self.page.evaluate(key, [s, "BracketLeft", "[", False]), view)
            self.view("visual")

    def test_what_is_looked_for_is_unfolded(self):
        self.write(FOLDS)
        self.caret("One", 3)
        self.keys("ControlOrMeta+Shift+BracketLeft", "ControlOrMeta+f")
        self.page.locator("#findInput").fill("bbb")
        self.keys("Enter")
        self.page.wait_for_function("() => document.querySelector('#visual').innerText.includes('bbb')")

    def test_all_sections_folded(self):
        self.write(FOLDS)
        self.caret("bbb", 1)

        self.palette("Fold all")
        self.assertEqual(self.visible(), "Title|intro|One|Two")
        expect(self.page.locator("#visualSaid")).to_have_text("All sections folded.")
        self.palette("Unfold all")
        self.assertEqual(self.visible(), "Title|intro|One|aaa|Sub|bbb|Two|ccc")
        self.same(FOLDS)

    def test_what_is_folded_is_copied_too(self):
        self.write(FOLDS)
        self.caret("One", 3)
        self.keys("ControlOrMeta+Shift+BracketLeft")
        self.caret("One", 0, "Two")
        got = self.page.evaluate("() => { const d = new DataTransfer(); clip('copy', d); return d.getData('text/plain'); }")
        for x in ("One", "aaa", "bbb", "Two"):
            self.assertIn(x, got)
        self.assertEqual(self.visible(), "Title|intro|One|Two|ccc")

    def shown_lines(self):
        """The Markdown view's lines, a fold as ⋯."""
        return self.page.evaluate("[...document.querySelectorAll('#editorHL [data-label], #edHl [data-label], .fold-ph')].length")

    def test_folds_go_with_you_to_another_view(self):
        self.write(FOLDS)
        self.caret("bbb", 1)
        self.keys("ControlOrMeta+Shift+BracketLeft")
        self.caret("One", 3)
        self.keys("ControlOrMeta+Shift+BracketLeft")
        self.assertEqual(self.visible(), "Title|intro|One|Two|ccc")
        self.view("edit")
        self.assertEqual(self.shown_lines(), 1)                    # (Sub is folded in One)
        at = "(() => { const e = document.querySelector('#editor'); return e.value.slice(0, e.selectionStart).split('\\n').pop(); })()"
        self.page.wait_for_function(f"() => {at} === '## One'")
        self.view("visual")
        self.assertEqual(self.visible(), "Title|intro|One|Two|ccc")
        self.keys("ControlOrMeta+Shift+BracketRight")
        self.assertEqual(self.visible(), "Title|intro|One|aaa|Sub|Two|ccc")
        self.view("preview")
        self.view("edit")
        self.assertEqual(self.shown_lines(), 1)
        self.page.locator("#editor").click()                       # and the other way round
        self.page.evaluate("document.querySelector('#editor').setSelectionRange(3, 3)")
        self.keys("ControlOrMeta+Home", "ControlOrMeta+Shift+BracketLeft")
        self.view("visual")
        self.assertEqual(self.visible(), "Title")
        self.keys("ControlOrMeta+Shift+BracketRight")
        self.assertEqual(self.visible(), "Title|intro|One|aaa|Sub|Two|ccc")
        self.caret("ccc", 3)
        self.type("!")                                             # a change goes along
        self.view("edit")
        self.assertEqual(self.shown_lines(), 1)
        self.palette("Unfold all")
        self.assertEqual(self.shown_lines(), 0)
        self.same(FOLDS.replace("ccc", "ccc!"))

    def test_folds_are_there_when_a_document_is_opened_again(self):
        self.write(FOLDS)
        self.caret("One", 3)
        self.keys("ControlOrMeta+Shift+BracketLeft")
        first = self.page.evaluate("document.querySelector('.tab[aria-selected=true], .tab.active')?.dataset.id ?? ''")
        self.page.locator("#newBtn").click()
        self.page.wait_for_function("() => !document.querySelector('#visual').textContent.includes('intro')")
        self.page.locator(f'.tab[data-id="{first}"]').click()
        self.page.wait_for_function("() => document.querySelector('#visual').textContent.includes('intro')")
        self.assertEqual(self.visible(), "Title|intro|One|Two|ccc")
        self.same(FOLDS)

    # ---------- the right mouse button ----------
    def test_the_menu_fits_the_spot(self):
        self.write("Text with [a link](http://x.y) in\n\n```js\ncode\n```\n\n## Head\n\npara\n\n> [!TIP]\n> tip\n\n" + TABLE + "\n---\n\n```mermaid\nflowchart LR\nA-->B\n```\n\nlast\n")
        for s, has, no in (
            ("a", {"linkOpen", "linkEdit", "linkRemove", "paste"}, {"cut", "sortUp"}), (".codeblock code", {"copyCode", "text"}, {"type"}), ("h2", {"fold", "type"}, {"part"}),
            (".callout-body p", {"callout"}, set()), ("td", {"rowAbove", "colAfter", "sortUp", "tableDelete"}, {"type"}), ("hr", {"remove", "copy"}, {"part"}), (".mmd", {"part", "remove"}, set()),
        ):
            with self.subTest(s):
                got = set(self.right(s))
                self.assertLessEqual(has, got)
                self.assertFalse(no & got)
                self.keys("Escape")
                expect(self.page.locator(".menu")).to_have_count(0)
        self.right("td")
        self.pick("rowBelow")
        self.type("new")
        self.assertIn("| b10 | 2 |\n| new |  |\n", self.md())

    def test_the_menu_of_a_footnote(self):
        self.write("text[^1] on\n\n[^1]: the note\n")
        self.assertIn("part", self.right(".fnref"))
        self.keys("Escape")
        self.assertEqual(self.right(".v-notes li"), ["part"])
        self.pick("part")
        self.see(".v-part")

    def test_the_menu_leaves_what_is_selected(self):
        self.write("Some words here\n")
        self.select("words")
        b = self.page.evaluate("(() => { const b = getSelection().getRangeAt(0).getBoundingClientRect(); return [(b.left + b.right) / 2, (b.top + b.bottom) / 2]; })()")
        self.page.mouse.click(*b, button="right")
        self.pick("bold")
        self.same("Some **words** here\n")

    def test_the_menu_deletes_the_block_it_is_for(self):
        mmd, toc, page, rule = "```mermaid\nflowchart LR\nA-->B\n```\n\n", "[toc]\n\n", "![[None]]\n\n", "---\n\n"
        n = 0
        for s, before, block, after in ((".mmd", toc, mmd, page), (".mmd", rule, mmd, rule), (".mmd", "", mmd, page), (".embed", mmd, page, mmd), (".toc", rule, toc, mmd), ("hr", "", rule, toc), (".mmd", "", mmd, "")):
            for how in ("remove", "cut", "Escape", "ControlOrMeta+x"):
                with self.subTest(block=s, before=before, after=after, how=how):
                    n += 1
                    self.write(f"aa\n\n{before}{block}{after}zz{n}\n")
                    self.right(s)
                    if how not in ("remove", "cut"):               # … and what was selected still is, once it is closed
                        self.keys("Escape", "Delete" if how == "Escape" else how)
                    else:
                        self.pick(how)
                    self.same(f"aa\n\n{before}{after}zz{n}\n")

    def test_a_block_selected_with_no_text_beside_it(self):
        """Chromium moves the selection to the page's first text at any key then."""
        mmd = "```mermaid\nflowchart LR\nA-->B\n```\n\n"
        for n, (keys, want) in enumerate(((["Shift", "Delete"], ""), (["ControlOrMeta+c", "Backspace"], ""), (["Enter", "x"], mmd + "x\n\n"), (["ArrowDown", "Delete"], None))):
            with self.subTest(keys):
                self.write(f"aa\n\n[toc]\n\n{mmd}![[None]]\n\nz{n}\n")
                self.right(".mmd")
                self.keys("Escape", *keys)
                self.same(f"aa\n\n[toc]\n\n{mmd}z{n}\n" if want is None else f"aa\n\n[toc]\n\n{want}![[None]]\n\nz{n}\n")
        self.write(f"[toc]\n\n{mmd}![[None]]\n\nend\n")            # … nor any before it
        self.right(".mmd")
        self.keys("Escape", "Delete")
        self.same("[toc]\n\n![[None]]\n\nend\n")

    def test_selected_in_a_link(self):
        self.write("one [two words](http://x.y) three\n")
        self.select("two words", 0, None)
        expect(self.page.locator('[data-pick="link"]')).to_have_attribute("aria-pressed", "true")
        self.assertRegex(self.page.locator('[data-pick="bold"]').get_attribute("title"), r"^Bold \(.*B\)$")
        self.assertLessEqual({"linkOpen", "linkEdit", "linkRemove", "cut", "bold"}, set(self.right("a")))
        self.pick("linkRemove")
        self.same("one two words three\n")

    def test_the_menu_with_shift_is_the_browsers(self):
        self.write("text\n")
        self.page.evaluate("window.took = []; document.addEventListener('contextmenu', e => took.push(e.defaultPrevented))")
        event = "shift => document.querySelector('#visual p').dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, shiftKey: shift, button: 2, clientX: 330, clientY: 180 }))"
        self.page.evaluate(event, True)
        self.assertEqual(self.menu(), [])
        self.page.evaluate(event, False)
        self.assertIn("paste", self.menu())
        self.assertEqual(self.page.evaluate("took"), [False, True])

    @unittest.skipIf(BROWSER != "chromium", "only Chromium lets a test read the clipboard")
    def test_cut_and_paste_from_the_menu(self):
        self.context.grant_permissions(["clipboard-read", "clipboard-write"])
        self.write("Some **bold** words\n\nend\n")
        self.caret("bold", 0, "bold")
        self.see("#visualText")
        self.page.locator("#visual strong").click(button="right")
        self.pick("cut")
        self.same("Some  words\n\nend\n")
        self.caret("end", 3)
        self.page.keyboard.press("Shift+F10")
        self.pick("paste")
        self.same("Some  words\n\nend**bold**\n")

    # ---------- a phone ----------
    @unittest.skipIf(BROWSER == "firefox", "Firefox has no phone to emulate")
    def test_on_a_phone(self):
        self.context.close()
        self.start(viewport={"width": 360, "height": 740}, is_mobile=True, has_touch=True)
        self.page.set_default_timeout(10000)
        self.page.evaluate("m => { const e = document.querySelector('#editor'); e.value = m; e.dispatchEvent(new Event('input', { bubbles: true })); }", "Some words here\n\n" + TABLE + "\n## Part\n\nunder it\n")
        self.view("visual")
        self.caret("words", 0, "words")
        self.see("#visualText")
        b, w = self.page.locator("#visualText").bounding_box(), self.page.evaluate("getSelection().getRangeAt(0).getBoundingClientRect().bottom")
        self.assertGreater(b["y"], w)                              # (the phone's own menu is above)
        self.assertGreaterEqual(b["x"], 0)
        self.assertLessEqual(b["x"] + b["width"], 360)
        self.page.locator("#visual td").nth(2).tap()
        self.page.locator(".v-add-row").tap()
        self.type("new")
        self.assertIn("| a | 1 |\n| new |  |\n", self.md())
        self.page.locator("#visual h2").tap()
        self.page.locator(".v-foldbtn").tap()
        expect(self.page.locator("#visual > p", has_text="under it")).to_be_hidden()
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 360)
        self.see(".v-foldbtn")
        self.page.evaluate("() => { document.querySelector('#visualPane').scrollTop -= 20; }")
        self.page.wait_for_timeout(60)
        self.see(".v-foldbtn")                                     # (it scrolls with its heading)


if __name__ == "__main__":
    unittest.main()
