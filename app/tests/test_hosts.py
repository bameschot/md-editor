import json
import unittest
from urllib.parse import parse_qsl, urlsplit

from app.server.hosts import Azure, BadToken, GitHub, Gitea, GitLab, HostError, NeedsReview, NotMergeable, PullRequest, http_get, web_root


def fake(routes):
    """A stand-in for http_get: routes maps a URL substring to (status, headers, json-able body).
    Records every call so tests can check which headers were sent where."""
    calls = []

    def get(url, headers):
        calls.append((url, headers))
        for key, (status, hdrs, body) in routes.items():
            if key in url:
                return status, hdrs, json.dumps(body).encode()
        return 404, {}, b""

    get.calls = calls
    return get


class GitHubTest(unittest.TestCase):
    UP = "https://github.com/acme/docs.git"
    USER = (200, {"GitHub-Authentication-Token-Expiration": "2099-01-01 13:55:13 UTC"}, {"id": 42, "login": "ann", "name": "Ann"})

    def test_when_a_token_ends(self):
        for header, expires, told in ((None, None, True), ("2099-01-01 13:55:13 UTC", 4070958913, True), ("2099-01-01 15:55:13 +0200", 4070958913, True),
                                      ("2099-01-01T13:55:13Z", 4070958913, True), ("soon", None, False), ("2099-13-45 00:00:00 UTC", None, False)):
            user = (200, {"GitHub-Authentication-Token-Expiration": header} if header else {}, {"id": 42, "login": "ann"})
            for repo in ({"/repos/acme/docs": (200, {}, {"permissions": {"push": True}})}, {}):
                c = GitHub("https://api.github.com", self.UP, fake({"/user": user, **repo})).check("tok")
                self.assertEqual((c.expires, c.expiry_told, c.classic), (expires, told, False), header)
                self.assertEqual(any("no expiry date" in w for w in c.warnings), header is None)

    def test_editor(self):
        g = fake({"/user": self.USER, "/repos/acme/docs": (200, {}, {"permissions": {"push": True, "pull": True}})})
        c = GitHub("https://api.github.com", self.UP, g).check("tok")
        self.assertEqual((c.identity.id, c.identity.login, c.role), ("42", "ann", "editor"))
        self.assertEqual(c.identity.email, "42+ann@users.noreply.github.com")
        self.assertEqual(c.warnings, [])
        for url, headers in g.calls:
            self.assertTrue(url.startswith("https://api.github.com/"), "the token only goes to the configured API")

    def test_viewer_and_no_access(self):
        g = fake({"/user": self.USER, "/repos/acme/docs": (200, {}, {"permissions": {"push": False, "pull": True}})})
        self.assertEqual(GitHub("https://api.github.com", self.UP, g).check("tok").role, "viewer")
        g = fake({"/user": self.USER})
        self.assertIsNone(GitHub("https://api.github.com", self.UP, g).check("tok").role)

    def test_bad_token(self):
        g = fake({"/user": (401, {}, {})})
        with self.assertRaises(BadToken):
            GitHub("https://api.github.com", self.UP, g).check("tok")

    def test_classic_token_warnings(self):
        g = fake({"/user": (200, {"X-OAuth-Scopes": "repo, delete_repo"}, {"id": 42, "login": "ann"}),
                  "/repos/acme/docs": (200, {}, {"permissions": {"push": True}})})
        c = GitHub("https://api.github.com", self.UP, g).check("tok")
        self.assertTrue(c.classic)
        self.assertEqual(len(c.warnings), 3)
        self.assertIn("no expiry date", c.warnings[0])
        self.assertIn("delete_repo", c.warnings[2])

    def test_identity_must_be_numeric(self):
        g = fake({"/user": (200, {}, {"id": "../x", "login": "ann"})})
        with self.assertRaises(HostError):
            GitHub("https://api.github.com", self.UP, g).check("tok")

    def test_hostile_names_are_cleaned(self):
        g = fake({"/user": (200, {}, {"id": 1, "login": "ann", "name": "Ann\u0000\u202e<script>" + "x" * 500}),
                  "/repos/acme/docs": (200, {}, {"permissions": {"pull": True}})})
        c = GitHub("https://api.github.com", self.UP, g).check("tok")
        self.assertNotIn("\0", c.identity.name)
        self.assertLessEqual(len(c.identity.name), 200)


