"""Browser tests of the login UI, the editor and the site, with Playwright (a test-only dependency; skipped when missing).

    python -m venv .venv-test && .venv-test/bin/pip install playwright && .venv-test/bin/playwright install chromium
    .venv-test/bin/python -m unittest app.tests.test_browser
"""

import os
import re
import time
import unittest
from pathlib import Path

from app.tests.support import Running, make_config, tempdir

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

HOSTILE = '"><img src=x onerror="window.__pwned=1">'


def type_page(p, text):
    """Replace what the editor holds. A page just opened gets its cursor in the next frame, after its
    title shows: that would undo fill()'s selection, and the text would go behind the old one."""
    p.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r())))")
    p.locator("#editor").fill(text)


class BrowserTest(unittest.TestCase):
    """A browser and a running server per test; no tests of its own."""

    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        # DE_CHROMIUM points at a browser binary when Playwright's own download is not wanted.
        exe = os.environ.get("DE_CHROMIUM")
        cls.browser = getattr(cls.pw, os.environ.get("DE_BROWSER", "chromium")).launch(executable_path=exe or None)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def make_config(self):
        return make_config(self.tmp.name)

    def setUp(self):
        self.tmp = tempdir()
        self.run_ = Running(self.make_config(), *self.running_args()).__enter__()
        self.base = f"http://127.0.0.1:{self.run_.port}"
        self.page = self.browser.new_page()
        self.problems = []
        # A logged-out page asks /api/session and gets the expected 401; anything else counts.
        self.page.on("console", lambda m: m.type in ("error", "warning") and "status of 401" not in m.text and self.problems.append(m.text))
        self.page.on("pageerror", lambda e: self.problems.append(str(e)))
        self.page.add_init_script("document.addEventListener('securitypolicyviolation', e => console.error('CSP ' + e.violatedDirective))")

    def running_args(self):
        return ()

    def tearDown(self):
        self.page.close()
        self.run_.__exit__()
        self.tmp.cleanup()

    def open_editor(self, name="Documents"):
        """Editors land on the site; Edit opens the editor. Wait until it has read the working copy."""
        for _ in range(100):  # the site, or the editor already (an address with ?edit)
            if self.page.locator(".site-home").is_visible() or self.page.locator("#wsName").is_visible():
                break
            self.page.wait_for_timeout(100)
        if self.page.locator(".site-home").is_visible():
            self.page.locator(".site-edit").click()
        expect(self.page.locator("#wsName")).to_have_text(name)
        self.page.wait_for_selector("html[data-ready]", state="attached")

    def log_out(self):
        self.page.locator("#accBtn").click()
        self.page.get_by_role("button", name="Log out", exact=True).click()
        expect(self.page.get_by_label("Access key")).to_be_visible()


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class LoginUITest(BrowserTest):
    def test_register_with_key_log_out_and_back_in(self):
        p = self.page
        p.goto(self.base + "/")
        p.get_by_role("button", name="Register").click()
        p.get_by_label("Invite code").fill(self.run_.app.accounts.create_invite())
        p.get_by_label("Account name").fill("ann")
        p.get_by_label("Display name").fill(HOSTILE)
        p.get_by_label("Commit email").fill("ann@example.com")
        p.get_by_role("button", name="Register").click()
        key = p.locator(".key").inner_text()
        self.assertGreater(len(key), 40)
        p.get_by_role("button", name="I have stored it").click()
        self.open_editor()
        self.assertIsNone(p.evaluate("window.__pwned"))
        self.log_out()
        p.get_by_label("Access key").fill(key)
        p.get_by_role("button", name="Log in").click()
        self.open_editor()
        p.reload()
        self.open_editor()
        # The session ends meanwhile: the same key over the page, which stays as it is.
        p.evaluate("window.__same = true")
        for s in self.run_.app.sessions.all():
            self.run_.app.sessions.delete(s.id)
        dlg = p.locator("#reloginDlg")
        p.evaluate("() => { import('/static/editor/api.js').then(m => m.api('GET', '/api/state')); }")  # not waited for: the login is next
        dlg.get_by_label("Access key").fill(key)
        dlg.get_by_role("button", name="Log in", exact=True).click()
        expect(dlg).to_have_count(0)
        self.assertTrue(p.evaluate("window.__same"), "the page was not loaded again")
        self.assertEqual(self.problems, [])

    def test_wrong_key_shows_an_error(self):
        p = self.page
        p.goto(self.base + "/")
        p.get_by_label("Access key").fill("x" * 43)
        p.get_by_role("button", name="Log in").click()
        expect(p.get_by_role("alert")).to_have_text("That login is not valid.")
        self.assertEqual([m for m in self.problems if "CSP" in m], [])

    def test_empty_fields_and_a_look_at_the_key(self):
        p = self.page
        p.goto(self.base + "/")
        p.get_by_role("button", name="Log in").click()
        expect(p.get_by_role("alert")).to_have_text("Fill in: Access key.")
        field = p.get_by_label("Access key")
        expect(field).to_be_focused()
        p.get_by_role("button", name="Show").click()
        expect(field).to_have_attribute("type", "text")
        p.get_by_role("button", name="Hide").click()
        expect(field).to_have_attribute("type", "password")
        p.get_by_role("button", name="Use a name and secret instead").click()
        expect(p.get_by_label("Account name")).to_be_focused()

    def test_the_page_asked_for_comes_after_the_login(self):
        app = self.run_.app
        key = app.auth.register_local_account(app.accounts.create_invite(), "ann", "Ann", "ann@example.com", "key").access_key
        both = self.browser.new_context()
        self.addCleanup(both.close)
        p, q = both.new_page(), both.new_page()
        for page in (p, q):
            page.goto(self.base + "/search?q=install#there")
        p.get_by_label("Access key").fill(key)
        p.get_by_role("button", name="Log in").click()
        expect(p.locator(".site-home")).to_be_visible()
        self.assertEqual(p.url, self.base + "/search?q=install#there")
        # Another tab that waits at its login goes on by itself when it is looked at.
        q.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(q.locator(".site-home")).to_be_visible()
        q.close()
        # The session ends: the login stands at the same address, and leads back there.
        for s in app.sessions.all():
            app.sessions.delete(s.id)
        p.reload()
        expect(p.get_by_label("Access key")).to_be_visible()
        self.assertEqual(p.url, self.base + "/search?q=install#there")

    def test_a_server_in_trouble(self):
        """It is said, with a way on. It once stayed at "Loading…"."""
        p = self.page
        p.route("**/api/session", lambda r: r.fulfill(status=500, json={"error": "internal error"}))
        p.goto(self.base + "/")
        expect(p.get_by_role("alert")).to_have_text("Internal error.")
        p.unroute("**/api/session")
        p.get_by_role("button", name="Try again").click()
        p.get_by_label("Access key").fill("x")
        p.route("**/api/login/key", lambda r: r.abort())
        p.get_by_role("button", name="Log in").click()
        expect(p.get_by_role("alert")).to_contain_text("The server can’t be reached")
        expect(p.get_by_role("button", name="Log in")).to_be_enabled()

    def test_own_secret_registration(self):
        p = self.page
        p.goto(self.base + "/")
        p.get_by_role("button", name="Register").click()
        p.get_by_label("Invite code").fill(self.run_.app.accounts.create_invite())
        p.get_by_label("Account name").fill("bo")
        p.get_by_label("Commit email").fill("bo@example.com")
        p.get_by_label("I choose my own secret").check()
        p.get_by_label("Your secret").fill("correct horse battery staple")
        p.get_by_role("button", name="Register").click()
        self.open_editor()
        self.assertEqual(self.problems, [])


# Markdown that once got something past the renderer, or stopped it.
HOSTILE_PAGES = [
    r"[x](javascript\:alert\(1\))", "[x]: javascript\\:alert(1)\n\n[x]", r"[x](java\script\:alert\(1\))", r"[x](data\:text/html,x)",
    "![<http://x/onerror=alert(1)//>](data:image/png,x)", "![<http://x/src=//evil.example/p.png?>](https://foo.example/a.png)",
    "[x](<http://y/style=position:fixed;inset:0//>)", "[[<http://x/onclick=alert(1)//>]]", '![`"a`](a.png "t `onerror=alert(1) b` t")',
    "a \0000\0 \0001\0 [ok](https://e.example) `c`", "\x02TOC\x02 <img src=x onerror=alert(1)>",
    "[^constructor] [^__proto__] [constructor] [a][__proto__]\n\n# constructor\n\n# __proto__\n\n[^constructor]: x",
    "- " * 5000 + "x", "> " * 5000 + "x", "```mermaid\nclassDiagram\nclass A {\n+a\u2028b\n}\n```",
]


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class HostileMarkdownTest(BrowserTest):
    def test_pages_carry_no_code(self):
        p = self.page
        p.goto(self.base + "/")
        for src in HOSTILE_PAGES:
            bad = p.evaluate("""async src => {
                const { MD } = await import('/static/editor/md.js'), t = document.createElement('template');
                t.innerHTML = MD.parse(src, { relImg: true, wiki: () => false }).html;
                const bad = [];
                for (const el of t.content.querySelectorAll('*')) {
                    if (/^(script|iframe|object|embed|style|base|form|meta|link)$/i.test(el.tagName)) bad.push(el.tagName);
                    for (const a of el.attributes) {
                        if (/^on/i.test(a.name) || a.name === 'style' || (a.name === 'src' && /evil/.test(a.value))) bad.push(a.name + '=' + a.value);
                        if (a.name === 'href' && /^(javascript|vbscript|data):$/.test(new URL(a.value, 'https://a.example/').protocol)) bad.push(a.name + '=' + a.value);
                    }
                }
                return bad;
            }""", src)
            self.assertEqual(bad, [], src[:80])
        self.assertEqual(self.problems, [])

    def test_no_page_keeps_the_browser_busy(self):
        """Each of these took from ten seconds to for ever: looking for a mark's partner anew from every
        mark, filling up a table's missing cells, repeating what was written once."""
        p = self.page
        p.goto(self.base + "/")
        took = p.evaluate(r"""async () => {
            const { MD } = await import('/static/editor/md.js'), { MM } = await import('/static/editor/mm.js');
            const r = (x, k = 200000) => x.repeat(Math.ceil(k / x.length)), many = (n, f) => Array.from({ length: n }, (_, i) => f(i));
            const pages = {
                headings: r('## Same\n'), stars: r('*a '), three: r('***a** '), pictures: '[a](b) ' + r('![', 49000),
                table: '|' + r('a|', 8000) + '\n|' + r('-|', 8000) + '\n' + r('|a|\n', 16000),
                quotes: '```js\n' + r('"\\') + '\n```', words: '```yaml\n' + r('a') + '\n```',
                attributes: '```html\n' + r('a-') + '\n```', styles: '```css\n' + r('a-') + '\n```', names: '```python\n' + r('a$') + '\n```', contents: r('[toc]\n\n# a\n\n'),
                again: '[a]: data:image/png;base64,' + 'A'.repeat(100000) + '\n\n' + r('![a] ', 49000),
            };
            const drawings = {
                all: 'flowchart TD\n' + many(600, i => 'a' + i).join(' & ') + ' --> ' + many(600, i => 'b' + i).join(' & '),
                long: 'flowchart TD\nA' + '-'.repeat(90000) + '-->B',
                ladder: 'flowchart TD\n' + many(1400, i => `a${i}-->a${i + 1}`).join('\n') + '\n' + many(90, i => `a${i}-->a${1400 - i}`).join('\n'),
            };
            const out = {}, timed = (k, f) => { const t = performance.now(), v = f(); out[k] = [Math.round(performance.now() - t), v]; };
            for (const [k, x] of Object.entries(pages)) timed(k, () => MD.parse(x).html.length);
            for (const [k, x] of Object.entries(drawings)) timed(k, () => MM.render(x).error || 'drawn');
            return out;
        }""")
        for name, (ms, _) in took.items():
            self.assertLess(ms, 5000, name)
        self.assertLess(took["table"][1], 2_000_000)
        self.assertLess(took["again"][1], 5_000_000)
        self.assertIn("too large to draw", took["all"][1])
        self.assertIn("too large to draw", took["ladder"][1])
        self.assertEqual(took["long"][1], "drawn")
        # What people write is as it was: a short row is filled up, a long quote is one.
        self.assertEqual(p.evaluate(r"""async () => {
            const { MD } = await import('/static/editor/md.js');
            return [MD.parse('|a|b|c|\n|-|-|-|\n|1|').html.match(/<td>/g).length, /<em>/.test(MD.parse('*' + 'word '.repeat(5000) + 'end*').html),
                    MD.parse('## Same\n## Same\n## Same 1\n## Same').headings.map(h => h.id).join()];
        }"""), [3, True, "same,same-1,same-1-1,same-2"])
        self.assertEqual(self.problems, [])

    def test_a_page_asks_this_server_for_pictures_only(self):
        """A picture's address can name anything here. Everyone who read the page would start an export."""
        c = self.run_.client()
        self.assertEqual(c.post("/api/register", {"invite": self.run_.app.accounts.create_invite(), "login": "ann", "email": "ann@example.com", "method": "key"})[0], 200)
        publish(self.run_, self.tmp.name, {"a.png": PNG, "README.md": "\n\n".join(["# Home", *(f"![x]({self.base}{x})" for x in (
            "/api/site/export", "/api/logout", "/login/start", "/admin/", "/api/site/raw?path=a.png")), "![rel](a.png)"]).encode()})
        name, value = c.cookie.split("=", 1)
        self.page.context.add_cookies([{"name": name, "value": value, "url": self.base}])
        p, asked = self.page, []
        p.on("request", lambda r: asked.append(r.url.removeprefix(self.base)) if r.resource_type == "image" else None)
        p.goto(self.base + "/")
        expect(p.locator(".site-doc h1")).to_have_text("Home")
        expect(p.locator(".site-doc .site-remote")).to_have_count(4)
        expect(p.locator(".site-doc img")).to_have_count(2)
        p.locator(".site-edit").click()
        p.wait_for_selector("html[data-ready]", state="attached")
        p.wait_for_timeout(500)
        self.assertTrue(asked)
        self.assertEqual([u for u in asked if "/raw?path=a.png" not in u and not u.startswith("blob:") and "/static/" not in u], [])


PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000""1f15c4890000000d49444154789c6360f8cfc0f01f0005000201ffa6a9e1""0000000049454e44ae426082")


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class EditorUITest(BrowserTest):
    """The ported editor on the server's working copy."""

    def login_as(self, login):
        c = self.run_.client()
        st, _, _ = c.post("/api/register", {"invite": self.run_.app.accounts.create_invite(), "login": login, "name": login, "email": f"{login}@example.com", "method": "key"})
        self.assertEqual(st, 200)
        name, value = c.cookie.split("=", 1)
        ctx = self.browser.new_context()
        ctx.add_cookies([{"name": name, "value": value, "url": self.base}])
        page = ctx.new_page()
        page.on("console", lambda m: m.type in ("error", "warning") and self.problems.append(m.text))
        page.on("pageerror", lambda e: self.problems.append(str(e)))
        page.add_init_script("document.addEventListener('securitypolicyviolation', e => console.error('CSP ' + e.violatedDirective))")
        page.goto(self.base + "/")
        self.page = page
        self.open_editor()
        return c, ctx

    def work(self, login):
        acct = next(u.account for u in self.run_.app.mirror.users() if u.login == login)
        return os.path.join(self.run_.app.cfg.data_dir, "users", acct, "work")

    def test_documents_are_saved_to_the_users_own_copy(self):
        _, ann = self.login_as("ann")
        p = self.page
        p.locator("#emptyNew").click()
        type_page(p, "# Setup guide\n\nHello **world**.\n\n```mermaid\nflowchart LR\n  A --> B\n```\n")
        expect(p.locator("#preview svg.mm-svg")).to_have_count(1)
        path = os.path.join(self.work("ann"), "setup-guide.md")
        for _ in range(100):
            if os.path.exists(path):
                break
            p.wait_for_timeout(100)
        with open(path) as f:
            self.assertTrue(f.read().startswith("# Setup guide"))
        p.reload()
        self.open_editor()
        expect(p.locator("#docList")).to_contain_text("Setup guide")
        # Another editor never sees it.
        _, bo = self.login_as("bo")
        expect(self.page.locator("#docList")).not_to_contain_text("Setup guide")
        self.assertFalse(os.path.exists(os.path.join(self.work("bo"), "setup-guide.md")))
        ann.close()
        bo.close()
        self.assertEqual(self.problems, [])

    def test_own_saves_dont_relist_the_files_but_other_pages_do(self):
        c, ctx = self.login_as("ann")
        p = self.page
        p.locator("#emptyNew").click()
        type_page(p, "# Quiet\n\nOne.\n")
        path = os.path.join(self.work("ann"), "quiet.md")
        for _ in range(100):
            if os.path.exists(path):
                break
            p.wait_for_timeout(100)
        lists = []
        p.on("request", lambda r: "/api/fs/tree" in r.url and lists.append(r.url))
        # Typing and saving for a while: no 3-second polling, and our own saves need no new listing.
        for i in range(3):
            p.locator("#editor").press("End")
            p.locator("#editor").type(f" more {i}.")
            p.wait_for_timeout(2500)
        with open(path) as f:
            self.assertIn("more 2.", f.read())
        self.assertEqual(lists, [])
        # Another page of Ann's adds a page: this one hears of it and looks again.
        from app.tests.test_gitcore import put

        c.refresh_csrf()
        put(c, "elsewhere.md", b"# Elsewhere\n")
        expect(p.locator("#docList")).to_contain_text("Elsewhere", timeout=10000)
        self.assertTrue(lists)
        ctx.close()
        self.assertEqual(self.problems, [])

    def test_pictures_come_from_the_working_copy(self):
        c, ctx = self.login_as("ann")
        c.refresh_csrf()
        st, _, _ = c.request("PUT", "/api/fs/file?path=assets%2Fdot.png", PNG, headers={"Content-Type": "application/octet-stream"})
        self.assertEqual(st, 200)
        st, _, _ = c.request("PUT", "/api/fs/file?path=Guide%2Fpics.md", b"# Pics\n\n![dot](../assets/dot.png)\n", headers={"Content-Type": "application/octet-stream"})
        self.assertEqual(st, 200)
        p = self.page
        p.reload()
        self.open_editor()
        expect(p.locator("#docList")).to_contain_text("Guide")
        if not p.locator("#docList").get_by_text("Pics").is_visible():
            p.locator("#docList").get_by_text("Guide").click()
        p.locator("#docList").get_by_text("Pics").click()
        img = p.locator("#preview img")
        expect(img).to_have_attribute("src", re.compile("^blob:"))
        self.assertEqual(img.evaluate("i => i.naturalWidth"), 1)
        ctx.close()
        self.assertEqual(self.problems, [])


    def test_commit_notice_and_update(self):
        import subprocess

        _, ctx = self.login_as("ann")
        p = self.page
        p.locator("#emptyNew").click()
        type_page(p, "# Setup guide\n\nHello.\n")
        expect(p.locator("#gitLabel")).to_have_text("Publish · 1 page")
        self.assertEqual(self.run_.app.gitsvc.repo(next(iter(self.run_.app.gitsvc.repos))).status()["ahead"], 0, "publishing doesn't wait for a commit")
        # Someone else publishes to main.
        repo = self.run_.app.cfg.hosted_repo
        w = os.path.join(self.tmp.name, "other")
        env = {**os.environ, "GIT_AUTHOR_NAME": "Bo", "GIT_AUTHOR_EMAIL": "b@x", "GIT_COMMITTER_NAME": "Bo", "GIT_COMMITTER_EMAIL": "b@x"}
        for args in (["clone", "-q", repo, w],):
            subprocess.run(["git", *args], check=True, env=env)
        with open(os.path.join(w, "intro.md"), "w") as f:
            f.write("# Intro\n")
        for args in (["add", "-A"], ["commit", "-q", "-m", "intro"], ["push", "-q", "origin", "HEAD:main"]):
            subprocess.run(["git", *args], cwd=w, check=True, env=env)
        p.locator("#gitBtn").click()
        p.locator("#pubDetails summary").click()
        expect(p.locator("#pubDetails")).to_contain_text("1 commit not yet on main")
        p.get_by_role("button", name="Check for updates").click()
        expect(p.locator(".pub-note")).to_contain_text("Other people published meanwhile (1 change)")
        p.keyboard.press("Escape")
        expect(p.locator("#gitBarMsg")).to_have_text("Bo published 1 page meanwhile.")
        p.locator("#gitBar").get_by_role("button", name="Update now").click()
        expect(p.locator("#docList")).to_contain_text("Intro")
        expect(p.locator("#gitBar")).to_be_hidden()
        ctx.close()
        self.assertEqual(self.problems, [])


