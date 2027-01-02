"""Finishing a review in the browser, and what its author sees of it."""

import unittest

from app.tests import test_branches_ui, test_browser, test_guests_ui
from app.tests.test_gitcore import put

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = sync_playwright = None


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class AnswersUITest(test_browser.BrowserTest):
    """Bo asked for a review; Ann is at the browser, with a draft of her own."""
    B, G = test_branches_ui.BranchMenuTest, test_guests_ui.GuestsUITest
    PEOPLE = B.PEOPLE
    setUp, tearDown, make_config, running_args, window = B.setUp, B.tearDown, B.make_config, B.running_args, B.window
    login, repo, draft, push, look, heading = B.login, B.repo, B.draft, B.push, B.look, B.heading
    begin, markdown, write, theirs, window_of_bo = G.begin, G.markdown, G.write, G.theirs, G.window_of_bo

    def tell(self):
        """What the background loop does every few seconds."""
        self.app.mirror.users()
        self.app.gitsvc.branches.news()
        self.app.gitsvc.tick(wait=True)

    def test_from_the_page_about_it(self):
        p = self.page
        p.goto(self.base + "/reviews/" + self.sent)
        p.get_by_role("button", name="Finish review").click()
        dlg = p.locator("#answerDlg")
        expect(dlg.locator("h2")).to_have_text("Finish your review")
        expect(dlg).to_contain_text("What do you say to Bo about “Write the FAQ”?")
        # Nothing is chosen for her.
        dlg.get_by_role("button", name="Send to Bo").click()
        expect(dlg.get_by_role("alert")).to_have_text("Choose one of the two.")
        self.assertEqual(self.host.prs[1].get("reviews", []), [])
        dlg.get_by_label("Please change something").check()
        dlg.get_by_label("What should change?").fill("The second answer is wrong.")
        dlg.get_by_role("button", name="Send to Bo").click()
        expect(dlg).to_have_count(0)
        expect(p.locator("#toast")).to_contain_text("Bo sees that you ask for a change")
        row = p.locator(".ans")
        expect(row).to_contain_text("Ann (you)")
        expect(row).to_contain_text("Asks for changes")
        expect(row).to_contain_text("The second answer is wrong.")
        self.assertEqual([(x["state"], x["body"]) for x in self.host.prs[1]["reviews"]], [("CHANGES_REQUESTED", "The second answer is wrong.")])
        # She thinks again.
        p.get_by_role("button", name="Change your answer").click()
        expect(dlg.get_by_label("Please change something")).to_be_checked()
        expect(dlg.locator("textarea")).to_have_value("The second answer is wrong.")
        dlg.get_by_label("Looks good").check()
        dlg.locator("textarea").fill("")
        dlg.get_by_role("button", name="Send to Bo").click()
        expect(row).to_contain_text("Looks good")
        p.goto(self.base + "/reviews")
        expect(p.locator(".rv")).to_contain_text("You: looks good")

    def test_from_within_the_draft(self):
        p = self.begin()
        self.write("\n\nA better answer.")
        p.locator("#guestBar").get_by_role("button", name="Finish review").click()
        dlg = p.locator("#answerDlg")
        dlg.get_by_label("Looks good").check()
        dlg.get_by_role("button", name="Send to Bo").click()
        expect(p.locator("#toast")).to_contain_text("Bo sees that it looks good to you")
        # What she wrote went with it, and she is back in her own.
        self.assertIn("A better answer.", self.theirs())
        expect(p.locator("#guestBar .br-bar")).to_have_count(0)
        expect(p.locator("#gitLabel")).to_have_text("Publish · 1 page")
        self.assertEqual(self.host.prs[1]["reviews"][0]["state"], "APPROVED")

    def test_what_the_author_sees(self):
        w = self.window_of_bo()
        expect(w.locator(".site-pub")).to_have_text("In review")
        w.keyboard.press("e")
        w.wait_for_selector("html[data-ready]", state="attached")
        btn, dlg = w.locator("#gitBtn"), w.locator(".pub-dlg")
        expect(btn).to_have_text("In review")
        # Nobody said anything yet: publishing asks first.
        btn.click()
        expect(dlg).to_contain_text("Nobody was asked by name")
        dlg.locator("#pubGo").click()
        expect(dlg.locator("h2")).to_have_text("Publish before the review is done?")
        w.keyboard.press("Escape")
        self.ann.post("/api/git/answer", {"branch": self.sent, "good": False, "note": "The second answer is wrong."})
        self.tell()
        expect(w.locator("#toast")).to_contain_text("Ann asks you to change something: “The second answer is wrong.”")
        expect(btn).to_have_text("Changes asked")
        w.locator("#toast button").click()
        expect(dlg.locator(".pub-sub").first).to_contain_text("Ann asks you to change something.")
        expect(dlg.locator(".ans")).to_contain_text("Asks for changes")
        expect(dlg.locator(".ans")).to_contain_text("The second answer is wrong.")
        dlg.locator("#pubGo").click()
        expect(dlg.locator("h2")).to_have_text("Publish without the changes?")
        w.keyboard.press("Escape")
        put(self.bo, "guide/faq.md", b"# FAQ\n\nThe right answer.\n")
        btn.click()
        expect(dlg.locator(".ans")).to_contain_text("You changed things since.")
        dlg.get_by_role("button", name="Ask Ann to look again").click()
        expect(dlg.locator(".ans")).to_contain_text("Asked again since")
        expect(dlg).to_contain_text("Ann is asked to look again.")
        self.assertEqual(self.host.prs[1]["asked"], [1])
        w.keyboard.press("Escape")
        expect(btn).to_have_text("In review")
        self.ann.post("/api/git/answer", {"branch": self.sent, "good": True})
        self.tell()
        expect(w.locator("#toast")).to_contain_text("Ann says it looks good")
        expect(btn).to_have_text("Looks good")
        btn.click()
        expect(dlg.locator(".pub-sub").first).to_have_text("Ann says it looks good. Publish it when you are ready.")
        dlg.locator("#pubGo").click()
        expect(dlg.locator("h2").first).to_have_text("Published")
        self.assertIn("The right answer.", test_guests_ui.show(self.bare, "main", "guide/faq.md"))

    def test_said_once(self):
        self.ann.post("/api/git/answer", {"branch": self.sent, "good": True, "note": "Nice"})
        self.tell()
        w = self.window_of_bo()
        expect(w.locator(".site-pub")).to_have_text("Looks good")
        expect(w.locator("#toast")).to_contain_text("Ann says it looks good: “Nice”")
        w.reload()
        expect(w.locator(".site-pub")).to_have_text("Looks good")
        w.keyboard.press("e")
        w.wait_for_selector("html[data-ready]", state="attached")
        expect(w.locator("#gitBtn")).to_have_text("Looks good")
        expect(w.locator("#toast")).not_to_contain_text("Ann")


if __name__ == "__main__":
    unittest.main()
