"""`admin backup`, `restore` and `check`: backups made while people work, put back in another place,
what must not be in them, damaged ones, and what an alert is told."""

import contextlib
import io
import itertools
import logging
import os
import re
import subprocess
import tarfile
import threading
import time
import unittest
from unittest import mock

from app.server import backup, check, cli, util
from app.server.app import App
from app.server.locks import FileLock
from app.server.workers import claim_data
from app.tests.support import Running, make_config
from app.tests.test_gitcore import ENV, put
from app.tests.test_hardening import HostedMixin, picture


class Base(HostedMixin, unittest.TestCase):
    def setUp(self):
        self.start()
        self.out = os.path.join(self.tmp.name, "backups")
        os.mkdir(self.out)

    def git(self, *args, cwd):
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=ENV).stdout

    def config(self, name="data"):
        return make_config(self.tmp.name, data_dir=os.path.join(self.tmp.name, name))

    def names(self, path):
        with tarfile.open(path) as tar:
            return tar.getnames()

    def rewrite(self, path, change):
        """The same backup with its members put through change(info, data) -> data or None."""
        new = path + ".new"
        with tarfile.open(path) as old, tarfile.open(new, "w:gz") as tar:
            for info in old:
                data = old.extractfile(info).read() if info.isreg() else b""
                data = change(info, data)
                if data is not None:
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
        os.replace(new, path)


