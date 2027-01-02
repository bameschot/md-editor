---
order: 8
tags: [git, review]
---
# Opening another branch

A draft is a branch of the repository. The button with the branch sign at the top, in the site and in the editor, says what you have open: **Your draft**, **Published**, **Bo's draft** or the name of a branch. Click it to open something else. It is for editors; who only reads the site sees `main`.

## Finding a branch

Type a few words of what you know: a person, a title, the branch's name or a page that was changed in it. The list shows who it is from (not the name of a draft's branch, which you can still search for), the pages that differ from `main`, and how old it is.

| Filter | Shows |
|---|---|
| **All** | everything you may open |
| **Waiting for me** | the drafts that you were asked to [review](reviewing.md), here or on the host |
| **Mine** | your own drafts |

With the keyboard: the arrow keys choose, **Enter** opens, **Esc** empties the search and then closes the list.

## What is in the list

On a server:

- **Your draft**, when you have one. It is yours to edit, as always.
- **Published pages**, which is `main` as everybody reads it: without your own changes.
- **Drafts in review**: those that were [sent for review](publishing.md#reviews), with their title and author. On a host those are the open pull requests into `main`.
- **Other branches** of the repository.
- **Earlier drafts of yours** that are still on the host.

A draft that somebody has not sent for review is theirs alone. It isn't in the list, and the server answers as if it didn't exist, even to someone who knows its name. When a request is taken back, or its pull request closed without merging, the draft is out of reach again.

The list of pull requests is asked from the host about once a minute while somebody is here, for everyone together.

## Reading it, and coming back

Opening a branch puts your working copy on it, as `git switch` does. What you were writing is committed to your draft first, and the draft waits. It goes on being backed up.

- **A bar above the pages** says what is open, with **Open on GitHub** (or whatever your host is) where there is a pull request, **About this review**, and the list of pages that were changed. It also has the note that came with the request. Those pages are also marked in the navigation, and [what changed is marked in them](reviewing.md#what-changed-in-a-page).
- **Everything follows**: navigation, search, history, documentation health and the HTML download are of that branch. What's new stays about `main`.
- **A draft in review is there to help with.** **Edit** is there, and what you write goes to its author: see [Commenting and fixing](reviewing.md#commenting-and-fixing). You can [comment while you read](reviewing.md#commenting-while-you-read), and **Finish review** tells the author [whether it looks good](reviewing.md#finishing-your-review). Publishing it is up to them.
- **Everything else is to read only**: `main`, other branches and your earlier drafts. There is no **Edit** or **Publish** until you are back.
- **All your windows go along**, since they share one working copy. A window in which you were writing changes to reading. If something typed there was not saved yet, a page you had only just begun included, it is kept for the draft you wrote it in and saved when that is open again. A badge in the editor's top bar says so: *1 change kept for your own draft*. That also holds when you close that window: another one of this browser saves it.
- **While a draft is being opened, you can't type** in that window, for the moment it takes.
- **Pins, word goals and open tabs** of pages that are only in your own draft are there again when you are back.
- **It keeps up.** What is added to the branch on the host shows within about a minute while you use the site.

**Back to your draft** in the bar (or **Your draft** in the list) takes you back to your own pages. Your open tabs are still there.

When a draft is published or taken back from review while you have it open, you are taken back to your own pages, and a message says so. [What you wrote there](reviewing.md#when-the-draft-is-published-or-taken-back) isn't lost.

## In your own checkout

In [local mode](local-checkouts.md) opening a branch is an ordinary `git switch`, and you can write on every branch. The list has your local branches and those of `origin`; one that exists only there gets a local branch that follows it. Drafts that others pushed from the docs editor are left out.

The editor commits its own changes before it switches. Your other uncommitted changes come along when git allows it. When git doesn't, because they would be overwritten, nothing is switched and you see what git said: commit or stash them first.
