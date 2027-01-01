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

It starts with a repository the server keeps itself. For one on GitHub, GitLab, Gitea or Azure DevOps, set `kind` and `url` under `[upstream]`: [Connect your git host](../operations/connect-your-git-host.md) has the steps. Leave the paths as they are: they are the ones inside the container.

## 2. The server key

It protects the logins and tokens the server keeps. Left to itself, the server makes one inside `/data`, where a copy of that volume takes it along. So make it yourself, beside `docs-editor.toml`:

```sh
(umask 077; openssl rand -hex 32 > server.key)
sudo chown 10001 server.key && sudo chmod 400 server.key
```

Take the `#` off `key_file` in `docs-editor.toml`, and hand the file to the container. Changes like this one belong in `compose.override.yaml`, beside `compose.yaml`, so that an update never touches them:

```yaml
services:
  docs-editor:
    volumes:
      - ./server.key:/config/server.key:ro
```

## 3. A certificate

The container serves HTTPS itself. Put the certificate for that name, and its key, in `certs/`, readable by the container's user:

```sh
mkdir -p certs
sudo install -o 10001 -g 10001 -m 600 fullchain.pem privkey.pem certs/
```

A renewed pair, copied there the same way, is picked up within a minute.

**Behind a reverse proxy** that serves HTTPS, leave the certificate out instead: remove `tls_cert` and `tls_key`, set `proxy = true` and `trusted_proxies` to the network the proxy reaches the container from, and publish the port to the proxy only. The guide has [ready files for this](../operations/setting-up.md#docker-with-caddy-which-gets-the-certificate-itself), with Caddy or with a proxy on the machine itself.

## 4. Start it

```sh
docker compose up -d --build
docker compose ps        # "healthy" once it answers
docker compose logs -f
```

It is now at `https://docs.example.com`, on port 443. To use another port, change `443:8443` in `compose.yaml` and list the name with that port in `public_hosts`.

## 5. Let people in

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

- **Data.** Everything the server keeps is in the volume `data`, mounted at `/data`. Containers can be thrown away; this can't. Back it up every night: [Set up backups, logs and alerts](../security/backups-and-alerts.md) shows how, step by step.
- **One container.** Never run two containers on the same volume: the second one refuses to start. For more people, raise `workers` instead: see [Several workers](../security/operating-safely.md#several-workers).
- **Stopping.** The server commits what was waiting first, so give it time: `compose.yaml` allows 3 minutes, a plain `docker stop` only 10 seconds (use `docker stop -t 180`).
- **Updating.** Sessions, drafts and settings carry over:

  ```sh
  git pull
  docker compose build --pull --no-cache
  docker compose up -d
  ```

  [Updating](../operations/day-to-day.md#updating) says what to look at first, and how to go back. Do this regularly, also when the editor itself hasn't changed: a running container gets no security updates for Python, git or the system. `--pull` fetches the newest base image, and `--no-cache` installs git anew; without them Docker may use the old ones it has.
- **Memory.** `compose.yaml` allows the container 2 GB (`mem_limit`), so that it can never take all of the machine's. One process needed about 0.3 GB with 1000 people in normal use, and git some more. If `docker stats` shows it close to the limit, raise it.
- **Logs.** `docker compose logs`. Docker keeps the last 500 MB of them (`logging` in `compose.yaml`).
- **Hardening.** `compose.yaml` runs it with a read-only file system, without capabilities and without a way to gain privileges, and with a limit on memory, processes and open files.

`python3 deploy/docker/try.py` builds the image and tries all of this: people register and save over HTTPS on three workers, and find their pages again in a new container, and after a backup is put back. GitHub runs it on every push.
