---
order: 2
---
# Run a server for a team

On a server, the docs editor serves a team over HTTPS. Everyone logs in with their own credentials, and every editor works in a working copy of their own on the server, so nobody sees anyone else's changes before they are published.

This page is the short path. For every step in full, and for other situations (a reverse proxy, a private network, Kubernetes, no internet), see the [setup and operations guide](../operations/README.md). The full set of settings is in [Configuration](../reference/configuration.md), and [Operating it safely](../security/operating-safely.md) covers limits, logs and a checklist before going live. When it runs, [set up backups, logs and alerts](../security/backups-and-alerts.md).

One server with 4 cores handles about 1000 people with the editor open, up to about 400 of them typing at the same time: see [How many people it handles](../security/operating-safely.md#how-many-people-it-handles). For more people typing at once, give it [several workers](../security/operating-safely.md#several-workers).

To run it in a container instead, see [Run it with Docker](run-with-docker.md).

## 1. A user, a folder and a key

Run the server as its own, unprivileged OS user. It refuses to start as root.

```sh
sudo useradd --system --create-home --home-dir /srv/docs-editor docs-editor
sudo chmod 755 /srv/docs-editor
sudo -u docs-editor git clone https://github.com/<you>/md-editor.git /srv/docs-editor/app-src
sudo install -d -o docs-editor -g docs-editor -m 700 /srv/docs-editor/data /srv/docs-editor/certs
sudo install -d -m 755 /etc/docs-editor
openssl rand -hex 32 | sudo install -m 400 -o docs-editor /dev/stdin /etc/docs-editor/server.key
```

The last two make [the server key](../security/token-store.md#the-server-key), which protects the logins and tokens the server keeps, outside the data folder.

Everything the server writes goes into its data folder, private to that user: files are `0600` and folders `0700`. A data folder that others can open is closed at start-up, with a warning.

## 2. A certificate

The server speaks HTTPS itself (TLS 1.2 or newer), so it needs a certificate for the host name people use, and its key:

```sh
sudo install -o docs-editor -g docs-editor -m 600 fullchain.pem privkey.pem /srv/docs-editor/certs/
```

The default port is 8443, so the server never needs root. To serve on 443, see [Start it](../operations/setting-up.md#5-start-it) in the guide, and list the plain host name in `public_hosts`.

## 3. Choose where the documentation lives

The `upstream` section of the configuration decides where the repository is and how people log in:

| `upstream.kind` | The repository | How people log in | Who may edit |
|---|---|---|---|
| `github`, `gitlab`, `gitea`, `azure` | on that host (`upstream.url`) | their own token for the host, or a button once you have [set it up](../operations/login-at-the-host.md) | whoever has write access there; read access makes a viewer |
| `hosted` | a bare repository the server keeps itself | an invite code, then an access key or their own secret | everyone who registered |

[Connect your git host](../operations/connect-your-git-host.md) has the steps for each.

## 4. The configuration

Start from the example in the source (`app/docs/config.example.toml`):

```toml
[server]
public_hosts = ["docs.example.com"]
tls_cert = "/srv/docs-editor/certs/fullchain.pem"
tls_key = "/srv/docs-editor/certs/privkey.pem"
data_dir = "/srv/docs-editor/data"
key_file = "/etc/docs-editor/server.key"

[upstream]
kind = "github"
url = "https://github.com/example/handbook.git"
branch = "main"
```

`public_hosts` must list exactly the names people reach the server by: any other `Host` header is refused.

## 5. Start it

From the source folder, `/srv/docs-editor/app-src`:

```sh
sudo -u docs-editor python3.14 -m app serve -c /srv/docs-editor/docs-editor.toml
```

For production, run it as a systemd service: [Operating it safely](../security/operating-safely.md#a-systemd-service) has a hardened unit file.

## 6. Let people in

- **On a token host**, send people the address. They log in with a token for the host, or [with a button](../operations/login-at-the-host.md) that you set up once: the first time, an editor is asked for their display name and commit email, and is added to the repository's users file. See [Accounts and login](../security/accounts-and-login.md).
- **On a server-hosted repository**, make an invite code for each person:

  ```sh
  sudo -u docs-editor python3.14 -m app admin -c /srv/docs-editor/docs-editor.toml invite
  ```

  They register with it and choose between an access key the server makes for them and a secret of their own.

## Next

- [Your first change](your-first-change.md)
- [Admin commands](../reference/admin-commands.md)
