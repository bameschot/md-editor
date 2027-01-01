---
order: 2
---
# Admin commands

The admin commands work on the server's data folder directly, so run them as the service's user. The server can keep running.

```sh
sudo -u docs-editor python3.14 -m app admin -c docs-editor.toml <command>
```

| Command | Does |
|---|---|
| `users` | lists the registered editors, from the users file as last fetched (set `DE_ADMIN_TOKEN` to an editor's token to fetch first) |
| `usage` | disk use per account, against `quota_mb` |
| `sessions` | lists sessions: id prefix, account, role, login, created, last seen and, on a git host, whether they logged in there (`via host`) or with a token (`via token`) |
| `end-session <id>` | ends one session; give at least 8 characters of its id. Its tokens from [a login at the host](../operations/login-at-the-host.md#who-is-logged-in-and-how) go with it, and the last one with a pasted token takes that along |
| `end-sessions <account>` | ends all of an account's sessions, and deletes its stored tokens |
| `remove-user <account>` | removes the account's sessions, stored token, logins and working copy on this server |
| `invite [--hours 72]` | prints an invite code for a server-hosted repository, valid for 72 hours unless set otherwise |
| `dashboard-password` | turns [the dashboard](dashboard.md) on, with a new password that it prints once |
| `dashboard-password --off` | turns the dashboard off |
| `backup <folder> [--keep 14] [--quiet]` | writes a backup of the data folder into `<folder>`, while the server runs; `--keep` deletes the oldest ones there, `--quiet` says something only when it goes wrong |
| `restore <file> --test` | tries whether a backup is whole, and changes nothing |
| `restore <file> [--replace]` | puts a backup back into the data folder, with the server stopped; `--replace` moves what is there aside first |
| `check [--backups <folder>] [--max-age 26] [--quiet]` | tells what needs attention: the server, disk room, the certificate, [the client secret](../operations/login-at-the-host.md#before-the-client-secret-ends) and, with `--backups`, the age of the last backup in hours; ends with exit code 1 if anything does |

[Set up backups, logs and alerts](../security/backups-and-alerts.md) shows how to use the last four.

## Removing a user on a token host

`remove-user` removes the person from this server. To keep them from simply registering again, their record must also leave `.docs-editor/users.json` on the host:

- run the command with `DE_ADMIN_TOKEN` set to an editor's token, and it removes the record upstream too;
- or remove the record on the host yourself.

Removing the record on the host alone is enough as well: the server removes the person at its next fetch.

> [!NOTE]
> The admin commands are a temporary tool, and may change.
