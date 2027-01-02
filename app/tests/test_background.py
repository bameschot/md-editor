"""The work behind everyone's back (commits, fetches, backups) and what every request asks for: with
many people, after a restart, when the server stops, and while the git host is slow."""

import threading
import time
import types
import unittest
from unittest import mock

from app.server import gitcore, sessions as sessions_mod, users as users_mod, util
from app.server.sessions import SessionStore
from app.tests import test_gitcore
from app.tests.support import tempdir
from app.tests.test_gitcore import later, put


class BackgroundTest(unittest.TestCase):
    setUp, tearDown = test_gitcore.HostedGitTest.setUp, test_gitcore.HostedGitTest.tearDown
    register, repo, publish_upstream = test_gitcore.HostedGitTest.register, test_gitcore.HostedGitTest.repo, test_gitcore.HostedGitTest.publish_upstream

    def wait_for(self, what, why):
        end = time.monotonic() + 10
        while not what():
            self.assertLess(time.monotonic(), end, why)
            time.sleep(0.01)

    # ---- a slow host ---------------------------------------------------------------------------

    def test_a_slow_host_piles_nothing_up_and_holds_no_commit_up(self):
        people = [self.register(f"p{i}") for i in range(gitcore.HOST_WORKERS + 2)]
        for p in people:
            put(p, "a.md", b"a")
        repos = [self.repo(p) for p in people]
        self.svc.flush()
        self.svc.tick(wait=True)  # everything there was to do
        answers, asked = threading.Event(), []

        def fetch(r, force=False):
            r.fetched_at = util.now()
            asked.append(r.account)
            answers.wait(20)

        with mock.patch.object(gitcore.UserRepo, "fetch", fetch):
            for r in repos:
                r.fetched_at = 0
            for _ in range(5):
                self.svc.tick()
            self.wait_for(lambda: len(asked) == gitcore.HOST_WORKERS, "the host is asked by as many as may")
            put(people[-1], "b.md", b"b")
            with later(self.cfg.commit_interval + 1):
                self.svc.tick()
                self.wait_for(lambda: repos[-1].last_commit["message"] == "Add b.md", "a commit does not wait for the host")
            answers.set()
            self.wait_for(lambda: not any(r.queued for r in repos), "all done")
        self.assertEqual(sorted(asked), sorted(r.account for r in repos), "once each, however many ticks went by")

    def test_what_was_done_while_it_waited_is_not_done_again(self):
        c = self.register("ann")
        put(c, "a.md", b"a")
        r = self.repo(c)
        r.fetched_at = 0
        self.assertTrue(self.svc._fetch_due(r))
        with mock.patch.object(gitcore.UserRepo, "fetch") as fetch:
            r.fetched_at = util.now()  # by a publish, say
            self.svc._host_work(r)
            fetch.assert_not_called()

    def test_a_failing_job_can_be_queued_again(self):
        c = self.register("ann")
        put(c, "a.md", b"a")
        r = self.repo(c)
        for error in (OSError("x"), gitcore.GitError("x")):
            with mock.patch.object(gitcore.UserRepo, "fetch", side_effect=error) as fetch:
                r.fetched_at = 0
                with self.assertLogs("docs-editor", "WARNING"):
                    self.svc.tick(wait=True)
                fetch.assert_called_once()
            self.assertEqual(r.queued, set())

    # ---- after a restart -------------------------------------------------------------------------

    def test_fetches_all_due_at_once_are_spread(self):
        def one(i):
            return types.SimpleNamespace(account=f"server-{i}", queued=set(), busy=threading.Lock(), looked=True, fetched_at=i % 7,
                                         commit_due=lambda: False, maintain_due=lambda: False, backup_due=lambda: False, fetch_due=lambda: True)

        self.svc.repos = {f"server-{i}": one(i) for i in range(900)}
        started = []
        with mock.patch.object(self.svc, "is_active", return_value=True), \
                mock.patch.object(self.svc, "_start", side_effect=lambda jobs, wait: started.append([r for r, kind, _ in jobs if kind == "host"])):
            self.svc.tick()
            now = [r for part in started for r in part]
            self.assertEqual(len(now), 900 * gitcore.TICK / gitcore.FETCH_SPREAD)
            self.assertEqual({r.fetched_at for r in now}, {0}, "those that waited longest first")
            for every in (30, 300):  # and never fewer than have to go for everyone to get a turn in time
                started.clear()
                self.svc.fetch_every = every
                self.svc.tick()
                self.assertGreater(sum(map(len, started)) * every / gitcore.TICK, 900)

    def test_one_persons_first_request_does_not_hold_up_the_others(self):
        a, b = self.register("ann"), self.register("bo")
        put(a, "a.md", b"a")
        put(b, "b.md", b"b")
        for c in (a, b):
            self.svc.forget(c.account)
        held, go, got = threading.Event(), threading.Event(), []

        def hold():
            with self.app.spaces.lock(a.account):
                held.set()
                go.wait(20)

        threads = [threading.Thread(target=hold)]
        threads[0].start()
        held.wait(5)
        threads += [threading.Thread(target=lambda: got.append(self.svc.repo(a.account))) for _ in range(4)]
        for t in threads[1:]:
            t.start()
        try:
            began = time.monotonic()
            put(b, "b.md", b"b, longer")
            self.assertLess(time.monotonic() - began, 3)
            self.assertEqual(got, [])
        finally:
            go.set()
        for t in threads:
            t.join(10)
        self.assertEqual(len(got), 4)
        self.assertEqual(len({id(r) for r in got}), 1, "one for everybody who asked at once")

    def test_no_request_waits_for_a_look_at_what_was_left(self):
        c = self.register("ann")
        put(c, "a.md", b"a")
        self.svc.forget(c.account)  # as after a crash
        git = self.app.git
        with mock.patch.object(git, "run", wraps=git.run) as run:
            r = self.svc.repo(c.account)
            run.assert_not_called()
        self.assertFalse(r.looked)
        self.svc.tick(wait=True)
        self.assertEqual(r.last_commit["message"], "Add a.md", "committed at the first occasion")

    # ---- stopping ------------------------------------------------------------------------------------

    def test_the_last_commits_are_made_together(self):
        people = [self.register(n) for n in ("ann", "bo", "cy")]
        for c in people:
            put(c, "a.md", b"a")
        repos = [self.repo(c) for c in people]
        self.svc.forget(people[2].account)  # not looked at since a restart
        repos[2] = self.repo(people[2])
        together, commit = threading.Barrier(3), gitcore.UserRepo.commit

        def one(r):
            together.wait(10)  # breaks when they come one after the other
            return commit(r)

        self.svc.stop()
        with mock.patch.object(gitcore.UserRepo, "commit", one), mock.patch.object(gitcore.UserRepo, "status") as status, \
                mock.patch.object(self.app.events, "listening", return_value=True):
            self.svc.flush()
            status.assert_not_called()
        self.assertEqual([r.last_commit["message"] for r in repos], ["Add a.md"] * 3)

    def test_one_failing_last_commit_leaves_the_others(self):
        people = [self.register(n) for n in ("ann", "bo")]
        for c in people:
            put(c, "a.md", b"a")
        bad, good = map(self.repo, people)
        with mock.patch.object(bad, "commit", side_effect=gitcore.GitError("x")), self.assertLogs("docs-editor", "WARNING"):
            self.svc.flush()
        self.assertTrue(good.last_commit)

    # ---- what is remembered -----------------------------------------------------------------------------

    def test_where_main_is(self):
        self.publish_upstream({"a.md": b"# A\n"})
        mirror = self.app.mirror
        mirror.refresh(force=True)
        first = mirror.head()
        with mock.patch.object(mirror.git, "run", wraps=mirror.git.run) as run:
            for _ in range(5):
                self.assertEqual(mirror.head(), first)
            run.assert_not_called()
        self.publish_upstream({"a.md": b"# A2\n"})
        real = mirror.git.run

        def during(args, **kw):  # someone asks while the fetch is still running
            if args[0] == "fetch":
                self.assertEqual(mirror.head(), first)
            return real(args, **kw)

        with mock.patch.object(mirror.git, "run", side_effect=during):
            mirror.refresh(force=True)
        second = mirror.head()
        self.assertNotEqual(second, first, "a fetch shows at once")
        # An admin command, another process, moves it without this one knowing.
        test_gitcore.git("--git-dir", mirror.dir, "update-ref", "refs/heads/main", first)
        self.assertEqual(mirror.head(), second)
        with mock.patch.object(users_mod, "HEAD_FOR", 0):
            self.assertEqual(mirror.head(), first, "noticed after a while")

    def test_the_user_list_is_compared_once_per_main(self):
        self.register("ann")
        auth, mirror = self.app.auth, self.app.mirror
        auth.reconcile()
        with mock.patch.object(mirror, "missing", wraps=mirror.missing) as users:
            auth.reconcile()
            users.assert_not_called()
            # Someone taken out of the list while their login was still under way: found although main stays where it is.
            auth._mark("server-0123456789abcdef")
            with self.assertLogs("docs-editor.audit", "WARNING"):
                self.assertEqual(auth.reconcile(), ["server-0123456789abcdef"])
        with mock.patch.object(auth, "purge", side_effect=OSError("x")):
            auth._mark("server-0123456789abcdef")
            self.assertRaises(OSError, auth.reconcile)
        with self.assertLogs("docs-editor.audit", "WARNING"):
            self.assertEqual(auth.reconcile(), ["server-0123456789abcdef"], "a removal that failed is done again")


