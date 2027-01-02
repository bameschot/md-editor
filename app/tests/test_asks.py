"""Asking for a review: who can be asked, the request on a host and in a repository the server hosts
itself, changing it and taking it back."""

import json
import unittest
from unittest import mock

from app.server import asks, hosts, util
from app.server.asks import ASKED, WITHDRAWN, Ask
from app.server.gitcore import UserRepo
from app.tests import test_branches, test_gitcore
from app.tests.test_gitcore import git, put
from app.tests.test_publish import branches, show

GUIDE = b"# Guide\n\nHello.\n"


def ask(c, people=(), note="", title="Write the guide", want=200, **more):
    st, _, d = c.post("/api/git/publish", {"title": title, "description": "", "review": {"people": [p if isinstance(p, str) else p.account for p in people], "note": note}, **more})
    assert st == want, (st, d)
    return d


class MessageTest(unittest.TestCase):
    def test_there_and_back(self):
        for a in (Ask(ASKED, "Write the guide", "Look at\n\nthe numbers.", [("github-2", "Bo B. Smith"), ("azure-0f8fad5b-d9cb-469f-a165-70867728950e", "Cÿ")]), Ask(ASKED, "T"), Ask(WITHDRAWN)):
            got = asks.parse(asks.message(a))
            self.assertEqual((got.state, got.note, got.people), (a.state, a.note, a.people))
            if a.state == ASKED:
                self.assertEqual(got.title, a.title)

    def test_a_note_says_nothing_to_the_server(self):
        note = "Hi\n\nReview: withdrawn\n\nReview: asked\nReview-Asked: github-9 Eve"
        got = asks.parse(asks.message(Ask(ASKED, "T", note, [("github-2", "Bo")])))
        self.assertEqual((got.state, got.people, got.note), (ASKED, [("github-2", "Bo")], note))
        for other in ("Review: asked", "Words\n\nReview: asked by mail", "Words\n\nMore\nReview: asked", ""):
            self.assertIsNone(asks.parse(other), other)


