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
TimeoutStopSec=180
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

To run it in a container instead, see [Run it with Docker](../getting-started/run-with-docker.md).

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

On a machine with 4 cores and standard Python, plan for up to about **1000 people with the editor open**, of whom up to about **400 are typing at the same time**. For more people typing at once, use [Python without the GIL](#python-without-the-gil).

### Normal use

With 1000 people online, about 250 of them typing at any moment, in two runs of 60 seconds on each build of Python 3.14:

| | Standard Python | Without the GIL |
|---|---|---|
| 95 of 100 saves finished within | 19 ms | 7 ms |
| The slowest save | 0.25 s | 0.11 s |
| Opening a page to read | about 55 ms | about 60 ms |
| Publishing | about 0.3 s | about 0.3 s |
| Load | 0.3 core for the server, 0.5 for git | 0.4 core for the server, 0.5 for git |
| Memory | 0.27 GB | 1.4 GB |

No request failed. How often people do things was assumed: each types for 2 minutes in every 8, switches pages 16 times an hour, reads 10 pages an hour, and somebody publishes every 6 seconds. Normal use by more than 1000 people was not tested.

### Everyone typing at once

The busiest case: everybody saves about every 6 seconds without a pause. 95 of 100 saves finished within this time (the slower of two runs):

| People editing at once | Standard Python | Without the GIL |
|---|---|---|
| 200 | 7 ms | 7 ms |
| 400 | 10 ms | 6 ms |
| 500 | 13 ms | 6 ms |
| 700 | 32 ms | 6 ms |
| 900 | 3.4 s: overloaded | 26 ms |
| 1200 | 16 s: overloaded | 83 ms |
| 1500 | 21 s, and connections dropped | 0.11 s |

These runs were too short to include the commits made every 10 minutes, so leave some room below the numbers in the table.

### What sets the limits

- **Standard Python** runs one thread of the server's own code at a time (the GIL, its global lock), so it stops at about one core, plus the git processes it starts. With everyone typing, the limit is between 700 and 900. More cores don't move it much.
- **Every page open in the editor holds one live connection**, also when nobody is typing. `max_connections` allows 2000 of them by default. Each is a thread and an open file, so the service needs room for them: `LimitNOFILE` and `TasksMax` in [the unit above](#a-systemd-service). At start-up the server raises its open-file limit itself as far as it may, and warns if that is not enough.
- **Publishing takes turns.** Twenty people publishing at the same moment waited 2 to 3 seconds with 1500 people connected, on either build.
- **People who only read** cost far less: they hold no live connection.

### Python without the GIL

The free-threaded build of Python, `python3.14t`, has no global lock, so the server uses all cores. The server runs on it as it is, with the same configuration and data, and you can switch back at any time. Its tests run on both builds.

| Requests per second | Standard Python | Without the GIL |
|---|---|---|
| Reading a file | 780 | 7300 |
| Saving | 480 | 2500 |
| Searching | 280 | 1100 |
| Listing the pages | 280 | 740 |
| Git status | 370 | 610 |
| Opening a page just after many commits | 90 | 90 |

- **Use it** when more than about 400 people type at the same time, or when the occasional slow save matters. For a smaller team, standard Python is the simpler choice.
- **It needs about five to seven times the memory**: 1.4 GB with 1000 people in normal use, 3.2 GB with 1500 all typing.
- **Work done by git doesn't get faster**: publishing, and opening pages while git has to look up their history.
- **It has had no long-term use** with this server, so try it on a test server first.

It is a separate build that you install beside the standard one. With [uv](https://docs.astral.sh/uv/), in a folder the service can read (the unit above hides home folders):

```sh
sudo env UV_PYTHON_INSTALL_DIR=/opt/python uv python install --no-bin 3.14t
ls -d /opt/python/*freethreaded*
```

Then name its `python3.14t` in the systemd unit:

```ini
ExecStart=/opt/python/cpython-3.14+freethreaded-linux-x86_64-gnu/bin/python3.14t -m app serve -c /srv/docs-editor/docs-editor.toml
```

This prints `False` when the GIL is off, as it should be:

```sh
/opt/python/cpython-3.14+freethreaded-linux-x86_64-gnu/bin/python3.14t -c "import sys; print(sys._is_gil_enabled())"
```

### How it was measured

In December 2026 with Python 3.14.6, 500 pages, a server-hosted repository, plain HTTP as behind a reverse proxy, and the simulated people on the same 4 cores. Every level with everyone typing ran for 20 seconds, the requests per second were measured with 16 people asking without a pause, and everything was measured twice on each build. On a git host, publishing and checking for updates also take as long as the host needs to answer.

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
