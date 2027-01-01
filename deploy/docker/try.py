"""Build the image and try it the way compose.yaml runs it (read-only, no capabilities, its limits), with three
workers: people register and save over HTTPS, and everything is there again in a new container, and
after a backup was made and put back.

    python3 deploy/docker/try.py        # needs docker and openssl; removes what it made
"""

import base64
import http.client
import json
import os
import ssl
import subprocess
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = f"docs-editor-try-{os.getpid()}"
IMAGE = os.environ.get("IMAGE", "docs-editor")
CONFIG = '/config/docs-editor.toml'


def docker(*args, check=True) -> str:
    p = subprocess.run(["docker", *args], capture_output=True, text=True)
    if check and p.returncode:
        raise SystemExit(f"docker {args[0]} failed:\n{p.stdout}{p.stderr}")
    return (p.stdout + p.stderr).strip()


def ask(port, method, path, body=None, who=None):
    c = http.client.HTTPSConnection("127.0.0.1", port, timeout=30, context=ssl._create_unverified_context())
    h = {"Host": "docs.test", "Origin": "https://docs.test", "X-Docs-Editor": "1", "Content-Type": "application/json", **(who or {})}
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    return r.status, r.getheader("Set-Cookie"), r.read()


def volumes(tmp) -> list:
    return ["-v", f"{tmp}/c.toml:{CONFIG}:ro", "-v", f"{tmp}/server.key:/config/server.key:ro", "-v", f"{tmp}/certs:/certs:ro", "-v", f"{tmp}/backups:/backups", "-v", f"{NAME}:/data"]


def admin(*args) -> str:
    return docker("exec", NAME, "python", "-m", "app", "admin", "-c", CONFIG, *args)


def start(tmp) -> int:
    docker("run", "-d", "--name", NAME, "--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
           "--ulimit", "nofile=8192", "--pids-limit", "8192", "--memory", "2g", "--log-driver", "json-file", "--log-opt", "max-size=50m", "--log-opt", "max-file=10",
           "-p", "127.0.0.1::8443", *volumes(tmp), IMAGE)
    end = time.monotonic() + 60
    while (state := docker("inspect", "-f", "{{.State.Health.Status}} {{.State.Running}}", NAME)) != "healthy true":
        if time.monotonic() > end or not state.endswith("true"):
            raise SystemExit(f"it does not get healthy ({state}):\n{docker('logs', NAME)}")
        time.sleep(0.3)
    return int(docker("port", NAME, "8443/tcp").rsplit(":", 1)[1])


def main() -> None:
    if IMAGE == "docs-editor":
        subprocess.run(["docker", "build", "-t", IMAGE, os.path.join(HERE, "..", "..")], check=True)
    with tempfile.TemporaryDirectory() as tmp:
        os.chmod(tmp, 0o755)
        os.mkdir(f"{tmp}/certs")
        os.mkdir(f"{tmp}/backups")
        os.chmod(f"{tmp}/backups", 0o777)  # the container's user writes there
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30", "-subj", "/CN=docs.test",
                        "-keyout", f"{tmp}/certs/privkey.pem", "-out", f"{tmp}/certs/fullchain.pem"], check=True, capture_output=True)
        os.chmod(f"{tmp}/certs/privkey.pem", 0o644)  # a throwaway one, that the container's user can read
        with open(f"{tmp}/server.key", "w") as f:
            f.write(os.urandom(32).hex() + "\n")
        os.chmod(f"{tmp}/server.key", 0o644)  # the same
        with open(os.path.join(HERE, "docs-editor.toml")) as f:
            conf = f.read()
        for a, b in (("docs.example.com", "docs.test"), ("workers = 1", "workers = 3"), ("#key_file", "key_file")):
            assert conf.count(a) == 1, a
            conf = conf.replace(a, b)
        with open(f"{tmp}/c.toml", "w") as f:
            f.write(conf)
        try:
            port = start(tmp)
            people, keys = [], []
            for i in range(6):
                invite = admin("invite").splitlines()[-1]
                st, cookie, data = ask(port, "POST", "/api/register", json.dumps({"invite": invite, "login": f"p{i}", "name": f"P{i}", "email": f"p{i}@example.com", "method": "key"}))
                assert st == 200, data
                who = {"Cookie": cookie.split(";")[0]}
                who["X-CSRF-Token"] = json.loads(ask(port, "GET", "/api/session", who=who)[2])["csrf"]
                people.append(who)
                keys.append(json.loads(data)["access_key"])
            for n in range(5):
                for i, who in enumerate(people):
                    st, _, data = ask(port, "PUT", "/api/fs/file?path=mine.md", f"# Page of {i}, {n}\n".encode(), who)
                    assert st == 200, data
            told = admin("dashboard-password")
            basic = {"Authorization": "Basic " + base64.b64encode(b"admin:" + told.split("password: ")[1].strip().encode()).decode()}
            st, _, data = ask(port, "GET", "/admin/status", who=basic)
            assert st == 200, data
            seen = json.loads(data)
            assert [w["answers"] for w in seen["workers"]] == [True] * 3 and len(seen["editors"]) == 6, seen
            assert ask(port, "GET", "/admin/status")[0] == 401
            t = time.monotonic()
            docker("stop", "-t", "180", NAME)
            print(f"stopped in {time.monotonic() - t:.1f} s with exit code", code := docker("inspect", "-f", "{{.State.ExitCode}}", NAME))
            assert code == "0", docker("logs", NAME)
            docker("rm", NAME)
            port = start(tmp)
            for i, who in enumerate(people):
                st, _, data = ask(port, "GET", "/api/fs/file?path=mine.md", who=who)
                assert (st, data) == (200, f"# Page of {i}, 4\n".encode()), (st, data)
            print(admin("backup", "/backups", "--keep", "3"))
            made, = os.listdir(f"{tmp}/backups")
            assert "is whole: the repository and 6 working copies" in admin("restore", f"/backups/{made}", "--test")
            assert "all is well" in admin("check", "--backups", "/backups")
            log = docker("exec", NAME, "sh", "-c", "for d in /data/users/*/work; do git -C $d -c safe.directory='*' status --porcelain; done; id -u")
            assert log == "10001", f"everything is committed, as its own user: {log}"
            logs = docker("logs", NAME)
            assert "with 3 workers" in logs and "Traceback" not in logs, logs
            # Another change, and then the backup is put back, as compose run does it.
            assert ask(port, "PUT", "/api/fs/file?path=mine.md", b"# Later\n", people[0])[0] == 200
            docker("stop", "-t", "180", NAME)
            docker("rm", NAME)
            print(docker("run", "--rm", "--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL", *volumes(tmp), IMAGE, "admin", "-c", CONFIG, "restore", f"/backups/{made}", "--replace"))
            port = start(tmp)
            assert ask(port, "GET", "/api/session", who=people[0])[0] == 401, "sessions are not in a backup"
            st, cookie, _ = ask(port, "POST", "/api/login/key", json.dumps({"key": keys[0]}))
            assert st == 200
            st, _, data = ask(port, "GET", "/api/fs/file?path=mine.md", who={"Cookie": cookie.split(";")[0]})
            assert (st, data) == (200, b"# Page of 0, 4\n"), (st, data)
            print("the image works: 6 people on 3 workers, all on the dashboard, and all their pages were there in a new container and after putting a backup back")
        finally:
            docker("rm", "-f", NAME, check=False)
            docker("volume", "rm", NAME, check=False)


if __name__ == "__main__":
    main()
