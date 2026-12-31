"""Tables in the Visual view: typing in cells, rows and columns, and what that does to the Markdown.

Cases as in test_visual_blocks.py. DE_BROWSER runs it in firefox or webkit.

    .venv-test/bin/python -m unittest app.tests.test_visual_tables
"""

import unittest

from app.tests.test_visual_blocks import UNDO, Cases
from app.tests.test_visual_view import BROWSER, HOSTILE, expect, sync_playwright

T = "| a | b |\n|---|---|\n| c | d |\n"
EVEN = "| name | n  |\n|------|---:|\n| abc  | 12 |\n| d    |  3 |\n"
LOOSE = "a|b\n-|:-\nc  | *d*\ne|f\n"                        # as few bars and spaces as can be


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class VisualTablesTest(Cases, unittest.TestCase):
    def bar(self, name):
        """One of the commands of the bar above the table."""
        if name == "tableDelete":
            self.page.locator('#visualTable [data-table="delete"]').click()
            return
        self.page.locator(f'#visualTable [data-table="{"row" if name.startswith("row") else "col"}"]').click()
        self.page.locator(f'.menu [data-name="{name}"]').click()

    # ---------- typing ----------
    def test_only_the_cell_typed_in_changes(self):
        self.cases(
            ("a cell", T, [("caret", "c", 1), ("type", "x")], T.replace("c", "cx")),
            ("the header", T, [("caret", "b", 0), ("type", "x")], T.replace("b", "xb")),
            ("even columns stay so", EVEN, [("caret", "d", 1), ("type", "ef")], EVEN.replace("| d    |", "| def  |")),
            ("… to the right", EVEN, [("caret", "3", 1), ("type", "4")], EVEN.replace("|  3 |", "| 34 |")),
            ("… while it fits", EVEN, [("caret", "d", 1), ("type", "efghi")], EVEN.replace("| d    |", "| defghi |")),
            ("as few bars as can be", LOOSE, [("caret", "e", 1), ("type", "x")], LOOSE.replace("e|", "ex|")),
            ("a bar", T, [("caret", "c", 1), ("type", "|x")], T.replace("c", "c\\|x")),
            ("what begins a list elsewhere", T, [("caret", "c", 0), ("type", "- ")], T.replace("c", "- c")),
            ("a row with a cell missing", "| a | b |\n|---|---|\n| c |\n", [("caret", "c", 1), ("keys", "Tab"), ("type", "x")], "| a | b |\n|---|---|\n| c | x |\n"),
            ("in a list", "- a\n\n  |x|y|\n  |-|-|\n  |1|2|\n- b\n", [("caret", "2", 1), ("type", "3")], "- a\n\n  |x|y|\n  |-|-|\n  |1|23|\n- b\n"),
            ("in a quote, a row more", "> - |x|y|\n>   |-|-|\n>   |1|2|\n>\n> b\n", [("caret", "2", 1), ("keys", "Tab"), ("type", "3")], "> - |x|y|\n>   |-|-|\n>   |1|2|\n>   |3||\n>\n> b\n"),
        )

    def test_formatting_in_cells(self):
        self.cases(
            ("bold", T, [("caret", "c", 0, "c"), ("keys", "ControlOrMeta+b")], T.replace("c", "**c**")),
            ("bold typed", T, [("caret", "c", 1), ("type", " **x** `y|z` w")], T.replace("c", "c **x** `y\\|z` w")),
            ("several cells", T, [("caret", "a", 0, "c"), ("keys", "ControlOrMeta+i")], "| *a* | b |\n|---|---|\n| *c* | d |\n"),
            ("a link to a page", T, [("caret", "c", 1), ("type", " [[New"), ("keys", "Enter")], T.replace("c", "c [[New]]")),
        )

    # ---------- moving ----------
    def test_keys(self):
        self.cases(
            ("Tab", T, [("caret", "a", 0), ("keys", "Tab"), ("type", "x"), ("keys", "Tab"), ("type", "y")], "| a | bx |\n|---|---|\n| cy | d |\n"),
            ("Tab in the last cell: a new row", T, [("caret", "d", 1), ("keys", "Tab"), ("type", "xyz")], T + "| xyz |   |\n"),
            ("Shift+Tab", T, [("caret", "c", 0), ("keys", "Shift+Tab"), ("type", "x"), ("keys", "Shift+Tab", "Shift+Tab"), ("type", "y")], "| ay | bx |\n|---|---|\n| c | d |\n"),
            ("Enter", T, [("caret", "b", 0), ("keys", "Enter"), ("type", "x")], T.replace("d", "dx")),
            ("Enter in the last row: a new one", T, [("caret", "d", 1), ("keys", "Enter"), ("type", "xyz")], T + "|   | xyz |\n"),
            ("… and once more: out", T, [("caret", "d", 1), ("keys", "Enter", "Enter"), ("type", "x")], T + "\nx\n"),
            ("out by key", T + "\nend\n", [("caret", "a", 1), ("keys", "ControlOrMeta+Enter"), ("type", "x")], T + "\nx\n\nend\n"),
            ("above a table that begins the page", T, [("caret", "b", 1), ("keys", "ArrowUp"), ("type", "x")], "x\n\n" + T),
            ("Shift+Enter: a cell is one line", T, [("caret", "c", 1), ("keys", "Shift+Enter"), ("type", "x")], T.replace("c", "cx")),
        )

    def test_deleting(self):
        x = "xx\n\n" + T + "\nyy\n"
        self.cases(
            ("Backspace stays in its cell", T, [("caret", "c", 0), ("keys", "Backspace"), ("type", "x")], T.replace("c", "xc")),
            ("Delete too", T, [("caret", "c", 1), ("keys", "Delete"), ("type", "x")], T.replace("c", "cx")),
            ("a cell emptied", T, [("caret", "c", 1), ("keys", "Backspace")], T.replace("c", " ")),
            ("… and written in", T, [("caret", "c", 1), ("keys", "Backspace"), ("type", "x")], T.replace("c", "x")),
            ("cells selected", T, [("caret", "a", 0, "c"), ("keys", "Delete")], T.replace("c", " ").replace("a", " ")),
            ("typed over", T, [("caret", "c", 0, "d"), ("type", "x")], T.replace("c", "x").replace("d", " ")),
            ("all cells, then the table", x, [("caret", "a", 0, "d"), ("keys", "Delete", "Backspace"), ("type", "z")], "xx\n\nz\n\nyy\n"),
            ("text over a table", x, [("caret", "xx", 1, "y"), ("keys", "Delete")], "xy\n"),
            ("text into a table", x, [("caret", "xx", 1, "c"), ("keys", "Delete")], "x\n\n|  |  |\n|---|---|\n|  | d |\n\nyy\n"),
            ("a table into text", x, [("caret", "b", 0, "y"), ("keys", "Delete")], "xx\n\n| a |  |\n|---|---|\n|  |  |\n\ny\n"),
            ("Backspace after it", x, [("caret", "yy", 0), ("keys", "Backspace")], x),
            ("… twice", x, [("caret", "yy", 0), ("keys", "Backspace", "Backspace")], "xx\n\nyy\n"),
            ("Delete before it, twice", x, [("caret", "xx", 2), ("keys", "Delete", "Delete")], "xx\n\nyy\n"),
        )

    # ---------- rows and columns ----------
    def test_rows_and_columns(self):
        three = "| a | b | c |\n|:-:|---|--:|\n| d | e | f |\n| g | h | i |\n"
        for md, text, to, name, want in [
            (T, "c", None, "rowAbove", "| a | b |\n|---|---|\n| x |   |\n| c | d |\n"),
            (T, "a", None, "rowAbove", "| x |   |\n|---|---|\n| a | b |\n| c | d |\n"),
            (T, "a", None, "rowBelow", "| a | b |\n|---|---|\n| x |   |\n| c | d |\n"),
            (T, "c", None, "rowUp", "| cx | d |\n|---|---|\n| a | b |\n"),
            (T, "a", None, "rowDown", "| c | d |\n|---|---|\n| ax | b |\n"),
            (T, "a", None, "rowDelete", "| cx | d |\n|---|---|\n"),
            (T, "c", None, "colBefore", "|     | a | b |\n|-----|---|---|\n| x   | c | d |\n"),
            (T, "c", None, "colAfter", "| a |     | b |\n|---|-----|---|\n| c | x   | d |\n"),
            (three, "e", None, "colLeft", "| b | a | c |\n|---|:-:|--:|\n| ex | d | f |\n| h | g | i |\n"),
            (three, "e", None, "colRight", "| a | c | b |\n|:-:|--:|---|\n| d | f | ex |\n| g | i | h |\n"),
            (three, "e", None, "colDelete", "| a | c |\n|:-:|--:|\n| d | fx |\n| g | i |\n"),
            (three, "d", "h", "rowDelete", "| ax | b | c |\n|:-:|---|--:|\n"),
            (three, "e", "i", "colDelete", "| a |\n|:-:|\n| dx |\n| g |\n"),
            (three, "b", None, "alignRight", three.replace("|---|", "|--:|").replace("b", "bx")),
            (three, "a", None, "alignCenter", three.replace(":-:", "---").replace("a", "ax")),
            (LOOSE, "f", None, "rowUp", "a|b\n-|:-\ne|fx\nc  | *d*\n"),
            ("p\n\n" + T, "a", None, "tableDelete", "p\n\nx\n"),
            (T, "a", "d", "rowDelete", "x"),
        ]:
            with self.subTest(name, md=md):
                self.write(md)
                self.caret(text, 0 if to else 1, to)
                self.bar(name)
                self.type("x")
                self.same(want)
                self.keys(UNDO, UNDO)
                self.same(md)

    def test_making_tables(self):
        new = "| {} |  |  |\n| --- | --- | --- |\n|  |  |  |\n|  |  |  |\n"
        self.cases(
            ("the button", "x\n\ny\n", [("caret", "x", 1), ("tool", "table"), ("type", "A")], "x\n\n" + new.format("A") + "\ny\n"),
            ("the menu", "x\n", [("caret", "x", 1), ("keys", "Enter"), ("type", "/table"), ("keys", "Enter"), ("type", "A")], "x\n\n" + new.format("A")),
            ("after a quote in a list", "- > q\n- b\n", [("caret", "q", 1), ("keys", "Enter", "Enter"), ("tool", "table"), ("type", "A")],
             "- > q\n\n  | A |  |  |\n  | --- | --- | --- |\n  |  |  |  |\n  |  |  |  |\n- b\n"),
            ("rows by the menu", T, [("caret", "c", 1), ("type", " /row ab"), ("keys", "Escape")], T.replace("c", "c /row ab")),
            ("… chosen", T, [("caret", "c", 1), ("type", "z /below"), ("keys", "Enter"), ("type", "x")], T.replace("c", "cz") + "| x |  |\n"),
        )

    def test_the_bar(self):
        self.write("text\n\n" + T)
        bar = self.page.locator("#visualTable")
        self.caret("text", 1)
        expect(bar).to_be_hidden()
        self.caret("a", 1)
        expect(bar).to_be_visible()
        expect(self.page.locator('#toolbar [data-cmd="heading"]')).to_be_disabled()
        self.page.locator('#visualTable [data-table="row"]').click()
        expect(self.page.locator('.menu [data-name="rowUp"]')).to_have_count(0)          # it is the first
        self.keys("Escape")
        self.caret("a", 0, "d")
        expect(self.page.locator("#visual .v-cell")).to_have_count(4)
        self.view("preview")
        expect(bar).to_be_hidden()
        self.view("visual")
        self.caret("text", 1)
        expect(self.page.locator('#toolbar [data-cmd="heading"]')).to_be_enabled()

    # ---------- pasting ----------
    @unittest.skipIf(BROWSER != "chromium", "only Chromium lets a script make a paste")
    def test_pasting(self):
        sheet = "<table><tr><td>1<td>2<tr><td>3<td><b>4</b></table>"
        self.cases(
            ("cells of a spreadsheet", T, [("caret", "a", 1), ("paste", "1\t2\n3\t4", sheet)], "| 1 | 2 |\n|---|---|\n| 3 | **4** |\n"),
            ("… past the edge", LOOSE, [("caret", "f", 1), ("paste", "1\t2\n3\t4", sheet)], "a|b|  |\n-|:-|---\nc  | *d*|  |\ne|1| 2 \n||3| **4** \n"),
            ("… as text", T, [("caret", "a", 1), ("paste", "1\t2\n3\t4")], "| 1 | 2 |\n|---|---|\n| 3 | 4 |\n"),
            ("… into text", "xy\n", [("caret", "xy", 1), ("paste", "1\t2\n3\t4", sheet)], "x\n\n| 1 | 2 |\n| --- | --- |\n| 3 | **4** |\n\ny\n"),
            ("blocks become one line", T, [("caret", "c", 1), ("paste", "", "<p>1</p><ul><li>2<li><i>3</i></ul>")], T.replace("c", "c1 2 *3*")),
            ("lines become one", T, [("caret", "c", 1), ("paste", "1\n2\n\n3\n")], T.replace("c", "c1 2 3")),
            ("nothing that runs", T, [("caret", "c", 1), ("paste", "x", HOSTILE + "<b>k</b>")], T.replace("c", 'c">**k**')),
        )

    def test_cells_copied(self):
        self.write("| a | *b* | c |\n|---|--:|---|\n| d | e | f |\n\nend\n")
        self.caret("b", 0, "f")
        self.keys("ControlOrMeta+c")
        self.caret("end", 3)
        self.keys("Enter", "ControlOrMeta+v")
        self.same("| a | *b* | c |\n|---|--:|---|\n| d | e | f |\n\nend\n\n| *b* | c |\n| --: | --- |\n| e | f |\n")

    # ---------- the caret, phones, long tables ----------
    def test_the_caret_goes_along_between_the_views(self):
        md = "x\n\n| aa | b\\|b |\n|:--|---|\n| `c|d` | **ee** |\n|| ff |\n\n- |g|hh|\n  |-|-|\n  |i|jj|\n"
        md = md.replace("`c|d`", "`c\\|d`")
        self.write(md)
        for word in ("aa", "ee", "ff", "hh", "jj"):
            with self.subTest(word):
                self.caret(word, 1)
                self.view("edit")
                self.assertEqual(self.page.evaluate("document.querySelector('#editor').selectionStart"), md.index(word) + 1)
                self.view("visual")
                self.type("Z")
                self.same(md.replace(word, word[0] + "Z" + word[1]))
                self.keys(UNDO)
                self.same(md)

    @unittest.skipIf(BROWSER != "chromium", "needs Chromium's input method controls")
    def test_input_methods_in_cells(self):
        self.write(T)
        ime = self.context.new_cdp_session(self.page)
        self.caret("c", 1)
        self.keys("Tab", "Tab")
        for k in (1, 2):
            ime.send("Input.imeSetComposition", {"text": "日本"[:k], "selectionStart": k, "selectionEnd": k})
        ime.send("Input.insertText", {"text": "日本"})
        self.same(T + "| 日本 |   |\n")

    @unittest.skipIf(BROWSER == "firefox", "Firefox can't stand in for a phone")
    def test_a_wide_table_on_a_phone(self):
        self.context.close()
        self.start(viewport={"width": 360, "height": 740}, is_mobile=True, has_touch=True)
        self.write("text\n\n| " + " | ".join(f"column{k}" for k in range(9)) + " |\n" + "|---" * 9 + "|\n" + "| cell " * 9 + "|\n\nend\n")
        self.assertLessEqual(self.page.evaluate("document.querySelector('#visualPane').scrollWidth"), 360)
        self.caret("column0", 1)
        for _ in range(8):
            self.keys("Tab")
        self.type("Q")
        self.assertIn("| column8Q |", self.md())
        x = self.page.evaluate("getSelection().getRangeAt(0).getBoundingClientRect().left")
        self.assertTrue(0 < x < 360, x)                                       # the table scrolled along
        box = self.page.locator("#visualTable").bounding_box()
        self.assertTrue(box["x"] >= 0 and box["x"] + box["width"] <= 360, box)
        self.page.locator('#visualTable [data-table="col"]').tap()
        self.page.locator('.menu [data-name="colDelete"]').tap()
        self.assertNotIn("column8", self.md())


if __name__ == "__main__":
    unittest.main()
