---
order: 5
tags: [git]
---
# Local checkouts

In local mode (`python3 -m app local <checkout>`) the docs editor works in a git checkout that is also yours: you may have your own changes in it, use it from a terminal or another editor, and push it with your own credentials. The editor is built to share it politely.

## What it does in your checkout

| | |
|---|---|
| Files | edited in place: what you save is in the checkout at once |
| Commits | only the files the editor changed, with your git identity (`user.name`, `user.email`) |
| Your own work | uncommitted and staged changes of yours are left alone, never committed by the editor |
| Remote | `origin`, with your git credentials (SSH keys, credential helper) |
| `main` | the configured branch, else `main`, else `master` |
| Fetches | `origin`, every five minutes while the editor is open |

The editor remembers which files it changed, across restarts, so its commits never pick up anything else.

## Which branch it commits to

```mermaid
flowchart TD
    change["The editor has a change to commit"] --> where{"Which branch is<br>checked out?"}
    where -- "main" --> start["Start a docs/… draft branch<br>and switch to it"]
    where -- "its own docs/… draft" --> draft["Commit on the draft"]
    where -- "another branch<br>you checked out" --> yours["Commit on that branch"]
    where -- "none (detached HEAD)" --> stop["Nothing is committed;<br>the editor says why"]
```

- **On `main`**, the first commit starts a draft branch, `docs/<you>/<date>`, named after your user name on the computer, and switches the checkout to it. Your own uncommitted changes come along, untouched, as git does with any branch switch.
- **On a branch you checked out yourself**, the editor commits there. That is how you use the editor on a feature branch: the branch stays yours, and you push and merge it as you normally would. The Publish button shows the branch's name, and its window has **Commit now**; publishing is only for the editor's own draft branches.

## Backups and publishing

- **Backups.** When the checkout has a remote, your draft branch is pushed to it, at most once a minute.
- **Publishing** makes one squash commit of the draft on top of `main` and pushes it to the remote's `main`, with your credentials. Your local `main` then follows. There is no pull request in local mode: you publish to `main` directly, as you could from the terminal.
- **Without a remote**, publishing moves your local `main` to the squash commit.
- Afterwards the checkout is back on `main`, and the draft branch is deleted locally and on the remote.

## When it can't publish yet

Publishing stops, and says what to do, when your git work and the editor's would get mixed up:

- **Your local `main` has commits that aren't on the remote yet.** Push them first, so publishing doesn't take them along unannounced.
- **Without a remote, `main` has commits made outside the editor.** Merge `main` into the draft branch first (or use **Update now**), so they are part of what you publish.
- **The checkout isn't on the editor's draft branch.** Switch back to it, or publish your own branch your usual way.

## Using git alongside

You can keep using git in a terminal while the editor runs:

- Commit, stash or discard your own changes as usual; the editor commits only its own files.
- You can switch branches in the editor too, with [the branch button](branches.md#in-your-own-checkout) at the top.
- If you switch branches in the terminal, the editor follows: it reads the files of the branch that is checked out, and commits to it as above.
- What you typed belongs to the branch you typed it in. When another one is checked out before it was saved, it is kept in the browser, and a badge in the top bar says so: *1 change kept for feature/x*. It is saved as soon as that branch is open again. Click the badge to see what it is, or to throw it away.
- Changes made to files from outside show up when you come back to the editor's window. When you were writing in the same page, both are put together.
- **Ctrl-C** in the editor's terminal commits whatever was still waiting before it stops, so nothing is left half-saved.

> [!TIP]
> A clean `main` with a remote is the smoothest start: the editor's drafts and your own branches then never meet.
