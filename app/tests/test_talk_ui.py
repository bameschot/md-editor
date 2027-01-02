"""Commenting on a draft in review while reading it, without opening the editor."""

import os
import re
import unittest

from app.tests import test_branches_ui, test_browser, test_guests_ui
from app.tests.test_gitcore import put

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = sync_playwright = None

FAQ = b"---\ntags: [help]\n---\n\n## Before you start\n\nYou need the key. Ask for the key at the desk.\n\n![Map](https://example.com/map.png)\n\n## The door\n\nTurn the key twice.\n"


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class TalkUITest(test_browser.BrowserTest):
    """Bo asked for a review; Ann reads it, with a draft of her own."""
    B, G = test_branches_ui.BranchMenuTest, test_guests_ui.GuestsUITest
    PEOPLE = B.PEOPLE
    setUp, tearDown, make_config, running_args, window = B.setUp, B.tearDown, B.make_config, B.running_args, B.window
    login, repo, draft, push, look, heading = B.login, B.repo, B.draft, B.push, B.look, B.heading
    begin, markdown, theirs, window_of_bo = G.begin, G.markdown, G.theirs, G.window_of_bo

    def faq(self, data=None):
        path = os.path.join(self.r.work, "guide", "faq.md")
        if data is not None:
            with open(path, "wb") as f:
                f.write(data)
        with open(path, "rb") as f:
            return f.read().decode()

    def read(self, data=FAQ):
        self.begin(edit=False)
        if data:
            put(self.ann, "guide/faq.md", data)
            self.page.reload()
        expect(self.page.locator(".site-talkbtn")).to_be_visible()
        return self.page

    def select(self, words, nth=0):
        self.page.evaluate("""([words, nth]) => {
            const w = document.createTreeWalker(document.querySelector('.site-doc'), 4);
            while (w.nextNode()) { let i = -1; while ((i = w.currentNode.data.indexOf(words, i + 1)) >= 0) if (!nth--) { const r = document.createRange(); r.setStart(w.currentNode, i); r.setEnd(w.currentNode, i + words.length); const s = getSelection(); s.removeAllRanges(); s.addRange(r); return; } }
            throw new Error('not there: ' + words); }""", [words, nth])

    def saved(self, text):
        for _ in range(100):
            if text in self.faq():
                return self.faq()
            self.page.wait_for_timeout(50)
        self.fail(f"{text!r} is not in {self.faq()!r}")

    def marked(self, key="s-open"):
        return self.page.evaluate("k => [...(CSS.highlights.get(k) || [])].map(String)", key)

    def test_select_and_say(self):
        p = self.read()
        at = p.locator(".site-talk-at")
        expect(at).to_be_hidden()
        self.select("the key", 2)
        at.click()
        pane = p.locator(".site-talk")
        expect(pane.locator(".cm-on")).to_have_text("the key")
        expect(p.locator(".site-toc")).to_be_hidden()
        box = pane.get_by_label("Comment", exact=True).last
        expect(box).to_be_focused()
        p.keyboard.type("Which way? /e n")  # (none of these is a key of the site)
        p.keyboard.press("ControlOrMeta+Enter")
        text = self.saved("Ann, ")
        self.assertRegex(text, r'on "the key", in The door\nAnn, [^\n]+ UTC: Which way\? /e n')
        self.assertTrue(text.startswith(FAQ.decode().rstrip()), text)
        expect(p.locator(".site-talkbtn b")).to_have_text("1")
        self.assertEqual(self.marked("s-now"), ["the key"])
        expect(p.locator(".mode-edit")).to_have_count(0)
        # It goes to Bo like whatever else is written there.
        self.r.commit()
        self.assertTrue(self.r.send_now())
        self.assertIn("Which way?", self.theirs())
        # Closed, the page has the room again; a click on the words opens it.
        pane.get_by_role("button", name="Close comments").click()
        expect(pane).to_be_hidden()
        self.assertEqual(self.marked(), ["the key"])
        rect = p.evaluate("(() => { const r = [...CSS.highlights.get('s-open')][0].getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()")
        p.mouse.click(*rect)
        expect(pane.locator(".cm.is-at")).to_contain_text("Which way?")

    def test_answer_resolve_delete(self):
        p = self.read(FAQ + b'\n<!-- comments\n[k3fa] on "twice"\nBo, 2027-01-04 10:12 UTC: Is twice right?\n-->\n')
        # What was said there is beside it at once.
        card = p.locator(".site-talk .cm")
        expect(card).to_contain_text("Is twice right?")
        card.get_by_label("Reply").click()
        p.keyboard.type("It is")
        card.get_by_role("button", name="Reply").click()
        self.saved("UTC: It is")
        card.get_by_role("button", name="Change or delete what you wrote").click()
        menu = p.locator(".menu")
        expect(menu.get_by_role("menuitem", name="Change")).to_be_focused()
        p.keyboard.press("Escape")
        expect(menu).to_have_count(0)
        card.get_by_role("button", name="Resolve").click()
        self.saved("Resolved by Ann")
        expect(p.locator(".site-talkbtn b")).to_be_hidden()
        p.locator("#toast button").click()
        expect(p.locator(".site-talkbtn b")).to_have_text("1")
        card.get_by_role("button", name="More").click()
        menu.get_by_role("menuitem", name=re.compile("Delete this comment")).click()
        expect(card).to_have_count(0)
        for _ in range(100):
            if "comments" not in self.faq():
                break
            p.wait_for_timeout(50)
        self.assertEqual(self.faq().rstrip(), FAQ.decode().rstrip())

    def test_changed_meanwhile(self):
        """Another window wrote in the page since it was shown: nothing of it goes."""
        p = self.read()
        self.select("twice")
        p.locator(".site-talk-at").click()
        p.keyboard.type("One")
        put(self.ann, "guide/faq.md", FAQ.replace(b"the desk", b"the front desk"))
        p.keyboard.press("ControlOrMeta+Enter")
        text = self.saved("UTC: One")
        self.assertIn("the front desk", text)
        expect(p.locator(".site-doc")).to_contain_text("the front desk")
        # And one right after the other, the first still on its way.
        p.route("**/api/fs/file?*", lambda r: (p.wait_for_timeout(300), r.continue_()))
        put(self.ann, "guide/faq.md", self.faq().replace("Turn", "Carefully turn").encode())
        box = p.locator(".site-talk .cm").get_by_label("Reply")
        for words in ("Two", "Three"):
            box.click()
            p.keyboard.type(words)
            p.keyboard.press("ControlOrMeta+Enter")
        text = self.saved("UTC: Three")
        for x in ("UTC: One", "UTC: Two", "Carefully turn", "the front desk"):
            self.assertEqual(text.count(x), 1, text)

    def test_not_saved(self):
        p = self.read()
        p.route("**/api/fs/file?*", lambda r: r.abort())
        self.select("twice")
        p.keyboard.press("ControlOrMeta+Alt+m")
        p.keyboard.type("Lost?")
        # A review isn't finished while something in it was not sent.
        p.locator(".br-bar:visible").get_by_role("button", name="Finish review").click()
        expect(p.locator("#toast")).to_contain_text("You wrote a comment that is not sent yet")
        p.locator(".site-talk textarea").last.press("ControlOrMeta+Enter")
        # It waits in the browser, and goes by itself.
        expect(p.locator("#toast")).to_contain_text("Your comment can’t be saved just now. It is kept in this browser until it can.")
        p.unroute("**/api/fs/file?*")
        p.evaluate("dispatchEvent(new Event('focus'))")
        self.saved("UTC: Lost?")
        # What the server refuses is said, and can be tried again.
        p.route("**/api/fs/file?*", lambda r: r.fulfill(status=413, body='{"error": "the page is too large"}', content_type="application/json"))
        self.select("twice")
        p.keyboard.press("ControlOrMeta+Alt+m")
        p.keyboard.type("Refused?")
        p.keyboard.press("ControlOrMeta+Enter")
        toast = p.locator("#toast")
        expect(toast).to_contain_text("is not saved: the page is too large")
        p.unroute("**/api/fs/file?*")
        toast.get_by_role("button", name="Try again").click()
        self.saved("UTC: Refused?")
        p.locator(".br-bar:visible").get_by_role("button", name="Finish review").click()
        expect(p.locator("#answerDlg")).to_be_visible()
        self.problems[:] = [x for x in self.problems if "ERR_FAILED" not in x and "status of 413" not in x]  # (the one that was made to fail)

    def test_where_there_is_none(self):
        p = self.page
        p.goto(self.base + "/docs/")
        expect(p.locator(".site-doc h1")).to_be_visible()
        expect(p.locator(".site-talkbtn")).to_be_hidden()
        self.select(p.locator(".site-doc h1").inner_text())
        p.wait_for_timeout(400)
        expect(p.locator(".site-talk-at")).to_have_count(0)

    def test_then_in_the_editor(self):
        p = self.begin()
        with p.expect_response("**/api/site/page?*"):  # the page from before stands there until then
            p.locator("#doneBtn").click()
        p.wait_for_timeout(200)
        self.heading("FAQ")
        expect(p.locator(".site-talkbtn")).to_be_visible()
        self.select(p.locator(".site-doc p").first.inner_text())
        p.locator(".site-talk-at").click()
        p.keyboard.type("From the page")
        p.keyboard.press("ControlOrMeta+Enter")
        self.saved("From the page")
        p.locator(".site-edit").click()
        expect(p.locator("#editor")).to_have_value(re.compile("From the page"))
        p.locator("#editor").click()
        p.keyboard.press("ControlOrMeta+Home")
        p.keyboard.type("Before. ")
        text = self.saved("Before. ")
        self.assertEqual(text.count("From the page"), 1)

    def test_on_a_phone(self):
        self.page.set_viewport_size({"width": 390, "height": 780})
        p = self.read()
        btn = p.locator(".site-talkbtn")
        self.select("twice")
        p.locator(".site-talk-at").click()
        pane = p.locator(".site-talk")
        box = pane.bounding_box()
        self.assertLessEqual(box["x"] + box["width"], 390)
        p.keyboard.type("Small")
        pane.get_by_role("button", name="Comment", exact=True).last.click()
        self.saved("UTC: Small")
        pane.locator(".cm-on").click()  # the page is under it
        expect(pane).to_be_hidden()
        expect(btn).to_have_attribute("aria-label", "Comments, 1 open")
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 390)


if __name__ == "__main__":
    unittest.main()