SITE = {
    "README.md": b"# Handbook\n\nStart with [setting up](guide/setup.md#install).\n",
    "guide/README.md": b"# Guide\n",
    "guide/setup.md": b"# Setting up\n\n## Install\n\nRun the installer. #onboarding\n",
    "ops/deploy.md": b"# Deploying\n\n```mermaid\nflowchart LR\n  A[Merge] --> B[Build]\n```\n\nSee [[Setting up]].\n",
}


def publish(run, tmp, files, who="Bo", repo=None):
    import subprocess

    env = {**os.environ, "GIT_AUTHOR_NAME": who, "GIT_AUTHOR_EMAIL": "b@x", "GIT_COMMITTER_NAME": who, "GIT_COMMITTER_EMAIL": "b@x"}
    w = os.path.join(tmp, "other")
    if not os.path.isdir(w):
        subprocess.run(["git", "clone", "-q", repo or run.app.cfg.hosted_repo, w], check=True, env=env, capture_output=True)
    elif subprocess.run(["git", "ls-remote", "--heads", "origin", "main"], cwd=w, capture_output=True, env=env).stdout:
        subprocess.run(["git", "pull", "-q", "--rebase", "origin", "main"], cwd=w, check=True, env=env)
    for p, data in files.items():
        os.makedirs(os.path.dirname(os.path.join(w, p)) or w, exist_ok=True)
        with open(os.path.join(w, p), "wb") as f:
            f.write(data)
    for args in (["add", "-A"], ["commit", "-q", "-m", "docs"], ["push", "-q", "origin", "HEAD:main"]):
        subprocess.run(["git", *args], cwd=w, check=True, env=env)
    run.app.mirror.refresh(force=True)  # not with the next look, in a while


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class SiteUITest(BrowserTest):
    """Read mode: the repository as a documentation site, and switching to the editor and back."""

    login_as, work = EditorUITest.login_as, EditorUITest.work

    def visit(self, login):
        """Logged in, on the site (not the editor)."""
        c = self.run_.client()
        st, _, _ = c.post("/api/register", {"invite": self.run_.app.accounts.create_invite(), "login": login, "name": login, "email": f"{login}@example.com", "method": "key"})
        self.assertEqual(st, 200)
        publish(self.run_, self.tmp.name, SITE)
        name, value = c.cookie.split("=", 1)
        self.page.context.add_cookies([{"name": name, "value": value, "url": self.base}])
        return c

    def test_pages_nav_links_and_diagrams(self):
        self.visit("ann")
        p = self.page
        p.goto(self.base + "/")
        expect(p.locator(".site-doc h1")).to_have_text("Handbook")
        expect(p.locator(".site-tree")).to_contain_text("Guide")
        expect(p.locator("#site")).not_to_contain_text("null")
        # A relative link to a page, with a heading: the site address, scrolled to the heading.
        p.locator(".site-doc").get_by_role("link", name="setting up").click()
        expect(p.locator(".site-doc h1")).to_have_text("Setting up")
        self.assertTrue(p.url.endswith("/docs/guide/setup#install"), p.url)
        expect(p.locator(".site-crumbs")).to_contain_text("guide")
        expect(p.locator(".site-tree [aria-current=page]")).to_have_text("Setting up")
        expect(p.locator(".site-meta")).to_contain_text("Last changed by Bo")
        expect(p.locator(".site-backlinks")).to_contain_text("Handbook")
        expect(p.locator(".site-backlinks")).to_contain_text("Deploying")
        # The tag is a link to its page.
        p.locator(".site-doc a.tag").click()
        expect(p.locator(".site-doc h1")).to_have_text("#onboarding")
        expect(p.locator(".site-doc")).to_contain_text("Setting up")
        # Diagrams render; [[wiki links]] still work.
        p.goto(self.base + "/docs/ops/deploy")
        expect(p.locator(".site-doc .mmd svg")).to_have_count(1)
        p.locator(".site-doc a.wikilink").click()
        expect(p.locator(".site-doc h1")).to_have_text("Setting up")
        # Back and forward, and an address with nothing there.
        p.go_back()
        expect(p.locator(".site-doc h1")).to_have_text("Deploying")
        p.goto(self.base + "/docs/nothing/here")
        expect(p.locator(".site-doc h1")).to_have_text("No page at this address")
        self.assertEqual(self.problems, [])

    def test_edit_done_and_draft(self):
        self.visit("ann")
        p = self.page
        p.goto(self.base + "/docs/guide/setup")
        expect(p.locator(".site-doc h1")).to_have_text("Setting up")
        p.keyboard.press("e")
        expect(p.locator("#docName")).to_have_text("Setting up")
        ed = p.locator("#editor")
        ed.focus()
        p.keyboard.press("ControlOrMeta+ArrowDown")
        p.keyboard.type("\nAsk for VPN access. See [[Depl")
        expect(p.locator(".wl-pop:not(.mc-pop)")).to_be_visible()
        p.keyboard.press("Enter")
        self.assertIn("See [Deploying](../ops/deploy.md)", ed.input_value(), "[[ completion writes a standard relative link")
        p.locator("#doneBtn").click()
        expect(p.locator(".site-draft")).to_be_visible()
        self.assertTrue(p.url.endswith("/docs/guide/setup"), p.url)
        expect(p.locator(".site-doc")).to_contain_text("Ask for VPN access")
        expect(p.locator(".site-tree [aria-current=page] .draft-dot")).to_have_count(1)
        p.locator(".site-doc").get_by_role("link", name="Deploying").click()
        expect(p.locator(".site-doc h1")).to_have_text("Deploying")
        p.locator(".site-search").fill("vpn")
        p.keyboard.press("Enter")
        expect(p.locator(".site-results li")).to_have_count(1)
        expect(p.locator(".site-results .draft-dot")).to_have_count(1)
        self.assertEqual(self.problems, [])

    def test_edit_in_the_visual_view(self):
        self.visit("ann")
        p = self.page
        p.goto(self.base + "/docs/ops/deploy")
        expect(p.locator(".site-doc h1")).to_have_text("Deploying")
        p.keyboard.press("e")
        expect(p.locator("#docName")).to_have_text("Deploying")
        was = p.locator("#editor").input_value()
        p.locator('.seg [data-view="visual"]').click()
        p.locator("#visual h1").click()
        p.keyboard.press("End")
        p.keyboard.type(" safely")
        expect(p.locator("#editor")).to_have_value(was.replace("# Deploying", "# Deploying safely", 1))      # (the field gets it a moment later)
        # The buttons at the top fit on every screen ("Back to reading" and the menu come last), and say what they do.
        expect(p.locator("#gitLabel")).to_have_text("Publish · 1 page")
        size = p.viewport_size
        for width in (900, 768, 761, 760, 481, 480, 390, 360, 320):
            p.set_viewport_size({"width": width, "height": 700})
            self.assertLessEqual(p.evaluate("Math.max(document.documentElement.scrollWidth, document.querySelector('#moreBtn').getBoundingClientRect().right, document.querySelector('#accBtn').getBoundingClientRect().right)"), width, width)
            expect(p.locator('.seg [data-view="visual"]')).to_be_visible()
            self.assertTrue(p.locator("#gitLabel").inner_text().startswith("Publish"), width)
            for text in ("Published", "In review", "Publishing…"):  # what else it says, and it still fits
                right = p.evaluate("""t => { const l = document.querySelector('#gitLabel'), was = [...l.childNodes]; l.replaceChildren(t);
                  const r = Math.max(document.documentElement.scrollWidth, document.querySelector('#accBtn').getBoundingClientRect().right); l.replaceChildren(...was); return r; }""", text)
                self.assertLessEqual(right, width, text)
        p.set_viewport_size(size)
        p.locator("#doneBtn").click()
        expect(p.locator(".site-doc h1")).to_have_text("Deploying safely")
        expect(p.locator(".site-draft")).to_be_visible()
        self.assertEqual(Path(self.work("ann"), "ops/deploy.md").read_text(), was.replace("# Deploying", "# Deploying safely", 1))
        self.assertEqual(self.problems, [])

    def move(self, old, new, message="Tidy up", who="Cy"):
        os.makedirs(os.path.dirname(os.path.join(self.tmp.name, "other", new)), exist_ok=True)
        self.upstream(["mv", old, new], message, who)

    def remove(self, path, message="Tidy up", who="Cy"):
        self.upstream(["rm", "-q", path], message, who)

    def upstream(self, change, message, who):
        import subprocess

        w = os.path.join(self.tmp.name, "other")
        for args in (["pull", "-q", "--rebase", "origin", "main"], change, ["-c", f"user.name={who}", "-c", "user.email=c@x", "commit", "-q", "-m", message], ["push", "-q", "origin", "HEAD:main"]):
            subprocess.run(["git", *args], cwd=w, check=True)
        self.run_.app.mirror.refresh(force=True)

    def test_owner_and_review_date(self):
        self.visit("ann")
        publish(self.run_, self.tmp.name, {
            "late.md": b"---\nowner: [Ann, <b>Bo</b>]\nreview: 2020-01\nreviewed: 2019-01-02\n---\n# Late\n",
            "fine.md": b"---\nowner: ann\nreview: 2999-12-31\n---\n# Fine\n\n[gone](nowhere.md) ![x](assets/x.png)\n"})
        p = self.page
        p.goto(self.base + "/docs/late")
        expect(p.locator(".site-note.late")).to_contain_text("Due for a review since January 31, 2020.")
        expect(p.locator(".site-meta")).to_contain_text("Looked after by Ann, <b>Bo</b>.")
        expect(p.locator(".site-meta")).to_contain_text("Reviewed on January 2, 2019.")
        p.goto(self.base + "/docs/fine")
        expect(p.locator(".site-meta")).to_contain_text("Next review by December 31, 2999.")
        expect(p.locator(".site-note")).to_have_count(0)
        # The health page has them in its lists, for everyone or for one person.
        p.get_by_role("link", name="Documentation health").click()
        expect(p.locator(".site-doc h1")).to_have_text("Documentation health")
        self.assertTrue(p.url.endswith("/health"), p.url)
        section = lambda title: p.locator(".site-h", has=p.locator("h2", has_text=title))
        expect(section("Due for a review")).to_contain_text("Late since January 31, 2020")
        expect(section("Broken links")).to_contain_text("nowhere.md")
        expect(section("Missing pictures")).to_contain_text("assets/x.png")
        self.assertEqual(self.problems, ["Failed to load resource: the server responded with a status of 404 (Not Found)"], "the missing picture itself")
        self.problems.clear()
        expect(section("Pages nothing links to")).to_contain_text("Deploying")
        p.locator(".site-h-pick select").select_option("<b>Bo</b>")
        expect(section("Broken links")).to_have_count(0)
        expect(section("Due for a review")).to_contain_text("Late")
        # Repaired in the editor: gone from the list at once.
        p.goto(self.base + "/docs/fine?edit")
        expect(p.locator("#docName")).to_have_text("Fine")
        p.locator("#editor").fill("# Fine\n")
        p.locator("#doneBtn").click()
        expect(p.locator(".site-draft")).to_be_visible()
        p.get_by_role("link", name="Documentation health").click()
        expect(section("Due for a review")).to_be_visible()
        expect(section("Broken links")).to_have_count(0)
        self.assertEqual(self.problems, [])

    def test_whats_new_and_following(self):
        self.visit("ann")
        p = self.page
        count = p.locator('a[href="/changes"] .site-news-count')
        p.goto(self.base + "/docs/guide/setup")
        follow = p.locator(".site-follow")
        expect(follow).to_have_text("Follow")
        with p.expect_response(lambda r: r.url.endswith("/api/state") and r.request.method == "PUT"):
            follow.click()
        expect(follow).to_have_text("Following")
        p.locator(".site-tree").get_by_role("link", name="Guide").click()
        expect(follow).to_have_text("Follow folder")
        expect(count).to_be_hidden()
        p.wait_for_timeout(1100)  # changes are told apart by the second
        publish(self.run_, self.tmp.name, {"ops/deploy.md": b"# Deploying\n\nNew.\n"})
        p.reload()
        expect(p.locator(".site-doc h1")).to_have_text("Guide")
        expect(count).to_be_hidden()
        publish(self.run_, self.tmp.name, {"guide/setup.md": SITE["guide/setup.md"] + b"\nMore.\n"})
        p.reload()
        expect(count).to_have_text("1")
        p.get_by_role("link", name="What’s new").click()
        expect(p.locator(".site-n")).to_have_count(3)
        expect(p.locator(".site-n-new")).to_have_count(2)
        expect(count).to_be_hidden()
        p.get_by_role("link", name="What you follow").click()
        expect(p.locator(".site-n")).to_have_count(2)
        expect(p.locator(".site-n").first).to_contain_text("Changed Setting up".replace(" ", "", 1))
        # The page moves: it is still followed, and its old address leads to the new one.
        self.move("guide/setup.md", "start/first-day.md")
        p.goto(self.base + "/docs/guide/setup#install")
        expect(p.locator(".site-doc h1")).to_have_text("Setting up")
        self.assertTrue(p.url.endswith("/docs/start/first-day#install"), p.url)
        expect(p.locator(".site-note")).to_contain_text("This page moved here from guide/setup.")
        expect(follow).to_have_text("Following")
        # A link in a page to where it was goes there too.
        p.goto(self.base + "/docs/")
        p.locator(".site-doc").get_by_role("link", name="setting up").click()
        expect(p.locator(".site-doc h1")).to_have_text("Setting up")
        self.assertTrue(p.url.endswith("/docs/start/first-day#install"), p.url)
        p.go_back()
        expect(p.locator(".site-doc h1")).to_have_text("Handbook")
        expect(p.locator(".site-note")).to_have_count(0)
        # Stop following it; that holds after a reload.
        p.goto(self.base + "/changes?show=followed")
        p.locator(".site-n-follows summary").click()
        with p.expect_response(lambda r: r.url.endswith("/api/state") and r.request.method == "PUT"):
            p.get_by_role("button", name="Stop following").click()
        expect(p.locator(".site-doc")).to_contain_text("You follow nothing yet")
        p.reload()
        expect(p.locator(".site-doc")).to_contain_text("You follow nothing yet")
        self.assertEqual(self.problems, [])

    def test_a_deleted_page_and_an_old_edit_address(self):
        self.visit("ann")
        p = self.page
        self.move("guide/setup.md", "first.md")
        publish(self.run_, self.tmp.name, {"short.md": b"# Short\n"})
        self.remove("short.md", who="Di")
        p.goto(self.base + "/docs/short")
        expect(p.locator(".site-doc h1")).to_have_text("No page at this address")
        expect(p.locator(".site-doc")).to_contain_text("It was deleted by Di just now.")
        p.goto(self.base + "/docs/guide/setup?edit")
        expect(p.locator("#docName")).to_have_text("Setting up")
        self.assertEqual(self.problems, [])