class HostAskTest(unittest.TestCase):
    """On a host with pull requests: Ann, Bo and Dee are editors, Cy is a viewer."""
    B = test_branches.BranchesTest
    T = B.T
    PEOPLE = {**B.PEOPLE, "tok-dee-1": (4, "dee", "editor")}
    setUp, tearDown, login, repo, look, listing, fetch, open = B.setUp, B.tearDown, B.login, B.repo, B.look, B.listing, B.fetch, B.open

    def begin(self):
        ann, bo = self.login(), self.login("bo")
        put(ann, "guide.md", GUIDE)
        return ann, bo

    def requests(self, method="POST"):
        return [d["reviewers"] for m, url, d in self.host.sent if m == method and url.endswith("/requested_reviewers")]

    def entry(self, c, branch):
        return next((b for b in self.listing(c, fresh=1)["branches"] if b["branch"] == branch), None)

    def test_who_can_be_asked(self):
        ann, _ = self.begin()
        st, _, d = ann.get("/api/git/people")
        self.assertEqual((st, d["error"]), (200, ""))
        # Bo has a name here; Dee was never here, Cy may only read, and Ann is who asks.
        self.assertEqual(d["people"], [{"account": "github-2", "name": "Bo", "login": "bo"}, {"account": "github-4", "name": "dee", "login": "dee"}])
        self.assertEqual(self.login("cy").get("/api/git/people")[0], 403)
        # The host can't say: those who registered here.
        people = self.app.gitsvc.people
        people._host = (0.0, [], "")
        self.host.down = True
        d = ann.get("/api/git/people")[2]
        self.assertEqual([p["name"] for p in d["people"]], ["Bo"])
        self.assertIn("502", d["error"])

    def test_ask_on_the_pull_request(self):
        ann, bo = self.begin()
        d = ask(ann, [bo, "github-4"], "Are the numbers right?")
        self.assertEqual((d["published"], d["review"], d["pr"]["number"]), (False, True, "1"))
        self.assertEqual(d["asked"]["people"], [{"account": "github-2", "name": "Bo", "login": "bo"}, {"account": "github-4", "name": "dee", "login": "dee"}])
        self.assertEqual(d["status"]["asked"]["people"], ["Bo", "dee"])
        pr = self.host.prs[1]
        self.assertEqual(pr["asked"], [2, 4])
        self.assertTrue(pr["body"].startswith("Are the numbers right?\n\nPages:\n"), pr["body"])
        r = self.repo(ann)
        branch = r.current_branch()
        self.assertNotIn("Review:", git("log", "--format=%B", "main..HEAD", cwd=r.work), "the host knows it all")
        self.assertTrue(self.entry(bo, branch)["waiting"])
        self.assertFalse(self.entry(ann, branch)["waiting"])
        # Published: the note was for them, not for main.
        st, _, d = ann.post("/api/git/publish", {"title": "", "description": "", "review": False})
        self.assertTrue(d["published"], d)
        msg = git("--git-dir", self.bare, "log", "-1", "--format=%B", "main")
        self.assertTrue(msg.startswith("Write the guide"))
        self.assertNotIn("numbers", msg)
        self.assertIsNone(d["status"]["asked"])

    def test_change_it(self):
        ann, bo = self.begin()
        ask(ann, [bo], "Is it right?")
        self.host.prs[1]["body"] += "\n\nAdded on the host."
        self.host.prs[1]["asked"].append(9)  # by somebody on the host
        self.host.sent.clear()
        d = ask(ann, ["github-4"], "Is it\n\ncomplete?", title="")
        self.assertEqual([p["name"] for p in d["asked"]["people"]], ["dee"])
        self.assertEqual((self.requests(), self.requests("DELETE"), self.host.prs[1]["asked"]), ([["dee"]], [["bo"]], [9, 4]))
        body = self.host.prs[1]["body"]
        self.assertTrue(body.startswith("Is it\n\ncomplete?\n\nPages:") and body.endswith("Added on the host."), body)
        # The same again: nothing is sent.
        self.host.sent.clear()
        ask(ann, ["github-4"], "Is it\n\ncomplete?", title="")
        self.assertEqual(self.host.sent, [])
        # No note and nobody any more, and then the preview has it.
        ask(ann, title="")
        self.assertTrue(self.host.prs[1]["body"].startswith("Pages:"))
        p = ann.post("/api/git/publish/preview")[2]
        self.assertEqual((p["can_ask"], p["asked"]["people"], p["asked"]["title"], p["pr"]["title"]), (True, [], "Write the guide", "Write the guide"))

    def test_somebody_the_host_refuses(self):
        ann, bo = self.begin()
        dee = self.login("dee")
        for how in ({"wont": {"dee"}}, {"only": 1}):
            with self.subTest(how), mock.patch.multiple(self.host, **how):
                put(ann, "guide.md", GUIDE + repr(how).encode())
                d = ask(ann, [bo, dee], "Look")
                bo_, dee_ = d["asked"]["people"]
                self.assertNotIn("refused", bo_)
                self.assertTrue(dee_["refused"])
                branch = self.repo(ann).current_branch()
                self.assertIn("Review-Asked: github-4 Dee", git("--git-dir", self.bare, "log", "-1", "--format=%B", branch))
                self.assertTrue(self.entry(dee, branch)["waiting"] and self.entry(bo, branch)["waiting"])
            # Later it does, and the branch says so.
            d = ask(ann, [bo, dee], "Look", title="")
            self.assertEqual([p.get("refused") for p in d["asked"]["people"]], [None, None])
            self.assertEqual(set(self.host.prs[max(self.host.prs)]["asked"]), {2, 4})
            self.look()
            self.assertEqual(self.app.gitsvc.branches.asked(git("--git-dir", self.bare, "rev-parse", branch)).people, [])
            self.assertTrue(ann.post("/api/git/publish", {"title": ""})[2]["published"])

    def test_who_is_not_in_the_list(self):
        ann, bo = self.begin()
        for wrong in (["github-3"], ["github-1"], ["github-77"], ["../x"], [5], "github-2", ["github-2"] * 16):
            st, _, d = ann.post("/api/git/publish", {"title": "T", "review": {"people": wrong, "note": ""}})
            self.assertEqual(st, 409, (wrong, d))
        self.assertEqual(ann.post("/api/git/publish", {"title": "T", "review": "yes"})[0], 400)
        self.assertEqual((self.host.prs, self.repo(ann).in_review()), ({}, False))
        self.assertFalse(ann.post("/api/git/publish", {"title": "T", "review": {}})[2]["published"], "never published by mistake")
        ann.post("/api/git/withdraw")
        self.host.prs.clear()
        self.assertEqual((self.host.prs, self.repo(ann).in_review()), ({}, False))
        # Who was asked and is gone from the list can stay in the request.
        ask(ann, [bo])
        del self.host.people["tok-bo-1"]
        self.app.gitsvc.people._host = (0.0, [], "")
        ask(ann, [bo, "github-4"], title="")
        self.assertEqual(self.host.prs[1]["asked"], [2, 4])

    def test_take_it_back(self):
        ann, bo = self.begin()
        self.assertEqual(ann.post("/api/git/withdraw")[0], 409)
        self.host.wont = {"bo"}
        ask(ann, [bo], "Look", description="Why")
        branch = self.repo(ann).current_branch()
        self.open(bo, branch)
        put(ann, "guide.md", GUIDE + b"More.\n")
        st, _, d = ann.post("/api/git/withdraw")
        self.assertEqual((st, d["status"]["pr"], d["status"]["asked"], d["status"]["branch"]), (200, None, None, branch))
        self.assertEqual(self.host.prs[1]["state"], "closed")
        self.assertIsNone(self.entry(bo, branch), "nobody else sees it any more")
        self.assertEqual(self.fetch(self.repo(bo)) and None, None)
        self.assertEqual(self.repo(bo).opened()["kind"], "main")
        # The next one begins with what was written.
        p = ann.post("/api/git/publish/preview")[2]
        self.assertEqual((p["pr"], p["asked"], p["was"]["title"], p["was"]["description"], p["was"]["note"]), (None, None, "Write the guide", "Why", "Look"))
        self.host.wont = set()
        d = ask(ann, [bo], "Again")
        self.assertEqual((d["pr"]["number"], self.host.prs[2]["asked"]), ("2", [2]))
        self.assertTrue(self.entry(bo, branch)["waiting"])

    def test_taken_back_on_the_host_or_too_late(self):
        ann, bo = self.begin()
        ask(ann, [bo], "Look")
        r = self.repo(ann)
        self.host.prs[1]["state"] = "closed"
        self.fetch(r)
        self.assertEqual((r.in_review(), r.publish_preview()["was"]["note"]), (False, "Look"))
        ask(ann, [bo])
        self.host.merge(2)
        st, _, d = ann.post("/api/git/withdraw")
        self.assertEqual((st, d["error"]), (409, "it was published meanwhile"))
        self.assertFalse(r.in_review())

    def test_the_pull_request_stays_when_asking_fails(self):
        ann, bo = self.begin()
        with mock.patch.object(hosts.GitHub, "_ask", side_effect=hosts.HostError("no answer")):
            d = ask(ann, [bo])
        self.assertEqual((d["pr"]["number"], d["asked"]["people"][0]["refused"]), ("1", "no answer"))
        ask(ann, [bo], title="")
        self.assertEqual((len(self.host.prs), self.host.prs[1]["asked"]), (1, [2]))


