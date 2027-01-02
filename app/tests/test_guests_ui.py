"""Helping with somebody's draft in the browser: writing there, what the author sees, and when it is over."""

import os
import re
import unittest
from unittest import mock

from app.server.gitcore import UserRepo
from app.tests import test_branches_ui, test_browser
from app.tests.test_gitcore import git, put
from app.tests.test_publish import branches, show

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = sync_playwright = None


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class GuestsUITest(test_browser.BrowserTest):
    """Bo asked for a review; Ann is at the browser, with a draft of her own."""
    B = test_branches_ui.BranchMenuTest
    PEOPLE = B.PEOPLE
    setUp, tearDown, make_config, running_args, window = B.setUp, B.tearDown, B.make_config, B.running_args, B.window
    login, repo, draft, push, look, heading = B.login, B.repo, B.draft, B.push, B.look, B.heading

    def begin(self, edit=True):
        p = self.page
        p.goto(self.base + "/reviews/" + self.sent)
        p.get_by_role("button", name="Open this draft").click()
        self.heading("FAQ")
        if edit:
            p.keyboard.press("e")
            p.wait_for_selector("html[data-ready]", state="attached")
            expect(p.locator("#gitLabel")).to_have_text("Nothing written yet")
            self.markdown()
            expect(p.locator("#editor")).to_have_value(re.compile("^# FAQ"))
        return p

    def markdown(self):
        """Who never chose a view gets the page as it looks; these tests type Markdown."""
        expect(self.page.locator("#visual")).to_be_visible()
        self.page.locator('.seg [data-view="edit"]').click()

    def write(self, text):
        p = self.page
        p.locator("#editor").click()
        p.keyboard.press("ControlOrMeta+End")
        p.keyboard.type(text)

    def theirs(self):
        return show(self.bare, self.sent, "guide/faq.md")

    def has(self, text):
        """In Ann's own work, now or in a while."""
        said = ""
        for _ in range(300):
            try:
                with open(os.path.join(self.r.work, "guide", "faq.md"), encoding="utf-8") as f:
                    said = f.read()
            except OSError:
                pass
            if text in said and not self.r.opened()["away"]:
                return
            self.page.wait_for_timeout(50)
        self.fail(f"{text!r} is not in {said!r}")

    def over(self):
        self.assertTrue(self.host.merge(1))
        git("--git-dir", self.bare, "update-ref", "-d", f"refs/heads/{self.sent}")
        self.look()
        self.B.fetch(self, self.r)

    def test_a_fix(self):
        p = self.begin(edit=False)
        expect(p.locator(".br-bar:visible")).to_contain_text("Select words to comment on them. What you write here goes to Bo.")
        expect(p.locator(".site-pub")).to_be_hidden()
        p.locator(".site-edit").click()
        btn = p.locator("#gitBtn")
        expect(btn).to_have_text("Nothing written yet")
        self.markdown()
        # Whose draft it is stands above the text, with the way back.
        bar = p.locator("#guestBar .br-bar")
        expect(bar).to_contain_text("Bo’s draft: Write the FAQ")
        expect(bar).to_contain_text("What you write here, comments too, goes to Bo.")
        expect(p.locator("#branchBtn")).to_have_text("Bo’s draft")
        btn.click()
        expect(p.locator("#guestDlg")).to_contain_text("You have not written anything here yet.")
        p.keyboard.press("Escape")
        self.write("\n\nA better answer.")
        expect(btn).to_have_text("Goes to Bo")
        btn.click()
        dlg = p.locator("#guestDlg")
        expect(dlg.locator("h2")).to_have_text("You are in Bo’s draft")
        expect(dlg).to_contain_text("sent to Bo within two minutes")
        dlg.get_by_role("button", name="Send it now").click()
        expect(dlg).to_contain_text("Everything you wrote here was sent to Bo.")
        expect(dlg.get_by_role("button", name="Send it now")).to_be_hidden()
        self.assertIn("A better answer.", self.theirs())
        expect(btn).to_have_text("All sent")
        self.assertEqual(git("--git-dir", self.bare, "log", "-1", "--format=%an", self.sent), "Ann")
        # Nothing there can be published or discarded from here.
        p.keyboard.press("Escape")
        p.locator("#moreBtn, #menuBtn").first.click() if p.locator("#moreBtn, #menuBtn").count() else None
        expect(p.get_by_text("Discard changes")).to_have_count(0)
        p.keyboard.press("Escape")
        # Back: her own draft is as it was.
        btn.click()
        dlg.locator("#guestBack").click()
        expect(dlg).to_have_count(0)
        expect(bar).to_have_count(0)
        expect(p.locator("#gitLabel")).to_have_text("Publish · 1 page")
        self.assertEqual(self.r._guests(), [])

    def test_the_bar_above_the_text(self):
        p = self.begin()
        bar = p.locator("#guestBar .br-bar")
        bar.get_by_role("link", name="About this review").click()
        self.heading("Write the FAQ")
        expect(bar).to_be_hidden()
        p.get_by_role("button", name="Read it").click()
        self.heading("FAQ")
        p.locator(".site-edit").click()
        expect(p.locator("#editor")).to_be_visible()  # the view that was chosen stays
        bar.get_by_role("button", name="Back to your draft").click()
        expect(bar).to_have_count(0)
        expect(p.locator("#gitLabel")).to_have_text("Publish · 1 page")

    def test_it_could_not_be_sent(self):
        p = self.begin()
        self.write("\n\nMore.")
        p.locator("#gitBtn").click()
        dlg = p.locator("#guestDlg")
        with mock.patch.object(UserRepo, "_push_branch", return_value="could not connect"):
            dlg.get_by_role("button", name="Send it now").click()
            expect(dlg).to_contain_text("It could not be sent: could not connect. It is kept here, and tried again.")
        dlg.get_by_role("button", name="Send it now").click()
        expect(dlg).to_contain_text("Everything you wrote here was sent to Bo.")
        self.assertIn("More.", self.theirs())

    def test_published_while_you_write(self):
        p = self.begin()
        self.write("\n\nToo late.")
        expect(p.locator("#gitBtn")).to_have_text("Goes to Bo")
        self.over()
        expect(p.locator("#toast, .toast").first).to_contain_text("Bo’s draft “Write the FAQ” was published, and your own pages are open again.")
        expect(p.locator("#gitLabel")).to_have_text("Publish · 2 pages")
        self.has("Too late.")
        self.assertNotIn(self.sent, branches(self.bare))
        # The editor goes on with the same page, which is hers now.
        expect(p.locator("#editor")).to_have_value(re.compile("Too late."))
        self.write(" And this.")
        expect(p.locator("#netBadge")).to_be_hidden()
        self.has("And this.")
        # Reading says it too, once.
        p.goto(self.base + "/docs/")
        bar = p.locator(".br-bar:visible")
        expect(bar).to_contain_text("It is in your own draft now: guide/faq.md.")
        bar.get_by_role("button", name="Close").click()
        p.reload()
        self.heading("Guide") if p.locator(".site-doc h1", has_text="Guide").count() else expect(p.locator(".site-doc h1")).to_be_visible()
        expect(bar).to_have_count(0)

    def test_published_while_offline(self):
        """Typed without a connection, for a draft that is over by the time there is one: it goes into her own."""
        p = self.begin()
        self.ctx.set_offline(True)
        self.write("\n\nFrom the train.")
        expect(p.locator("#netBadge")).to_contain_text("1 change waiting")
        self.over()
        self.ctx.set_offline(False)
        self.has("From the train.")
        expect(p.locator("#netBadge")).to_be_hidden(timeout=15000)
        self.assertEqual(self.r.opened()["away"], False)
        self.problems[:] = [m for m in self.problems if "ERR_INTERNET_DISCONNECTED" not in m]

    def test_what_others_add_meanwhile(self):
        p = self.begin()
        self.push(self.sent, {"guide/faq.md": b"# FAQ\n\nFrom Dee.\n"}, start=self.sent)
        self.app.mirror.last_try = 0
        self.r.fetch()
        expect(p.locator("#toast, .toast").first).to_contain_text("Dee changed FAQ in Bo’s draft")
        expect(p.locator("#editor")).to_have_value(re.compile("From Dee."))
        expect(p.locator("#gitBtn")).to_have_text("Nothing written yet")
        # The same lines: Ann chooses, and hers goes after it.
        self.write(" Mine.")
        expect(p.locator("#gitBtn")).to_have_text("Goes to Bo")
        self.push(self.sent, {"guide/faq.md": b"# FAQ\n\nFrom Dee, again.\n"}, start=self.sent)
        p.wait_for_timeout(800)
        self.r.commit()
        self.app.mirror.last_try = 0
        self.r.fetch()
        expect(p.locator("#gitBarMsg")).to_contain_text("Dee changed Bo’s draft in the same places as you did.")
        p.locator("#gitBarActions button").click()
        expect(p.locator("#mergeTitle")).to_have_text("What Dee changed in Bo’s draft")

    def test_your_own_page_while_you_are_there(self):
        """A page that isn't in Bo's draft is not lost: the message says where it is, and leads there."""
        put(self.ann, "mine.md", b"# Mine\n")
        self.r.commit()
        p = self.begin(edit=False)
        p.goto(self.base + "/docs/mine")
        self.heading("No page at this address")
        expect(p.locator(".site-doc")).to_contain_text("You are reading Bo’s draft, and this page is not in it. It may be in your own draft.")
        p.get_by_role("button", name="Back to your draft, and look there").click()
        self.heading("Mine")
        expect(p.locator(".br-bar:visible")).to_have_count(0)

    def test_only_a_comment(self):
        """Who asks something is no author of the page, and the author hears that it was a comment."""
        b = self.repo(self.bo)
        w = self.window_of_bo()
        expect(w.locator(".site-doc h1")).to_have_text("FAQ")
        w.keyboard.press("e")
        w.wait_for_selector("html[data-ready]", state="attached")
        self.begin(edit=False)
        with open(os.path.join(self.r.work, "guide", "faq.md"), "rb") as f:
            page = f.read()
        said = page + b"\n<!-- comments\n[k3fa] on the page\nAnn, 2027-01-04 10:12 UTC: Is this right?\n-->\n"
        put(self.ann, "guide/faq.md", said)
        self.r.commit()
        self.assertTrue(self.r.send_now())
        self.app.mirror.last_try = 0
        b.fetch()
        expect(w.locator("#toast, .toast").first).to_contain_text("Ann commented on FAQ in your draft")
        self.assertEqual(b.publish_preview()["helped"], [])
        w.locator("#gitBtn").click()
        dlg = w.locator(".pub-dlg")
        expect(dlg).to_contain_text("1 open comment on this page. Read and answer it")
        dlg.locator("#pubGo").click()
        expect(dlg.locator("h2")).to_have_text("Publish before the review is done?")
        expect(dlg).to_contain_text("1 comment is still open.")
        expect(dlg.get_by_role("button", name="Back", exact=True)).to_be_focused()
        dlg.get_by_role("button", name="Back", exact=True).click()
        expect(dlg.locator("h2")).to_have_text("In review")

    def window_of_bo(self):
        was, self.ctx = self.ctx, self.browser.new_context()
        self.addCleanup(self.ctx.close)
        name, value = self.bo.cookie.split("=", 1)
        self.ctx.add_cookies([{"name": name, "value": value, "url": self.base}])
        p = self.window("/docs/guide/faq")
        self.ctx = was
        return p

    def test_on_a_phone(self):
        p = self.page
        p.set_viewport_size({"width": 390, "height": 800})
        self.begin()
        box = p.locator("#guestBar .br-bar").bounding_box()
        self.assertLess(box["height"], 75, "two lines and the way back beside them")
        p.locator("#editor").click()
        p.keyboard.type("Hello. ")
        btn = p.locator("#gitBtn")
        expect(btn).to_have_class(re.compile("is-goes"))
        expect(btn).to_have_attribute("aria-label", re.compile("Goes to Bo"))
        for b in ("#gitBtn", "#branchBtn"):  # a sign that can be seen whole
            box, ic = p.locator(b).bounding_box(), p.locator(b + " .ic").bounding_box()
            self.assertGreaterEqual(ic["width"], 15, b)
            self.assertTrue(box["x"] <= ic["x"] and ic["x"] + ic["width"] <= box["x"] + box["width"], (b, box, ic))
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 390)
        btn.click()
        dlg = p.locator("#guestDlg")
        dlg.get_by_role("button", name="Send it now").click()
        expect(dlg).to_contain_text("Everything you wrote here was sent to Bo.")
        self.assertLess(dlg.locator("#guestBack").bounding_box()["height"], 48)

    def test_the_author_publishes(self):
        """Who helped is named."""
        p = self.begin()
        self.write("\n\nAnn helped.")
        p.locator("#gitBtn").click()
        p.locator("#guestDlg").get_by_role("button", name="Send it now").click()
        expect(p.locator("#guestDlg")).to_contain_text("Everything you wrote here was sent to Bo.")
        b = self.repo(self.bo)
        self.app.mirror.last_try = 0
        b.fetch()
        self.assertEqual(b.publish_preview()["helped"], ["Ann"])
        self.assertTrue(b.publish("", "")["published"])
        self.app.mirror.last_try = 0
        self.r.fetch()
        p.goto(self.base + "/changes")
        expect(p.locator(".site-n").first).to_contain_text(" with Ann, just now")
        p.goto(self.base + "/docs/guide/faq?history")
        expect(p.locator(".site-v-meta").first).to_contain_text(" with Ann, just now")


if __name__ == "__main__":
    unittest.main()
