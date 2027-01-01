---
order: 1
tags: [operations]
---
# Set it up

One recipe for each situation. `docs.example.com` stands for your host name, and `<you>` for the account or organisation that has the docs editor's source.

## On your own machine

For yourself, on a checkout you already have. You need Python 3.14, git, and Linux, macOS or WSL.

```sh
git clone https://github.com/<you>/md-editor.git
cd md-editor
python3.14 -m app local ~/path/to/docs-checkout
```

It opens your browser with a link that works once, for one minute. Ctrl-C stops it, after committing what was waiting. Nobody else can reach it, git runs as you, and there is nothing to back up but your own checkout. More: [Run it on your machine](../getting-started/run-on-your-machine.md).

**On Windows**, install WSL, then do the same in its terminal. Keep the checkout inside WSL (`~/docs`), not under `/mnt/c`, where git is slow.

### On another machine, through SSH

The checkout is on a development machine you reach with SSH. Start the editor there on a fixed port:

```sh
python3.14 -m app local ~/docs --port 52817 --no-browser
```

On your own computer, forward **the same** port number, because the editor accepts only addresses with its own port:

```sh
ssh -N -L 52817:127.0.0.1:52817 you@devmachine
```

Set up the tunnel first, then start the editor and open the link it prints within a minute.

### A repository on a git host, without a checkout yet

Clone it first, then start the editor on the clone. Publishing and pushing use your own git credentials, as in your terminal:

```sh
git clone https://github.com/acme/handbook.git ~/handbook
cd md-editor
python3.14 -m app local ~/handbook
```

## Try the team server on your own computer

To see what a team gets before you set up a server: the same server, on `https://localhost`, reached from your own computer only. It works on macOS and Linux. Use it for trying things out, not for a team: nothing here is backed up or started again after a restart.

**Use a test repository.** On a git host, the first login commits a users file to `main`, and publishing opens and merges real pull requests. Make an empty repository with one commit on `main` for the trial, or use a server-hosted one (`kind = "hosted"`), which stays on your computer.

### 1. Python and git

```sh
git --version          # 2.38 or newer
python3.14 --version   # on macOS: brew install python@3.14
```

### 2. A folder and a certificate

