# How the server runs

Technical notes, for people who work on the docs editor. **To set it up and run it, read the [setup and operations guide](../../docs/operations/README.md)**: that is the one manual, and the instructions are only there, so that they can't differ.

| You look for | It is in |
|---|---|
| running it on your own machine | [Run it on your machine](../../docs/getting-started/run-on-your-machine.md) |
| a server, Docker, Kubernetes | [Set it up](../../docs/operations/setting-up.md) |
| GitHub, GitLab, Gitea, Forgejo, Azure DevOps | [Connect your git host](../../docs/operations/connect-your-git-host.md) |
| certificates and reverse proxies | [HTTPS, proxies and networks](../../docs/operations/https-and-networks.md) |
| every setting | [Configuration](../../docs/reference/configuration.md), and [config.example.toml](config.example.toml) to start from |
| admin commands | [Admin commands](../../docs/reference/admin-commands.md) |
| the systemd unit, limits, how many people, logs, the checklist | [Operating it safely](../../docs/security/operating-safely.md) |
| backups | [Set up backups, logs and alerts](../../docs/security/backups-and-alerts.md) |

## The configuration

`config.py` holds every setting with its type and range (`SCHEMA`), and refuses what it doesn't know. A new setting goes there, into `config.example.toml` and into [Configuration](../../docs/reference/configuration.md). What can be known to fail later is refused there too, with words that say what to write instead (`_check_repository`). Where people's tokens are sent comes from this file only, never from a request.

## Behind a reverse proxy

- Only the `trusted_proxies` may connect; anyone else gets 403 (except `/healthz`).
- The client is the last address in `X-Forwarded-For` that isn't a trusted proxy: that's what the logs show and what the login limit counts. Addresses a client put in front of it are ignored.
- The server sends `X-Accel-Buffering: no` with event streams.
- The browser still sees HTTPS, so the cookie stays `__Host-` and `Secure`, and HSTS stays on.

## Certificates

A changed pair is looked at once a minute and on SIGHUP. Connections already open keep the old one. If the new pair doesn't load, the server logs an error and keeps the one it has.

## Limits, in the code

[The table](../../docs/security/operating-safely.md#limits) has the numbers. Besides:

- The disk room somebody uses is counted at most once a minute, in the background; saves are checked against the last count plus what was written since. Every file and folder counts for 1 KB (`quota.ENTRY`) more than what is in it.
- An event stream past its slots gets 503, and the page tries again later. Idle kept-alive connections close after 5 seconds.
- Without a session, a body is read up to 64 KiB, and the rest is read and dropped; the answer is 401.
- Headers and bodies that come too slowly close the connection (`httpserver.Inbound`).
- The daily housekeeping of a working copy also removes temporary files that a crash left. The shared mirror is never pruned: working copies borrow its objects.

## Several workers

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

`docs-editor` has each request with the client address, method, path (never the query string), status and account (or `-`), git trouble in the background, and errors with a traceback. `docs-editor.audit` has the security events; [Reading the security log](../../docs/security/operating-safely.md#reading-the-security-log) explains them, so add a new kind there. Never log a token, access key, secret, invite code, cookie, CSRF token or page text: a test looks for them with every login method.

## Files in the data folder

[Backups](../../docs/security/operating-safely.md#backups) says what each folder holds. Besides those there is `locks/`: empty files that keep the server, its workers and the admin commands out of each other's way, and a second server off the same data. On a network file system without file locks the server still runs, and logs a warning.

How a backup of a data folder in use is right, and what is left out of it on purpose, is in `app/server/backup.py`. When a later version keeps something new in `data_dir`, decide there whether a backup should hold it (it does, unless it is left out by name).

## Before a change goes to main

Servers are updated from `main`, so each commit there has to be fit to run. The whole suite passes first, the isolation tests included (as a user that isn't root):

```sh
python3 -m unittest discover -s app/tests -t .
```
