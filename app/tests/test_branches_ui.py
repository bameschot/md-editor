"""The branch menu in the browser: finding one, going there and back, and every open window following."""

import os
import re
import unittest

from app.server import config
from app.tests import test_branches, test_browser
from app.tests.support import bare_repo_with_users, make_config
from app.tests.test_gitcore import git, put
from app.tests.test_publish import FakeGitHub

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = sync_playwright = None

FAQ = b"# FAQ\n\nAsked often.\n"
GUIDE = b"# Guide\n\nHello.\n"


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class BranchMenuTest(test_browser.BrowserTest):
    B = test_branches.BranchesTest
    PEOPLE, login, repo, draft, push, look, fetch = B.PEOPLE, B.login, B.repo, B.draft, B.push, B.look, B.fetch

    def setUp(self):
        test_browser.BrowserTest.setUp(self)
        self.app = self.run_.app
        self.bo = self.login("bo")
        self.sent = self.draft(self.bo, "guide/faq.md", FAQ, "Write the FAQ")
        self.push("feature/api", {"api.md": b"# API\n\nCalls.\n"})
        self.ann = self.login("ann")
        put(self.ann, "guide.md", GUIDE)
        self.r = self.repo(self.ann)
        self.r.commit()
        self.host.prs[1]["asked"] = [1]
        self.look()
        self.page.close()
        self.ctx = self.browser.new_context()
        name, value = self.ann.cookie.split("=", 1)
        self.ctx.add_cookies([{"name": name, "value": value, "url": self.base}])
        self.page = self.window("/docs/guide")

    def make_config(self):
        self.bare = bare_repo_with_users(self.tmp.name)
        self.host = FakeGitHub(dict(self.PEOPLE), self.bare)
        return make_config(self.tmp.name, kind="github", upstream_url=self.bare, api_url="https://api.github.test")

    def running_args(self):
        return self.host.get, "github.test", self.host.send

    def tearDown(self):
        # (a save for another branch than the one that is open is refused, and kept in the browser)
        self.assertEqual([m for m in self.problems if "status of 409" not in m], [])
        self.app.gitsvc.stop()
        self.ctx.close()
        test_browser.BrowserTest.tearDown(self)

    def window(self, address):
        page = self.ctx.new_page()
        page.on("console", lambda m: m.type in ("error", "warning") and self.problems.append(m.text))
        page.on("pageerror", lambda e: self.problems.append(str(e)))
        page.add_init_script("document.addEventListener('securitypolicyviolation', e => console.error('CSP ' + e.violatedDirective))")
        page.add_init_script("if (!('data' in DOMException.prototype)) Object.defineProperty(DOMException.prototype, 'data', { get() { return null; } })")  # (as in Firefox)
        page.goto(self.base + address)
        return page

    def file(self):
        with open(os.path.join(self.r.work, "guide.md"), encoding="utf-8") as f:
            return f.read()

    def rows(self, page=None):
        return (page or self.page).locator(".br-row .br-title")

    def menu(self, page=None):
        page = page or self.page
        page.locator(".br-btn:visible").click()
        expect(page.locator(".br-say")).not_to_contain_text("Looking")

    def go(self, title, page=None):
        self.menu(page)
        (page or self.page).locator(".br-row", has_text=title).click()
        expect((page or self.page).locator(".br-dlg")).to_have_count(0)

    def heading(self, text, page=None):
        expect((page or self.page).locator(".site-doc h1")).to_have_text(text)

    def test_find_one(self):
        p = self.page
        expect(p.locator(".site-bar .br-btn")).to_have_text("Your draft")
        self.menu()
        expect(self.rows()).to_have_text(["Your draft", "Published pages", "Write the FAQ", "feature/api"])
        faq = p.locator(".br-row", has_text="Write the FAQ")
        for words in ("Bo", "guide/faq.md", "Waiting for you"):
            expect(faq).to_contain_text(words)
        expect(faq).not_to_contain_text(self.sent)
        expect(faq).not_to_contain_text("Read only")  # (everyone who writes can help with it)
        expect(p.locator(".br-row", has_text="feature/api")).to_contain_text("Read only")
        field = p.locator(".br-search")
        expect(field).to_be_focused()
        for text, found in (("bo", ["Write the FAQ"]), ("FAQ", ["Write the FAQ"]), ("feature", ["feature/api"]), (self.sent, ["Write the FAQ"]), ("main", ["Published pages"]), ("api.md", ["feature/api"]), ("guide/", ["Write the FAQ"]), ("your draft", ["Your draft"]), ("nowhere", [])):
            field.fill(text)
            expect(self.rows()).to_have_text(found)
        expect(p.locator(".br-say")).to_contain_text("No draft has that")
        p.keyboard.press("Escape")
        expect(field).to_have_value("")
        p.get_by_role("button", name="Waiting for me · 1").click()
        expect(self.rows()).to_have_text(["Write the FAQ"])
        p.get_by_role("button", name="Mine", exact=True).click()
        expect(self.rows()).to_have_text(["Your draft"])
        p.get_by_role("button", name="All", exact=True).click()
        # With the keys alone.
        field.focus()
        expect(p.locator('.br-row[aria-selected="true"] .br-title')).to_have_text("Published pages")  # the first that isn't open now
        p.keyboard.press("ArrowUp")
        p.keyboard.press("ArrowUp")
        expect(p.locator('.br-row[aria-selected="true"] .br-title')).to_have_text("feature/api")
        self.assertEqual(field.get_attribute("aria-activedescendant"), p.locator('.br-row[aria-selected="true"]').get_attribute("id"))
        p.keyboard.press("Enter")
        expect(p.locator(".br-bar:visible")).to_contain_text("The branch feature/api")
        expect(p.locator(".site-bar .br-btn")).to_have_text("feature/api")
        self.heading("Docs")  # the page that was open isn't in there

    def test_read_and_come_back(self):
        p = self.page
        self.heading("Guide")
        self.go("Write the FAQ")
        bar = p.locator(".br-bar:visible")
        expect(bar).to_contain_text("Bo’s draft: Write the FAQ")
        self.heading("guide")  # (a folder there)
        expect(bar).to_contain_text("Select words to comment on them. What you write here goes to Bo.")
        expect(p.locator(".site-pub")).to_be_hidden()
        expect(p.locator(".site-edit")).to_be_visible()
        expect(p.locator('.site-tree a[href="/docs/guide"]')).to_have_count(0)
        bar.locator("summary").click()
        bar.locator("li a", has_text="FAQ").click()
        self.heading("FAQ")
        expect(p.locator(".site-meta")).to_contain_text("New pageNot published yet.")
        expect(p.locator(".site-meta")).to_contain_text("Last changed by Bo")
        p.locator(".site-doc h1").click()  # (the list closes)
        expect(bar.locator("details")).not_to_have_attribute("open", "")
        p.reload()  # it stays open
        self.heading("FAQ")
        expect(bar).to_be_visible()
        bar.get_by_role("button", name="Back to your draft").click()
        expect(bar).to_have_count(0)
        expect(p.locator(".site-edit")).to_be_visible()
        p.goto(self.base + "/docs/guide")
        self.heading("Guide")
        expect(p.locator(".site-pub")).to_be_visible()

    def test_from_the_editor(self):
        """What is typed a moment before goes with your own draft, and the open tabs are there when you are back."""
        p = self.page
        p.locator(".site-edit").click()
        expect(p.locator("#docName")).to_have_text("Guide")
        test_browser.type_page(p, "# Guide\n\nHello, typed just now.\n")
        self.go("feature/api")
        expect(p.locator("body")).to_have_class(re.compile("mode-site"))
        expect(p.locator(".br-bar:visible")).to_contain_text("feature/api")
        self.assertEqual(git("show", f"{self.r.draft()}:guide.md", cwd=self.r.work), "# Guide\n\nHello, typed just now.")
        p.locator(".site-tree a", has_text="API").click()
        self.heading("API")
        p.locator(".br-bar:visible .btn:not(.br-finish)").click()
        expect(p.locator(".br-bar:visible")).to_have_count(0)
        p.goto(self.base + "/docs/guide")
        p.locator(".site-edit").click()
        expect(p.locator("#docName")).to_have_text("Guide")
        expect(p.locator("#editor")).to_have_value(re.compile("typed just now"))

    def test_the_editor_goes_on_where_it_was(self):
        p = self.page
        p.locator(".site-edit").click()
        expect(p.locator("#docName")).to_have_text("Guide")
        self.go("feature/api")
        p.locator(".br-bar:visible .btn:not(.br-finish)").click()
        expect(p.locator(".br-bar:visible")).to_have_count(0)
        p.locator(".site-tree a", has_text="Guide").click()
        p.locator(".site-edit").click()
        expect(p.locator("#docName")).to_have_text("Guide")
        test_browser.type_page(p, "# Guide\n\nAnd on.\n")
        for _ in range(100):
            if "And on." in self.file():
                break
            p.wait_for_timeout(50)
        self.assertIn("And on.", self.file())
        self.assertEqual(self.r.current_branch(), self.r.draft())

    def test_all_windows_go_along(self):
        p, other, site = self.page, self.window("/docs/guide?edit"), self.window("/docs/guide")
        expect(other.locator("#docName")).to_have_text("Guide")
        self.heading("Guide", site)
        test_browser.type_page(other, "# Guide\n\nTyped in the other window.\n")
        self.go("Write the FAQ")
        for w in (other, site):
            expect(w.locator(".br-bar:visible")).to_contain_text("Write the FAQ")
            expect(w.locator("body")).to_have_class(re.compile("mode-site"))
        p.bring_to_front()
        p.locator(".br-bar:visible .btn:not(.br-finish)").click()
        for w in (p, other, site):
            expect(w.locator(".site-bar .br-btn")).to_have_text("Your draft")
        for _ in range(100):  # what was typed there is in the draft, now if not before
            if "Typed in the other" in self.file():
                break
            p.wait_for_timeout(50)
        self.assertIn("Typed in the other window.", self.file())

    def test_an_address_with_edit(self):
        self.go("feature/api")
        w = self.window("/docs/api?edit")
        self.heading("API", w)
        expect(w.locator(".br-bar:visible")).to_be_visible()
        self.assertNotIn("edit", w.url)
        # The editor has started and waits: that is in nobody's way.
        w.locator(".br-bar:visible .btn:not(.br-finish)").click()
        expect(w.locator(".br-bar:visible")).to_have_count(0)
        w.goto(self.base + "/docs/guide?edit")
        expect(w.locator("#docName")).to_have_text("Guide")
        self.go("feature/api")
        w.reload()
        expect(w.locator(".br-bar:visible")).to_be_visible()
        self.page.locator(".br-bar:visible .btn:not(.br-finish)").click()  # from the other window
        expect(w.locator(".site-edit")).to_be_visible()
        w.goto(self.base + "/docs/guide")
        w.locator(".site-edit").click()
        expect(w.locator("#docName")).to_have_text("Guide")

    def test_it_is_published_while_you_read_it(self):
        p = self.page
        p.locator(".site-edit").click()
        expect(p.locator("#docName")).to_have_text("Guide")
        self.go("Write the FAQ")
        expect(p.locator(".br-bar:visible")).to_contain_text("Write the FAQ")
        self.host.merge(1)
        git("--git-dir", self.bare, "update-ref", "-d", f"refs/heads/{self.sent}")
        self.look()
        self.fetch(self.r)
        expect(p.locator(".br-bar.is-over")).to_contain_text("Bo’s draft “Write the FAQ” was published, and your own pages are open again.")
        expect(p.locator(".site-edit")).to_be_visible()
        p.locator(".br-bar:visible .btn:not(.br-finish)").click()
        expect(p.locator(".br-bar:visible")).to_have_count(0)

    def test_added_to_while_you_read_it(self):
        p = self.page
        p.locator(".site-edit").click()
        expect(p.locator("#docName")).to_have_text("Guide")
        self.go("Write the FAQ")
        p.locator(".br-bar:visible summary").click()
        p.locator(".br-bar:visible li a").click()
        self.heading("FAQ")
        self.push(self.sent, {"guide/faq.md": FAQ + b"\nAnd answered.\n"}, start=self.sent)
        self.fetch(self.r)
        expect(p.locator(".site-doc")).to_contain_text("And answered.")

    def test_what_goes_wrong_is_said(self):
        p = self.page
        self.menu()
        git("--git-dir", self.bare, "update-ref", "-d", "refs/heads/feature/api")
        self.look()
        p.locator(".br-row", has_text="feature/api").click()
        expect(p.locator(".br-err")).to_contain_text("there is no such branch")
        self.problems = [m for m in self.problems if "status of 404" not in m]
        p.keyboard.press("Escape")
        expect(p.locator(".br-dlg")).to_have_count(0)

    def test_on_a_phone(self):
        p = self.page
        p.set_viewport_size({"width": 375, "height": 700})
        self.go("Write the FAQ")
        expect(p.locator(".br-bar:visible")).to_be_visible()
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 375)
        self.menu()
        self.assertLessEqual(p.evaluate("document.querySelector('.br-list').scrollWidth - document.querySelector('.br-list').clientWidth"), 0)


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class LocalMenuTest(test_browser.BrowserTest):
    """In your own checkout: git switch, and you go on writing."""

    def make_config(self):
        self.up, self.work = os.path.join(self.tmp.name, "up.git"), os.path.join(self.tmp.name, "work")
        git("init", "-q", "--bare", "-b", "main", self.up)
        git("clone", "-q", self.up, self.work)
        for key, value in (("user.name", "Me"), ("user.email", "me@example.com")):
            git("config", key, value, cwd=self.work)
        git("checkout", "-q", "-b", "main", cwd=self.work)
        for branch, text in (("main", "# Home\n"), ("api", "# Home of the API\n")):
            git("checkout", "-q", "-B", branch, cwd=self.work)
            self.write(text)
            git("add", "-A", cwd=self.work)
            git("commit", "-q", "-m", branch, cwd=self.work)
            git("push", "-q", "-u", "origin", branch, cwd=self.work)
        git("checkout", "-q", "main", cwd=self.work)
        return config.local(self.work, os.path.join(self.tmp.name, "data"), 0)

    def write(self, text):
        with open(os.path.join(self.work, "README.md"), "w") as f:
            f.write(text)

    def tearDown(self):
        self.assertEqual([m for m in self.problems if "status of 409" not in m], [])
        self.run_.app.gitsvc.stop()
        super().tearDown()

    def test_switch_and_write(self):
        p = self.page
        p.goto(f"{self.base}/launch?t={self.run_.app.auth.new_launch_token()}")
        heading, button = p.locator(".site-doc h1"), p.locator(".site-bar .br-btn")
        expect(button).to_have_text("main")
        button.click()
        p.locator(".br-row", has_text="api").click()
        expect(heading).to_have_text("Home of the API")
        expect(button).to_have_text("api")
        expect(p.locator(".br-bar:visible")).to_have_count(0)
        # In the editor: it stays there, and has the other branch's page.
        p.locator(".site-edit").click()
        expect(p.locator("#docName")).to_have_text("Home of the API")
        test_browser.type_page(p, "# Home of the API\n\nWritten here.\n")
        p.locator("#branchBtn").click()
        p.locator(".br-row", has_text="main").click()
        expect(p.locator("#docName")).to_have_text("Home")
        expect(p.locator("body")).to_have_class(re.compile("mode-edit"))
        self.assertEqual(git("show", "api:README.md", cwd=self.work), "# Home of the API\n\nWritten here.")
        self.assertEqual(git("show", "main:README.md", cwd=self.work), "# Home")

    def test_git_says_no(self):
        p = self.page
        p.goto(f"{self.base}/launch?t={self.run_.app.auth.new_launch_token()}")
        self.write("# Changed in another program\n")
        p.locator(".site-bar .br-btn").click()
        p.locator(".br-row", has_text="api").click()
        expect(p.locator(".br-err")).to_contain_text("git could not open it")
        expect(p.locator(".br-err")).to_contain_text("README.md")


if __name__ == "__main__":
    unittest.main()
