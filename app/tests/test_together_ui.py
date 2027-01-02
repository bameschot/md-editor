"""Writing in a page that others change too: another window, somebody who works on the same draft, git."""

import json
import os
import random
import re
import unittest

from app.server import comments, config
from app.tests import test_browser
from app.tests.support import Running, tempdir
from app.tests.test_gitcore import git, put
from app.tests.test_together import PAGE, note, noted

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = sync_playwright = None

TEXT = PAGE.decode()


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class TogetherUITest(test_browser.BrowserTest):
    login_as, work = test_browser.EditorUITest.login_as, test_browser.EditorUITest.work

    def setUp(self):
        super().setUp()
        test_browser.publish(self.run_, self.tmp.name, {"guide.md": PAGE})
        self.c, self.ctx = self.login_as("ann")
        self.page.goto(self.base + "/docs/guide?edit")
        expect(self.page.locator("#docName")).to_have_text("Guide")
        self.c.refresh_csrf()

    def tearDown(self):
        # (a save that is refused because there is a newer version is in the browser's console)
        self.assertEqual([m for m in self.problems if "status of 409" not in m and "ERR_INTERNET" not in m], [])
        self.ctx.close()
        super().tearDown()

    def repo(self):
        acct = next(u.account for u in self.run_.app.mirror.users() if u.login == "ann")
        return self.run_.app.gitsvc.repo(acct)

    def file(self):
        with open(os.path.join(self.work("ann"), "guide.md"), encoding="utf-8") as f:
            return f.read()

    def saved(self, *words):
        for w in words:
            self.page.wait_for_function("w => document.querySelector('#editor').value.includes(w)", arg=w)
        expect(self.page.locator("#saveState, .save-state").first).not_to_have_class(re.compile("pending|error"))
        for _ in range(100):
            if all(w in self.file() for w in words):
                return
            self.page.wait_for_timeout(50)
        self.fail(f"{words} not in {self.file()!r}")

    def view(self, name):
        self.page.locator(f'.seg button[data-view="{name}"]').click()

    def test_a_save_that_comes_second(self):
        """The other one wrote just before: both are in it, in the file and in the page, and the caret stays at its text."""
        for view in ("edit", "visual"):
            with self.subTest(view):
                self.view("edit")
                test_browser.type_page(self.page, noted(PAGE, note("a", "Ann", "First")).decode())
                self.saved("First")
                self.view(view)
                held = []
                self.page.route("**/api/fs/file?*", lambda r: held.append(r) if r.request.method == "PUT" and not held else r.continue_())
                if view == "edit":
                    self.page.locator("#editor").evaluate("e => { e.focus(); const k = e.value.indexOf('Two.') + 3; e.setSelectionRange(k, k); }")
                else:
                    self.page.locator("#visual p", has_text="Two.").click()
                    self.page.keyboard.press("End")
                    self.page.keyboard.press("ArrowLeft")
                self.page.keyboard.type(" and a half")
                while not held:
                    self.page.wait_for_timeout(20)
                put(self.c, "guide.md", noted(PAGE.replace(b"One.", b"One, from the other window, and longer."), note("a", "Ann", "First"), note("b", "Bo", "Second")))
                held[0].continue_()
                self.saved("Two and a half", "One, from the other window", "First", "Second")
                self.page.keyboard.type(" more")
                self.saved("Two and a half more.", "One, from the other window", "Second")
                self.page.unroute("**/api/fs/file?*")
                self.assertEqual(self.file().count("<!-- comments"), 1)

    def test_the_same_place(self):
        held = []
        self.page.route("**/api/fs/file?*", lambda r: held.append(r) if r.request.method == "PUT" and not held else r.continue_())
        test_browser.type_page(self.page, TEXT.replace("Two.", "Two, here.").replace("One.", "One, here."))
        while not held:
            self.page.wait_for_timeout(20)
        put(self.c, "guide.md", PAGE.replace(b"Two.", b"Two, there.").replace(b"Three.", b"Three, there."))
        held[0].continue_()
        self.saved("One, here.", "Two, here.", "Three, there.")
        toast = self.page.locator(".toast", has_text="in the same place")
        expect(toast).to_be_visible()
        toast.get_by_role("button", name="Use the other").click()
        self.saved("One.", "Two, there.", "Three, there.")

    def test_somebody_adds_to_the_draft(self):
        test_browser.type_page(self.page, TEXT.replace("One.", "One, by Ann."))
        self.saved("One, by Ann.")
        r = self.repo()
        r.commit()
        self.assertTrue(r.backup_push())
        w, hosted = os.path.join(self.tmp.name, "bo"), self.run_.app.cfg.hosted_repo
        git("clone", "-q", "-b", r.current_branch(), hosted, w)

        def bo(was, now):
            git("pull", "-q", "--rebase", cwd=w)
            with open(os.path.join(w, "guide.md"), encoding="utf-8") as f:
                text = f.read()
            with open(os.path.join(w, "guide.md"), "w", encoding="utf-8") as f:
                f.write(text.replace(was, now))
            git("commit", "-qa", "--author", "Bo <bo@example.com>", "-m", "Bo", cwd=w)
            git("push", "-q", cwd=w)
            self.run_.app.mirror.last_try = 0
            r.fetch()

        bo("Three.", "Three, by Bo.")
        expect(self.page.locator(".toast", has_text="Bo changed guide.md in your draft")).to_be_visible()
        self.saved("One, by Ann.", "Three, by Bo.")
        test_browser.type_page(self.page, self.file().replace("Two.", "Two, by Ann."))
        self.saved("Two, by Ann.")
        bo("Two.", "Two, by Bo.")
        bar = self.page.locator("#gitBar")
        expect(bar).to_contain_text("Bo changed your draft in the same places as you did")
        self.assertIn("Two, by Ann.", self.file())
        bar.get_by_role("button", name="Resolve").click()
        dlg = self.page.locator(".merge-dlg")
        expect(dlg.locator("#mergeTitle")).to_have_text("What Bo changed in your draft")
        dlg.get_by_role("button", name="Use Bo's").click()
        dlg.locator("footer .primary, .mg-foot .primary, .btn.primary").last.click()
        self.saved("One, by Ann.", "Two, by Bo.", "Three, by Bo.")
        expect(bar).to_be_hidden()
        self.assertIsNone(r.status()["clash"])

    def test_comments_written_offline_and_there(self):
        """Both commented, and nothing is asked."""
        self.ctx.set_offline(True)
        test_browser.type_page(self.page, noted(PAGE, note("a", "Ann", "Offline")).decode())
        expect(self.page.locator("#netBadge")).to_have_text("Offline · 1 change waiting")
        put(self.c, "guide.md", noted(PAGE.replace(b"One.", b"One!"), note("b", "Bo", "Meanwhile")))
        self.ctx.set_offline(False)
        self.saved("One!", "Offline", "Meanwhile")
        expect(self.page.locator(".merge-dlg")).to_have_count(0)

    def test_the_same_merge_as_the_server(self):
        """The comments go by the same rules in both places."""
        rnd, cases = random.Random(7), []
        said = [f"{w}, 2027-01-0{d} 1{d}:00 UTC: text {d}" for w in ("Ann", "Bo") for d in (1, 2, 3)] + ["Resolved by Ann, 2027-01-05 10:00 UTC", "Resolved by Bo, 2027-01-06 10:00 UTC", "what is this"]
        for _ in range(1500):
            base = {k: [[f"[{k}] on the page"], *([x] for x in rnd.sample(said, rnd.randint(1, 3)))] for k in rnd.sample("abcd", rnd.randint(0, 3))}

            def other(base=base):
                out = {}
                for k in "abcde":
                    parts = [list(p) for p in base.get(k, [])]
                    if not parts and rnd.random() < .25:
                        parts = [[f"[{k}] on the page"], [rnd.choice(said)]]
                    if parts and rnd.random() < .4:
                        parts.append([rnd.choice(said), "    and more"])
                    if len(parts) > 2 and rnd.random() < .3:
                        del parts[rnd.randrange(1, len(parts))]
                    if parts and rnd.random() < .85:
                        out[k] = parts
                return out

            cases.append([comments.joined("# T\n\nText.\n", x) for x in (base, other(), other())])
        want = []
        for three in cases:
            threads = [comments.split(x)[1] for x in three]
            want.append(comments.split(comments.joined("# T\n\nText.\n", comments.merge(*threads)))[1])
        got = self.page.evaluate("""async cases => { const { mergePage } = await import('/static/editor/together.js'); return cases.map(c => mergePage(...c).text); }""", cases)
        for three, w, g in zip(cases, want, got, strict=True):
            self.assertEqual(comments.split(g), ("# T\n\nText.\n", w), json.dumps(three))


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class OtherBranchUITest(unittest.TestCase):
    """On your own machine: another branch is checked out while the page is open."""

    def test_what_was_typed_waits_for_its_branch(self):
        with tempdir() as tmp, sync_playwright() as pw:
            checkout = os.path.join(tmp, "docs")
            git("init", "-q", "-b", "main", checkout)

            def write(text):
                with open(os.path.join(checkout, "guide.md"), "w", encoding="utf-8") as f:
                    f.write(text)

            def read():
                with open(os.path.join(checkout, "guide.md"), encoding="utf-8") as f:
                    return f.read()

            write(TEXT)
            git("add", "-A", cwd=checkout)
            git("commit", "-q", "-m", "Start", cwd=checkout)
            git("switch", "-q", "-c", "feature/x", cwd=checkout)
            write(TEXT.replace("Three.", "Three, in x."))
            git("commit", "-qa", "-m", "X", cwd=checkout)
            git("branch", "feature/y", "main", cwd=checkout)
            with Running(config.local(checkout, os.path.join(tmp, "data"), 0)) as run:
                browser = pw.chromium.launch(executable_path=os.environ.get("DE_CHROMIUM") or None)
                p = browser.new_page()
                p.on("dialog", lambda d: d.accept())
                p.goto(f"http://127.0.0.1:{run.port}/launch?t={run.app.auth.new_launch_token()}")
                p.goto(f"http://127.0.0.1:{run.port}/docs/guide?edit")
                area, badge = p.locator("#editor"), p.locator("#netBadge")
                expect(area).to_have_value(TEXT.replace("Three.", "Three, in x."))
                git("switch", "-q", "feature/y", cwd=checkout)
                test_browser.type_page(p, TEXT.replace("Three.", "Three, in x.").replace("One.", "One, typed in x."))
                expect(badge).to_have_text("1 change kept for feature/x")
                expect(area).to_have_value(TEXT)
                self.assertEqual(read(), TEXT)
                # What is written now is for this one, and the other is still kept after starting again.
                test_browser.type_page(p, TEXT.replace("Two.", "Two, in y."))
                for _ in range(100):
                    if "Two, in y." in read():
                        break
                    p.wait_for_timeout(50)
                self.assertEqual(read(), TEXT.replace("Two.", "Two, in y."))
                p.reload()
                expect(badge).to_have_text("1 change kept for feature/x")
                self.assertEqual(read(), TEXT.replace("Two.", "Two, in y."))
                git("commit", "-qa", "-m", "Y", cwd=checkout)
                git("switch", "-q", "feature/x", cwd=checkout)
                p.evaluate("dispatchEvent(new Event('docs-editor:work'))")          # (it looks by itself now and then)
                expect(badge).to_be_hidden()
                expect(area).to_have_value(TEXT.replace("Three.", "Three, in x.").replace("One.", "One, typed in x."))
                self.assertEqual(read(), TEXT.replace("Three.", "Three, in x.").replace("One.", "One, typed in x."))
                # Or it is thrown away.
                git("commit", "-qa", "-m", "X", cwd=checkout)
                git("switch", "-q", "feature/y", cwd=checkout)
                test_browser.type_page(p, "# Never mind\n")
                expect(badge).to_have_text("1 change kept for feature/x")
                badge.click()
                p.get_by_role("button", name="Throw away…").click()
                expect(badge).to_be_hidden()
                browser.close()


if __name__ == "__main__":
    unittest.main()
