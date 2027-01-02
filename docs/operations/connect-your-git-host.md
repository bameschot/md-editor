---
order: 2
tags: [operations, git]
---
# Connect your git host

The steps that connect the docs editor to a repository on GitHub, GitLab, Gitea, Forgejo or Azure DevOps. Do them after [installing the server](setting-up.md), before you let people in. To keep the repository on the docs editor's own server instead (`kind = "hosted"`), skip this page.

There is no service account to make. Everybody's work is done with their own login, so the host's rules for each person go on counting. What has to be right is the repository's settings, the address, and the way there.

## Which hosts

| Host | `kind` | `url` |
|---|---|---|
| [GitHub](#github) | `github` | `https://github.com/acme/handbook.git` |
| [GitHub Enterprise Server](#github) | `github` | `https://github.example.com/acme/handbook.git` |
| [GitLab](#gitlab), theirs or your own | `gitlab` | `https://gitlab.com/acme/team/handbook.git` |
| [Gitea, Forgejo](#gitea-and-forgejo), Codeberg | `gitea` | `https://git.example.com/acme/handbook.git` |
| [Azure DevOps Services](#azure-devops) | `azure` | `https://dev.azure.com/contoso/Docs/_git/handbook` |

People log in to each of them with a button or with a token: [step 5](#5-choose-how-people-log-in).

**Not supported:** Azure DevOps *Server* on your own machines, Bitbucket, and any other host. For those, let the docs editor [keep the repository itself](setting-up.md#7-the-repository), and copy it to the other host from there.

The address is always the one for **HTTPS**. Addresses for SSH (`git@…`), plain HTTP and addresses with a name or password in them are refused: nobody's login but the person's own is ever used.

One server serves **one repository on one host**. For a second one, on the same host or another, see [Several repositories](setting-up.md#several-repositories).

## The steps

### 1. Prepare the repository

- It exists, with at least one commit on `main`. For another branch, set `branch`.
- It allows **squash merging**: publishing opens a pull request and squash-merges it.
- The people who edit have write access; those who only read, read access.
- It lets them push branches that begin with `docs/`. Drafts are kept there. A rule that every branch's commits must be signed, or that branch names must look another way, stops them.

Where to find these settings: [GitHub](#github), [GitLab](#gitlab), [Gitea and Forgejo](#gitea-and-forgejo), [Azure DevOps](#azure-devops).

### 2. Put it into the configuration

```toml
[upstream]
kind = "github"
url = "https://github.com/acme/handbook.git"
branch = "main"
```

On a host of your own, the address of its API follows from `url`. Set `api` only if it is somewhere else, or if the whole host lives [under a path](#a-gitlab-or-gitea-under-a-path).

### 3. Try the way there

On the server, as its own user. First git's way, then the way logins take (put your host's API address there: see [the table](#addresses-the-server-connects-to)):

```sh
sudo -u docs-editor git ls-remote https://github.com/acme/handbook.git HEAD
sudo -u docs-editor curl -sS -o /dev/null -w '%{http_code}\n' https://api.github.com/user
```

- The first asks for a name and a password if the repository is private. Press Ctrl-C: being asked means that the host was reached. To go on, give your name there and a token as the password; it then prints the newest commit.
- The second prints a number. Mostly it is `401`, which is right: the host answered, and wants to know who is asking. Any other than `000` means that it was reached.
- `Could not resolve host`, a timeout, or `000`: a firewall or a proxy is in between. See [A company proxy](https-and-networks.md#out-through-a-company-proxy).
- Something about a *certificate*: see [a certificate from your own authority](https-and-networks.md#a-git-host-with-a-certificate-from-your-own-authority).

### 4. Check, and restart

```sh
cd /srv/docs-editor/app-src
sudo -u docs-editor python3.14 -m app check-config -c /srv/docs-editor/docs-editor.toml
sudo systemctl restart docs-editor
```

It prints the repository and **where logins are checked**. That address gets everybody's token, so make sure that it is your host's. With an address that can't work, it says what to write instead.

### 5. Choose how people log in

- **With a button, at the host.** Better where you can: nobody makes, copies or renews a token. [Log in at the git host](login-at-the-host.md) has the steps.
- **With a token each.** Works at once. Send people [the rights it needs](../git/hosts.md#tokens-each-host-needs), and decide [which tokens you take](../security/accounts-and-login.md#which-tokens-are-taken).

### 6. Try it yourself

1. Log in. The first time, you choose your name and email, and a commit to `main` adds you to `.docs-editor/users.json`. If `main` is protected, that is a pull request, which somebody has to merge first.
2. Change a page and wait two minutes. On the host there is now a branch `docs/…`: your draft is kept there.
3. Publish it. The host has a merged pull request, and the change is on `main`.
4. Log in as somebody who may only read: they see **Read only**, and no Edit button.

## GitHub

1. **Squash merging:** in the repository, **Settings → General → Pull Requests → Allow squash merging**.
2. **People:** **Settings → Collaborators and teams**. *Write* makes an editor, *Read* a viewer.
3. **Protecting `main`:** **Settings → Rules → Rulesets** (or **Branches**), for `main` only. If you require reviews, people press **Ask for review** when they publish, and the pull request is merged on GitHub.
4. **If people use tokens** in an organisation: **Settings → Personal access tokens** of the *organisation* decides whether fine-grained tokens may be used, and whether an owner has to approve each. Until then a token is taken for somebody without access. Classic tokens have to be [authorised for single sign-on](https://docs.github.com/en/authentication/authenticating-with-single-sign-on/authorizing-a-personal-access-token-for-use-with-single-sign-on) where the organisation uses it.

To take only tokens made for this repository, with an end:

```toml
[upstream]
kind = "github"
url = "https://github.com/acme/handbook.git"
token_max_days = 90
classic_tokens = false
```

**GitHub Enterprise Server** works the same, with its own address in `url`. Its API is expected at `https://github.example.com/api/v3`.

## GitLab

1. **Squash merging:** in the project, **Settings → Merge requests → Squash commits when merging**: anything but *Do not allow*.
2. **People:** **Manage → Members**. *Developer* or more makes an editor, *Reporter* a viewer.
3. **Who may merge into `main`:** **Settings → Repository → Protected branches**. A new project lets only *Maintainers* merge. Set **Allowed to merge** to *Developers + Maintainers*, or editors can't publish by themselves: their merge request then waits for a maintainer.
4. **Pipelines:** with *Pipelines must succeed*, publishing leaves the merge request open until they have.
5. **Push rules**, where your GitLab has them: one for branch names must allow `docs/…`, and one for email addresses must allow those people choose when they register.

```toml
[upstream]
kind = "gitlab"
url = "https://gitlab.example.com/acme/team/handbook.git"
```

## Gitea and Forgejo

1. **Squash merging:** in the repository's **Settings**, in the part about pull requests, switch squash merging on.
2. **People:** **Settings → Collaborators**, or a team of the organisation. *Write* makes an editor, *Read* a viewer.
3. **Protecting `main`:** **Settings → Branches**. Let the editors merge; with required approvals, their pull request waits for one.

```toml
[upstream]
kind = "gitea"        # also for Forgejo
url = "https://git.example.com/acme/handbook.git"
```

### A GitLab or Gitea under a path

If the host itself is at an address such as `https://example.com/git/`, name its API too. That is how the server knows where the host ends and the repository begins:

```toml
[upstream]
kind = "gitea"
url = "https://example.com/git/acme/handbook.git"
api = "https://example.com/git/api/v1"       # GitLab: https://example.com/gitlab/api/v4
```

## Azure DevOps

For Azure DevOps Services, at `dev.azure.com`.

1. **The address:** in **Repos → Clone**, copy the one for HTTPS and **leave out the name before the `@`**: `https://contoso@dev.azure.com/contoso/Docs/_git/handbook` becomes `https://dev.azure.com/contoso/Docs/_git/handbook`. Older addresses (`contoso.visualstudio.com`) are the same repository: write the newer one.
2. **Squash merging:** **Project settings → Repositories →** your repository **→ Policies → Branch policies → main**. If *Limit merge types* is on, *Squash merge* has to be ticked.
3. **People:** in the repository's **Security**, *Contribute*, *Create branch* and *Contribute to pull requests* make an editor; the group **Contributors** has them. **Readers** are viewers.
4. **Protecting `main`:** the other branch policies count as always. With required reviewers, the pull request waits for them.
5. **If people use tokens**, the organisation's policies must allow personal access tokens. They need *Code (read and write)*, for this organisation only. With *Project and Team (read)* as well, people can ask anybody in the project's teams for a review.

```toml
[upstream]
kind = "azure"
url = "https://dev.azure.com/contoso/Docs/_git/handbook"
```

> [!NOTE]
> The docs editor's tests run against a simulated Azure DevOps. Go through [the steps to try it](#6-try-it-yourself) with a token *and* with the button, if you allow both, before you tell people: the same person has to find the same account with each.

## Addresses the server connects to

Port 443, from the server only. Allow these and nothing else:

| Host | git | API, for logins and pull requests | With the button, also |
|---|---|---|---|
| GitHub | `github.com` | `api.github.com` | |
| GitHub Enterprise Server | your host | the same, `/api/v3` | |
| GitLab | your host | the same, `/api/v4` | |
| Gitea, Forgejo | your host | the same, `/api/v1` | |
| Azure DevOps | `dev.azure.com` | the same | `login.microsoftonline.com` |

Everybody's token goes only to the host in `url`, and the address in `api`. Both come from the configuration file, never from a request.

## When it doesn't work

| What you see | Do |
|---|---|
| `check-config` says `upstream.url …` | it names what is wrong, and mostly what to write |
| `could not check the token with the host` | the way there is closed: [step 3](#3-try-the-way-there) |
| "You can't open … yet", to somebody who has access | GitHub: the token isn't approved by the organisation, isn't made for this repository, or [the app](login-at-the-host.md#github) isn't installed on it. Elsewhere: the token lacks [a right](../git/hosts.md#tokens-each-host-needs), or `url` has a typing mistake |
| `is upstream.api its API's address?` | the host is [under a path](#a-gitlab-or-gitea-under-a-path) |
| no branch `docs/…` appears | the host refuses the push: the log has its reason |
| `the host could not merge the pull request` | squash merging isn't allowed, or this person may not merge into `main` |

More in [When something is wrong](troubleshooting.md). To go to another host later, follow [Changing where the repository lives](day-to-day.md#changing-where-the-repository-lives).