class HostedAskTest(unittest.TestCase):
    """In a repository this server hosts itself."""
    H = test_gitcore.HostedGitTest
    setUp, tearDown, register, repo = H.setUp, H.tearDown, H.register, H.repo
    listing, open, entry = test_branches.BranchesTest.listing, test_branches.BranchesTest.open, HostAskTest.entry

    def begin(self):
        ann, bo, cy = (self.register(x) for x in ("ann", "bo", "cy"))
        put(ann, "guide.md", GUIDE)
        return ann, bo, cy

    def log(self, branch):
        return git("--git-dir", self.cfg.hosted_repo, "log", "-1", "--format=%an|%B", branch)

    def test_the_whole_way(self):
        ann, bo, cy = self.begin()
        self.assertEqual([p["name"] for p in ann.get("/api/git/people")[2]["people"]], ["Bo", "Cy"])
        r = self.repo(ann)
        r.commit()
        r.backup_push()
        branch = r.current_branch()
        self.assertIsNone(self.entry(bo, branch), "a backup is no request")
        self.open(bo, branch, 404)
        d = ask(ann, [bo], "Is it\n\nright?")
        self.assertEqual((d["review"], d["pr"], [p["name"] for p in d["asked"]["people"]]), (True, None, ["Bo"]))
        self.assertEqual(d["status"]["on"]["title"], "Write the guide")
        self.assertEqual(self.log(branch), f"Ann|Ask for review: Write the guide\n\nIs it\n\nright?\n\nReview: asked\nReview-Asked: {bo.account} Bo")
        self.assertEqual(git("--git-dir", self.cfg.hosted_repo, "diff", "--name-only", f"{branch}^", branch), "")
        b = next(x for x in self.listing(bo)["branches"] if x["branch"] == branch)  # without asking anew
        self.assertEqual((b["kind"], b["title"], b["person"], b["waiting"], b["review"], b["pr"]), ("review", "Write the guide", "Ann", True, True, None))
        self.assertEqual(b["note"], "Is it\n\nright?")
        c = self.entry(cy, branch)
        self.assertEqual((c["waiting"], c["review"]), (False, True))
        home = self.listing(ann)["branches"][0]
        self.assertEqual((home["id"], home["title"], home["review"]), ("", "Write the guide", True))
        self.assertEqual(self.open(bo, branch)["status"]["on"]["note"], "Is it\n\nright?")
        # Now Cy as well; the same again makes no commit.
        ask(ann, [bo, cy], "Both of you", title="")
        was = self.log(branch), git("rev-parse", "HEAD", cwd=r.work)
        ask(ann, [bo, cy], "Both of you", title="")
        self.assertEqual((self.log(branch), git("rev-parse", "HEAD", cwd=r.work)), was)
        self.assertTrue(self.entry(cy, branch)["waiting"])
        self.repo(bo).fetch(force=True)
        self.assertEqual(self.repo(bo).opened()["note"], "Both of you")
        # More is written, and it is still in review.
        put(ann, "guide.md", GUIDE + b"More.\n")
        r.commit()
        r.backup_push()
        self.assertEqual(self.entry(cy, branch)["title"], "Write the guide")
        st, _, d = ann.post("/api/git/publish", {"title": "", "review": False})
        self.assertEqual((st, d["published"], d["status"]["asked"]), (200, True, None), d)
        msg = git("--git-dir", self.cfg.hosted_repo, "log", "-1", "--format=%B", "main")
        self.assertTrue(msg.startswith("Write the guide"), msg)
        self.assertEqual((msg.count("Review"), msg.split("\n")[-1].split(": ")[0]), (1, "Reviewed-Draft"), "no request, only which draft it was")
        self.assertEqual(branches(self.cfg.hosted_repo), ["main"])
        self.repo(bo).fetch(force=True)
        self.assertEqual(self.repo(bo).opened()["kind"], "main")

    def test_take_it_back(self):
        ann, bo, _ = self.begin()
        ask(ann, [bo])
        branch = self.repo(ann).current_branch()
        self.open(bo, branch)
        put(ann, "guide.md", GUIDE + b"More.\n")
        st, _, d = ann.post("/api/git/withdraw")
        self.assertEqual((st, d["status"]["asked"], d["pr"]), (200, None, None), d)
        self.assertNotIn(branch, [b["branch"] for b in self.listing(bo)["branches"]], "at once")
        self.open(self.register("dee"), branch, 404)
        self.assertEqual(show(self.cfg.hosted_repo, branch, "guide.md"), (GUIDE + b"More.").decode(), "still backed up")
        ask(ann, [bo])
        self.assertTrue(self.entry(bo, branch)["waiting"])

    def test_what_is_written_while_it_is_published_is_a_draft_again(self):
        ann, bo, _ = self.begin()
        ask(ann, [bo])
        r, landed = self.repo(ann), UserRepo._landed

        def later(repo, draft, squash):
            put(ann, "guide.md", GUIDE + b"Later.\n")
            return landed(repo, draft, squash)

        with mock.patch.object(UserRepo, "_landed", later):
            d = ann.post("/api/git/publish", {"title": ""})[2]
        self.assertEqual((d["published"], d["kept_draft"], d["status"]["asked"]), (True, True, None))
        r.backup = {}
        self.assertTrue(r.backup_push())
        self.assertIn(r.current_branch(), branches(self.cfg.hosted_repo))
        self.assertIsNone(self.entry(bo, r.current_branch()))

    def test_the_record_is_lost(self):
        ann, bo, _ = self.begin()
        ask(ann, [bo], "Look")
        r = self.repo(ann)
        d = util.read_json(r.state_path)
        d["drafts"][r.current_branch()].pop("asked")
        util.write_json(r.state_path, d)
        again = UserRepo(self.svc, r.account, r.work, False)
        self.assertEqual(again.publish_preview()["asked"]["note"], "Look")
        self.assertTrue(again.in_review())

    def test_somebody_else_pushed_first(self):
        ann, bo, _ = self.begin()
        ask(ann, [bo])
        r = self.repo(ann)
        branch = r.current_branch()
        w = self.tmp.name + "/w"
        git("clone", "-q", "-b", branch, self.cfg.hosted_repo, w)
        for i, act in enumerate((lambda: ask(ann, [bo], "New", title=""), lambda: ann.post("/api/git/withdraw"))):
            git("pull", "-q", cwd=w)
            with open(f"{w}/theirs{i}.md", "w") as f:
                f.write("# T\n")
            git("add", "-A", cwd=w)
            git("commit", "-q", "-m", "Theirs", cwd=w)
            with mock.patch.object(UserRepo, "_bring", side_effect=UserRepo._bring, autospec=True) as brought:
                git("push", "-q", cwd=w)
                act()
            self.assertTrue(brought.called)
            self.assertEqual(show(self.cfg.hosted_repo, branch, f"theirs{i}.md"), "# T")
        self.assertFalse(r.in_review())
        self.assertIsNone(self.entry(bo, branch))


