---
order: 5
---
# Your first change

A walk through one change, from reading a page to having it on `main`. It is the same locally and on a server; where they differ, it says so.

## 1. Find the page

Opening the editor shows the repository as a documentation site. Use the navigation on the left, or press `/` and search. See [Reading the site](../using/reading-the-site.md).

## 2. Edit it

Press **Edit** at the top of the page, or `e`. The page opens in the editor, at the same address. Would you rather not see Markdown? Choose **Visual** at the top right, and [type in the finished page](../using/visual-view.md). Otherwise type as you would in any editor: Markdown is coloured as you type, `/` at the start of a line offers headings, lists, tables, diagrams and more, and the preview beside it shows the result. See [Writing and editing](../using/writing.md).

## 3. Let it save

There is no save button to remember. What you type is saved within seconds. Ten minutes after your first change, everything you changed is committed with a message like *Update guide/setup.md* and you as the author.

The first commit starts your **draft branch**, for example `docs/ann-1f3a9c2b/2026-12-23`. It collects your changes until you publish them. Nobody else sees it in the editor; on a token host it is also pushed to the host as a backup, at most once a minute. See [Saving and draft branches](../git/saving-and-drafts.md).

The button at the top now says **Publish · 1 page**: you have a change that only you see. The page has an amber dot in the list on the left.

## 4. Go back to reading

Press **Back to reading** to go back to the page. Your change shows there, marked as a **Draft** in amber, in the navigation, in search and on the page itself. Only you see drafts.

## 5. Publish

Press **Publish**, on the page or in the editor. A window lists the pages you changed; click one to see what changed in it, or discard it. Say in a few words what you changed (a suggestion is filled in).

Press **Publish now**. The window says when everyone can see it, and **View page** takes you there. Your draft's commits become one commit on `main`, with your summary as its message and you as its author:

- **On GitHub, GitLab, Gitea/Forgejo or Azure DevOps** a pull request is opened and squash-merged with your own token, so the host's branch protection still applies.
- **On a server-hosted repository** the commit goes straight to `main`.
- **Locally** the commit is pushed to your checkout's remote, with your own git credentials.

On a server you can press **Ask for review** instead, and choose [who should look at it first](../git/publishing.md#reviews). They find it under [Reviews](../git/reviewing.md), and the button at the top changes to **Looks good** or **Changes asked** when they answer.

The draft branch is then removed, and your next edit starts a new one. See [Publishing](../git/publishing.md).

## If someone else changed the same page

While you work, the editor checks `main` every five minutes. When others published, a banner says who, and how many pages, with **Update now**. If you and someone else changed the same part of a page, a conflict view shows both versions side by side, rendered, and asks which to keep. Publishing does the same check first. See [Updates and conflicts](../git/updates-and-conflicts.md).