DEPLOY = (b"# Deploying\n\nEvery merge deploys to staging.\n\n## The pipeline\n\n```mermaid\nflowchart LR\n  A[Merge] --> B[Build]\n```\n\n"
          b"## Rolling back\n\nUse the previous tag.\n")


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class MergeUITest(BrowserTest):
    """Conflicts in an update are resolved in the editor; versions come from git."""

    login_as, work = EditorUITest.login_as, EditorUITest.work

    def test_resolve_conflicts_in_the_editor(self):
        c, ctx = self.login_as("ann")
        publish(self.run_, self.tmp.name, {"ops/deploy.md": DEPLOY})
        acct = next(u.account for u in self.run_.app.mirror.users() if u.login == "ann")
        r = self.run_.app.gitsvc.repo(acct)
        r.update()
        from app.tests.test_gitcore import put

        c.refresh_csrf()

        put(c, "ops/deploy.md", DEPLOY.replace(b"B[Build]", b"B[Build] --> T{Tests}"))
        r.commit()
        publish(self.run_, self.tmp.name, {"ops/deploy.md": DEPLOY.replace(b"B[Build]", b"B[Build] --> P[Production]").replace(b"previous tag.", b"previous tag, then tell the team.")})
        p = self.page
        p.locator("#gitBtn").click()
        p.locator("#pubDetails summary").click()
        p.get_by_role("button", name="Check for updates").click()
        expect(p.locator(".pub-note")).to_contain_text("Other people published meanwhile")
        p.keyboard.press("Escape")
        p.locator("#gitBar").get_by_role("button", name="Update now").click()
        dlg = p.locator(".merge-dlg")
        expect(dlg).to_be_visible()
        expect(dlg.locator(".mg-conflict .mg-ours svg")).to_have_count(1)
        expect(dlg.locator(".mg-conflict .mg-theirs svg")).to_have_count(1)
        expect(dlg.get_by_role("button", name="Finish update")).to_be_disabled()
        # Not now: nothing changed, and the banner brings the view back.
        dlg.get_by_role("button", name="Not now").click()
        expect(dlg).to_have_count(0)
        p.locator("#gitBar").get_by_role("button", name="Resolve").click()
        dlg = p.locator(".merge-dlg")
        dlg.get_by_role("button", name="Edit…").click()
        dlg.locator("textarea").fill("```mermaid\nflowchart LR\n  A[Merge] --> B[Build] --> T{Tests} --> P[Production]\n```\n\n")
        dlg.get_by_role("button", name="Use this").click()
        dlg.get_by_role("button", name="Finish update").click()
        expect(dlg).to_have_count(0)
        expect(p.locator("#gitBar")).to_be_hidden()
        with open(os.path.join(self.work("ann"), "ops", "deploy.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("T{Tests} --> P[Production]", text)
        self.assertIn("then tell the team", text, "the part only main changed came along")
        self.assertNotIn("<<<<<<<", text)
        ctx.close()
        self.assertEqual([m for m in self.problems if "status of 409" not in m], [])

    def test_history_in_the_site_and_the_editor(self):
        c, ctx = self.login_as("ann")
        publish(self.run_, self.tmp.name, {"ops/deploy.md": DEPLOY})
        publish(self.run_, self.tmp.name, {"ops/deploy.md": DEPLOY.replace(b"previous tag.", b"previous release tag.")})
        acct = next(u.account for u in self.run_.app.mirror.users() if u.login == "ann")
        self.run_.app.gitsvc.repo(acct).update()
        p = self.page
        p.goto(self.base + "/docs/ops/deploy")
        p.locator(".site-meta").get_by_role("link", name="History").click()
        expect(p.locator(".site-versions li")).to_have_count(2)
        expect(p.locator(".site-v-doc .mmd svg")).to_have_count(1)
        p.locator(".site-versions li").nth(1).locator("a").click()
        expect(p.locator(".site-versions li").nth(1).locator("a")).to_have_attribute("aria-current", "true")
        p.get_by_role("link", name="Changes since").click()
        expect(p.locator(".site-diff .add")).to_contain_text("previous release tag")
        expect(p.locator(".site-diff .del")).to_contain_text("previous tag.")
        # The editor's history: the same versions, and restore.
        p.goto(self.base + "/docs/ops/deploy")
        expect(p.locator(".site-article h1")).to_have_text("Deploying")  # the site's keys are listened to from here on
        p.keyboard.press("e")
        expect(p.locator("#docName")).to_have_text("Deploying")
        p.locator("#moreBtn").click()
        p.get_by_role("menuitem", name="Version history").click()
        expect(p.locator("#histList .hist-item")).to_have_count(2)
        p.locator("#histList .hist-item").nth(1).click()
        expect(p.locator("#histContent .diff")).to_contain_text("previous tag.")
        p.locator("#histRestore").click()
        expect(p.locator("#editor")).to_have_value(re.compile("Use the previous tag\\."))
        ctx.close()
        self.assertEqual(self.problems, [])


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class PublishUITest(BrowserTest):
    """Publishing a draft from the branch panel: one commit on main, conflicts resolved on the way."""

    login_as, work = EditorUITest.login_as, EditorUITest.work

    def test_publish_after_resolving_conflicts(self):
        from app.tests.test_gitcore import git, put

        c, ctx = self.login_as("ann")
        app = self.run_.app
        publish(self.run_, self.tmp.name, {"ops/deploy.md": DEPLOY})
        acct = next(u.account for u in app.mirror.users() if u.login == "ann")
        app.gitsvc.repo(acct).update()
        c.refresh_csrf()
        put(c, "ops/deploy.md", DEPLOY.replace(b"previous tag.", b"previous tag, said Ann."))
        put(c, "ops/checklist.md", b"# Release checklist\n\n- [ ] Tag it\n")
        app.gitsvc.repo(acct).commit()
        publish(self.run_, self.tmp.name, {"ops/deploy.md": DEPLOY.replace(b"previous tag.", b"previous tag, said Bo.")})
        before = git("--git-dir", app.cfg.hosted_repo, "rev-parse", "main")
        p = self.page
        p.goto(self.base + "/docs/ops/checklist")
        expect(p.locator(".site-draft")).to_have_text("Draft")
        p.keyboard.press("e")
        p.locator("#gitBtn").click()
        dlg = p.locator(".pub-dlg")
        expect(dlg.locator(".pub-files > li")).to_have_count(2)
        expect(dlg).to_contain_text("2 pages changed")
        expect(dlg).to_contain_text("Release checklist")
        expect(dlg.locator("#pubAsk")).to_be_visible()  # also without pull requests
        expect(dlg).not_to_contain_text("[object")
        dlg.locator("#pubTitle").fill("Add the release checklist")
        dlg.locator("#pubGo").click()
        # Main changed the same lines: the resolution view first, then publishing goes on.
        merge = p.locator(".merge-dlg")
        expect(merge).to_be_visible()
        merge.locator(".mg-conflict").first.get_by_role("button", name="Use yours").click()
        merge.get_by_role("button", name="Finish update").click()
        expect(dlg).to_contain_text("Everyone can see it now")
        expect(dlg).to_contain_text("2 pages are published.")
        expect(p.locator("#gitLabel")).to_have_text("Published")
        self.assertEqual(git("--git-dir", app.cfg.hosted_repo, "log", "-1", "--format=%s|%an", "main"), "Add the release checklist|ann")
        self.assertEqual(git("--git-dir", app.cfg.hosted_repo, "rev-list", "--count", f"{before}..main"), "1")
        self.assertIn("said Ann", git("--git-dir", app.cfg.hosted_repo, "show", "main:ops/deploy.md"))
        # The site has it as published now: no draft marks.
        p.goto(self.base + "/docs/ops/checklist")
        expect(p.locator(".site-article h1")).to_have_text("Release checklist")
        expect(p.locator(".site-draft")).to_have_count(0)
        expect(p.locator(".draft-dot")).to_have_count(0)
        ctx.close()
        self.assertEqual([m for m in self.problems if "status of 409" not in m], [])

    def test_comments_are_kept_in_the_page(self):
        from app.tests.test_gitcore import git, put

        repo = self.run_.app.cfg.hosted_repo
        publish(self.run_, self.tmp.name, {"ops/deploy.md": DEPLOY})
        c, ctx = self.login_as("ann")
        self.run_.app.gitsvc.repo(next(u.account for u in self.run_.app.mirror.users() if u.login == "ann")).update()
        p = self.page
        p.goto(self.base + "/docs/ops/deploy?edit")
        expect(p.locator("#docName")).to_have_text("Deploying")
        p.locator('.seg button[data-view="visual"]').click()
        # Two comments on the page, one of them resolved.
        p.locator("#commentsBtn").click()
        pane = p.locator("#commentsPane")
        pane.get_by_role("button", name="Comment on the whole page").click()
        for k, words in enumerate(("Who keeps this?", "Done with")):
            if k:
                p.locator("#visual p", has_text="Use the previous tag").click()
                p.keyboard.press("Control+Alt+m")
            p.keyboard.type(words)
            p.keyboard.press("Control+Enter")
            expect(pane.locator(".cm.is-at p").last).to_have_text(words)
        expect(pane.locator(".cm b").first).to_have_text("ann")  # (the account's name: nobody is asked)
        pane.locator(".cm", has_text="Done with").get_by_role("button", name="Resolve").click()
        expect(p.locator("#saveState")).to_have_text(re.compile("Saved|All changes"))
        # What changed are only comments; that is not a change of the text.
        p.locator("#changesBtn").click()
        expect(p.locator("#changesPane")).to_contain_text("Only comments changed in this page.")
        p.locator("#gitBtn").click()
        dlg = p.locator(".pub-dlg")
        expect(dlg).to_contain_text("1 open comment stays with the pages")
        dlg.locator("#pubTitle").fill("Ask who keeps it")
        dlg.locator("#pubGo").click()
        expect(dlg).to_contain_text("Everyone can see it now")
        text = git("--git-dir", repo, "show", "main:ops/deploy.md")
        self.assertIn("ann, ", text)
        self.assertIn("Who keeps this?", text)
        self.assertNotIn("Done with", text, "what is resolved goes")
        p.keyboard.press("Escape")
        p.locator("#commentsBtn").click()
        expect(pane.locator(".cm")).to_have_count(1)
        expect(pane.locator(".cm-done")).to_be_hidden()
        # The site doesn't show them.
        p.goto(self.base + "/docs/ops/deploy")
        expect(p.locator(".site-article h1")).to_have_text("Deploying")
        expect(p.locator(".site-article")).not_to_contain_text("Who keeps this")
        # The same paragraph and the comments changed on both sides: a choice about the paragraph, and all the comments.
        c.refresh_csrf()
        put(c, "ops/deploy.md", text.replace("previous tag.", "previous tag, said Ann.").replace("keeps this?", "keeps this?\nann, 2027-01-04 10:00 UTC: I do.").encode())
        publish(self.run_, self.tmp.name, {"ops/deploy.md": text.replace("previous tag.", "previous tag, said Bo.").replace("\n-->", "\n\n[bo12] on the page\nBo, 2027-01-04 11:00 UTC: And this?\n-->").encode()})
        p.goto(self.base + "/docs/ops/deploy?edit")
        expect(p.locator("#docName")).to_have_text("Deploying")
        p.locator("#gitBtn").click()
        dlg.locator("#pubGo").click()
        merge = p.locator(".merge-dlg")
        expect(merge.locator(".mg-conflict")).to_have_count(1)
        expect(merge).not_to_contain_text("comments")
        merge.get_by_role("button", name="Use yours").click()
        merge.get_by_role("button", name="Finish update").click()
        expect(dlg).to_contain_text("Everyone can see it now")
        text = git("--git-dir", repo, "show", "main:ops/deploy.md")
        for said in ("said Ann.", "Who keeps this?", "UTC: I do.", "UTC: And this?"):
            self.assertIn(said, text)
        ctx.close()
        self.assertEqual([m for m in self.problems if "status of 409" not in m], [])


GUIDE = b"# Guide\n\nStep one.\n\n## Later\n\nStep two.\n"


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class PresenceOfflineUITest(BrowserTest):
    """Who else has a page open; saving without a connection, merged or resolved when it is back."""

    login_as, work = EditorUITest.login_as, EditorUITest.work

    def open_guide(self, login):
        c, ctx = self.login_as(login)
        p = self.page
        p.goto(self.base + "/docs/guide?edit")
        expect(p.locator("#docName")).to_have_text("Guide")
        return c, ctx, p

    def file(self, login):
        with open(os.path.join(self.work(login), "guide.md"), encoding="utf-8") as f:
            return f.read()

    def test_presence(self):
        publish(self.run_, self.tmp.name, {"guide.md": GUIDE})
        _, actx, a = self.open_guide("ann")
        _, bctx, b = self.open_guide("bo")
        expect(a.locator(".tab .pres-a")).to_have_text("B")
        expect(a.locator("#docList .pres")).to_have_attribute("title", "bo has this page open too")
        expect(b.locator("#docSub")).to_contain_text("ann has this page open too")
        b.locator("#doneBtn").click()   # back to reading: no longer editing it
        expect(a.locator(".tab .pres")).to_have_count(0)
        actx.close(); bctx.close()
        self.assertEqual(self.problems, [])

    def test_offline_edits_are_sent_when_back_and_merged(self):
        publish(self.run_, self.tmp.name, {"guide.md": GUIDE})
        c, ctx, p = self.open_guide("ann")
        from app.tests.test_gitcore import put

        c.refresh_csrf()
        ctx.set_offline(True)
        type_page(p, GUIDE.decode().replace("Step one.", "Step one, written offline."))
        expect(p.locator("#netBadge")).to_have_text("Offline · 1 change waiting")
        self.assertNotIn("offline", self.file("ann"))
        # Meanwhile another window of Ann's saves a change to another part of the page.
        put(c, "guide.md", GUIDE.replace(b"Step two.", b"Step two, from the other window."))
        ctx.set_offline(False)
        expect(p.locator("#netBadge")).to_be_hidden()
        text = self.file("ann")
        self.assertIn("Step one, written offline.", text)
        self.assertIn("Step two, from the other window.", text)
        expect(p.locator("#editor")).to_have_value(text)
        ctx.close()
        self.assertEqual([m for m in self.problems if "ERR_INTERNET_DISCONNECTED" not in m and "status of 409" not in m], [])

    def test_a_browser_that_keeps_no_blobs(self):
        """Safari in a private window: what waits is kept as bytes, and sent by the next page."""
        publish(self.run_, self.tmp.name, {"guide.md": GUIDE})
        c, ctx, p = self.open_guide("ann")
        p.evaluate("""() => { const put = IDBObjectStore.prototype.put;
          IDBObjectStore.prototype.put = function (x) { if (x.data instanceof Blob) throw new DOMException('no', 'DataCloneError'); return put.call(this, x); }; }""")
        ctx.set_offline(True)
        type_page(p, GUIDE.decode().replace("Step one.", "Step one, kept as bytes."))
        expect(p.locator("#netBadge")).to_have_text("Offline · 1 change waiting")
        kept = p.evaluate("""async () => { const { db, STORE } = await import('/static/editor/queuedb.js'); const d = await db();
          for (let i = 0; i < 100; i++) {
            const all = await new Promise(r => { const q = d.transaction(STORE).objectStore(STORE).getAll(); q.onsuccess = () => r(q.result); });
            if (all.length) return [all[0].data.constructor.name, new TextDecoder().decode(all[0].data)];
            await new Promise(r => setTimeout(r, 50));
          } }""")
        self.assertEqual((kept[0], "Step one, kept as bytes." in kept[1]), ("ArrayBuffer", True))
        self.assertNotIn("bytes", self.file("ann"))
        p.close()
        ctx.set_offline(False)
        p = ctx.new_page()
        p.goto(self.base + "/docs/guide?edit")
        for _ in range(100):
            if "bytes" in self.file("ann"):
                break
            p.wait_for_timeout(100)
        self.assertIn("Step one, kept as bytes.", self.file("ann"))
        ctx.close()
        self.assertEqual([m for m in self.problems if "ERR_INTERNET_DISCONNECTED" not in m], [])

    def test_an_offline_edit_after_a_rename_is_no_conflict(self):
        publish(self.run_, self.tmp.name, {"guide.md": GUIDE})
        c, ctx, p = self.open_guide("ann")
        # Renamed while online (as the editor does it), then written to while offline.
        p.evaluate("async () => { const { root } = await import('/static/editor/backend.js'); await (await root.getFileHandle('guide.md')).move('moved.md'); }")
        ctx.set_offline(True)
        p.evaluate("""async (text) => {
          const { root } = await import('/static/editor/backend.js');
          const w = await (await root.getFileHandle('moved.md')).createWritable();
          await w.write(text); await w.close();
        }""", GUIDE.decode().replace("Step one.", "Step one, after the rename."))
        expect(p.locator("#netBadge")).to_contain_text("1 change waiting")
        ctx.set_offline(False)
        expect(p.locator("#netBadge")).to_be_hidden()
        expect(p.locator(".merge-dlg")).to_have_count(0)
        with open(os.path.join(self.work("ann"), "moved.md"), encoding="utf-8") as f:
            self.assertIn("Step one, after the rename.", f.read())
        ctx.close()
        self.assertEqual([m for m in self.problems if "ERR_INTERNET_DISCONNECTED" not in m], [])

    def set_cookie(self, ctx, value):
        ctx.add_cookies([{"name": self.run_.app.cookie_name, "value": value, "url": self.base}])

    def test_a_stale_queue_never_reaches_another_account(self):
        """Plan (Security, Verification): a stale offline queue after a user switch."""
        publish(self.run_, self.tmp.name, {"guide.md": GUIDE})
        ann, ctx, p = self.open_guide("ann")
        ctx.set_offline(True)
        type_page(p, GUIDE.decode().replace("Step one.", "Step one, ANN-OFFLINE."))
        expect(p.locator("#netBadge")).to_have_text("Offline · 1 change waiting")
        # Bo logs in, in the same browser: the cookie is his now, Ann's page is still open.
        bo = self.run_.client()
        st, _, body = bo.post("/api/register", {"invite": self.run_.app.accounts.create_invite(), "login": "bo", "name": "bo", "email": "bo@example.com", "method": "key"})
        self.assertEqual(st, 200)
        self.set_cookie(ctx, bo.cookie.split("=", 1)[1])
        ctx.set_offline(False)
        # Ann's page notices the answers are Bo's, and starts over as Bo (with Bo's own, empty, queue).
        bo_work = os.path.join(self.run_.app.cfg.data_dir, "users", body["user"]["account"], "work")
        for _ in range(100):
            if os.path.isdir(bo_work):
                break
            p.wait_for_timeout(100)
        expect(p.locator("#wsName")).to_have_text("Documents")
        expect(p.locator("#netBadge")).to_be_hidden()
        p.wait_for_timeout(1500)
        with open(os.path.join(bo_work, "guide.md"), encoding="utf-8") as f:
            self.assertNotIn("ANN-OFFLINE", f.read())
        self.assertNotIn("ANN-OFFLINE", self.file("ann"))
        # Ann logs in again: her change was kept for her, and goes to her own copy.
        self.set_cookie(ctx, ann.cookie.split("=", 1)[1])
        p.goto(self.base + "/docs/guide?edit")
        for _ in range(100):
            if "ANN-OFFLINE" in self.file("ann"):
                break
            p.wait_for_timeout(100)
        self.assertIn("Step one, ANN-OFFLINE.", self.file("ann"))
        expect(p.locator("#netBadge")).to_be_hidden()
        with open(os.path.join(bo_work, "guide.md"), encoding="utf-8") as f:
            self.assertNotIn("ANN-OFFLINE", f.read())
        ctx.close()
        # The one write Ann's page tried with Bo's cookie was refused (403, wrong CSRF token): expected.
        self.assertEqual([m for m in self.problems if "ERR_INTERNET_DISCONNECTED" not in m and "Another account" not in m and "status of 403" not in m], [])

    def test_a_new_session_of_the_same_account_takes_over_the_queue(self):
        """Logged in again elsewhere (a new session and CSRF token): the waiting change still goes."""
        publish(self.run_, self.tmp.name, {"guide.md": GUIDE})
        ann, ctx, p = self.open_guide("ann")
        ctx.set_offline(True)
        type_page(p, GUIDE.decode().replace("Step one.", "Step one, kept."))
        expect(p.locator("#netBadge")).to_have_text("Offline · 1 change waiting")
        app = self.run_.app
        old = next(s for s in app.sessions.all() if s.role == "editor" and s.info.get("login") == "ann")
        cookie, _ = app.sessions.create(old.account, "editor", old.info)
        app.sessions.delete(old.id)
        self.set_cookie(ctx, cookie)
        ctx.set_offline(False)
        expect(p.locator("#netBadge")).to_be_hidden()
        self.assertIn("Step one, kept.", self.file("ann"))
        ctx.close()
        self.assertEqual([m for m in self.problems if "ERR_INTERNET_DISCONNECTED" not in m and "status of 403" not in m], [])

    def test_offline_conflict_is_resolved_in_the_merge_view(self):
        publish(self.run_, self.tmp.name, {"guide.md": GUIDE})
        c, ctx, p = self.open_guide("ann")
        from app.tests.test_gitcore import put

        c.refresh_csrf()
        ctx.set_offline(True)
        type_page(p, GUIDE.decode().replace("Step one.", "Step one, offline."))
        expect(p.locator("#netBadge")).to_have_text("Offline · 1 change waiting")
        put(c, "guide.md", GUIDE.replace(b"Step one.", b"Step one, other window."))
        ctx.set_offline(False)
        dlg = p.locator(".merge-dlg")
        expect(dlg).to_contain_text("Changes made while offline")
        expect(p.locator("#netBadge")).to_have_text("1 change needs a decision")
        dlg.locator(".mg-conflict").first.get_by_role("button", name="Use yours").click()
        dlg.get_by_role("button", name="Save").click()
        expect(dlg).to_have_count(0)
        expect(p.locator("#netBadge")).to_be_hidden()
        self.assertIn("Step one, offline.", self.file("ann"))
        self.assertNotIn("other window", self.file("ann"))
        ctx.close()
        self.assertEqual([m for m in self.problems if "ERR_INTERNET_DISCONNECTED" not in m and "status of 409" not in m], [])


SLIDES = b"# Kickoff\n\nWhy we are here.\n\n```mermaid\nflowchart LR\n  A[Plan] --> B[Build]\n```\n\n---\n\n# Next steps\n\nSee [the guide](guide.md).\n"


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class FeatureUITest(BrowserTest):
    """The port check (plan: md-editor features to port): md-editor's features, run against this
    app, with what is per user (pins, goals, tabs, settings) kept on the server across reloads."""

    login_as, work = EditorUITest.login_as, EditorUITest.work

    def open(self, path, title):
        p = self.page
        p.goto(self.base + f"/docs/{path}?edit")
        expect(p.locator("#docName")).to_have_text(title)
        return p

    def more(self, name):
        self.page.locator("#moreBtn").click()
        self.page.get_by_role("menuitem", name=re.compile("^" + re.escape(name))).click()

    def command(self, name):
        p = self.page
        p.keyboard.press("ControlOrMeta+P")
        p.locator("#qsInput").fill("> " + name)
        p.locator(".qs-item").first.click()

    def test_presentation_focus_viewer_and_tabs(self):
        publish(self.run_, self.tmp.name, {"talk.md": SLIDES, "guide.md": GUIDE})
        _, ctx = self.login_as("ann")
        p = self.open("talk", "Kickoff")
        # Presentation: slides at ---, arrows, Esc.
        p.locator("#presentBtn").click()
        show = p.locator(".present")
        expect(show.locator(".pr-count")).to_have_text("1 / 2")
        expect(show.locator(".pr-stage svg")).to_have_count(1)
        p.keyboard.press("ArrowRight")
        expect(show.locator(".pr-count")).to_have_text("2 / 2")
        p.keyboard.press("Escape")
        expect(show).to_have_count(0)
        # Focus mode, and out again.
        self.more("Focus mode")
        expect(p.locator(".app.focus")).to_have_count(1)
        p.keyboard.press("Escape")
        expect(p.locator(".app.focus")).to_have_count(0)
        # The diagram viewer.
        p.locator("#preview .mmd [data-mm='zoom']").click()
        expect(p.locator("#mmDialog")).to_be_visible()
        expect(p.locator("#mmStage svg.mm-svg")).to_have_count(1)
        p.keyboard.press("Escape")
        # Tabs: a link opens the page; close it and reopen it.
        p.locator("#preview a", has_text="the guide").click()
        expect(p.locator("#docName")).to_have_text("Guide")
        expect(p.locator("#tabList .tab")).to_have_count(2)
        p.locator("#tabList .tab.active .tab-x").click()
        expect(p.locator("#tabList .tab")).to_have_count(1)
        p.locator("#tabAll").click()
        p.get_by_role("menuitem", name=re.compile("^Reopen closed tab")).click()
        expect(p.locator("#tabList .tab")).to_have_count(2)
        # Find and replace, on this page only.
        self.more("Find and replace")
        p.locator("#findInput").fill("Step")
        expect(p.locator("#findCount")).to_contain_text("2")
        ctx.close()
        self.assertEqual(self.problems, [])

    def test_pins_goals_and_tabs_are_kept_per_user(self):
        publish(self.run_, self.tmp.name, {"talk.md": SLIDES, "guide.md": GUIDE})
        _, ctx = self.login_as("ann")
        p = self.open("guide", "Guide")
        self.more("Pin to top")
        expect(p.locator("#docList .doc", has_text="Guide").locator("use[href='#i-pin-fill']").first).to_be_attached()
        p.locator("#goalBtn").click()
        p.locator("#promptInput").fill("500")
        p.locator("#promptOk").click()
        expect(p.locator("#goalLabel")).to_contain_text("500")
        p.locator("#tabList .tab").first.dblclick()   # keep it open (a page opened from the site starts as a preview tab)
        p.locator("#docList .doc", has_text="Kickoff").first.locator(".doc-main").dblclick()
        p.wait_for_timeout(500)
        expect(p.locator("#tabList .tab")).to_have_count(2)
        p.wait_for_timeout(800)  # the settings go to the server after a short pause
        p.reload()
        expect(p.locator("#docName")).to_have_text("Guide")
        expect(p.locator("#docList .doc", has_text="Guide").locator("use[href='#i-pin-fill']").first).to_be_attached()
        expect(p.locator("#goalLabel")).to_contain_text("500")
        expect(p.locator("#tabList .tab")).to_have_count(2)
        # Kept on the server, not in the repository.
        from app.tests.test_gitcore import git

        self.assertEqual(git("status", "--porcelain", cwd=self.work("ann")), "", "nothing written to the repository")
        self.assertEqual(git("branch", "--show-current", cwd=self.work("ann")), "main", "and nothing committed")
        ctx.close()
        self.assertEqual(self.problems, [])

    def test_templates_daily_note_and_exports(self):
        publish(self.run_, self.tmp.name, {"guide.md": GUIDE, "templates/README.md": b"# Templates\n\nPages here are offered as templates.\n",
                                           "templates/meeting.md": b"# {{title}}\n\nHeld on {{date}}.\n\n{{cursor}}\n"})
        _, ctx = self.login_as("ann")
        p = self.open("guide", "Guide")
        today = __import__("datetime").date.today().isoformat()
        # New from template: the repo's templates folder, without its README.
        self.more("New from template")
        expect(p.locator(".qs-item")).to_have_count(1)
        expect(p.locator(".qs-item")).to_contain_text("{{title}}")
        p.locator(".qs-item").click()
        p.locator("#promptInput").fill("Kickoff meeting")
        p.locator("#promptOk").click()
        expect(p.locator("#docName")).to_have_text("Kickoff meeting")
        expect(p.locator("#editor")).to_have_value(f"# Kickoff meeting\n\nHeld on {today}.\n\n\n")
        path = os.path.join(self.work("ann"), "kickoff-meeting.md")
        for _ in range(100):
            if os.path.exists(path):
                break
            p.wait_for_timeout(100)
        self.assertTrue(os.path.exists(path))
        # Today's note, in daily/.
        self.more("Today's note")
        expect(p.locator("#docName")).to_have_text(today)
        note = os.path.join(self.work("ann"), "daily", f"{today}.md")
        for _ in range(100):
            if os.path.exists(note):
                break
            p.wait_for_timeout(100)
        self.assertTrue(os.path.exists(note), os.listdir(self.work("ann")))
        # Exports.
        self.open("guide", "Guide")
        with p.expect_download() as d:
            self.more("Download .md")
        self.assertEqual(d.value.suggested_filename, "Guide.md")
        with open(d.value.path(), "rb") as f:
            self.assertEqual(f.read(), GUIDE)
        with p.expect_download() as d:
            self.more("Export as HTML")
        with open(d.value.path(), encoding="utf-8") as f:
            html = f.read()
        self.assertIn("<h2", html)
        self.assertIn("Step two.", html)
        ctx.close()
        self.assertEqual(self.problems, [])

    def test_references_graph_and_switcher(self):
        publish(self.run_, self.tmp.name, {"talk.md": SLIDES, "guide.md": GUIDE})
        _, ctx = self.login_as("ann")
        p = self.open("talk", "Kickoff")
        # The guides: every example has its result, and every diagram draws without an error.
        for name, kind, least in (("Markdown guide", "md", 30), ("Mermaid guide", "mermaid", 60)):
            self.command(name)
            expect(p.locator("#refTitle")).to_have_text(name)
            box = p.locator(f'#refBody > [data-kind="{kind}"]')
            expect(box).to_be_visible()
            made = box.locator(".ref-ex").count()
            self.assertGreaterEqual(made, least)
            self.assertEqual(box.locator(".ref-ex").filter(has=p.locator(".ref-out > *, .mmd svg.mm-svg")).count(), made)
            self.assertEqual(box.locator(".mmd").count(), box.locator(".mmd svg.mm-svg").count())
            self.assertEqual(box.locator(".mmd-err").all_inner_texts(), [])
            if kind == "mermaid":   # a link to a section goes there
                p.locator('#refBody a[href="#er-diagram"]').click()
                expect(p.locator("#h-er-diagram")).to_be_in_viewport()
            p.keyboard.press("Escape")
            expect(p.locator("#refDialog")).not_to_be_visible()
        # "A : text" names a state and the next one describes it; ~ marks a class member as package-visible.
        texts = p.evaluate("""async () => {
            const { MM } = await import('/static/editor/mm.js');
            const read = src => [...new DOMParser().parseFromString(MM.render(src).svg, 'image/svg+xml').querySelectorAll('text')].map(t => t.textContent);
            return [read('stateDiagram-v2\\n A : Long name'), read('stateDiagram-v2\\n A : Name\\n A : More'), read('classDiagram\\n A : ~load() List~int~')];
        }""")
        self.assertEqual(texts, [["Long name"], ["Name", "More"], ["A", "~load() List<int>"]])
        self.more("Link graph")
        expect(p.locator("#graphDialog")).to_be_visible()
        expect(p.locator("#graphDialog svg")).to_have_count(1)
        # Ordinary links count, as the editor writes them, not only [[titles]].
        p.locator("#graphDialog [data-gv=list]").click()
        row = lambda title: p.locator("#graphList tr", has=p.locator("td:first-child", has_text=re.compile(f"^{title}$")))
        expect(row("Kickoff").locator("td").nth(1)).to_have_text("Guide")
        expect(row("Guide").locator("td").nth(2)).to_have_text("Kickoff")
        p.keyboard.press("Escape")
        p.keyboard.press("ControlOrMeta+P")
        p.locator("#qsInput").fill("guide")
        p.keyboard.press("Enter")
        expect(p.locator("#docName")).to_have_text("Guide")
        ctx.close()
        self.assertEqual(self.problems, [])


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class QuotaUITest(BrowserTest):
    def make_config(self):
        return make_config(self.tmp.name, quota_mb=1)

    login_as, work = EditorUITest.login_as, EditorUITest.work

    def test_a_full_quota_is_said_not_queued(self):
        publish(self.run_, self.tmp.name, {"guide.md": GUIDE})
        _, ctx = self.login_as("ann")
        p = self.page
        p.goto(self.base + "/docs/guide?edit")
        expect(p.locator("#docName")).to_have_text("Guide")
        type_page(p, GUIDE.decode() + "\n" + ("Lorem ipsum dolor sit amet. " * 40000))  # ~1.1 MB
        expect(p.locator(".toast").last).to_contain_text("MB limit")
        expect(p.locator("#netBadge")).to_be_hidden()  # not taken for being offline
        with open(os.path.join(self.work("ann"), "guide.md"), "rb") as f:
            self.assertEqual(f.read(), GUIDE)
        ctx.close()
        self.assertEqual([m for m in self.problems if "status of 507" not in m and "Could not save" not in m], [])


class TokenHostUI(BrowserTest):
    """A server for a git host, where people log in with tokens; no tests of its own."""

    def make_config(self):
        from app.tests.support import bare_repo_with_users

        self.bare = bare_repo_with_users(self.tmp.name, files=SITE)
        return make_config(self.tmp.name, kind="github", upstream_url=self.bare, api_url="https://api.github.test")

    def running_args(self):
        from app.tests.test_server import TokenServerTest, fake_github

        return (fake_github(TokenServerTest.PEOPLE), "github.test")

    def log_in(self, token, page):
        page.goto(self.base + "/")
        page.fill("input[name=token]", token)
        page.click("button[type=submit]")
        expect(page.locator(".site-home, input[name=email]")).to_be_visible()
        if page.locator("input[name=email]").is_visible():  # an editor's first time
            page.click("button[type=submit]")
            # A commit and a push: on a machine that has just started, git itself has to load first.
            expect(page.locator(".site-home")).to_be_visible(timeout=20_000)


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class ViewerUITest(TokenHostUI):
    """Viewers (read access on a token host) get the site alone, from main."""

    def test_viewer_reads_the_site(self):
        c = self.run_.client()
        st, _, body = c.post("/api/login/token", {"token": "tok-vic-1"})
        self.assertEqual((st, body["user"]["role"]), (200, "viewer"))
        name, value = c.cookie.split("=", 1)
        self.page.context.add_cookies([{"name": name, "value": value, "url": self.base}])
        p = self.page
        p.goto(self.base + "/docs/ops/deploy")
        expect(p.locator(".site-doc h1")).to_have_text("Deploying")
        expect(p.locator(".site-doc .mmd svg")).to_have_count(1)
        expect(p.locator(".site-edit")).to_have_count(0)
        expect(p.locator("#app")).to_have_count(0)
        p.keyboard.press("e")
        expect(p.locator(".site-doc h1")).to_have_text("Deploying")
        expect(p.locator(".site-synced")).to_contain_text("Synced")
        # What a viewer follows stays in the browser; the server keeps nothing about them.
        p.locator(".site-follow").click()
        p.goto(self.base + "/changes?show=followed")
        expect(p.locator(".site-n-follows")).to_contain_text("You follow 1 page or folder")
        expect(p.get_by_role("link", name="Documentation health")).to_have_count(0)
        self.assertEqual(p.evaluate("localStorage.length"), 1)
        p.locator(".site-n-follows summary").click()
        p.get_by_role("button", name="Stop following").click()
        expect(p.locator(".site-doc")).to_contain_text("You follow nothing yet")
        self.assertEqual(p.evaluate("localStorage.length"), 0)
        self.assertEqual(self.problems, [])

    def test_viewer_logs_in_and_lands_on_the_site(self):
        p = self.page
        p.goto(self.base + "/")
        p.fill("input[name=token]", "tok-vic-1")
        p.click("button[type=submit]")
        expect(p.locator(".site-doc h1")).to_be_visible()
        expect(p.locator("#app")).to_have_count(0)
        self.assertEqual(self.problems, [])

    def test_logging_out_says_what_becomes_of_the_token(self):
        p = self.page
        self.log_in("tok-vic-1", p)
        p.locator(".site-bar .acc-btn").click()
        p.get_by_role("button", name="Log out", exact=True).click()
        expect(p.locator("#tokenNote")).to_contain_text("The token itself still works on GitHub")
        self.assertFalse(self.run_.app.tokens.accounts())
        p.reload()  # said once
        expect(p.locator("input[name=token]")).to_be_visible()
        expect(p.locator("#tokenNote")).to_have_count(0)

    def test_logging_out_on_all_devices(self):
        p, other = self.page, self.browser.new_context()
        q = other.new_page()
        for token, menu in (("tok-vic-1", ".site-bar .acc-btn"), ("tok-ann-1", "#accBtn")):
            self.log_in(token, p)
            self.log_in(token, q)
            if token == "tok-ann-1":
                self.open_editor("docs")
                q.locator(".site-edit").click()
                q.wait_for_selector("html[data-ready]", state="attached")
            p.once("dialog", lambda d: d.accept())
            p.locator(menu).click()
            p.get_by_role("button", name="Log out on all devices").click()
            expect(p.locator("input[name=token]")).to_be_visible()
            if token == "tok-ann-1":  # the editor open elsewhere hears it at once
                expect(q.locator("input[name=token]")).to_be_visible()
                expect(q.locator(".error")).to_contain_text("you logged out on all your devices")
            q.goto(self.base + "/")
            expect(q.locator("input[name=token]")).to_be_visible()
            self.assertFalse(self.run_.app.tokens.accounts())
        other.close()

    def test_logged_in_again_in_this_browser_the_open_page_goes_on(self):
        p = self.page
        self.log_in("tok-ann-1", p)
        self.open_editor("docs")
        old = p.context.cookies()[0]["value"]
        p.evaluate("window.__same = true")
        p.evaluate("""fetch('/api/login/token', {method: 'POST', headers: {'X-Docs-Editor': '1', 'Content-Type': 'application/json'},
                      body: JSON.stringify({token: 'tok-ann-1'})}).then(r => r.status)""")
        self.assertNotEqual(p.context.cookies()[0]["value"], old)
        self.run_.app.events.publish("github-1", "logout", {})  # what the old session's stream says at its next beat
        p.wait_for_timeout(300)
        p.locator("#accBtn").click()
        expect(p.get_by_role("button", name="Your devices")).to_contain_text("1 logged in")
        p.keyboard.press("Escape")
        self.assertTrue(p.evaluate("window.__same"), "the page was not loaded again")
        for _ in range(50):  # and its stream is there again, with the new session
            if self.run_.app.events.listening("github-1"):
                break
            p.wait_for_timeout(100)
        self.assertTrue(self.run_.app.events.listening("github-1"))


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class OwnNameUITest(TokenHostUI):
    """The docs under their own name and logo ([site] in the configuration)."""

    def make_config(self):
        cfg = super().make_config()
        cfg.site_title, cfg.site_text, cfg.site_help = HOSTILE, "How we work", "mailto:docs@example.com"
        cfg.site_logo = os.path.join(self.tmp.name, "logo.png")
        with open(cfg.site_logo, "wb") as f:
            f.write(PNG)
        return cfg

    def test_login_page_and_site(self):
        p = self.page
        loaded = lambda place: p.wait_for_function("s => document.querySelector(s)?.naturalWidth > 0", arg=place)
        p.goto(self.base + "/")
        expect(p.get_by_role("heading", level=1)).to_have_text(HOSTILE)
        expect(p.locator(".sub")).to_have_text("How we work")
        expect(p.get_by_role("link", name="Help with logging in")).to_have_attribute("href", "mailto:docs@example.com")
        loaded(".mark")
        self.log_in("tok-vic-1", p)
        expect(p.locator(".site-home")).to_have_text(HOSTILE)
        loaded(".site-own")
        p.goto(self.base + "/nowhere")
        expect(p.get_by_role("heading", level=1)).to_have_text("There is no page here")
        self.assertTrue(p.title().endswith("· " + HOSTILE))
        loaded(".mark.own")
        self.problems = [m for m in self.problems if "status of 404" not in m]
        # An editor sees them while writing as well.
        p.context.clear_cookies()
        self.log_in("tok-ann-1", p)
        self.open_editor(HOSTILE)
        loaded("#wsBtn .site-own")
        self.assertTrue(p.title().endswith("· " + HOSTILE))
        self.assertIsNone(p.evaluate("window.__pwned"))
        self.assertEqual(self.problems, [])


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class AccountMenuUITest(TokenHostUI):
    """Who is logged in, on the site and in the editor: one menu."""

    def test_a_theme_chosen_just_before_editing(self):
        p, held = self.page, []
        self.log_in("tok-ann-1", p)
        p.locator(".site-bar .acc-btn").click()
        menu = p.get_by_role("dialog", name="Your account")
        p.route("**/api/state", lambda r: held.append(r) if r.request.method == "PUT" and not held else r.continue_())
        menu.get_by_role("button", name="Dark").click()
        p.keyboard.press("Escape")
        p.locator(".site-edit").click()
        p.wait_for_timeout(700)  # the settings are still on their way
        held[0].continue_()
        p.wait_for_selector("html[data-ready]", state="attached")
        expect(p.locator("body")).to_have_class(re.compile("mode-edit"))
        self.assertEqual(p.evaluate("document.documentElement.dataset.theme"), "dark")

    def test_devices_and_appearance(self):
        p = self.page
        phone = self.browser.new_context(user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1")
        q = phone.new_page()
        self.log_in("tok-ann-1", q)
        self.open_editor("docs") if q is p else q.locator(".site-edit").click()
        q.wait_for_selector("html[data-ready]", state="attached")
        self.log_in("tok-ann-1", p)
        p.locator(".site-bar .acc-btn").click()
        menu = p.get_by_role("dialog", name="Your account")
        expect(menu).to_contain_text("ann · can edit")
        expect(menu).to_contain_text("Logged in until")
        menu.get_by_role("button", name="Your devices").click()
        expect(menu.locator(".acc-list li")).to_have_count(2)
        expect(menu.locator(".acc-list li").first).to_contain_text("this device")
        menu.get_by_role("button", name="Log out Safari on iPhone").click()
        expect(menu.locator(".acc-list li")).to_have_count(1)
        expect(q.locator("input[name=token]")).to_be_visible()
        expect(q.locator(".error")).to_contain_text("logged this device out from another one")
        phone.close()
        # The appearance holds here, in the editor, and the next time.
        theme = lambda: p.evaluate("document.documentElement.dataset.theme || ''")
        menu.get_by_role("button", name="Dark").click()
        self.assertEqual(theme(), "dark")
        p.keyboard.press("Escape")
        expect(menu).to_have_count(0)
        self.open_editor("docs")
        self.assertEqual(theme(), "dark")
        p.locator("#accBtn").click()
        expect(menu.get_by_role("button", name="Dark")).to_have_attribute("aria-pressed", "true")
        menu.get_by_role("button", name="Light").click()
        p.mouse.click(300, 400)
        expect(menu).to_have_count(0)
        p.locator("#doneBtn").click()
        expect(p.locator(".site-doc h1")).to_be_visible()
        p.locator(".site-bar .acc-btn").click()
        expect(menu.get_by_role("button", name="Light")).to_have_attribute("aria-pressed", "true")
        p.wait_for_timeout(600)
        p.goto(self.base + "/docs/")
        expect(p.locator("html")).to_have_attribute("data-theme", "light")
        self.assertEqual(self.problems, [])

    def test_a_reader_is_told_why_there_is_no_edit_button(self):
        p = self.page
        p.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=self.base)
        self.log_in("tok-vic-1", p)
        p.locator(".site-bar .acc-btn").click()
        expect(p.get_by_role("dialog", name="Your account")).to_contain_text("vic · read only")
        p.get_by_role("button", name="Dark").click()
        p.keyboard.press("Escape")
        p.reload()
        expect(p.locator("html")).to_have_attribute("data-theme", "dark")
        p.get_by_role("button", name="Read only").click()
        dlg = p.get_by_role("dialog")
        expect(dlg).to_contain_text("Your account at GitHub, vic, can read")
        dlg.get_by_role("button", name="Copy a request").click()
        expect(dlg.get_by_role("button", name="Copied")).to_be_visible()
        said = p.evaluate("navigator.clipboard.readText()")
        self.assertIn("My GitHub account is vic.", said)
        self.assertIn("write access", said)
        # The access was given meanwhile: the way to it is a login, where they register.
        from app.tests.test_server import TokenServerTest

        was = TokenServerTest.PEOPLE["tok-vic-1"]
        self.addCleanup(TokenServerTest.PEOPLE.__setitem__, "tok-vic-1", was)
        TokenServerTest.PEOPLE["tok-vic-1"] = (2, "vic", "editor")
        dlg.get_by_role("button", name="I have access now").click()
        p.fill("input[name=token]", "tok-vic-1")
        p.click("button[type=submit]")
        p.get_by_role("button", name="Register").click()
        expect(p.locator(".site-edit")).to_be_visible()
        # Just registered: what there is to know, until it is closed.
        welcome = p.get_by_role("region", name="Welcome, Vic")
        expect(welcome).to_contain_text("It stays a draft")
        p.reload()
        welcome.get_by_role("button", name="Look around first").click()
        expect(welcome).to_have_count(0)
        p.reload()
        expect(p.locator(".site-edit")).to_be_visible()
        expect(welcome).to_have_count(0)
        self.assertEqual(self.problems, [])

    def test_no_access_with_a_token(self):
        p = self.page
        p.goto(self.base + "/docs/ops/deploy")
        p.fill("input[name=token]", "tok-out-1")
        p.click("button[type=submit]")
        expect(p.get_by_role("heading", level=1)).to_have_text("You can’t open docs yet")
        expect(p.locator(".pill")).to_contain_text("A token of out")
        p.get_by_role("button", name="Copy a request").click()  # no clipboard for this page: to copy by hand
        expect(p.get_by_role("button", name="Copied").or_(p.get_by_label("Request"))).to_be_visible()
        p.get_by_role("button", name="Use another token").click()
        p.fill("input[name=token]", "tok-vic-1")
        p.click("button[type=submit]")
        expect(p.locator(".site-doc h1")).to_have_text("Deploying")

    def test_an_address_that_does_not_exist(self):
        p = self.page
        p.goto(self.base + "/nowhere")
        expect(p.get_by_role("heading", level=1)).to_have_text("There is no page here")
        p.get_by_role("link", name="Go to the start page").click()
        expect(p.locator("input[name=token]")).to_be_visible()
        self.assertEqual([m for m in self.problems if "status of 404" not in m], [])

    def test_another_tab_logs_in_anew(self):
        ctx = self.browser.new_context()
        p, q = ctx.new_page(), ctx.new_page()
        self.log_in("tok-ann-1", p)
        for page in (p, q):
            page.goto(self.base + "/docs/")
            expect(page.locator(".site-doc h1")).to_be_visible()
            page.evaluate("""async () => { const { session } = await import('/static/editor/api.js');
                session.left = 540; session.at = Date.now(); document.dispatchEvent(new Event('visibilitychange')); }""")
            expect(page.locator(".acc-soon")).to_be_visible()
        p.locator(".acc-soon").get_by_role("button", name="Log in again").click()
        p.locator("#reloginDlg").get_by_label("GitHub token").fill("tok-ann-1")
        p.locator("#reloginDlg").get_by_role("button", name="Log in", exact=True).click()
        for page in (p, q):
            expect(page.locator(".acc-soon")).to_have_count(0)
        ctx.close()

    def test_warnings_are_shown_once(self):
        p, ad = self.page, self.run_.app.auth.adapter
        check = ad.check

        def warns(token):
            c = check(token)
            c.warnings.append("This token can do more than it needs.")
            return c

        ad.check = warns
        p.goto(self.base + "/")
        p.fill("input[name=token]", "tok-ann-1")
        p.click("button[type=submit]")
        expect(p.locator(".notice.warn")).to_have_count(1)
        p.get_by_role("button", name="Register").click()
        expect(p.locator(".site-home")).to_be_visible()

    def test_told_before_the_session_ends(self):
        p = self.page
        self.log_in("tok-ann-1", p)
        self.open_editor("docs")
        set_ = lambda **kw: p.evaluate("""async kw => {
            const { session, sessions } = await import('/static/editor/api.js');
            if (kw.left) { session.left = kw.left; session.at = Date.now(); }
            if (kw.used) sessions.used = Date.now() - kw.used * 1000;
            document.dispatchEvent(new Event('visibilitychange'));
        }""", kw)
        soon = p.locator(".acc-soon")
        set_(left=3000)
        expect(soon).to_have_count(0)
        set_(left=540)
        expect(soon).to_contain_text("You’ll be logged out in 9 minutes")
        soon.get_by_role("button", name="Log in again").click()
        dlg = p.locator("#reloginDlg")
        dlg.get_by_label("GitHub token").fill("tok-ann-1")
        dlg.get_by_role("button", name="Log in", exact=True).click()
        expect(dlg).to_have_count(0)
        self.assertGreater(p.evaluate("import('/static/editor/api.js').then(m => m.session.left)"), 86400)
        # Nobody was here for long: staying takes one click.
        p.goto(self.base + "/docs/")
        expect(p.locator(".site-doc h1")).to_be_visible()
        set_(used=86400 - 120)
        expect(soon).to_contain_text("You’ll be logged out in 2 minutes")
        soon.get_by_role("button", name="Stay logged in").click()
        expect(soon).to_have_count(0)
        self.assertLess(p.evaluate("import('/static/editor/api.js').then(m => Date.now() - m.sessions.used)"), 10000)
        set_(used=400)  # that click was a use as well
        # Another window went on with it: nothing ends here.
        set_(used=90000)
        p.wait_for_timeout(300)
        expect(dlg).to_have_count(0)
        for s in self.run_.app.sessions.all():
            self.run_.app.sessions.delete(s.id)
        set_(used=90000)
        expect(dlg).to_contain_text("You were away for a long time")


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class SessionOverUITest(TokenHostUI):
    """The session ends while a page is open: the login comes up over it, and nothing typed is lost."""

    def end(self, silent=True):
        app = self.run_.app
        for s in app.sessions.all():
            (app.sessions.delete if silent else app.auth._end)(s.id)

    def back(self, token):
        dlg = self.page.locator("#reloginDlg")
        expect(dlg).to_contain_text("Log in to go on")
        dlg.get_by_label("GitHub token").fill(token)
        dlg.get_by_role("button", name="Log in", exact=True).click()
        return dlg

    def saved(self, text):
        c = self.run_.client()
        c.post("/api/login/token", {"token": "tok-ann-1"})
        for _ in range(60):
            if text.encode() in c.get("/api/fs/file?path=ops/deploy.md")[2]:
                return
            self.page.wait_for_timeout(100)
        self.fail(f"{text!r} did not reach the server")

    def test_what_is_typed_stays_and_is_saved(self):
        p = self.page
        self.log_in("tok-ann-1", p)
        p.goto(self.base + "/docs/ops/deploy")
        self.open_editor("docs")
        p.evaluate("window.__same = true")
        for silent in (True, False):
            text = f"# Typed when it was over ({silent})\n"
            # What the page asks for by itself meanwhile waits: the first to hear of it would bring up the
            # login before anything is typed, and then the page takes none.
            held, over = [], []
            p.route("**/api/**", lambda route: route.continue_() if over else held.append(route))
            self.end(silent)
            type_page(p, text)
            over.append(True)
            for route in held:
                route.continue_()
            p.unroute("**/api/**")                    # (only now: it lets go of whatever still waits by itself)
            # Somebody else's login, or a wrong one, doesn't make it their page; nor does Escape end it.
            dlg = self.back("tok-vic-1")
            expect(dlg.get_by_role("alert")).to_contain_text("someone else's login")
            p.keyboard.press("Escape")
            p.keyboard.press("Escape")
            self.back("tok-ann-1")
            expect(dlg).to_have_count(0)
            self.assertEqual(p.locator("#editor").input_value(), text)
            self.saved(text.strip())
            expect(p.locator("#netBadge")).to_be_hidden()
            for _ in range(50):
                if self.run_.app.events.listening("github-1"):
                    break
                p.wait_for_timeout(100)
            self.assertTrue(self.run_.app.events.listening("github-1"), "it hears the server again")
        self.assertTrue(p.evaluate("window.__same"), "the page was not loaded again")

    def test_it_comes_up_while_somebody_types(self):
        """What they type doesn't get into the field for the token; once they stop, that has the focus."""
        p = self.page
        self.log_in("tok-ann-1", p)
        self.open_editor("docs")
        p.locator("#editor").click()
        self.end()
        p.evaluate("() => { import('/static/editor/api.js').then(m => m.api('GET', '/api/state')); }")
        p.keyboard.type("words that go on and on", delay=60)
        field = p.locator("#reloginDlg").get_by_label("GitHub token")
        expect(field).to_have_value("")
        expect(field).to_be_focused()

    def test_kept_when_the_page_closes_first(self):
        p = self.page
        self.log_in("tok-ann-1", p)
        p.goto(self.base + "/docs/ops/deploy")
        self.open_editor("docs")
        self.end()
        type_page(p, "# Kept in this browser\n")
        expect(p.locator("#reloginDlg")).to_be_visible()
        p.wait_for_timeout(300)
        p.goto(self.base + "/docs/ops/deploy?edit")
        p.fill("input[name=token]", "tok-ann-1")
        p.click("button[type=submit]")
        self.open_editor("docs")
        self.saved("# Kept in this browser")

    def test_another_tab_logs_in(self):
        self.page.close()
        ctx = self.browser.new_context()
        p, q = ctx.new_page(), ctx.new_page()
        self.page = p
        self.log_in("tok-ann-1", p)
        self.open_editor("docs")
        q.goto(self.base + "/docs/guide/")
        expect(q.locator(".site-doc h1")).to_be_visible()
        self.end(silent=False)
        self.run_.app.events.publish("github-1", "logout", {"reason": "the host no longer accepts your login"})
        q.locator(".site-search").fill("deploy")  # a reading page finds out with its next request
        q.keyboard.press("Enter")
        for page in (p, q):
            expect(page.locator("#reloginDlg")).to_be_visible()
        self.page = q
        self.back("tok-ann-1")
        self.page = p
        for page in (p, q):
            expect(page.locator("#reloginDlg")).to_have_count(0)
        # Logged out on purpose in one: nothing stays on the other's screen.
        q.evaluate("() => { import('/static/editor/api.js').then(m => m.logoutNow()); }")
        for page in (p, q):
            expect(page.locator("input[name=token]")).to_be_visible()
        ctx.close()

    def test_logging_out_that_fails(self):
        p = self.page
        self.log_in("tok-ann-1", p)
        self.open_editor("docs")
        p.route("**/api/fs/file*", lambda r: r.abort() if r.request.method == "PUT" else r.continue_())
        type_page(p, "# Waiting here\n")
        expect(p.locator("#netBadge")).to_contain_text("waiting")
        p.on("dialog", lambda d: d.accept())
        menu, out = p.get_by_role("dialog", name="Your account"), lambda: menu.get_by_role("button", name="Log out", exact=True)
        p.locator("#accBtn").click()
        for how, said in ((lambda r: r.abort(), "can't be reached"), (lambda r: r.fulfill(status=500, body="{}"), "still logged in")):
            p.route("**/api/logout", how)
            out().click()
            expect(menu.get_by_role("alert")).to_contain_text(said.replace("'", "’"))
            p.unroute("**/api/logout")
        self.assertEqual(p.evaluate("import('/static/editor/queuedb.js').then(m => m.waitingCount())"), 1, "nothing was deleted")
        out().click()
        expect(p.locator("input[name=token]")).to_be_visible()

    def test_logging_out_looks_after_the_other_tabs(self):
        self.page.close()
        ctx = self.browser.new_context()
        p, q = ctx.new_page(), ctx.new_page()
        self.page = p
        self.log_in("tok-ann-1", p)
        p.goto(self.base + "/docs/ops/deploy")
        self.open_editor("docs")
        q.goto(self.base + "/docs/")
        expect(q.locator(".site-doc h1")).to_be_visible()
        asked = []
        q.on("dialog", lambda d: (asked.append(d.message), d.dismiss() if len(asked) == 1 else d.accept()))
        out = lambda: q.get_by_role("button", name="Log out", exact=True).click()
        # One tab can't send what it has: the other asks before it deletes that.
        ctx.route("**/api/fs/file*", lambda r: r.abort() if r.request.method == "PUT" else r.continue_())
        type_page(p, "# Only in the first tab\n")
        q.locator(".site-bar .acc-btn").click()
        out()
        q.wait_for_timeout(800)
        self.assertEqual(len(asked), 1)
        self.assertIn("1 change has not reached the server", asked[0])
        expect(p.locator("#editor")).to_have_value("# Only in the first tab\n")
        ctx.unroute("**/api/fs/file*")
        # What was typed a moment ago is saved first.
        type_page(p, "# A moment ago\n")
        out()
        for page in (p, q):
            expect(page.locator("input[name=token]")).to_be_visible()
        self.assertEqual(len(asked), 1)
        self.saved("# A moment ago")
        ctx.close()

    def test_logged_out_from_elsewhere_while_typing(self):
        p = self.page
        self.log_in("tok-ann-1", p)
        p.goto(self.base + "/docs/ops/deploy")
        self.open_editor("docs")
        p.wait_for_timeout(600)
        type_page(p, "# Typed just before\n")
        self.end(silent=False)
        self.run_.app.events.publish("github-1", "logout", {"reason": "you logged this device out from another one", "leave": True})
        expect(p.locator("input[name=token]")).to_be_visible()
        self.log_in("tok-ann-1", p)
        self.open_editor("docs")
        self.saved("# Typed just before")

    def test_a_reader_logged_out_from_elsewhere(self):
        p = self.page
        self.log_in("tok-vic-1", p)
        expect(p.locator(".site-doc h1")).to_be_visible()
        seen = self.run_.app.sessions.all()[0].seen
        self.end()
        p.evaluate("""async () => { const now = Date.now; Date.now = () => now() + 60000; document.dispatchEvent(new Event('visibilitychange')); }""")
        expect(p.locator("#reloginDlg")).to_contain_text("This login was ended: on another of your devices")
        self.assertTrue(seen)

    def test_the_stream_comes_back(self):
        p = self.page
        self.log_in("tok-ann-1", p)
        self.open_editor("docs")
        ev = self.run_.app.events
        p.route("**/api/events", lambda r: r.fulfill(status=502, body="bad gateway"))
        ev.publish("github-1", "logout", {})  # the page connects again, and gets no stream
        p.wait_for_timeout(700)
        p.unroute("**/api/events")
        with p.expect_request("**/api/events", timeout=9000):
            pass
        expect(p.locator("#reloginDlg")).to_have_count(0)

    def test_a_reader_goes_on_where_they_were(self):
        p = self.page
        self.log_in("tok-vic-1", p)
        expect(p.locator(".site-doc h1")).to_be_visible()
        p.evaluate("window.__same = true")
        self.end()
        p.locator(".site-search").fill("deploy")
        p.keyboard.press("Enter")
        dlg = self.back("tok-ann-1")
        expect(dlg.get_by_role("alert")).to_contain_text("someone else's login")
        self.back("tok-vic-1")
        expect(dlg).to_have_count(0)
        expect(p.locator(".site-results li").first).to_be_visible()
        self.assertTrue(p.evaluate("window.__same"), "the page was not loaded again")
        # Or not at all: to the login page.
        self.end()
        p.locator(".site-search").fill("guide")
        p.keyboard.press("Enter")
        dlg.get_by_role("button", name="Log in as someone else").click()
        expect(p.locator("input[name=token]")).to_be_visible()

    def test_a_page_nobody_is_at(self):
        """What it asks for by itself is marked, so that it doesn't keep the session (api.js)."""
        p = self.page
        self.log_in("tok-ann-1", p)
        self.open_editor("docs")
        ask = """async () => { const m = await import('/static/editor/api.js'); await m.api('GET', '/api/git/status'); return Date.now() - m.sessions.used; }"""
        marked = lambda r: r.request.headers.get("x-background")
        with p.expect_response("**/api/git/status") as r:
            p.evaluate(ask)
        self.assertIsNone(marked(r.value))
        p.evaluate("() => { const now = Date.now; window.__ahead = 3600000; Date.now = () => now() + __ahead; }")
        with p.expect_response("**/api/git/status") as r:
            self.assertGreater(p.evaluate(ask), 3000000, "and isn't counted here either")
        self.assertEqual(marked(r.value), "1")
        p.keyboard.press("Shift")
        with p.expect_response("**/api/git/status") as r:
            self.assertLess(p.evaluate(ask), 5000)
        self.assertIsNone(marked(r.value))

    def test_edit_pressed_before_the_page_is_there(self):
        p = self.page
        self.log_in("tok-ann-1", p)
        held = []
        p.route("**/api/site/page?*", held.append)
        p.goto(self.base + "/docs/ops/deploy")
        edit = p.locator(".site-edit")
        edit.click()
        expect(edit).to_be_disabled()
        for r in held:
            r.continue_()
        expect(p.locator("#editor")).to_have_value(re.compile("^# Deploying"))
        self.assertTrue(p.url.endswith("/docs/ops/deploy?edit"), p.url)
        # Back is the page as it reads.
        p.go_back()
        expect(p.locator(".site-doc h1")).to_have_text("Deploying")


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class LoginToPublishUITest(TokenHostUI):
    """An old login publishes only after a new one, asked for in the page (server.publish_login_hours)."""

    def test_the_dialog(self):
        from app.tests.test_token_care import LoginBeforePublishingTest

        p = self.page
        self.log_in("tok-ann-1", p)
        self.app = self.run_.app
        c = self.run_.client()
        c.cookie = "de=" + p.context.cookies()[0]["value"]
        p.goto(self.base + "/docs/ops/deploy")
        self.open_editor("docs")
        type_page(p, "# Deploying\n\nTyped before the login.\n")
        LoginBeforePublishingTest.aged(self, c, 100)
        p.evaluate("window.__same = true")
        expect(p.locator("#saveState")).to_have_text("Saved")
        # Looking at what would go, and saying what it is, needs no new login; publishing does.
        p.locator("#gitBtn").click()
        expect(p.locator(".pub-files > li")).to_have_count(1)
        p.locator("#pubTitle").fill("Say more")
        p.locator("#pubGo").click()
        dlg = p.locator("#reloginDlg")
        expect(dlg).to_contain_text("Nothing you typed is lost")
        # Cancelled: nothing happens but a word about why, and the window is as it was.
        dlg.get_by_role("button", name="Cancel").click()
        expect(p.locator(".pub-error")).to_contain_text("log in again to publish")
        expect(p.locator("#pubTitle")).to_have_value("Say more")
        p.locator("#pubGo").click()
        for token, said in (("tok-nobody", "rejected this token"), ("tok-vic-1", "someone else's login")):
            dlg.get_by_label("GitHub token").fill(token)
            dlg.get_by_role("button", name="Log in").click()
            expect(dlg.locator("[role=alert]")).to_contain_text(said)
        dlg.get_by_label("GitHub token").fill("tok-ann-1")
        p.keyboard.press("Enter")
        # And on it goes, to what was asked for (which this host, a stand-in, can't do).
        expect(dlg).to_have_count(0)
        expect(p.locator(".pub-error")).not_to_contain_text("log in again")
        expect(p.locator("#pubTitle")).to_have_value("Say more")
        self.assertTrue(p.evaluate("window.__same"), "the page was not loaded again")
        self.assertIn("Typed before the login.", p.locator("#editor").input_value())
        self.assertEqual([m for m in self.problems if "status of 403" not in m and "status of 502" not in m and "status of 409" not in m], [])


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class PublishFlowUITest(TokenHostUI):
    """From the first change to everyone seeing it, on a host with pull requests (FakeGitHub)."""

    def make_config(self):
        from app.tests.support import bare_repo_with_users
        from app.tests.test_publish import FakeGitHub

        self.bare = bare_repo_with_users(self.tmp.name, files=SITE)
        self.host = FakeGitHub({"tok-ann-1": (1, "ann", "editor")}, self.bare)
        return make_config(self.tmp.name, kind="github", upstream_url=self.bare, api_url="https://api.github.test")

    def running_args(self):
        return (self.host.get, "github.test", self.host.send)

    def main(self, path):
        from app.tests.test_gitcore import git

        return git("--git-dir", self.bare, "show", "main:" + path)

    def begin(self, text="# Deploying\n\nA word from Ann.\n"):
        p = self.page
        self.log_in("tok-ann-1", p)
        p.goto(self.base + "/docs/ops/deploy")
        p.locator(".site-welcome").get_by_role("button", name="Look around first").click()
        self.open_editor("docs")
        self.assertIn("Published", p.locator("#gitLabel").inner_text())
        type_page(p, text)
        expect(p.locator("#gitLabel")).to_have_text("Publish · 1 page")
        return p, p.locator(".pub-dlg")

    def test_from_the_first_change_to_the_page_everyone_sees(self):
        p, dlg = self.begin("# Deploying\n\n```mermaid\nflowchart LR\n  A[Merge] --> B[Ship]\n```\n\nSee [[Setting up]].\n")
        expect(p.locator("#docList .doc", has_text="Deploying").locator(".draft-dot")).to_be_visible()
        expect(p.locator("#docList .draft-dot")).to_have_count(1)
        # A page begun this very moment goes along.
        p.locator("#newBtn").click()
        type_page(p, "# Fresh page\n\nSome words.\n")
        p.locator("#gitBtn").click()
        expect(dlg.locator(".pub-files > li")).to_have_count(2)
        expect(p.locator("#gitLabel")).to_have_text("Publish · 2 pages")
        self.assertEqual(dlg.locator("#pubTitle").input_value(), "Update Deploying and 1 other page")
        # What changed, by the word.
        row = dlg.locator("[data-path='ops/deploy.md']")
        row.locator(".pub-row").click()
        expect(row.locator(".add mark")).to_have_text("Ship")
        expect(row.locator(".del mark")).to_have_text("Build")
        expect(row.locator(".gap").first).to_contain_text("unchanged line")
        new = dlg.locator("[data-path='ops/fresh-page.md']")
        new.locator(".pub-row").click()
        expect(new.locator(".add").first).to_have_text("Fresh page")
        # Published, with the way there.
        dlg.locator("#pubGo").click()
        expect(dlg).to_contain_text("Everyone can see it now")
        expect(dlg.locator(".pub-links button")).to_have_text(["Deploying", "Fresh page"])
        expect(p.locator("#gitLabel")).to_have_text("Published")
        expect(p.locator("#docList .draft-dot")).to_have_count(0)
        self.assertIn("B[Ship]", self.main("ops/deploy.md"))
        dlg.locator("#pubView").click()
        expect(p.locator(".site-doc h1")).to_have_text("Fresh page")
        expect(p.locator(".site-draft")).to_have_count(0)
        expect(p.locator(".site-pub")).to_be_hidden()
        self.assertEqual(self.problems, [])

    def test_discarding_a_change_and_undoing_that(self):
        p, dlg = self.begin()
        was = SITE["ops/deploy.md"].decode()
        p.locator("#gitBtn").click()
        p.locator("#pubTitle").fill("My own words")
        dlg.get_by_role("button", name="Discard the changes in Deploying").click()
        expect(dlg).to_contain_text("Everything is published")
        expect(dlg).to_contain_text("Deploying is as everyone sees it again.")
        expect(p.locator("#gitLabel")).to_have_text("Published")
        expect(p.locator("#editor")).to_have_value(was)
        dlg.get_by_role("button", name="Undo").click()
        expect(dlg.locator(".pub-files > li")).to_have_count(1)
        expect(p.locator("#pubTitle")).to_have_value("My own words")
        expect(p.locator("#editor")).to_have_value("# Deploying\n\nA word from Ann.\n")
        p.keyboard.press("Escape")
        # From the page list.
        doc = p.locator("#docList .doc", has_text="Deploying")
        doc.hover()
        doc.locator(".doc-more").click()
        p.get_by_role("menuitem", name="Discard changes").click()
        expect(p.locator("#editor")).to_have_value(was)
        expect(p.locator("#docList .draft-dot")).to_have_count(0)
        p.locator(".toast").get_by_role("button", name="Undo").click()
        expect(p.locator("#editor")).to_have_value("# Deploying\n\nA word from Ann.\n")
        expect(p.locator("#gitLabel")).to_have_text("Publish · 1 page")
        doc.hover()
        doc.locator(".doc-more").click()
        expect(p.get_by_role("menuitem", name="Discard changes")).to_be_visible()
        p.keyboard.press("Escape")
        self.assertEqual(self.problems, [])

    def test_the_changes_beside_the_text(self):
        p, _ = self.begin(SITE["ops/deploy.md"].decode().replace("Build", "Make") + "\nOne more line.\n")
        pane, count = p.locator("#changesPane"), p.locator("#changesPane .ch-n")
        expect(pane).to_be_hidden()
        p.locator("#changesBtn").click()
        expect(count).to_have_text("2 changes")
        expect(pane.locator(".add mark")).to_have_text("Make")
        expect(p.locator("#previewPane")).to_be_hidden()
        # It follows what is typed, and a click on a change goes there.
        pane.locator(".add", has_text="One more line.").click()
        p.keyboard.type("Now! ")
        expect(pane.locator(".add").last).to_have_text("Now! One more line.")
        expect(pane.locator(".is-at").last).to_have_text("Now! One more line.")
        pane.get_by_role("button", name="Next change").click()
        expect(pane.locator(".is-at mark").last).to_have_text("Make")
        self.assertIn("Make", p.evaluate("editor.value.slice(editor.selectionStart).split('\\n')[0]"))
        # Beside the Visual view too; Split and Preview bring the preview back.
        p.locator(".topbar [data-view=visual]").click()
        pane.locator(".add").last.click()
        p.keyboard.type("Hey ")
        expect(pane.locator(".add").last).to_have_text("Hey Now! One more line.")
        p.locator(".topbar [data-view=split]").click()
        expect(pane).to_be_hidden()
        expect(p.locator("#preview")).to_contain_text("Hey Now! One more line.")
        # Another page, a new one, and what is left after publishing.
        p.locator("#changesBtn").click()
        p.locator("#docList .doc", has_text="Setting up").click()
        expect(pane).to_contain_text("Nothing changed in this page yet.")
        p.locator("#newBtn").click()
        type_page(p, "# Fresh page\n")
        expect(pane).to_contain_text("A new page: nobody else sees it until you publish.")
        expect(pane.locator(".add")).to_have_text("# Fresh page")
        p.locator("#docList .doc", has_text="Deploying").click()
        expect(count).to_have_text("2 changes")
        p.locator("#gitBtn").click()
        p.locator("#pubGo").click()
        expect(p.locator("#pubView")).to_be_visible()
        p.keyboard.press("Escape")
        expect(pane).to_contain_text("Nothing changed in this page yet.")
        self.assertEqual(self.problems, [])

    def test_every_change_in_the_large_view(self):
        p, _ = self.begin()
        r = next(iter(self.run_.app.gitsvc.repos.values()))
        long = "".join(f"Line {i}.\n" for i in range(4000))
        for name, text in (("long.md", "# Long\n\n" + long), *((f"many/p{i:02}.md", f"# Page {i:02}\n") for i in range(60))):
            os.makedirs(os.path.dirname(os.path.join(r.work, name)), exist_ok=True)
            with open(os.path.join(r.work, name), "w", encoding="utf-8") as f:
                f.write(text)
        p.locator("#moreBtn").click()
        p.get_by_role("menuitem", name="All changed pages").click()
        dlg = p.locator(".all-dlg")
        at, name, files = dlg.locator(".all-at"), dlg.locator(".all-name h3"), dlg.locator(".mg-file")
        expect(dlg.locator("h2")).to_have_text("62 pages changed")
        expect(files).to_have_count(62)
        expect(name).to_have_text("Deploying")
        # Every line of a long page is there, and it says so.
        dlg.locator("[data-path='long.md']").click()
        more = dlg.locator(".diff-more")
        expect(more).to_have_text("Show 2,502 more lines")
        more.click()
        expect(more).to_have_count(0)
        expect(dlg.locator(".diff .add")).to_have_count(4002)
        # From change to change, and on to the next page.
        p.keyboard.press("n")
        expect(name).to_have_text("Page 00")
        p.keyboard.press("p")
        expect(name).to_have_text("Long")
        dlg.locator(".all-find").fill("page 5")
        expect(files).to_have_count(10)
        dlg.locator("[data-path='many/p59.md']").click()
        expect(at).to_have_text("1 change")
        dlg.get_by_role("button", name="Discard the changes in Page 59").click()
        expect(dlg).to_contain_text("Page 59 is removed.")
        expect(dlg.locator("h2")).to_have_text("61 pages changed")
        dlg.get_by_role("button", name="Undo").click()
        expect(name).to_have_text("Page 59")
        # Into the editor, with the changes beside the page; and from the publish window.
        dlg.get_by_role("button", name="Edit this page").click()
        expect(dlg).to_have_count(0)
        expect(p.locator("#docName")).to_have_text("Page 59")
        expect(p.locator("#changesPane .add")).to_have_text("# Page 59")
        p.locator("#gitBtn").click()
        p.locator("#pubLarge").click()
        dlg.locator("[data-path='many/p00.md']").click()
        dlg.get_by_role("button", name="Discard the changes in Page 00").click()
        expect(dlg.locator("h2")).to_have_text("61 pages changed")
        p.keyboard.press("Escape")
        expect(p.locator(".pub-dlg .pub-h")).to_have_text("61 pages changed")
        p.locator(".pub-dlg").get_by_role("button", name="Show 53 more").click()
        expect(p.locator(".pub-dlg [data-path='many/p59.md']")).to_have_count(1)
        self.assertEqual(self.problems, [])

    def work(self):
        return next(iter(self.run_.app.gitsvc.repos.values())).work

    def others(self, **pages):
        """Somebody publishes these, and this server hears of it."""
        publish(self.run_, self.tmp.name, {name + ".md": data for name, data in pages.items()}, repo=self.bare)
        if self.run_.app.gitsvc.repos:
            self.page.evaluate("async () => { const m = await import('/static/editor/api.js'); await m.api('POST', '/api/git/fetch', { json: {} }); }")

    def written(self, **pages):
        for name, text in pages.items():
            with open(os.path.join(self.work(), name + ".md"), "w", encoding="utf-8", newline="") as f:
                f.write(text)

    def test_the_changes_stay_where_they_were_put(self):
        p, _ = self.begin()
        pane, shown = p.locator("#changesPane"), lambda *ids: [expect(p.locator(i)).to_be_visible() for i in ids]
        # From Preview they come with the text, and Preview comes back after them.
        p.locator(".topbar [data-view=edit]").click()
        p.locator(".topbar [data-view=preview]").click()
        p.locator("#changesBtn").click()
        shown("#changesPane", "#editor")
        pane.locator(".add").last.click()
        expect(p.locator("#editor")).to_be_focused()
        p.locator("#changesBtn").click()
        shown("#previewPane")
        expect(pane).to_be_hidden()
        # After focus mode, the preview's shortcut and a reload they are there again.
        p.locator(".topbar [data-view=edit]").click()
        p.locator("#changesBtn").click()
        p.locator("#focusBtn").click()
        expect(pane).to_be_hidden()
        p.keyboard.press("Escape")
        shown("#changesPane", "#editor")
        p.keyboard.press("Control+Alt+p")
        expect(pane).to_be_hidden()
        p.keyboard.press("Control+Alt+p")
        shown("#changesPane", "#editor")
        p.reload()
        expect(pane.locator(".add").last).to_have_text("A word from Ann.")
        p.locator(".topbar [data-view=split]").click()
        p.reload()
        expect(p.locator("#changesBtn")).to_be_visible()
        expect(pane).to_be_hidden()
        self.assertEqual(self.problems, [])

    def test_a_choice_just_before_a_reload_holds(self):
        p, _ = self.begin()
        p.wait_for_timeout(600)
        spaces, slow = self.run_.app.spaces, []
        put = spaces.put_state
        spaces.put_state = lambda *a: (slow.append(1), time.sleep(1.5), put(*a))  # the next page asks before this is done
        self.addCleanup(setattr, spaces, "put_state", put)
        p.locator(".topbar [data-view=visual]").click()
        p.locator("#changesBtn").click()
        p.reload()
        expect(p.locator("#visual")).to_be_visible()
        expect(p.locator("#changesPane .add").last).to_have_text("A word from Ann.")
        self.assertTrue(slow)
        self.assertIsNone(p.evaluate("sessionStorage.getItem('docs-editor:left-settings')"))
        # What another account left, or long ago, is not taken.
        me = p.evaluate("import('/static/editor/api.js').then(m => m.session.user.account)")
        for who, ago in (("someone-else", 0), (me, 60_000)):
            p.evaluate("""([who, ago]) => addEventListener('pagehide', () => {
                const d = { account: who, at: Date.now() - ago, left: [['md-editor:settings', '{"view":"preview"}']] };
                sessionStorage.setItem('docs-editor:left-settings', JSON.stringify(d)); })""", [who, ago])
            p.wait_for_timeout(2200)  # all is saved
            p.reload()
            expect(p.locator("#visual")).to_be_visible()
        self.assertEqual(self.problems, [])

    def test_the_changes_over_a_slow_line(self):
        many = [f"Line {i}.\n\n" for i in range(90)]
        self.others(many=("# Many\n\n" + "".join(many)).encode())
        p, _ = self.begin()
        self.written(many="# Many\n\n" + "".join(t.replace("Line", "The line") if i % 6 == 0 and i < 66 or i == 85 else t for i, t in enumerate(many)))
        p.reload()
        expect(p.locator("#changesBtn")).to_be_visible()
        pane = p.locator("#changesPane")
        slow = """ms => { window.asked = 0; const f = window.realFetch ||= window.fetch;
            window.fetch = async (u, ...a) => { if (String(u.url || u).includes('/api/git/published')) { asked++; await new Promise(r => setTimeout(r, Math.abs(ms))); if (ms < 0) throw new TypeError('no answer'); } return f(u, ...a); }; }"""
        p.evaluate(slow, 700)
        p.locator("#changesBtn").click()
        for i in range(10):  # typing doesn't ask again for every letter, nor put the answer off
            p.locator("#editor").press("x")
            p.wait_for_timeout(120)
        self.assertEqual(p.evaluate("asked"), 1)
        expect(pane.locator(".diff")).to_be_visible(timeout=300)
        p.evaluate(slow, -10)
        p.locator("#docList .doc", has_text="Setting up").click()
        expect(pane.locator(".ch-none")).to_be_visible()
        p.locator("#editor").press("y")
        p.locator("#editor").press("z")
        p.wait_for_timeout(300)
        self.assertLessEqual(p.evaluate("asked"), 3, "the lookup itself tries again, typing does not")
        p.evaluate(slow, 0)
        expect(pane.locator(".add").first).to_be_visible(timeout=8000)  # by itself
        # Something typed and taken back where nothing else changed: the pane stays where it is.
        p.set_viewport_size({"width": 1280, "height": 420})
        p.locator("#docList .doc", has_text="Many").click()
        expect(pane.locator(".ch-n")).to_have_text("12 changes")
        p.evaluate("(() => { const k = editor.value.indexOf('Line 75.'); editor.focus(); editor.setSelectionRange(k, k); })()")
        p.keyboard.type("x")
        expect(pane.locator(".ch-n")).to_have_text("13 changes")
        self.assertGreater(p.evaluate("document.querySelector('.ch-body').scrollTop"), 100, "what is typed is in view")
        p.evaluate("document.querySelector('.ch-body').scrollTop = 0")
        p.keyboard.press("Backspace")
        expect(pane.locator(".ch-n")).to_have_text("12 changes")
        self.assertEqual(p.evaluate("document.querySelector('.ch-body').scrollTop"), 0)
        self.assertEqual(self.problems, [])

    def test_changes_that_are_hard_to_see(self):
        self.others(win=b"# Win\r\n\r\nOne.\r\n\r\nTwo.\r\n", eol=b"# Eol\n\nText.", gone=b"", list=b"# List\n\n- Ask for an account\n- Install the client today\n- Say hello\n")
        p, _ = self.begin()
        self.written(eol="# Eol\n\nText.\n", empty="", list="# List\n\n- Ask for an account\n- Read the house rules\n- Install the new client today\n- Say hello\n")
        os.remove(os.path.join(self.work(), "gone.md"))
        pane = p.locator("#changesPane")
        # A page that Windows wrote stays one, and only what was typed is a change.
        p.goto(self.base + "/docs/win?edit")
        expect(p.locator("#docName")).to_have_text("Win")
        p.locator("#editor").press("Control+End")
        p.keyboard.type("Three.")
        expect(p.locator("#saveState")).to_have_text("Saved")
        with open(os.path.join(self.work(), "win.md"), "rb") as f:
            self.assertEqual(f.read(), b"# Win\r\n\r\nOne.\r\n\r\nTwo.\r\nThree.")
        p.locator("#changesBtn").click()
        expect(pane.locator(".add")).to_have_text("Three.")
        expect(pane.locator(".del")).to_have_count(0)
        p.locator("#docList .doc", has_text="Eol").click()
        expect(pane).to_contain_text("Only the line end at the very bottom is different.")
        p.locator("#docList .doc", has_text="Empty").click()
        expect(pane).to_contain_text("A new page, still empty: nobody else sees it until you publish.")
        # The words of a line that changed next to a new one.
        p.locator("#docList .doc", has_text="List").click()
        expect(pane.locator("mark")).to_have_text("new ")
        # The same in the large view, where N and P go past them.
        p.locator("#moreBtn").click()
        p.get_by_role("menuitem", name="All changed pages").click()
        dlg = p.locator(".all-dlg")
        for path, text in (("eol.md", "Only the line end at the very bottom is different."), ("empty.md", "A new page, still empty."), ("gone.md", "The page was empty.")):
            dlg.locator(f"[data-path='{path}']").click()
            expect(dlg.locator(".all-diff")).to_have_text(text)
        dlg.locator("[data-path='win.md']").click()
        expect(dlg.locator(".add")).to_have_text("Three.")
        expect(dlg.locator(".del")).to_have_count(0)
        dlg.locator("[data-path='gone.md']").click()
        p.keyboard.press("p")
        expect(dlg.locator(".all-name h3")).to_have_text("Eol")
        expect(dlg.locator(".all-diff")).to_have_text("Only the line end at the very bottom is different.")
        self.assertEqual(self.problems, [])

    def test_the_large_view_keeps_up(self):
        self.others(a="".join(f"Line {i}.\n" for i in range(60)).encode())
        p, _ = self.begin()
        lines = [f"Line {i}.\n" for i in range(60)]
        lines[5], lines[30], lines[50] = "Line five.\n", "Line thirty.\n", "Line fifty.\n"
        self.written(a="".join(lines), **{f"b{i}": f"# B{i}\n" for i in range(8)})
        p.locator("#moreBtn").click()
        p.get_by_role("menuitem", name="All changed pages").click()
        dlg = p.locator(".all-dlg")
        at, name = dlg.locator(".all-at"), dlg.locator(".all-name h3")
        # N pressed faster than the pages come.
        expect(at).to_have_text("1 change")
        p.evaluate("(() => { const f = window.fetch; window.fetch = async (u, ...a) => { if (String(u.url || u).includes('/api/site/version')) await new Promise(r => setTimeout(r, window.slow ?? 200)); return f(u, ...a); }; })()")
        for _ in range(4):  # past Deploying, the last page, to the first and its three changes, and on
            p.keyboard.press("n")
        expect(name).to_have_text("B0")
        p.keyboard.press("p")
        expect(at).to_have_text("Change 3 of 3")
        # Fewer pages than the search is for: it stays while there is something in it.
        dlg.locator(".all-find").fill("b3")
        expect(dlg.locator(".mg-file")).to_have_count(1)
        dlg.locator(".mg-file").click()
        dlg.get_by_role("button", name="Discard the changes in B3").click()
        expect(dlg.locator("h2")).to_have_text("9 pages changed")
        expect(dlg.locator(".mg-file")).to_have_count(9)
        p.evaluate("window.slow = 0")
        # Others publish; then a page the editor has not seen; then everything is published from another window.
        self.others(theirs=b"# Theirs\n")
        dlg.locator("#allClose").click()
        self.written(unseen="# Unseen\n")
        p.locator("#moreBtn").click()
        p.get_by_role("menuitem", name="All changed pages").click()
        expect(dlg.locator(".mg-sub")).to_contain_text("Others published 1 change since")
        expect(at).to_have_text("1 change")
        dlg.locator("[data-path='unseen.md']").click()
        expect(dlg.locator(".add")).to_have_text("Unseen")
        dlg.get_by_role("button", name="Edit this page").click()
        expect(p.locator("#docName")).to_have_text("Unseen")
        expect(p.locator("#changesPane .add")).to_have_text("# Unseen")
        p.locator("#moreBtn").click()
        p.get_by_role("menuitem", name="All changed pages").click()
        expect(dlg.locator(".mg-file")).to_have_count(10)
        expect(at).to_have_text("1 change")  # a page asked for while it is published is not there any more: a 404
        next(iter(self.run_.app.gitsvc.repos.values())).publish("All of it", "", False)
        expect(dlg.locator("h2")).to_have_text("Everything is published")
        self.assertEqual(self.problems, [])

    def test_changes_on_a_phone(self):
        p, _ = self.begin()
        p.set_viewport_size({"width": 390, "height": 800})
        pane = p.locator("#changesPane")
        p.locator("#moreBtn").click()
        p.get_by_role("menuitem", name="Changes in this page").click()
        expect(pane.locator(".add")).to_have_text("A word from Ann.")
        expect(p.locator("#editor")).to_be_hidden()
        pane.locator(".add").click()
        expect(pane).to_be_hidden()
        expect(p.locator("#editor")).to_be_focused()
        p.locator("#moreBtn").click()
        p.get_by_role("menuitem", name="All changed pages").click()
        dlg = p.locator(".all-dlg")
        expect(dlg.locator(".diff .add")).to_be_visible()
        dlg.get_by_role("button", name="All changed pages").click()
        expect(dlg.locator(".mg-file")).to_be_visible()
        expect(dlg.locator(".diff")).to_be_hidden()
        self.assertEqual(self.problems, [])

    def test_closing_the_window_meanwhile_and_closing_an_empty_draft(self):
        p, dlg = self.begin()
        held = []
        p.route("**/api/git/publish", lambda r: held.append(r))
        p.get_by_role("button", name="Back to reading").click()
        p.locator(".site-pub").click()
        # Keys for reading do nothing behind the window, and Enter in the summary publishes nothing.
        dlg.get_by_role("button", name="Discard the changes in Deploying").focus()
        p.keyboard.press("e")
        expect(p.locator("body")).to_have_class(re.compile("mode-site"))
        p.locator("#pubTitle").focus()
        p.keyboard.press("Enter")
        expect(dlg.locator("#pubDesc")).to_be_focused()
        self.assertEqual(held, [])
        dlg.locator("#pubGo").click()
        expect(dlg.locator("#pubGo")).to_have_text("Publishing…")
        expect(dlg.locator("#pubAsk")).to_be_disabled()
        p.keyboard.press("Escape")
        expect(dlg).to_have_count(0)
        held[0].continue_()
        expect(p.locator(".toast")).to_contain_text("everyone can see it now")
        p.unroute("**/api/git/publish")
        # A draft whose changes were all discarded.
        p.keyboard.press("e")
        type_page(p, "# Deploying\n\nAnother word.\n")
        expect(p.locator("#gitLabel")).to_have_text("Publish · 1 page")
        p.locator("#gitBtn").click()
        dlg.get_by_role("button", name="Discard the changes in Deploying").click()
        expect(dlg).to_contain_text("Everything is published")
        dlg.locator("summary").click()
        expect(dlg.locator(".pub-branch")).to_contain_text("docs/ann-")
        dlg.get_by_role("button", name="Close the draft branch").click()
        expect(dlg.locator(".pub-branch")).to_have_text("Branch main")
        self.assertEqual(self.problems, [])

    def test_a_review(self):
        p, dlg = self.begin()
        p.locator("#gitBtn").click()
        p.locator("#pubTitle").fill("")
        dlg.locator("#pubAsk").click()
        expect(dlg.locator(".pub-error")).to_contain_text("Say in a few words")
        p.locator("#pubTitle").fill("A word about deploying")
        dlg.locator("#pubAsk").click()
        dlg.locator("#pubSend").click()
        expect(dlg).to_contain_text("Your changes are sent for review")
        expect(p.locator("#gitLabel")).to_have_text("In review")
        self.assertNotIn("A word from Ann", self.main("ops/deploy.md"))
        p.keyboard.press("Escape")
        type_page(p, "# Deploying\n\nA word from Ann, and another.\n")
        expect(p.locator("#saveState")).to_have_text("Saved")
        p.locator("#gitBtn").click()
        expect(dlg.locator("#pubHead")).to_have_text("In review")
        expect(dlg).to_contain_text("Others look at your changes as “A word about deploying”")
        expect(dlg.locator(".pub-files > li")).to_have_count(1)
        expect(dlg.locator("#pubAsk")).to_have_count(0)
        # The host wants the review: it says so, and nothing is lost.
        self.host.require_review = True
        dlg.locator("#pubGo").click()
        expect(dlg.locator("h2")).to_have_text("Publish before the review is done?")
        dlg.locator(".dlg-actions .primary").click()
        expect(dlg).to_contain_text("It needs a review first")
        expect(dlg).to_contain_text("GitHub publishes it once somebody else says that it looks good")
        expect(dlg).to_contain_text("approving review")
        dlg.locator("#pubAskNow").click()
        expect(dlg.locator("h2")).to_have_text("Who should look at it")
        p.keyboard.press("Escape")
        self.host.require_review = False
        p.locator("#gitBtn").click()
        dlg.locator("#pubGo").click()
        dlg.locator("#pubSure").click()
        expect(dlg).to_contain_text("Everyone can see it now")
        self.assertIn("and another", self.main("ops/deploy.md"))
        self.assertEqual(len(self.host.prs), 1)
        expect(p.locator("#gitLabel")).to_have_text("Published")
        self.assertEqual(self.problems, [])

    def test_from_the_page_on_a_phone(self):
        self.page.set_viewport_size({"width": 390, "height": 780})
        p, dlg = self.begin()
        self.assertEqual(p.locator("#gitLabel").inner_text(), "Publish")
        p.get_by_role("button", name="Back to reading").click()
        expect(p.locator(".site-draft")).to_be_visible()
        p.reload()  # the editor is not loaded then
        p.locator(".site-pub").click()
        expect(dlg.locator(".pub-files > li")).to_have_count(1)
        box = dlg.bounding_box()
        self.assertEqual((box["x"], box["width"]), (0, 390))
        self.assertLessEqual(box["y"] + box["height"], 780)
        dlg.locator("#pubGo").click()
        expect(dlg).to_contain_text("Everyone can see it now")
        dlg.locator(".dlg-actions").get_by_role("button", name="Close").click()
        expect(p.locator(".site-pub")).to_be_hidden()
        expect(p.locator(".site-draft")).to_have_count(0)
        expect(p.locator(".site-doc")).to_contain_text("A word from Ann.")
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 390)
        self.assertEqual(self.problems, [])


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class HostLoginUITest(TokenHostUI):
    """Logging in at the git host: there and back in a real browser, between two sites (fakehost.py)."""

    def setUp(self):
        from app.tests.fakehost import FakeHost

        self.host = FakeHost()
        self.host.ask = True
        super().setUp()
        self.host.attach(self.run_.app, self.run_.port)

    def tearDown(self):
        super().tearDown()
        self.host.close()

    def make_config(self):
        from app.tests.fakehost import secret_file

        cfg = super().make_config()
        cfg.login_methods, cfg.client_id, cfg.client_secret_file = ["oauth", "token"], "the-client", secret_file(self.tmp.name)
        return cfg

    def running_args(self):
        from app.tests.test_publish import FakeGitHub
        from app.tests.test_server import fake_github

        people, pulls = fake_github(self.host.people), FakeGitHub(self.host.people, self.bare)
        return (lambda url, headers: (pulls.get if "/pulls" in url else people)(url, headers), "github.test", pulls.send)

    def test_there_and_back(self):
        p = self.page
        p.goto(self.base + "/")
        button = p.get_by_role("button", name="Log in with GitHub")
        expect(p.get_by_role("button", name="Use a token instead")).to_be_visible()
        button.click()
        p.get_by_role("link", name="Cancel").click()
        expect(p.locator(".error")).to_have_text("The login at GitHub was cancelled. ")
        self.assertEqual(p.url, self.base + "/", "nothing of it stays in the address")
        # A token is still possible here, and back.
        p.get_by_role("button", name="Use a token instead").click()
        expect(p.locator("input[name=token]")).to_be_visible()
        p.get_by_role("button", name="Log in with GitHub instead").click()
        button.click()
        p.get_by_role("link", name="Authorize").click()
        expect(p.get_by_role("heading", name="Welcome, Ann")).to_be_visible()
        p.get_by_label("Email").fill("ann@example.com")
        p.get_by_role("button", name="Register").click()
        expect(p.locator(".site-home")).to_be_visible()
        # Logged out, and in again: without registering.
        p.locator(".site-bar .acc-btn").click()
        p.get_by_role("button", name="Log out", exact=True).click()
        expect(p.locator("#tokenNote")).to_contain_text("still signed in to GitHub")
        button.click()
        p.get_by_role("link", name="Authorize").click()
        expect(p.locator(".site-home")).to_be_visible()
        # Somebody the host shows no repository.
        p.locator(".site-bar .acc-btn").click()
        p.get_by_role("button", name="Log out", exact=True).click()
        expect(button).to_be_visible()
        self.host.user = (3, "out")
        ad = self.run_.app.auth.adapter
        ad.no_access = lambda: ("sign in there first", "https://github.com/orgs/acme/sso")
        button.click()
        p.get_by_role("link", name="Authorize").click()
        expect(p.locator(".steps")).to_contain_text("single sign-on")
        expect(p.get_by_role("link", name="Sign in to")).to_have_attribute("href", "https://github.com/orgs/acme/sso")
        self.assertEqual(self.problems, [])

    def test_back_to_the_page_asked_for(self):
        p = self.page
        self.host.ask = False
        p.goto(self.base + "/docs/ops/deploy?x=1#top")
        self.assertTrue(p.get_by_role("button", name="Log in with GitHub").locator("svg.host-logo").is_visible())
        p.get_by_role("button", name="Log in with GitHub").click()
        p.get_by_role("button", name="Register").click()
        expect(p.locator(".site-home")).to_be_visible()
        self.assertEqual(p.url, self.base + "/docs/ops/deploy?x=1#top")
        # An address elsewhere, or of the login itself, is never followed.
        for bad in ("https://evil.example/", "//evil.example/", "/\\\\evil.example/", "/login/done", "javascript:alert(1)", "/admin/"):
            p.evaluate("bad => sessionStorage.setItem('docs-editor:place', bad)", bad)
            p.goto(self.base + "/login/done")
            expect(p.locator(".site-home")).to_be_visible()
            self.assertTrue(p.url.startswith(self.base + "/"), p.url)
            self.assertNotIn("login", p.url)
            self.assertNotIn("admin", p.url)

    def test_no_access(self):
        p = self.page
        self.host.ask = False
        self.host.user = (3, "out")
        p.goto(self.base + "/docs/ops/deploy")
        p.get_by_role("button", name="Log in with GitHub").click()
        expect(p.get_by_role("heading", level=1)).to_have_text("You can’t open docs yet")
        expect(p.locator(".pill")).to_contain_text("Logged in at GitHub as out")
        self.assertFalse(self.run_.app.sessions.all())
        self.host.user = (2, "vic")
        p.get_by_role("button", name="Switch account").click()
        expect(p.locator(".site-doc h1")).to_have_text("Deploying")
        self.assertEqual(self.host.seen[-1][1].get("prompt") or self.host.seen[-2][1].get("prompt"), "select_account")
        self.assertEqual(self.problems, [])

    def test_again_before_publishing(self):
        from app.tests.test_token_care import LoginBeforePublishingTest

        p = self.page
        self.host.ask = False
        p.goto(self.base + "/")
        p.get_by_role("button", name="Log in with GitHub").click()
        p.get_by_role("button", name="Register").click()
        expect(p.locator(".site-home")).to_be_visible()
        self.app = self.run_.app
        c = self.run_.client()
        cookie = lambda: next(k["value"] for k in p.context.cookies() if k["name"] == "de")
        c.cookie = "de=" + cookie()
        p.goto(self.base + "/docs/ops/deploy")
        self.open_editor("docs")
        type_page(p, "# Deploying\n\nTyped before the login.\n")
        expect(p.locator("#saveState")).to_have_text("Saved")
        LoginBeforePublishingTest.aged(self, c, 100)
        p.evaluate("window.__same = true")
        p.locator("#gitBtn").click()
        p.locator("#pubGo").click()
        dlg = p.locator("#reloginDlg")
        self.host.ask, self.host.user = True, (1, "ann")
        for link, said in (("Cancel", "was cancelled"), ("Authorize", "")):
            with p.expect_popup() as win:
                dlg.get_by_role("button", name="Log in with GitHub").click()
            win.value.get_by_role("link", name=link).click()
            if said:
                expect(dlg.get_by_role("alert")).to_contain_text(said)
        expect(dlg).to_have_count(0)
        expect(p.locator(".pub-dlg")).to_contain_text("Everyone can see it now")  # publishing went on by itself
        for _ in range(50):
            if win.value.is_closed():
                break
            p.wait_for_timeout(100)
        self.assertTrue(win.value.is_closed())
        self.assertTrue(p.evaluate("window.__same"), "the page was not loaded again")
        self.assertIn("Typed before the login.", p.locator("#editor").input_value())
        self.assertEqual([m for m in self.problems if "status of 403" not in m], [])

    def test_the_session_is_over(self):
        p = self.page
        self.host.ask = False
        p.goto(self.base + "/")
        p.get_by_role("button", name="Log in with GitHub").click()
        p.get_by_role("button", name="Register").click()
        expect(p.locator(".site-home")).to_be_visible()
        p.goto(self.base + "/docs/ops/deploy")
        self.open_editor("docs")
        p.evaluate("window.__same = true")
        expect(p.locator(".site-welcome")).to_have_count(1)  # until it is closed
        # The session ends while what was typed is on its way: typed later, the login could be there first.
        def ended(route):
            for s in self.run_.app.sessions.all():
                self.run_.app.auth._end(s.id)
            route.continue_()

        p.route("**/api/fs/file*", ended, times=1)
        type_page(p, "# Typed when it was over\n")
        dlg = p.locator("#reloginDlg")
        with p.expect_popup():
            dlg.get_by_role("button", name="Log in with GitHub").click()
        expect(dlg).to_have_count(0)
        expect(p.locator("#netBadge")).to_be_hidden()
        self.assertTrue(p.evaluate("window.__same"), "the page was not loaded again")
        p.reload()
        self.open_editor("docs")
        expect(p.locator("#editor")).to_have_value("# Typed when it was over\n")
        # (403: a request on its way with the old session's CSRF token, sent again with the new one.)
        self.assertEqual([m for m in self.problems if "status of 403" not in m], [])


    def over(self):
        for s in self.run_.app.sessions.all():
            self.run_.app.auth._end(s.id)
        self.page.locator(".site-search").fill("deploy")
        self.page.keyboard.press("Enter")
        return self.page.locator("#reloginDlg")

    def test_as_somebody_else(self):
        p, host = self.page, self.host
        host.ask = False
        button = p.get_by_role("button", name="Log in with GitHub")
        who = lambda: p.evaluate("import('/static/editor/api.js').then(m => m.session.user.login)")
        # At the host as another account than the one that is wanted: asked which one, from then on.
        host.user, host.chosen = (1, "ann"), (2, "vic")
        p.goto(self.base + "/")
        button.click()
        p.get_by_role("button", name="Log in with another account").click()
        button.click()
        expect(p.locator(".site-home")).to_be_visible()
        self.assertEqual(who(), "vic")
        host.chosen = (1, "ann")
        self.over().get_by_role("button", name="Log in as someone else").click()
        expect(p.locator("#reloginDlg")).to_have_count(0)
        button.click()
        p.get_by_role("button", name="Register").click()
        expect(p.locator(".site-home")).to_be_visible()
        self.assertEqual(who(), "ann")
        # In the window over the page.
        host.user = (2, "vic")
        dlg = self.over()
        with p.expect_popup():
            dlg.get_by_role("button", name="Log in with GitHub").click()
        expect(dlg.get_by_role("alert")).to_contain_text("You came back from GitHub as vic, and this page is for ann. Try again, and choose ann there.")
        with p.expect_popup():
            dlg.get_by_role("button", name="Log in with GitHub").click()
        expect(dlg).to_have_count(0)
        self.assertEqual(who(), "ann")
        self.assertFalse(p.evaluate("sessionStorage.getItem('docs-editor:switch')"))

    def test_access_lost_while_a_page_is_open(self):
        p, host = self.page, self.host
        host.ask = False
        p.goto(self.base + "/docs/ops/deploy")
        p.get_by_role("button", name="Log in with GitHub").click()
        p.get_by_role("button", name="Register").click()
        expect(p.locator(".site-home")).to_be_visible()
        dlg = self.over()
        host.roles[1] = None
        with p.expect_popup():
            dlg.get_by_role("button", name="Log in with GitHub").click()
        expect(dlg.get_by_role("alert")).to_contain_text("GitHub shows ann no access to")
        dlg.get_by_role("button", name="What you can do").click()
        expect(p.get_by_role("heading", name="You can’t open")).to_be_visible()
        expect(p.get_by_role("button", name="Switch account")).to_be_visible()


EXPORT_SITE = {
    **SITE,
    "guide/setup.md": b"# Setting up\n\n![The installer](assets/shot.png)\n\n## Install\n\nRun the installer. #onboarding\n\n### On macOS\n\n"
                      b"Open the installer from Downloads and confirm. Read [the manual](../files/manual.pdf).\n",
    "guide/assets/shot.png": PNG,
    "files/manual.pdf": b"%PDF-1.4 not really\n",
    "ops/hostile.md": b"# Odd <img src=x onerror=\"window.__pwned=1\"> page\n\nThe word installer appears here too.\n",
}


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class HtmlExportUITest(BrowserTest):
    """HTML exports, opened from disk with no server: the whole site as a .zip, and one page, each
    with a search that shows the sections a hit is in and the hit itself."""

    login_as, work, visit = EditorUITest.login_as, EditorUITest.work, SiteUITest.visit

    def offline_page(self):
        """A browser page with no server behind it; policy violations and errors count as problems."""
        ctx = self.browser.new_context()
        page = ctx.new_page()
        page.on("console", lambda m: m.type in ("error", "warning") and self.problems.append(m.text))
        page.on("pageerror", lambda e: self.problems.append(str(e)))
        page.on("request", lambda r: not r.url.startswith(("file:", "data:")) and self.problems.append("request " + r.url))
        page.add_init_script("document.addEventListener('securitypolicyviolation', e => console.error('CSP ' + e.violatedDirective + ' ' + e.blockedURI))")
        return ctx, page

    def test_the_whole_site_as_static_pages_with_search(self):
        import zipfile

        self.visit("ann")
        publish(self.run_, self.tmp.name, EXPORT_SITE)
        p = self.page
        p.goto(self.base + "/")
        expect(p.locator(".site-doc h1")).to_have_text("Handbook")
        with p.expect_download() as d:
            p.get_by_role("button", name="Download as HTML").click()
        expect(p.locator(".site-side-foot [role=status]")).to_contain_text("Downloaded 5 pages and 2 files.")
        out = os.path.join(self.tmp.name, "unzipped")
        with zipfile.ZipFile(d.value.path()) as z:
            names = set(z.namelist())
            z.extractall(out)
        top = sorted({n.split("/")[0] for n in names})
        self.assertEqual(len(top), 1, top)
        site = os.path.join(out, top[0])
        for f in ("index.html", "guide/index.html", "guide/setup.html", "ops/deploy.html", "ops/hostile.html", "ops/index.html",
                  "tags/index.html", "tags/onboarding.html", "site-files/site.css", "site-files/search.js", "site-files/search-index.js",
                  "guide/assets/shot.png", "files/manual.pdf"):
            self.assertIn(f"{top[0]}/{f}", names)
        with open(os.path.join(site, "guide/assets/shot.png"), "rb") as f:
            self.assertEqual(f.read(), PNG)
        with open(os.path.join(site, "ops/hostile.html"), encoding="utf-8") as f:
            self.assertNotIn("<img src=x", f.read())

        ctx, q = self.offline_page()
        q.goto("file://" + os.path.join(site, "index.html"))
        expect(q.locator(".site-doc h1")).to_have_text("Handbook")
        expect(q.locator(".site-tree")).to_contain_text("Guide")
        # Links: a page with its heading; the nav marks where you are; the picture, the tag and the download.
        q.locator(".site-doc").get_by_role("link", name="setting up").click()
        expect(q.locator(".site-doc h1")).to_have_text("Setting up")
        self.assertTrue(q.url.endswith("/guide/setup.html#h-install"), q.url)
        expect(q.locator(".site-tree [aria-current=page]")).to_have_text("Setting up")
        expect(q.locator(".site-meta")).to_contain_text("Last changed by Bo")
        expect(q.locator(".site-backlinks")).to_contain_text("Handbook")
        expect(q.locator(".site-backlinks")).to_contain_text("Deploying")
        self.assertTrue(q.locator(".site-doc img").evaluate("i => i.complete && i.naturalWidth === 1"))
        self.assertEqual(q.locator(".site-doc a", has_text="the manual").get_attribute("href"), "../files/manual.pdf")
        q.locator(".site-doc a.tag").click()
        expect(q.locator(".site-doc h1")).to_have_text("#onboarding")
        q.goto("file://" + os.path.join(site, "ops/deploy.html"))
        expect(q.locator(".site-doc .mmd svg")).to_have_count(1)
        q.locator(".site-doc a.wikilink").click()
        expect(q.locator(".site-doc h1")).to_have_text("Setting up")

        # Search every page: each hit under its page, with the headings it is in and the words marked.
        q.goto("file://" + os.path.join(site, "ops/deploy.html"))
        q.keyboard.press("/")
        q.keyboard.type("installer")
        panel = q.locator("#mdx-panel")
        expect(panel).to_be_visible()
        expect(q.locator("#mdx-status")).to_have_text("3 sections on 2 pages.")
        group = panel.locator(".mdx-group", has=q.locator(".mdx-page", has_text="Setting up"))
        paths = group.locator(".mdx-path").evaluate_all("els => els.map(e => [...e.children].map(c => c.textContent))")
        self.assertEqual(paths, [["Install"], ["Install", "On macOS"]])
        expect(group.locator(".mdx-snip mark").first).to_have_text("installer")
        expect(group.locator(".mdx-snip").nth(1)).to_contain_text("Open the installer from Downloads")
        expect(panel.locator(".mdx-page", has_text="Odd")).to_contain_text("<img")
        # A hit on another page opens there, with the words marked in that section.
        group.locator("a.mdx-hit-link").nth(1).click()
        expect(q.locator(".site-doc h1")).to_have_text("Setting up")
        self.assertIn("/guide/setup.html?q=installer#h-on-macos", q.url)
        expect(q.locator("mark.mdx-hit")).to_have_count(1)
        expect(q.locator("mark.mdx-hit")).to_have_text("installer")
        self.assertEqual(q.locator("#mdx-q").input_value(), "installer")
        # A hit on this page: marked in place. Arrows and Enter work too.
        q.locator("#mdx-q").fill("run the")
        expect(q.locator("#mdx-status")).to_have_text("1 section.")
        q.keyboard.press("ArrowDown")
        q.keyboard.press("Enter")
        expect(panel).to_be_hidden()
        expect(q.locator("mark.mdx-hit")).to_have_text(["Run", "the"])
        self.assertTrue(q.url.endswith("/guide/setup.html?q=installer#h-install"), q.url)
        q.locator("#mdx-q").fill("nothing like this")
        expect(q.locator("#mdx-status")).to_have_text("Nothing found for “nothing like this”.")
        q.keyboard.press("Escape")
        expect(panel).to_be_hidden()
        self.assertIsNone(q.evaluate("window.__pwned"))
        ctx.close()
        self.assertEqual(self.problems, [])

    def test_one_page_export_searches_itself(self):
        publish(self.run_, self.tmp.name, {"guide.md": GUIDE + b"\n### Details\n\nStep three, with details.\n"})
        _, ctx = self.login_as("ann")
        p = self.page
        p.goto(self.base + "/docs/guide?edit")
        expect(p.locator("#docName")).to_have_text("Guide")
        p.locator("#moreBtn").click()
        with p.expect_download() as d:
            p.get_by_role("menuitem", name=re.compile("^Export as HTML")).click()
        path = os.path.join(self.tmp.name, "guide.html")
        d.value.save_as(path)
        ctx.close()
        ctx, q = self.offline_page()
        q.goto("file://" + path)
        expect(q.locator("article.md h1")).to_have_text("Guide")
        q.locator("#mdx-q").fill("step")
        expect(q.locator("#mdx-status")).to_have_text("3 sections.")
        paths = q.locator(".mdx-path").evaluate_all("els => els.map(e => [...e.children].map(c => c.textContent))")
        self.assertEqual(paths, [["Guide"], ["Guide", "Later"], ["Guide", "Later", "Details"]])
        expect(q.locator(".mdx-snip mark")).to_have_text(["Step", "Step", "Step"])
        q.locator("a.mdx-hit-link").nth(2).click()
        expect(q.locator("mark.mdx-hit")).to_have_text(["Step"])
        expect(q.locator("mark.mdx-hit")).to_be_in_viewport()
        self.assertTrue(q.url.endswith("#h-details"), q.url)
        ctx.close()
        self.assertEqual(self.problems, [])

    def test_several_pages_in_one_file_search_by_page(self):
        publish(self.run_, self.tmp.name, {"guide.md": GUIDE, "talk.md": SLIDES})
        _, ctx = self.login_as("ann")
        p = self.page
        p.goto(self.base + "/docs/guide?edit")
        expect(p.locator("#docName")).to_have_text("Guide")
        p.locator("#selectBtn").click()
        p.locator("#selAll").click()
        p.locator("#selBar [data-sel=export]").click()
        with p.expect_download() as d:
            p.get_by_role("menuitem", name=re.compile("^Export HTML")).click()
        path = os.path.join(self.tmp.name, "both.html")
        d.value.save_as(path)
        ctx.close()
        ctx, q = self.offline_page()
        q.goto("file://" + path)
        q.locator("#mdx-q").fill("step")
        expect(q.locator("#mdx-status")).to_have_text("3 sections.")
        paths = q.locator(".mdx-path").evaluate_all("els => els.map(e => [...e.children].map(c => c.textContent))")
        self.assertEqual(paths, [["Kickoff", "Next steps"], ["Guide"], ["Guide", "Later"]],
                         "a hit in a heading ranks first; each document's title starts its trail; the contents list is not searched")
        q.locator("#mdx-q").fill("next steps")
        expect(q.locator("#mdx-status")).to_have_text("1 section.")
        paths = q.locator(".mdx-path").evaluate_all("els => els.map(e => [...e.children].map(c => c.textContent))")
        self.assertEqual(paths[0], ["Kickoff", "Next steps"])
        q.locator("a.mdx-hit-link").first.click()
        expect(q.locator("mark.mdx-hit")).to_have_text(["Next", "steps"])
        ctx.close()
        self.assertEqual(self.problems, [])


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class DashboardUITest(BrowserTest):
    def test_dashboard(self):
        app = self.run_.app
        password = app.dashboard.password.create()
        c = self.run_.client()
        self.assertEqual(c.post("/api/register", {"invite": app.accounts.create_invite(), "login": "ann", "name": HOSTILE, "email": "ann@example.com", "method": "key"})[0], 200)
        c.refresh_csrf()
        c.request("PUT", "/api/fs/file?path=a.md", b"# A")
        ctx = self.browser.new_context(viewport={"width": 390, "height": 800}, http_credentials={"username": "admin", "password": password})
        p = ctx.new_page()
        p.on("console", lambda m: m.type in ("error", "warning") and self.problems.append(m.text))
        p.on("pageerror", lambda e: self.problems.append(str(e)))
        p.goto(self.base + "/admin")
        self.assertEqual(p.url, self.base + "/admin/")
        row = p.locator("#editors tbody tr")
        expect(row).to_have_count(1)
        expect(row).to_contain_text(HOSTILE)
        expect(row).to_contain_text("away")
        self.assertIsNone(p.evaluate("window.__pwned"))
        expect(p.locator("#workers tbody tr")).to_have_count(1)
        expect(p.locator("#attention")).to_be_hidden()
        self.assertTrue(p.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the tables scroll, not the page")
        p.locator("#find").fill("nobody")
        expect(p.locator("#editors")).to_contain_text("Nobody by that name.")
        p.locator("#find").fill("ANN")
        expect(row).to_contain_text(HOSTILE)
        p.locator("#find").fill("")
        # A long list scrolls in its own box, under its headings, and stays where it is when it is refreshed.
        status = app.dashboard.status
        one = status()["editors"][0]
        app.dashboard.status = lambda: {**status(), "editors": [one] + [{**one, "account": f"server-{i:016x}", "name": f"Person {i:04}"} for i in range(1500)]}
        expect(row).to_have_count(1501, timeout=15000)
        box = p.locator(".scroll", has=p.locator("#editors"))
        self.assertLess(box.evaluate("e => e.clientHeight"), 800)
        box.evaluate("e => { e.scrollTop = 20000; }")
        box.evaluate("e => { e.scrollLeft = 200; }")
        for what in ("e.querySelector('th').getBoundingClientRect().top - e.getBoundingClientRect().top", "e.querySelector('td').getBoundingClientRect().left - e.getBoundingClientRect().left"):
            self.assertLess(abs(box.evaluate(f"e => {what}")), 3, "the headings and the names stay in view")
        p.evaluate("() => { document.querySelector('#editors tbody').dataset.old = 1; }")
        p.wait_for_function("() => !document.querySelector('#editors tbody').dataset.old", timeout=15000)
        self.assertEqual(box.evaluate("e => [e.scrollTop, e.scrollLeft]"), [20000, 200])
        app.dashboard.status = status
        expect(row).to_have_count(1, timeout=15000)
        # It goes on by itself, and says what needs attention.
        r = app.gitsvc.repo(c.get("/api/session")[2]["user"]["account"])
        r.commit()
        r.backup = {"ok": False, "at": 1}                                     # (of the draft that is open)
        expect(p.locator("#attention")).to_contain_text("The last backup of 1 editor failed.", timeout=15000)
        self.assertEqual(self.problems, [])
        # Turned off while it is open: it says so, and keeps showing what it had.
        app.dashboard.password.off()
        expect(p.locator("#fresh")).to_contain_text("The dashboard was turned off.", timeout=15000)
        expect(row).to_have_count(1)
        ctx.close()
        self.problems.clear()  # the browser notes the 404 above


if __name__ == "__main__":
    unittest.main()