class BackupTest(Base):
    def test_there_and_back(self):
        a, b = self.register("ann"), self.register("bo", "secret", "correct horse battery")
        put(a, "guide/a.md", b"# Published\n")
        self.assertTrue(a.post("/api/git/publish", {"title": "One"})[2]["published"])
        put(a, "guide/a.md", b"# A draft\n")
        self.assertEqual(a.post("/api/git/commit")[0], 200)
        put(a, "new.md", b"# Not committed yet\n")
        put(a, "assets/p.png", picture(5000))  # larger than what is read at once
        put(b, "bo.md", b"# Of bo\n")
        a.request("PUT", "/api/state", {"set": {"pins": "x"}})
        work = os.path.join(self.cfg.data_dir, "users", a.account, "work")
        for name in ("yarn.lock", ".tmp-mine", "tmp_mine"):  # came with the repository: theirs, whatever the name
            with open(os.path.join(work, name), "w") as f:
                f.write("mine")
        picture_ = a.get("/api/fs/file?path=assets/p.png", raw=True)[2]
        unused = self.app.accounts.create_invite()
        path = backup.backup(self.cfg, self.out)
        self.assertTrue(backup.NAME.fullmatch(os.path.basename(path)))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertIn("is whole: the repository and 2 working copies", backup.try_restore(path))
        self.assertEqual(os.listdir(self.out), [os.path.basename(path)], "nothing is left of trying it")

        # Nobody can log in with what is in it.
        names = self.names(path)
        self.assertTrue(any(n.startswith("secrets/keys/") for n in names))
        self.assertEqual([n for n in names if re.match(r"secrets/(sessions|tokens|invites|server\.key)|locks|git-home|bin", n)], [])

        # Another place, as on a new machine.
        cfg = self.config("elsewhere")
        backup.restore(cfg, path)
        with Running(cfg) as r:
            try:
                c = r.client()
                c.cookie = a.cookie
                self.assertEqual(c.get("/api/session")[0], 401, "no session comes back")
                c = r.client()
                self.assertEqual(c.post("/api/register", {"invite": unused, "login": "x", "email": "x@y", "method": "key"})[0], 403)
                self.assertEqual(c.post("/api/login/key", {"key": a.key})[0], 200)
                c.refresh_csrf()
                for page, text in (("guide/a.md", b"# A draft\n"), ("new.md", b"# Not committed yet\n"), ("assets/p.png", picture_)):
                    self.assertEqual(c.get(f"/api/fs/file?path={page}", raw=True)[2], text, page)
                self.assertEqual(c.get("/api/state")[2]["items"], {"pins": "x"})
                self.assertEqual(sorted(n for n in os.listdir(os.path.join(cfg.data_dir, "users", a.account, "work")) if "mine" in n or "lock" in n), [".tmp-mine", "tmp_mine", "yarn.lock"])
                # Its history, and that it goes on: nothing points at the old place any more.
                os.rename(self.cfg.data_dir, self.cfg.data_dir + ".gone")
                self.assertEqual(c.post("/api/git/commit")[0], 200)
                st, _, body = c.post("/api/git/publish", {"title": "Two"})
                self.assertEqual((st, body.get("published")), (200, True), body)
                self.assertEqual(self.git("show", "main:new.md", cwd=cfg.hosted_repo), "# Not committed yet\n")
                self.assertEqual(self.git("log", "--format=%s", "main", "--", "guide/a.md", cwd=cfg.hosted_repo).split("\n")[-2], "One")
                d = r.client()
                self.assertEqual(d.post("/api/login/secret", {"login": "bo", "secret": "correct horse battery"})[0], 200)
                self.assertEqual(d.get("/api/fs/file?path=bo.md", raw=True)[2], b"# Of bo\n")
            finally:
                r.app.gitsvc.stop()
                os.rename(self.cfg.data_dir + ".gone", self.cfg.data_dir)

    def test_while_people_work_and_git_tidies_up(self):
        people = [self.register(n) for n in ("ann", "bo", "cy")]
        stop, wrong = threading.Event(), []

        def work(c, i):
            n = 0
            while not stop.is_set():
                n += 1
                if put(c, f"p{i}/{n % 7}.md", f"# {i} {n}\n".encode())[0] != 200 or c.post("/api/git/commit")[0] != 200:
                    wrong.append((i, n))
                if n % 3 == 0:
                    c.post("/api/git/publish", {"title": f"{i} {n}"})

        def tidy():  # as a push may start it in a bare repository
            while not stop.is_set():
                subprocess.run(["git", "repack", "-adq"], cwd=self.cfg.hosted_repo, env=ENV, capture_output=True)
                subprocess.run(["git", "pack-refs", "--all"], cwd=self.cfg.hosted_repo, env=ENV, capture_output=True)

        threads = [threading.Thread(target=work, args=(c, i)) for i, c in enumerate(people)] + [threading.Thread(target=tidy)]
        for t in threads:
            t.start()
        try:
            paths = []
            for _ in range(8):
                paths.append(backup.backup(self.cfg, self.out))
                os.rename(paths[-1], p := os.path.join(self.out, f"{len(paths)}"))
                paths[-1] = p
                time.sleep(0.2)
        finally:
            stop.set()
            for t in threads:
                t.join()
        self.assertEqual(wrong, [])
        for p in paths:
            self.assertIn("is whole", backup.try_restore(p))

    def test_a_repository_that_changes_at_every_step(self):
        """Something is published before each file that is read, and now and then git packs everything:
        what the backup's refs name must be in it all the same."""
        a = self.register("ann")
        put(a, "a.md", b"# A\n")
        a.post("/api/git/publish", {"title": "One"})
        repo, steps, add = os.path.realpath(self.cfg.hosted_repo), [], backup._Writer.add
        number = itertools.count()

        def publish():
            tree = self.git("rev-parse", "main^{tree}", cwd=repo).strip()
            blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=repo, env=ENV, input=str(n := next(number)), capture_output=True, text=True, check=True).stdout.strip()
            listing = self.git("ls-tree", tree, cwd=repo) + f"100644 blob {blob}\tstep-{n:04}.md\n"
            tree = subprocess.run(["git", "mktree"], cwd=repo, env=ENV, input=listing, capture_output=True, text=True, check=True).stdout.strip()
            self.git("update-ref", "refs/heads/main", self.git("commit-tree", tree, "-p", "main", "-m", "step", cwd=repo).strip(), cwd=repo)
            if len(steps) % every == 0:
                self.git("pack-refs", "--all", cwd=repo)
                self.git("repack", "-adq", cwd=repo)

        def adding(writer, path):
            if path.startswith(repo) and "hooks" not in path and len(steps) < 40:
                steps.append(path)
                publish()
            return add(writer, path)

        for every in (1, 2, 3, 7):  # so that packing falls between any two steps in one of them
            with self.subTest(every=every), mock.patch.object(backup._Writer, "add", adding):
                steps.clear()
                path = backup.backup(self.cfg, self.out, keep=1)
                self.assertGreater(len(steps), 20)
                self.assertIn("is whole", backup.try_restore(path))

    def test_a_draft_that_is_published_and_cleared_away_meanwhile(self):
        """Its branch was read, then it was deleted and git cleared away what only it had."""
        a = self.register("ann")
        put(a, "a.md", b"# A\n")
        r = self.app.gitsvc.repo(a.account)
        r.commit()
        repo, branch, add = os.path.realpath(self.cfg.hosted_repo), r.current_branch(), backup._Writer.add
        self.git("branch", "docs/other", "main", cwd=repo)
        for packed in (False, True):
            self.git("push", "-q", repo, f"HEAD:refs/heads/{branch}", cwd=r.work)
            if packed:
                self.git("pack-refs", "--all", cwd=repo)
            done = []

            def adding(writer, path):
                if path == os.path.join(repo, "objects") and not done:
                    done.append(path)
                    self.git("branch", "-D", branch, cwd=repo)
                    self.git("gc", "-q", "--prune=now", cwd=repo)
                return add(writer, path)

            with self.subTest(packed=packed):
                with mock.patch.object(backup._Writer, "add", adding):
                    path = backup.backup(self.cfg, self.out, keep=1)
                self.assertTrue(done)
                self.assertIn("is whole", backup.try_restore(path))
                with tarfile.open(path) as tar:
                    names = tar.getnames()
                    refs = tar.extractfile("repos/docs.git/packed-refs").read().decode() if "repos/docs.git/packed-refs" in names else ""
                self.assertNotIn(branch, refs + "\n".join(n for n in names if n.startswith("repos/")))
                self.assertIn("refs/heads/main", refs + "\n".join(names), "the others are in it")
                self.assertIn("refs/heads/docs/other", refs + "\n".join(names))

    def test_a_copy_is_read_while_nobody_changes_it(self):
        a = self.register("ann")
        put(a, "a.md", b"# A\n")
        lock = FileLock(self.cfg.lock_path("copy-" + a.account))
        made = []
        with lock:
            t = threading.Thread(target=lambda: made.append(backup.backup(self.cfg, self.out)))
            t.start()
            t.join(0.5)
            self.assertEqual(made, [], "it waits for who has it")
            self.assertRaisesRegex(backup.BackupError, "another backup is running", backup.backup, self.cfg, self.out)
        t.join(20)
        self.assertEqual(len(made), 1)

    def test_how_many_are_kept(self):
        self.register("ann")
        others = ["docs-editor-20200101-000000.tar.gz.asc", "notes.txt"]
        old = [f"docs-editor-2020010{i}-000000.tar.gz" for i in range(1, 6)]
        for name in others + old + [".docs-editor-x.partial"]:
            util.atomic_write(os.path.join(self.out, name), b"x")
        with mock.patch.object(tarfile.TarFile, "addfile", side_effect=OSError(28, "No space left on device")):
            self.assertRaisesRegex(backup.BackupError, "No space left", backup.backup, self.cfg, self.out, 2)
        self.assertEqual(sorted(os.listdir(self.out)), sorted(others + old), "none goes for one that failed")
        new = os.path.basename(backup.backup(self.cfg, self.out, 3))
        self.assertEqual(sorted(os.listdir(self.out)), sorted(others + old[-2:] + [new]))

    def test_where_it_may_not_go(self):
        self.assertRaisesRegex(backup.BackupError, "outside the data folder", backup.backup, self.cfg, os.path.join(self.cfg.data_dir, "users"))
        self.assertRaisesRegex(backup.BackupError, "there is no folder", backup.backup, self.cfg, os.path.join(self.tmp.name, "nowhere"))
        with mock.patch("os.geteuid", return_value=os.geteuid() + 1):
            self.assertRaisesRegex(backup.BackupError, "own user", backup.backup, self.cfg, self.out)


