# Running the docs editor

Two ways to run it, from the same code:

- **On your own machine**, for yourself, on a git checkout you already have.
- **On a server**, for a team: over HTTPS, each editor with their own working copy.

Both need Python 3.14 or newer (with `hashlib.scrypt`, which every normal build has) and `git` on the `PATH`. Nothing else is installed: the server uses only Python's standard library. It runs on Linux and macOS; on Windows, use WSL or [Docker](../../docs/getting-started/run-with-docker.md).

## On your own machine

```sh
python3 -m app local ~/path/to/docs-checkout
```

The server binds to `127.0.0.1` only, prints a link that works once, for one minute, and opens it in your browser. That link is the login: nobody else on the machine or the network can use the editor.

| Option | Default | |
|---|---|---|
| `--port N` | a free port | a fixed port, if you want to bookmark it (the link still has to be used once) |
| `--data DIR` | `~/.docs-editor` | where the editor keeps its own state (`DIR/local`: settings, pins, tabs, the session) |
| `--no-browser` | | only print the link |

- The editor works on the checkout's files directly. git runs as you, with your own git config and credentials (SSH keys, credential helper), so pushing works exactly as it does in your terminal.
- It commits only the files it changed; your own uncommitted or staged work is left alone. On `main` its first commit starts a branch `docs/<you>/<date>`. On a branch you checked out yourself, it commits there.
- **Ctrl-C** stops it, after committing whatever was still waiting.
- There is no disk quota and no presence: it's your disk, and you're the only one there.

## On a server

For administrators there is the [setup and operations guide](../../docs/operations/README.md), with a recipe for each way to deploy it. This page is the technical one.

### 1. A user and a folder

Run the server as its own, unprivileged OS user. It refuses to start as root.

```sh
sudo useradd --system --create-home --home-dir /srv/docs-editor docs-editor
sudo -u docs-editor git clone https://github.com/<you>/md-editor.git /srv/docs-editor/app-src
```

Everything the server writes goes into the data folder (`data_dir`), private to that user. Files are 0600 and folders 0700; a data folder found open to others is closed at start-up, with a warning.

### 2. A certificate

The server speaks HTTPS itself (TLS 1.2 or newer). It needs a certificate for the host name people use, and its key:

```sh
sudo install -o docs-editor -m 600 fullchain.pem privkey.pem /srv/docs-editor/certs/
```

A key that other users of the machine can read gets a warning at start-up. A renewed certificate is picked up without a restart: copy the new files over, and the server switches to them within a minute, or at once on `systemctl reload docs-editor` (SIGHUP). Connections already open keep the old one. If the new pair doesn't load, the server logs an error and keeps the one it has. With Let's Encrypt, a deploy hook copies the files and runs the reload.

The default port is 8443, so the server never needs root. To serve on 443, forward it, for example with nftables:

```sh
nft add table ip nat
nft add chain ip nat prerouting '{ type nat hook prerouting priority -100; }'
nft add rule ip nat prerouting tcp dport 443 redirect to :8443
```

When the server is reached on 443 like this, put the plain host name in `public_hosts`. If people use an explicit port, add `host:port` too.

### Or behind a reverse proxy

If you already run nginx, Caddy or a load balancer for HTTPS, let it serve the editor. The server then speaks plain HTTP to the proxy only:

```toml
[server]
bind = "127.0.0.1"          # or the address the proxy reaches it on
port = 8443
public_hosts = ["docs.example.com"]
proxy = true
trusted_proxies = ["127.0.0.1"]   # the proxy's addresses or networks, like "10.0.0.0/8"
# tls_cert / tls_key: only if the proxy talks HTTPS to the server too
```

