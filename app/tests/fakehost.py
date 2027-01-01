"""A git host's login for tests: its two OAuth addresses over real HTTP, as strict as the real ones, and
its API for the tokens it gave out.

It is at http://localhost:<port> while the editor is at http://127.0.0.1:<port>: two sites for a browser,
so cookies behave as they do between the editor and github.com."""

import base64
import hashlib
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

from app.server import util

SECRET = "the-client-secret"
AZURE_SCOPE = "499b84ac-1321-427f-aa17-267ca6975798/.default offline_access"
PAGE = b"""<!doctype html><title>Host</title><h1>Authorize docs editor?</h1><p><a id="yes" href="%s">Authorize</a> <a id="no" href="%s">Cancel</a>"""


class FakeHost:
    LASTS = 3600

    def __init__(self, kind="github", client_id="the-client", tenant="contoso.example"):
        self.kind, self.client_id, self.tenant = kind, client_id, tenant
        self.user = (1, "ann")  # who is signed in there, in every browser
        self.roles = {1: "editor", 2: "viewer", 3: None, 4: "editor"}
        self.people = {}  # access token -> (id, login, role), as the fake APIs read it
        self.codes, self.refreshes = {}, {}
        self.redirects = set()  # registered
        self.chosen = None  # who they pick when they are asked which account (prompt=select_account)
        self.ask = False  # show a page with a button, as on a first login
        self.down = False  # the token address answers 503
        self.refuse = ""  # the error it answers to a refresh
        self.during = lambda: None  # what happens while it answers a refresh
        self.seen, self.forms, self.revoked = [], [], []
        host = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, status, body=b"", ctype="text/html", **headers):
                self.send_response(status)
                for k, v in {"Content-Type": ctype, "Content-Length": str(len(body)), **headers}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                url = urlsplit(self.path)
                if url.path == "/favicon.ico":
                    return self.answer(204)
                q = {k: v[0] for k, v in parse_qs(url.query).items()}
                host.seen.append((url.path, q))
                try:
                    yes, no = host.authorize(url.path, q)
                except AssertionError as e:
                    return self.answer(400, f"host: {e}".encode())
                if host.ask:
                    return self.answer(200, PAGE % (yes.replace("&", "&amp;").encode(), no.replace("&", "&amp;").encode()))
                self.answer(302, Location=yes)

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"])).decode()
                if self.headers["Content-Type"] != "application/x-www-form-urlencoded":
                    return self.answer(415)
                status, d = host.token(urlsplit(self.path).path, {k: v[0] for k, v in parse_qs(body).items()})
                self.answer(status, json.dumps(d).encode(), "application/json")

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.web = f"http://localhost:{self.srv.server_address[1]}" + (f"/{tenant}" if kind == "azure" else "")

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()

    def attach(self, app, port):
        """Have `app`'s logins go to this host."""
        app.auth.provider.web = self.web
        app.auth.provider.send = self.send
        self.redirects.add(f"http://127.0.0.1:{port}/login/callback")

    # ---- its two addresses ----

    def paths(self):
        return {"github": ("/login/oauth/authorize", "/login/oauth/access_token"), "gitea": ("/login/oauth/authorize", "/login/oauth/access_token"),
                "gitlab": ("/oauth/authorize", "/oauth/token"), "azure": (f"/{self.tenant}/oauth2/v2.0/authorize", f"/{self.tenant}/oauth2/v2.0/token")}[self.kind]

    def scope(self):
        return {"github": None, "azure": AZURE_SCOPE, "gitlab": "api write_repository", "gitea": "read:user write:repository"}[self.kind]

    def authorize(self, path, q):
        assert path == self.paths()[0], f"no such page {path}"
        assert q.get("client_id") == self.client_id, "unknown client"
        assert q.get("redirect_uri") in self.redirects, f"redirect_uri_mismatch {q.get('redirect_uri')}"
        assert q.get("response_type") == "code" and q.get("code_challenge_method") == "S256" and len(q.get("code_challenge", "")) == 43, "bad request"
        assert q.get("scope") == self.scope(), f"scope {q.get('scope')}"
        if q.get("prompt") == "select_account" and self.chosen:
            self.user = self.chosen
        code = "code-" + secrets.token_urlsafe(900 if self.kind == "azure" else 15)
        self.codes[code] = (q["code_challenge"], q["redirect_uri"], self.user)
        back = lambda d: q["redirect_uri"] + "?" + urlencode({**d, "state": q["state"]})
        return back({"code": code}), back({"error": "access_denied", "error_description": "The user has denied your application access."})

    def token(self, path, f):
        self.forms.append(f)
        if self.down:
            return 503, {"message": "down for maintenance"}
        bad = 200 if self.kind == "github" else 400
        if path != self.paths()[1]:
            return 404, {}
        if f.get("client_id") != self.client_id or f.get("client_secret") != SECRET:
            return (200, {"error": "incorrect_client_credentials"}) if self.kind == "github" else (401, {"error": "invalid_client", "error_description": "AADSTS7000222: The provided client secret keys are expired.\r\nTrace ID: 1"})
        if self.kind == "azure" and f.get("scope") != AZURE_SCOPE:
            return 400, {"error": "invalid_scope"}
        if f.get("grant_type") == "authorization_code":
            challenge, redirect, user = self.codes.pop(f.get("code"), (None, None, None))
            proof = base64.urlsafe_b64encode(hashlib.sha256(f.get("code_verifier", "").encode()).digest()).rstrip(b"=").decode()
            if not challenge or proof != challenge or f.get("redirect_uri") != redirect:
                return bad, {"error": "bad_verification_code" if self.kind == "github" else "invalid_grant"}
        elif f.get("grant_type") == "refresh_token":
            self.during()
            if self.refuse:
                return bad, {"error": self.refuse, "error_description": "AADSTS50173: The provided grant has expired.\r\nTrace ID: 2"}
            user, old = self.refreshes.pop(f.get("refresh_token"), (None, None))
            if not user:
                return bad, {"error": "bad_refresh_token" if self.kind == "github" else "invalid_grant"}
            if self.kind != "azure":  # Microsoft's go on until their end; elsewhere the old one is over at once
                self.people.pop(old, None)
        else:
            return bad, {"error": "unsupported_grant_type"}
        return 200, self.issue(user)

    def issue(self, user):
        n = secrets.token_urlsafe(24)
        long = base64.urlsafe_b64encode(b'{"iss":"https://sts.example/"}' * 55).decode().rstrip("=")
        access = {"github": f"ghu_{n}", "azure": f"eyJ0eXAiOiJKV1QifQ.{long}.{n}"}.get(self.kind, n)
        refresh = {"github": f"ghr_{n[::-1]}", "azure": "1.AXoA" + n + "r" * 1500}.get(self.kind, n[::-1])
        self.people[access] = (*user, self.roles.get(user[0]))
        self.refreshes[refresh] = (user, access)
        return {"access_token": access, "refresh_token": refresh, "expires_in": self.LASTS, "token_type": "bearer"}

    def send(self, method, url, headers, data=None):
        """Where GitHub is told of a logout."""
        self.revoked.append((method, urlsplit(url).path, base64.b64decode(headers["Authorization"].split()[1]).decode(), data["access_token"]))
        self.people.pop(data["access_token"], None)
        return 204, {}, b""

    # ---- its API (Azure DevOps, GitLab, Gitea; for GitHub: test_server.fake_github) ----

    def get(self, url, headers):
        kind, _, token = headers["Authorization"].partition(" ")
        if kind != "Bearer" or token not in self.people:
            return (203, {}, b"<html>Sign in") if self.kind == "azure" else (401, {}, b"{}")
        uid, login, role = self.people[token]
        path, ok = unquote(urlsplit(url).path), lambda d: (200, {}, json.dumps(d).encode())
        if self.kind == "azure":
            if path.endswith("/_apis/connectionData"):
                return ok({"authenticatedUser": {"id": f"00000000-0000-0000-0000-{uid:012d}", "descriptor": f"Microsoft.IdentityModel.Claims.ClaimsIdentity;{login}",
                                                 "providerDisplayName": login.title(), "properties": {"Account": {"$type": "System.String", "$value": f"{login}@contoso.example"}}}})
            if "/_apis/git/repositories/" in path:
                return ok({"id": "r1", "project": {"id": "p1"}}) if role else (404, {}, b"{}")
            if "/_apis/permissions/" in path:
                return ok({"value": [role == "editor"]})
        if path.endswith("/user"):
            return ok({"id": uid, "username": login, "login": login, "name": login.title()})
        if path.endswith("/personal_access_tokens/self"):
            return 401, {}, b"{}"  # what GitLab says to an OAuth token
        if "/projects/" in path:
            return ok({"permissions": {"project_access": {"access_level": 30 if role == "editor" else 20}}}) if role else (404, {}, b"{}")
        if "/repos/" in path:
            return ok({"permissions": {"push": role == "editor", "pull": True}}) if role else (404, {}, b"{}")
        return 404, {}, b"{}"


def secret_file(folder) -> str:
    path = f"{folder}/client-secret"
    util.atomic_write(path, SECRET.encode() + b"\n")
    return path
