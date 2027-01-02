---
order: 6
tags: [git, security]
---
# Git hosts and tokens

On a server, the repository lives on a git host, or in a bare repository the server keeps itself. The kind of host decides how people log in and how publishing works.

| `upstream.kind` | Host | Login | Publishing |
|---|---|---|---|
| `github` | GitHub and GitHub Enterprise | at GitHub, or a GitHub token | a pull request, squash-merged |
| `gitlab` | GitLab | at GitLab, or a GitLab token | a merge request, squash-merged |
| `gitea` | Gitea and Forgejo | there, or a Gitea or Forgejo token | a pull request, squash-merged |
| `azure` | Azure DevOps Services | with your work account at Microsoft, or a personal access token | a pull request, squash-merged |
| `hosted` | a bare repository in the server's data folder | an invite code, then an access key or your own secret | a squash commit, pushed to `main` |

Administrators find the steps for each host in [Connect your git host](../operations/connect-your-git-host.md). Azure DevOps *Server*, Bitbucket and other hosts aren't supported.

Logging in at the host itself, with a button, works once an administrator has [set it up](../operations/login-at-the-host.md). The rest of this page says "token" for both: a login at the host gives the server a token too, one that it renews by itself.

## One token, used for everything you do

On a token host, you log in with your own token, and the server does everything for you with that token and no other:

- fetching (the server's shared copy of the repository is refreshed with the token of whoever is active);
- pushing your draft branch as a backup;
- opening and merging your pull requests;
- adding you to the users file when you first register.

There is no shared service account, so the host's own rules apply to each person: their access, branch protection, required reviews and checks. The server keeps your token without ever storing it readably; see [How tokens are kept](../security/token-store.md).

## Your role comes from the host

The host decides what you may do in the docs editor:

| Your access on the host | You are | You can |
|---|---|---|
| write (push) | an **editor** | read, edit, publish |
| read only | a **viewer** | read the site from `main`, download it as HTML |
| none | | not log in |

The server asks the host again at every background fetch. When you lose write access, or your token stops working, your sessions end and you are asked to log in again.

## Tokens each host needs

Use a token for just this repository where the host allows it, with an expiry.

| Host | Editors need | Viewers need |
|---|---|---|
| GitHub | a fine-grained token for the repository with *Contents* and *Pull requests* read and write; or a classic token with `repo` | *Contents* and *Pull requests* read |
| GitLab | `api` (to open and merge merge requests) | `read_api` and `read_repository` |
| Gitea, Forgejo | `write:repository` and `read:user` | `read:repository` and `read:user` |
| Azure DevOps | *Code (read and write)*, and *Project and Team (read)* to ask [anybody in the project](publishing.md#who-can-be-asked) for a review | *Code (read)* |

Where the host reports it, the docs editor warns about tokens with more rights than it needs and about tokens that never expire. An administrator can [refuse those](../security/accounts-and-login.md#which-tokens-are-taken).

## A new token for the same account

When your token expires or you make a new one, just log in with it. Your work belongs to your account on the host, not to the token: your working copy, draft branch, unpublished changes and settings are all kept. Your other devices log in again.

A token for a different account never opens your work: the server asks the host who the token belongs to, and uses that account's id, never a name anyone could type.

## Self-hosted hosts

GitHub Enterprise Server, and a GitLab, Gitea or Forgejo of your own, work like the public ones. The address of the host's API follows from `upstream.url`, such as `https://github.example.com/api/v3`. Set `upstream.api` only when it is elsewhere, or when the host is [under a path](../operations/connect-your-git-host.md#a-gitlab-or-gitea-under-a-path). The API address comes from the configuration file only, never from a request, so nobody can point the server at another machine.

## A server-hosted repository

With `kind = "hosted"` the server keeps the repository itself, in `data/repos/docs.git`. There is no host to ask, so:

- **Everyone who registers is an editor**; there are no viewers.
- **Registering needs an invite code** from an administrator, unless `open_registration` is on (for trusted networks only: anyone who can reach the server can then edit).
- Each person chooses how they log in: an **access key** the server makes for them, or **a secret of their own** of at least 16 characters.
- Drafts are pushed into the bare repository, each person's only under their own `docs/…` branches; only publishing updates `main`.

Back up `data/repos/docs.git`: it is the repository. See [Operating it safely](../security/operating-safely.md#backups).

## Getting the repository out

The repository is ordinary git. Clone it from the host, or for a server-hosted one, make a bundle while the server runs:

```sh
git -C data/repos/docs.git bundle create docs.bundle --all
```
