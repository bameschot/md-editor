"""Phase 6: publishing a draft as one commit on main. Directly for the server-hosted repo and in
local mode; through pull requests (opened, squash-merged or left for review) on a host with an
API, faked here by a small GitHub that merges for real in the bare repo."""

import json
import os
import re
import subprocess
import threading
import time
import unittest
from unittest import mock

from app.server import config
from app.server.gitrun import GitError, lost_push_race
from app.server.gitcore import GitCoreError, UserRepo
from app.server.hosts import HostError
from app.tests import test_gitcore
from app.tests.support import Running, bare_repo_with_users, make_config, tempdir
from app.tests.test_gitcore import ENV, TODAY, EventReader, git, put


def show(repo, ref, path) -> str:
    return git("--git-dir", repo, "show", f"{ref}:{path}")


def branches(repo) -> list[str]:
    return git("--git-dir", repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()


class FakeGitHub:
    """Users by token, the repo's permissions, and pull requests that merge in the bare repo."""

    def __init__(self, people, bare):
        self.people, self.bare = people, bare
        self.prs: dict[int, dict] = {}
        self.require_review = False
        self.only, self.wont = None, set()  # how many reviewers the plan allows; the logins it refuses
        self.sent, self.looked = [], []
        self.listed, self.down = 0, False  # how often the open pull requests were asked for; whether the host can't say

    def _token(self, headers):
        return headers.get("Authorization", "").removeprefix("Bearer ")

    def _sha(self, branch):
        p = subprocess.run(["git", "--git-dir", self.bare, "rev-parse", "-q", "--verify", f"refs/heads/{branch}"], capture_output=True)
        return p.stdout.decode().strip()

    def _json(self, pr):
        uid, login = pr.get("by", (0, ""))
        return {"number": pr["number"], "body": pr.get("body"), "html_url": f"https://github.test/acme/docs/pull/{pr['number']}", "state": pr["state"], "title": pr.get("title"),
                "merged": pr["merged"], "closed_at": None if pr["state"] == "open" else time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "head": {"ref": pr["head"], "sha": pr.get("merged_sha") or self._sha(pr["head"]), "repo": {"id": pr.get("from", 1)}},
                "base": {"ref": pr.get("base", "main"), "repo": {"id": 1}}, "user": {"id": uid, "login": login},
                "requested_reviewers": [{"id": x} for x in pr.get("asked", [])], "updated_at": f"2026-01-01T00:00:00Z {len(pr.get('reviews', []))} {pr.get('asked')}"}

    def get(self, url, headers):
        if self._token(headers) not in self.people:
            return 401, {}, b""
        uid, login, role = self.people[self._token(headers)]
        path = url.split("?")[0]
        if path.endswith("/user"):
            return 200, {}, json.dumps({"id": uid, "login": login, "name": login.title()}).encode()
        m = re.search(r"/pulls/(\d+)$", path)
        if m:
            pr = self.prs.get(int(m.group(1)))
            return (200, {}, json.dumps(self._json(pr)).encode()) if pr else (404, {}, b"")
        m = re.search(r"/pulls/(\d+)/reviews$", path)
        if m:
            self.looked.append(int(m.group(1)))
            return 200, {}, json.dumps(self.prs[int(m.group(1))].get("reviews", [])).encode()
        if path.endswith("/collaborators"):
            if self.down:
                return 502, {}, b""
            return 200, {}, json.dumps([{"id": i, "login": who, "type": "User"} for i, who, can in self.people.values() if can == "editor"]).encode()
        if path.endswith("/pulls"):
            head = re.search(r"head=[^&]*%3A([^&]+)", url)  # (without: all of them)
            self.listed += not head
            if self.down:
                return 502, {}, b""
            want = "closed" if "state=closed" in url else "open"
            found = [self._json(p) for p in reversed(self.prs.values()) if p["state"] == want and (not head or p["head"] == head.group(1).replace("%2F", "/"))]
            return 200, {}, json.dumps(found).encode()
        if "/repos/" in url:
            return 200, {}, json.dumps({"permissions": {"push": role == "editor", "pull": True}}).encode()
        return 404, {}, b""

    def send(self, method, url, headers, data):
        self.sent.append((method, url, data))
        if self._token(headers) not in self.people:
            return 401, {}, b""
        path = url.split("?")[0]
        if method == "POST" and path.endswith("/pulls"):
            n = len(self.prs) + 1
            self.prs[n] = {"number": n, "head": data["head"], "base": data["base"], "title": data["title"], "body": data["body"], "state": "open", "merged": False,
                           "by": self.people[self._token(headers)][:2]}
            return 201, {}, json.dumps(self._json(self.prs[n])).encode()
        m = re.search(r"/pulls/(\d+)/requested_reviewers$", path)
        if m:
            pr, ids = self.prs[int(m.group(1))], {login: uid for uid, login, _ in self.people.values()}
            if any(x in self.wont or x not in ids for x in data["reviewers"]):
                return 422, {}, json.dumps({"message": "Reviews may only be requested from collaborators."}).encode()
            named = [ids[x] for x in data["reviewers"]]
            pr["asked"] = ([x for x in pr.get("asked", []) if x not in named] + (named if method == "POST" else []))[:self.only]
            return 201 if method == "POST" else 200, {}, json.dumps(self._json(pr)).encode()
        m = re.search(r"/pulls/(\d+)/reviews$", path)
        if method == "POST" and m:
            pr, (uid, login, _) = self.prs[int(m.group(1))], self.people[self._token(headers)]
            if uid == pr["by"][0]:
                return 422, {}, json.dumps({"message": "Can not approve your own pull request"}).encode()
            if data["event"] == "REQUEST_CHANGES" and not data["body"]:
                return 422, {}, b"{}"
            pr["asked"] = [x for x in pr.get("asked", []) if x != uid]
            pr.setdefault("reviews", []).append({"id": len(pr.get("reviews", [])) + 1, "user": {"id": uid, "login": login}, "state": {"APPROVE": "APPROVED", "REQUEST_CHANGES": "CHANGES_REQUESTED"}[data["event"]],
                                                 "body": data["body"], "commit_id": data["commit_id"], "submitted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
            return 200, {}, b"{}"
        m = re.search(r"/pulls/(\d+)$", path)
        if method == "PATCH" and m:
            self.prs[int(m.group(1))].update({k: v for k, v in data.items() if k in ("state", "body", "title")})
            return 200, {}, json.dumps(self._json(self.prs[int(m.group(1))])).encode()
        m = re.search(r"/pulls/(\d+)/merge$", path)
        if method == "PUT" and m:
            pr = self.prs[int(m.group(1))]
            if self.require_review and not any(x["state"] == "APPROVED" for x in pr.get("reviews", [])):
                return 405, {}, json.dumps({"message": "At least 1 approving review is required by reviewers with write access."}).encode()
            if data.get("sha") and data["sha"] != self._sha(pr["head"]):
                return 409, {}, json.dumps({"message": "Head branch was modified. Review and try the merge again."}).encode()
            ok = self.merge(pr["number"], data["commit_title"] + "\n\n" + data["commit_message"])
            return (200, {}, b'{"merged": true}') if ok else (405, {}, b'{"message": "Pull Request is not mergeable"}')
        return 404, {}, b""

    def merge(self, number, message="Merged on the host"):
        """Squash-merge as GitHub does: one new commit on main with both put together. False: a conflict."""
        pr = self.prs[number]
        head, main = self._sha(pr["head"]), self._sha("main")
        both = subprocess.run(["git", "--git-dir", self.bare, "merge-tree", "--write-tree", main, head], capture_output=True, text=True)
        if both.returncode != 0:
            return False
        tree = both.stdout.split()[0]
        squash = git("--git-dir", self.bare, "commit-tree", tree, "-p", main, "-m", message)
        git("--git-dir", self.bare, "update-ref", "refs/heads/main", squash, main)
        pr.update(state="closed", merged=True, merged_sha=head)
        return True


class HostedPublishTest(unittest.TestCase):
    setUp, tearDown = test_gitcore.HostedGitTest.setUp, test_gitcore.HostedGitTest.tearDown
    register, repo, publish_upstream = test_gitcore.HostedGitTest.register, test_gitcore.HostedGitTest.repo, test_gitcore.HostedGitTest.publish_upstream

    def main(self):
        return git("--git-dir", self.cfg.hosted_repo, "rev-parse", "main")

    def test_publish_makes_one_commit_on_main(self):
        a = self.register("ann")
        a.get("/api/fs/tree")
        r = self.repo(a)
        before = self.main()
        put(a, "guide/setup.md", b"# Setup guide\n\nInstall it.\n")
        r.commit()
        put(a, "guide/setup.md", b"# Setup guide\n\nInstall it first.\n")
        put(a, "faq.md", b"# FAQ\n")  # not committed yet: publishing commits it first
        st, _, pre = a.post("/api/git/publish/preview")
        self.assertEqual(st, 200, pre)
        self.assertEqual(pre["strategy"], "direct")
        self.assertEqual(sorted((f["path"], f["status"], f["title"]) for f in pre["files"]), [("faq.md", "added", "FAQ"), ("guide/setup.md", "added", "Setup guide")])
        self.assertEqual(pre["title"], "Add FAQ and 1 other page")
        self.assertEqual((git("rev-parse", "HEAD", cwd=r.work), before), (pre["head"], pre["since"]), "where to see what changed")
        st, _, out = a.post("/api/git/publish", {"title": "Write the setup guide\nand the FAQ", "description": "For new people.\x07"})
        self.assertEqual(st, 200, out)
        self.assertTrue(out["published"])
        self.assertEqual(git("--git-dir", self.cfg.hosted_repo, "rev-list", "--count", f"{before}..main"), "1", "one squashed commit")
        self.assertEqual(git("--git-dir", self.cfg.hosted_repo, "rev-parse", "main^"), before)
        msg = git("--git-dir", self.cfg.hosted_repo, "log", "-1", "--format=%an <%ae>%n%B", "main")
        self.assertTrue(msg.startswith("Ann <ann@example.com>\nWrite the setup guide and the FAQ\n\nFor new people.\n\nPages:\n"), msg)
        self.assertIn("- guide/setup.md (added)", msg)
        self.assertEqual(show(self.cfg.hosted_repo, "main", "guide/setup.md"), "# Setup guide\n\nInstall it first.")
        # Back on main, the draft branch gone; the next edit starts a new one.
        s = out["status"]
        self.assertEqual((s["branch"], s["bundle"], s["ahead"], s["behind"], s["pending"]), ("main", False, 0, 0, 0))
        self.assertEqual(git("branch", "--list", "docs/*", cwd=r.work), "")
        put(a, "faq.md", b"# FAQ\n\nQ?\n")
        self.assertTrue(r.commit()["branch"].startswith("docs/ann-"))

    def test_people_publishing_at_once_all_get_through(self):
        people = [self.register(f"p{i}") for i in range(8)]
        for i, c in enumerate(people):
            put(c, f"page-{i}.md", f"# Page {i}\n".encode())
            self.repo(c).commit()
        before = self.main()
        start, out = threading.Barrier(len(people)), {}

        def go(i, c):
            start.wait()
            st, _, body = c.post("/api/git/publish", {"title": f"Page {i}"})
            out[i] = (st, body.get("published"), body.get("error"))

        threads = [threading.Thread(target=go, args=(i, c)) for i, c in enumerate(people)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(120)
        self.assertEqual(out, {i: (200, True, None) for i in range(len(people))}, "each one first time, none told to try again")
        self.assertEqual(git("--git-dir", self.cfg.hosted_repo, "rev-list", "--count", f"{before}..main"), str(len(people)))
        for i in range(len(people)):
            self.assertEqual(show(self.cfg.hosted_repo, "main", f"page-{i}.md"), f"# Page {i}")

    def test_the_draft_is_committed_before_waiting_for_others(self):
        a = self.register("ann")
        put(a, "a.md", b"# A\n")
        r = self.repo(a)
        with self.app.gitsvc.publish_lock, mock.patch("app.server.gitcore.PUBLISH_WAIT", 0.05):
            st, _, body = a.post("/api/git/publish", {"title": "A"})
        self.assertEqual(st, 409, body)
        self.assertEqual((r.status()["pending"], r.status()["ahead"]), (0, 1))
        self.assertEqual(a.post("/api/git/publish", {"title": "A"})[0], 200, "and the next try goes through")

    def test_a_push_that_lost_a_race_is_tried_again(self):
        # What git says when two pushes to the same branch meet (both seen in practice), and hosts.
        for err in (" ! [rejected]        abc -> main (non-fast-forward)",
                    " ! [rejected]        abc -> main (fetch first)",
                    "remote: error: cannot lock ref 'refs/heads/main': is at 2e74 but expected 9f39\n"
                    " ! [remote rejected] abc -> main (incorrect old value provided)",
                    " ! [remote rejected] main -> main (failed to update ref)"):
            self.assertTrue(lost_push_race(err), err)
        for err in (" ! [remote rejected] main -> main (protected branch hook declined)",
                    "remote: error: GH006: Protected branch update failed for refs/heads/main.",
                    "fatal: Authentication failed for 'https://github.com/acme/docs.git/'",
                    "fatal: unable to access 'https://github.com/': Could not resolve host: github.com"):
            self.assertFalse(lost_push_race(err), err)

    def test_backup_branch_is_deleted_upstream(self):
        a = self.register("ann")
        a.get("/api/fs/tree")
        r = self.repo(a)
        put(a, "a.md", b"# A\n")
        r.commit()
        self.assertTrue(r.backup_push())
        self.assertIn(f"{r.bundle_prefix()}{TODAY}", branches(self.cfg.hosted_repo))
        self.assertTrue(r.publish("", "", False)["published"])
        self.assertEqual(branches(self.cfg.hosted_repo), ["main"])

    def test_upstream_is_merged_in_first(self):
        a = self.register("ann")
        a.get("/api/fs/tree")
        r = self.repo(a)
        put(a, "a.md", b"# A\n")
        r.commit()
        self.publish_upstream({"b.md": b"# B\n"}, "Bo adds B")
        up = self.main()
        out = r.publish("Add A", "", False)
        self.assertTrue(out["published"])
        self.assertEqual(git("--git-dir", self.cfg.hosted_repo, "rev-parse", "main^"), up, "on top of the newest main")
        self.assertEqual(git("--git-dir", self.cfg.hosted_repo, "show", "--name-only", "--format=", "main"), "a.md", "only Ann's change")
        self.assertEqual(show(self.cfg.hosted_repo, "main", "b.md"), "# B")

    def test_conflicts_go_to_the_resolution_view_first(self):
        self.publish_upstream({"guide.md": b"# Guide\n\nStep one.\n"})
        a = self.register("ann")
        a.get("/api/fs/tree")
        r = self.repo(a)
        put(a, "guide.md", b"# Guide\n\nStep one, by Ann.\n")
        r.commit()
        self.publish_upstream({"guide.md": b"# Guide\n\nStep one, by Bo.\n"})
        up = self.main()
        st, _, body = a.post("/api/git/publish", {"title": "Ann's step"})
        self.assertEqual(st, 409, body)
        self.assertEqual((body["conflicts"], body["publishing"]), (["guide.md"], True))
        self.assertEqual(self.main(), up, "nothing published")
        st, _, res = a.post("/api/git/resolve", {"ours": body["ours"], "theirs": body["theirs"], "choices": {"guide.md": {"content": "# Guide\n\nStep one, by Ann and Bo.\n"}}})
        self.assertEqual(st, 200, res)
        st, _, out = a.post("/api/git/publish", {"title": "Ann's step"})
        self.assertEqual(st, 200, out)
        self.assertEqual(show(self.cfg.hosted_repo, "main", "guide.md"), "# Guide\n\nStep one, by Ann and Bo.")
        self.assertEqual(git("--git-dir", self.cfg.hosted_repo, "rev-parse", "main^"), up)

    def test_someone_publishing_meanwhile_is_merged_in(self):
        a = self.register("ann")
        a.get("/api/fs/tree")
        r = self.repo(a)
        put(a, "a.md", b"# A\n")
        r.commit()
        real = r._publish_direct
        calls = []

        def racing(*args):
            if not calls:  # Bo publishes just before Ann's push
                self.publish_upstream({"b.md": b"# B\n"}, "Bo publishes")
            calls.append(1)
            return real(*args)

        with mock.patch.object(r, "_publish_direct", racing):
            out = r.publish("Add A", "", False)
        self.assertTrue(out["published"])
        self.assertEqual(len(calls), 2, "the rejected push was tried again on top of Bo's commit")
        self.assertEqual(git("--git-dir", self.cfg.hosted_repo, "log", "--format=%s", "-2", "main").splitlines(), ["Add A", "Bo publishes"])

    def test_edits_made_while_publishing_stay_on_the_draft(self):
        a = self.register("ann")
        a.get("/api/fs/tree")
        r = self.repo(a)
        put(a, "a.md", b"# A\n")
        r.commit()
        branch, head = r.current_branch(), r.head()
        put(a, "a.md", b"# A\n\nTyped while publishing.\n")
        self.assertTrue(r._finish(branch, head, self.main()), "the draft is kept")
        self.assertEqual(r.current_branch(), branch)
        self.assertIn("Typed while publishing", open(os.path.join(r.work, "a.md")).read())

    def test_what_was_typed_meanwhile_does_not_conflict_with_what_was_published(self):
        a = self.register("ann")
        a.get("/api/fs/tree")
        r = self.repo(a)
        put(a, "a.md", b"# A\n\nOne.\n")
        real = r._finish

        def typing(*args):
            put(a, "a.md", b"# A\n\nTyped.\n")
            self.publish_upstream({"b.md": b"# B\n"}, "Bo's")
            return real(*args)

        with mock.patch.object(r, "_finish", typing):
            self.assertTrue(r.publish("Add A", "", False)["kept_draft"])
        st = r.status()
        self.assertEqual((st["behind"], st["pending"]), (0, 0))
        st, _, body = a.post("/api/git/publish", {"title": "More"})
        self.assertEqual((st, body.get("published"), body.get("kept_draft")), (200, True, False), body)
        self.assertEqual(show(self.cfg.hosted_repo, "main", "a.md"), "# A\n\nTyped.")
        self.assertEqual(show(self.cfg.hosted_repo, "main", "b.md"), "# B")

    def test_nothing_to_publish(self):
        a = self.register("ann")
        st, _, body = a.post("/api/git/publish", {})
        self.assertEqual(st, 409, body)
        self.assertEqual(body["error"], "there is no draft to publish")
        st, _, body = a.post("/api/git/publish/preview", {})
        self.assertEqual((st, body["files"], body["title"], body["status"]["changed"]), (200, [], "", 0))

    # ---- what the status says, and taking a change back ----

    def text(self, c, path):
        st, _, data = c.get("/api/fs/file?path=" + path, raw=True)
        return data.decode() if st == 200 else None

    def files(self, c):
        st, _, pre = c.post("/api/git/publish/preview")
        self.assertEqual(st, 200, pre)
        return {f["path"]: f["status"] for f in pre["files"]}

    def test_the_status_names_what_is_changed(self):
        self.publish_upstream({"a.md": b"# A\n", "b.md": b"# B\n"})
        a = self.register("ann")
        status = lambda: {k: v for k, v in a.get("/api/git/status")[2].items() if k in ("changed", "paths", "pending")}
        self.assertEqual(status(), {"changed": 0, "paths": [], "pending": 0})
        put(a, "a.md", b"# A\n\nMore.\n")
        self.assertEqual(status(), {"changed": 1, "paths": ["a.md"], "pending": 1}, "at once, not only when it is committed")
        r = self.repo(a)
        r.commit()
        ev = self.run_.app.events.subscribe(a.account)
        put(a, "c.md", b"# C\n")
        self.assertEqual(status(), {"changed": 2, "paths": ["a.md", "c.md"], "pending": 1})
        put(a, "a.md", b"# A\n\nAgain.\n")
        said = [d for k, d in (ev.q.get(timeout=5) for _ in range(2)) if k == "changed"]
        self.assertEqual(said[-1], {"paths": ["a.md"], "pending": 2, "changed": 2}, "the open pages needn't ask")
        put(a, "a.md", b"# A\n")
        r.commit()
        self.assertEqual(status(), {"changed": 1, "paths": ["c.md"], "pending": 0}, "typed back to what it was")
        # A page that moves is one page, also before it is committed; so are the pages of a folder.
        move = lambda src, dst: self.assertEqual(a.post("/api/fs/move", {"from": src, "to": dst})[0], 200)
        move("b.md", "d/b.md")
        move("d", "e")
        move("c.md", "e/c.md")
        move("e/c.md", "e/f.md")
        self.assertEqual((status()["changed"], status()["paths"]), (2, ["e/b.md", "e/f.md"]))
        put(a, "b.md", b"# Another B\n")
        self.assertEqual(status()["paths"], ["b.md", "e/b.md", "e/f.md"])
        self.assertEqual(a.post("/api/fs/move", {"from": "b.md", "to": ".trash/b.md"})[0], 200)
        r.commit()
        self.assertEqual(status(), {"changed": 2, "paths": ["e/b.md", "e/f.md"], "pending": 0})
        self.assertEqual(self.files(a), {"e/b.md": "moved", "e/f.md": "added"})

    def test_what_a_page_is_compared_with_while_it_is_written(self):
        page = b"# Guide\n\n" + b"A line of some length, so that it is known again after a move.\n" * 5
        self.publish_upstream({"guide.md": page, "other.md": b"# Other\n"})
        a = self.register("ann")
        main = self.main()

        def compared(path):
            st, _, out = a.get("/api/git/published?path=" + path)
            self.assertEqual(st, 200, out)
            return out["since"], out["from"]

        move = lambda src, dst: self.assertEqual(a.post("/api/fs/move", {"from": src, "to": dst})[0], 200)
        self.assertEqual(compared("guide.md"), (main, "guide.md"), "before there is a draft")
        r = self.repo(a)
        put(a, "guide.md", page + b"More.\n")
        put(a, "new.md", b"# New\n")
        self.assertEqual((compared("guide.md"), compared("new.md"), compared("nowhere.md")), ((main, "guide.md"), (main, None), (main, None)))
        self.assertEqual(r.status()["pending"], 2, "looking commits nothing")
        # A moved page is compared with itself, before it is committed and after, and when it moves on.
        move("guide.md", "d/manual.md")
        move("d", "e")
        self.assertEqual(compared("e/manual.md"), (main, "guide.md"))
        r.commit()
        self.assertEqual(compared("e/manual.md"), (main, "guide.md"))
        move("e/manual.md", "book.md")
        self.assertEqual(compared("book.md"), (main, "guide.md"))
        # Others publish: it stays what the draft began with, until that is merged in.
        self.publish_upstream({"other.md": b"# Other\n\nTheirs.\n"})
        a.post("/api/git/fetch", {})
        self.assertEqual(compared("other.md"), (main, "other.md"))
        self.assertEqual(a.post("/api/git/update", {})[0], 200)
        self.assertEqual(compared("other.md"), (self.main(), "other.md"))
        st, _, text = a.get(f"/api/site/version?path=other.md&commit={self.main()}", raw=True)
        self.assertEqual((st, text), (200, b"# Other\n\nTheirs.\n"))
        for bad in ("../x", ".git/config", "", "a//b.md"):
            self.assertIn(a.get("/api/git/published?path=" + bad)[0], (400, 403, 404), bad)
        self.assertEqual(self.run_.client().get("/api/git/published?path=other.md")[0], 401)

    def test_the_window_lists_many_pages(self):
        a = self.register("ann")
        a.get("/api/fs/tree")
        r = self.repo(a)
        for i in range(320):
            with open(os.path.join(r.work, f"p{i:03}.md"), "w", encoding="utf-8") as f:
                f.write(f"# Page {i}\n\nWords.\n" if i % 2 else "")
        with open(os.path.join(r.work, "é x.svg"), "w", encoding="utf-8") as f:
            f.write("<svg/>")
        pre = a.post("/api/git/publish/preview")[2]
        self.assertEqual((len(pre["files"]), pre["more_files"]), (321, 0))
        self.assertEqual({f["path"]: f["title"] for f in pre["files"] if f["path"] in ("p001.md", "p002.md", "p319.md", "é x.svg")},
                         {"p001.md": "Page 1", "p002.md": "P002", "p319.md": "Page 319", "é x.svg": "é x.svg"})
        with mock.patch("app.server.gitcore.MAX_PREVIEW", 300):
            pre = a.post("/api/git/publish/preview")[2]
        self.assertEqual((len(pre["files"]), pre["more_files"]), (300, 21))

    def test_discard_and_undo(self):
        page = b"# Guide\n\n" + b"A line of some length, so that it is known again after a move.\n" * 5
        self.publish_upstream({"guide.md": page, "old.md": b"# Old\n", "other.md": b"# Other\n\nSee [it](guide.md).\n", "pic.svg": b"<svg/>"})
        a = self.register("ann")
        put(a, "other.md", b"# Other\n\nSee [it](guide.md). And more.\n")
        put(a, "new/page.md", b"# New\n")
        self.assertEqual(a.post("/api/fs/move", {"from": "old.md", "to": ".trash/old.md"})[0], 200)
        self.assertEqual(a.post("/api/fs/move", {"from": "pic.svg", "to": ".trash/pic.svg"})[0], 200)
        self.assertEqual(a.post("/api/fs/move", {"from": "guide.md", "to": "docs/manual.md"})[0], 200)
        put(a, "docs/manual.md", page + b"\nA word at the end.\n")
        everything = {"other.md": "edited", "new/page.md": "added", "old.md": "deleted", "pic.svg": "deleted", "docs/manual.md": "moved"}
        self.assertEqual(self.files(a), everything)

        def back(path):
            st, _, out = a.post("/api/git/discard", {"path": path})
            self.assertEqual(st, 200, (path, out))
            return out

        # Each of them, and back again: nothing else changes.
        for path, check in (("new/page.md", lambda: self.assertIsNone(self.text(a, "new/page.md"))), ("old.md", lambda: self.assertEqual(self.text(a, "old.md"), "# Old\n")),
                            ("pic.svg", lambda: self.assertTrue(os.path.exists(os.path.join(self.repo(a).work, "pic.svg")))),
                            ("other.md", lambda: self.assertEqual(self.text(a, "other.md"), "# Other\n\nSee [it](guide.md).\n"))):
            with self.subTest(path=path):
                out = back(path)
                check()
                self.assertEqual(self.files(a), {k: v for k, v in everything.items() if k != path})
                self.assertEqual(out["status"]["changed"], 4)
                st, _, out = a.post("/api/git/discard", {"undo": out["undo"]})
                self.assertEqual(st, 200, out)
                self.assertEqual(self.files(a), everything)
        # A moved page goes back, and the links to it with it.
        self.assertIn("(docs/manual.md). And more", self.text(a, "other.md"))
        out = back("docs/manual.md")
        self.assertEqual((self.text(a, "docs/manual.md"), self.text(a, "guide.md").encode()), (None, page))
        self.assertFalse(os.path.exists(os.path.join(self.repo(a).work, "docs")), "nor the folder made for it")
        self.assertIn("(guide.md). And more", self.text(a, "other.md"))
        self.assertEqual(a.post("/api/git/discard", {"undo": out["undo"]})[0], 200)
        self.assertIn("(docs/manual.md). And more", self.text(a, "other.md"))
        self.assertTrue(self.text(a, "docs/manual.md").endswith("A word at the end.\n"))
        self.assertEqual(self.files(a), everything)
        # All of it: nothing is left to publish.
        for path in ("docs/manual.md", "new/page.md", "old.md", "pic.svg", "other.md"):
            out = back(path)
        self.assertEqual((self.files(a), out["status"]["changed"]), ({}, 0))

    def test_what_discarding_refuses(self):
        self.publish_upstream({"a.md": b"# A\n" * 9, "b.md": b"# B\n"})
        a = self.register("ann")
        put(a, "a.md", b"# Mine\n")
        discard = lambda d: a.post("/api/git/discard", d)
        for path in ("b.md", "nowhere.md", "../x", "", None, 7):
            self.assertEqual(discard({"path": path})[0], 404, path)
        undo = discard({"path": "a.md"})[2]["undo"]
        for bad, st in (({**undo, "since": "HEAD"}, 400), ({**undo, "since": "--help"}, 400), ({**undo, "since": "1" * 40}, 409), ({**undo, "paths": []}, 400), ({**undo, "paths": "a.md"}, 400),
                        ({**undo, "paths": ["../a.md"]}, 400), ({**undo, "paths": [".git/config"]}, 400), ({}, 400)):
            self.assertEqual(discard({"undo": bad})[0], st, bad)
        put(a, "a.md", b"# Written since\n")
        self.assertEqual(discard({"undo": undo})[0], 409)
        self.assertEqual(self.text(a, "a.md"), "# Written since\n", "what was written since is never overwritten")
        # Another page took the name a moved one had.
        self.assertEqual(discard({"path": "a.md"})[0], 200)
        self.assertEqual(a.post("/api/fs/move", {"from": "a.md", "to": "c.md"})[0], 200)
        self.repo(a).commit()
        put(a, "a.md", b"# Quite another page\n")
        st, _, out = discard({"path": "c.md"})
        self.assertEqual(st, 200, out)  # for git it is a new page then, and a.md an edited one
        self.assertIsNone(self.text(a, "c.md"))
        self.assertEqual(self.text(a, "a.md"), "# Quite another page\n")
        # Nobody but its owner.
        b = self.register("bo")
        self.assertEqual(b.post("/api/git/discard", {"undo": undo})[0], 409)
        self.assertIsNone(self.text(b, "c.md"))


class TokenPublishTest(unittest.TestCase):
    PEOPLE = {"tok-ann-1": (1, "ann", "editor")}

    def setUp(self):
        self.tmp = tempdir()
        self.bare = bare_repo_with_users(self.tmp.name)
        self.host = FakeGitHub(dict(self.PEOPLE), self.bare)
        self.cfg = make_config(self.tmp.name, kind="github", upstream_url=self.bare, api_url="https://api.github.test")
        self.run_ = Running(self.cfg, self.host.get, mirror_host="github.test", send=self.host.send).__enter__()
        self.app = self.run_.app

    def tearDown(self):
        self.app.gitsvc.stop()
        self.run_.__exit__()
        self.tmp.cleanup()

    def login(self):
        c = self.run_.client()
        st, _, body = c.post("/api/login/token", {"token": "tok-ann-1"})
        if body.get("register"):
            st, _, body = c.post("/api/register/token", {"ticket": body["ticket"], "name": "Ann", "email": "ann@example.com"})
        self.assertEqual(st, 200, body)
        c.refresh_csrf()
        return c

    def draft(self, c, path="guide.md", text=b"# Guide\n\nHello.\n"):
        put(c, path, text)
        r = self.app.gitsvc.repo("github-1")
        r.commit()
        return r

    def test_pull_request_opened_and_squash_merged(self):
        c = self.login()
        r = self.draft(c)
        branch, head = r.current_branch(), r.head()
        before = git("--git-dir", self.bare, "rev-parse", "main")
        st, _, out = c.post("/api/git/publish", {"title": "Write the guide", "description": "First version."})
        self.assertEqual(st, 200, out)
        self.assertTrue(out["published"])
        self.assertEqual(out["pr"]["number"], "1")
        self.assertEqual(out["pr"]["url"], "", "a link to another host than the upstream's is dropped")
        method, url, data = self.host.sent[0]
        self.assertEqual((method, data["head"], data["base"], data["title"]), ("POST", branch, "main", "Write the guide"))
        self.assertIn("First version.", data["body"])
        self.assertIn("- guide.md (added)", data["body"])
        merge = self.host.sent[1]
        self.assertEqual((merge[0], merge[2]["merge_method"], merge[2]["sha"]), ("PUT", "squash", head), "merges exactly what was pushed")
        self.assertEqual(git("--git-dir", self.bare, "rev-parse", "main^"), before)
        self.assertEqual(git("--git-dir", self.bare, "log", "-1", "--format=%s", "main"), "Write the guide")
        self.assertEqual(branches(self.bare), ["main"], "the branch is deleted after the merge")
        self.assertEqual((out["status"]["branch"], out["status"]["pr"]), ("main", None))

    def test_left_for_review_then_merged_on_the_host(self):
        c = self.login()
        r = self.draft(c)
        branch = r.current_branch()
        ev = EventReader(self.run_.port, c.cookie)
        ev.next("status")
        out = r.publish("Write the guide", "", True)
        self.assertEqual((out["published"], out["review"], out["pr"]["number"], out["pr"]["branch"]), (False, True, "1", branch))
        self.assertEqual(len(self.host.sent), 1, "opened, not merged")
        self.assertEqual((r.status()["pr"]["number"], r.status()["pr"]["title"]), ("1", out["pr"]["title"]))
        self.assertTrue(r.review, "the choice is remembered")
        # More edits go to the same branch, so the pull request follows them (E5).
        put(c, "guide.md", b"# Guide\n\nHello again.\n")
        r.commit()
        r.backup = {}
        self.assertTrue(r.backup_push())
        self.assertEqual(self.host._sha(branch), r.head())
        self.assertTrue(self.host.merge(1, "Write the guide"))
        r.fetch(force=True)
        self.assertEqual(ev.next("published")[1]["pr"]["state"], "merged")
        self.assertEqual((r.current_branch(), r.pr), ("main", None))
        self.assertEqual(open(os.path.join(r.work, "guide.md")).read(), "# Guide\n\nHello again.\n")
        ev.close()

    def test_review_required_keeps_the_same_pull_request(self):
        c = self.login()
        r = self.draft(c)
        self.host.require_review = True
        out = r.publish("Write the guide", "", False)
        self.assertEqual((out["published"], out["review"]), (False, True))
        self.assertIn("approving review", out["reason"])
        self.assertEqual(r.current_branch().startswith("docs/ann-"), True)
        self.host.require_review = False
        out = r.publish("", "", False)  # without a word: with the ones it was sent for review with
        self.assertEqual(out["title"], "Write the guide")
        self.assertTrue(out["published"])
        self.assertEqual(len(self.host.prs), 1, "the open pull request was merged, not a second one")

    def test_closed_pull_request_is_forgotten_and_the_draft_kept(self):
        c = self.login()
        r = self.draft(c)
        r.publish("Write the guide", "", True)
        self.host.prs[1]["state"] = "closed"
        r.fetch(force=True)
        self.assertIsNone(r.pr)
        self.assertTrue(r.current_branch().startswith("docs/ann-"))

    # ---- the queue: what is in it, what is not, and what can go wrong at each step ----

    def upstream(self, path, text, message="Theirs"):
        """Someone changes main outside this server."""
        w = os.path.join(self.tmp.name, "other")
        if not os.path.isdir(w):
            git("clone", "-q", self.bare, w)
        git("pull", "-q", "origin", "main", cwd=w)
        with open(os.path.join(w, path), "wb") as f:
            f.write(text)
        git("add", "-A", cwd=w)
        git("commit", "-q", "-m", message, cwd=w)
        git("push", "-q", "origin", "HEAD:refs/heads/main", cwd=w)

    def trips(self, c, during=None):
        """Publish; every trip to the host with whether the queue was held. `during`: {trip: what
        happens just before it, once}."""
        lock, out, during = self.app.gitsvc.publish_lock, [], dict(during or {})
        get, send, run = self.host.get, self.host.send, self.app.git.run
        adapter = self.app.auth.adapter

        def trip(what):
            out.append((what, lock._depth > 0))
            during.pop(what, lambda: None)()

        def name(method, url):
            path = url.split("?")[0]
            return method + " " + ("merge" if path.endswith("/merge") else "pulls" if path.endswith("/pulls") else "pull" if "/pulls/" in path else "access")

        def g(url, headers):
            trip(name("GET", url))
            return get(url, headers)

        def s(method, url, headers, data):
            trip(name(method, url))
            return send(method, url, headers, data)

        def r(args, **kw):
            if args[0] == "push":
                trip("delete" if "--delete" in args else "push")
            elif args[0] == "fetch" and kw.get("git_dir") == self.cfg.mirror_dir:
                trip("fetch")
            return run(args, **kw)

        with mock.patch.object(adapter, "get", g), mock.patch.object(adapter, "send", s), mock.patch.object(self.app.git, "run", r), \
                mock.patch.object(adapter, "sleep", lambda s: trip("sleep")):
            st, _, body = c.post("/api/git/publish", {"title": "T"})
        return st, body, out

    def test_only_landing_is_in_the_queue(self):
        c = self.login()
        self.draft(c)
        ev = EventReader(self.run_.port, c.cookie)
        ev.next("status")
        st, body, trips = self.trips(c)
        ev.close()
        self.assertEqual(st, 200, body)
        self.assertFalse(body["kept_draft"], "nothing was typed meanwhile")
        self.assertEqual(trips, [("GET access", False), ("GET access", False), ("fetch", False), ("push", False), ("GET pulls", False), ("POST pulls", False),
                                 ("PUT merge", True), ("delete", False), ("fetch", False)])

    def test_in_the_queue_after_someone_else_published(self):
        c = self.login()
        r = self.draft(c)

        def other_publish():  # one that was ahead in the queue lands
            self.upstream("theirs.md", b"# Theirs\n")
            self.app.mirror.landed = self.app.mirror.started

        st, body, trips = self.trips(c, {"POST pulls": other_publish})
        self.assertEqual(st, 200, body)
        self.assertEqual([t for t, queued in trips if queued], ["fetch", "push", "PUT merge"])
        self.assertEqual(show(self.bare, "main", "theirs.md"), "# Theirs")
        self.assertEqual(show(self.bare, "main", "guide.md"), "# Guide\n\nHello.")
        self.assertEqual((r.current_branch(), r.status()["behind"], len(self.host.prs)), ("main", 0, 1))

    def test_main_moving_at_any_step_is_merged_in(self):
        c = self.login()
        for i, step in enumerate(("push", "GET pulls", "POST pulls", "PUT merge", "delete", "GET access")):
            self.draft(c, f"mine-{i}.md", b"# Mine\n")
            st, body, _ = self.trips(c, {step: lambda: self.upstream(f"theirs-{i}.md", b"# Theirs\n")})
            self.assertEqual((st, body.get("published")), (200, True), (step, body))
            files = git("--git-dir", self.bare, "ls-tree", "--name-only", "main").splitlines()
            for f in (f"mine-{i}.md", f"theirs-{i}.md"):
                self.assertIn(f, files, step)
            self.assertEqual(body["status"]["branch"], "main", step)

    def test_a_conflict_that_comes_up_in_the_queue(self):
        c = self.login()
        r = self.draft(c)
        st, body, _ = self.trips(c, {"PUT merge": lambda: self.upstream("guide.md", b"# Guide\n\nOther.\n")})
        self.assertEqual((st, body["conflicts"], body["publishing"]), (409, ["guide.md"], True), body)
        self.assertEqual(open(os.path.join(r.work, "guide.md")).read(), "# Guide\n\nHello.\n")
        self.assertTrue(self.app.gitsvc.publish_lock.acquire(blocking=False), "the queue goes on")
        self.app.gitsvc.publish_lock.release()
        st, _, body = c.post("/api/git/resolve", {"ours": body["ours"], "theirs": body["theirs"], "choices": {"guide.md": {"content": "# Both\n"}}})
        self.assertEqual(st, 200, body)
        st, body, _ = self.trips(c)
        self.assertEqual((st, body["published"], len(self.host.prs)), (200, True, 1), "through the same pull request")
        self.assertEqual(show(self.bare, "main", "guide.md"), "# Both")

    def test_typing_at_any_step_is_never_lost(self):
        c = self.login()
        for step in ("GET access", "fetch", "push", "GET pulls", "POST pulls", "PUT merge", "delete"):
            self.draft(c, "guide.md", f"# Guide\n\nBefore {step}.\n".encode())
            typed = f"# Guide\n\nTyped at {step}.\n"
            st, body, _ = self.trips(c, {step: lambda: put(c, "guide.md", typed.encode())})
            self.assertEqual((st, body.get("published")), (200, True), (step, body))
            r = self.app.gitsvc.repo("github-1")
            self.assertEqual(open(os.path.join(r.work, "guide.md")).read(), typed, step)
            on_main = show(self.bare, "main", "guide.md") + "\n" == typed
            self.assertNotEqual(on_main, body["kept_draft"], f"{step}: either published or said to be kept")
            if body["kept_draft"]:
                st, body, _ = self.trips(c)
                self.assertEqual((st, body["published"], body["kept_draft"]), (200, True, False), step)
                self.assertEqual(show(self.bare, "main", "guide.md") + "\n", typed, step)

    def test_a_failure_at_any_step_leaves_a_draft_to_publish_again(self):
        c = self.login()

        def down():
            raise HostError("down")

        def git_down():
            raise GitError("push", "fatal: unable to access: connection reset")

        for step in ("fetch", "push", "GET pulls", "POST pulls", "PUT merge"):
            r = self.draft(c, "guide.md", f"# Guide\n\n{step}\n".encode())
            st, body, _ = self.trips(c, {step: git_down if step in ("fetch", "push") else down})
            self.assertGreaterEqual(st, 400, step)
            self.assertFalse(r.busy.locked() or self.app.gitsvc.publish_lock._depth, step)
            self.assertFalse(r._landing)
            self.assertEqual(open(os.path.join(r.work, "guide.md")).read(), f"# Guide\n\n{step}\n")
            st, body, _ = self.trips(c)
            self.assertEqual((st, body["published"], body["kept_draft"]), (200, True, False), (step, body))
        self.assertEqual([p["state"] for p in self.host.prs.values()], ["closed"] * len(self.host.prs), "none left open")

    def test_the_host_out_of_reach_right_after_the_merge(self):
        c = self.login()
        r = self.draft(c)

        def git_down():
            raise GitError("fetch", "fatal: unable to access: connection reset")

        real, n = self.app.git.run, []

        def run(args, **kw):
            if args[0] == "fetch" and kw.get("git_dir") == self.cfg.mirror_dir:
                n.append(1)
                if len(n) == 2:
                    git_down()
            return real(args, **kw)

        with mock.patch.object(self.app.git, "run", run):
            st, _, body = c.post("/api/git/publish", {"title": "T"})
        self.assertEqual((st, body["published"]), (200, True), body)
        self.assertTrue(os.path.exists(os.path.join(r.work, "guide.md")), "the page does not disappear")
        r.fetch(force=True)
        self.assertEqual((r.current_branch(), r.pr), ("main", None), "the next fetch finishes it")
        self.assertTrue(os.path.exists(os.path.join(r.work, "guide.md")))

    def test_a_host_slow_to_notice_the_push(self):
        c = self.login()
        self.draft(c)
        real, stale = self.host._sha, []

        def sha(branch):  # what the pull request has: the old commit, for a while
            if stale and branch != "main":
                return stale.pop()
            return real(branch)

        def other():
            self.upstream("theirs.md", b"# T\n")
            self.app.mirror.landed = self.app.mirror.started

        self.host._sha = sha
        st, body, trips = self.trips(c, {"POST pulls": other, "PUT merge": lambda: stale.extend(["0" * 40] * 3)})
        self.assertEqual((st, body.get("published")), (200, True), body)
        self.assertEqual([t for t, q in trips if q], ["fetch", "push", "PUT merge", "GET pull", "sleep", "GET pull", "sleep", "GET pull", "PUT merge"])

    def test_registration_through_a_pull_request_when_main_is_protected(self):
        mirror = self.app.mirror
        real = mirror.git.run

        def protected(args, **kw):
            if args[:1] == ["push"] and args[-1].endswith(":refs/heads/main"):
                return subprocess.CompletedProcess(args, 1, b"", b"remote: error: GH006: Protected branch update failed for refs/heads/main.\n")
            return real(args, **kw)

        with mock.patch.object(mirror.git, "run", protected):
            self.host.require_review = True
            c = self.run_.client()
            _, _, body = c.post("/api/login/token", {"token": "tok-ann-1"})
            st, _, body = c.post("/api/register/token", {"ticket": body["ticket"], "name": "Ann", "email": "ann@example.com"})
            self.assertEqual(st, 409, body)
            self.assertIn("pull request that adds you was opened", body["error"])
            self.assertNotIn("users.json", git("--git-dir", self.bare, "ls-tree", "-r", "--name-only", "main"))
            waiting = self.host.prs[1]["head"]  # its pull request stays open on the host
            self.host.require_review = False
            self.host.prs.clear()
            c = self.login()
        self.assertIn('"login": "ann"', show(self.bare, "main", ".docs-editor/users.json"))
        self.assertEqual(c.get("/api/session")[2]["user"]["role"], "editor")
        self.assertEqual([b for b in branches(self.bare) if b != waiting], ["main"], "the merged one is deleted")


class SharedFetchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir()
        self.run_ = Running(make_config(self.tmp.name)).__enter__()
        self.m = self.run_.app.mirror

    def tearDown(self):
        self.run_.__exit__()
        self.tmp.cleanup()

    def fetches(self, fail_first=False):
        """Five ask while a fetch runs: (how many fetches there were, how many of the five failed)."""
        started, go, n, failed = threading.Event(), threading.Event(), [], []
        real = self.m.git.run

        def run(args, **kw):
            if args[0] == "fetch":
                n.append(1)
                if len(n) == 1:
                    started.set()
                    go.wait(20)
                elif fail_first and len(n) == 2:
                    raise GitError("fetch", "fatal: no")
            return real(args, **kw)

        def ask():
            try:
                self.m.refresh(force=True)
            except GitError:
                failed.append(1)

        with mock.patch.object(self.m.git, "run", run):
            ts = [threading.Thread(target=ask)]
            ts[0].start()
            started.wait(20)
            ts += [threading.Thread(target=ask) for _ in range(5)]
            for t in ts[1:]:
                t.start()
            time.sleep(0.3)  # all of them wait
            go.set()
            for t in ts:
                t.join(20)
        return len(n), len(failed)

    def test_those_who_wait_share_the_next_one(self):
        self.assertEqual(self.fetches(), (2, 0), "not the one that ran already: it may have missed what they ask for")

    def test_a_failed_one_is_not_shared(self):
        self.assertEqual(self.fetches(fail_first=True), (3, 1))

    def test_since(self):
        m = self.m
        m.refresh(force=True)
        n = m.started
        m.refresh(force=True, since=n - 1)
        self.assertEqual(m.started, n, "the last one will do")
        m.refresh(force=True, since=n)
        self.assertEqual(m.started, n + 1)
        m.refresh(force=True)
        self.assertEqual(m.started, n + 2, "asked anew: a new one")


class LocalPublishTest(unittest.TestCase):
    setUp, tearDown = test_gitcore.LocalGitTest.setUp, test_gitcore.LocalGitTest.tearDown

    def test_squash_pushed_to_your_remote(self):
        with open(os.path.join(self.checkout, "mine.txt"), "w") as f:
            f.write("mine")
        git("add", "mine.txt", cwd=self.checkout)
        put(self.c, "guide.md", b"# Guide\n")
        r = self.app.gitsvc.repo("local-user")
        r.commit()
        branch = r.current_branch()
        r.backup_push()
        with self.assertRaisesRegex(GitCoreError, "nobody here to ask"):
            r.publish("Add the guide", "", True)
        out = r.publish("Add the guide", "", False)
        self.assertTrue(out["published"])
        self.assertEqual(git("--git-dir", self.remote, "log", "-1", "--format=%s|%an", "main"), "Add the guide|Local Me")
        self.assertEqual(git("--git-dir", self.remote, "show", "--name-only", "--format=", "main"), "guide.md")
        self.assertEqual(git("rev-parse", "main", cwd=self.checkout), git("--git-dir", self.remote, "rev-parse", "main"))
        self.assertEqual(r.current_branch(), "main")
        self.assertEqual(git("branch", "--list", branch, cwd=self.checkout), "")
        self.assertEqual(branches(self.remote), ["main"])
        self.assertIn("A  mine.txt", git("status", "--porcelain", cwd=self.checkout), "your own staged work stays as it was")



class SoloPublishTest(unittest.TestCase):
    """Local mode on a repo with no remote: publishing moves your own main."""

    def setUp(self):
        self.tmp = tempdir()
        self.solo = os.path.join(self.tmp.name, "solo")
        git("init", "-q", "-b", "main", self.solo)
        git("config", "user.name", "Solo", cwd=self.solo)
        git("config", "user.email", "solo@local", cwd=self.solo)
        with open(os.path.join(self.solo, "README.md"), "w") as f:
            f.write("# Solo\n")
        git("add", "-A", cwd=self.solo)
        git("commit", "-q", "-m", "init", cwd=self.solo)
        self.cfg = config.local(self.solo, os.path.join(self.tmp.name, "data"), 0)
        self.run_ = Running(self.cfg).__enter__()
        self.app = self.run_.app
        self.c = self.run_.client()
        self.c.get(f"/launch?t={self.app.auth.new_launch_token()}", raw=True)
        self.c.refresh_csrf()

    tearDown = test_gitcore.LocalGitTest.tearDown

    def test_main_moves(self):
        put(self.c, "a.md", b"# A\n")
        r = self.app.gitsvc.repo("local-user")
        r.commit()
        init = git("rev-parse", "main", cwd=self.solo)
        st, _, pre = self.c.post("/api/git/publish/preview")
        self.assertEqual((st, pre["strategy"], [f["path"] for f in pre["files"]]), (200, "direct", ["a.md"]))
        self.assertTrue(r.publish("Add A", "", False)["published"])
        self.assertEqual(git("rev-parse", "main^", cwd=self.solo), init)
        self.assertEqual(git("log", "-1", "--format=%s|%an", "main", cwd=self.solo), "Add A|Solo")
        self.assertEqual(r.current_branch(), "main")
        self.assertEqual(git("status", "--porcelain", cwd=self.solo), "")

    def test_a_branch_of_your_own(self):
        """The editor commits there and publishes nothing, nor takes anything back."""
        git("switch", "-q", "-c", "feature", cwd=self.solo)
        put(self.c, "README.md", b"# Changed\n")
        st = self.c.get("/api/git/status")[2]
        self.assertEqual((st["own"], st["changed"], st["pending"]), (True, 0, 1))
        self.assertEqual(self.c.get("/api/git/published?path=README.md")[2], {"since": git("rev-parse", "main", cwd=self.solo), "from": "README.md"}, "there too you see what you changed")
        for path, d in (("publish/preview", {}), ("discard", {"path": "README.md"})):
            self.assertEqual(self.c.post("/api/git/" + path, d)[0], 409)
        self.assertEqual(self.c.get("/api/git/status")[2]["pending"], 1, "looking commits nothing there")
        git("switch", "-q", "main", cwd=self.solo)
        self.assertEqual(self.c.get("/api/git/status")[2]["own"], False)
        st, _, out = self.c.post("/api/git/discard", {"path": "README.md"})
        self.assertEqual((st, git("status", "--porcelain", cwd=self.solo)), (200, ""), out)
        self.assertEqual(open(os.path.join(self.solo, "README.md")).read(), "# Solo\n")

    def test_main_changed_outside_the_editor(self):
        put(self.c, "a.md", b"# A\n")
        r = self.app.gitsvc.repo("local-user")
        r.commit()
        branch = r.current_branch()
        git("update-ref", "refs/heads/main", git("commit-tree", "main^{tree}", "-p", "main", "-m", "elsewhere", cwd=self.solo), cwd=self.solo)
        st, _, body = self.c.post("/api/git/publish", {})
        self.assertEqual(st, 409)
        self.assertIn("outside the editor", body["error"])
        self.assertEqual(r.current_branch(), branch)
