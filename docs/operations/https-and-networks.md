---
order: 4
tags: [operations, security]
---
# HTTPS, proxies and networks

The editor always runs over HTTPS, because its login cookie is sent over HTTPS only. Either the server does that itself, or a reverse proxy in front of it.

| | The server itself | A reverse proxy |
|---|---|---|
| Choose it when | the machine is only for the docs editor | you have a proxy already, share the machine, or anyone on the internet can reach it |
| Certificate | you put it in `certs/` | the proxy has it |
| Limit on connections per address | no | the proxy can set one |

## The server serves HTTPS itself

```toml
[server]
public_hosts = ["docs.example.com"]
tls_cert = "certs/fullchain.pem"
tls_key = "certs/privkey.pem"
```

Copy the certificate, with its chain, and the key there:

```sh
sudo install -o docs-editor -g docs-editor -m 600 fullchain.pem privkey.pem /srv/docs-editor/certs/
```

A pair that is copied over the old one is used within a minute, without a restart. If it doesn't load, the server says so in its log and keeps the old one.

### Let's Encrypt, renewed by itself

The machine must be reachable from the internet on port 80 while certbot asks. (Close it again with your firewall, if nothing else needs it.) Save this as `/etc/letsencrypt/renewal-hooks/deploy/docs-editor`, and make it executable:

```sh
#!/bin/sh
# certbot runs this after each new certificate, with its folder in RENEWED_LINEAGE.
set -e
[ "${RENEWED_LINEAGE##*/}" = docs.example.com ] || exit 0
install -o docs-editor -g docs-editor -m 600 "$RENEWED_LINEAGE/fullchain.pem" "$RENEWED_LINEAGE/privkey.pem" /srv/docs-editor/certs/
```

For Docker, `-o 10001 -g 10001` and the path of `deploy/docker/certs/`. Get the first certificate, and copy it by hand once, in case your certbot runs these hooks only for renewals:

```sh
sudo certbot certonly --standalone -d docs.example.com
sudo RENEWED_LINEAGE=/etc/letsencrypt/live/docs.example.com /etc/letsencrypt/renewal-hooks/deploy/docs-editor
```

