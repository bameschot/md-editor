"""The standalone editor (app/standalone/, built by tools/build_standalone.py): the editor with no
server, keeping pages in the browser or in a folder on disk, installable as a web app.

The build is checked without a browser; the app itself with Playwright (a test-only dependency;
those tests are skipped when it's missing). A folder on disk is stood in for by the browser's
origin-private file system, as md-editor's own tests do.
"""

import functools
import http.server
import json
import os
import re
import tempfile
import threading
import unittest
from pathlib import Path

from app.tools import build_standalone as bs

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

HOSTILE = '"><img src=x onerror="window.__pwned=1">'


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "app"

    def tearDown(self):
        self.tmp.cleanup()

    def test_build_has_the_app_and_nothing_of_the_server(self):
        files = bs.build(self.out)
        for name in ("index.html", "sw.js", "manifest.json", "boot.js", "editor/editor.js", "editor/editor.css", "editor/idbfs.js"):
            self.assertIn(name, files)
        # The server's modules are replaced, and the git, merge and site code isn't shipped at all.
        self.assertIn("export const standalone = true", (self.out / "editor/backend.js").read_text())
        for gone in ("editor/merge.js", "editor/publish.js", "editor/git.css", "site/site.js"):
            self.assertFalse((self.out / gone).exists(), gone)
        html = (self.out / "index.html").read_text()
        self.assertNotIn("/static/", html)
        self.assertNotIn("/api/", html)
        self.assertIn('<body class="mode-edit">', html)
        self.assertIn('http-equiv="Content-Security-Policy"', html)
        self.assertIn("script-src 'self';", html)
        self.assertNotIn('id="site"', html)
        # No inline script may run under that policy: only data blocks (the guides) are inline.
        for tag in re.findall(r"<script\b[^>]*>", html):
            self.assertTrue('src="' in tag or 'type="text/markdown"' in tag, tag)

    def test_service_worker_caches_exactly_the_built_files(self):
        files = bs.build(self.out)
        sw = (self.out / "sw.js").read_text()
        assets = json.loads(re.search(r"const ASSETS = (\[.*?\]);", sw).group(1))
        self.assertEqual(sorted(assets), sorted(["./"] + [f"./{n}" for n in files if n != "sw.js"]))
        version = re.search(r"const VERSION = '([0-9a-f]{12})';", sw).group(1)
        self.assertEqual((self.out / bs.MARK).read_text().strip(), version)
        # The same sources give the same version; a changed file gives another.
        bs.build(self.out)
        self.assertIn(f"'{version}'", (self.out / "sw.js").read_text())

    def test_manifest_and_icons(self):
        bs.build(self.out)
        man = json.loads((self.out / "manifest.json").read_text())
        self.assertEqual(man["display"], "standalone")
        self.assertEqual(man["start_url"], "./")
        for icon in man["icons"]:
            self.assertTrue((self.out / icon["src"]).read_bytes().startswith(b"\x89PNG"), icon["src"])

    def test_stand_ins_export_what_the_editor_imports(self):
        """Every name a shipped module imports from a stand-in is exported by it (else the app won't start)."""
        bs.build(self.out)
        exported = {}
        for f in (self.out / "editor").glob("*.js"):
            text = f.read_text()
            names = set(re.findall(r"^export\s+(?:async\s+)?(?:function\*?|const|let|class)\s+(\w+)", text, re.M))
            for group in re.findall(r"^export\s*\{([^}]*)\}", text, re.M):
                names |= {n.split(" as ")[-1].strip() for n in group.split(",") if n.strip()}
            exported[f.name] = names
        for f in (self.out / "editor").glob("*.js"):
            for group, mod in re.findall(r"^import\s*\{([^}]*)\}\s*from\s*'\./([\w.]+)'", f.read_text(), re.M):
                for n in group.split(","):
                    n = n.strip().split(" as ")[0].strip()
                    if n:
                        self.assertIn(n, exported[mod], f"{f.name} imports {n} from {mod}")

    def test_the_editor_names_the_visual_views_modules(self):
        """editor.js names them all, so they load in one go and not one after another."""
        named = {a or b for a, b in bs.IMPORT.findall((bs.EDITOR / "editor.js").read_text())}
        own = {p.name for p in bs.EDITOR.glob("v*.js")} | {"mdwrite.js", "frontmatter.js"}
        self.assertEqual({n for n in own if f"./{n}" not in named}, set())

    def test_never_replaces_a_folder_it_did_not_make(self):
        self.out.mkdir()
        (self.out / "notes.txt").write_text("mine")
        with self.assertRaises(SystemExit):
            bs.build(self.out)
        self.assertEqual((self.out / "notes.txt").read_text(), "mine")


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class StandaloneUITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name) / "app"
        bs.build(cls.out)
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(cls.out)))
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}/"
        cls.pw = sync_playwright().start()
        exe = os.environ.get("DE_CHROMIUM")
        cls.browser = cls.pw.chromium.launch(executable_path=exe) if exe else cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        self.ctx = self.browser.new_context(viewport={"width": 1280, "height": 800})   # its own storage
        self.page = self.ctx.new_page()
        self.problems = []
        self.page.on("console", lambda m: m.type in ("error", "warning") and self.problems.append(m.text))
        self.page.on("pageerror", lambda e: self.problems.append(str(e)))
        self.page.add_init_script("document.addEventListener('securitypolicyviolation', e => console.error('CSP ' + e.violatedDirective + ' ' + e.blockedURI))")

    def tearDown(self):
        self.ctx.close()
        self.assertEqual(self.problems, [])

    def open(self):
        self.page.goto(self.base)
        self.page.wait_for_selector("html[data-ready]", state="attached")

    def stored(self):
        """Browser storage's files and folders: path -> size (None for a folder)."""
        return self.page.evaluate("""async () => {
          const r = indexedDB.open('docs-editor:standalone:files'); await new Promise(x => { r.onsuccess = x; });
          const q = r.result.transaction('meta').objectStore('meta').getAll(); await new Promise(x => { q.onsuccess = x; });
          r.result.close();
          return Object.fromEntries(q.result.map(e => [e.p, e.d ? null : e.s]));
        }""")

    def new_page(self, text):
        self.page.locator("#newBtn").click()
        self.page.locator("#editor").fill(text)

    def wait_stored(self, pred, what):
        for _ in range(100):
            if pred(self.stored()):
                return
            self.page.wait_for_timeout(100)
        self.fail(f"not stored: {what} (have {self.stored()})")

    def test_browser_storage_keeps_pages_as_files(self):
        p = self.page
        self.open()
        expect(p.locator("#wsName")).to_have_text("Docs Editor")
        expect(p.locator("#docName")).to_have_text("Welcome to Docs Editor")
        self.wait_stored(lambda s: "welcome-to-docs-editor.md" in s, "the welcome page")
        expect(p.locator("#doneBtn")).to_be_hidden()
        expect(p.locator("#gitBtn")).to_be_hidden()
        self.new_page(f"# Setup guide {HOSTILE}\n\nHello **world**.\n\n```mermaid\nflowchart LR\n  A --> B\n```\n")
        self.wait_stored(lambda s: any(k.startswith("setup-guide") for k in s), "the new page")
        expect(p.locator("#preview .mmd svg.mm-svg")).to_be_visible()
        # A folder, and a page moved into it, are a folder and a file.
        p.locator("#newFolderBtn").click()
        p.keyboard.type("Guides")
        p.keyboard.press("Enter")
        self.wait_stored(lambda s: "Guides" in s and s["Guides"] is None, "the folder")
        # Settings are this app's own: md-editor's keys on the same site are never touched.
        keys = p.evaluate("Object.keys(localStorage)")
        self.assertTrue(keys and all(k.startswith("docs-editor:") for k in keys), keys)
        # A reload reads it all back.
        p.reload()
        p.wait_for_selector("html[data-ready]", state="attached")
        expect(p.locator(".doc-list .doc-title", has_text="Setup guide")).to_have_count(1)
        expect(p.locator(".doc-list .folder-name", has_text="Guides")).to_have_count(1)
        self.assertIsNone(p.evaluate("window.__pwned"))

    def test_installable_and_starts_offline(self):
        p = self.page
        self.open()
        p.wait_for_function("navigator.serviceWorker && navigator.serviceWorker.controller !== null || (location.reload(), false)", timeout=15000)
        p.wait_for_selector("html[data-ready]", state="attached")
        self.assertEqual(p.evaluate("window.mdBoot.sw"), "registered")
        # Every file is in the cache, so the app starts with no connection.
        p.wait_for_function("caches.keys().then(k => k.length > 0)")
        self.ctx.set_offline(True)
        p.reload()
        p.wait_for_selector("html[data-ready]", state="attached")
        expect(p.locator("#docName")).to_have_text("Welcome to Docs Editor")
        self.ctx.set_offline(False)
        # ⋯ → Install status: the manifest and icons load.
        p.locator("#moreBtn").click()
        p.get_by_role("menuitem", name="Install status").click()
        expect(p.locator("#statusTable")).to_contain_text("Manifest")
        for label in ("Manifest", "Icon 192x192", "Icon 512x512 maskable", "Service worker state"):
            expect(p.locator("#statusTable tr", has_text=label).locator("td.st-ok")).to_have_count(1)

    def test_line_diffs_are_right_and_bounded(self):
        # diff.js is the editor's own (no node here, so it runs in the page it is built into).
        p = self.page
        self.open()
        out = p.evaluate("""async () => {
          const { diff } = await import('./editor/diff.js');
          const undo = (ops, keep) => ops.filter(([o]) => o === '=' || o === keep).map(([, x]) => x);
          let seed = 7;
          const rnd = n => (seed = (seed * 1103515245 + 12345) % 2147483648) % n;
          for (let t = 0; t < 300; t++) {
            const a = Array.from({ length: rnd(40) }, () => 'l' + rnd(6));
            const b = Array.from({ length: rnd(40) }, () => 'l' + rnd(6));
            const ops = diff(a, b);
            if (undo(ops, '-').join() !== a.join() || undo(ops, '+').join() !== b.join()) return 'wrong: ' + JSON.stringify([a, b]);
          }
          if (diff(['a', 'b', 'c'], ['a', 'x', 'c']).filter(([o]) => o !== '=').length !== 2) return 'not minimal';
          // Two big texts that differ on every line: memory stays bounded, the answer is "replace all".
          const A = Array.from({ length: 10000 }, (_, i) => 'a' + i), B = Array.from({ length: 10000 }, (_, i) => 'b' + i);
          const t0 = performance.now(), big = diff(A, B);
          if (undo(big, '-').length !== 10000 || undo(big, '+').length !== 10000) return 'big: wrong';
          return 'ok ' + Math.round(performance.now() - t0);
        }""")
        self.assertTrue(out.startswith("ok"), out)

    def test_version_history_is_kept_in_the_browser(self):
        p = self.page
        self.open()
        self.new_page("# Plan\n\nFirst draft.\n")
        self.wait_stored(lambda s: "plan.md" in s, "the page")
        # Opening a page keeps a version of it (so do a pause in typing and a large change).
        p.reload()
        p.wait_for_selector("html[data-ready]", state="attached")
        expect(p.locator("#docName")).to_have_text("Plan")
        p.locator("#editor").fill("# Plan\n\nSecond draft, with much more text in it than before.\n")
        p.locator("#moreBtn").click()
        p.get_by_role("menuitem", name="Version history").click()
        expect(p.locator("#histList .hist-item").first).to_be_visible()
        p.locator("#histList .hist-item").first.click()
        expect(p.locator("#histContent")).to_contain_text("First draft")
        p.locator("#histRestore").click()
        expect(p.locator("#editor")).to_have_value(re.compile("First draft"))

    def test_a_folder_on_disk(self):
        p = self.page
        # The origin-private file system stands in for a folder the user picks.
        p.add_init_script("""window.showDirectoryPicker = async () => {
          const root = await navigator.storage.getDirectory();
          return root.getDirectoryHandle('My notes', { create: true });
        };""")
        self.open()
        p.evaluate("""async () => {
          const d = await (await navigator.storage.getDirectory()).getDirectoryHandle('My notes', { create: true });
          const w = await (await d.getFileHandle('readme.md', { create: true })).createWritable();
          await w.write('# Read me\\n\\nOn disk already.\\n'); await w.close();
        }""")
        p.locator("#wsBtn").click()
        p.get_by_role("menuitem", name="Open folder…").click()
        expect(p.locator("#wsName")).to_have_text("My notes")
        expect(p.locator(".doc-list .doc-title", has_text="Read me")).to_have_count(1)
        expect(p.locator(".doc-list .doc-title", has_text="Welcome to Docs Editor")).to_have_count(0)
        self.new_page("# From the editor\n\nWritten to the folder.\n")
        disk = """async () => { const d = await (await navigator.storage.getDirectory()).getDirectoryHandle('My notes');
          const out = []; for await (const [n] of d.entries()) out.push(n); return out.sort(); }"""
        p.wait_for_function(f"({disk})().then(n => n.includes('from-the-editor.md'))", timeout=15000)
        self.assertNotIn("from-the-editor.md", self.stored())
        # The folder opens again after a reload; browser storage is one click away.
        p.reload()
        p.wait_for_selector("html[data-ready]", state="attached")
        expect(p.locator("#wsName")).to_have_text("My notes")
        p.locator("#wsBtn").click()
        p.get_by_role("menuitem", name="Browser storage").click()
        expect(p.locator("#wsName")).to_have_text("Docs Editor")
        expect(p.locator(".doc-list .doc-title", has_text="Welcome to Docs Editor")).to_have_count(1)
        expect(p.locator(".doc-list .doc-title", has_text="Read me")).to_have_count(0)


if __name__ == "__main__":
    unittest.main()
