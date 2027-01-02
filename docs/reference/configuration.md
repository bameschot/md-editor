---
order: 1
---
# Configuration

## Local mode

```sh
python3 -m app local <checkout> [--port N] [--data DIR] [--no-browser]
```

| Option | Default | |
|---|---|---|
| `<checkout>` | (required) | the git checkout to edit |
| `--port N` | a free port | a fixed port, to bookmark (the printed link still has to be used once) |
| `--data DIR` | `~/.docs-editor` | where the editor keeps its own state (`DIR/local`: settings, pins, tabs, the session) |
| `--no-browser` | | only print the link |

Local mode has no configuration file.

## Server mode

```sh
python3 -m app serve -c docs-editor.toml
```

The configuration is a TOML file; there is no default location, so name it with `-c`. Relative paths in it are resolved from the file's folder.

Check a configuration before using it:

```sh
python3 -m app check-config -c docs-editor.toml
```

It says what the file means (where the server listens, which repository, where a login's token is checked) or lists every mistake. The server refuses to start with any of them:

- a section or setting it doesn't know, usually a typo (`[upstrem]`, `open_registraton`), with the name it probably meant;
- a value of the wrong type: `true`/`false` and numbers go without quotes, so `open_registration = "false"` is refused rather than read as on;
- a number out of range (a port above 65535, `session_idle_hours = 0`, fewer than 16 connections);
- a certificate or key file that isn't there or can't be read, a `public_hosts` entry that is a URL rather than a host name, `url` or `api` set for a `hosted` repository.

```toml
[server]
bind = "0.0.0.0"
port = 8443
public_hosts = ["docs.example.com"]
tls_cert = "certs/fullchain.pem"
tls_key = "certs/privkey.pem"
data_dir = "data"
open_registration = false
session_idle_hours = 24
session_max_days = 7
login_limit = 10
quota_mb = 500
max_connections = 2000
workers = 1
max_body = 1048576
commit_interval = 600
presence_interval = 10

[upstream]
kind = "github"
url = "https://github.com/acme/docs.git"
# api = "https://api.github.com"
branch = "main"
fetch_interval = 300

# [login]
# client_id = "Iv23liExample"
# client_secret_file = "/etc/docs-editor/client-secret"

[site]
templates = "templates"
# title = "Acme Handbook"                  # instead of the repository's name
# text = "How we work at Acme"
# logo = "logo.png"
# help = "mailto:docs@example.com"

[log]
level = "info"
format = "text"
```

### `[server]`

| Setting | Default | |
|---|---|---|
| `public_hosts` | (required) | the host names (optionally `host:port`) people reach the server by. Any other `Host` header is refused, which blocks DNS rebinding. |
| `tls_cert`, `tls_key` | (required without a proxy) | the certificate chain and its key. A renewed pair is picked up within a minute, or on SIGHUP. |
| `bind`, `port` | `0.0.0.0`, `8443` | where to listen: an IPv4 or IPv6 address (`::` is IPv6 and, where the system allows, IPv4 too), and a port from 1 to 65535. In `public_hosts`, write IPv6 addresses in brackets: `[2001:db8::1]:8443`. |
| `proxy` | `false` | behind a reverse proxy that serves HTTPS. The server then speaks plain HTTP (unless `tls_cert` is set), accepts connections only from `trusted_proxies`, refuses requests the proxy didn't receive over HTTPS (`X-Forwarded-Proto`), and takes the client address from `X-Forwarded-For`. |
| `trusted_proxies` | | with `proxy`: the proxy's addresses or networks, like `["127.0.0.1", "10.0.0.0/8"]` |
| `data_dir` | `data` | everything the server keeps: secrets, sessions, the mirror, working copies. See [Backups](../security/operating-safely.md#backups). |
| `key_file` | `secrets/server.key` in `data_dir` | the server key in a file of its own, so that a copy of the data folder is worth nothing: 32 random bytes or 64 hexadecimal digits. The server doesn't make this file; see [The server key](../security/token-store.md#the-server-key). |
| `quota_mb` | `500` | disk room per editor: their working copy, its own git objects (every saved version, until housekeeping clears it), their trash. `0` turns it off. |
| `session_idle_hours` | `24` | a session ends after this long unused (1 to 8760). A page that only stands open doesn't count as use. |
| `session_max_days` | `7` | and at the latest this long after login (1 to 3650) |
| `publish_login_hours` | `72` | publishing asks for a new login, in the page, when the last one is longer ago than this (0 to 8760). `0` turns it off. |
| `login_limit` | `10` | logins and registrations a minute from one network address, right ones included (1 to 1000). Raise it when many people share one address, such as an office. However high it is, no more than 10 of them may be wrong. |
| `max_connections` | `2000` | requests in progress at once (16 to 10000); more connections are dropped. Open pages' event streams have as many slots again, apart from these, and a connection left idle between requests is closed after 5 seconds. It is far above what one server handles on standard Python: see [How many people it handles](../security/operating-safely.md#how-many-people-it-handles). |
| `workers` | `1` | processes that share the work (1 to 32), for more people typing at once than one can handle. `max_connections` is divided between them. See [Several workers](../security/operating-safely.md#several-workers). |
| `max_body` | 1 MiB | request size for everything but saving pages (5 MiB) and pictures (20 MiB); 64 KiB to 64 MiB |
| `commit_interval` | `600` | an editor's changes are committed this many seconds after the first of them (10 to 600). Saving doesn't wait for it; the backup on the host does. While a draft is in review, they are after 30 seconds, if that is sooner. Shorter gives more steps in a page's history and more work for the server. |
| `presence_interval` | `10` | seconds between updates about who else has which page open (1 to 60) |
| `open_registration` | `false` | server-hosted repositories only: register without an invite code. Anyone who can reach the server becomes an editor, so use it on trusted networks only. |

### `[upstream]`

| Setting | Default | |
|---|---|---|
| `kind` | `hosted` | `github`, `gitlab`, `gitea` (also Forgejo), `azure`, or `hosted` (a bare repository in `data/repos/docs.git`). [Connect your git host](../operations/connect-your-git-host.md) has the steps for each. |
| `url` | | the repository's https address (token hosts), without a name or password in it. One that can't work with this `kind` is refused, with what to write instead. |
| `api` | from `url` | the host's API address, where every login's token is sent. Left out, it is on the repository's own host: `api.github.com` for github.com, `https://<host>/api/v3` for GitHub Enterprise Server, `/api/v4` for GitLab, `/api/v1` for Gitea, `dev.azure.com` for Azure DevOps. Set it when your host's API lives elsewhere, or when a GitLab or Gitea is under a path, like `https://example.com/git/api/v1`. It comes from this file only, never from a request. |
| `branch` | `main` | the published branch |
| `fetch_interval` | `300` | seconds between fetches while someone has the editor open (30 to 86400). Host access is checked again at each; a viewer's at most once per interval, when they read. While a draft is in review, its editor fetches once a minute, without that check. |
| `token_max_days` | `0` | take only tokens that expire within this many days (GitHub and GitLab, which say so; 0 to 3650). `0`: any, also one without an expiry date, with a warning. It counts at login: to apply it to everybody now, end the sessions there are (`admin end-sessions`). |
| `classic_tokens` | `true` | `false`: refuse GitHub's classic tokens, which reach every repository of their owner; fine-grained ones only |

### `[login]`

For [logging in at the git host](../operations/login-at-the-host.md). Without this section, people log in with tokens.

| Setting | Default | |
|---|---|---|
| `methods` | `["oauth", "token"]` | how people may log in: `"oauth"` at the host, with a button; `"token"` by pasting a token. Leave `"token"` out to take none. |
| `client_id` | (required) | the client id of the docs editor's registration at the host |
| `client_secret_file` | (required) | a file with the client secret, on one line. Read each time it is used. |
| `client_secret_expires` | | the day on which the secret ends, like `"2028-12-31"`: the log has a warning from 30 days before, at the start and daily |
| `tenant` | (required for `azure`) | the id or domain of your tenant in Microsoft Entra ID. `common` and the like, which let in anybody with a Microsoft account, are refused. |
| `scope` | what the editor needs | what to ask the host for instead |

### `[site]`

| Setting | Default | |
|---|---|---|
| `templates` | `templates` | the repository folder holding page templates; left out of the navigation |
| `title` | the repository's name | the docs' own name, like `"Acme Handbook"`: on the login page, the site, in the editor and in exports. At most 60 characters. |
| `text` | the repository | a line below it on the login page, at most 200 characters |
| `logo` | the editor's | a picture file (PNG, JPEG, WebP, AVIF or GIF, 256 KB at most), shown up to 220 × 64 pixels large on the login page and small on the site. Read at the start. Choose one that can be seen on light and on dark. |
| `help` | | where people find help with logging in: an https address, or `"mailto:docs@example.com"` |

Everybody who can reach the server sees these four, also without a login.

### `[log]`

| Setting | Default | |
|---|---|---|
| `level` | `info` | `debug`, `info`, `warning` or `error` |
| `format` | `text` | `text`, or `json`: one object per line with `time`, `level`, `logger`, `message` (and `error` with a traceback), for log collectors. Logs go to standard error either way. |

## Requirements

- Linux or macOS. On Windows, use WSL or [Docker](../getting-started/run-with-docker.md).
- Python 3.14 or newer, with `hashlib.scrypt` (every normal build has it). The free-threaded build, `python3.14t`, works too and handles [more people at once](../security/operating-safely.md#python-without-the-gil).
- `git` 2.38 or newer on the `PATH`.
- For a server: a TLS certificate and key, or a reverse proxy that serves HTTPS.
