"""The Visual view and what is around it: what is pasted where, what is copied from the preview, and keys,
folds and Undo that go with the person from one view to another.

In the real app with real keys. DE_BROWSER runs it in firefox or webkit.

    .venv-test/bin/python -m unittest app.tests.test_visual_together
"""

import base64
import unittest

from app.tests.test_visual_tools import PNG, UNDO
from app.tests.test_visual_view import BROWSER, VisualPage, expect, sync_playwright

HEX = PNG.hex()
# As Word writes it: each picture for programs of today and, in an old format, for those of before; and a list's bullet.
OLD = r"{\nonshppict{\pict\picscalex100\wmetafile8\bliptag5{\blipuid 0a0b}" + "\n0100090000\n}}"
PICT = r"{\*\shppict{\pict{\*\picprop\shplid1025{\sp{\sn shapeType}{\sv 75}}}\picscalex99\piccropl0\picw270\pich-5\%sblip\bliptag-1913{\*\blipuid 8dfe12ab}%s}}" + OLD
BULLET = r"{\*\listtable{\*\listpicture{\*\shppict{\pict\pngblip " + "00ff" + "}}}}"
def rtf(*pics):
    return r"{\rtf1\ansi{\fonttbl{\f0 Cali\'62ri;}}" + BULLET + r"\pard Text \{pict\} " + r"\par ".join(pics) + r"\par After}"
def word(*names):
    return "<html><head><style>p{}</style></head><body><h2>Word</h2>" + "".join(f"<p><![if !vml]><img src='file:///C:/Temp/clip_{i}.png' alt='{n}'><![endif]></p>" for i, n in enumerate(names)) + "<p>After</p></body></html>"
