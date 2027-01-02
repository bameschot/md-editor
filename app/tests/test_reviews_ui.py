"""The Reviews list in the browser: how many wait, the list, a link to one, and what changed in its pages."""

import os
import re
import unittest

from app.tests import test_branches_ui, test_browser
from app.tests.test_gitcore import put

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = sync_playwright = None

INDEX = b"---\ntags: [start]\n---\n# Docs\n\nStart with the [guide](guide.md).\n\n## Install\n\nRun it once.\n\nThen run it again.\n\n## Use\n\nWrite a page.\n\nPublish it.\n"
CHANGED = b"---\ntags: [start]\n---\n# Docs\n\nStart with the [guide](guide.md) first.\n\n## Install\n\nThen run it again.\n\n## Use\n\nWrite a page.\n\nAsk somebody.\n\nPublish it.\n"


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class ReviewsUITest(test_browser.BrowserTest):
    B = test_branches_ui.BranchMenuTest
    PEOPLE = B.PEOPLE
    setUp, tearDown, make_config, running_args, window = B.setUp, B.tearDown, B.make_config, B.running_args, B.window
    login, repo, draft, push, look, heading = B.login, B.repo, B.draft, B.push, B.look, B.heading
    file = B.file

    def more(self):
        """Bo's draft changes the start page too."""
        self.push("main", {"README.md": INDEX})
        r = self.repo(self.bo)
        r.fetch(force=True)
        r.update()
        put(self.bo, "README.md", CHANGED)
        r.commit()
        r.backup_push()
        self.look()

    def test_from_the_list_to_the_pages(self):
        self.more()
        p = self.page
        p.reload()
        side = p.locator('.site-side a[href="/reviews"]')
        expect(side).to_have_text("Reviews1")
        expect(p.locator(".site-bar .rv-btn")).to_be_hidden()  # (the list of pages has it)
        side.click()
        expect(p).to_have_url(self.base + "/reviews")
        self.heading("Reviews")
        expect(p.locator(".site-doc h2")).to_have_text(["Waiting for you 1"])
        expect(p.locator(".rv")).to_contain_text("Write the FAQ")
        expect(p.locator(".rv")).to_contain_text("Docs, FAQ")
        p.locator(".rv h3 a").click()
        expect(p).to_have_url(re.compile("/reviews/" + self.sent + "$"))
        self.heading("Write the FAQ")
        expect(p.locator(".rv-sub").first).to_contain_text("Bo asks for a review")
        expect(p.locator(".site-doc")).to_contain_text("No answer yet")
        expect(p.locator(".rv-pages li")).to_have_count(2)
        expect(p.locator(".rv-pages li").last).to_contain_text("FAQNewguide/faq.md")
        self.assertIsNone(self.r.opened()["pr"])
        self.assertFalse(self.r.opened()["readonly"], "an address opens nothing by itself")
        # Straight to the page that was clicked.
        p.locator(".rv-pages button", has_text="Docs").click()
        expect(p.locator(".br-bar:visible")).to_contain_text("Bo’s draft: Write the FAQ")
        self.heading("Docs")
        self.assertTrue(p.url.endswith("/docs/"), p.url)
        # What changed is marked: a sentence, a line that went, and a new one.
        expect(p.locator(".rv-tabs")).to_contain_text("3 changes marked below")
        marks = p.locator(".site-doc .is-marked")
        expect(marks).to_have_text(["Start with the guide first.", "Then run it again.", "Ask somebody."])
        self.assertEqual([next(c for c in m.get_attribute("class").split() if c not in ("is-marked",)) for m in marks.all()], ["is-changed", "is-gone", "is-new"])
        p.keyboard.press("n")
        expect(marks.first).to_have_class(re.compile("is-at"))
        p.get_by_role("button", name="Next change").click()
        expect(p.locator(".rv-tabs [role=status]")).to_have_text("2 of 3")
        # By the words.
        p.get_by_role("link", name="What changed").click()
        expect(p).to_have_url(re.compile(r"/docs/\?changes$"))
        expect(p.locator(".rv-tabs [role=status]")).to_have_text("3 changes")
        expect(p.locator(".site-diff mark")).to_have_text([" first"])
        expect(p.locator(".site-diff .is-head").first).to_have_text("Docs")
        expect(p.locator(".site-diff .del")).to_have_count(2 + 1)
        p.get_by_role("link", name="The page").click()
        expect(marks).to_have_count(3)
        p.locator(".rv-next a").click()
        self.heading("FAQ")
        expect(p.locator(".site-draft")).to_have_text("New page")
        expect(p.locator(".rv-tabs")).to_be_hidden()
        expect(p.locator(".rv-next")).to_contain_text("That was the last changed page.")
        p.locator(".br-bar:visible").get_by_role("link", name="About this review").click()
        expect(p.locator(".site-doc")).to_contain_text("Open now")
        p.get_by_role("button", name="Read it").click()
        self.heading("Docs")
        p.get_by_role("button", name="Back to your draft").click()
        expect(p.locator(".br-bar:visible")).to_have_count(0)

    def test_it_says_how_many_while_you_write(self):
        p = self.page
        self.heading("Guide")
        p.keyboard.press("e")
        p.wait_for_selector("html[data-ready]", state="attached")
        btn = p.locator("#reviewsBtn")
        expect(btn).to_have_text("Reviews · 1")
        expect(btn).to_have_attribute("aria-label", "Reviews: 1 draft waits for your review")
        # Taken back: it goes by itself. Asked again: there it is.
        self.repo(self.bo).withdraw()
        self.app.gitsvc.tick(wait=True)
        expect(btn).to_be_hidden()
        self.host.prs[1].update(state="open")
        self.app.gitsvc.branches.news()
        self.app.gitsvc.tick(wait=True)
        expect(btn).to_be_visible()
        # To the list, with what was typed kept.
        p.locator("#editor").click()
        p.keyboard.type("More.")
        btn.click()
        self.heading("Reviews")
        self.assertIn("More.", self.file())
        p.go_back()
        expect(p.locator("body")).to_have_class(re.compile("mode-edit"))

    def test_a_link_to_send(self):
        self.ctx.grant_permissions(["clipboard-read", "clipboard-write"]) if self.browser.browser_type.name == "chromium" else None
        p = self.page
        p.goto(self.base + "/reviews/" + self.sent)
        if self.browser.browser_type.name == "chromium":
            p.get_by_role("button", name="Copy link").click()
            expect(p.get_by_role("button", name="Copied")).to_be_visible()
            self.assertEqual(p.evaluate("navigator.clipboard.readText()"), f"{self.base}/reviews/{self.sent}")
        # Somebody who isn't logged in comes to it after the login.
        ctx = self.browser.new_context()
        self.addCleanup(ctx.close)
        q = ctx.new_page()
        q.goto(self.base + "/reviews/" + self.sent)
        q.get_by_label("token").first.fill("tok-ann-1")
        q.keyboard.press("Enter")
        q.get_by_role("button", name="Continue").click()
        expect(q.locator(".site-doc h1")).to_have_text("Write the FAQ")
        # Not any more.
        self.repo(self.bo).withdraw()
        p.reload()
        self.heading("Write the FAQ")
        expect(p.locator(".site-doc")).to_contain_text("It was taken back from review just now. Only Bo can open it now.")
        expect(p.locator(".site-doc .btn")).to_have_count(0)
        p.get_by_role("link", name="What is in review").click()
        expect(p.locator(".site-doc")).to_contain_text("Nothing is in review.")
        p.goto(self.base + "/reviews/docs/nobody/2026-01-01")
        self.heading("This draft is not in review")
        expect(p.locator(".site-doc")).to_contain_text("Ask who sent you the link.")
        # Asked again, and published.
        self.repo(self.bo).publish("Write the FAQ", "", {"people": [], "note": ""})
        self.host.merge(2)
        self.look()
        self.app.gitsvc.branches.news()
        p.goto(self.base + "/reviews/" + self.sent)
        self.heading("Write the FAQ")
        expect(p.locator(".site-doc")).to_contain_text("Bo’s draft was published just now: everyone can read it now.")

    def test_your_own(self):
        p = self.page
        self.repo(self.ann).publish("The guide", "", {"people": [self.bo.account], "note": ""})
        p.goto(self.base + "/reviews")
        expect(p.locator(".site-doc h2")).to_have_text(["Waiting for you 1", "Yours 1"])
        expect(p.locator(".rv").last).to_contain_text("Waits for Bo")
        p.locator(".rv h3 a").last.click()
        expect(p.locator(".rv-sub").first).to_contain_text("Your draft")
        p.locator(".rv-pages button").click()
        self.heading("Guide")
        expect(p.locator(".br-bar:visible")).to_have_count(0)
        p.locator(".site-pub").click()
        expect(p.locator("#pubLink")).to_have_text("Copy link")
        p.keyboard.press("Escape")
        # Reading says so too.
        expect(p.locator(".site-pub")).to_have_text("In review")
        expect(p.locator(".site-meta")).to_contain_text("Your new page, in review and not published yet.")

    def test_the_note_and_what_is_deleted(self):
        """What the author wrote with the request on the host, and a page that the draft takes away."""
        self.push("main", {"old.md": b"# Old rules\n\nNo bikes inside.\n"})
        r = self.repo(self.bo)
        r.fetch(force=True)
        r.update()
        os.remove(os.path.join(r.work, "old.md"))
        r.commit()
        r.publish("", "", {"people": [], "note": "Can the old rules go?\n\nI think so."})
        self.look()
        p = self.page
        p.goto(self.base + "/reviews")
        expect(p.locator(".rv .rv-note")).to_have_text("Can the old rules go?\n\nI think so.")
        p.locator(".rv h3 a").click()
        expect(p.locator("blockquote.rv-note")).to_have_text("Can the old rules go?\n\nI think so.")
        gone = p.locator(".rv-pages li", has_text="Old rules")
        gone.get_by_role("button", name="Old rules").click()
        expect(gone.locator(".rv-old")).to_contain_text("No bikes inside.")
        gone.get_by_role("button", name="Old rules").click()
        expect(gone.locator(".rv-old")).to_be_hidden()
        # There is nothing to edit on the page about a review, with the key neither.
        expect(p.locator(".site-edit")).to_be_hidden()
        p.keyboard.press("e")
        p.goto(p.url + "?edit")
        expect(p.locator("body")).to_have_class(re.compile("mode-site"))
        self.heading("Write the FAQ")
        p.get_by_role("button", name="Open this draft").click()
        expect(p.locator(".br-note")).to_contain_text("Can the old rules go?")
        expect(p.locator(".site-edit")).to_be_visible()

    def test_how_a_change_reads(self):
        """Without the signs of Markdown; as it is written where only those changed."""
        read = """([was, now]) => import('/static/editor/compare.js').then(({ comparison }) =>
            [...comparison(was, now, { plain: true }).box.querySelectorAll('.add, .del')].filter(x => !x.hidden).map(x => `${x.classList.contains('add') ? '+' : '-'}${x.textContent}`))"""
        def rows(was, now):
            return self.page.evaluate(read, [was, now])
        self.assertEqual(rows("", "# Head *ing*\n\n- [x] done\n- a **b** [c](d.md)\n> [!NOTE]\n> q\n\n| a | b |\n|---|---|\n| 1 | `2*3*` |\n\n```js\n# no *head*\n```\n1. one \\* two\n")[:3], ["+Head ing", "+ ", "+☑ done"])
        self.assertEqual(rows("", "- a **b** [c](d.md)\n> [!NOTE]\n> q\n\n| a | b |\n|---|---|\n| 1 | `2*3*` |\n\n```js\n# no *head*\n```\n1. one \\* two\n"),
                         ["+• a b c", "+Note", "+q", "+ ", "+a  |  b", "+1  |  2*3*", "+ ", "+# no *head*", "+1. one * two"])
        self.assertEqual(rows("A b c d.\n", "A **b** c d.\n"), ["-A b c d.", "+A **b** c d."])
        self.assertEqual(rows("See [the page](a.md) now.\n", "See [the page](b.md) then.\n"), ["-See [the page](a.md) now.", "+See [the page](b.md) then."])
        self.assertEqual(rows("x = 1\n", "```\nx = 1\n```\n"), ["+```", "+```"], "nothing that is in a change stays hidden")
        self.assertEqual(rows("---\ntags: [a]\n---\n# T\n", "---\ntags: [a, b]\n---\n# T\n"), ["-tags: [a]", "+tags: [a, b]"])
        self.assertEqual(rows("snake_case_name here\n", "snake_case_name there\n"), ["-snake_case_name here", "+snake_case_name there"])

    def test_what_is_marked(self):
        """Which lines count as new, changed or gone. Empty ones say nothing."""
        marked = self.page.evaluate(r"""async () => {
          const { places } = await import('/static/site/marks.js');
          const of = (a, b) => places(a, b).map(p => [p.from, p.to, p.kind].join(' '));
          return [of('a\n\nb', 'a\n\nb'), of('a\n\nb\n\nc', 'a\n\nc'), of('a', 'a\n\nb\nc\n'), of('a\nb', 'a\nx'), of('a\nb', 'a'), of('a\n\nb', 'a\nb'), of('a\r\nb', 'a\nb')];
        }""")
        # A table, code and a note have their mark beside them too, where nothing cuts it off.
        seen = self.page.evaluate(r"""async () => {
          const { mark } = await import('/static/site/marks.js'), { MD } = await import('/static/editor/md.js');
          const doc = document.querySelector('.site-doc'), text = '# T\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```js\nlet a;\n```\n\n> [!NOTE]\n> Mind.\n\n- one\n';
          doc.innerHTML = MD.parse(text).html;
          const all = mark(doc, '# T\n', text);
          return [all.length, ...all.flat().map(x => [getComputedStyle(x).overflow, getComputedStyle(x, '::before').width, x.classList.contains('is-new')])];
        }""")
        self.assertEqual(seen, [1] + [["visible", "4px", True]] * 4, "one change, as under What changed")
        self.assertEqual(marked, [[], ["2 2 gone"], ["2 4 new"], ["1 2 changed"], ["1 1 gone"], [], []])

    def test_on_a_phone(self):
        self.more()
        p = self.page
        p.set_viewport_size({"width": 360, "height": 640})
        p.reload()
        expect(p.locator(".site-bar .rv-btn")).to_have_text("Reviews · 1")
        p.locator(".site-bar .rv-btn").click()
        p.locator(".rv h3 a").click()
        self.heading("Write the FAQ")
        p.locator(".rv-pages button", has_text="Docs").click()
        expect(p.locator(".site-doc .is-marked")).to_have_count(3)
        for sel in (".site-main", ".site-bar"):
            self.assertLessEqual(p.evaluate("s => { const e = document.querySelector(s); return e.scrollWidth - e.clientWidth; }", sel), 0, sel)
        p.goto(self.base + "/docs/guide?edit")
        self.assertLessEqual(p.evaluate("document.querySelector('.topbar').scrollWidth - innerWidth"), 0)


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class NoReviewsTest(test_browser.BrowserTest):
    """In your own checkout nothing can be in review."""
    make_config, write = test_branches_ui.LocalMenuTest.make_config, test_branches_ui.LocalMenuTest.write

    def test_no_link(self):
        p = self.page
        p.goto(f"{self.base}/launch?t={self.run_.app.auth.new_launch_token()}")
        expect(p.locator(".site-doc h1")).to_have_text("Home")
        p.goto(self.base + "/reviews")
        expect(p.locator(".site-doc")).to_contain_text("In your own checkout there is nobody else")
        expect(p.locator('a[href="/reviews"]')).to_have_count(0)
