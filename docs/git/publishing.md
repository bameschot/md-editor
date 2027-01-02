---
order: 3
tags: [git]
---
# Publishing

Publishing takes everything in your draft branch to `main`, as one commit.

## The Publish button

The button at the top of the editor says how things are:

| It says | Meaning |
|---|---|
| **Publish · 2 pages** | you changed two pages, and only you see that. On a phone it says **Publish** |
| **In review** | your changes wait for somebody's approval |
| **Published** | nothing of yours is waiting |

It is there from your first change; you don't have to commit anything. While you read, the same **Publish** is at the top of the page when you have changes.

## The window

Press it, and a window shows:

- **the pages you changed**: new, edited, moved or deleted. Click one to see what changed in it, line by line, with the changed words marked. Changed pages also have an amber dot in the editor's page list;
- **Discard** beside each page. It makes the page as it is on `main` again: an edited page gets its old text, a new one is removed, a deleted one comes back, a moved one returns to its place with the links to it. **Undo** takes that back, until you close the window. The menu of a page in the list has **Discard changes** too;
- **Open in a large view**, for [all changes at once](#looking-at-your-changes);
- **What did you change?**, suggested from the pages: it becomes the commit message on `main`. Under it there is room for why you made the change, or what a reviewer should look at.

Then choose:

- **Publish now**: everyone sees it at once. The window says so, and **View page** takes you there.
- **Ask for review** (on hosts with pull requests): see [Reviews](#reviews).

**Details**, at the bottom, has your draft branch, its commits and its backup, whether `main` moved, and **Check for updates**. It opens by itself when something is wrong there.

When your last login is more than three days ago, the editor asks you to log in again when you press **Publish now** or **Ask for review**, in the page, and goes on where you were. Your administrator [sets how long](../reference/configuration.md) that is.

## Looking at your changes

You can see what you changed at any time, without publishing:

- **In the page you're writing**: press **Changes** at the top right, next to **Preview**. What changed since the published version stands beside the text, in the Visual and the Markdown view, and follows what you type. The arrows go from change to change; click a line to go to it in the text. The editor remembers that you had it open. In a small window **Changes in this page** is in the ⋯ menu, and takes the place of the text until you click a line or close it.
- **In all pages**: press **All pages** there, **All changed pages** in the ⋯ menu, or **Open in a large view** in the publish window. The changed pages are on the left and the changes on the right, nearly as large as the window. **N** and **P** go to the next and the previous change, also from one page to the next. **Edit this page** opens the page in the editor with its changes beside it, and **Discard** takes them back.

Up to 2,000 changed pages are listed. Of a very long page you see the first 1,500 lines of the comparison, with a button for the rest.

The published version is the one your draft began with. When others published since, the large view says so, and what they wrote is part of the comparison as soon as you [update](updates-and-conflicts.md).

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

When several people publish at the same moment, the server takes them one after the other, so each draft is merged with the newest `main` once and goes through; nobody is asked to try again. If `main` or your draft branch moved on the host meanwhile (someone pushed from outside the editor), that is merged in again and publishing tries again. Anything you typed while publishing stays in a draft, for next time.

## Reviews

**Ask for review** opens the pull request and leaves it open, for others to look at first. The pull request also stays open when you press **Publish now** and the host requires approvals or checks before merging.

The Publish button then says **In review**, and its window has the link to the pull request, the pages in it, and **Publish now**, which merges it without waiting, if the host allows that. Meanwhile:

- Edits you make go into the same pull request, within about a minute and a half.
- What a reviewer changes in it comes back to you about as fast: see [When others change your draft](#when-others-change-your-draft).
- Once it is merged on the host, the editor notices at its next check, deletes the draft branch and puts you back on `main`. When somebody added a commit to the branch after that, the branch stays on the host.

## When others change your draft

Your draft is a branch on the host, so a reviewer can add to it there: with an accepted suggestion, an edit in the host's own editor, or a commit from their own computer. The editor takes that in:

- A message says who changed which page in your draft. Their commits stay theirs; the editor merges them with yours.
- Changes of both to different parts of a page are put together, and so are [comments](../using/comments.md) of both.
- When you both changed the same lines, nothing changes at either side yet. A banner names them, and **Resolve** opens the [conflict view](updates-and-conflicts.md#the-conflict-view).
- The editor never overwrites the branch on the host: publishing, too, takes in what is there first.

While a pull request is open, this happens about once a minute. Without one, it happens whenever your draft is backed up or published.

## Comments on the pages

Open [comments](../using/comments.md) are published with their page, where everyone who writes finds them; readers of the site don't see them. Resolved ones are taken out first. A change that is only a comment counts as a change of the page, so that it reaches the others.

## Publishing nothing

When your draft holds no changes any more (you undid them, or they are already on `main`), the window says **Everything is published**. Your next change goes into the same draft branch; **Close the draft branch** under **Details** removes it.
