---
order: 3
---
# The dashboard

A page for whoever runs the server, at `https://<your server>/admin/`. It shows how the server, its workers and the editors are doing, refreshes every 5 seconds, and can't change anything.

## Turn it on

It is off until you make a password for it:

```sh
sudo -u docs-editor python3.14 -m app admin -c docs-editor.toml dashboard-password
```

This prints the user (`admin`) and a random password, once. Open the address and enter them. It works at once, without a restart.

- **Another password:** run the command again. The one from before stops working at once.
- **Off:** run it with `--off`. The address then answers as if there were nothing there.
- **With Docker:** `docker compose exec docs-editor python -m app admin -c /config/docs-editor.toml dashboard-password`

The browser remembers the password until you close it: there is no logout button. Local mode has no dashboard.

## What it shows

A yellow box at the top names what needs attention: a worker that doesn't answer or was started again in the last hour, requests that failed, a failed fetch or backup, tokens the git host refused, little disk room left (under 10%), a certificate that expires within 14 days, or [a client secret](../operations/login-at-the-host.md#before-the-client-secret-ends) that ends within 30. To be told without looking, set up [alerts](../security/backups-and-alerts.md#6-a-message-when-something-is-wrong).

**The server:** how long it has run, how many people have the editor open, the last fetch, free disk room, the machine's load, when the certificate and the client secret end, and the main settings.

**Processes:** the supervisor and each [worker](../security/operating-safely.md#several-workers), or the one process.

| Column | |
|---|---|
| Restarts | how often this worker ended and was started again, since the server started |
| CPU, CPU of git | in the last minute, of one core: 100% is one core fully used. Git's counts when a command has finished. |
| Memory | what the process holds (on Linux only) |
| Editors here | how many people have the editor open, of those who belong to this worker |
| Requests/s, Errors | in the last minute; errors are the server's own, not a wrong password or a page that isn't there |
| 95% within | 95 of 100 requests in the last minute were answered within this time |
| In progress, Git waiting | requests being answered now; editors whose commit, backup or fetch waits or runs |

**Editors:** everyone who is registered, those with the editor open first. A long list scrolls under its headings; the search box finds someone by name or account.

| Column | |
|---|---|
| State, Last seen | whether they have the editor open, and when they last did something since the server started |
| Not committed yet | how many files, and since when. They are saved; [the next commit](configuration.md#server) takes them along. |
| Last commit, Last backup | a failed backup is tried again by itself; the log says why it failed |
| Git host | whether the host still accepts their token (not on a server-hosted repository) |
| Disk | as counted when they last saved something |

A dash means that the server doesn't know: it only shows what it has at hand. After a restart that is little, until people open the editor again.

**Git running now:** which git commands run at this moment, and for whom.

## What it doesn't show

No page names, no text, no commit or error messages, no email or network addresses, no sessions and no tokens. Names, times, counts and states are all there is. Still, it says who works when, so give the password only to those who run the server.

## If a worker doesn't answer

The page says so, and leaves out the editors who belong to that worker. New connections may still arrive at it, so the page itself can take a few seconds longer, or need a reload. A worker that *crashes* is started again by itself; one that *hangs* isn't. If it stays that way for more than a minute, look at the log and restart the service.

## How it is protected

- **Its own password**, 256 random bits, of which the server keeps only a SHA-256 hash. No editor's login opens the dashboard, and its password opens nothing else.
- **Only over HTTPS**, like everything on the server.
- **Wrong passwords** are logged with the address they came from, at most 10 a minute per address (each worker counts for itself). The right password always works, so nobody can lock you out by guessing.
- **Looking costs next to nothing:** no git command, no search through the disk. With 1000 editors the server needs about 3 ms for it.
