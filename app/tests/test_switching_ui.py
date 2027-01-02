"""Going from your own draft to somebody else's and back in the browser: nothing that was written gets lost, or ends up in the other one."""

import json
import os
import re
import unittest

from app.tests import test_branches_ui, test_browser, test_guests_ui, test_talk_ui
from app.tests.test_gitcore import git, put

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = sync_playwright = None


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class SwitchingUITest(test_browser.BrowserTest):
    """Bo asked for a review of guide/faq.md; Ann has guide.md in a draft of her own."""
    B, G, T = test_branches_ui.BranchMenuTest, test_guests_ui.GuestsUITest, test_talk_ui.TalkUITest
    PEOPLE = B.PEOPLE
    setUp, make_config, running_args, window = B.setUp, B.make_config, B.running_args, B.window
    login, repo, draft, push, look, heading, menu, go, file = B.login, B.repo, B.draft, B.push, B.look, B.heading, B.menu, B.go, B.file
    begin, markdown, write, theirs = G.begin, G.markdown, G.write, G.theirs
    faq, select = T.faq, T.select

    def tearDown(self):
        self.problems[:] = [m for m in self.problems if not re.search(r"ERR_FAILED|ERR_INTERNET_DISCONNECTED", m)]  # (the ones that were made to fail)
        self.B.tearDown(self)

    def edit(self, page=None, address="/docs/guide", name="Guide"):
        page = page or self.page
        page.goto(self.base + address + "?edit")
        page.wait_for_selector("html[data-ready]", state="attached")
        expect(page.locator("#docName")).to_have_text(name)
        page.locator('.seg [data-view="edit"]').click()
        page.locator("#editor").click()
        page.keyboard.press("ControlOrMeta+End")
        return page

    def back(self, page=None):
        (page or self.page).locator(".br-bar:visible").get_by_role("button", name=re.compile("^Back to your draft")).click()
        for _ in range(200):
            if not self.r.opened()["away"]:
                return
            self.page.wait_for_timeout(50)
        self.fail("still in the other draft")

    def until(self, what, ok, page=None):
        for _ in range(200):
            got = what()
            if ok(got):
                return got
            (page or self.page).wait_for_timeout(50)
        self.fail(f"still {got!r}")

    def own(self):
        """What is in Ann's own draft."""
        self.r.commit()
        return sorted(git("ls-tree", "-r", "--name-only", self.r.draft(), cwd=self.r.work).split())

    def slow(self, page, ms=700):
        page.route("**/api/git/open", lambda r: (page.wait_for_timeout(ms), r.continue_()))

    def meta(self):
        items = self.ann.get("/api/state")[2]["items"]
        return json.loads(items.get("md-editor:ws:repo", "{}")).get("items", {})

    # ---- typing while another draft is being opened ----
    def test_typing_on_the_way_back(self):
        """What is typed while her own draft is being opened goes nowhere, and above all not into the wrong draft."""
        p = self.begin()
        self.write("\n\nFor Bo.")
        self.slow(p)
        before = self.own()
        p.locator("#guestBar .br-bar").get_by_role("button", name=re.compile("^Back to")).click(no_wait_after=True)
        p.locator("#editor").focus()
        for i in range(30):
            p.keyboard.type(f" w{i}")
            p.wait_for_timeout(40)
        self.until(self.r.opened, lambda o: not o["away"])
        p.wait_for_timeout(1500)
        expect(p.locator("body")).not_to_have_class(re.compile("is-held"))
        self.assertEqual((self.own(), self.file()), (before, test_branches_ui.GUIDE.decode()))
        self.assertTrue(self.until(self.theirs, lambda t: "For Bo." in t).rstrip().endswith("For Bo."))

    def test_typing_in_another_window(self):
        """Another window is being typed in while this one opens Bo's draft: every word that is taken is in her own."""
        p, w = self.page, self.edit(self.window("/docs/guide"))
        self.slow(p)
        self.menu(p)
        p.locator(".br-row", has_text="Write the FAQ").click(no_wait_after=True)
        for i in range(40):
            w.keyboard.type(f" w{i}")
            w.wait_for_timeout(40)
        self.until(self.r.opened, lambda o: o["away"])
        w.wait_for_timeout(1500)
        self.assertFalse(os.path.exists(os.path.join(self.r.work, "guide.md")))
        typed = [int(x) for x in re.findall(r"\bw(\d+)", w.locator("#editor").input_value())]
        p.unroute("**/api/git/open")
        self.back(p)
        words = lambda t: re.findall(r"\bw(\d+)", t)
        got = words(self.until(self.file, lambda t: len(words(t)) >= max(len(typed), 5)))
        self.assertEqual(got[:-1], [str(i) for i in range(len(got) - 1)])  # none is missing in between
        self.assertTrue(str(len(got) - 1).startswith(got[-1]))  # (the other draft may have come in the middle of a word)

    def test_a_page_begun_in_another_window(self):
        """It wasn't saved yet, and has no name: it is hers, and waits for her own draft."""
        w = self.edit(self.window("/docs/guide"))
        w.locator("#newBtn").click()
        w.keyboard.type("# My own page\n\nOnly mine.")
        self.ann.post("/api/git/open", {"branch": self.sent})
        w.keyboard.type(" And more.")
        expect(w.locator("#netBadge")).to_have_text("1 change kept for your own draft", timeout=15000)
        self.assertEqual(git("status", "--short", "-uall", cwd=self.r.work), "")
        self.ann.post("/api/git/open", {"branch": ""})
        expect(w.locator("#netBadge")).to_be_hidden(timeout=15000)
        self.until(self.own, lambda all: "my-own-page.md" in all)
        w.wait_for_timeout(2000)
        self.assertEqual(self.own(), [".docs-editor/users.json", "README.md", "guide.md", "my-own-page.md"])
        with open(os.path.join(self.r.work, "my-own-page.md"), encoding="utf-8") as f:
            self.assertIn("Only mine.", f.read())
        # (Gone back so soon that a page of Bo's was still being read.)
        self.problems[:] = [m for m in self.problems if "status of 404" not in m]

    # ---- what is kept in the browser ----
    def test_kept_for_a_draft_that_was_taken_back(self):
        """Bo closed it while Ann was on the train: her words come to her own draft, and she hears where they are."""
        p = self.begin()
        self.ctx.set_offline(True)
        self.write("\n\nFrom the train.")
        expect(p.locator("#netBadge")).to_contain_text("1 change waiting")
        self.host.prs[1]["state"] = "closed"
        self.look()
        self.B.fetch(self, self.r)
        self.assertFalse(self.r.opened()["away"])
        self.ctx.set_offline(False)
        expect(p.locator("#toast")).to_contain_text("What you wrote in Bo’s draft last, and wasn’t saved there, goes into your own draft: guide/faq.md.", timeout=15000)
        expect(p.locator("#netBadge")).to_be_hidden(timeout=15000)
        self.assertIn("From the train.", self.faq())

    def test_the_window_was_closed(self):
        """What it kept is sent by another window, without a reload."""
        p, w = self.edit(), self.edit(self.window("/docs/guide"))
        w.route("**/api/fs/file?*", lambda r: (w.wait_for_timeout(1200), r.continue_()) if r.request.method == "PUT" else r.continue_())
        w.keyboard.type(" Typed in two.")
        w.wait_for_timeout(100)
        self.ann.post("/api/git/open", {"branch": self.sent})
        expect(w.locator("#netBadge")).to_have_text("1 change kept for your own draft", timeout=15000)
        w.close()
        self.ann.post("/api/git/open", {"branch": ""})
        self.until(self.file, lambda t: "Typed in two." in t)
        expect(p.locator("#netBadge")).to_be_hidden(timeout=15000)

    # ---- comments ----
    def test_a_comment_that_waits(self):
        """Its save fails, and she goes back to her own draft: it is there when Bo's is open again."""
        p = self.begin(edit=False)
        p.route("**/api/fs/file?*", lambda r: r.abort() if r.request.method == "PUT" else r.continue_())
        self.select("often")
        p.locator(".site-talk-at").click()
        p.keyboard.type("Not lost")
        p.keyboard.press("ControlOrMeta+Enter")
        expect(p.locator("#toast")).to_contain_text("It is kept in this browser until it can")
        # It waits, so the review isn't finished without it.
        p.locator(".br-bar:visible").get_by_role("button", name="Finish review").click()
        expect(p.locator("#toast")).to_contain_text("Something you wrote is not saved yet")
        self.back()
        p.unroute("**/api/fs/file?*")
        self.go("Write the FAQ")
        self.until(self.faq, lambda t: "UTC: Not lost" in t)
        self.assertNotIn("Not lost", self.file() if os.path.exists(os.path.join(self.r.work, "guide.md")) else "")
        p.goto(self.base + "/docs/guide/faq")
        p.locator(".br-bar:visible").get_by_role("button", name="Finish review").click()
        expect(p.locator("#answerDlg")).to_be_visible()

    def test_half_a_comment(self):
        """Not sent, so it would be left behind: she stays, and sees it."""
        p = self.begin(edit=False)
        self.select("often")
        p.locator(".site-talk-at").click()
        p.keyboard.type("Half")
        p.locator(".br-bar:visible").get_by_role("button", name=re.compile("^Back to")).click()
        expect(p.locator(".br-bar:visible")).to_contain_text("You wrote a comment that is not sent yet. Send it or throw it away first.")
        self.assertTrue(self.r.opened()["away"])
        expect(p.locator(".site-talk textarea").last).to_have_value("Half")
        # The same from the editor.
        p.locator(".site-talk").get_by_role("button", name="Cancel").click()
        p.keyboard.press("e")
        p.wait_for_selector("html[data-ready]", state="attached")
        self.markdown()
        p.locator("#editor").click()
        p.keyboard.press("ControlOrMeta+End")
        p.keyboard.press("ControlOrMeta+Shift+ArrowLeft")
        p.keyboard.press("ControlOrMeta+Alt+m")
        expect(p.locator("#commentsPane textarea").last).to_be_focused()
        p.keyboard.type("Half again")
        p.locator("#guestBar .br-bar").get_by_role("button", name=re.compile("^Back to")).click()
        expect(p.locator("#guestBar")).to_contain_text("You wrote a comment that is not sent yet")
        self.assertTrue(self.r.opened()["away"])
        p.locator("#commentsPane").get_by_role("button", name="Cancel").click()
        self.back()

    # ---- written, and not there ----
    def test_left_with_a_conflict(self):
        """Said where she is, in the editor and while reading, with the way to it."""
        p = self.begin()
        self.write(" By Ann.")
        self.until(self.faq, lambda t: "By Ann." in t)
        self.r.commit()
        put(self.bo, "guide/faq.md", b"# FAQ\n\nAsked often. By Bo.\n")
        b = self.repo(self.bo)
        b.commit()
        b.backup_push()
        self.look()
        self.back()
        said = "Bo changed “Write the FAQ” in the same places as you did. What you wrote there isn’t in it yet"
        self.until(lambda: self.r.status()["stuck"], bool)
        expect(p.locator("#gitBarMsg")).to_contain_text(said, timeout=15000)
        p.goto(self.base + "/docs/guide")
        bar = p.locator(".br-bar:visible")
        expect(bar).to_contain_text(said)
        bar.get_by_role("button", name="Open it").click()
        expect(p.locator("#gitBarMsg")).to_contain_text("Bo changed Bo’s draft in the same places as you did.", timeout=15000)
        self.assertTrue(self.r.opened()["away"])
        p.locator("#gitBarActions button").click()
        expect(p.locator("#mergeTitle")).to_have_text("What Bo changed in Bo’s draft")

    # ---- what belongs to a page ----
    def test_pins_and_history(self):
        """A page that is only in her own draft keeps its pin while Bo's is written in, and its versions are its own."""
        p = self.edit()
        p.locator("#moreBtn").click()
        p.locator(".menu").get_by_text("Pin to top").click()
        self.until(self.meta, lambda m: m.get("guide.md", {}).get("pinned"))
        mine = self.meta()["guide.md"]["id"]
        self.go("Write the FAQ")
        p.goto(self.base + "/docs/guide/faq?edit")
        p.wait_for_selector("html[data-ready]", state="attached")
        expect(p.locator("#editor")).to_have_value(re.compile("^# FAQ"))
        self.write(" Help.")
        there = self.until(self.meta, lambda m: "guide/faq.md" in m)
        self.assertEqual((there["guide.md"]["id"], there["guide.md"]["pinned"]), (mine, True))
        self.back()
        p.goto(self.base + "/docs/guide?edit")
        p.wait_for_selector("html[data-ready]", state="attached")
        now = self.until(self.meta, lambda m: "at" not in m.get("guide.md", {"at": 1}))
        self.assertEqual((now["guide.md"]["id"], now["guide.md"]["pinned"]), (mine, True))

    def test_what_somebody_wrote_elsewhere(self):
        """Two windows, the same words: hers is kept, and the other is in Version history, as the message says."""
        p = self.edit()
        p.route("**/api/fs/file?*", lambda r: (p.wait_for_timeout(1500), r.continue_()) if r.request.method == "PUT" else r.continue_())
        p.keyboard.type(" Mine.")
        put(self.ann, "guide.md", b"# Guide\n\nHello. Another.\n")
        expect(p.locator("#toast")).to_contain_text("Yours is kept; the other is in Version history.", timeout=15000)
        p.unroute("**/api/fs/file?*")
        self.until(self.file, lambda t: "Mine." in t)
        p.locator("#moreBtn").click()
        p.locator(".menu").get_by_text("Version history").click()
        other = p.locator("#histList .hist-item", has_text="Written elsewhere")
        other.click()
        p.locator('#histDialog [data-hv="source"]').click()
        expect(p.locator("#histContent")).to_contain_text("Hello. Another.")


if __name__ == "__main__":
    unittest.main()
