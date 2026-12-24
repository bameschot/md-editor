---
order: 5
tags: [security]
---
# Operating it safely

What an administrator does to keep a server safe: how to run it, what it limits, how many people it handles, what it logs, what to back up, and a checklist before going live.

## Its own user, its own folder

- Run the server as its own unprivileged OS user. It refuses to run as root.
- Everything it writes goes into its data folder (`data_dir`), private to that user: files `0600`, folders `0700`, umask `077`. A data folder open to others is closed at start-up, with a warning.
- The TLS key must be readable by that user only; a readable key gets a warning at start-up.

## TLS

The server speaks HTTPS itself, TLS 1.2 or newer. It listens on 8443 by default so it never needs root; forward 443 to it if you want the plain address. A renewed certificate is picked up within a minute, or at once on `systemctl reload` (SIGHUP), without a restart; a pair that doesn't load is logged and the old one stays.

Or put it behind a reverse proxy that serves HTTPS (`proxy = true`). Then only the `trusted_proxies` may connect, only requests the proxy received over HTTPS pass, and the client address comes from `X-Forwarded-For`, counted from the proxy's end so a client can't choose it. Set the proxy to replace that header rather than add to it. The browser still sees HTTPS, so the cookie keeps `__Host-` and `Secure`. [Running it](../reference/configuration.md#server) has the settings; `app/docs/running.md` has nginx and Caddy examples.

## A systemd service

`/etc/systemd/system/docs-editor.service`:

```ini
[Unit]
Description=Docs editor
After=network-online.target

[Service]
User=docs-editor
WorkingDirectory=/srv/docs-editor/app-src
ExecStart=/usr/bin/python3 -m app serve -c /srv/docs-editor/docs-editor.toml
Restart=on-failure
# On stop (SIGTERM) it commits what was waiting first; give it time to.
TimeoutStopSec=60
# systemctl reload: pick up a renewed certificate now.
ExecReload=/bin/kill -HUP $MAINPID
# Each connection is a thread and an open file: room for max_connections (2000) twice, and git.
LimitNOFILE=8192
TasksMax=8192
# Hardening: it needs its own folder, the network and git; nothing else.
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/srv/docs-editor/data
PrivateTmp=true
PrivateDevices=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
LockPersonality=true
UMask=0077

[Install]
WantedBy=multi-user.target
```

With `ProtectHome=true`, keep the code and data outside `/home`, as above. Then `sudo systemctl enable --now docs-editor`.

## Limits

| What | Limit | When it's reached |
|---|---|---|
| Disk room per editor | `quota_mb` (500 MB) | Saving something larger is refused, and the editor says so; making things smaller, deleting and moving always work. |
| Sessions per account | 20 | Logging in once more ends the session used longest ago. |
| Live connections per account | 4 | A fifth page takes over the oldest page's connection. |
| Logins and registrations | 10 a minute per address | Answered with "too many attempts". |
| Open connections | `max_connections` (2000) requests in progress, as many open pages' event streams | The next 16 connections get 503 with `Retry-After`; past those they are dropped. |
| Request sizes | pages 5 MiB, pictures 20 MiB, others `max_body` (1 MiB) | Refused. |

Once a day, while an editor is away, their working copy gets git housekeeping: its own objects are packed, and unreachable ones older than two weeks (old saved versions, abandoned drafts) are dropped. The shared mirror is never pruned, because working copies borrow its objects.

## How many people it handles

Plan for up to about **400 people editing at the same time** on a machine with 4 cores. The table shows how long saving took while everyone was editing: 95 of 100 saves finished within this time.

| People editing at once | Standard Python 3.14 | Free-threaded Python 3.14 |
|---|---|---|
| 200 | 11 ms | 7 ms |
| 300 | 15 ms | 7 ms |
| 400 | 19 ms | 7 ms |
| 500 | 55 ms | 12 ms |
| 700 | 3.2 s: overloaded | 18 ms |
| 900 | 8.6 s: overloaded | 47 ms |

- **Standard Python** runs one thread of the server's own code at a time, so it stops at about one core, plus the git processes it starts. The limit is somewhere between 500 and 700. More cores don't move it much.
- **Free-threaded Python** (`python3.14t`, a separate build) uses all cores. 900 was the most tested, not its limit. It needs more memory: 1.9 GB with 900 people, against 0.4 GB. It has had no long-term use with this server, so try it on a test server first.
- **Every page open in the editor holds one live connection**, also when nobody is typing. `max_connections` allows 2000 of them by default. Each is a thread and an open file, so the service needs room for them: `LimitNOFILE` and `TasksMax` in [the unit above](#a-systemd-service). At start-up the server raises its open-file limit itself as far as it may, and warns if that is not enough.
- **Publishing takes turns.** Twenty people publishing at the same moment waited 10 to 11 seconds with 900 people connected.
- **People who only read** cost far less: they hold no live connection.

These are measurements from December 2026, one run of 20 seconds per level: 500 pages, a server-hosted repository, plain HTTP as behind a reverse proxy, and the simulated people on the same 4 cores. Each saved about every 6 seconds without a pause, which is busier than real writing. Commits, updates about who is here and checks for updates ran more often than the defaults do now. On a git host, publishing and checking for updates also take as long as the host needs to answer.

## Logs

The server logs to standard error (the journal under systemd), one line per event, or one JSON object per line with `log.format = "json"`:

```text
2026-12-23 10:15:02,114 INFO docs-editor 203.0.113.7 PUT /api/fs/file 200 github-1234
2026-12-23 10:15:40,512 WARNING docs-editor.audit login with a host token refused (401) from 203.0.113.9
```

- `docs-editor`: every request, with the address, method, path (never the query string), status and account; git trouble in the background; errors.
- `docs-editor.audit`: security events: logins and registrations (accepted or refused, and how), too many attempts, wrong CSRF tokens, logouts, publishing, people whose host access was removed, people removed.

Logs never contain tokens, access keys, secrets, invite codes, cookies, CSRF tokens or page text; a test checks this for every login method. To follow the security events:

```sh
journalctl -u docs-editor -f | grep docs-editor.audit
```

## Backups

| In `data_dir` | Holds | If lost |
|---|---|---|
| `repos/docs.git` | a server-hosted repository: **the repository itself** | everything published. Back it up. |
| `users/<account>/work` | each editor's working copy: **unpublished drafts** | drafts not yet backed up to the host (token hosts back them up every minute) |
| `secrets/` | the server key, access-key and secret hashes, the token store's server shares | every session ends; on a server-hosted repository everyone needs new invites; on token hosts people log in again |
| `sessions/` | sessions | people log in again |
| `mirror.git` | the shared copy of the host | nothing: it is fetched again |

Copy `data_dir` while the service is stopped, or from a filesystem snapshot. A server-hosted repository can be bundled while the server runs: `git -C data/repos/docs.git bundle create backup.bundle --all`. Backups hold the secrets folder, so keep them as private as the server.

## Upgrading

Stop the service (it commits what was waiting), update the code, start it again. Sessions, drafts and settings carry over. Run the test suite of the new version, isolation tests included, before you do:

```sh
python3 -m unittest discover -s app/tests -t .
```

## Before going live

- [ ] It runs as its own user, not root; `data_dir` and the TLS key are readable by that user only.
- [ ] `public_hosts` lists exactly the names people use.
- [ ] `open_registration` is off, unless everyone who can reach the server may edit.
- [ ] Only the HTTPS port is reachable from outside (behind a proxy: only the proxy reaches the server).
- [ ] `data_dir` is backed up, secrets included, and the backups are as private as the server.
- [ ] People on shared computers know to log out: changes made offline wait in the browser, unencrypted, until they are sent.
- [ ] People use tokens limited to this repository, with an expiry.
