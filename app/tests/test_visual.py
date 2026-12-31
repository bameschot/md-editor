"""Groundwork of the Visual view: the parser's block positions (MD.parse(…, {edit: true})) and the writer
that turns edited blocks back into Markdown (app/web/editor/mdwrite.js).

The code needs a browser's DOM, so it runs in one, with Playwright (a test-only dependency; skipped when
missing), on every Markdown page of this repository, on examples and on random input.

    .venv-test/bin/python -m unittest app.tests.test_visual
"""

import functools
import http.server
import os
import re
import threading
import unittest
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

ROOT = Path(__file__).resolve().parents[2]
EDITOR = ROOT / "app" / "web" / "editor"


def pages():
    """The repository's Markdown files, and the editor's two built-in guides."""
    out = {str(p.relative_to(ROOT)): p.read_text(encoding="utf-8")
           for top in ("app", "docs", "md-editor") for p in sorted((ROOT / top).rglob("*.md")) if ".venv" not in str(p)}
    html = (EDITOR.parent / "editor.html").read_text(encoding="utf-8")
    for m in re.finditer(r'<script type="text/markdown" id="([^"]+)">(.*?)</script>', html, re.S):
        out[m[1]] = m[2]
    return out


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


# What the scripts below share. put(el, from, to): change the text of the first text node that has `from`.
LIB = r"""() => {
window.el = (tag, attrs, ...kids) => { const e = document.createElement(tag); for (const k in attrs) e.setAttribute(k, attrs[k]); e.append(...kids); return e; };
window.random = seed => n => { seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) % n; };
window.texts = root => { const w = document.createTreeWalker(root, 4), out = []; while (w.nextNode()) out.push(w.currentNode); return out; };
window.put = (els, from, to) => { for (const e of els) for (const t of texts(e)) if (t.data.includes(from)) { t.data = t.data.replace(from, () => to); return; } throw new Error('no text ' + from); };
}"""


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class VisualTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(EDITOR)))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.pw = sync_playwright().start()
        exe = os.environ.get("DE_CHROMIUM")
        cls.browser = getattr(cls.pw, os.environ.get("DE_BROWSER", "chromium")).launch(executable_path=exe or None)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.page = self.browser.new_page()
        self.problems = []
        self.page.on("pageerror", lambda e: self.problems.append(str(e)))
        self.page.goto(f"http://127.0.0.1:{self.server.server_port}/README.md")
        self.page.evaluate(LIB)
        self.page.evaluate("async () => { window.W = await import('/mdwrite.js'); window.MD = (await import('/md.js')).MD; }")

    def tearDown(self):
        self.page.close()
        self.assertEqual(self.problems, [])

    def change(self, md, old, new):
        """The Markdown of a one-block text after `old` became `new` on screen."""
        return self.page.evaluate("""([md, from, to]) => {
          const d = MD.parse(md, {edit: true}), html = d.blocks.map(b => b.html).join(''), now = W.elements(html);
          put(now, from, to);
          return W.rewrite(md, W.elements(html), now, {defs: d.defs, style: W.styleOf(md)});
        }""", [md, old, new])

    def written(self, html):
        return self.page.evaluate("html => W.write(W.elements(html))", html)

    # ---------- the parser ----------
    def test_every_line_of_a_page_belongs_to_one_block(self):
        wrong = self.page.evaluate(r"""pages => {
          const out = [];
          for (const [name, text] of Object.entries(pages)) {
            const lines = text.split('\n'), d = MD.parse(text, {edit: true, parts: true}), seen = lines.map(() => 0);
            for (const b of d.blocks) for (let k = b.a; k < b.b; k++) seen[k]++;
            const fm = MD.frontMatter(lines), code = MD.codeLines(lines);
            lines.forEach((l, k) => {
              const def = !code[k] && /^ {0,3}\[[^\]]+\]:|^ {4}/.test(l);
              if (seen[k] > 1 || (!seen[k] && l.trim() && k > fm && !def)) out.push([name, k + 1, l]);
            });
            // The same HTML as without `edit`, but for the notes in it.
            const plain = MD.parse(text, {parts: true}).parts, bare = h => h.replace(/ data-(?:md|info|indented|fold|mark|fn|dropped|raw)="[^"]*"/g, '').replace(/(<(?:div class="(?:table-wrap|embed)"|dl)[^>]*) data-ln="\d+"/g, '$1');
            d.blocks.forEach((b, k) => { if (bare(b.html) !== plain[k]) out.push([name, b.a + 1, 'HTML']); });
          }
          return out;
        }""", pages())
        self.assertEqual(wrong, [])

    def test_the_usual_output_has_no_notes(self):
        html = self.page.evaluate("MD.parse('- a\\n\\n```js\\nx\\n```\\n\\n[x](javascript:y)').html")
        self.assertNotRegex(html, r"data-(mark|info|dropped|md)=")
        self.assertNotIn("javascript", html)

    def test_escaped_backticks_and_backticks_in_tables(self):
        html = lambda md: self.page.evaluate("md => MD.parse(md).html", md)
        self.assertIn(">`a`<", html(r"\`a\`"))
        self.assertIn("<code>a\\</code>", html(r"`a\`"))
        self.assertIn("<td><code>`</code></td><td>b</td>", html("| x | y |\n|---|---|\n| `` ` `` | b |"))
        self.assertIn("<td>` c</td><td>b</td>", html("| x | y |\n|---|---|\n| \\` c | b |"))
        self.assertIn("<td><code>p|q</code></td><td>r|s</td>", html("| x | y |\n|---|---|\n| `p|q` | r\\|s |"))

    # ---------- the pages of this repository ----------
    def test_every_block_survives_and_a_change_touches_nothing_else(self):
        r = self.page.evaluate(r"""pages => {
          const out = {blocks: 0, changes: 0, lost: [], moved: []};
          for (const [name, text] of Object.entries(pages)) {
            const o = {relImg: true, wiki: () => true, embed: t => 'Embedded ' + t}, lines = text.split('\n');
            const d = MD.parse(text, {...o, edit: true});
            o.defs = d.defs; o.style = W.styleOf(text);
            for (const b of d.blocks) {
              out.blocks++;
              const src = lines.slice(b.a, b.b).join('\n'), was = W.elements(b.html);
              if (b.hidden || !W.editable(was, o)) { out.lost.push([name, b.a + 1]); continue; }
              // Two letters typed into a word: they, and nothing else, are what changes in the source.
              const at = els => texts(els[0]).filter(t => /[A-Za-z]{4}/.test(t.data) && !t.parentElement.closest('button,.cb-bar,.embed,.toc,.mmd,.wikilink,.fnref,.callout-title'));
              const n = at(was).length;
              for (let k = 0; k < n; k += k < 3 ? 1 : 9) {
                const now = W.elements(b.html), t = at(now)[k];
                t.data = t.data.replace(/[A-Za-z]{2}(?=[A-Za-z]{2})/, '$&Zq');
                const res = W.rewrite(src, was, now, o);
                out.changes++;
                if (res == null || res.replace('Zq', '') !== src || !res.includes('Zq')) out.moved.push([name, b.a + 1, t.data.slice(0, 60)]);
              }
            }
          }
          return out;
        }""", pages())
        self.assertEqual(r["lost"], [])
        self.assertEqual(r["moved"], [])
        self.assertGreater(r["blocks"], 1000)
        self.assertGreater(r["changes"], 2000)

    def test_the_short_way_is_the_same_as_reading_all_of_it(self):
        """A key within a block parses only that block (within()); what is known of the page is then as after parsing it whole."""
        hard = ("# T\n\n[toc]\n\npara one two\nthree lines\n\n[ref]: http://x.y\n\nsee [ref] and [^1] foot\n\n- [ ] task one\n- [x] task two\n  more text\n\n"
                "- [ ] other list\n\n> quote text\n> - in list\n\n```js\nlet code = 1;\n```\n\nTitle here\n===\n\n|abc|def|\n|-|-|\n|one|two|\n\n"
                "> [!NOTE] Title\n> body text\n\n    indented code\n\n[^1]: note text\n\nlast words\nno blank after\n## Head\n```\nopen code\nmore of it\n")
        r = self.page.evaluate(r"""pages => {
          const out = {tried: 0, short: 0, wrong: []}, KEYS = ['x', '*', '#', '[', '`', '|', ':', ' ', '-', '>', '~', '_', ']', '$', '1', '<', '\\', '!', '='];
          let seed = 7; const rnd = n => { seed = (seed * 48271) % 2147483647; return seed % n; };
          const known = d => JSON.stringify([d.blocks, d.notes, d.headings, d.defs]);
          for (const [name, text0] of Object.entries(pages)) {
            for (const text of name === 'hard' ? [text0, text0.replace(/\n/g, '\r\n')] : [text0]) {
            const o = {relImg: true, wiki: () => true, embed: t => 'Embedded ' + t}, d = MD.parse(text, {...o, edit: true});
            for (let i = 0; i < d.blocks.length; i++) for (let k = 0; k < (name === 'hard' ? 120 : 1); k++) {
              const now = W.elements(d.blocks[i].html), at = now.length ? texts(now[0]).filter(t => t.data.trim() && !t.parentElement.closest('button,.cb-bar,.embed,.toc,.mmd,.wikilink,.fnref')) : [];
              if (!at.length) continue;
              const t = at[rnd(at.length)], p = rnd(t.data.length + 1), key = KEYS[rnd(KEYS.length)];
              t.data = t.data.slice(0, p) + (rnd(5) ? key : '') + t.data.slice(p + (rnd(3) ? 0 : 1));
              const res = W.replaceBlocks(text, d, i, 1, now, o);
              out.tried++;
              if (!res) continue;
              if (res.doc.headings === d.headings) out.short++;
              const next = text.slice(0, res.start) + res.text + text.slice(res.end);
              if (known(res.doc) !== known(MD.parse(next, {...o, edit: true}))) out.wrong.push([name, i, t.data.slice(0, 60)]);
            }
            }
          }
          return out;
        }""", {"hard": hard, **{k: v for k, v in pages().items() if len(v) < 30000}})
        self.assertEqual(r["wrong"][:10], [])
        self.assertGreater(r["tried"], 2000)
        self.assertGreater(r["short"], r["tried"] / 3)

    # ---------- examples ----------
    def test_the_way_it_was_written_stays(self):
        for md, old, new, want in [
            ("A _b_ and __c__ dee", "dee", "e", "A _b_ and __c__ e"),
            ("A _bee_ c", "bee", "bees", "A _bees_ c"),
            ("Title\n=====", "Title", "Titles", "Titles\n====="),
            ("## Two ##", "Two", "Three", "## Three ##"),
            ("one\ntwo  \nthree\\\nfour", "four", "five", "one\ntwo  \nthree\\\nfive"),
            ("* a\n* b\n    * c\n* d", "c", "cc", "* a\n* b\n    * cc\n* d"),
            ("1. a\n1. b\n1. c", "b", "bb", "1. a\n1. bb\n1. c"),
            ("- a\n\n\n- b", "b", "c", "- a\n\n\n- c"),
            ("> a\nlazy\n> c", "c", "d", "> a\nlazy\n> d"),
            ("| a   | b |\n|:----|--:|\n| one | 2 |\n| x | `y` |", "2", "3", "| a   | b |\n|:----|--:|\n| one | 3 |\n| x | `y` |"),
            ("a | b\n--|--\nc | d", "d", "e", "a | b\n--|--\nc | e"),
            ("~~~js title=x\nab\n~~~", "ab", "cd", "~~~js title=x\ncd\n~~~"),
            ("    code\n    more", "more", "less", "    code\n    less"),
            ("[text][ref] and [ref]\n\n[ref]: http://x.y 'T'", "and", "or", None),
            ("<http://x.y> and http://z.y end", "end", "stop", "<http://x.y> and http://z.y stop"),
            ("![[a.png|300]] x", "x", "y", "![[a.png|300]] y"),
            ("[[Page#Part|label]] x", "x", "y", "[[Page#Part|label]] y"),
            ("a <br> end", "end", "c", "a <br> c"),
            ("1\\. not a list \\#tag", "list", "item", "1\\. not a item \\#tag"),
            ("Term\n:   What it is", "What", "That", "Term\n:   That it is"),
            ("> [!tip]+ My title\n> text", "text", "more", "> [!tip]+ My title\n> more"),
            ("[x](javascript:alert) y", "y", "z", "[x](javascript:alert) z"),
        ]:
            with self.subTest(md=md):
                if want is None:      # a definition after the block: the block alone is changed
                    d = self.page.evaluate("""md => { const d = MD.parse(md, {edit: true}), now = W.elements(d.blocks[0].html); put(now, 'and', 'or');
                      const r = W.replaceBlocks(md, d, 0, 1, now); return md.slice(0, r.start) + r.text + md.slice(r.end); }""", md)
                    self.assertEqual(d, md.replace("and", "or"))
                else:
                    self.assertEqual(self.change(md, old, new), want)

    def test_text_that_looks_like_markdown_stays_text(self):
        for new, want in [
            ("# x", "\\# x"), ("- x", "\\- x"), ("1. x", "1\\. x"), ("> x", "\\> x"), ("---", "\\---"),
            ("a*b*c", "a\\*b\\*c"), ("2 * 3 * 4", "2 * 3 * 4"), ("snake_case_name", "snake_case_name"),
            ("`x`", "\\`x\\`"), ("<b>x</b>", "\\<b>x\\</b>"), ("a < b && c", "a < b && c"), ("&amp;", "\\&amp;"),
            ("[x](y)", "\\[x](y)"), ("a [x] y", "a [x] y"), ("C:\\dir\\new", "C:\\dir\\new"), ("a\\*b", "a\\\\\\*b"),
        ]:
            with self.subTest(text=new):
                self.assertEqual(self.change("start", "start", new), want)

    def test_new_blocks(self):
        for html, want in [
            ("<h2>A <em>b</em></h2>", "## A *b*"),
            ("<p><b>bold </b>and <i>it</i></p>", "**bold** and *it*"),
            ("<p><strong>a</strong><strong>b</strong></p>", "**ab**"),
            ("<p><em><strong>a</strong> b</em> c</p>", "_**a** b_ c"),
            ("<p>one<br>two<br></p>", "one\\\ntwo"),
            ("<p><a href='a b.md' title='T'>x</a> <a href='http://x.y'>http://x.y</a></p>", '[x](<a b.md> "T") http://x.y'),
            ("<p><img src='a.png' alt='A'> <img src='b.png' width='40' alt='b.png'></p>", "![A](a.png) ![[b.png|40]]"),
            ("<ul><li>a<ul><li>b</li></ul></li><li><input type='checkbox' checked>c</li></ul>", "- a\n  - b\n- [x] c"),
            ("<ol start='3'><li><p>a</p><p>b</p></li><li>c</li></ol>".replace("<ol", "<ol class='loose'"), "3. a\n\n   b\n\n4. c"),
            ("<ul><li>a</li></ul><ul><li>b</li></ul>", "- a\n\n* b"),
            ("<pre><code class='language-js'>a\n```\nb</code></pre>", "````js\na\n```\nb\n````"),
            ("<table><tr><th>a|b</th><th style='text-align:right'>c</th></tr><tr><td><code>x|y</code></td><td></td></tr></table>",
             "| a\\|b | c |\n| --- | --: |\n| `x\\|y` |  |"),
            ("<blockquote><p>a</p><ul><li>b</li></ul></blockquote>", "> a\n>\n> - b"),
            ("<p></p><p>a</p><p><br></p>", "a"),
        ]:
            with self.subTest(html=html):
                self.assertEqual(self.written(html), want)
                self.assertTrue(self.page.evaluate("html => W.editable(W.elements(html))", html))

    def test_what_a_block_does_not_show_keeps_it_from_being_edited(self):
        hidden = self.page.evaluate("""() => ['- a\\n  [x]: http://y\\n- b', '| a |\\n|---|\\n| b | c |', '- a\\n- b\\n\\n[x]: http://y']
          .map(t => MD.parse(t, {edit: true}).blocks[0].hidden)""")
        self.assertEqual(hidden, [True, True, False])
        # A block whose HTML is not well formed (the marks overlap) is not editable either.
        self.assertFalse(self.page.evaluate("W.elements(MD.parse('***x** y*', {edit: true}).blocks[0].html).every(e => W.write([e]) === '***x** y*')"))

    def test_hostile_text_never_runs(self):
        self.page.evaluate("""() => {
          const md = '"><img src=x onerror="window.__pwned=1"> [a](javascript:window.__pwned=1) x';
          const d = MD.parse(md, {edit: true}), now = W.elements(d.blocks[0].html);
          put(now, ' x', ' <img src=x onerror="window.__pwned=1">');
          return W.rewrite(md, W.elements(d.blocks[0].html), now, {defs: d.defs});
        }""")
        self.page.wait_for_timeout(100)
        self.assertIsNone(self.page.evaluate("window.__pwned ?? null"))

    # ---------- in a document ----------
    def replace(self, text, i, n, html):
        return self.page.evaluate("""([text, i, n, html]) => {
          const r = W.replaceBlocks(text, MD.parse(text, {edit: true}), i, n, W.elements(html));
          return r && text.slice(0, r.start) + r.text + text.slice(r.end);
        }""", [text, i, n, html])

    def test_blocks_in_a_document(self):
        doc = "---\ntitle: T\n---\n# A\ntext\n\n- x\n- y\n\nend\n"
        for i, n, html, want in [
            (1, 1, "<p>new</p>", doc.replace("text", "new")),
            (1, 1, "<p>new</p><p>two</p>", doc.replace("text", "new\n\ntwo")),
            (1, 1, "", doc.replace("text\n\n", "")),
            (0, 0, "<p>first</p>", doc.replace("# A", "\nfirst\n\n# A")),
            (3, 0, "<ul><li>z</li></ul>", doc.replace("end", "* z\n\nend")),
            (4, 0, "<p>last</p>", doc + "\nlast\n"),
            (3, 1, "", doc.replace("\n\nend\n", "\n")),
            (1, 3, "<p>all</p>", "---\ntitle: T\n---\n# A\nall\n"),
        ]:
            with self.subTest(i=i, n=n, html=html):
                self.assertEqual(self.replace(doc, i, n, html), want)
                crlf = lambda t: t.replace("\n", "\r\n")
                self.assertEqual(self.replace(crlf(doc), i, n, html), crlf(want))
        self.assertEqual(self.replace("", 0, 0, "<p>a</p>"), "a")

    def test_what_a_document_cannot_have(self):
        self.assertIsNone(self.replace("- a\n\nb\n\n- c\n", 1, 1, ""))                       # the lists would become one
        self.assertEqual(self.replace("- a\n\nb\n\n- c\n", 0, 3, "<ul><li>a</li><li>c</li></ul>"), "- a\n- c\n")
        self.assertEqual(self.replace("a\n\n[x]: http://y\n\nb\n", 0, 2, "<p>c</p>"), "c\n\n[x]: http://y\n")     # a definition stays

    # ---------- random input ----------
    def test_random_text_and_blocks(self):
        r = self.page.evaluate(r"""() => {
          const R = random(5), P = a => a[R(a.length)];
          const bits = ['*', '**', '_', '__', '`', '``', '~~', '==', '[', ']', '(', ')', '![', '[[', ']]', '<', '>', '<b>', '&amp;', '#', '# ', '#tag', '\\', '|', '- ', '1. ', '+', '---', '===', '> ', '~~~', ': ', 'http://x.y/a_b', 'www.a.b', 'a', 'b', 'word', 'é', '1', '.', '!', ' ', '  ', '\u00a0', '"', '[ ] ', '[x]: u', '[^1]', '[TOC]', '[!NOTE]', '\n'];
          const text = () => Array.from({length: 1 + R(7)}, () => P(bits)).join('');
          const inline = (depth, link) => Array.from({length: 1 + R(4)}, () => {
            const k = R(12);
            return k < 6 || !depth ? text() : k < 10 ? el(P(['strong', 'em', 'del', 'mark']), {}, ...inline(depth - 1, link))
              : k === 10 && !link ? el('a', {href: P(['http://a.b/c', 'x (y).md', 'a_b.md#c'])}, ...inline(depth - 1, true)) : el('code', {}, text().replace(/\n/g, ''));
          });
          const p = () => el('p', {}, ...inline(1));
          const code = () => el('pre', {}, el('code', {class: P(['', 'language-js'])}, P(['x', 'a\n\nb\n', '```\nin\n```', '\ttab', '', '- a', '~~~'])));
          const list = depth => el(P(['ul', 'ol']), {class: P(['', 'loose'])}, ...Array.from({length: 1 + R(4)}, () =>
            el('li', {}, p(), ...(depth && !R(3) ? [list(depth - 1)] : []), ...(R(5) ? [] : [code()]))));
          const table = () => el('table', {}, ...Array.from({length: 1 + R(4)}, (_, k) => el('tr', {}, ...[1, 2].map(() => el(k ? 'td' : 'th', {}, ...inline(1))))));
          const block = depth => { const k = R(depth ? 9 : 6); return k < 3 ? p() : k === 3 ? code() : k === 4 ? table() : k === 5 ? el('h' + (1 + R(6)), {}, ...inline(1)) : k < 8 ? list(depth - 1) : el('blockquote', {}, block(depth - 1), block(depth - 1)); };
          const out = {refused: 0, wrong: []};
          for (let i = 0; i < 2000; i++) {
            const els = Array.from({length: 1 + R(3)}, () => block(2)), want = W.shape(els);
            if (!W.editable(els)) { out.refused++; continue; }
            const md = [W.write(els), W.write(els, {all: true})].map(m => W.shape(W.elements(MD.parse(m, {edit: true}).blocks.map(b => b.html).join(''))));
            if (!md.includes(want)) out.wrong.push(W.write(els));
          }
          return out;
        }""")
        self.assertEqual(r["wrong"], [])
        self.assertLess(r["refused"], 10)     # chains of marks with no space between them (**a***b***c**)


if __name__ == "__main__":
    unittest.main()
