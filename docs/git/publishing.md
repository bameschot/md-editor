---
order: 3
tags: [git]
---
# Publishing

Publishing takes everything in your draft branch to `main`, as one commit.

## The dialog

**Publish…** in the branch button opens a dialog that shows:

- each page that goes to `main`: added, edited, moved or deleted;
- a **summary**, suggested from the pages, that becomes the commit message on `main`;
- an optional **description**: why the change was made, or what reviewers should look at;
- on hosts with pull requests, **Leave the pull request open for review**.

When your last login is more than three days ago, the editor asks you to log in again first, in the page: paste your token, access key or secret, and it goes on where you were. Your administrator [sets how long](../reference/configuration.md) that is.

## What happens

```mermaid
flowchart LR
    start(["Publish"]) --> update["Merge main into the draft<br>(conflict view if needed)"]
    update --> kind{"Where is<br>main?"}
    kind -- "GitHub, GitLab,<br>Gitea, Azure DevOps" --> pr["Pull request,<br>squash-merged"]
    kind -- "server-hosted<br>repository" --> direct["Squash commit<br>pushed to main"]
    kind -- "local checkout" --> local["Squash commit pushed<br>to the remote's main"]
    pr & direct & local --> done(["Draft deleted;<br>back on main"])
```

1. **`main` is merged into your draft first.** If the same part of a page changed on both sides, the [conflict view](updates-and-conflicts.md#the-conflict-view) opens, and publishing carries on after **Finish update**.
2. **Then, depending on where the repository lives:**
   - **GitHub, GitLab, Gitea/Forgejo, Azure DevOps:** your draft branch is pushed, a pull request is opened (or the open one reused) and squash-merged, all with your own token. The host's branch protection applies.
   - **A server-hosted repository:** one squash commit is pushed to `main`.
   - **Your own checkout:** one squash commit is pushed to your checkout's remote with your git credentials, and your local `main` follows. Without a remote, your local `main` moves to it. See [Local checkouts](local-checkouts.md).
3. **The draft branch is deleted**, in your working copy and on the host, and you are back on `main`. Your next edit starts a new draft.

The commit on `main` has your summary as its message, your description and the list of pages below it, and you as its author.

When several people publish at the same moment, the server takes them one after the other, so each draft is merged with the newest `main` once and goes through; nobody is asked to try again. If `main` moved on the host meanwhile (someone pushed from outside the editor), it is merged in again and publishing tries again. Anything you typed while publishing stays in a draft, for next time.

## Reviews

Tick **Leave the pull request open for review** to have others look first. The pull request is opened and left open; its button in the dialog opens it on the host.

The pull request also stays open when the host requires approvals or checks before merging. In both cases:

- Edits you make in the meantime go into the same pull request.
- Once it is merged on the host, the editor notices at its next check, deletes the draft branch and puts you back on `main`.

## Publishing nothing

When your draft holds no changes any more (you undid them, or they are already on `main`), the dialog offers **Close the draft**, which only removes the draft branch.
