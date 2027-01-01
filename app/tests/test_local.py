import os
import subprocess
import unittest
from unittest import mock

from app.server import config, util
from app.tests.support import Running, tempdir

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    sync_playwright = None


class LocalModeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir()
        checkout = os.path.join(self.tmp.name, "docs")
        subprocess.run(["git", "init", "-q", checkout], check=True)
        self.cfg = config.local(checkout, os.path.join(self.tmp.name, "data"), 0)
        self.run_ = Running(self.cfg).__enter__()

    def tearDown(self):
        self.run_.__exit__()
        self.tmp.cleanup()

    def launch(self, t):
        c = self.run_.client()
        c.request("GET", "/api/config")
        st, h, _ = c.get(f"/launch?t={t}", raw=True)
        return c, st, h

    def test_launch_link_works_once(self):
        t = self.run_.app.auth.new_launch_token()
        c, st, h = self.launch(t)
        self.assertEqual((st, h["location"]), (303, "/"))
        self.assertIn("HttpOnly", h["set-cookie"])
        self.assertIn("SameSite=Strict", h["set-cookie"])
        self.assertNotIn("Secure", h["set-cookie"], "plain-HTTP loopback cookies must not be Secure (E8)")
        self.assertEqual(c.get("/api/session")[0], 200)
        self.assertEqual(self.launch(t)[1], 403)

    def test_called_by_the_name_in_their_commits(self):
        for name in ("Zoë Local", ""):
            subprocess.run(["git", "config", "user.name", name], cwd=self.cfg.local_checkout, check=True)
            c, _, _ = self.launch(self.run_.app.auth.new_launch_token())
            self.assertEqual(c.get("/api/session")[2]["user"]["name"], name)

    @unittest.skipIf(sync_playwright is None, "Playwright is not installed")
    def test_the_editor_shows_which_documents_and_whose(self):
        subprocess.run(["git", "config", "user.name", "Alex Local"], cwd=self.cfg.local_checkout, check=True)
        with sync_playwright() as pw:
            page = pw.chromium.launch(executable_path=os.environ.get("DE_CHROMIUM") or None).new_page()
            page.goto(f"http://127.0.0.1:{self.run_.port}/launch?t={self.run_.app.auth.new_launch_token()}")
            page.goto(f"http://127.0.0.1:{self.run_.port}/?edit")
            expect(page.locator("#wsName, .acc-a").filter(visible=True)).to_have_text(["docs", "AL"])

    def test_wrong_or_late_launch_token(self):
        t = self.run_.app.auth.new_launch_token()
        self.assertEqual(self.launch(t + "x")[1], 403)
        self.assertEqual(self.launch("%E2%82%AC")[1], 403)
        self.assertEqual(self.launch(t)[1], 303, "a wrong one doesn't use up the right one")
        t = self.run_.app.auth.new_launch_token()
        with mock.patch("app.server.util.now", return_value=util.now() + 61):
            self.assertEqual(self.launch(t)[1], 403)

    def test_only_loopback_host_names(self):
        c = self.run_.client()
        self.assertEqual(c.get("/api/config", headers={"Host": f"localhost:{self.run_.port}"})[0], 200)
        self.assertEqual(c.get("/api/config", headers={"Host": f"attacker.example:{self.run_.port}"})[0], 421)
        self.assertEqual(c.get("/api/config", headers={"Host": "127.0.0.1"})[0], 421)

    def test_editor_works_on_the_checkout_itself(self):
        c, _, _ = self.launch(self.run_.app.auth.new_launch_token())
        c.refresh_csrf()
        checkout = self.cfg.local_checkout
        st, _, _ = c.request("PUT", "/api/fs/file?path=notes%2Fa.md", b"# A\n", headers={"Content-Type": "application/octet-stream"})
        self.assertEqual(st, 200)
        with open(os.path.join(checkout, "notes", "a.md")) as f:
            self.assertEqual(f.read(), "# A\n")
        self.assertEqual(c.post("/api/fs/move", {"from": "notes/a.md", "to": ".trash/a.md"})[0], 200)
        self.assertTrue(os.path.exists(os.path.join(checkout, ".git", "docs-editor-trash", "a.md")))
        self.assertEqual({e["p"] for e in c.get("/api/fs/tree")[2]["entries"]}, {"notes", ".trash", ".trash/a.md"})
        self.assertEqual(c.request("PUT", "/api/state", {"set": {"k": "v"}})[0], 200)
        self.assertEqual(c.get("/api/state")[2]["items"], {"k": "v"})

    def test_site_export_reads_the_checkout(self):
        """Committed pages from git, changed and new ones from disk (the static HTML export's data)."""
        checkout = self.cfg.local_checkout
        env = {**os.environ, "GIT_AUTHOR_NAME": "Me", "GIT_AUTHOR_EMAIL": "m@x", "GIT_COMMITTER_NAME": "Me", "GIT_COMMITTER_EMAIL": "m@x"}
        for name, text in (("README.md", "# Home\n"), ("a.md", "# A\n\nOld.\n")):
            with open(os.path.join(checkout, name), "w") as f:
                f.write(text)
        subprocess.run(["git", "add", "-A"], cwd=checkout, check=True, env=env)
        subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=checkout, check=True, env=env)
        with open(os.path.join(checkout, "a.md"), "w") as f:
            f.write("# A\n\nNew.\n")
        with open(os.path.join(checkout, "b.md"), "w") as f:
            f.write("# B\n\nSee [A](a.md).\n")
        c, _, _ = self.launch(self.run_.app.auth.new_launch_token())
        st, _, body = c.get("/api/site/export")
        self.assertEqual(st, 200, body)
        self.assertEqual({p: x["text"] for p, x in body["pages"].items()}, {"README.md": "# Home\n", "a.md": "# A\n\nNew.\n", "b.md": "# B\n\nSee [A](a.md).\n"})
        self.assertEqual(body["pages"]["a.md"]["backlinks"], ["b.md"])
        self.assertEqual(body["pages"]["README.md"]["updated"]["name"], "Me")

    def test_local_command_takes_a_worktree(self):
        from app.server import cli

        main = self.cfg.local_checkout
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        subprocess.run(["git", "-C", main, "commit", "-q", "--allow-empty", "-m", "x"], check=True, env=env)
        wt = os.path.join(self.tmp.name, "wt")
        subprocess.run(["git", "-C", main, "worktree", "add", "-q", wt], check=True, env=env)
        self.assertTrue(os.path.isfile(os.path.join(wt, ".git")))
        quiet = mock.patch("logging.basicConfig")  # main() sets up logging, which would echo every later test's requests
        quiet.start()
        self.addCleanup(quiet.stop)
        with mock.patch.object(cli, "serve") as serve:
            self.assertEqual(cli.main(["local", wt, "--no-browser", "--data", os.path.join(self.tmp.name, "d")]), 0)
        serve.assert_called_once()
        with mock.patch.object(cli, "serve") as serve:
            self.assertEqual(cli.main(["local", self.tmp.name, "--no-browser", "--data", os.path.join(self.tmp.name, "d")]), 2)
        serve.assert_not_called()

    def test_trash_of_a_worktree_checkout(self):
        main = self.cfg.local_checkout
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        subprocess.run(["git", "-C", main, "commit", "-q", "--allow-empty", "-m", "x"], check=True, env=env)
        wt = os.path.join(self.tmp.name, "wt")
        subprocess.run(["git", "-C", main, "worktree", "add", "-q", wt], check=True, env=env)
        self.run_.__exit__()
        self.cfg = config.local(wt, os.path.join(self.tmp.name, "data2"), 0)
        self.run_ = Running(self.cfg).__enter__()
        c, _, _ = self.launch(self.run_.app.auth.new_launch_token())
        c.refresh_csrf()
        c.request("PUT", "/api/fs/file?path=a.md", b"a", headers={"Content-Type": "application/octet-stream"})
        self.assertEqual(c.post("/api/fs/move", {"from": "a.md", "to": ".trash/a.md"})[0], 200)
        self.assertIn(".trash/a.md", {e["p"] for e in c.get("/api/fs/tree")[2]["entries"]})


if __name__ == "__main__":
    unittest.main()
