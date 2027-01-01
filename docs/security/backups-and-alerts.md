---
order: 6
tags: [security, operations]
---
# Set up backups, logs and alerts

Do this once, before people start using the server. It takes about half an hour, and at the end:

- a backup is made every night, and you have seen that it can be put back;
- the logs can't fill the disk;
- you get a message when something needs attention, without looking.

The examples use cron, which nearly every Linux server has. Each step shows both ways to run the server:

- **systemd**: the server runs as the user `docs-editor`, with its configuration in `/srv/docs-editor/docs-editor.toml`, as in [Run a server for a team](../getting-started/run-a-server.md);
- **Docker**: with `deploy/docker/compose.yaml`, as in [Run it with Docker](../getting-started/run-with-docker.md). The examples assume the repository is in `/srv/md-editor`.

## 1. A folder for the backups

Not inside the data folder: the command refuses that. Best on another disk.

**systemd**

```sh
sudo install -d -o docs-editor -g docs-editor -m 700 /srv/docs-editor/backups
```

**Docker** (`compose.yaml` mounts it as `/backups`)

```sh
cd /srv/md-editor/deploy/docker
sudo install -d -o 10001 -g 10001 -m 700 backups
docker compose up -d
```

## 2. Make a backup, and try it

The server keeps running. While someone's folder is read, that person's saves wait: usually well under a second, about 4 seconds for a folder of 200 MB. Nobody else notices anything.

**systemd**

```sh
cd /srv/docs-editor/app-src
sudo -u docs-editor python3.14 -m app admin -c /srv/docs-editor/docs-editor.toml backup /srv/docs-editor/backups
```

**Docker**

```sh
docker compose exec docs-editor python -m app admin -c /config/docs-editor.toml backup /backups
```

It prints the name of the file, such as `docs-editor-20261225-021700.tar.gz`. Now try whether it could be put back. This unpacks it beside itself, checks every repository in it, and deletes what it unpacked, so the disk needs room for that:

**systemd**

```sh
sudo -u docs-editor python3.14 -m app admin -c /srv/docs-editor/docs-editor.toml restore /srv/docs-editor/backups/docs-editor-20261225-021700.tar.gz --test
```

**Docker**

```sh
docker compose exec docs-editor python -m app admin -c /config/docs-editor.toml restore /backups/docs-editor-20261225-021700.tar.gz --test
```

It should say that the backup is whole. Do this again every few months.

### What is in it

| In a backup | Not in it |
|---|---|
| the published repository, and the shared copy of the git host | sessions, and the host tokens people logged in with |
| everyone's working copy: drafts, trash and settings, also what isn't committed yet | invite codes nobody used yet |
| who is registered, and the hashes of access keys and secrets | the configuration file and the certificate: keep a copy of those yourself |

Nobody can log in with what is in a backup. It does hold unpublished pages and people's names and email addresses, so keep it as private as the server.

## 3. Every night

This keeps the last 14 backups. A backup is as large as the data folder or a little smaller, so check that there is room for them. The oldest is deleted only after the new one is complete.

**systemd**: put this in `/etc/cron.d/docs-editor`, with your own address:

```text
MAILTO=you@example.com
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
17 2 * * * docs-editor cd /srv/docs-editor/app-src && python3.14 -m app admin -c /srv/docs-editor/docs-editor.toml backup /srv/docs-editor/backups --keep 14 --quiet
```

(Without the `PATH` line cron looks only in `/usr/bin` and `/bin`, and may not find Python 3.14.)

**Docker**: the same file, with this as its last line instead:

```text
17 2 * * * root cd /srv/md-editor/deploy/docker && docker compose exec -T docs-editor python -m app admin -c /config/docs-editor.toml backup /backups --keep 14 --quiet
```

