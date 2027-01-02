"""Asking for a review in the browser: choosing whom, a note, changing it and taking it back."""

import re
import unittest

from app.tests import test_branches_ui, test_browser, test_gitcore
from app.tests.support import make_config
from app.tests.test_gitcore import put

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = sync_playwright = None

GUIDE = b"# Guide\n\nHello.\n"


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class AskOnAHostTest(test_browser.BrowserTest):
    B = test_branches_ui.BranchMenuTest
    PEOPLE = {**B.PEOPLE, **{f"tok-p{i}-1": (100 + i, f"p{i}", "editor") for i in range(60)}}
    setUp, tearDown, make_config, running_args, window = B.setUp, B.tearDown, B.make_config, B.running_args, B.window
    login, repo, draft, push, look = B.login, B.repo, B.draft, B.push, B.look

    def ask(self):
        """Ann's own draft, as far as choosing whom to ask."""
        p = self.page
        p.locator(".site-pub").click()
        dlg = p.locator(".pub-dlg")
        dlg.locator("#pubTitle").fill("Write the guide")
        dlg.locator("#pubAsk").click()
        expect(dlg.locator("h2")).to_have_text("Ask for a review")
        return p, dlg

    def test_whom_and_a_note(self):
        p, dlg = self.ask()
        expect(dlg).to_contain_text("“Write the guide”, 1 page")
        find, rows = dlg.locator("#askFind"), dlg.locator(".ask-row")
        expect(find).to_be_focused()
        expect(rows).to_have_count(50)
        expect(dlg.locator(".ask-say")).to_have_text("and 11 others: find them by name")
        # With the keys: Enter takes the first one found.
        p.keyboard.type("bo")
        expect(rows).to_have_count(1)
        p.keyboard.press("Enter")
        expect(dlg.locator(".ask-chip")).to_have_text(["BBo"])
        expect(find).to_have_value("")
        p.keyboard.press("Enter")
        expect(dlg.locator(".ask-chip")).to_have_count(1)
        # With the mouse, and not after all.
        find.fill("p1")
        dlg.locator(".ask-row", has_text=re.compile("p1$")).locator("input").check()
        dlg.locator(".ask-row", has_text="p12").locator("input").check()
        expect(dlg.locator(".ask-row", has_text="p12").locator("input")).to_be_focused()
        dlg.get_by_role("button", name="Don’t ask p12").click()
        expect(dlg.locator(".ask-chip")).to_have_count(2)
        find.fill("nobody")
        expect(dlg.locator(".ask-say")).to_have_text("Nobody of that name can be asked.")
        dlg.locator("#askNote").fill("Is the <b>order</b> right?\n\nThe rest can wait.")
        # Back, and it is all still there.
        dlg.get_by_role("button", name="Back", exact=True).click()
        expect(dlg.locator("#pubTitle")).to_have_value("Write the guide")
        dlg.locator("#pubAsk").click()
        expect(dlg.locator(".ask-chip")).to_have_count(2)
        expect(dlg.locator("#askNote")).to_have_value("Is the <b>order</b> right?\n\nThe rest can wait.")
        dlg.locator("#pubSend").click()
        expect(dlg.locator(".pub-asked")).to_have_text("Bo and p1 are asked, and find it under Reviews.")
        pr = self.host.prs[2]
        self.assertEqual(sorted(pr["asked"]), [2, 101])
        self.assertTrue(pr["body"].startswith("Is the <b>order</b> right?\n\nThe rest can wait.\n\nPages:"))
        p.keyboard.press("Escape")
        # Bo finds it.
        st, _, d = self.bo.get("/api/git/branches?fresh=1")
        self.assertEqual([b["title"] for b in d["branches"] if b["waiting"]], ["Write the guide"])

    def test_nothing_goes_wrong_by_a_key(self):
        """A name that was typed and not chosen, Enter in the title, and a window that was closed by mistake."""
        p, dlg = self.ask()
        p.keyboard.type("bo")
        dlg.locator("#askNote").fill("Look at the order")
        dlg.locator("#pubSend").click()
        expect(dlg.locator(".pub-error")).to_contain_text("“bo” is not chosen yet")
        expect(dlg.locator("#askFind")).to_be_focused()
        self.assertEqual(len(self.host.prs), 1)
        p.keyboard.press("Enter")
        expect(dlg.locator(".ask-chip")).to_have_text(["BBo"])
        dlg.get_by_role("button", name="Close", exact=True).click()
        expect(dlg).to_have_count(0)
        p.reload()
        p.locator(".site-pub").click()
        expect(dlg.locator("#pubTitle")).to_have_value("Write the guide")
        dlg.locator("#pubTitle").press("Enter")
        expect(dlg.locator("#pubDesc")).to_be_focused()
        expect(dlg.locator("h2")).to_have_text("Publish your changes")
        p.keyboard.type("It was old.")
        p.keyboard.press("Escape")
        p.locator(".site-pub").click()
        expect(dlg.locator("#pubDesc")).to_have_value("It was old.")
        dlg.locator("#pubAsk").click()
        expect(dlg.locator(".ask-chip")).to_have_text(["BBo"])
        expect(dlg.locator("#askNote")).to_have_value("Look at the order")
        dlg.locator("#pubSend").click()
        expect(dlg.locator(".pub-asked")).to_have_text("Bo is asked, and finds it under Reviews.")
        self.assertEqual(p.evaluate("sessionStorage.getItem('docs-editor:publish')"), None)

    def test_change_it_and_take_it_back(self):
        self.host.wont = {"p3"}
        p, dlg = self.ask()
        for who in ("bo", "p3"):
            dlg.locator("#askFind").fill(who)
            dlg.locator("#askFind").press("Enter")
        dlg.locator("#pubSend").click()
        expect(dlg.locator(".pub-why").last).to_have_text("GitHub didn’t ask p3 (Reviews may only be requested from collaborators): only Reviews here says so.")
        p.keyboard.press("Escape")
        self.page.keyboard.press("e")
        expect(p.locator("#gitLabel")).to_have_text("In review")
        expect(p.locator("#gitBtn")).to_have_attribute("title", "Your draft waits for a review by Bo, p3")
        p.locator("#gitBtn").click()
        expect(dlg.locator("h2")).to_have_text("In review")
        expect(dlg.locator(".ans")).to_have_text(["BBoNo answer yet", "Pp3No answer yet"])
        expect(dlg.locator(".ask-not")).to_contain_text("GitHub didn’t ask p3")
        # One thing to do next; what is needed less often stands smaller.
        expect(dlg.locator(".dlg-actions .btn")).to_have_text(["Close", "Publish now"])
        expect(dlg.locator(".pub-acts > *")).to_have_text(["Change who looks", "Copy link", "Take it back from review"])
        dlg.locator("#pubChange").click()
        expect(dlg.locator("h2")).to_have_text("Who should look at it")
        dlg.get_by_role("button", name="Don’t ask p3").click()
        dlg.locator("#askNote").fill("Look again")
        dlg.locator("#pubSend").click()
        expect(dlg).to_contain_text("The request is changed")
        self.assertEqual(self.host.prs[2]["asked"], [2])
        p.keyboard.press("Escape")
        p.locator("#gitBtn").click()
        expect(dlg.locator(".ask-note")).to_have_text("Look again")
        dlg.locator("#pubBack").click()
        expect(dlg).to_contain_text("and the request on GitHub is closed")
        dlg.get_by_role("button", name="Back", exact=True).click()
        expect(dlg.locator("h2")).to_have_text("In review")
        dlg.locator("#pubBack").click()
        dlg.locator("#pubWithdraw").click()
        expect(dlg.locator("h2")).to_have_text("Publish your changes")
        expect(dlg.locator(".pub-said")).to_have_text("It is your own draft again.")
        expect(dlg.locator("#pubTitle")).to_have_value("Write the guide")
        expect(p.locator("#gitLabel")).to_have_text("Publish · 1 page")
        self.assertEqual(self.host.prs[2]["state"], "closed")
        # The next one begins with that.
        dlg.locator("#pubAsk").click()
        expect(dlg.locator(".ask-chip")).to_have_text(["BBo"])
        expect(dlg.locator("#askNote")).to_have_value("Look again")

    def test_the_host_cannot_say_who(self):
        self.host.down = True
        _, dlg = self.ask()
        expect(dlg.locator(".ask-row")).to_have_count(1)  # Bo was here
        expect(dlg.locator(".ask-say")).to_contain_text("The host could not say who else can be asked.")
        self.host.down = False
        dlg.locator("#pubSend").click()
        expect(dlg).to_contain_text("Your changes are sent for review")
        expect(dlg.locator(".pub-asked")).to_have_count(0)

    def test_on_a_phone(self):
        self.page.set_viewport_size({"width": 360, "height": 640})
        self.page.reload()
        p, dlg = self.ask()
        dlg.locator(".ask-row").nth(2).click()
        expect(dlg.locator(".ask-chip")).to_have_count(1)
        self.assertLessEqual(dlg.evaluate("e => e.querySelector('.dlg-body').scrollWidth - e.querySelector('.dlg-body').clientWidth"), 0)
        dlg.locator("#pubSend").click()
        expect(dlg).to_contain_text("are sent for review")


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class AskHostedTest(test_browser.BrowserTest):
    """In a repository the server hosts itself."""
    register, window = test_gitcore.HostedGitTest.register, AskOnAHostTest.window

    def make_config(self):
        return make_config(self.tmp.name)

    def setUp(self):
        super().setUp()
        self.app = self.run_.app
        self.page.close()

    def tearDown(self):
        self.assertEqual(self.problems, [])
        self.app.gitsvc.stop()
        super().tearDown()

    def page_of(self, c, address="/"):
        self.ctx = self.browser.new_context()
        self.addCleanup(self.ctx.close)
        name, value = c.cookie.split("=", 1)
        self.ctx.add_cookies([{"name": name, "value": value, "url": self.base}])
        return self.window(address)

    def test_the_whole_way(self):
        ann, bo = self.register("ann"), self.register("bo")
        put(ann, "guide.md", GUIDE)
        p = self.page_of(ann, "/docs/guide")
        # Asking is beside Publish, and one step away.
        dlg = p.locator(".pub-dlg")
        p.get_by_role("button", name="Ask for a review").click()
        expect(dlg.locator("h2")).to_have_text("Ask for a review")
        expect(dlg.locator("#askFind")).to_be_focused()
        dlg.get_by_role("button", name="Back", exact=True).click()
        dlg.locator("#pubTitle").fill("Write the guide")
        expect(dlg.locator(".pub-hint")).to_contain_text("shows it to the others who write first")
        dlg.locator("#pubAsk").click()
        dlg.locator(".ask-row", has_text="Bo").click()
        dlg.locator("#askNote").fill("Is it\nright?")
        dlg.locator("#pubSend").click()
        expect(dlg.locator(".pub-asked")).to_contain_text("Bo is asked")
        sent = self.app.gitsvc.repo(ann.account).draft()
        expect(dlg).to_contain_text("You hear it here, and publish it then")
        p.keyboard.press("Escape")
        # Bo opens it.
        b = self.page_of(bo)
        b.locator(".br-btn:visible").click()
        row = b.locator(".br-row", has_text="Write the guide")
        expect(row).to_contain_text("Waiting for you")
        row.click()
        expect(b.locator(".br-bar:visible")).to_contain_text("Ann’s draft: Write the guide")
        expect(b.locator(".br-note")).to_have_text("Is it\nright?")
        b.goto(self.base + "/docs/guide")
        expect(b.locator(".site-doc h1")).to_have_text("Guide")
        # Ann publishes it.
        p.locator(".site-pub").click()
        expect(dlg.locator(".pub-sub").first).to_contain_text("Others look at your changes as “Write the guide”")
        expect(dlg.locator(".ans")).to_have_text(["BBoNo answer yet"])
        # Bo says that it is good: no more questions then.
        p.keyboard.press("Escape")
        b.goto(f"{self.base}/reviews/{sent}")
        b.locator("#rvFinish").click()
        b.get_by_label("Looks good").check()
        b.locator("#ansSend").click()
        expect(b.locator(".ans")).to_contain_text("Looks good")
        b.goto(self.base + "/docs/guide")
        p.reload()
        expect(p.locator(".site-pub")).to_have_text("Looks good")
        p.locator(".site-pub").click()
        expect(dlg.locator(".ans")).to_contain_text("BoLooks good")
        dlg.locator("#pubGo").click()
        expect(dlg).to_contain_text("Everyone can see it now")
        expect(dlg).to_contain_text("1 page is published.")
        # Who has the link hears what became of it.
        b.goto(f"{self.base}/reviews/{sent}")
        expect(b.locator(".site-doc h1")).to_have_text("Write the guide")
        expect(b.locator(".site-doc")).to_contain_text("Ann’s draft was published just now")


if __name__ == "__main__":
    unittest.main()
