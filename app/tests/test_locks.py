"""Locks between threads and between processes: the admin commands run next to the server."""

import os
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from app.server import locks
from app.server.app import App
from app.server.locks import FileLock
from app.server.workspace import WorkspaceError
from app.tests.support import tempdir
from app.tests import test_gitcore
from app.tests.test_gitcore import put

HOLD = "import sys; from app.server.locks import FileLock\nl = FileLock(sys.argv[1]); l.acquire(); print('held', flush=True); sys.stdin.read()"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class Holder:
    """Another process that has a lock until it is told to stop, or killed."""

    def __init__(self, test, path):
        self.p = subprocess.Popen([sys.executable, "-c", HOLD, path], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        test.addCleanup(self.end)
        test.assertEqual(self.p.stdout.readline(), b"held\n")

    def end(self, kill=False):
        if kill:
            self.p.kill()
        if not self.p.stdin.closed:
            self.p.stdin.close()
        self.p.wait(10)
        self.p.stdout.close()


class FileLockTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "l")

    def test_between_processes(self):
        h = Holder(self, self.path)
        lock = FileLock(self.path)
        self.assertFalse(lock.acquire(blocking=False))
        t = time.monotonic()
        self.assertFalse(lock.acquire(timeout=0.2))
        self.assertTrue(0.15 < time.monotonic() - t < 2)
        threading.Timer(0.2, h.end).start()
        self.assertTrue(lock.acquire(timeout=10))
        lock.release()

    def test_a_crash_leaves_nothing_locked(self):
        h = Holder(self, self.path)
        h.end(kill=True)
        self.assertTrue(FileLock(self.path).acquire(blocking=False))

    def test_a_program_started_meanwhile_does_not_keep_it(self):
        lock = FileLock(self.path)
        with lock:
            p = subprocess.Popen(["sleep", "30"])
        try:
            self.assertTrue(FileLock(self.path).acquire(blocking=False))
        finally:
            p.kill()
            p.wait()

    def test_reentrant_or_not(self):
        lock, other = FileLock(self.path, reentrant=True), FileLock(self.path)
        with lock:
            with lock:
                pass
            self.assertFalse(other.acquire(blocking=False), "still held after the inner one")
        self.assertTrue(other.acquire(blocking=False))
        self.assertFalse(other.acquire(blocking=False))
        other.release()

    def test_threads_exclude_each_other_while_the_file_comes_and_goes(self):
        """Each thread with a FileLock of its own, as processes have; the file is deleted now and then."""
        inside, clashes, n = [], [], [0]

        def work(i):
            lock = FileLock(self.path)
            for k in range(150):
                with lock:
                    inside.append(i)
                    if len(inside) != 1:
                        clashes.append(i)
                    n[0] += 1
                    inside.remove(i)
                    if k % 5 == 0:
                        lock.delete_file()

        ts = [threading.Thread(target=work, args=(i,)) for i in range(6)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(60)
        self.assertEqual((clashes, n[0]), ([], 900))

    def test_a_file_system_without_locks(self):
        with mock.patch.object(locks.fcntl, "flock", side_effect=OSError(locks.errno.ENOLCK, "no locks")), \
             mock.patch.object(locks, "_warned", False), self.assertLogs("docs-editor", "WARNING") as logged:
            for _ in range(2):
                with FileLock(self.path):
                    pass
        self.assertEqual(len(logged.output), 1, "said once")


class AdminNextToServerTest(unittest.TestCase):
    """A second App on the same data folder is what an admin command is."""

    setUp, tearDown = test_gitcore.HostedGitTest.setUp, test_gitcore.HostedGitTest.tearDown
    register, repo = test_gitcore.HostedGitTest.register, test_gitcore.HostedGitTest.repo

    def test_what_changes_a_copy_waits_for_the_other_process(self):
        a = self.register("ann")
        self.assertEqual(put(a, "a.md", b"# A\n")[0], 200)
        users = os.path.join(self.cfg.data_dir, "users", a.account)
        h = Holder(self, self.cfg.lock_path("copy-" + a.account))
        out = []
        saving = threading.Thread(target=lambda: out.append(put(a, "a.md", b"# A2\n")[0]))
        saving.start()
        saving.join(0.4)
        self.assertEqual(out, [], "the save waits")
        h.end()
        saving.join(10)
        self.assertEqual(out, [200])
        h = Holder(self, self.cfg.lock_path("copy-" + a.account))
        removing = threading.Thread(target=self.app.auth.purge, args=(a.account,))
        removing.start()
        removing.join(0.4)
        self.assertTrue(os.path.isdir(users), "and so does removing the person")
        h.end()
        removing.join(10)
        self.assertFalse(os.path.exists(users))
        self.assertFalse(os.path.exists(self.cfg.lock_path("copy-" + a.account)), "the lock's file goes too")

    def test_a_removed_persons_copy_is_not_made_again(self):
        a = self.register("ann")
        self.app.auth.purge(a.account)
        with self.assertRaises(WorkspaceError):
            self.app.spaces.tree(a.account)
        self.assertFalse(os.path.exists(os.path.join(self.cfg.data_dir, "users", a.account)))

    def test_remove_user_command_while_they_save(self):
        a, b = self.register("ann"), self.register("bo")
        put(a, "a.md", b"# A\n")
        conf = os.path.join(self.tmp.name, "c.toml")
        with open(conf, "w") as f:
            f.write(f'[server]\npublic_hosts = ["x.example"]\nproxy = true\ntrusted_proxies = ["127.0.0.1"]\nbind = "127.0.0.1"\n'
                    f'data_dir = "{self.cfg.data_dir}"\n[upstream]\nkind = "hosted"\n')
        stop, codes = threading.Event(), []

        def save():
            i = 0
            while not stop.is_set():
                i += 1
                codes.append(put(a, "a.md", f"# A {i}\n".encode())[0])

        t = threading.Thread(target=save)
        t.start()
        p = subprocess.run([sys.executable, "-m", "app", "admin", "-c", conf, "remove-user", a.account], cwd=ROOT, capture_output=True, text=True, timeout=60)
        time.sleep(0.3)
        stop.set()
        t.join(10)
        if "needs Python" in p.stderr:
            self.skipTest(p.stderr.strip())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(200, codes)
        self.assertEqual(codes[-1], 401)
        self.assertLessEqual(set(codes), {200, 401}, "told to log in, never an internal error")
        self.assertFalse(os.path.exists(os.path.join(self.cfg.data_dir, "users", a.account)))
        self.assertEqual(put(b, "b.md", b"# B\n")[0], 200, "others carry on")

    def test_two_processes_change_the_users_file(self):
        other = App(self.cfg)
        other.mirror.lock, other.mirror.change_lock = FileLock(other.mirror.lock.path), FileLock(other.mirror.change_lock.path)
        out = []

        def join(app, who):
            for i in range(4):
                st = app.auth.register_local_account(app.accounts.create_invite(), f"{who}{i}", "", f"{who}{i}@example.com", "key")
                out.append(st.session.account)

        ts = [threading.Thread(target=join, args=x) for x in ((self.app, "ann"), (other, "bo"))]
        for t in ts:
            t.start()
        for t in ts:
            t.join(60)
        self.assertEqual(len(out), 8)
        self.app.mirror.refresh(force=True)
        self.assertEqual({u.account for u in self.app.mirror.users()}, set(out))


if __name__ == "__main__":
    unittest.main()