The server speaks only HTTPS, so it needs a certificate for `localhost`. With [mkcert](https://github.com/FiloSottile/mkcert), your browser trusts it:

```sh
brew install mkcert          # or your Linux package manager
mkcert -install              # once: your computer trusts mkcert's certificates
mkdir -p ~/docs-editor-trial/certs && cd ~/docs-editor-trial
mkcert -cert-file certs/fullchain.pem -key-file certs/privkey.pem localhost
chmod 600 certs/privkey.pem
```

Without mkcert, make one with openssl instead. The browser then warns about it once, and you click through:

```sh
openssl req -x509 -newkey rsa:2048 -nodes -days 90 -subj /CN=localhost \
  -addext subjectAltName=DNS:localhost -keyout certs/privkey.pem -out certs/fullchain.pem
chmod 600 certs/privkey.pem
```

### 3. The configuration

Put this in `~/docs-editor-trial/docs-editor.toml`. Paths in it are taken from that folder.

```toml
[server]
bind = "127.0.0.1"
port = 8443
public_hosts = ["localhost"]
tls_cert = "certs/fullchain.pem"
tls_key = "certs/privkey.pem"
data_dir = "data"

[upstream]
kind = "github"        # or gitlab, gitea (also Forgejo), azure
url = "https://github.com/acme/handbook-trial.git"
branch = "main"
```

For a repository the server keeps itself, put this in place of the `[upstream]` above:

```toml
[upstream]
kind = "hosted"
```

### 4. Check it and start it

From the docs editor's source folder:

```sh
cd md-editor
python3.14 -m app check-config -c ~/docs-editor-trial/docs-editor.toml
python3.14 -m app serve -c ~/docs-editor-trial/docs-editor.toml
```

It prints the address to open and keeps running in that terminal. Ctrl-C stops it, after committing what was waiting.

```text
Docs editor serving https on 127.0.0.1:8443 for localhost
Open: https://localhost:8443/
```

### 5. Log in

Open the address it printed, `https://localhost:8443/`.

- **On a git host:** log in with a token of your own for the host. [Git hosts and tokens](../git/hosts.md#tokens-each-host-needs) lists the rights it needs. The first time, you are asked for your display name and commit email.
- **Kept by the server:** in a second terminal, make an invite code, then register with it in the browser:

  ```sh
  cd md-editor
  python3.14 -m app admin -c ~/docs-editor-trial/docs-editor.toml invite
  ```

To try it as a team, log in as a second person in a private window: with a second account on the git host, or with a second invite code.

### 6. Afterwards

Stop the server with Ctrl-C and delete `~/docs-editor-trial`. Everything the server kept is in its `data` folder. On a git host, the test repository is left with the users file and anything you published. For a real server, follow [A Linux server for a team](#a-linux-server-for-a-team), [Docker](#docker) or [Kubernetes](#kubernetes).

## In the browser, without a server

The editor alone, with no git: pages stay in the browser or in a folder on the person's own disk. People can use [the public copy](https://bameschot.github.io/md-editor/app/), or one of your own:

```sh
python3.14 app/tools/build_standalone.py --out /var/www/docs-editor-app
```

Any web server that serves these files over HTTPS will do. With nginx, inside its `server` block:

```nginx
root /var/www/docs-editor-app;
location / {
    add_header Cache-Control no-cache;   # so that a new version is seen at the next start
}
```

To update it, build it again into the same folder. There is nothing to back up on the server, because no page ever reaches it. Tell people that **their pages are only on their own device**: clearing the browser's data deletes them. More: [Use it in your browser](../getting-started/in-your-browser.md).

## A Linux server for a team

### 1. Python and git

```sh
git --version          # 2.38 or newer
python3.14 --version
```

If your system has Python 3.14, install it from there. Ubuntu 24.04 and Debian 13, for example, come with an older one. Then put 3.14 beside it with [uv](https://docs.astral.sh/uv/getting-started/installation/); the system's own Python stays as it is. Install uv for yourself first (its site has other ways too, such as `pipx install uv`), and open a new terminal:

```sh
curl -LsSf https://astral.sh/uv/install.sh -o uv-install.sh
less uv-install.sh          # have a look at what it does
sh uv-install.sh
```

Then let it put Python where the server can read it. `$(command -v uv)` is there because `sudo` doesn't look in your own folders:

```sh
sudo env UV_PYTHON_INSTALL_DIR=/opt/python "$(command -v uv)" python install --no-bin 3.14
sudo ln -s /opt/python/cpython-3.14-linux-x86_64-gnu/bin/python3.14 /usr/local/bin/python3.14
```

(On ARM machines the folder has `aarch64` in its name: see `ls /opt/python`.)

### 2. A user, its folders and the server key

```sh
sudo useradd --system --create-home --home-dir /srv/docs-editor docs-editor
sudo chmod 755 /srv/docs-editor
sudo -u docs-editor git clone https://github.com/<you>/md-editor.git /srv/docs-editor/app-src
sudo install -d -o docs-editor -g docs-editor -m 700 /srv/docs-editor/data /srv/docs-editor/certs /srv/docs-editor/backups
```

The server key protects the logins and tokens the server keeps. Left to itself, the server makes one inside the data folder, where a copy of that folder takes it along. So make it yourself, in a place of its own:

```sh
sudo install -d -m 755 /etc/docs-editor
openssl rand -hex 32 | sudo install -m 400 -o docs-editor /dev/stdin /etc/docs-editor/server.key
```

It needs no backup: with a new one, everybody just logs in again. More: [The server key](../security/token-store.md#the-server-key).

### 3. The configuration

Put one of these in `/srv/docs-editor/docs-editor.toml`.

**A repository on a git host:**

```toml
[server]
public_hosts = ["docs.example.com"]
tls_cert = "certs/fullchain.pem"
tls_key = "certs/privkey.pem"
data_dir = "data"
key_file = "/etc/docs-editor/server.key"

[upstream]
kind = "github"        # or gitlab, gitea (also Forgejo), azure
url = "https://github.com/acme/handbook.git"
branch = "main"
```

**A repository the server keeps itself:** the same, with this instead of `[upstream]` above:

```toml
[upstream]
kind = "hosted"
```

If a reverse proxy serves HTTPS, leave out the two `tls_` lines and add the ones from [Behind a reverse proxy](https-and-networks.md#behind-a-reverse-proxy). All settings are in [Configuration](../reference/configuration.md).

### 4. The certificate

Put the certificate and its key in `/srv/docs-editor/certs`. [HTTPS, proxies and networks](https-and-networks.md#the-server-serves-https-itself) shows how to get one that renews itself. Then see what the configuration means:

```sh
cd /srv/docs-editor/app-src
sudo -u docs-editor python3.14 -m app check-config -c /srv/docs-editor/docs-editor.toml
```

### 5. Start it

The source has [a hardened unit file](../security/operating-safely.md#a-systemd-service). Check that the path of Python in it is what `command -v python3.14` prints.

```sh
sudo cp /srv/docs-editor/app-src/deploy/systemd/docs-editor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now docs-editor
systemctl status docs-editor
```

The server listens on port 8443. For the usual port 443, choose one:

- a reverse proxy in front;
- `port = 443` in the configuration, and the two `CAP_NET_BIND_SERVICE` lines in the unit switched on. The server still isn't root.

### 6. Close everything else

Open port 443 in the firewall, the one you administer the machine through, and nothing else. On Ubuntu and Debian:

```sh
sudo ufw allow OpenSSH        # first, or you lock yourself out
sudo ufw allow 443/tcp
sudo ufw allow 80/tcp         # only for a proxy that redirects, or for Let's Encrypt
sudo ufw enable
sudo ufw status
```

On Fedora, RHEL and their relatives:

```sh
sudo firewall-cmd --permanent --add-service=https
sudo firewall-cmd --reload
sudo firewall-cmd --list-all
```

Then ask from **another** machine. The first has to answer, the second must not:

```sh
curl https://docs.example.com/healthz                         # {"ok": true}
curl -k --max-time 5 https://docs.example.com:8443/healthz    # a timeout, or "connection refused"
```

[The machine itself](../security/operating-safely.md#the-machine-itself) needs a few more things: updates by themselves, an encrypted disk, and a safe way in for you.

### 7. The repository

**On a git host:** follow [Connect your git host](connect-your-git-host.md). It has the steps for GitHub, GitLab, Gitea, Forgejo and Azure DevOps: the repository's settings, its address, the test of the way there, and how people log in.

Protecting `main` is fine. If it needs reviews, people tick **Leave the pull request open for review** when they publish, and it is merged on the host. An editor's first login adds them to `.docs-editor/users.json` on `main`; that then needs a merged pull request as well.

**Kept by the server:** it starts empty. To bring pages along, do it **before the first start**, or with the server stopped and an empty `data/repos`. On your own computer:

```sh
git -C ~/handbook bundle create docs.bundle main
```

Copy `docs.bundle` to `/srv/docs-editor/`, then on the server:

```sh
cd /srv/docs-editor
sudo -u docs-editor sh -c 'umask 077; mkdir -p data/repos; git clone --bare --branch main docs.bundle data/repos/docs.git'
```

### 8. Let people in, and finish

- **On a git host**, send people the address, and [the rights their token needs](../git/hosts.md#tokens-each-host-needs). Or spare them the tokens: let them [log in at the host](login-at-the-host.md), with the company's single sign-on.
- **Kept by the server**, make an invite code for each person. It works once, for 72 hours:

  ```sh
  cd /srv/docs-editor/app-src
  sudo -u docs-editor python3.14 -m app admin -c /srv/docs-editor/docs-editor.toml invite
  ```

If many people log in from one office, set [`login_limit`](../reference/configuration.md#server) to about as many as will do so in the busiest minute. By default 10 can, and the rest have to wait.

Log in yourself, change a page and publish it. Then [set up backups, logs and alerts](../security/backups-and-alerts.md), and go through the list [before going live](../security/operating-safely.md#before-going-live).

## Docker

[Run it with Docker](../getting-started/run-with-docker.md) has the steps: edit `docs-editor.toml`, make the server key, put the certificate in `certs/`, make the `backups` folder, and run `docker compose up -d --build` in `deploy/docker`. What to know besides:

- **Your own changes** to the Compose file belong in `compose.override.yaml` beside it. Docker reads it by itself, and `git pull` never touches it.
- **Ports go around the firewall.** A port that Docker publishes is reachable from outside even when `ufw` blocks it. To keep it on the machine, publish it as `127.0.0.1:8443:8443`.
- **To bring a repository along**, before the first start, with `docs.bundle` made as above and put in `backups/`, readable for everyone:

  ```sh
  docker compose run --rm --entrypoint sh docs-editor -c 'umask 077; mkdir -p /data/repos; git clone --bare --branch main /backups/docs.bundle /data/repos/docs.git'
  ```

- **Your data in a folder** instead of a volume: `/srv/docs-data:/data`. The folder itself must belong to user 10001 (`sudo install -d -o 10001 -g 10001 -m 700 /srv/docs-data`).

### Docker with Caddy, which gets the certificate itself

The machine must be reachable from the internet on ports 80 and 443. Put this in `deploy/docker/compose.override.yaml`:

```yaml
services:
  docs-editor:
    ports: !reset []        # only Caddy reaches it
  caddy:
    image: caddy:2
    restart: unless-stopped
    ports: ["80:80", "443:443"]
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy:/data
networks:
  default:
    ipam:
      config:
        - subnet: 172.30.0.0/24
volumes:
  caddy:
```

`deploy/docker/Caddyfile`:

```text
docs.example.com {
    request_body {
        max_size 25MB
    }
    reverse_proxy docs-editor:8443
}
```

In `docs-editor.toml`, remove `tls_cert` and `tls_key`, and add under `[server]`:

```toml
proxy = true
trusted_proxies = ["172.30.0.0/24"]
```

### Behind a proxy that runs on the machine itself

`compose.override.yaml`:

```yaml
services:
  docs-editor:
    ports: !override ["127.0.0.1:8443:8443"]
networks:
  default:
    ipam:
      config:
        - subnet: 172.30.0.0/24
```

The configuration is the same as with Caddy above: the container sees the machine's proxy as the first address of that network. The proxy passes everything on to `http://127.0.0.1:8443`.

## Kubernetes

It is one pod with one volume, behind your ingress, which serves HTTPS. Nobody has run this manifest yet, so try it before you count on it.

### 1. An image

There is no published one. Build it from the `Dockerfile` in the source, and push it to your own registry:

```sh
docker build -t registry.example.com/docs-editor:2026-12-25 .
docker push registry.example.com/docs-editor:2026-12-25
```

### 2. The server key

In a Secret, so that it isn't in the volume with the data:

```sh
openssl rand -hex 32 > server.key
kubectl create secret generic docs-editor-key --from-file=server.key
rm server.key
```

### 3. Which network the ingress is in

The server believes what its proxy says about who is asking, so name that network as narrowly as you can:

```sh
kubectl get pods -n ingress-nginx -o wide       # the IP column: 10.42.1.17, for example
```

Pods get new addresses, so take the network they come from (often a `/16`, here `10.42.0.0/16`). Every other pod is in it too, which is why the manifest has a network policy that lets only the ingress in.

### 4. The manifest

Put in your own host name, image, repository, network and, if yours isn't `ingress-nginx`, the namespace and class of your ingress. Then `kubectl apply -f docs-editor.yaml`:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: docs-editor
data:
  docs-editor.toml: |
    [server]
    public_hosts = ["docs.example.com"]
    proxy = true
    trusted_proxies = ["10.42.0.0/16"]   # the network your ingress pods are in: step 3
    data_dir = "/data/editor"            # a folder in the volume, not the volume itself
    key_file = "/keys/server.key"
    [upstream]
    kind = "github"
    url = "https://github.com/acme/handbook.git"
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: docs-editor
spec:
  accessModes: [ReadWriteOnce]
  resources:
    requests:
      storage: 50Gi
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: docs-editor
spec:
  replicas: 1                # never more: one server per data folder
  strategy:
    type: Recreate           # the old pod stops before the new one starts
  selector:
    matchLabels: {app: docs-editor}
  template:
    metadata:
      labels: {app: docs-editor}
    spec:
      terminationGracePeriodSeconds: 180   # on stop it commits what was waiting
      automountServiceAccountToken: false
      securityContext:
        runAsNonRoot: true
        runAsUser: 10001
        runAsGroup: 10001
        fsGroup: 10001
        seccompProfile: {type: RuntimeDefault}
      containers:
        - name: docs-editor
          image: registry.example.com/docs-editor:2026-12-25
          ports:
            - containerPort: 8443
          readinessProbe:
            httpGet: {path: /healthz, port: 8443}
          livenessProbe:
            httpGet: {path: /healthz, port: 8443}
            initialDelaySeconds: 60
            timeoutSeconds: 10
            failureThreshold: 6
          resources:
            requests: {cpu: 500m, memory: 512Mi}
            limits: {memory: 2Gi}
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities: {drop: [ALL]}
          volumeMounts:
            - {name: data, mountPath: /data}
            - {name: config, mountPath: /config, readOnly: true}
            - {name: key, mountPath: /keys, readOnly: true}
            - {name: tmp, mountPath: /tmp}
      volumes:
        - name: data
          persistentVolumeClaim: {claimName: docs-editor}
        - name: config
          configMap: {name: docs-editor}
        - name: key
          secret: {secretName: docs-editor-key, defaultMode: 0440}
        - name: tmp
          emptyDir: {}
---
apiVersion: v1
kind: Service
metadata:
  name: docs-editor
spec:
  selector: {app: docs-editor}
  ports:
    - port: 80
      targetPort: 8443
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy           # only the ingress reaches the pod
metadata:
  name: docs-editor
spec:
  podSelector:
    matchLabels: {app: docs-editor}
  policyTypes: [Ingress]
  ingress:
    - from:
        - namespaceSelector:
            matchLabels: {kubernetes.io/metadata.name: ingress-nginx}
      ports:
        - port: 8443
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: docs-editor
  annotations:
    nginx.ingress.kubernetes.io/proxy-body-size: 25m
    nginx.ingress.kubernetes.io/proxy-read-timeout: "3600"
    nginx.ingress.kubernetes.io/proxy-buffering: "off"
spec:
  ingressClassName: nginx
  tls:
    - hosts: [docs.example.com]
      secretName: docs-example-com-tls     # the certificate, from cert-manager or made by hand
  rules:
    - host: docs.example.com
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: docs-editor
                port: {number: 80}
```

### 5. Look whether it is right

```sh
kubectl rollout status deploy/docs-editor
kubectl logs deploy/docs-editor
curl https://docs.example.com/healthz                       # {"ok": true}
kubectl run probe --rm -it --restart=Never --image=busybox -- wget -T 5 -qO- http://docs-editor/healthz
```

The last one asks from another pod, and **must time out**. If it answers, your cluster doesn't apply network policies: not every network plugin does. Then any pod could pretend to be the proxy, so get that right before people use it.

### What to know besides

- The log says at each start that others can read the server key's file: that is group 10001, the pod's own.
- **The volume:** block storage (`ReadWriteOnce`), not NFS.
- **`trusted_proxies`** has to cover the ingress pods' addresses. If it doesn't, everyone gets "this server is reached through its proxy".
- **Another ingress** than ingress-nginx needs what [any proxy](https-and-networks.md#any-other-proxy) needs.
- **From the ingress to the pod**, logins go in plain HTTP. Where that isn't good enough, [encrypt that part too](https-and-networks.md#when-the-proxy-is-on-another-machine).
- **Admin commands:** `kubectl exec deploy/docs-editor -- python -m app admin -c /config/docs-editor.toml invite`
- **Logging in at the git host:** [its secret's file](login-at-the-host.md#the-secrets-file) comes from a Kubernetes Secret.
- **A changed configuration** needs a new start: `kubectl rollout restart deploy/docs-editor`.
- **Backups:** mount a second volume at `/backups`, writable for group 10001, and run `admin backup /backups --keep 14 --quiet` every night with `kubectl exec` from a scheduler you have. A snapshot of the data volume works too, because it holds everything as it was at one moment, but keep it as private as the server.

## Without internet

The server needs the internet only to reach a git host. In a closed network, use `kind = "hosted"`, or a GitLab, Gitea or Forgejo that is inside it. The editor loads nothing from elsewhere: diagrams, icons and fonts come from the server. Only pictures that a page links to on another site don't show.

- **Bring in** the source (as a `git bundle`), Python 3.14 and git. With Docker, build the image where there is internet, `docker save docs-editor | gzip > docs-editor.tar.gz`, and `docker load` it inside.
- **The certificate** comes from [your own authority](https-and-networks.md#only-on-a-private-network).
- **Alerts** go to a mail server or a chat inside the network.
- **Updates** don't come by themselves: agree on who carries them in, and how often.

## Several repositories

One server serves one repository on one git host. For another one, on the same host or a different one, run a second server beside it: one for the handbook on GitHub, say, and one for the manuals on your own GitLab. People log in to each by itself, with their account on that host.

Each has its own:

| | First | Second |
|---|---|---|
| Host name | `docs.example.com` | `manuals.example.com` |
| Port behind the proxy | 8443 | 8444 |
| User and home folder (Linux) | `docs-editor`, `/srv/docs-editor` | `manuals-editor`, `/srv/manuals-editor` |
| Folder (Docker) | `deploy/docker` | `deploy/manuals` |
| Server key, data folder, backups | its own | its own |
| [Registration for the login button](login-at-the-host.md) | its own | its own |

**The host names must differ**, not only the ports: browsers share cookies between the ports of a name, so logging in to one would log you out of the other.

### On Linux

Both behind [a reverse proxy](https-and-networks.md#behind-a-reverse-proxy), which lets them share port 443. With the first one running, for the second:

1. A user of its own, so that trouble in one doesn't reach the other. The steps are those of [the recipe](#2-a-user-its-folders-and-the-server-key), with the other name:

   ```sh
   sudo useradd --system --create-home --home-dir /srv/manuals-editor manuals-editor
   sudo chmod 755 /srv/manuals-editor
   sudo -u manuals-editor git clone https://github.com/<you>/md-editor.git /srv/manuals-editor/app-src
   sudo install -d -o manuals-editor -g manuals-editor -m 700 /srv/manuals-editor/data /srv/manuals-editor/backups
   sudo install -d -m 755 /etc/manuals-editor
   openssl rand -hex 32 | sudo install -m 400 -o manuals-editor /dev/stdin /etc/manuals-editor/server.key
   ```

2. Its configuration, in `/srv/manuals-editor/docs-editor.toml`:

   ```toml
   [server]
   bind = "127.0.0.1"
   port = 8444
   public_hosts = ["manuals.example.com"]
   proxy = true
   trusted_proxies = ["127.0.0.1"]
   data_dir = "data"
   key_file = "/etc/manuals-editor/server.key"

   [upstream]
   kind = "gitlab"
   url = "https://gitlab.example.com/acme/manuals.git"
   ```

3. Its unit, made from the shipped one:

   ```sh
   sed -e 's#/srv/docs-editor#/srv/manuals-editor#g' -e 's/^User=.*/User=manuals-editor/' -e 's/^Description=.*/Description=Docs editor for the manuals/' \
     /srv/manuals-editor/app-src/deploy/systemd/docs-editor.service | sudo tee /etc/systemd/system/manuals-editor.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now manuals-editor
   ```

4. In the proxy, a second block for `manuals.example.com` that passes on to `http://127.0.0.1:8444`, with a certificate for that name.
5. [Connect its git host](connect-your-git-host.md), and give it [its own lines](../security/backups-and-alerts.md#3-every-night) for the backup and the check.

### With Docker

```sh
cd md-editor/deploy
mkdir manuals && cp docker/compose.yaml docker/docs-editor.toml manuals/ && cd manuals
```

Edit `docs-editor.toml` there, make a [new server key](../getting-started/run-with-docker.md#2-the-server-key) and a `backups` folder, and give it another port in its `compose.override.yaml`, where the name keeps the two apart:

```yaml
name: manuals
services:
  docs-editor:
    ports: !override ["127.0.0.1:8444:8443"]
```

Then `docker compose up -d --build` in that folder. Every other command works there too, for that server only. For the proxy's settings, see [Behind a proxy that runs on the machine itself](#behind-a-proxy-that-runs-on-the-machine-itself), with another subnet than the first.

## Only for reading

- **People with read access on the git host** can log in as viewers and read the site from `main`, always up to date.
- **For everyone else**, make static pages. Any editor can press **Download as HTML** and unzip the result on a web server. To do it by itself after every change, let your CI build them. This needs Playwright on the build machine:

  ```sh
  python3.14 app/tools/build_pages.py --src ~/handbook --out ~/handbook-site --name Handbook --no-app
  ```

  The result is plain files with search included. They have no login: whoever can open the web server can read them. See [Publish this site](../reference/publish-this-site.md).
