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
| **In review** | you asked others to look at your changes, and nobody has answered yet |
| **Looks good** | somebody you let look says that it can be published, and nobody asks for a change |
| **Changes asked** | somebody asks you to change something before you publish |
| **Published** | nothing of yours is waiting |

It is there from your first change; you don't have to commit anything. While you read, the same button is at the top of the page when you have changes: **Publish**, or **In review**. Beside it, where there is room, is **Ask for a review**; while you write, that is also in the ⋯ menu and the command palette.

## The window

Press it, and a window shows:

- **the pages you changed**: new, edited, moved or deleted. Click one to see what changed in it, line by line, with the changed words marked. A page's lines are shown as they read, without the signs of Markdown; where only those signs or the address of a link changed, as they are written. Changed pages also have an amber dot in the editor's page list;
- **Discard** beside each page. It makes the page as everyone sees it again: an edited page gets its old text, a new one is removed, a deleted one comes back, a moved one returns to its place with the links to it. **Undo** takes that back, until you close the window. The menu of a page in the list has **Discard changes** too;
- **Open in a large view**, for [all changes at once](#looking-at-your-changes);
- **What did you change?**, suggested from the pages: it becomes the commit message on `main`. Under it there is room for why you made the change.

What you fill in is kept when you close the window without sending it, until you close the browser tab.

Then choose:

- **Publish now**: everyone sees it at once. The window says so, and **View page** takes you there.
- **Ask for review**: others look at it first. See [Reviews](#reviews).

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

The commit on `main` has your summary as its message, your description and the list of pages below it, and you as its author. Others who [wrote in your draft](#when-others-change-your-draft), more than comments, are named too: the window says who, the commit has a `Co-authored-by` line for each, and **What's new** and **History** show their names. On a repository hosted by this server, a draft that was in review has a last line `Reviewed-Draft:` with the name of its branch, so that [the link to the review](reviewing.md#a-link-to-a-review) can say what became of it.

When several people publish at the same moment, the server takes them one after the other, so each draft is merged with the newest `main` once and goes through; nobody is asked to try again. If `main` or your draft branch moved on the host meanwhile (someone pushed from outside the editor), that is merged in again and publishing tries again. Anything you typed while publishing stays in a draft, for next time.

## Reviews

Press **Ask for review** when somebody should look at your changes before everyone sees them. Nobody can open your draft until you do.

### Asking

1. **Who should look at it?** Type part of a name and press **Enter**, or tick people in the list: up to 15. You can also ask nobody by name; everyone who writes can look at it then, and comment on it or fix things.
2. **A note for them**, if you like: what to look at, or by when. It doesn't go to `main` with your changes.
3. Press **Ask for review**.

A name that you typed has to be chosen before the request goes out: the window says so when you forget it.

Those you asked see it under **Reviews**, with the number that waits for them, and can [read it there](reviewing.md). **Copy link** gives you an address to send them.

What else happens depends on where the repository lives:

| Repository | What the request is |
|---|---|
| **GitHub, GitLab, Gitea/Forgejo, Azure DevOps** | a pull request that stays open, with your note at the top. The people are its reviewers there too, and get the host's usual notifications |
| **Hosted by this server** | a commit without changes on your draft's branch, which says who was asked and has your note. The server sends no message: send them the link |
| **Your own checkout** | there is nobody else here, so there is no **Ask for review** |

Your note, and who was asked, can be read by everyone with access to the repository.

### Who can be asked

- **GitHub, GitLab, Gitea/Forgejo**: everyone who may write to the repository, also those who never used this editor.
- **Azure DevOps**: everyone in the project's teams, those who took part in the last 100 pull requests, and those who logged in here. The teams need the permission *Project and Team (read)*: an administrator gives it to [the app](../operations/login-at-the-host.md#azure-devops-with-single-sign-on), and with a token you tick it yourself. Without it, the list has the others.
- **Hosted by this server**: everyone with an account.

A host can refuse somebody. GitLab takes one reviewer for each merge request without a paid plan, for instance. Your changes are still sent for review, and the window says who wasn't asked there, and why. Those people do find it under **Reviews** here.

### While it is in review

When somebody [finishes their review](reviewing.md#finishing-your-review), a message says so, and the Publish button changes from **In review** to **Looks good** or **Changes asked**. Press it for the window:

- **Who looks at it**, each with **No answer yet**, **Looks good** or **Asks for changes**, and what they wrote. Beside it stands whether you changed things since.
- **Ask to look again**, after you changed what somebody asked for. The draft waits for them again.
- **The pages**, each with the number of its open comments. Click that number to read and answer them.

Press **Publish now** when you are ready: everyone sees it at once. With a pull request that merges it, if the host allows that. You don't have to go to the host for it. The window asks first when nobody has said yet that it looks good, when you changed things after that, when somebody asks for a change, or when comments are still open.

Under the list are:

- **Change who looks**: ask others, or no longer ask somebody, or change the note. Reviewers that somebody added on the host stay.
- **Copy link**: the address of this review, to send to somebody.
- **Open on** the host: the pull request there.
- **Take it back from review**: your draft is only yours again. A pull request is closed, not merged. You keep what you wrote, and the next request begins with the same people and words, in a new pull request.

When the host requires approvals or checks before merging, **Publish now** leaves the pull request open and says what the host is waiting for. **Ask somebody** is right there. A **Looks good** given here counts on the host as that person's approval; once it has what it needs, press **Publish now** again.

Meanwhile:

- Edits you make go into the same review, within about a minute and a half.
- What a reviewer changes in it comes back to you about as fast: see [When others change your draft](#when-others-change-your-draft).
- Once it is merged on the host, the editor notices at its next check, deletes the draft branch and puts you back on `main`. When somebody added a commit to the branch after that, the branch stays on the host.
- When it is closed on the host without merging, it is no longer in review. Your draft stays as it is.

## When others change your draft

While your draft is in review, the others can [comment and fix things in it](reviewing.md#commenting-and-fixing) right here. Your draft is also a branch on the host, so they can add to it there: with an accepted suggestion, an edit in the host's own editor, or a commit from their own computer. The editor takes that in:

- A message says who changed which page in your draft, or commented on it. Their commits stay theirs; the editor merges them with yours.
- Changes of both to different parts of a page are put together, and so are [comments](../using/comments.md) of both.
- When you both changed the same lines, nothing changes at either side yet. A banner names them, and **Resolve** opens the [conflict view](updates-and-conflicts.md#the-conflict-view).
- The editor never overwrites the branch on the host: publishing, too, takes in what is there first.

While a pull request is open, this happens about once a minute. Without one, it happens whenever your draft is backed up or published.

## Comments on the pages

Open [comments](../using/comments.md) are published with their page, where everyone who writes finds them; readers of the site don't see them. Resolved ones are taken out first. A change that is only a comment counts as a change of the page, so that it reaches the others.

## Publishing nothing

When your draft holds no changes any more (you undid them, or they are already on `main`), the window says **Everything is published**. Your next change goes into the same draft branch; **Close the draft branch** under **Details** removes it.
