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

## The machine itself

Whoever controls the machine controls the docs editor. So:

- **Nothing but what it needs.** Only ports 443 and your way in are open: [the firewall](../operations/setting-up.md#6-close-everything-else). Best, nothing else runs on it.
- **Updates by themselves.** On Ubuntu and Debian:

  ```sh
  sudo apt install unattended-upgrades
  sudo dpkg-reconfigure -plow unattended-upgrades       # answer Yes
  ```

  They don't include a Python from uv, the docs editor itself, or what is in a Docker image: those are part of [the monthly update](../operations/day-to-day.md#updating). When `/var/run/reboot-required` is there, restart the machine at a quiet moment.
- **An encrypted disk**, for the data, the backups and the copies of them: LUKS, chosen when the system is installed, or the encryption of volumes that cloud providers offer. Drafts, names and email addresses are on the disk readably; only tokens, keys and secrets are not. It protects a disk that is stolen, sold or thrown away, not a machine that runs.
- **A safe way in for you.** Log in over SSH with a key, not a password (`PasswordAuthentication no` in `/etc/ssh/sshd_config.d/`; try the key in a second terminal before you close the first). Everybody who may use `sudo`, or is in the `docker` group, can read everybody's drafts: keep that list short.
- **The right time.** Logins at the git host, sessions and certificates depend on it: `timedatectl` should say that the clock is synchronised.

## TLS

The server speaks HTTPS itself, TLS 1.2 or newer. It listens on 8443 by default so it never needs root; for the plain address, forward 443 to it, or set `port = 443` and give the service that one right ([the unit](#a-systemd-service) has the lines). A renewed certificate is picked up within a minute, or at once on `systemctl reload` (SIGHUP), without a restart; a pair that doesn't load is logged and the old one stays.

Or put it behind a reverse proxy that serves HTTPS (`proxy = true`). Then only the `trusted_proxies` may connect, only requests the proxy received over HTTPS pass, and the client address comes from `X-Forwarded-For`, counted from the proxy's end so a client can't choose it. Set the proxy to replace that header rather than add to it. **When the proxy is another machine**, what it passes on crosses your network unencrypted, people's tokens and cookies included, unless you set `tls_cert` and `tls_key` here as well and let the proxy connect over HTTPS. The server warns about that when it starts. The browser still sees HTTPS, so the cookie keeps `__Host-` and `Secure`. [HTTPS, proxies and networks](../operations/https-and-networks.md#behind-a-reverse-proxy) has examples for nginx, Caddy, Apache and others.

### Reachable from the whole internet

The server doesn't limit how many connections one address may have, because everyone in an office may share one. Someone with many machines, or one patient machine, can therefore still take up all `max_connections` for a while. Nobody's data is at risk then, but people can't work. For a server that anyone can reach:

- put it behind a reverse proxy or a firewall that limits connections per address (`limit_conn` in nginx), or
- let only your network or VPN reach it, which is the better choice where it is possible.

## A systemd service

`deploy/systemd/docs-editor.service` in the source, to copy to `/etc/systemd/system/`:

```ini
# The docs editor as a systemd service: see docs/operations/setting-up.md.
# Copy it to /etc/systemd/system/, then: systemctl daemon-reload && systemctl enable --now docs-editor
[Unit]
Description=Docs editor
Wants=network-online.target
After=network-online.target

[Service]
User=docs-editor
WorkingDirectory=/srv/docs-editor/app-src
# Python 3.14 or newer: what `command -v python3.14` prints.
ExecStart=/usr/local/bin/python3.14 -m app serve -c /srv/docs-editor/docs-editor.toml
Restart=on-failure
# On stop (SIGTERM) it commits what was waiting first; give it time to.
TimeoutStopSec=180
# systemctl reload: pick up a renewed certificate now.
ExecReload=/bin/kill -HUP $MAINPID
# Each connection is a thread and an open file: room for max_connections (2000) twice, and git.
LimitNOFILE=8192
TasksMax=8192
# To serve on port 443 itself (server.port = 443), without being root: take the # off these two.
#AmbientCapabilities=CAP_NET_BIND_SERVICE
#CapabilityBoundingSet=CAP_NET_BIND_SERVICE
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
| Disk room per editor | `quota_mb` (500 MB) | Saving is refused, and the editor says so. Pages that don't grow can still be saved until a tenth above the limit, and deleting always works. Every saved version counts, because git keeps it, and every file and folder counts for 1 KB more than what is in it. |
| Sessions per account | 20 | Logging in once more ends the session used longest ago. |
| Live connections per account | 4 | A fifth page takes over the oldest page's connection. |
| Logins and registrations | `login_limit` (10) a minute per address (with IPv6: per /64 network) | Answered with "too many attempts". |
| Wrong logins and registrations | 10 a minute per address, whatever `login_limit` is | The same, for right ones from that address too, until the minute is over. |
| Open connections | `max_connections` (2000) requests in progress, as many open pages' event streams | The next 16 connections get 503 with `Retry-After`; past those they are dropped. |
| Request sizes | pages 5 MiB, pictures 20 MiB, others `max_body` (1 MiB); all headers together 80 KiB | Refused. |
| Request sizes before login | 64 KiB | Read and dropped, never kept in memory; answered with "not logged in". |
| Time for one request | 30 seconds for its headers; for a body, 30 seconds and 1 more for every 20 KiB | The connection is closed. |

Once a day, while an editor is away, their working copy gets git housekeeping: its own objects are packed, and unreachable ones older than two weeks (old saved versions, abandoned drafts) are dropped. When someone has used 80% of their disk room, that happens every half hour, also while they work, and what is older than an hour goes. So the room comes back within two hours after they published or deleted something. The shared mirror is never pruned, because working copies borrow its objects.

## How many people it handles

On a machine with 4 cores and standard Python, plan for up to about **1000 people with the editor open**, of whom up to about **400 are typing at the same time**. For more people typing at once, give it [several workers](#several-workers).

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

- **Standard Python** in one process runs one thread of the server's own code at a time (the GIL, its global lock), so it stops at about one core, plus the git processes it starts. With everyone typing, the limit is between 700 and 900. More cores don't move it much.
- **Every page open in the editor holds one live connection**, also when nobody is typing. `max_connections` allows 2000 of them by default. Each is a thread and an open file, so the service needs room for them: `LimitNOFILE` and `TasksMax` in [the unit above](#a-systemd-service). At start-up the server raises its open-file limit itself as far as it may, and warns if that is not enough.
- **Publishing takes turns.** Twenty people publishing at the same moment waited 2 to 3 seconds with 1500 people connected, on either build.
- **People who only read** cost far less: they hold no live connection.

### Several workers

One Python process stops at about one core. With `workers` in the configuration, the server runs as several processes that share the work, on standard Python:

```toml
[server]
workers = 3
```

People notice nothing: there is still one address, one port and one data folder, and you start and stop it with the same command.

```mermaid
flowchart TB
    people["Everyone's browsers"] -- "one address, one port (HTTPS)" --> port{{"The system hands each<br>connection to one of the workers"}}
    port --> w0["Worker 0<br>its people, and all logins"]
    port --> w1["Worker 1<br>its people"]
    port --> w2["Worker 2<br>its people"]
    w0 & w1 & w2 --> data[("One data folder")]
```

Every account belongs to one worker, always the same one. A connection may arrive at another worker; that one asks the right worker and passes the answer on. One more small process, the supervisor, starts the workers and watches them; it has no part in requests. How it is made sure that nobody gets someone else's pages: [Between workers](isolation.md#between-workers).

- **How many:** about one less than the machine has cores, because git needs some too. More than that doesn't help, and `workers = 1` (the default) is best for up to about 400 people typing at once.
- **If a worker crashes,** it is started again within about a second. The people it had see "the server is restarting" for that moment and the editor tries again by itself; the others go on. If workers crash 5 times in a minute, the whole server stops with an error, so that systemd or Docker starts it afresh.
- **Changing the number** needs a restart. Nothing has to be moved or converted, and you can go back to 1 at any time.
- **Updating the program:** stop the service first, then start it again. If a worker has to be started while the files are newer than the running server, the server stops rather than run two versions together.
- **One server per data folder.** A second one, on the same machine, is refused. Never let two machines use one data folder.

With everyone typing at once, 95 of 100 saves finished within this time (the slower of two runs, one worker and three measured in turn on 4 cores):

| People editing at once | One process | 3 workers |
|---|---|---|
| 200 | 9 ms | 7 ms |
| 700 | 4.1 s: overloaded | 10 ms |
| 900 | 4.8 s: overloaded | 18 ms |
| 1200 | 16 s, and connections dropped | 93 ms |
| 1500 | 25 s, and connections dropped | 0.45 s |
| Memory at 1500 | 0.43 GB | 0.73 GB |

The machine was slower that day than when the table under [Everyone typing at once](#everyone-typing-at-once) was made (one process was overloaded at 700 rather than 900), so compare the columns here with each other only. At 1500 the 4 cores were nearly used up, by the server and the simulated people together, and an earlier run took 1.1 s. Plan for up to about **900 people typing at the same time** with 3 workers on 4 cores. More cores with more workers should go further; that was not tested.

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

- **Several workers or this?** For more people typing at once, start with [several workers](#several-workers): they run on standard Python and need far less memory. This build is an alternative, not an addition; use one of the two.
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

### Reading the security log

Once a week, and whenever something seems odd. This leaves out what goes on every day, people who log in, log out and publish:

```sh
journalctl -u docs-editor --since "7 days ago" | grep docs-editor.audit | grep -Ev "INFO|a login at the host is over"
```

With Docker: `docker compose logs --since 168h | grep docs-editor.audit`, with the same `grep` after it.

| A line with | Means | Look closer when |
|---|---|---|
| `refused (401)`, `refused (403)` | somebody's token or secret was wrong, or they have no access | there are many, for many names, or from addresses you don't know |
| `too many …` | an address reached the limit of logins | it isn't your office, or it goes on for hours |
| `wrong CSRF token` | a page that was open for long; or another website tried something | it is always the same person: have them log out on all devices |
| `not a trusted proxy` | somebody asks the server directly, around the proxy | always: [close that way](../operations/setting-up.md#6-close-everything-else) |
| `dashboard: wrong password` | somebody tried the dashboard | always, if it wasn't you: switch it off, or make a new password |
| `user removed` | an administrator, or the users file on the host | nobody of yours did it |

To see everything about one person or address, search for the account (`github-1234567`) or the address in all of the log. What to do when it is serious is in [In an emergency](../operations/day-to-day.md#in-an-emergency).

For a look at how the server, its workers and the editors are doing right now, there is [the dashboard](../reference/dashboard.md).

The logs need a limit, or they fill the disk in time: `compose.yaml` sets one for Docker, and the journal has one of its own. See [Logs that can't fill the disk](backups-and-alerts.md#5-logs-that-cant-fill-the-disk).

## Backups

`admin backup` makes one while the server runs, and `admin restore` puts it back. [Set up backups, logs and alerts](backups-and-alerts.md) takes you through it, with a backup every night and a message when something goes wrong.

What the data folder holds, and what losing it means:

| In `data_dir` | Holds | If lost |
|---|---|---|
| `repos/docs.git` | a server-hosted repository: **the repository itself** | everything published. Back it up. |
| `users/<account>/work` | each editor's working copy: **unpublished drafts** | drafts not yet backed up to the host (token hosts back them up every minute) |
| `secrets/` | sessions, the server key, access-key and secret hashes, the token store's server shares | every session ends; on a server-hosted repository everyone needs new invites; on token hosts people log in again |
| `mirror.git` | the shared copy of the host | nothing: it is fetched again |

With a tool of your own, copy `data_dir` while the service is stopped, or from a filesystem snapshot: files copied one by one from a running server may not fit together. Such a copy holds the whole `secrets/` folder, sessions included, so keep it as private as the server; with [the server key elsewhere](token-store.md#the-server-key), nobody can get a token out of it.

## Upgrading

Stop the service (it commits what was waiting), update the code, start it again. Sessions, drafts and settings carry over. [Updating](../operations/day-to-day.md#updating) has the steps: trying the new version and running its tests beside the old one first, and the way back.

## Before going live

- [ ] It runs as its own user, not root; `data_dir` and the TLS key are readable by that user only.
- [ ] [The machine](#the-machine-itself) updates itself, its disk is encrypted, and only those who have to can log in to it.
- [ ] On a git host: [the server key](token-store.md#the-server-key) is outside the data folder (`key_file`).
- [ ] If people [log in at the host](../operations/login-at-the-host.md): the client secret is readable by the server's user only, `client_secret_expires` is set, and the app at the host reaches the one repository and nothing more.
- [ ] `public_hosts` lists exactly the names people use.
- [ ] `open_registration` is off, unless everyone who can reach the server may edit.
- [ ] Only the HTTPS port is reachable from outside (behind a proxy: only the proxy reaches the server). You have [tried it from another machine](../operations/setting-up.md#6-close-everything-else); on Kubernetes, [from another pod](../operations/setting-up.md#5-look-whether-it-is-right).
- [ ] If anyone on the internet can reach it, [something in front](#reachable-from-the-whole-internet) limits connections per address.
- [ ] [The dashboard](../reference/dashboard.md) is off, or its password is known only to those who run the server.
- [ ] [A backup is made every night](backups-and-alerts.md), a copy goes to another machine, and you have tried one with `restore --test`.
- [ ] You get a message when [something is wrong](backups-and-alerts.md#6-a-message-when-something-is-wrong): you have seen a test message arrive.
- [ ] People on shared computers know to log out: changes made offline wait in the browser, unencrypted, until they are sent.
- [ ] People use tokens limited to this repository, with an expiry: `token_max_days`, and on GitHub `classic_tokens = false`, [make sure of it](accounts-and-login.md#which-tokens-are-taken).