class RestoreTest(Base):
    def setUp(self):
        super().setUp()
        self.a = self.register("ann")
        put(self.a, "a.md", b"# First\n")
        self.a.post("/api/git/commit")
        self.path = backup.backup(self.cfg, self.out)

    def page(self, root):
        with open(os.path.join(root, "users", self.a.account, "work", "a.md"), "rb") as f:
            return f.read()

    def test_over_what_is_there(self):
        put(self.a, "a.md", b"# Second\n")
        self.assertRaisesRegex(backup.BackupError, "not empty", backup.restore, self.cfg, self.path)
        running = claim_data(self.cfg)
        with self.assertRaisesRegex(SystemExit, "another server is running"):
            backup.restore(self.cfg, self.path, True)
        running.release()
        self.assertEqual(self.page(self.cfg.data_dir), b"# Second\n")
        told = backup.restore(self.cfg, self.path, True)
        self.assertEqual(self.page(self.cfg.data_dir), b"# First\n")
        aside, = [n for n in os.listdir(self.cfg.data_dir) if n.startswith(backup.ASIDE)]
        self.assertIn(aside, told)
        self.assertEqual(self.page(os.path.join(self.cfg.data_dir, aside)), b"# Second\n")
        self.assertEqual([n for n in self.names(backup.backup(self.cfg, self.out)) if aside in n], [], "not in the next one")

    def refused(self, words):
        self.assertRaisesRegex(backup.BackupError, words, backup.try_restore, self.path)
        before = sorted(os.listdir(self.cfg.data_dir))
        self.assertRaisesRegex(backup.BackupError, words, backup.restore, self.cfg, self.path, True)
        self.assertEqual(sorted(os.listdir(self.cfg.data_dir)), before, "nothing was touched")
        self.assertEqual(self.page(self.cfg.data_dir), b"# First\n")

    def test_cut_short(self):
        os.truncate(self.path, os.path.getsize(self.path) // 2)
        self.refused("damaged")

    def test_a_flipped_byte(self):
        with open(self.path, "r+b") as f:
            f.seek(os.path.getsize(self.path) - 6)  # in the checksum
            b = f.read(1)
            f.seek(-1, 1)
            f.write(bytes([b[0] ^ 1]))
        self.refused("damaged")

    def test_a_missing_object(self):
        tree = self.git("rev-parse", "HEAD^{tree}", cwd=os.path.join(self.cfg.data_dir, "users", self.a.account, "work")).strip()
        self.rewrite(self.path, lambda i, d: None if i.name.endswith(f"{tree[:2]}/{tree[2:]}") else d)
        self.refused("git objects are missing or broken in users")

    def test_a_repository_with_old_faults(self):
        # Two entries of one name in a tree: git complains, hosts have such repositories, they work.
        repo = self.cfg.hosted_repo
        users = self.git("ls-tree", "main", cwd=repo)
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=repo, env=ENV, input="x", capture_output=True, text=True, check=True).stdout.strip()
        tree = subprocess.run(["git", "mktree"], cwd=repo, env=ENV, input=users + f"100644 blob {blob}\tx.md\n" * 2, capture_output=True, text=True, check=True).stdout.strip()
        self.git("update-ref", "refs/heads/main", self.git("commit-tree", tree, "-p", "main", "-m", "odd", cwd=repo).strip(), cwd=repo)
        self.assertNotEqual(subprocess.run(["git", "fsck"], cwd=repo, env=ENV, capture_output=True).returncode, 0)
        path = backup.backup(self.cfg, self.out)
        self.assertIn("is whole", backup.try_restore(path))
        self.rewrite(path, lambda i, d: None if i.name.endswith(f"docs.git/objects/{blob[:2]}/{blob[2:]}") else d)
        self.assertRaisesRegex(backup.BackupError, "missing or broken in repos/docs.git", backup.try_restore, path)

    def test_not_a_backup(self):
        with open(self.path, "wb") as f:
            f.write(b"hello")
        self.refused("damaged")
        with tarfile.open(self.path, "w:gz") as tar:
            tar.addfile(tarfile.TarInfo("x"))
        self.refused("not a backup")

    def test_nothing_gets_out_of_the_folder(self):
        def rename(info, data):
            if info.name.endswith("work/a.md"):
                info.name = "../../escaped.md"
            return data

        self.rewrite(self.path, rename)
        self.refused("damaged")
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "escaped.md")))

    def test_a_changed_backup_runs_no_program(self):
        """Whoever can change a backup could have git run programs as the server, once it is put back."""
        ran = os.path.join(self.tmp.name, "RAN")
        bad = (f'[filter "e"]\n\tclean = touch {ran}; cat\n\tsmudge = touch {ran}; cat\n[core]\n\tfsmonitor = touch {ran}\n'
               f'\thooksPath = hooks\n\tsshCommand = touch {ran}\n[include]\n\tpath = /etc/other\n').encode()
        script = f"#!/bin/sh\ntouch {ran}\n".encode()
        with tarfile.open(self.path) as old, tarfile.open(self.path + ".new", "w:gz") as tar:
            def add(name, data, mode=0o600):
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(data), mode
                tar.addfile(info, io.BytesIO(data))

            for info in old:
                data = old.extractfile(info).read() if info.isreg() else b""
                repo = os.path.dirname(info.name)
                if os.path.basename(info.name) == "config" and repo.endswith(".git"):
                    data += bad
                    add(repo + "/info/attributes", b"* filter=e\n")
                    add(repo + "/hooks/post-receive", script, 0o700)
                    add(repo + "/hooks/pre-commit", script, 0o700)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            add("git-home/gitconfig", bad)
            add("bin/askpass.sh", script, 0o700)
            add("secrets/sessions/x.json", b"{}")
            add(f"users/{self.a.account}/.git/config", bad)
        os.replace(self.path + ".new", self.path)
        said = backup.try_restore(self.path)
        for words in ("is whole", "filter.e.clean", "core.fsmonitor", "hooks", "git-home", "could run programs"):
            self.assertIn(words, said)
        self.app.gitsvc.stop()
        self.assertIn("filter.e.clean", backup.restore(self.cfg, self.path, True))
        app = App(self.cfg)
        self.addCleanup(app.gitsvc.stop)
        r = app.gitsvc.repo(self.a.account)
        with open(os.path.join(r.work, "b.md"), "w") as f:
            f.write("# B\n")
        self.assertTrue(r.commit())
        self.assertEqual(r.publish("B", "", False)["published"], True)
        self.assertFalse(os.path.exists(ran))
        self.assertEqual(self.git("config", "core.hooksPath", cwd=r.work).strip(), "/dev/null")
        self.assertIn("b.md", self.git("ls-tree", "--name-only", "main", cwd=self.cfg.hosted_repo))
        self.assertFalse(os.path.exists(os.path.join(self.cfg.data_dir, "secrets", "sessions", "x.json")))

    def test_an_ordinary_one_leaves_nothing_out(self):
        self.assertNotIn("Left out", backup.try_restore(self.path))

    def test_links_are_refused(self):
        def link(info, data):
            if info.name.endswith("work/a.md"):
                info.type, info.linkname = tarfile.SYMTYPE, "b.md"
                return b""
            return data

        self.rewrite(self.path, link)
        self.refused("no file or folder")

    def test_of_another_repository(self):
        cfg = make_config(self.tmp.name, data_dir=os.path.join(self.tmp.name, "new"), kind="github", upstream_url="https://github.com/a/b.git")
        self.assertRaisesRegex(backup.BackupError, "another repository", backup.restore, cfg, self.path)
        self.assertEqual(os.listdir(cfg.data_dir), ["locks"])


