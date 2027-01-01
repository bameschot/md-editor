---
order: 6
tags: [operations]
---
# Setup and operations guide

Everything needed to put the docs editor to work and keep it working, in every way it can be deployed. Find your situation in the table, follow its recipe, then use the other pages when you need them.

| Page | For |
|---|---|
| [Set it up](setting-up.md) | a recipe for each situation, from one laptop to Kubernetes |
| [Connect your git host](connect-your-git-host.md) | step by step: GitHub, GitLab, Gitea, Forgejo, Azure DevOps |
| [Log in at the git host](login-at-the-host.md) | a login button and single sign-on, instead of tokens |
| [HTTPS, proxies and networks](https-and-networks.md) | certificates, nginx, Caddy, Apache, load balancers, company proxies, private certificate authorities |
| [Day to day](day-to-day.md) | a calendar of what to do when, people, updates, moving, changing git hosts, emergencies |
| [When something is wrong](troubleshooting.md) | what a message means, and what to do |
| [Operating it safely](../security/operating-safely.md) | the machine, limits, the security log, and a checklist before going live |
| [Set up backups, logs and alerts](../security/backups-and-alerts.md) | the nightly backup, putting one back, being told when something is wrong |

## Which situation is yours?

```mermaid
flowchart TD
    who{"Who edits?"} -- "only me" --> git{"Pages in a<br>git checkout?"}
    git -- yes --> local["On your machine"]
    git -- no --> browser["In your browser"]
    who -- "a team" --> k{"What runs your<br>services?"}
    k -- "a Linux server" --> linux["Linux server"]
    k -- Docker --> docker["Docker"]
    k -- Kubernetes --> kube["Kubernetes"]
```

| Situation | Recipe |
|---|---|
| Just me, on a checkout on my own computer | [On your machine](setting-up.md#on-your-own-machine) |
| Just me, on a checkout on another machine I reach over SSH | [Through an SSH tunnel](setting-up.md#on-another-machine-through-ssh) |
| Just me, on a repository on a git host I haven't cloned yet | [Clone it, then on your machine](setting-up.md#a-repository-on-a-git-host-without-a-checkout-yet) |
| Trying the team server on my own computer before setting one up | [Try the team server](setting-up.md#try-the-team-server-on-your-own-computer) |
| Just me, or people without git: nothing to install | [In the browser](setting-up.md#in-the-browser-without-a-server) |
| A team, on a Linux server or virtual machine | [Linux server](setting-up.md#a-linux-server-for-a-team) |
| A team, with Docker | [Docker](setting-up.md#docker) |
| A team, on Kubernetes | [Kubernetes](setting-up.md#kubernetes) |
| Something else already serves HTTPS: nginx, Caddy, Apache, a load balancer | the recipe for your server, with [a reverse proxy](https-and-networks.md#behind-a-reverse-proxy) |
| Only inside the office, a home network or a VPN | the same, with a certificate for [a private network](https-and-networks.md#only-on-a-private-network) |
| No internet at all | [Without internet](setting-up.md#without-internet) |
| The internet only through a company proxy | [A company proxy](https-and-networks.md#out-through-a-company-proxy) |
| Several documentation repositories | [One server for each](setting-up.md#several-repositories) |
| People only need to read | [Read-only pages](setting-up.md#only-for-reading) |

## In which order

For a team, from nothing to a server people rely on. Plan half a day.

1. Decide [where the repository lives](#decide-first-where-does-the-repository-live).
2. [Set up the server](setting-up.md), with your recipe from the table above.
3. [Connect your git host](connect-your-git-host.md), unless the server keeps the repository.
4. Choose how people log in: [with a button](login-at-the-host.md), or with [tokens](../git/hosts.md#tokens-each-host-needs).
5. Set up [backups, logs and alerts](../security/backups-and-alerts.md), and try to put a backup back.
6. Go through the checklist [before going live](../security/operating-safely.md#before-going-live).
7. Tell people, and keep to [the calendar](day-to-day.md#the-calendar).

## Decide first: where does the repository live?

This decides how people log in, and it is the one choice that takes work to change later.

| | On a git host (GitHub, GitLab, Gitea, Forgejo, Azure DevOps Services) | On the docs editor's server (`hosted`) |
|---|---|---|
| Choose it when | the team already has accounts there | people have no accounts on a git host, or there is no internet |
| Login | [at the host, with a button](login-at-the-host.md), or each person's own token for it | an invite code from you, then an access key or a secret |
| Who may edit | whoever has write access on the host; read access makes a viewer | everyone who registered; there are no viewers |
| Publishing | a pull request, squash-merged with the person's own token | a commit to `main` |
| If the server is lost | published pages and pushed drafts are on the host | everything is gone without a backup |

[Connect your git host](connect-your-git-host.md) has the steps for each of them. Other hosts, Azure DevOps *Server* and Bitbucket among them, aren't supported.

## What a server needs

- **Linux.** macOS works too and is fine for trying it, but the recipes here for running it all year are for Linux. On Windows, use WSL or Docker.
- **Python 3.14 or newer** and **git 2.38 or newer**. In Docker both are in the image.
- **A local disk**, not a network share: the server relies on file locks and on many small files being fast. Room for the repository, up to 500 MB per editor (`quota_mb`), and as much again for each backup you keep on it.
- **A machine of its own size:** 2 cores and 2 GB of memory are plenty for a small team. The [measurements](../security/operating-safely.md#how-many-people-it-handles) go up to about 1000 people on 4 cores.
- **A host name** with an HTTPS certificate. It has to be a name of its own: the editor can't live under a path such as `example.com/docs/`.
- **One server per data folder.** The docs editor doesn't run as a cluster: for more people give it more [workers](../security/operating-safely.md#several-workers), not more servers.

## What each situation was tested with

So that you know what you can rely on:

- **By the project's tests, on every change:** the server itself, on its own and with several workers, the Docker image, backup and restore, the editor on your machine and in the browser.
- **Tried by hand for this guide (December 2026):** the Linux recipe on Ubuntu 24.04, port 443 without root, nginx 1.24, Caddy 2.6 and Apache 2.4 in front, a company proxy with a private certificate authority, a repository brought along, a volume laid out as Kubernetes does it, and the browser editor on nginx. In January 2027 the Linux recipe again, with the server key, the update tried beside the running version, and the copies that another machine fetches over SSH.
- **Only checked for mistakes, never run:** the systemd unit, the Compose file with Caddy, and the Kubernetes manifest. Try these before you count on them.
- **Not tried:** cloud load balancers, tunnels, and the login on each brand of git host with a real account.