class GitLabTest(unittest.TestCase):
    UP = "https://gitlab.example.com/group/sub/docs.git"

    def run_check(self, project, token={"scopes": ["api"], "expires_at": "2099-01-01"}):
        g = fake({"/user": (200, {}, {"id": 7, "username": "bo", "name": "Bo"}),
                  "/personal_access_tokens/self": (200 if token else 404, {}, token),
                  "/projects/group%2Fsub%2Fdocs": (200, {}, project)})
        return GitLab("https://gitlab.example.com/api/v4", self.UP, g).check("tok")

    def test_when_a_token_ends(self):
        for token, expires, told in (({"expires_at": "2099-01-01"}, 4070908800, True), ({"expires_at": None}, None, True), ({}, None, False), ({"scopes": []}, None, False)):
            c = self.run_check({"permissions": {}, "visibility": "public"}, token)
            self.assertEqual((c.expires, c.expiry_told), (expires, told), token)
            self.assertEqual(len(c.warnings), 1 if told and expires is None else 0)

    def test_levels(self):
        self.assertEqual(self.run_check({"permissions": {"project_access": {"access_level": 30}}}).role, "editor")
        self.assertEqual(self.run_check({"permissions": {"group_access": {"access_level": 20}}}).role, "viewer")
        self.assertIsNone(self.run_check({"permissions": {}, "visibility": "private"}).role)
        self.assertEqual(self.run_check({"permissions": {}, "visibility": "public"}).role, "viewer")
        self.assertEqual(self.run_check({"permissions": {}}).identity.email, "7-bo@users.noreply.gitlab.example.com")


class GiteaTest(unittest.TestCase):
    def test_roles(self):
        g = fake({"/user": (200, {}, {"id": 3, "login": "cy"}), "/repos/team/docs": (200, {}, {"permissions": {"push": True}})})
        a = Gitea("https://git.example.com/api/v1", "https://git.example.com/team/docs.git", g)
        c = a.check("tok")
        self.assertEqual((c.role, a.git_username(c.identity)), ("editor", "cy"))
        self.assertEqual(g.calls[0][1]["Authorization"], "token tok")