class CheckTest(Base):
    def problems(self, **kw):
        self.cfg.port = self.run_.port
        return check.problems(self.cfg, **kw)

    def test_what_is_told(self):
        self.assertEqual(self.problems(), [])
        self.assertIn("no backup", self.problems(backups=self.out)[0])
        self.assertIn("can't be read", self.problems(backups=self.out + "x")[0])
        backup.backup(self.cfg, self.out)
        self.assertEqual(self.problems(backups=self.out), [])
        with mock.patch("app.server.util.now", return_value=util.now() + 30 * 3600):
            self.assertEqual(self.problems(backups=self.out), ["the last backup is 30 hours old"])
        with mock.patch("shutil.disk_usage", return_value=mock.Mock(free=1 << 30, total=100 << 30)):
            self.assertIn("nearly full: 1.0 GB of 100.0 GB", self.problems()[0])
        with mock.patch("os.path.isdir", return_value=False):
            self.assertEqual(self.problems(), ["the server does not answer"], "/healthz says no")
        self.cfg.port = 1
        self.assertEqual(check.problems(self.cfg), ["the server does not answer"])

    def test_the_certificate(self):
        self.cfg.tls_cert = "c.pem"
        with mock.patch.object(check, "answers", return_value=True):
            for days, words in ((30, []), (3, ["the certificate expires in 3 days"]), (-1, ["the certificate has expired"])):
                with mock.patch.object(check, "certificate_ends", return_value=util.now() + days * 86400 + (60 if days > 0 else 0)):
                    self.assertEqual(check.problems(self.cfg), words)
            self.assertIn("can't be read", check.problems(self.cfg)[0])

    def test_the_commands(self):
        toml = os.path.join(self.tmp.name, "c.toml")
        with open(toml, "w") as f:
            f.write(f'[server]\npublic_hosts = ["x.example"]\nproxy = true\ntrusted_proxies = ["127.0.0.1"]\nbind = "127.0.0.1"\nport = {self.run_.port}\ndata_dir = "data"\n')

        def run(code, *args):
            out, level = io.StringIO(), logging.getLogger().level
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                self.assertEqual(cli.main(["admin", "-c", toml, *args]), code, out.getvalue())
            logging.getLogger().setLevel(level)
            return "".join(line for line in out.getvalue().splitlines(True) if " INFO docs-editor" not in line)  # the server's log

        self.assertIn("no backup", run(1, "check", "--quiet", "--backups", self.out))
        self.assertEqual(run(0, "backup", self.out, "--quiet", "--keep", "2"), "")
        self.assertEqual(run(0, "check", "--quiet", "--backups", self.out), "")
        self.assertIn("all is well", run(0, "check"))
        self.assertIn("there is no folder", run(1, "backup", self.out + "x", "--quiet"))
        path = os.path.join(self.out, os.listdir(self.out)[0])
        self.assertIn("is whole", run(0, "restore", path, "--test"))
        self.assertIn("not empty", run(1, "restore", path))
        self.assertIn("logs in anew", run(0, "restore", path, "--replace"))


if __name__ == "__main__":
    unittest.main()
