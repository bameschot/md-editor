---
order: 6
tags: [operations]
---
# When something is wrong

Start with these three. They explain most problems:

```sh
sudo -u docs-editor python3.14 -m app check-config -c /srv/docs-editor/docs-editor.toml
sudo -u docs-editor python3.14 -m app admin -c /srv/docs-editor/docs-editor.toml check
journalctl -u docs-editor -n 100
```

Run them in `/srv/docs-editor/app-src`. With Docker: `docker compose run --rm docs-editor check-config -c /config/docs-editor.toml`, `docker compose exec docs-editor python -m app admin -c /config/docs-editor.toml check` and `docker compose logs --tail 100`.

## It doesn't start

| It says | Do |
|---|---|
| `docs-editor needs Python 3.14 or newer` | another Python was used: write `python3.14`, and its full path in the unit file |
| `don't run the server as root` | start it as its own user: `sudo -u docs-editor …`, or `User=` in the unit |
| `config: …` | the configuration has a mistake; the message names the setting |
| `config: upstream.url …`, after an update | newer versions refuse addresses with which nobody could log in. The message mostly has the right one: see [Connect your git host](connect-your-git-host.md) |
| `server.key_file: no file at …` | the server key isn't where the configuration says: [make one](setting-up.md#2-a-user-its-folders-and-the-server-key). Everybody logs in again |
| `no file at …`, `can't be read by this user` | the certificate isn't there, or doesn't belong to the server's user (Docker: 10001) |
| `another server is running on the data folder` | it runs already, perhaps by hand in a terminal, or in a container that is still stopping |
| `Permission denied`, with a port below 1024 | see [port 443](setting-up.md#5-start-it) |
| `Address already in use` | another program has the port: `sudo ss -ltnp` shows which |
| `Operation not permitted: '/data'` | the data folder belongs to someone else. Give it to the server's user, or use a folder inside the volume (`/data/editor`) |
| systemd says `status=226/NAMESPACE` | a folder in `ReadWritePaths` isn't there: make the data folder first |

## People can't reach it

| They see | Because | Do |
|---|---|---|
| nothing, or a timeout | the firewall, the DNS, or the wrong port | try `curl -v https://docs.example.com/healthz` from outside, then on the server itself |
| a certificate warning | expired, for another name, or without its chain | use `fullchain.pem`, not `cert.pem`; see [certificates](https-and-networks.md#the-server-serves-https-itself) |
| "This server has another name", or `unknown host name` | the name isn't in `public_hosts`, or the proxy changes the `Host` header | add the name exactly as people type it, with the port if it isn't 443 |
| `this server is reached through its proxy` | the request didn't come from an address in `trusted_proxies` | the log names the address: add it, if it is your proxy |
| `the proxy must pass on HTTPS requests only` | `X-Forwarded-Proto: https` is missing | set it in [the proxy](https-and-networks.md#behind-a-reverse-proxy) |
| 502 or 504 from the proxy | the server is down, or the proxy asks the wrong address | `systemctl status docs-editor` |
| 503 | all connections are in use | see [Growing](day-to-day.md#growing). If one address has most of them, limit it in the proxy |

## They can't log in

| They see | Do |
|---|---|
| `the host rejected this token` | it expired, was revoked, or was copied only partly: they make a new one |
| `could not check the token with the host` | the server can't reach the host: see [below](#the-git-host-cant-be-reached) |
| `The main branch is protected, so a pull request that adds you was opened` | somebody merges that pull request, then they log in again |
| "You can't open … yet" | the page names their account and [what they can try](../security/accounts-and-login.md#when-you-have-no-access). Otherwise give the account access on the host. On GitHub, see also whether [the app](login-at-the-host.md#github) is installed on the repository, or whether the organisation still has to approve their token |
| "You came back from GitHub as …" | their browser is signed in at the host as somebody else. They try again and choose the right account there, or at GitLab, Gitea and Forgejo sign out first |
| no Edit button, but **Read only** | the host lets them read, not write. Give them write access there; then they choose **I have access now** |
| `… doesn't accept this server's registration` | the client id, the client secret or the redirect address isn't what the host has; the log says which. Most often the secret has ended: put a new one into `client_secret_file` |
| `redirect_uri` or `AADSTS50011`, on the host's own page | register the redirect address that `check-config` prints, letter for letter |
| `let you in, but the repository's host doesn't accept the login`, `does it have the permission Code` | [the app's permissions](login-at-the-host.md#azure-devops-with-single-sign-on) in Entra ID are missing something, or nobody agreed to them yet |
| on Azure DevOps, **Ask for review** doesn't find a colleague | the login can't read the project's teams: [give the app `vso.project`](login-at-the-host.md#azure-devops-with-single-sign-on), or tick *Project and Team (read)* on the token. The colleague also has to be in one of the project's teams |
| `that login was not started in this browser` | it took longer than ten minutes, or was started in another window since: press the button again |
| `the invite code is unknown, used or expired` | make a new one with `admin invite` |
| `too many attempts; wait a minute` | wait. If many people share one address, such as an office, raise [`login_limit`](../reference/configuration.md#server). If it happens to everyone at once behind a proxy, the server sees all people as one address: check `X-Forwarded-For` in the proxy |
| the login page again and again | cookies are blocked, or two editors share one host name on different ports: give each [its own name](setting-up.md#several-repositories) |

## Everybody who logged in at the host is thrown out, or can't publish

When it happens to many people within a few hours, look into the log for `refuses this server's own registration`. The client secret has ended, was deleted at the host, or `client_id` was changed: [put it right](login-at-the-host.md#before-the-client-secret-ends), and people go on, or log in once more. Nothing they typed is lost.

When it is one person, the host no longer renews their login: they were disabled, changed their password where the company ends logins then, or revoked the app. They log in again.

## Saving or publishing doesn't work

| What happens | Do |
|---|---|
| "offline", or changes that keep waiting | the browser can't reach the server. Nothing is lost; it sends them later |
| Others' changes and presence appear late or never | the proxy holds events back: switch buffering off |
| A large picture is refused | over 20 MB it is the editor's own limit. Below that, the proxy's: allow 25 MB |
| The person's disk room is full | [quota](day-to-day.md#someones-disk-room-is-full) |
| `many people are publishing right now` | try again in a moment |
| `the host could not merge the pull request` | the message has the host's reason. Often squash merging isn't allowed, or a review or check is missing |
| `your login was just renewed: try again` | press **Publish** once more |
| `a permission is missing` | [the app's permissions](login-at-the-host.md) at the host, or the token's: reading and writing code, and pull requests |
| `log in again to publish` | the token has expired: they log in with a new one, and the draft is still there |

## The git host can't be reached

Try both of the ways in which the server connects, as the server's user:

```sh
sudo -u docs-editor git ls-remote https://github.com/acme/handbook.git
sudo -u docs-editor python3.14 -c "import urllib.request; print(urllib.request.urlopen('https://api.github.com/').status)"
```

A private repository asks for a login in the first one, which is fine: it was reached. If you use a company proxy or your own authority, set the same variables in this terminal first; the server itself needs [settings in two places](https-and-networks.md#out-through-a-company-proxy). `certificate verify failed` is about [your own authority](https-and-networks.md#a-git-host-with-a-certificate-from-your-own-authority).

While the host is away, people go on writing. Drafts are pushed and publishing works again once it is back.

## Messages from `admin check`

| It says | Do |
|---|---|
| the server doesn't answer | `systemctl status docs-editor` (or `docker compose ps`), then its log |
| the disk is nearly full | look for old backups, a `before-restore-…` folder in the data folder, and logs. **Never delete anything else in the data folder by hand**, above all not in `mirror.git`: everyone's working copy depends on it |
| the certificate expires | the renewal failed: run it by hand and read what it says. With certbot: `sudo certbot renew` |
| the client secret for logins ends, or its file can't be read | [put a new one there](login-at-the-host.md#before-the-client-secret-ends) before it does: after that, nobody can log in |
| the last backup is too old, or there is none | run the backup command from cron by hand, without `--quiet` |

## Asking for help

Note the version (`git rev-parse --short HEAD` in `app-src`), how it is deployed, what `check-config` prints, and the lines of the log around the moment. The log has no tokens or page text, but it does have names of pages, accounts and addresses: read it before you share it.
