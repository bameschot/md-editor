---
order: 7
tags: [git, review]
---
# Reviewing a draft

When somebody [asks for a review](publishing.md#reviews), you read their draft as finished pages, before everyone else sees them. Reviews are for editors, on a server.

## What waits for you

**Reviews** in the list of pages has the number of drafts that wait for you. While you write, **Reviews · 2** stands at the top. It changes within a minute or two, without loading the page again.

Click it for the list:

| Part | Drafts |
|---|---|
| **Waiting for you** | you were asked, here or on the host |
| **Others in review** | everyone else's. You can read those too |
| **Yours** | your own, with the people you asked |

A draft waits for you until it is published or taken back. On a git host it also stops when the host no longer lists you as somebody it waits for.

## Opening one

Click a title. You see who asks, their note, and which pages are new, edited, moved or deleted. Then:

- **Open this draft** goes to the first page that changed, or click one of the pages.
- **Back to your draft**, in the bar at the top, takes you back. What you were writing waits until then. See [Reading it, and coming back](branches.md#reading-it-and-coming-back).

You can't write in it: tell the author what you think, or comment on the pull request on the host.

## What changed in a page

Beside the text of a changed page:

| Mark | Means |
|---|---|
| a green line | this is new |
| an amber line | this was changed |
| a red dash | something was here, and is gone |

**Next change**, or **N**, goes from one to the next. **What changed** shows the same by the words: what went and what came. At the bottom of the page is the next changed page.

A new page has no marks, since all of it is new. A list or a table is marked as a whole.

What is compared is the page as it was on `main` when the draft last took that in. What others published since doesn't show as a change.

## A link to a review

**Copy link** is on the page of a review, and in the author's **In review** window. Who opens the link logs in if needed and sees what the review is about. Their own work stays as it is until they press **Open this draft**.

The link works for editors, as long as the draft is in review. After that, and for a draft that was never sent, it says that it isn't in review.
