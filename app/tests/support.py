"""Test helpers: a running server on a free port, and a small HTTP client with cookies."""

import http.client
import json
import os
import subprocess
import tempfile
import threading
import time

from app.server.app import App
from app.server.config import Config
from app.server.httpserver import Server


def make_config(tmp, **kw) -> Config:
    base = dict(mode="server", bind="127.0.0.1", port=0, data_dir=os.path.join(tmp, "data"), public_hosts=["127.0.0.1"], kind="hosted",
                presence_interval=1)  # the shortest: tests wait for it
    base.update(kw)
    return Config(**base)


class Running:
    """App + Server in a background thread. Use as a context manager."""

    def __init__(self, cfg, get=None, mirror_host=None, send=None):
        os.umask(0o077)
        self.app = App(cfg, get, send)
        if mirror_host:
            self.app.mirror.host = mirror_host
        self.srv = Server((cfg.bind, 0), self.app, None, cfg.max_connections)
        self.port = self.srv.server_address[1]
        self.app.port = self.port
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
        self.srv.server_close()

    def client(self):
        return Client(self.port)


class Client:
    def __init__(self, port):
        self.port = port
        self.cookie = None
        self.csrf = None

    def request(self, method, path, body=None, headers=None, raw=False):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = {"Host": f"127.0.0.1:{self.port}"}
        if method != "GET":
            h.update({"Origin": f"http://127.0.0.1:{self.port}", "X-Docs-Editor": "1", "Content-Type": "application/json"})
        if self.cookie:
            h["Cookie"] = self.cookie
        if self.csrf:
            h["X-CSRF-Token"] = self.csrf
        h.update(headers or {})
        data = body if isinstance(body, bytes) else (json.dumps(body).encode() if body is not None else (b"{}" if method not in ("GET", "HEAD") else None))
        conn.request(method, path, body=data, headers={k: v for k, v in h.items() if v is not None})
        r = conn.getresponse()
        payload = r.read()
        hdrs = {k.lower(): v for k, v in r.getheaders()}
        sc = r.getheader("Set-Cookie")
        if sc:
            pair = sc.split(";")[0]
            self.cookie = None if pair.endswith("=") else pair
        conn.close()
        if raw:
            return r.status, hdrs, payload
        try:
            return r.status, hdrs, json.loads(payload or b"{}")
        except ValueError:
            return r.status, hdrs, payload

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, body=None, **kw):
        return self.request("POST", path, body, **kw)

    def refresh_csrf(self):
        st, _, body = self.get("/api/session")
        self.csrf = body.get("csrf") if st == 200 else None
        return st, body


def bare_repo_with_users(tmp, users_json: bytes | None = None, files: dict | None = None) -> str:
    """A bare repo standing in for a remote host, with an optional users file on main."""
    work = os.path.join(tmp, "seed")
    bare = os.path.join(tmp, "remote", "acme", "docs.git")
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "init", "-q", "-b", "main", work], check=True, env=env)
    for path, content in {**(files or {"README.md": b"# Docs\n"}), **({".docs-editor/users.json": users_json} if users_json else {})}.items():
        full = os.path.join(work, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(content)
    subprocess.run(["git", "-C", work, "add", "-A"], check=True, env=env)
    subprocess.run(["git", "-C", work, "commit", "-q", "-m", "seed"], check=True, env=env)
    os.makedirs(os.path.dirname(bare), exist_ok=True)
    subprocess.run(["git", "clone", "-q", "--bare", work, bare], check=True, env=env)
    return bare


def git_show(bare, path) -> bytes:
    return subprocess.run(["git", "--git-dir", bare, "show", f"main:{path}"], capture_output=True, check=True).stdout


class TempDir(tempfile.TemporaryDirectory):
    def cleanup(self):
        """What a server that was just stopped is still doing may put a file there while it is emptied."""
        for left in range(50, -1, -1):
            try:
                return super().cleanup()
            except OSError:
                if not left:
                    raise
                time.sleep(0.1)


def tempdir():
    return TempDir()