- Only the `trusted_proxies` may connect; anyone else gets 403 (except `/healthz`).
- The proxy must pass on HTTPS requests only, with `X-Forwarded-Proto: https`; anything else is refused. Redirect plain HTTP to HTTPS in the proxy.
- The client is the last address in `X-Forwarded-For` that isn't a trusted proxy: that's what the logs show and what the login limit counts. Addresses a client put in front of it are ignored.
- The proxy must pass the `Host` header on unchanged, and allow requests of 25 MB (pictures).
- Event streams need buffering off and a long read timeout. The server already sends `X-Accel-Buffering: no`.
- The browser still sees HTTPS, so the cookie stays `__Host-` and `Secure`, and HSTS stays on.

nginx:

```nginx
server {
    listen 443 ssl;
    server_name docs.example.com;
    ssl_certificate     /etc/letsencrypt/live/docs.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/docs.example.com/privkey.pem;
    client_max_body_size 25m;

    location / {
        proxy_pass http://127.0.0.1:8443;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;   # replaces what the client sent
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;
        proxy_read_timeout 1h;
    }
}
server {
    listen 80;
    server_name docs.example.com;
    return 301 https://$host$request_uri;
}
```

Caddy (it gets the certificate itself, and redirects HTTP):

```text
docs.example.com {
    request_body {
        max_size 25MB
    }
    reverse_proxy 127.0.0.1:8443 {
        flush_interval -1
    }
}
```

### 3. The configuration

Start from [config.example.toml](config.example.toml). Relative paths are resolved from the config file's folder.

Check a configuration before using it:

```sh
python3 -m app check-config -c /srv/docs-editor/docs-editor.toml
```