class HostsAskTest(unittest.TestCase):
    """What is sent to each host."""
    PR = hosts.PullRequest("7", "", "open")
    BO, CY = hosts.Person("6", "bo", "Bo"), hosts.Person("8", "cy", "Cy")

    def adapter(self, kind, upstream, api, get, send=lambda *a: (200, {})):
        self.sent = []

        def answer(url, headers):
            for part, body in get.items():
                if part in url:
                    return 200, {}, json.dumps(body).encode()
            return 404, {}, b""

        def post(method, url, headers, data):
            self.sent.append((method, url.removeprefix(api), data))
            st, body = send(method, url, data)
            return st, {}, json.dumps(body).encode()
        return hosts.ADAPTERS[kind](api, upstream, answer, post)

    def test_github(self):
        a = self.adapter("github", "https://github.com/o/r.git", "https://api.github.com", {
            "/collaborators?permission=push&per_page=100&page=1": [{"id": 6, "login": "bo", "type": "User"}, {"id": 9, "login": "robot[bot]", "type": "Bot"}],
            "/pulls/7": {"number": 7, "state": "open", "body": None}},
            lambda m, url, d: (422, {"message": "Not a collaborator"}) if d.get("reviewers") == ["cy"] and m == "POST" else (200 if m == "DELETE" else 201, {"requested_reviewers": [{"id": 6}]}))
        self.assertEqual(a.people("t"), [hosts.Person("6", "bo", "bo")])
        self.assertEqual(a.ask("t", self.PR, [self.BO, self.CY], [self.CY]), {"8": "Not a collaborator"})
        self.assertEqual(self.sent, [("DELETE", "/repos/o/r/pulls/7/requested_reviewers", {"reviewers": ["cy"]}), ("POST", "/repos/o/r/pulls/7/requested_reviewers", {"reviewers": ["bo"]}),
                                     ("POST", "/repos/o/r/pulls/7/requested_reviewers", {"reviewers": ["cy"]})])
        self.sent.clear()
        a.note_pr("t", self.PR, "", "Look")
        a.close_pr("t", self.PR)
        self.assertEqual(self.sent, [("PATCH", "/repos/o/r/pulls/7", {"body": "Look"}), ("PATCH", "/repos/o/r/pulls/7", {"state": "closed"})])

    def test_gitlab(self):
        a = self.adapter("gitlab", "https://gitlab.com/g/p.git", "https://gitlab.com/api/v4", {
            "/members/all?per_page=100&page=1": [{"id": 6, "username": "bo", "name": "Bo", "state": "active", "access_level": 30}, {"id": 5, "username": "gone", "name": "G", "state": "blocked", "access_level": 40},
                                                 {"id": 4, "username": "reader", "name": "R", "state": "active", "access_level": 20}],
            "/merge_requests/7": {"iid": 7, "state": "opened", "description": "Old\r\n\r\nPages", "reviewers": [{"id": 3}, {"id": 8}]}},
            lambda m, url, d: (200, {"reviewers": [{"id": x} for x in d.get("reviewer_ids", [])[:self.most]]}))
        self.most = None
        mr = "/projects/g%2Fp/merge_requests/7"
        self.assertEqual(a.people("t"), [self.BO])
        self.assertEqual(a.ask("t", self.PR, [self.BO], [self.CY]), {})
        self.assertEqual(self.sent.pop(), ("PUT", mr, {"reviewer_ids": [3, 6]}), "whom others asked stays")
        self.most = 1
        self.assertIn("one reviewer", a.ask("t", self.PR, [self.BO], [])["6"])
        self.sent.clear()
        self.assertEqual(a.ask("t", self.PR, [self.CY], []), {})
        self.assertEqual(self.sent, [], "already asked")
        a.note_pr("t", self.PR, "Old", "New\n\nnote")
        a.close_pr("t", self.PR)
        self.assertEqual(self.sent, [("PUT", mr, {"description": "New\n\nnote\n\nPages"}), ("PUT", mr, {"state_event": "close"})])

    def test_gitea(self):
        a = self.adapter("gitea", "https://git.example/o/r.git", "https://git.example/api/v1", {
            "/repos/o/r/reviewers": [{"id": 6, "login": "bo", "full_name": "Bo"}, {"id": 8, "login": "cy", "full_name": ""}], "/pulls/7": {"number": 7, "body": "Pages"}},
            lambda m, url, d: (201, []) if m != "DELETE" else (204, None))
        self.assertEqual(a.people("t"), [self.BO, hosts.Person("8", "cy", "cy")])
        self.assertEqual(a.ask("t", self.PR, [self.BO], [self.CY]), {})
        a.note_pr("t", self.PR, "Gone", "Look")
        a.close_pr("t", self.PR)
        pr = "/repos/o/r/pulls/7"
        self.assertEqual(self.sent, [("DELETE", pr + "/requested_reviewers", {"reviewers": ["cy"]}), ("POST", pr + "/requested_reviewers", {"reviewers": ["bo"]}),
                                     ("PATCH", pr, {"body": "Look\n\nPages"}), ("PATCH", pr, {"state": "closed"})])

    def test_azure(self):
        bo, cy, dee = (hosts.Person(f"{n}" * 8 + "-d9cb-469f-a165-70867728950e", f"{x.lower()}@example.com", x) for n, x in ((6, "Bo"), (7, "Cy"), (8, "Dee")))

        def who(p, **more):
            return {"id": p.id.upper(), "displayName": p.name, "uniqueName": p.login, **more}
        team = {"id": "9" * 8 + "-d9cb-469f-a165-70867728950e", "displayName": "[Docs]\\Team", "isContainer": True}
        a = self.adapter("azure", "https://dev.azure.com/org/pro/_git/re", "https://dev.azure.com", {
            "searchCriteria.status=all": {"value": [{"createdBy": who(bo), "reviewers": [who(cy, vote=10), team]}, {"createdBy": who(cy), "reviewers": None}]},
            "/pullrequests/7?": {"pullRequestId": 7, "description": "Pages", "reviewers": [who(cy, vote=10)]}})
        self.assertEqual(a.people("t"), [bo, cy], "the teams can't be read")
        self.assertEqual(a.ask("t", self.PR, [bo, cy], [dee]), {})
        pr, v = "/org/pro/_apis/git/repositories/re/pullrequests/7", "?api-version=7.1"
        self.assertEqual(self.sent, [("DELETE", f"{pr}/reviewers/{dee.id}{v}", None), ("PUT", f"{pr}/reviewers/{bo.id}{v}", {"id": bo.id, "vote": 0})], "Cy's vote stays")
        self.sent.clear()
        a.note_pr("t", self.PR, "", "x" * 5000)
        a.close_pr("t", self.PR)
        self.assertEqual([(m, u) for m, u, _ in self.sent], [("PATCH", pr + v)] * 2)
        self.assertEqual((len(self.sent[0][2]["description"]), self.sent[1][2]), (4000, {"status": "abandoned"}))

    def test_who_is_in_an_azure_project(self):
        bo, cy, dee = (hosts.Person(f"{n}" * 8 + "-d9cb-469f-a165-70867728950e", f"{x.lower()}@example.com", x) for n, x in ((6, "Bo"), (7, "Cy"), (8, "Dee")))
        who = {p.id: {"id": p.id.upper(), "displayName": p.name, "uniqueName": p.login} for p in (bo, cy, dee)}
        teams, asked = [{"id": "t1", "name": "Docs"}, {"id": "t2", "name": "Ops"}], []
        members = {"t1": [who[bo.id]] * 100 + [who[dee.id]], "t2": [who[bo.id], {**who[cy.id], "isContainer": True}, None]}

        def get(url, headers):
            self.assertIn("Basic ", headers["Authorization"])
            path, _, query = url.removeprefix("https://dev.azure.com/org/").partition("?")
            q = dict(x.split("=") for x in query.split("&"))
            if path.endswith("/pullrequests"):
                found = [{"createdBy": who[cy.id], "reviewers": [who[bo.id]]}]
            elif headers["Authorization"] != a.auth("yes")["Authorization"]:
                return 401, {}, b""
            else:
                asked.append(path)
                rows = teams if path.endswith("/teams") else [{"identity": x, "isTeamAdmin": False} for x in members[path.split("/")[-2]]]
                found = rows[int(q["$skip"]):][:int(q["$top"])]
            return 200, {}, json.dumps({"count": len(found), "value": found}).encode()
        a = hosts.Azure("https://dev.azure.com", "https://dev.azure.com/org/My%20Docs/_git/re", get)
        self.assertEqual(a.people("no"), [cy, bo], "without the permission: those of the pull requests")
        self.assertEqual(a.people("yes"), [bo, dee, cy])
        base = "_apis/projects/My%20Docs/teams"
        self.assertEqual(asked, [base, f"{base}/t1/members", f"{base}/t1/members", f"{base}/t2/members"])
        self.assertEqual(a.people("no"), [bo, dee, cy], "what somebody else's login could read")
        asked.clear()
        teams[:] = [{"id": f"t{i}"} for i in range(1, 90)]
        members.update({f"t{i}": [] for i in range(3, 90)})
        a.people("yes")
        self.assertEqual(len(asked), a.MAX_LOOKS)


if __name__ == "__main__":
    unittest.main()