With `--quiet` it says something only when it goes wrong, and cron mails what a command says. That needs a mail program on the server; without one, see [step 6](#6-a-message-when-something-is-wrong).

## 4. A copy somewhere else

Backups on the same machine don't help when the machine is lost, stolen or broken into. Let **another machine fetch them**, so that someone who takes over the server can't delete the copies as well. Only the folder's owner can read it, so the other machine gets a key that lets it read this one folder as that owner, and do nothing else.

**On the other machine**, as the user that will fetch them, make a key for this and nothing else:

```sh
ssh-keygen -t ed25519 -N "" -C docs-backup -f ~/.ssh/docs-backup
cat ~/.ssh/docs-backup.pub
```

**On the server, systemd**: put that line in place of `ssh-ed25519 AAAA… docs-backup`. `rrsync` comes with `rsync`, and hands out the folder read-only. The files belong to root, so that the server itself can't change who may come in:

```sh
sudo apt install rsync
sudo install -d -m 755 /srv/docs-editor/.ssh
echo 'restrict,command="/usr/bin/rrsync -ro /srv/docs-editor/backups" ssh-ed25519 AAAA… docs-backup' \
  | sudo tee /srv/docs-editor/.ssh/authorized_keys
```

**On the server, Docker**: the files belong to user 10001, so make an account with that number. The line then names the folder of your Compose file:

```sh
sudo apt install rsync
sudo useradd --system --uid 10001 --create-home --home-dir /srv/docs-backup docs-backup
sudo chmod 755 /srv/docs-backup
sudo install -d -m 755 /srv/docs-backup/.ssh
echo 'restrict,command="/usr/bin/rrsync -ro /srv/md-editor/deploy/docker/backups" ssh-ed25519 AAAA… docs-backup' \
  | sudo tee /srv/docs-backup/.ssh/authorized_keys
```

**On the other machine again**, fetch them (with Docker, as `docs-backup@…`), and see that the key opens nothing else:

```sh
mkdir -p -m 700 ~/docs-editor-backups
rsync -a --ignore-existing -e "ssh -i ~/.ssh/docs-backup" docs-editor@docs.example.com: ~/docs-editor-backups/
ls -l ~/docs-editor-backups
ssh -i ~/.ssh/docs-backup docs-editor@docs.example.com ls /      # has to be refused
```

`--ignore-existing` never touches a copy you have, so somebody on the server can't spoil the older ones. Put the `rsync` line into that user's crontab, some time after the nightly backup, with a second one that clears up:

```text
30 4 * * * rsync -a --ignore-existing -e "ssh -i ~/.ssh/docs-backup" docs-editor@docs.example.com: ~/docs-editor-backups/
50 4 * * * find ~/docs-editor-backups -name 'docs-editor-*.tar.gz' -mtime +90 -delete
```

The copies hold names, email addresses and unpublished pages: the other machine's disk should be encrypted. If they go to a storage service, encrypt them first; `restic` and `borg` do that by themselves.

Keep a copy of the configuration file there too, but not of the server key or the client secret.

## 5. Logs that can't fill the disk

**Docker**: `compose.yaml` keeps ten files of at most 50 MB, about 500 MB in all; the oldest is deleted. That holds for a container that is made anew: `docker compose up -d` does that when `compose.yaml` changed. If you must keep security events for longer, send the logs to a log server.

**systemd**: the journal limits itself, by default to 10% of the disk and 4 GB. To choose another limit, put this in `/etc/systemd/journald.conf.d/size.conf` and run `sudo systemctl restart systemd-journald`:

```ini
[Journal]
SystemMaxUse=1G
```

## 6. A message when something is wrong

`check` looks at the server from outside and tells what needs attention:

- the server doesn't answer, or says that it isn't well;
- less than 10% of the disk is left, for the data or for the backups;
- the certificate expires within 14 days;
- the client secret for [logins at the git host](../operations/login-at-the-host.md#before-the-client-secret-ends) ends within 30 days, or can't be read;
- the last backup is more than 26 hours old, or there is none (with `--backups`).

It ends with exit code 1 if there is anything. Try it by hand first; it should say `all is well`. Then let it run every hour, with one more line in `/etc/cron.d/docs-editor`:

**systemd**

```text
5 * * * * docs-editor cd /srv/docs-editor/app-src && python3.14 -m app admin -c /srv/docs-editor/docs-editor.toml check --backups /srv/docs-editor/backups --quiet
```

**Docker**

```text
5 * * * * root cd /srv/md-editor/deploy/docker && docker compose exec -T docs-editor python -m app admin -c /config/docs-editor.toml check --backups /backups --quiet
```

### Without mail

To get a message on your phone or in a chat instead, save this as `/usr/local/bin/docs-editor-alert`, with the address of a service that takes plain text, such as [ntfy](https://ntfy.sh):

```sh
#!/bin/sh
# Runs the command it is given. If that fails, what it said is sent.
out=$("$@" 2>&1) && exit 0
curl -fsS --max-time 20 --data-binary "docs editor: ${out:-the check failed}" https://ntfy.example.com/docs-editor
```

Make it executable (`sudo chmod 755 /usr/local/bin/docs-editor-alert`), and put its full path before the command in both cron lines, right after the `&&`: `&& /usr/local/bin/docs-editor-alert python3.14 -m app …`. The messages hold no page text, names or secrets. Try it:

```sh
docs-editor-alert sh -c "echo a test; exit 1"
```

## 7. Someone who watches the server from outside

A server that is down, or has lost its network, can't tell you so. Have a monitoring service, or another machine of yours, ask for this address every few minutes:

```text
https://docs.example.com/healthz
```

It answers with status 200 and `{"ok": true}` while the server is well, and needs no login. Let the service check the certificate too, if it can: behind a reverse proxy `check` doesn't see that one.

## Put a backup back

The server must be stopped, and what it has now is kept: `--replace` moves it into a folder `before-restore-…` inside the data folder. The backup is checked before anything is touched. The disk needs room for both.

> [!WARNING]
> Put back only a backup that nobody else could change. Keep them where only the server's administrators can write. A changed one could add editors or alter pages. It can't bring programs: links are refused, and git's hooks, filters and other settings that name a program are left out. If `restore` says it **left something out** that you didn't set yourself, don't start the server with it: use another backup.

**systemd**

```sh
sudo systemctl stop docs-editor
cd /srv/docs-editor/app-src
sudo -u docs-editor python3.14 -m app admin -c /srv/docs-editor/docs-editor.toml restore /srv/docs-editor/backups/docs-editor-20261225-021700.tar.gz --replace
sudo systemctl start docs-editor
```

**Docker**

```sh
docker compose down
docker compose run --rm docs-editor admin -c /config/docs-editor.toml restore /backups/docs-editor-20261225-021700.tar.gz --replace
docker compose up -d
```

**On a new machine**, install the server first, put the configuration and the certificate in place, and do the same before you start it. The data folder may have another path than before.

Afterwards:

- **Everyone logs in again**, with the access key, secret or token they had. Invite codes from before are gone: make new ones.
- **What was saved or published since the backup is missing** on a server-hosted repository. On a git host, everything published is still there and is fetched when the first editor logs in.
- **People you removed since the backup may be back.** Remove them again: see [Removing a user](../reference/admin-commands.md).
- **Changes that wait in someone's browser** are sent when they log in. A page that is different now is merged or shown as a conflict, not overwritten.
- When all is well, delete the `before-restore-…` folder.