GOOD, LINES = PICT % ("png", "\n" + HEX), PICT % ("png", "\n" + "\r\n".join(HEX[i:i + 32] for i in range(0, len(HEX), 32)))
BOLD = ("G b", "<b>G</b> b")
PICTURE = ("", "<img src='http://q.r/a.png' alt='al'>")
CELLS = "| x {} y | b |\n|---|---|\n| c | d |\n"
SELECT = """([a, n, b, m]) => {
  const p = document.querySelector('#preview'), at = (s, k) => {
    const w = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) { const i = w.currentNode.data.indexOf(s); if (i >= 0) return [w.currentNode, i + k]; }
  };
  if (a === null) getSelection().selectAllChildren(p); else getSelection().setBaseAndExtent(...at(a, n), ...at(b, m));
}"""


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class VisualTogetherTest(VisualPage, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.page.set_default_timeout(10000)

    def said(self, text):
        expect(self.page.locator("#toast, .toast").filter(has_text=text).first).to_be_visible()

    def pasted(self, md, at, n, board):
        """What is there after pasting `board` (text, HTML) at place n of the text `at`. Undo takes it back."""
        self.write(md)
        self.caret(at, n)
        self.paste(*board)
        self.page.wait_for_timeout(40)
        got = self.md()
        self.type("K")
        typed = self.md()
        self.keys(UNDO, UNDO)
        self.assertEqual(md, self.md())
        return got, typed

    # ---------- what is pasted where ----------
    def test_pasted_into_a_link_and_into_code(self):
        for md, at, n, board, want, typed in (
            ("x [aabb](u) y\n", "aabb", 2, BOLD, "x [aa**G** bbb](u) y\n", "x [aa**G** bKbb](u) y\n"),
            ("x [aabb](u) y\n", "aabb", 4, BOLD, "x [aabb](u)**G** b y\n", "x [aabb](u)**G** bK y\n"),
            ("x [aabb](u) y\n", "aabb", 2, ("li", "<a href='http://l.m'>li</a>"), "x [aalibb](u) y\n", "x [aaliKbb](u) y\n"),
            ("x [aabb](u) y\n", "aabb", 2, PICTURE, "x [aa![al](http://q.r/a.png)bb](u) y\n", "x [aa![al](http://q.r/a.png)Kbb](u) y\n"),
            ("x [[aabb]] y\n", "aabb", 2, BOLD, "x [[aabb|aaG bbb]] y\n", "x [[aabb|aaG bKbb]] y\n"),
            ("x `aabb` y\n", "aabb", 2, BOLD, "x `aaG bbb` y\n", "x `aaG bKbb` y\n"),
            ("x `aabb` y\n", "aabb", 2, PICTURE, "x `aabb`![al](http://q.r/a.png) y\n", "x `aabb`![al](http://q.r/a.png)K y\n"),
            (CELLS.format("[aabb](u)"), "aabb", 2, BOLD, CELLS.format("[aa**G** bbb](u)"), CELLS.format("[aa**G** bKbb](u)")),
            (CELLS.format("`aabb`"), "aabb", 2, PICTURE, CELLS.format("`aabb`![al](http://q.r/a.png)"), CELLS.format("`aabb`![al](http://q.r/a.png)K")),
        ):
            with self.subTest(md=md, at=n, board=board[1]):
                self.assertEqual((want, typed), self.pasted(md, at, n, board))

    def test_pasted_into_the_title_of_a_callout(self):
        md = "> [!TIP] aabb\n> y\n"
        for board, want in (
            (BOLD, "> [!TIP] aa**G** bbb\n> y\n"),
            (("P\nx", "<p>P</p><ul><li><i>x</i></li></ul>"), "> [!TIP] aaP *x*bb\n> y\n"),
            (PICTURE, "> [!TIP] aabb\n> ![al](http://q.r/a.png)\n>\n> y\n"),
        ):
            with self.subTest(board=board[1]):
                self.assertEqual(want, self.pasted(md, "aabb", 2, board)[0])
        self.assertEqual(md, self.pasted(md, "aabb", 2, ("", "<hr>"))[0])
        self.said("The title of a callout can only hold text and links.")

    def test_a_picture_pasted_into_code_goes_below_it(self):
        self.assertEqual("```\naabb\n```\n\n![al](http://q.r/a.png)\n", self.pasted("```\naabb\n```\n", "aabb", 2, PICTURE)[0])
        self.assertEqual("```\naaG bbb\n```\n", self.pasted("```\naabb\n```\n", "aabb", 2, BOLD)[0])

    def board(self, text, html, rtf=""):
        """Paste where the keyboard is: in the page, or in its Markdown."""
        self.page.evaluate("""([t, h, r]) => { const d = new DataTransfer(), e = new Event('paste', { bubbles: true, cancelable: true });
          d.setData('text/plain', t); d.setData('text/html', h); if (r) d.setData('text/rtf', r);
          Object.defineProperty(e, 'clipboardData', { value: d }); document.activeElement.dispatchEvent(e); }""", [text, html, rtf])

    def test_pictures_that_come_with_text(self):
        data = "<p>a <img src='data:image/png;base64," + base64.b64encode(PNG).decode() + "' alt='in it'> b</p>"
        dot = "<p><b>x</b><img src='data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'></p>"
        pic = r"!\[%s\]\(assets/image-[\d-]+\.png\)"
        for name, html, r, want, says in (
            ("Word", word("one", "two"), rtf(GOOD, LINES), "## Word\n\n" + pic % "one" + "\n\n" + pic % "two" + "\n\nAfter", None),
            ("Word without them", word("one"), "", "## Word\n\nAfter", "1 picture could not be pasted along. To keep it, copy just that picture"),
            ("one that no page can show", word("one", "two"), rtf(PICT % ("emf", "00"), GOOD), "## Word\n\n" + pic % "two" + "\n\nAfter", "1 picture could not"),
            ("another number of them", word("one", "two"), rtf(GOOD), "## Word\n\nAfter", "2 pictures could not be pasted along. To keep one"),
            ("broken off", word("one"), rtf(GOOD)[:-len(OLD) - 30], "## Word\n\nAfter", "1 picture could not"),
            ("not a picture", word("one"), rtf(PICT % ("png", "00ff")), "## Word\n\nAfter", "1 picture could not"),
            ("in the text itself", data, "", "a " + pic % "in it" + " b", None),
            ("one that only keeps a place", dot, "", r"\*\*x\*\*", None),
            ("on a website", "<p>a <img src='https://x.y/a.png' alt='p'></p>", "", r"a !\[p\]\(https://x\.y/a\.png\)", "1 picture stays on its website"),
            ("some of each", word("one") + "<p><img src='https://x.y/a.png'><img src='https://x.y/b.png'></p>", "", None, "1 picture could not be pasted along, and 2 stay on their website"),
        ):
            for view in ("visual", "edit"):
                with self.subTest(name, view=view):
                    self.write("start\n\n")
                    self.page.evaluate("document.querySelector('#toast, .toast').classList.remove('show')")
                    if view == "edit":
                        self.view("edit")
                        self.page.locator("#editor").focus()
                        self.page.keyboard.press("Control+End")
                    else:
                        self.caret("start", 5)
                        self.keys("Enter")
                    self.board("Word After", html, r)
                    if want:
                        self.page.wait_for_function("([w]) => new RegExp('^start\\n\\n' + w + '\\n*$').test(document.querySelector('#editor').value)", arg=[want], timeout=4000)
                    if says:
                        self.said(says)
                    else:
                        expect(self.page.locator("#toast, .toast").first).not_to_contain_class("show")
        self.assertEqual(self.page.evaluate("[...document.querySelectorAll('#preview img, #visual img')].filter(i => /^data|^file/.test(i.src)).length"), 0)

    def test_going_to_another_page_while_pictures_are_saved(self):
        self.write("one\n")
        self.caret("one", 3)
        self.page.evaluate("""() => { const make = createImageBitmap, wait = new Promise(r => { window.go = r; }); window.createImageBitmap = async f => { window.asked = true; await wait; return make(f); }; }""")
        self.board("Word After", word("a"), rtf(GOOD))
        self.page.wait_for_function("() => window.asked")
        self.page.locator("#newBtn").click()
        self.page.wait_for_function("() => document.querySelector('#editor').value === ''")
        self.page.evaluate("window.go()")
        self.said("nothing was pasted")
        self.assertEqual(self.md(), "")

    def test_copied_with_formatting_and_pasted_here(self):
        if BROWSER != "chromium":
            self.skipTest("the clipboard of this browser can't be read")
        self.context.grant_permissions(["clipboard-read", "clipboard-write"])
        md = "# A\n\n```mermaid\nflowchart LR\n  a --> b\n```\n"
        for view, keys in (("visual", ["Control+a"]), ("preview", []), ("edit", [])):        # (all of it selected, or nothing)
            with self.subTest(view):
                self.write(md)
                self.view(view)
                if view == "visual":
                    self.caret("A", 1)
                self.keys(*keys, "Control+Shift+C")
                self.said("copied with formatting")
                self.page.locator("#newBtn").click()
                self.view("edit")
                self.page.locator("#editor").focus()
                self.keys("Control+v")
                self.page.wait_for_function("() => document.querySelector('#editor').value")
                self.assertEqual(self.md().strip(), md.strip())

    def test_a_picture_from_a_file(self):
        for md, want in (
            ("x [aabb](u) y\n", r"^x \[aa!\[s\]\(assets/s\S*\.png\)bb\]\(u\) y\n$"),
            ("x `aabb` y\n", r"^x `aabb`!\[s\]\(assets/s\S*\.png\) y\n$"),
            ("> [!TIP] aabb\n> y\n", r"^> \[!TIP\] aabb\n> !\[s\]\(assets/s\S*\.png\)\n>\n> y\n$"),
        ):
            with self.subTest(md=md):
                self.write(md)
                self.caret("aabb", 2)
                self.page.locator("#imgInput").set_input_files({"name": "s.png", "mimeType": "image/png", "buffer": PNG})
                self.page.wait_for_function("() => document.querySelector('#editor').value.includes('assets/')")
                self.assertRegex(self.md(), want)

    # ---------- links and code ----------
    def test_a_link_to_a_page_gets_another_address(self):
        self.write("a [[Foo]] d\n")
        self.caret("Foo", 1)
        self.keys("ControlOrMeta+k")
        self.page.locator("#linkHref").fill("http://x.y")
        self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(80)
        self.assertEqual("a [Foo](http://x.y) d\n", self.md())

    def test_code_in_a_link_keeps_its_address(self):
        for md, a, b, want in (
            ("x [aa](http://q.r) y\n", "aa", None, "x [`aa`](http://q.r) y\n"),
            ("x [aa](http://q.r) y\n", "x", "y", "`x `[`aa`](http://q.r)` y`\n"),
            ("x [[aa]] y\n", "x", "y", "`x `[[aa]]` y`\n"),
        ):
            with self.subTest(md=md, a=a):
                self.write(md)
                self.caret(a, 0, b or a)
                self.keys("ControlOrMeta+e")
                self.assertEqual(want, self.md())
                self.keys("ControlOrMeta+e")
                self.assertEqual(md, self.md())
        self.write("x [[aa]] y\n")
        self.caret("aa", 0, "aa")
        self.keys("ControlOrMeta+e")
        self.assertEqual("x [[aa]] y\n", self.md())
        self.said("The text of a link to a page can’t be code.")

    def test_deleting_leaves_no_empty_quote_or_item(self):
        table = "| f | b |\n|---|---|\n| c | d |\n\n"
        for md, want in (
            ("```\nf\n```\n\n> g\n\nz\n", "```\nK\n```\n\nz\n"),
            ("```\nf\n```\n\n- g\n- h\n", "```\nK\n```\n\n- h\n"),
            ("```\nf\n```\n\n> gk\n", "```\nK\n```\n\n> k\n"),
            (table + "> [!TIP]\n> g\n\nz\n", "K\n\nz\n"),
            (table + "- g\n- h\n", "K\n\n- h\n"),
        ):
            with self.subTest(md=md):
                self.write(md)
                self.page.evaluate("""() => {
                  const at = s => { const w = document.createTreeWalker(document.querySelector('#visual'), NodeFilter.SHOW_TEXT); while (w.nextNode()) { const i = w.currentNode.data.indexOf(s); if (i >= 0 && !w.currentNode.parentNode.closest('.cb-bar,.callout-title')) return [w.currentNode, i]; } };
                  const a = at('f'), b = at('g');
                  document.querySelector('#visual').focus();
                  getSelection().setBaseAndExtent(a[0], a[1], b[0], b[1] + 1);
                }""")
                self.page.wait_for_timeout(40)
                self.keys("Delete")
                self.type("K")
                self.assertEqual(want, self.md())

    # ---------- copied from the preview ----------
    def preview_to(self, view, md, what):
        """`what` ([text, place, text, place] or None for all) of md copied in the preview, pasted in an empty page."""
        self.write(md)
        self.view("preview")
        self.page.wait_for_timeout(80)
        self.page.evaluate(SELECT, what or [None, 0, None, 0])
        self.keys("ControlOrMeta+c")
        self.view("edit")
        self.page.locator("#editor").fill("z")
        self.view(view)
        if view == "visual":
            self.caret("z", 0, "z")
        else:
            self.page.evaluate("() => { const e = document.querySelector('#editor'); e.focus(); e.select(); }")
        self.keys("ControlOrMeta+v")
        self.page.wait_for_timeout(100)
        got = self.md().rstrip("\n")
        self.view("visual")
        return got

    def test_copied_from_the_preview(self):
        for md, what, want in (
            ("a [[Foo]] b [x](other.md) ![p](a.png) [[#h|t]]\n\n# h\n\n> [!TIP] Hm\n> t", None, None),
            ("```mermaid\nflowchart LR\nA-->B\n```\n\nT\n: d", None, None),
            ("# one **two** three\n", ["two", 1, "three", 2], "**wo** th"),
            ("- aa\n- bb\n- cc\n", ["aa", 1, "bb", 2], "- a\n- bb"),
            ("| a | b |\n|---|---|\n| cc | d |\n| e | ff |\n", ["cc", 0, "ff", 1], "| cc | d |\n| --- | --- |\n| e | ff |"),
            ("> [!TIP] Hm\n> tt\n>\n> uu\n", ["tt", 0, "uu", 1], "> [!TIP]\n> tt\n>\n> u"),
            ("a[^1]\n\n[^1]: nn **oo** p\n", ["nn", 0, " p", 1], "nn **oo**"),
            ("a[^1] b\n\n[^1]: nn", None, None),
        ):
            for view in ("visual", "edit"):
                with self.subTest(md=md, what=what, view=view):
                    self.assertEqual(want or md, self.preview_to(view, md, what))

    def test_footnotes_come_with_their_text(self):
        for md, want in (
            ("z q\n", "z a[^1]q\n\n[^1]: nn\n"),
            ("z q[^1]\n\n[^1]: nn\n", "z a[^1]q[^1]\n\n[^1]: nn\n"),
            ("z q[^1]\n\n[^1]: old\n", "z a[^2]q[^1]\n\n[^1]: old\n[^2]: nn\n"),
        ):
            with self.subTest(md=md):
                self.write(md)
                self.caret("z q", 2)
                self.page.evaluate("""() => {
                  const d = new DataTransfer(); d.setData('text/plain', 'a1'); d.setData('text/markdown', 'a[^1]\\n\\n[^1]: nn');
                  clip('paste', d);
                }""")
                self.page.wait_for_timeout(40)
                self.assertEqual(want, self.md())
                self.keys(UNDO)
                self.assertEqual(md, self.md())

    # ---------- keys ----------
    def test_sideways_into_the_next_line(self):
        tasks, tip = "x\n\n- [ ] ab\n- [ ] cd\n", "x\n\n> [!TIP] My own\n> gg\n"
        for md, at, n, key, want in (
            (tasks, "x", 1, "ArrowRight", "- [ ] Kab\n"), (tasks, "ab", 2, "ArrowRight", "- [ ] Kcd\n"),
            (tasks, "cd", 0, "ArrowLeft", "- [ ] abK\n"), (tasks, "ab", 0, "ArrowLeft", "xK\n"),
            (tip, "x", 1, "ArrowRight", "[!TIP] KMy own\n"), (tip, "gg", 0, "ArrowLeft", "[!TIP] My ownK\n"),
        ):
            with self.subTest(md=md, at=at, key=key):
                self.write(md)
                self.caret(at, n)
                self.keys(key)
                self.type("K")
                self.assertIn(want, self.md())
        self.write(tasks)
        self.caret("ab", 1)
        self.keys(*["Shift+ArrowRight"] * 3)
        self.type("K")
        self.assertEqual("x\n\n- [ ] aKd\n", self.md())

    def test_up_and_down_through_a_callout(self):
        md = "x\n\n> [!TIP] My own\n> gg\n"
        for at, n, keys, want in (
            ("x", 1, ["ArrowDown", "ArrowRight"], "x\n\n> [!TIP] MKy own\n> gg\n"),
            ("x", 1, ["ArrowDown", "ArrowDown"], "x\n\n> [!TIP] My own\n> Kgg\n"),
            ("x", 1, ["ArrowDown", "ControlOrMeta+b"], "x\n\n> [!TIP] **K**My own\n> gg\n"),
            ("gg", 1, ["ArrowUp", "End"], "x\n\n> [!TIP] My ownK\n> gg\n"),
        ):
            with self.subTest(keys=keys):
                self.write(md)
                self.caret(at, n)
                for k in keys:
                    self.keys(k)
                    self.page.wait_for_timeout(30)
                self.type("K")
                self.assertEqual(want, self.md())
        self.write(md[3:])
        self.caret("gg", 1)
        for k in ("ArrowUp", "Home", "ArrowUp"):
            self.keys(k)
            self.page.wait_for_timeout(30)
        self.type("K")
        self.assertEqual("K\n\n" + md[3:], self.md())

    def test_undo_in_a_box_stays_in_the_box(self):
        md = "x\n\n```mermaid\nflowchart LR\nA-->B\n```\n"
        self.write(md)
        self.caret("x", 1)
        self.type("q")
        self.page.locator("#visual .mmd").click()
        area = self.page.locator(".v-part textarea")
        expect(area).to_be_focused()
        self.page.keyboard.type("Z")
        for _ in range(4):
            self.page.keyboard.press(UNDO)
            self.page.wait_for_timeout(20)
        expect(area).to_be_focused()
        self.page.keyboard.type("W")
        self.page.wait_for_timeout(300)
        self.assertEqual(md.replace("x\n", "xq\n").replace("flow", "Wflow"), self.md())
        self.page.keyboard.press("Escape")
        self.keys(UNDO, UNDO, UNDO)
        self.assertEqual(md, self.md())

    # ---------- from one view to another ----------
    def lines(self):
        """The Markdown view's lines, a fold as …"""
        return self.page.evaluate("[...document.querySelectorAll('.hl-in .hl-ln')].map(x => (x.querySelector('.fold-ph') ? '…' : x.textContent.replace(/\\u200b/g, ''))).filter(x => x).join('|')")

    def put(self, n):
        self.page.evaluate("n => { const e = document.querySelector('#editor'); e.focus(); e.setSelectionRange(n, n); }", n)

    def test_what_is_folded_in_the_markdown_comes_back(self):
        md = "# T\n\n- i\n  - j\n\n## One\n\naaa\n\n```\nx\ny\n```\n"
        rest = "|## One|aaa|```|x|y|```"
        for at, type_at, want in (
            (6, None, "# T|- i|…" + rest),
            (6, ("T", 1), "# Tq|- i|…" + rest),
            (6, ("aaa", 1), "# T|- i|…" + rest.replace("aaa", "aqaa")),
            (6, ("i", 1), "# T|- iq|…" + rest),
            (6, ("j", 1), "# T|- i|  - jq" + rest),                 # (not over what was just written)
            (md.index("```"), ("T", 1), "# Tq|- i|  - j|## One|aaa|```|…|```"),
        ):
            with self.subTest(at=at, type_at=type_at):
                self.write(md)
                self.view("edit")
                self.put(at)
                self.keys("ControlOrMeta+Shift+BracketLeft")
                self.assertIn("…", self.lines())
                self.view("visual")
                if type_at:
                    self.caret(*type_at)
                    self.type("q")
                self.view("preview")
                self.view("edit")
                self.page.wait_for_timeout(60)
                self.assertEqual(want, self.lines())

    def test_underlined_headings_fold(self):
        md = "Top\n===\n\nin\n\nSub\nmore\n---\n\nccc\n\n## Atx\n\nddd\n"
        self.write(md)
        self.view("edit")
        for at in ("Sub", "more", "---", "ccc"):
            with self.subTest(at=at):
                self.put(md.index(at) + 1)
                self.keys("ControlOrMeta+Shift+BracketLeft")
                self.assertEqual("Top|===|in|Sub|more|---|…|## Atx|ddd", self.lines())
                self.keys("ControlOrMeta+Shift+BracketRight")
                self.assertEqual(md, self.md())
        b = self.page.locator(".hl-in .hl-ln").nth(6).bounding_box()
        self.page.mouse.move(b["x"] + 20, b["y"] + 8)
        self.page.locator('#editorPane .fold-btn[title^="Fold"]').click()
        self.view("visual")
        expect(self.page.locator("#visual > p", has_text="ccc")).to_be_hidden()
        self.caret("Sub", 1)
        self.type("q")
        self.view("edit")
        self.assertEqual("Top|===|in|Squb|more|---|…|## Atx|ddd", self.lines())
        self.view("visual")
        self.caret("Sq", 1)
        self.keys("ControlOrMeta+Shift+BracketRight")
        self.caret("Top", 1)
        self.keys("ControlOrMeta+Shift+BracketLeft")
        self.view("edit")
        self.assertEqual("Top|===|…", self.lines())

    def test_undo_goes_back_over_the_markdown_view(self):
        self.write("one\n\n- [ ] a\n")
        self.caret("one", 3)
        self.type(" vis")
        self.view("edit")
        self.put(0)
        self.type("md ")
        self.view("preview")
        self.page.wait_for_timeout(60)
        self.page.locator("#preview input[type=checkbox]").click()
        self.view("visual")
        self.caret("md", 1)
        for want in ("one vis\n\n- [ ] a\n", "one\n\n- [ ] a\n"):
            self.keys(UNDO)
            self.same(want)
        self.keys("ControlOrMeta+Shift+z", "ControlOrMeta+Shift+z")
        self.same("md one vis\n\n- [x] a\n")

    def test_a_narrow_window_stays_in_the_visual_view(self):
        self.write("one two\n")
        for start, want in (("visual", ["visual", "visual"]), ("split", ["edit", "split"]), ("edit", ["edit", "edit"])):
            with self.subTest(start=start):
                self.page.set_viewport_size({"width": 1280, "height": 720})
                self.view(start)
                for width, view in zip((500, 1280), want):
                    self.page.set_viewport_size({"width": width, "height": 720})
                    expect(self.page.locator("#app")).to_have_attribute("data-view", view)
        self.page.set_viewport_size({"width": 500, "height": 720})
        self.view("visual")
        self.page.set_viewport_size({"width": 1280, "height": 720})
        expect(self.page.locator("#app")).to_have_attribute("data-view", "visual")


if __name__ == "__main__":
    unittest.main()