class AzureTest(unittest.TestCase):
    UP = "https://dev.azure.com/org/proj/_git/docs"
    WHO = (200, {}, {"authenticatedUser": {"id": "0c9a6a0e-4b2c-4c2a-9a0b-1c2d3e4f5a6b", "descriptor": "Microsoft.IdentityModel.Claims.ClaimsIdentity;t\\di@example.com",
                                           "providerDisplayName": "Di", "properties": {"Account": {"$type": "System.String", "$value": "di@example.com"}}}})

    def test_editor_and_viewer(self):
        repo = (200, {}, {"id": "r1", "project": {"id": "p1"}})
        g = fake({"org/_apis/connectionData": self.WHO, "_apis/git/repositories/docs": repo, "_apis/permissions/": (200, {}, {"value": [True]})})
        c = Azure("https://dev.azure.com", self.UP, g).check("tok")
        self.assertEqual((c.identity.id, c.role), ("0c9a6a0e-4b2c-4c2a-9a0b-1c2d3e4f5a6b", "editor"))
        self.assertEqual((c.identity.name, c.identity.login, c.identity.email), ("Di", "di@example.com", "di@example.com"))
        self.assertTrue(g.calls[0][1]["Authorization"].startswith("Basic "))
        self.assertEqual({urlsplit(u).netloc for u, _ in g.calls}, {"dev.azure.com"}, "the token goes nowhere but to the repository's own host")
        g = fake({"org/_apis/connectionData": self.WHO, "_apis/git/repositories/docs": repo, "_apis/permissions/": (200, {}, {"value": [False]})})
        self.assertEqual(Azure("https://dev.azure.com", self.UP, g).check("tok").role, "viewer")

    def test_sign_in_page_means_bad_token(self):
        g = fake({"org/_apis/connectionData": (203, {}, {})})
        with self.assertRaises(BadToken):
            Azure("https://dev.azure.com", self.UP, g).check("tok")

    def test_nobody_is_not_somebody(self):
        """Where projects are public, Azure DevOps answers people who aren't logged in too."""
        for who in ({"id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "providerDisplayName": "Anonymous"},
                    {"id": "0c9a6a0e-4b2c-4c2a-9a0b-1c2d3e4f5a6b", "descriptor": "System:PublicAccess;aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"},
                    {"id": "0c9a6a0e-4b2c-4c2a-9a0b-1c2d3e4f5a6b", "descriptor": "system:publicaccess;x"}):
            with self.assertRaises(BadToken):
                Azure("https://dev.azure.com", self.UP, fake({"_apis/connectionData": (200, {}, {"authenticatedUser": who})})).check("tok")
        for odd in ({}, {"authenticatedUser": None}, {"authenticatedUser": {"id": "x"}}, {"authenticatedUser": {"id": "-" * 36}},
                    {"authenticatedUser": {"id": "00000000-0000-0000-0000-000000000000"}}):
            with self.assertRaises(HostError):
                Azure("https://dev.azure.com", self.UP, fake({"_apis/connectionData": (200, {}, odd)})).check("tok")

    def test_a_token_that_may_not_ask(self):
        g = fake({"_apis/connectionData": self.WHO, "_apis/git/repositories/docs": (200, {}, {"id": "r1", "project": {"id": "p1"}}), "_apis/permissions/": (401, {}, {})})
        with self.assertRaisesRegex(HostError, "this token ask whether you may push"):
            Azure("https://dev.azure.com", self.UP, g).check("tok")

    def test_url_shape(self):
        with self.assertRaises(HostError):
            Azure("https://dev.azure.com", "https://dev.azure.com/org/proj/docs/x", fake({})).check("tok")

    def test_a_project_with_a_space(self):
        """Its address has %20 in it, which was quoted once more: then the host knows no such project."""
        repo = (200, {}, {"id": "r1", "project": {"id": "p1"}})
        g = fake({"org/_apis/connectionData": self.WHO, "org/Our%20Docs/_apis/git/repositories/the%20docs?": repo, "_apis/permissions/": (200, {}, {"value": [True]})})
        self.assertEqual(Azure("https://dev.azure.com", "https://dev.azure.com/org/Our%20Docs/_git/the%20docs", g).check("tok").role, "editor")


class UnderAPathTest(unittest.TestCase):
    """A GitLab or a Gitea at https://example.com/git: its API's address tells."""

    def test_gitlab(self):
        g = fake({"/gitlab/api/v4/user": (200, {}, {"id": 7, "username": "ann"}), "projects/acme%2Fteam%2Fdocs": (200, {}, {"permissions": {"project_access": {"access_level": 30}}})})
        a = GitLab("https://example.com/gitlab/api/v4", "https://example.com/gitlab/acme/team/docs.git", g)
        self.assertEqual(a.check("tok").role, "editor")
        self.assertTrue(a.token_page(0).startswith("https://example.com/gitlab/-/user_settings/"))

    def test_gitea(self):
        g = fake({"/git/api/v1/user": (200, {}, {"id": 7, "login": "ann"}), "/git/api/v1/repos/acme/docs": (200, {}, {"permissions": {"push": True}})})
        a = Gitea("https://example.com/git/api/v1", "https://example.com/git/acme/docs.git", g)
        self.assertEqual(a.check("tok").role, "editor")
        self.assertEqual(a.token_page(0), "https://example.com/git/user/settings/applications")

    def test_where_it_begins(self):
        for api, up, root in (("https://gitlab.com/api/v4", "https://gitlab.com/a/b/c.git", "https://gitlab.com"),
                              ("https://api.example.com/x/api/v4", "https://example.com/x/a/b", "https://example.com"),  # elsewhere: says nothing
                              ("https://example.com/x/api/v4", "https://example.com/xy/b", "https://example.com"),
                              ("https://example.com/x/api/v4/", "https://example.com/x/a/b", "https://example.com/x")):
            self.assertEqual(web_root(api, up), root)


class TokenPageTest(unittest.TestCase):
    """Where the login page sends somebody without a token."""

    def test_each_host(self):
        gh = GitHub("https://api.github.com", "https://github.com/acme/a-handbook-with-a-long-name.git")
        for days, said in ((0, "90"), (30, "30"), (3650, "366")):
            u = urlsplit(gh.token_page(days))
            q = dict(parse_qsl(u.query))
            self.assertEqual((u.netloc, u.path), ("github.com", "/settings/personal-access-tokens/new"))
            self.assertEqual((q["target_name"], q["expires_in"], q["contents"], q["pull_requests"]), ("acme", said, "write", "write"))
            self.assertLessEqual(len(q["name"]), 40)
        self.assertEqual(GitLab("https://gl.test/api/v4", "https://gl.test/a/b/c").token_page(0),
                         "https://gl.test/-/user_settings/personal_access_tokens?name=Docs%20editor&scopes=api%2Cwrite_repository")
        self.assertEqual(Gitea("https://codeberg.org/api/v1", "https://codeberg.org/a/b").token_page(0), "https://codeberg.org/user/settings/applications")
        self.assertEqual(Azure("https://dev.azure.com", "https://dev.azure.com/org/Our%20Docs/_git/x").token_page(0), "https://dev.azure.com/org/_usersSettings/tokens")


def sender(answers):
    """A stand-in for http_send: answers maps (method, URL substring) to (status, json-able body)."""
    sent = []

    def send(method, url, headers, data):
        sent.append((method, url, headers, data))
        for (m, key), (status, body) in answers.items():
            if m == method and key in url:
                return status, {}, json.dumps(body).encode()
        return 404, {}, b""

    send.sent = sent
    return send


class PullRequestTest(unittest.TestCase):
    """The pull request calls per host: what is sent where, and how refusals are told apart."""

    def test_github(self):
        pr = {"number": 7, "html_url": "https://github.com/acme/docs/pull/7", "state": "open", "head": {"sha": "abc"}}
        g = fake({"/pulls?": (200, {}, [pr])})
        s = sender({("POST", "/pulls"): (201, pr), ("PUT", "/pulls/7/merge"): (200, {"merged": True})})
        a = GitHub("https://api.github.com", "https://github.com/acme/docs.git", g, s)
        found = a.find_pr("tok", "docs/ann/x", "main")
        self.assertEqual((found.number, found.url, found.state, found.head), ("7", "https://github.com/acme/docs/pull/7", "open", "abc"))
        self.assertIn("head=acme%3Adocs%2Fann%2Fx", g.calls[0][0])
        a.create_pr("tok", "docs/ann/x", "main", "T", "B")
        a.merge_pr("tok", found, "T", "M", "abc")
        self.assertEqual(s.sent[1][3], {"merge_method": "squash", "commit_title": "T", "commit_message": "M", "sha": "abc"})
        self.assertTrue(all(url.startswith("https://api.github.com/repos/acme/docs/") for _, url, _, _ in s.sent))
        for status, msg, exc in ((405, "At least 1 approving review is required", NeedsReview), (405, "Pull Request is not mergeable", NotMergeable),
                                 (409, "Head branch was modified", NotMergeable), (403, "Resource not accessible", NeedsReview)):
            a.send = sender({("PUT", "/merge"): (status, {"message": msg})})
            with self.assertRaises(exc, msg=msg):
                a.merge_pr("tok", found, "T", "M", "abc")

    def test_links_only_to_the_upstreams_host(self):
        a = GitHub("https://api.github.com", "https://github.com/acme/docs.git", fake({}))
        self.assertEqual(a._web("https://github.com/acme/docs/pull/1"), "https://github.com/acme/docs/pull/1")
        for bad in ("javascript:alert(1)", "http://github.com/acme/docs/pull/1", "https://evil.example/pull/1", "https://x@github.com/a", None, 5):
            self.assertEqual(a._web(bad), "", bad)

    def test_gitlab(self):
        mr = {"iid": 4, "web_url": "https://gitlab.example.com/team/docs/-/merge_requests/4", "state": "opened", "sha": "abc"}
        looks = iter([{"detailed_merge_status": "checking"}, {"detailed_merge_status": "mergeable"}])
        g = fake({"merge_requests?": (200, {}, [mr])})
        a = GitLab("https://gitlab.example.com/api/v4", "https://gitlab.example.com/team/docs.git", g)
        a.get = lambda url, h: (200, {}, json.dumps(next(looks)).encode()) if url.endswith("/merge_requests/4") else g(url, h)
        a.sleep = lambda s: None
        a.send = sender({("PUT", "/merge_requests/4/merge"): (200, {"state": "merged"})})
        found = a.find_pr("tok", "docs/ann/x", "main")
        self.assertEqual((found.number, found.state), ("4", "open"))
        self.assertIn("/projects/team%2Fdocs/merge_requests?state=opened&source_branch=docs%2Fann%2Fx", g.calls[0][0])
        a.merge_pr("tok", found, "T", "M", "abc")
        self.assertEqual(a.send.sent[0][3], {"squash": True, "squash_commit_message": "T\n\nM", "should_remove_source_branch": True, "sha": "abc"})
        a.get = lambda url, h: (200, {}, b'{"detailed_merge_status": "mergeable", "id": 7, "username": "ann", "permissions": {}}')
        for status, exc in ((405, NeedsReview), (406, NotMergeable), (401, NeedsReview)):
            a.send = sender({("PUT", "/merge"): (status, {"message": "x"})})
            with self.assertRaises(exc, msg=status):
                a.merge_pr("tok", found, "T", "M", "abc")
        # The same answer, once the token is over.
        a.get = lambda url, h: (200, {}, b'{"detailed_merge_status": "mergeable"}') if "/merge_requests/" in url else (401, {}, b"")
        with self.assertRaises(BadToken):
            a.merge_pr("tok", found, "T", "M", "abc")

    def test_gitea(self):
        mine = {"number": 3, "html_url": "https://git.example.com/team/docs/pulls/3", "state": "open", "head": {"ref": "docs/ann/x", "sha": "abc"}, "base": {"ref": "main"}}
        other = {**mine, "number": 2, "head": {"ref": "docs/bo/x"}}
        g = fake({"/pulls?state=open&limit=50&page=1": (200, {}, [other, mine])})
        s = sender({("POST", "/pulls/3/merge"): (200, {})})
        a = Gitea("https://git.example.com/api/v1", "https://git.example.com/team/docs.git", g, s)
        found = a.find_pr("tok", "docs/ann/x", "main")
        self.assertEqual(found.number, "3")
        a.merge_pr("tok", found, "T", "M", "abc")
        self.assertEqual(s.sent[0][3], {"Do": "squash", "MergeTitleField": "T", "MergeMessageField": "M", "head_commit_id": "abc", "delete_branch_after_merge": True})
        self.assertEqual(s.sent[0][2]["Authorization"], "token tok")

    def test_azure(self):
        up = "https://dev.azure.com/org/proj/_git/docs"
        g = fake({"pullrequests?searchCriteria": (200, {}, {"value": [{"pullRequestId": 9, "status": "active", "lastMergeSourceCommit": {"commitId": "abc"}}]}),
                  "pullrequests/9?": (200, {}, {"pullRequestId": 9, "status": "completed"})})
        s = sender({("PATCH", "pullrequests/9"): (200, {"pullRequestId": 9, "status": "active"})})
        a = Azure("https://dev.azure.com", up, g, s)
        a.sleep = lambda s: None
        found = a.find_pr("tok", "docs/ann/x", "main")
        self.assertEqual((found.number, found.url, found.head), ("9", "https://dev.azure.com/org/proj/_git/docs/pullrequest/9", "abc"))
        self.assertIn("searchCriteria.sourceRefName=refs%2Fheads%2Fdocs%2Fann%2Fx", g.calls[0][0])
        a.merge_pr("tok", found, "T", "M", "abc")
        body = s.sent[0][3]
        self.assertEqual((body["status"], body["completionOptions"]["mergeStrategy"], body["lastMergeSourceCommit"]["commitId"]), ("completed", "squash", "abc"))
        a.get = fake({"pullrequests/9?": (200, {}, {"pullRequestId": 9, "status": "active", "mergeStatus": "rejectedByPolicy"})})
        with self.assertRaises(NeedsReview):
            a.merge_pr("tok", found, "T", "M", "abc")
        a.get = fake({"pullrequests/9?": (200, {}, {"pullRequestId": 9, "status": "active", "mergeStatus": "conflicts"})})
        with self.assertRaises(NotMergeable):
            a.merge_pr("tok", found, "T", "M", "abc")

    def test_without_a_sender_nothing_is_sent(self):
        a = GitHub("https://api.github.com", "https://github.com/acme/docs.git", fake({}))
        with self.assertRaises(HostError):
            a.create_pr("tok", "b", "main", "T", "B")


class RedirectTest(unittest.TestCase):
    def test_unreachable_host_is_a_host_error(self):
        with self.assertRaises(HostError):
            http_get("https://127.0.0.1:1/user", {"Authorization": "Bearer x"})


if __name__ == "__main__":
    unittest.main()
