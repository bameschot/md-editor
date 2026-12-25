---
order: 3
---
# Run it with Docker

The repository has a `Dockerfile` for the [server](run-a-server.md), and in `deploy/docker/` a compose file and a configuration to start from. The image holds Python, git and the editor, runs as a user of its own (10001, never root), and writes only to `/data`.

## 1. The configuration

```sh
git clone https://github.com/<you>/md-editor.git
cd md-editor/deploy/docker
```

Edit `docs-editor.toml` there. At least `public_hosts` has to be the name people will use:

```toml
[server]
public_hosts = ["docs.example.com"]
```

It starts with a repository the server keeps itself. For one on GitHub, GitLab, Gitea or Azure DevOps, set `kind` and `url` under `[upstream]`: see [Git hosts and tokens](../git/hosts.md). Leave the paths as they are: they are the ones inside the container.

## 2. A certificate

The container serves HTTPS itself. Put the certificate for that name, and its key, in `certs/`, readable by the container's user:

```sh
mkdir -p certs
sudo install -o 10001 -g 10001 -m 600 fullchain.pem privkey.pem certs/
```

A renewed pair, copied there the same way, is picked up within a minute.

**Behind a reverse proxy** that serves HTTPS, leave the certificate out instead: remove `tls_cert` and `tls_key`, set `proxy = true` and `trusted_proxies` to the network the proxy reaches the container from, and publish the port to the proxy only.

## 3. Start it

```sh
docker compose up -d --build
docker compose ps        # "healthy" once it answers
docker compose logs -f
```

It is now at `https://docs.example.com`, on port 443. To use another port, change `443:8443` in `compose.yaml` and list the name with that port in `public_hosts`.

## 4. Let people in

With a server-hosted repository, make an invite code for each person:

```sh
docker compose exec docs-editor python -m app admin -c /config/docs-editor.toml invite
```

For [the dashboard](../reference/dashboard.md) at `/admin/`, make a password:

```sh
docker compose exec docs-editor python -m app admin -c /config/docs-editor.toml dashboard-password
```

The other [admin commands](../reference/admin-commands.md) work the same way.

## Looking after it

- **Data.** Everything the server keeps is in the volume `data`, mounted at `/data`. Containers can be thrown away; this can't. What to back up: [Backups](../security/operating-safely.md#backups).
- **One container.** Never run two containers on the same volume: the second one refuses to start. For more people, raise `workers` instead: see [Several workers](../security/operating-safely.md#several-workers).
- **Stopping.** The server commits what was waiting first, so give it time: `compose.yaml` allows 3 minutes, a plain `docker stop` only 10 seconds (use `docker stop -t 180`).
- **Updating.** `git pull`, then `docker compose up -d --build`. Sessions, drafts and settings carry over.
- **Hardening.** `compose.yaml` runs it with a read-only file system, without capabilities, and without a way to gain privileges.

`python3 deploy/docker/try.py` builds the image and tries all of this: people register and save over HTTPS on three workers, and find their pages again in a new container. GitHub runs it on every push.
