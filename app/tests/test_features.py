"""The feature site (app/features/, built by tools/build_features.py): its pages, with stand-ins for
the pictures (taking those needs the whole app; build_pages.py does it), and the piece to try."""

import contextlib
import functools
import http.server
import io
import json
import os
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from app.tools import build_features as bf
from app.tools import build_pages
from app.tools import build_standalone as bs

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ("page", "health", "history", "news", "editor", "select", "visual", "commands", "diagram", "graph", "slides", "changes", "all", "publish", "conflict",
         "login-github", "login-azure")


CONTRAST = """() => {
  const c = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  const over = list => { c.clearRect(0, 0, 1, 1); for (const x of list) { c.fillStyle = x; c.fillRect(0, 0, 1, 1); } return [...c.getImageData(0, 0, 1, 1).data]; };
  const light = p => { const [r, g, b] = p.slice(0, 3).map(v => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4); return .2126 * r + .7152 * g + .0722 * b; };
  const out = new Set();
  for (const e of document.querySelectorAll('body *')) {
    if (e.closest('svg,.f-skip,:disabled') || !e.getClientRects().length || ![...e.childNodes].some(n => n.nodeType === 3 && n.data.trim())) continue;
    const s = getComputedStyle(e), behind = [];
    for (let x = e; x; x = x.parentElement) behind.unshift(getComputedStyle(x).backgroundColor);
    const a = light(over([...behind, s.color])), b = light(over(behind)), r = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
    if (r < (parseFloat(s.fontSize) >= 24 ? 3 : 4.5)) out.add(e.tagName + '.' + e.className + ' ' + r.toFixed(2) + ' ' + e.textContent.trim().slice(0, 30));
  }
  return [...out];
}"""


def make_site(site: Path) -> Path:
    """The documentation (its headings only) and the standalone app, with the feature site beside them."""
    bs.build(site / "app")
    for md in (ROOT / "docs").rglob("*.md"):
        at = site / md.relative_to(ROOT / "docs").with_suffix(".html")
        at = at.with_name("index.html") if md.name == "README.md" else at
        at.parent.mkdir(parents=True, exist_ok=True)
        heads = re.findall(r"^#{2,6} (.+)$", md.read_text(encoding="utf-8"), re.M)
        ids = (re.sub(r"[^a-z0-9]+", "-", h.lower()).strip("-") for h in heads)
        at.write_text("<title>a page</title>" + "".join(f'<h2 id="{i}"></h2>' for i in ids))
    shots = site / "features" / "shots"
    shots.mkdir(parents=True)
    pixel = (site / "app" / "icon-192.png").read_bytes()
    for name in SHOTS:
        for theme in ("light", "dark"):
            (shots / f"{name}-{theme}.webp").write_bytes(pixel)
    (shots / bf.SIZES).write_text(json.dumps({n: [1920, 1200] for n in SHOTS}))
    bf.build(site, None, keep_shots=True)
    return site / "features"


class BuildTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.site = Path(tmp.name)
        self.out = make_site(self.site)

    def test_pages_are_whole(self):
        used = ""
        for name in bf.PAGES:
            text = (self.out / f"{name}.html").read_text(encoding="utf-8")
            used += text
            self.assertNotIn("{{", text)
            self.assertEqual(text.count("<h1>"), 1, name)
            self.assertIn(f'<a href="{name}.html" aria-current=page>', text)
            for tag in ("section", "div", "a", "p", "span", "ul", "li"):
                self.assertEqual(text.count(f"<{tag}>") + text.count(f"<{tag} "), text.count(f"</{tag}>"), f"{name}: {tag}")
        for shot in SHOTS:
            self.assertIn(f"shots/{shot}-dark.webp", used, "a picture nothing uses")

    def test_the_pictures_it_names_are_the_ones_taken(self):
        code = Path(bf.feature_shots.__file__).read_text(encoding="utf-8")
        for shot in SHOTS:
            self.assertIn(f'"{shot}"', code)

    def test_a_shared_link_shows_what_it_is(self):
        for name in bf.PAGES:
            text = (self.out / f"{name}.html").read_text(encoding="utf-8")
            self.assertIn(f'<meta property="og:url" content="{bf.ADDRESS}{"" if name == "index" else name + ".html"}">', text)
            self.assertIn(f'<meta property="og:image" content="{bf.ADDRESS}shots/share.jpg">', text)
        self.assertIn('"share.jpg"', Path(bf.feature_shots.__file__).read_text(encoding="utf-8"))

    def test_the_documentation_leads_here(self):
        foot = '<div class="site-side-foot"><p>x</p></div>'
        for name in ("index.html", "git/index.html", "app/index.html"):
            (self.site / name).write_text(foot)
        for _ in range(2):                       # (built again beside the same pages: one link)
            bf.build(self.site, None, keep_shots=True)
        for name, to in (("index.html", "features/index.html"), ("git/index.html", "../features/index.html"), ("app/index.html", None)):
            self.assertEqual(re.findall(r'class="site-synced site-tour"><a href="([^"]+)"', (self.site / name).read_text()), [to] if to else [])

    def test_a_link_that_leads_nowhere_stops_the_build(self):
        (self.site / "git" / "publishing.html").unlink()
        with self.assertRaisesRegex(SystemExit, "teamwork.html: ../git/publishing.html"):
            bf.build(self.site, None, keep_shots=True)

    def test_mistakes_in_a_page_stop_the_build(self):
        meta = {n: {"title": "T", "nav": n, "description": "D"} for n in bf.PAGES}
        for body, says in (("{{icon:nope}}", "no icon"), ("{{shot:nope|x}}", "no picture"), ("{{shot:page}}", "say what"), ("{{what}}", "not filled in")):
            with self.subTest(body), self.assertRaisesRegex(SystemExit, says):
                bf.render("index", meta, body, {"page": [1, 1]})

    def test_needs_the_app(self):
        with tempfile.TemporaryDirectory() as empty, self.assertRaisesRegex(SystemExit, "has no app/"):
            bf.build(Path(empty), None)


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class FeatureSiteUITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        make_site(Path(cls.tmp.name))

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass

        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=cls.tmp.name))
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}/features/"
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get("DE_CHROMIUM") or None)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def open(self, name: str, width: int = 1280):
        page = self.browser.new_page(viewport={"width": width, "height": 800})
        self.addCleanup(page.close)
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(errors, []))
        page.goto(self.base + name + ".html")
        return page

    def test_pages_fit_a_phone_and_scroll(self):
        for name in bf.PAGES:
            for width in (360, 1280):
                with self.subTest(name, width=width):
                    page = self.open(name, width)
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                    # (the editor's own page never scrolls; read at once, as what still loads can move the page)
                    self.assertEqual(page.evaluate("(scrollTo({top: 600, behavior: 'instant'}), scrollY)"), 600)

    def test_the_piece_to_try(self):
        page = self.open("index")
        out = page.locator("#tryOut")
        expect(out.locator("h1")).to_have_text("Releasing")
        expect(out.locator("svg.mm-svg")).to_contain_text("Tests pass?")
        page.get_by_role("button", name="Sequence diagram").click()
        expect(out.locator("svg.mm-svg")).to_contain_text("Skipper")
        page.get_by_label("Markdown").fill('# Mine\n\n**bold** <img src=x onerror="window.pwned=1"> [link](https://example.com/)')
        expect(out.locator("h1")).to_have_text("Mine")
        expect(out.locator("strong")).to_have_text("bold")
        expect(out.locator("a[href]")).to_have_attribute("rel", "noopener noreferrer")
        expect(out.locator("img")).to_have_count(0)
        self.assertIsNone(page.evaluate("window.pwned ?? null"))

    def test_what_was_typed_is_kept_while_looking_at_another_example(self):
        page = self.open("index")
        text = page.get_by_label("Markdown")
        text.fill("# Mine")
        page.get_by_role("button", name="Table").click()
        expect(page.locator("#tryOut h1")).to_have_text("Who does what")
        text.fill("# Table of mine")
        page.get_by_role("button", name="A page").click()
        expect(text).to_have_value("# Mine")
        expect(page.locator("#tryOut h1")).to_have_text("Mine")
        page.get_by_role("button", name="Table").click()
        expect(text).to_have_value("# Table of mine")

    def test_nothing_to_press_that_does_nothing(self):
        page = self.open("index")
        page.emulate_media(reduced_motion="reduce")      # (or the page may still be gliding to the text when it is measured)
        page.get_by_label("Markdown").fill("[TOC]\n\n# One\n\n[[Page]] [[#Last|e]] [b](b.md) #tag [c](#last) [d](mailto:a@b.c) note[^1]\n\n" + "text\n\n" * 40 + "## Last\n\n" + "text\n\n" * 40 + "[^1]: why\n")
        out, box = page.locator("#tryOut"), page.locator(".f-try-out")
        expect(out.locator("h2")).to_have_text("Last")
        for what in ("Page", "b", "#tag"):
            expect(out.get_by_text(what, exact=True)).to_have_attribute("title", re.compile("^In the editor, this"))
        self.assertEqual(page.evaluate("document.querySelectorAll('#tryOut :is(a:not([href]), [role=button])').length"), 0)
        box.evaluate("e => e.scrollIntoView({ block: 'center', behavior: 'instant' })")
        at = page.evaluate("scrollY")
        for name, there in (("c", "h2"), ("e", "h2"), ("Last", "h2"), ("Footnote 1", ".footnotes li")):
            box.evaluate("e => { e.scrollTop = 0; }")
            out.get_by_role("link", name=name, exact=True).first.click()
            self.assertTrue(page.evaluate("s => { const a = document.querySelector('#tryOut ' + s).getBoundingClientRect(), b = document.querySelector('.f-try-out').getBoundingClientRect(); return a.top >= b.top && a.top < b.bottom; }", there), name)
        self.assertEqual(page.evaluate("location.hash"), "")
        self.assertLess(abs(page.evaluate("scrollY") - at), 20)

    def test_a_picture_opens_as_it_is_shown(self):
        page = self.open("writing")
        for theme in ("light", "dark", "light"):
            page.emulate_media(color_scheme=theme)
            expect(page.locator(".f-shot").first).to_have_attribute("href", f"shots/visual-{theme}.webp")

    def test_everything_can_be_read(self):
        """The words' contrast with what is behind them, in both themes: also in a callout of each kind."""
        page = self.open("index")
        page.get_by_label("Markdown").fill("\n".join(f"> [!{k}]\n> text\n" for k in ("NOTE", "TIP", "IMPORTANT", "WARNING", "CAUTION")))
        expect(page.locator("#tryOut .callout")).to_have_count(5)
        for theme in ("light", "dark"):
            page.emulate_media(color_scheme=theme)
            self.assertEqual(page.evaluate(CONTRAST), [], theme)


class PagesBuildTest(unittest.TestCase):
    def test_only_this_documentation_gets_the_feature_site(self):
        for args, wanted in (([], 1), (["--no-features"], 0), (["--no-app"], 0), (["--src", "somewhere/else"], 0)):
            with self.subTest(args), tempfile.TemporaryDirectory() as out, contextlib.redirect_stdout(io.StringIO()), \
                    mock.patch.multiple(build_pages, make_checkout=mock.DEFAULT, export_zip=mock.DEFAULT,
                                        start_server=mock.Mock(return_value=(mock.Mock(), "http://x/")), unpack=mock.Mock(return_value=[])), \
                    mock.patch.object(build_pages.build_standalone, "build", return_value=[]), \
                    mock.patch.object(build_pages.build_features, "build", return_value=[]) as build, \
                    mock.patch("sys.argv", ["build_pages.py", "--out", out, *args]):
                build_pages.main()
                self.assertEqual(build.call_count, wanted)


if __name__ == "__main__":
    unittest.main()