It says what the file means (where the server listens, which repository, where a login's token is checked) or lists every mistake. The server refuses to start with any of them:

- a section or setting it doesn't know, usually a typo (`[upstrem]`, `open_registraton`), with the name it probably meant;
- a value of the wrong type: `true`/`false` and numbers go without quotes, so `open_registration = "false"` is refused rather than read as on;
- a number out of range (a port above 65535, `session_idle_hours = 0`, fewer than 16 connections);
- a certificate or key file that isn't there or can't be read, a `public_hosts` entry that is a URL rather than a host name, `url` or `api` set for a `hosted` repository.

| Setting | Default | |
|---|---|---|
| `server.public_hosts` | (required) | the host names people reach the server by; any other `Host` header is refused (DNS rebinding) |
| `server.tls_cert`, `server.tls_key` | (required without a proxy) | the certificate chain and its key; picked up again when they change |
| `server.bind`, `server.port` | `0.0.0.0`, `8443` | where to listen: an IPv4 or IPv6 address (`::` is IPv6 and, where the system allows, IPv4 too) |
| `server.proxy`, `server.trusted_proxies` | `false`, `[]` | behind a reverse proxy that serves HTTPS: see [Or behind a reverse proxy](#or-behind-a-reverse-proxy) |
| `server.data_dir` | `data` | everything the server keeps (see [Backups](#backups)) |
| `server.key_file` | in `data_dir` | the server key in a file of its own, apart from the data: see [token-store.md](security/token-store.md) |
| `server.quota_mb` | `500` | disk room per editor: their working copy, its own git objects, their trash; `0` turns it off (see [Limits](#limits)) |
| `server.session_idle_hours`, `server.session_max_days` | `24`, `7` | a session ends after this long unused, or this long after login |
| `server.publish_login_hours` | `72` | publishing asks for a new login when the last one is longer ago; `0`: never |
| `server.max_connections` | `2000` | requests in progress at once; more are dropped. Event streams of open pages have as many slots apart from these, and idle kept-alive connections close after 5 s |
| `server.workers` | `1` | processes that share the work, for more people typing at once than one can handle (1 to 32); `max_connections` is divided between them: see [Several workers](#several-workers) |
| `server.max_body` | 1 MiB | request size for everything but saving pages (5 MiB) and pictures (20 MiB) |
| `server.commit_interval` | `600` | an editor's changes are committed this many seconds after the first of them (10 to 600); saving doesn't wait for it |
| `server.presence_interval` | `10` | seconds between updates about who else has which page open (1 to 60) |
| `server.open_registration` | `false` | server-hosted repos only: register without an invite code. Anyone who can reach the server becomes an editor |
| `upstream.kind` | `hosted` | `github`, `gitlab`, `gitea`, `azure`, or `hosted` (a bare repo in `data/repos/docs.git`) |
| `upstream.url` | | the repo's https URL (token hosts) |
| `upstream.api` | from `url` | the host's API, where logins' tokens are sent; by default on the repository's own host (`/api/v3` for GitHub Enterprise Server) |
| `upstream.branch` | `main` | the published branch |
| `upstream.fetch_interval` | `300` | seconds between fetches while someone has the editor open (30 at least) |
| `upstream.token_max_days`, `upstream.classic_tokens` | `0`, `true` | which tokens are taken at login: only ones that expire within this many days (GitHub, GitLab; `0`: any), and whether GitHub's classic ones are |
| `login.methods`, `login.client_id`, `login.client_secret_file`, `login.client_secret_expires`, `login.tenant`, `login.scope` | | logging in at the git host instead of pasting a token: see [Log in at the git host](../../docs/operations/login-at-the-host.md) |
| `site.templates` | `templates` | the repo folder holding page templates |
| `log.level`, `log.format` | `info`, `text` | `debug`, `info`, `warning` or `error`; `text`, or `json` (one object per line, for log collectors) |

The API address comes from this file only, never from a request, so users can't point the server at other machines.

### 4. Start it

```sh
python3 -m app serve -c /srv/docs-editor/docs-editor.toml
```

To run it in a container, there is a `Dockerfile` at the repository's top, and a compose file in `deploy/docker/`: see [Run it with Docker](../../docs/getting-started/run-with-docker.md).

As a systemd service, start from [`deploy/systemd/docs-editor.service`](../../deploy/systemd/docs-editor.service): a hardened unit, with a comment for each setting that needs one. The same text is in [Operating it safely](../../docs/security/operating-safely.md#a-systemd-service) (a test keeps the two equal).

With `ProtectHome=true`, keep the code and data outside `/home`, as above. Then run `sudo systemctl enable --now docs-editor`.

### 5. The first people

- **Token hosts.** People log in with their own token for the host; the host decides whether they're an editor (write access) or a viewer (read access). Tokens need at least:
  - GitHub: a fine-grained token for the repo with *Contents* and *Pull requests* read and write (*read* for viewers), or a classic token with `repo`.
  - GitLab: `api` (it opens and merges merge requests); `read_api` and `read_repository` for viewers.
  - Gitea and Forgejo: `write:repository` and `read:user` (`read:repository` for viewers).
  - Azure DevOps: *Code (read and write)*; *Code (read)* for viewers.
  Or they log in at the host itself, with the company's single sign-on: [set that up](../../docs/operations/login-at-the-host.md) once.
- **Server-hosted repo.** Make an invite code for each person: `python3 -m app admin -c … invite`. They register with it and choose between an access key the server makes for them and a secret of their own.

### Admin commands

They work on the data folder directly, so run them as the service user; the service can keep running.

```sh
sudo -u docs-editor python3 -m app admin -c … users            # who is registered
sudo -u docs-editor python3 -m app admin -c … usage            # disk room per account, against quota_mb
sudo -u docs-editor python3 -m app admin -c … sessions
sudo -u docs-editor python3 -m app admin -c … end-sessions <account>
sudo -u docs-editor python3 -m app admin -c … remove-user <account>   # DE_ADMIN_TOKEN=… on token hosts
sudo -u docs-editor python3 -m app admin -c … invite --hours 72
sudo -u docs-editor python3 -m app admin -c … dashboard-password   # the status page at /admin/; --off turns it off
```

## Limits

| What | Limit | When it's reached |
|---|---|---|
| Disk room per editor | `server.quota_mb` (500 MB) | Saving something larger is refused, and the editor says so; making things smaller, deleting and moving always work. The total is counted at most once a minute, in the background (saves are checked against the last count plus what was written since). Every file and folder counts for 1 KB (`quota.ENTRY`) more than what is in it. |
| Sessions per account | 20 | Logging in once more ends the session used longest ago. |
| Live connections per account | 4 | A fifth page takes over the oldest page's connection. |
| Logins and registrations | `login_limit` (10) a minute per address (IPv6: per /64) | Answered with "too many attempts". |
| Wrong logins and registrations | 10 a minute per address, whatever `login_limit` is | The same, for right ones from that address too. |
| Open connections | `server.max_connections` (2000) requests in progress, as many open pages' event streams | The next 16 connections get 503 with `Retry-After`; past those they are dropped. An event stream past its slots gets 503 and the page tries again later. |
| Request sizes | pages 5 MiB, pictures 20 MiB, other requests `server.max_body`; 80 KiB of headers | Refused. Without a session, 64 KiB: the rest is read and dropped, and the answer is 401. |
| Time for a request | headers 30 s, bodies and answers 30 s + 1 s per 20 KiB | The connection is closed (`httpserver.Inbound`). |

Once a day, while an editor is away, their working copy gets git housekeeping. Its own objects are packed, and unreachable ones older than two weeks are dropped (old saved versions, abandoned drafts). So are temporary files left by a crash. The shared mirror is never pruned: working copies borrow its objects.

### How many people it handles

On 4 cores with 500 pages, with 1000 people online and about 250 typing, standard Python 3.14 finished 95 of 100 saves within 19 ms. With everyone saving every 6 seconds it took 32 ms at 700 people and was overloaded at 900. Plan for about 1000 online and 400 typing at once.

With three workers (`server.workers = 3`) on the same 4 cores, 900 people all saving took 18 ms and 1200 took 93 ms, on standard Python and with little more memory; plan for about 900 typing at once. See [Several workers](#several-workers).

Free-threaded Python (`python3.14t`, the build without the GIL) runs the server unchanged and took 0.11 s with 1500 people all saving, for about five to seven times the memory. The tests run on both builds. The full tables, how to install it and how it was measured: [Operating it safely](../../docs/security/operating-safely.md#how-many-people-it-handles).

### Several workers

With `server.workers` above 1 the server is several processes on the one port: a supervisor (`workers.Supervisor`), which starts the workers, starts one again that ended, and has no part in requests; and the workers, each with an `App` and a `Server` of its own. `app/server/workers.py` describes how they work together. In short:

- Every account belongs to one worker, by a hash of its id. Its working copy, streams, drafts and token are in that worker only, so the rest of the code works as with one process. Whichever worker a request arrives at passes it on; logins all go to worker 0.
- What concerns everyone goes between them as messages: who is here (`Presence.hear`), accounts being removed. The mirror's state is a few numbers in shared memory (`Mirror.numbers`). Files that several of them change are under the locks of `locks.py`, as with the admin commands.
- A worker that ends is started again within a second or so; five within a minute, and the server stops with an error, for the service manager to see. If the program's files were changed meanwhile it stops too, rather than run two versions side by side: update the code with the service stopped.
- SIGTERM and SIGHUP go to the supervisor (systemd's main process), which passes them on.

When changing the server, keep to these: anything in memory about an account may only be used by its own worker (`App.mine`), and anything else in memory is one worker's, not the server's. `test_workers.py` runs the isolation suite and many people at once on real workers, crashes included, and makes each kind of mix-up happen to see that it is refused.

## Health checks

`GET /healthz` answers `{"ok": true}` (200) while the server runs, and 503 while it stops. It answers whatever host name it is asked by, so a load balancer or monitor can use the IP address, and it says nothing else.

## Dashboard

`/admin/` shows how the server, its workers and the editors are doing, and changes nothing. It is off until `admin dashboard-password` makes a password for it (HTTP basic auth, user `admin`). What is on it: [The dashboard](../../docs/reference/dashboard.md).

`app/server/dashboard.py` has all of it but the page (`app/web/admin.html`, `app/web/admin/`). `GET /admin/status` is the page's JSON, for your own monitoring too; its fields may change. When adding to it, keep to its two rules: only what is in memory already (no git command, no walk over a folder: a dashboard left open asks every 5 seconds), and nothing that says what anyone writes (no page names, no commit or error messages).

## Logs

The server logs to standard error (the journal under systemd, the container log under Docker), one line per event. `log.level` sets how much (`info` by default), and `log.format = "json"` writes one JSON object per line (`time`, `level`, `logger`, `message`, and `error` with a traceback) for log collectors, with the same messages:

```
2026-12-23 10:15:02,114 INFO docs-editor 203.0.113.7 PUT /api/fs/file 200 github-1234
2026-12-23 10:15:40,512 WARNING docs-editor.audit login with a host token refused (401) from 203.0.113.9
```

- `docs-editor`: each request with the client address, method, path (never the query string), status and account (or `-`). Also git trouble in the background and errors, with a traceback.
- `docs-editor.audit`: security events, namely logins and registrations (accepted or refused, and how), too many attempts, wrong CSRF tokens, logouts, publishing, people whose host access was removed, and users removed.

Logs never contain tokens, access keys, secrets, invite codes, cookies, CSRF tokens or page text; a test checks this for every login method. To follow the security events:

```sh
journalctl -u docs-editor -f | grep docs-editor.audit
```

## Backups

What `data_dir` holds, and what losing it means:

| Path | What | If lost |
|---|---|---|
| `repos/docs.git` | server-hosted repos: **the repository itself** | everything published. Back it up. |
| `users/<account>/work` | each editor's working copy: **unpublished drafts** | drafts not yet backed up upstream (token hosts back up every minute; server-hosted repos keep them only here and in `repos/docs.git`) |
| `secrets/` | sessions, the server key, access-key and secret hashes, the token store's server shares | every session ends; on server-hosted repos everyone needs new invites; on token hosts people just log in again |
| `mirror.git` | the shared copy of upstream | nothing: it is fetched again |
| `locks/` | empty files that keep the server, its workers and the admin commands out of each other's way, and a second server off the same data | nothing: they are made again |

Keep `data_dir` on a local disk. On a network file system without file locks the server still runs (and logs a warning), but then stop it before `admin` commands that change something.

`python3 -m app admin -c … backup <folder>` writes a backup while the server runs, `restore <file>` puts one back (`--test`: only tries it), and `check` tells what needs attention, for cron or a monitoring service. How a backup of a data folder in use is right, and what is left out of it on purpose, is in `app/server/backup.py`; how to set it all up is in [Set up backups, logs and alerts](../../docs/security/backups-and-alerts.md). When a later version keeps something new in `data_dir`, decide there whether a backup should hold it (it does, unless it is left out by name).

With other tools, copy `data_dir` while the service is stopped, or from a filesystem snapshot. Such a copy holds the secrets folder with the sessions, so keep it as private as the server.

## Upgrading

Stop the service (it commits what was waiting), update the code, check the configuration (`python3 -m app check-config -c …`: a newer version may know new settings or refuse old mistakes), start it again. Sessions, drafts and settings carry over. The test suite of the new version, including the isolation tests, should pass on the release first:

```sh
python3 -m unittest discover -s app/tests -t .
```

## Before going live

- [ ] It runs as its own user, not root; `data_dir` and the TLS key are readable by that user only.
- [ ] `python3 -m app check-config -c …` finds no mistakes, and says what you meant (the repository, and where tokens are checked).
- [ ] `public_hosts` lists exactly the names people use.
- [ ] `open_registration` is off, unless everyone who can reach the server may edit.
- [ ] Only the HTTPS port is reachable from outside (behind a proxy: only the proxy reaches the server).
- [ ] Backups are made every night, a copy goes to another machine, one was tried with `restore --test`, and alerts arrive.
- [ ] People on shared computers know to log out: changes made offline wait in the browser, unencrypted, until they are sent.