`admin check` warns you when a certificate is about to expire: see [alerts](../security/backups-and-alerts.md#6-a-message-when-something-is-wrong).

## Behind a reverse proxy

In the configuration, leave out `tls_cert` and `tls_key`:

```toml
[server]
bind = "127.0.0.1"                 # where only the proxy reaches it
port = 8443
public_hosts = ["docs.example.com"]
proxy = true
trusted_proxies = ["127.0.0.1"]    # the proxy's address, or its network
```

### nginx

```nginx
limit_conn_zone $binary_remote_addr zone=peraddr:10m;

server {
    listen 443 ssl;
    server_name docs.example.com;
    ssl_certificate     /etc/letsencrypt/live/docs.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/docs.example.com/privkey.pem;
    client_max_body_size 25m;
    limit_conn peraddr 200;     # more, if a whole office shares one address

    location / {
        proxy_pass http://127.0.0.1:8443;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;
        proxy_read_timeout 1h;
    }
}
server {
    listen 80;
    server_name docs.example.com;
    return 301 https://$host$request_uri;
}
```

Every open editor holds a connection, so nginx needs room for two per person: `worker_connections 4096;` in its `events` block for up to 1000 people.

### Caddy

It gets the certificate and redirects plain HTTP by itself.

```text
docs.example.com {
    request_body {
        max_size 25MB
    }
    reverse_proxy 127.0.0.1:8443
}
```

### Apache

With `a2enmod ssl proxy proxy_http headers`:

```apache
<VirtualHost *:443>
    ServerName docs.example.com
    SSLEngine on
    SSLCertificateFile /etc/letsencrypt/live/docs.example.com/fullchain.pem
    SSLCertificateKeyFile /etc/letsencrypt/live/docs.example.com/privkey.pem
    LimitRequestBody 26214400
    ProxyPreserveHost On
    RequestHeader set X-Forwarded-Proto https
    ProxyPass / http://127.0.0.1:8443/ flushpackets=on timeout=3600
</VirtualHost>
<VirtualHost *:80>
    ServerName docs.example.com
    Redirect permanent / https://docs.example.com/
</VirtualHost>
```

### Any other proxy

A cloud load balancer, an ingress, or a tunnel such as Cloudflare's or Tailscale's is a reverse proxy too. It has to:

1. pass the `Host` header on unchanged;
2. send `X-Forwarded-Proto: https`, and redirect plain HTTP itself;
3. add the client's address to `X-Forwarded-For`;
4. let requests of 25 MB through (pictures);
5. pass events on at once, without buffering, and leave a quiet connection open for more than 20 seconds: that is how often the server sends something;
6. connect from an address in `trusted_proxies`. For a load balancer that is usually its subnets; for a tunnel program on the same machine, `127.0.0.1`;
7. ask `/healthz` for its health check, which needs none of the above.

Make sure that nobody can go around it: only the proxy may reach the server's port.

### When the proxy is on another machine

Then logins, cookies and people's tokens go over your network between the two, in plain HTTP. Encrypt that part too: give the server a certificate of its own (`tls_cert` and `tls_key` next to `proxy = true`; one from your own authority will do) and let the proxy connect to `https://`, checking that certificate. An encrypted network between the two, such as WireGuard, does the same. The server warns at start-up when a trusted proxy may be elsewhere and it has no certificate.

## Only on a private network

An office, a home network or a VPN is a good place for the editor, because fewer people can try things. It still needs HTTPS. From easy to laborious:

- **A public name for a private address.** Let `docs.example.com` point to `10.1.2.3`, and get the certificate from Let's Encrypt with a DNS challenge, which needs no open port. Every browser trusts it. The name does become public, in the lists of issued certificates.
- **A certificate from your company's own authority**, which the company's computers trust already.
- **An authority of your own**, made with a tool such as [mkcert](https://github.com/FiloSottile/mkcert). Every device has to be told to trust it.

A bare address works too: `public_hosts = ["192.168.1.20"]`, with a certificate for that address. Don't teach people to click a certificate warning away: they would do it for an attacker as well.

`public_hosts` can hold several names, if people reach the server by one name inside and another outside. The certificate has to be valid for all of them.

## Which connections are needed

| From | To | Why |
|---|---|---|
| people's browsers | the server or its proxy, port 443 | everything |
| the proxy | the server, port 8443 | with a proxy only |
| the server | your git host and its API, port 443 | with a git host: logins, fetching, publishing |
| the server | your registry or package source, port 443 | updates |
| your monitoring | `https://docs.example.com/healthz` | [alerts](../security/backups-and-alerts.md#7-someone-who-watches-the-server-from-outside) |

Nothing else. For GitHub, the API is on `api.github.com`; [logging in with Microsoft](login-at-the-host.md#azure-devops-with-single-sign-on) needs `login.microsoftonline.com`; otherwise it is all on the host itself. [The whole list](connect-your-git-host.md#addresses-the-server-connects-to).

## Out through a company proxy

If the server reaches the git host only through a proxy, tell **both** of the programs that connect. One setting isn't enough: the server gives git a clean environment on purpose.

**For logins and pull requests**, set `HTTPS_PROXY`. With systemd, run `sudo systemctl edit docs-editor` and add:

```ini
[Service]
Environment=HTTPS_PROXY=http://proxy.example.com:3128
```

**For git**, in the server's own git configuration:

```sh
sudo -u docs-editor mkdir -p -m 700 /srv/docs-editor/data/git-home
sudo -u docs-editor git config --file /srv/docs-editor/data/git-home/gitconfig http.proxy http://proxy.example.com:3128
```

Then restart the server. With Docker, put `HTTPS_PROXY` under `environment:` in `compose.override.yaml`, and set the other with the container running:

```sh
docker compose exec docs-editor git config --file /data/git-home/gitconfig http.proxy http://proxy.example.com:3128
```

The git setting isn't in backups: write it down with your configuration, and set it again after a restore on a new machine.

## A git host with a certificate from your own authority

The machine has to trust that authority. On Debian and Ubuntu:

```sh
sudo cp company-ca.crt /usr/local/share/ca-certificates/
sudo update-ca-certificates
sudo systemctl restart docs-editor
```

With Docker, build an image on top, in a folder with the certificate and this `Dockerfile`, and name it as `image:` in `compose.override.yaml`:

```dockerfile
FROM docs-editor
USER root
COPY company-ca.crt /usr/local/share/ca-certificates/
RUN update-ca-certificates
USER 10001:10001
```

> [!IMPORTANT]
> Python checks an authority more strictly than git and most browsers do. If fetching works but every login fails with "could not reach the host", the authority's own certificate probably lacks the *key usage* field, or the host's certificate the *authority key identifier*. This shows the exact reason; run it as the server's user:
>
> ```sh
> python3.14 -c "import urllib.request; urllib.request.urlopen('https://git.example.com/')"
> ```
>
> The certificate then has to be issued again with that field.