class SessionCountTest(unittest.TestCase):
    def test_a_login_reads_only_that_accounts_sessions(self):
        with tempdir() as tmp:
            store = SessionStore(tmp, b"k" * 32, 3600, 86400)
            for i in range(30):
                store.create(f"server-{i}", "editor", {})
            store = SessionStore(tmp, b"k" * 32, 3600, 86400)  # started again: the ones there count too
            old = [s.id for s in store.all() if s.account == "server-1"]
            store.create("server-0", "editor", {})
            with mock.patch.object(util, "read_json", wraps=util.read_json) as read:
                cookie, _ = store.create("server-1", "editor", {})
                self.assertEqual(read.call_count, 2)
            with mock.patch.object(sessions_mod, "MAX_PER_ACCOUNT", 1), mock.patch.object(util, "now", return_value=util.now() + 5):
                last, new = store.create("server-1", "editor", {})
            self.assertEqual([s.id for s in store.all() if s.account == "server-1"], [new.id])
            self.assertNotIn(old[0], [new.id])
            self.assertIsNone(store.lookup(cookie))
            # Ended by an admin command, in another process.
            self.assertEqual(SessionStore(tmp, b"k" * 32, 3600, 86400).delete_account("server-1"), 1)
            self.assertIsNone(store.lookup(last))
            store.create("server-1", "editor", {})
            self.assertEqual(store.delete_account("server-1"), 1)
            self.assertEqual(len(store.all()), 30)


if __name__ == "__main__":
    unittest.main()
