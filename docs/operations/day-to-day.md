---
order: 5
tags: [operations]
---
# Day to day

What to do when, once the server runs. Most of it is nothing: people register themselves, drafts are committed, and old data is cleaned up without you.

In this page, `admin` stands for:

| | |
|---|---|
| Linux | `sudo -u docs-editor python3.14 -m app admin -c /srv/docs-editor/docs-editor.toml`, in `/srv/docs-editor/app-src` |
| Docker | `docker compose exec docs-editor python -m app admin -c /config/docs-editor.toml`, in `deploy/docker` |
| Kubernetes | `kubectl exec deploy/docs-editor -- python -m app admin -c /config/docs-editor.toml` |

## The calendar

| When | What |
|---|---|
| Every night, by itself | a backup |
| Every hour, by itself | `admin check`, which sends a message if something needs attention |
| Before [the client secret](login-at-the-host.md#before-the-client-secret-ends) ends, if people log in at the host | make a new one: you are told 30 days ahead |
| When a message comes | [When something is wrong](troubleshooting.md) |
| Every week | read [the security log](../security/operating-safely.md#reading-the-security-log): a minute |
| Every month | [update](#updating) the editor, Python, git and the system; look at [the dashboard](../reference/dashboard.md) and `admin usage` |
| Every month, the writers | go through [Documentation health](../using/reading-the-site.md#documentation-health) for pages due for a review and broken links |
| Every three months | try a backup with `restore --test`; send yourself a test message; go through `admin users` for people who left |
| Every year | put a backup back on another machine, for practice; read [Before going live](../security/operating-safely.md#before-going-live) again |

[Set up backups, logs and alerts](../security/backups-and-alerts.md) sets up the first two.

## Starting and stopping

| | Linux | Docker |
|---|---|---|
| Start | `sudo systemctl start docs-editor` | `docker compose up -d` |
| Stop | `sudo systemctl stop docs-editor` | `docker compose down` |
| Restart, after changing the configuration | `sudo systemctl restart docs-editor` | `docker compose restart` |
| Is it well? | `admin check` | `docker compose ps`, `admin check` |
| Logs | `journalctl -u docs-editor -f` | `docker compose logs -f` |

Stopping can take a while, because the server first commits what people were writing. Never use `kill -9`, or `docker kill`. Whoever is typing meanwhile loses nothing: their browser keeps the changes and sends them when the server is back. For a planned stop, choose a quiet moment and tell people.

Check a changed configuration before the restart: `python3.14 -m app check-config -c …`. The server doesn't start with a mistake in it.

## People

### Someone joins

- **Git host:** give them access to the repository there, and send them the address. They [log in there](login-at-the-host.md), or make a token and log in with it.
- **Kept by the server:** `admin invite`, and send them the code over a channel you trust. Whoever has it becomes an editor.

### Someone leaves

| Repository | Do |
|---|---|
| On a git host | take away their access there. Within `fetch_interval` (5 minutes) of the editor being open, their sessions end. To delete their working copy too: `admin remove-user <account>`, and remove their record from `.docs-editor/users.json` |
| Kept by the server | `admin remove-user <account>`: they are out at once |

`admin users` shows the account names. **Removing deletes their unpublished drafts on the server.** On a git host, what was pushed of the draft is still there, as a branch named `docs/…`. In any case, make a backup first if somebody may still need the work.

### Someone can't log in any more

- **Git host:** they log in there again, or make a new token and log in with it. Their work is still there. If nobody can, see [When something is wrong](troubleshooting.md#they-cant-log-in).
- **Kept by the server:** a lost access key or secret can't be shown again, and there is no reset. Let them publish or copy their work out if they are still logged in on another device. Then `admin remove-user`, and `admin invite` for a new start: what they hadn't published is deleted.
- **A lost laptop:** `admin sessions` and `admin end-sessions <account>`, and on a git host they revoke a token they pasted there. [A login at the host](login-at-the-host.md#who-is-logged-in-and-how) is over with its session.

### Someone's disk room is full

`admin usage` shows how much each person uses. Ask them to publish, and to empty the trash. Deleted files make room at once; what git keeps of earlier versions goes [within two hours](../security/operating-safely.md#limits). If the limit is simply too low, raise `quota_mb` and restart.

What is published counts for nobody: it is everyone's, on `main`. On a server-hosted repository it stays on your disk, so look at that now and then as well.

## Updating

Update every month, also when the editor itself hasn't changed: Python, git and the system get security fixes too.

There are no numbered versions: a version is a commit on `main`, such as `7804778`. Note the one you run, so that you can always say which it is, and go back to it.

**1. Read** what changed, and note the version you have:

```sh
sudo -u docs-editor git -C /srv/docs-editor/app-src rev-parse --short HEAD
sudo -u docs-editor git -C /srv/docs-editor/app-src fetch
sudo -u docs-editor git -C /srv/docs-editor/app-src log --oneline HEAD..origin/main
```

On GitHub, the newest commit should have a green tick: its tests, those that keep people apart included, have passed there. If it has none, take the newest one that has. Don't be the first to run a change that is an hour old, unless it mends something that is urgent.

**2. Try it beside the one that runs**, with your own Python and your own configuration. This takes about ten minutes, and the server goes on meanwhile:

```sh
sudo -u docs-editor git -C /srv/docs-editor/app-src worktree add --detach /srv/docs-editor/next origin/main
cd /srv/docs-editor/next
sudo -u docs-editor python3.14 -m unittest discover -s app/tests -t .        # ends with OK
sudo -u docs-editor python3.14 -m app check-config -c /srv/docs-editor/docs-editor.toml
cd .. && sudo -u docs-editor git -C /srv/docs-editor/app-src worktree remove --force /srv/docs-editor/next
```

With Docker, `IMAGE=docs-editor-next python3 deploy/docker/try.py` in a second clone does the same: it builds an image of that name and tries it, without touching your own.

**3. Make a backup** with `admin backup`.

**4. Update.**

Linux:

```sh
sudo apt update && sudo apt upgrade
sudo env UV_PYTHON_INSTALL_DIR=/opt/python "$(command -v uv)" python upgrade 3.14    # if Python came from uv
sudo systemctl stop docs-editor
sudo -u docs-editor git -C /srv/docs-editor/app-src merge --ff-only origin/main    # what you fetched and tried in steps 1 and 2
cd /srv/docs-editor/app-src
sudo -u docs-editor python3.14 -m app check-config -c /srv/docs-editor/docs-editor.toml
sudo systemctl start docs-editor
```

Docker:

```sh
git pull               # if it stops at your docs-editor.toml: git stash, git pull, git stash pop
docker compose build --pull --no-cache
docker compose up -d
```

Kubernetes: build the image the same way, push it with a new tag, and change the tag in the manifest.

**5. Look** whether it is well: `admin check`, then log in and open a page. Browsers get the new version when people load the page again.

### Going back to the version before

Stop the server, `git checkout <the version you noted>` in `app-src` (with Docker, build again), and start it. If the older version doesn't get along with the data, put back the backup from step 3. On a server-hosted repository that also takes back what was published since.

To return to the newest version later: `git checkout main && git pull`.

A version that doesn't know a setting refuses to start with it. Before you go back to one from before [logging in at the host](login-at-the-host.md), take `[login]` out of the configuration; whoever logged in that way logs in with a token.

## Growing

Signs that the server is getting too small: saving takes more than a second, the dashboard shows a core that is always busy, or memory near its limit.

1. **More people typing at once** than about 400: set [`workers`](../security/operating-safely.md#several-workers) to one less than the number of cores, and restart.
2. **Disk:** add room before it is 90% full. Then look at `quota_mb`, and how many backups are on the same disk.
3. **Memory:** in Docker, raise `mem_limit` in `compose.override.yaml`.

A bigger machine is the way to grow. A second server on the same data isn't possible.

## Moving to another machine

1. Set up the new machine up to and including the configuration and the certificate, but don't start it.
2. In the DNS, lower the lifetime of the name's record to 5 minutes, a day ahead.
3. Stop the old server, and make a backup with `admin backup`. With Docker: `docker compose down`, then `docker compose run --rm docs-editor admin -c /config/docs-editor.toml backup /backups`.
4. Copy the backup over, and put it back with `admin restore <file>`: see [Put a backup back](../security/backups-and-alerts.md#put-a-backup-back). The paths may be different on the new machine. Files outside the data folder aren't in it: make [a new server key](setting-up.md#2-a-user-its-folders-and-the-server-key) there, and bring [the client secret](login-at-the-host.md#the-secrets-file) yourself, if you have one.
5. Start the new server, and point the name to it.
6. Everyone logs in again. What they typed during the move is still in their browser and is sent then.
7. Set up the nightly backup and the check on the new machine. Keep the old one switched off for some weeks, then erase its disk: it holds sessions and stored tokens.

The same steps take you from Linux to Docker or back: a backup fits both.

**A new host name:** put both names in `public_hosts` for a while, with a certificate for both. If people log in at the git host, register [the new redirect address](login-at-the-host.md#the-redirect-address) there first. People log in again under the new name. Changes that a browser kept under the old name don't move, so let everyone finish and publish first.

## Changing where the repository lives

Accounts belong to one kind of host, so drafts and settings don't come along. **Everybody publishes first.** Then stop the server, and see whose drafts are left. This prints a line for each change that isn't published yet, starting with the account:

```sh
sudo -u docs-editor sh -c 'cd /srv/docs-editor/data/users && for w in */work; do git -C "$w" log --format="${w%/work}  %h %s" origin/main..HEAD; done'
```

`admin users` shows who that is. If it prints anything, start the server again and ask them to publish.

**From the server to a git host:**

1. Make an empty repository on the host.
2. With the server stopped and no drafts left, make a backup.
3. Push the published pages, with your own login for the host:

   ```sh
   sudo -u docs-editor git -C /srv/docs-editor/data/repos/docs.git push https://github.com/acme/handbook.git main
   ```

4. Set the old data folder aside, and make a new, empty one:

   ```sh
   sudo mv /srv/docs-editor/data /srv/docs-editor/data-before
   sudo install -d -o docs-editor -g docs-editor -m 700 /srv/docs-editor/data
   ```

5. [Connect the host](connect-your-git-host.md): its settings, `kind` and `url` in the configuration, and how people log in. Then start the server.
6. When all is well, clear the old records out of `.docs-editor/users.json` and delete `data-before`.

**From a git host to the server**, or **from one git host to another:** the same with a new data folder. For the server, bring `main` along as in [Set it up](setting-up.md#7-the-repository) and make invite codes; for another host, push the repository there, and go through [Connect your git host](connect-your-git-host.md) again. People's accounts are new there, so they choose their name and email once more.

## In an emergency

### The machine is gone

Follow [Moving to another machine](#moving-to-another-machine) from step 1, with the newest backup from your other place. On a git host you can even start with an empty data folder: published pages and the drafts that were pushed are on the host.

### Someone may have broken in

1. **Disconnect** the machine from the network, but keep its disk: it shows what happened.
2. **On a git host, everybody revokes their token there.** If people log in at the host: revoke [all logins of the app](login-at-the-host.md#who-is-logged-in-and-how), and its client secret. That is the step that matters most, because someone who controlled the running server could read the tokens of people who were working.
3. **Set up a new machine** with a backup from before the break-in. Don't repair the old one.
4. Get a **new certificate and key**, and have the old one revoked.
5. On a server-hosted repository, **remove everyone who seems wrong** in `admin users`. Access keys are stored only as hashes, but let people with a secret they use elsewhere change it there.
6. **Look at what was published** since then: `git log main`.

If only a copy of the data folder may have leaked, stop the server, replace the server key (delete `data/secrets/server.key`, or put a new one in your `key_file`), and start it again: everyone logs in anew. If the copy held the old server key too, which it did unless you [keep it apart](../security/token-store.md#the-server-key), everybody also revokes their token on the host: together with a cookie, such a copy still opens the tokens that were in it. [How tokens are kept](../security/token-store.md) says what someone can and can't do with such a copy.

### Something wrong was published

Nothing is lost: every version is in git. Open the page's [history](../git/history.md) and restore the one before, then publish.

## Shutting it down for good

1. Everyone publishes, or exports what they want to keep.
2. Server-hosted: take the repository with you with `git clone --mirror data/repos/docs.git`, run as the server's user. It is ordinary git, and any host accepts it.
3. Stop the server and switch off its cron lines, monitoring and DNS name.
4. On a git host, people revoke the tokens they made for it, and you delete [the server's registration](login-at-the-host.md) there.
5. Erase the data folder **and the backups**: they hold names, email addresses and unpublished pages.
