---
order: 1
tags: [git]
---
# Saving and draft branches

## Saving is committing

What you type is written to your working copy as you go. Then it is committed:

- **ten minutes** after the first change that isn't committed yet, together with everything you changed since (`commit_interval` in [the configuration](../reference/configuration.md#server)),
- **half a minute** after it while a pull request with your draft is [in review](publishing.md#reviews), so that the others see it,
- or at once when you press **Publish**, which also takes along what you typed last.

Only what you change is changed in the file: a page with Windows line endings keeps them.

Each commit gets a generated message, such as *Update guide/setup.md* or *Rename guide/old.md → guide/new.md*, and you as its author. Moves, renames and deletions are commits too, with the links they rewrote in the same commit.

## Your draft branch

Your first commit after publishing (or ever) starts a **draft branch** from `main`. It collects all your changes, to any number of pages, until you publish them.

| Where | Branch name | Example |
|---|---|---|
| On a server | `docs/<login>-<account hash>/<date>` | `docs/ann-1f3a9c2b/2026-12-23` |
| On your machine | `docs/<your user name on the computer>/<date>` | `docs/ann/2026-12-23` |

A name that is taken gets `-2`, `-3` and so on. On a server, the short hash of your account id keeps two people's branches apart even when their logins look alike once made fit for a branch name (`ann` and `ann-`); nobody can choose it. The name is fixed when the branch starts, so renaming your account on the host later doesn't touch it.

## Backups on the host

On a token host (GitHub, GitLab, Gitea/Forgejo, Azure DevOps), your draft branch is pushed to the host at most once a minute, with your own token. If the server's disk were lost, your unpublished work would still be on the host. On a server-hosted repository, drafts are pushed to the server's own bare repository. Locally, they are pushed to your checkout's remote, with your git credentials, when it has one.

> [!WARNING]
> Backed-up draft branches are visible to everyone with access to the repository on the host. The Publish window says so under **Details**. Don't put anything in a draft that the repository's readers may not see.

A backup never overwrites what somebody else added to your draft branch on the host: that is [taken in first](publishing.md#when-others-change-your-draft).

When the host stops accepting your token (it expired or was revoked), your session ends at the next check, and a window over the page says why. Everything you typed is kept: log in with a new token and carry on where you were. If a push is refused before that check, backups pause and a banner asks you to log in again.

## Where you are

The [Publish button](publishing.md#the-publish-button) in the top bar says whether you have changes that nobody else sees. **Details** in its window shows:

- your draft branch;
- how many commits aren't on `main` yet, and when they were last backed up;
- **Check for updates** and, when `main` moved, **Update now**;
- **Commit now**, on a branch you chose yourself in a [local checkout](local-checkouts.md).

## When the server stops

Stopping the server (Ctrl-C, a service stop or any SIGTERM) commits whatever was still waiting first. If the server is killed or loses power, saved text is not lost either: it is in your working copy on disk, and is committed when you next open the editor.
