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

Click a title. You see who asks, their note, and which pages are new, edited, moved or deleted. Click a deleted page to read what would go. Then:

- **Open this draft** goes to the first page that changed, or click one of the pages.
- **Back to your draft**, in the bar at the top, takes you back. What you were writing waits until then. See [Reading it, and coming back](branches.md#reading-it-and-coming-back).

Then say what you think: with [comments in the page](../using/comments.md), by [changing the text](#commenting-and-fixing) yourself, or on the pull request on the host.

## Commenting and fixing

With a draft in review open, press **Edit** on a page. A bar above the text says whose draft it is, with the way back. Unless you chose another view before, you see the page as it looks (**Visual**). You write in it as in your own: comments, a typing error, a new paragraph, another page.

- **It goes to the author by itself**, within about two minutes, as commits under your own name. They see who changed which page, next to what they write themselves.
- **The button at the top** says where it stands: **Nothing written yet** before you begin, **Goes to Ann** while something of yours is on its way, **All sent** after that. Press it to read more, or for **Send it now**.
- **The same lines changed by two people** open the [conflict view](updates-and-conflicts.md#the-conflict-view), for whoever comes second.
- **Only the author publishes**, discards pages and takes the draft back from review. When you changed something in a page, and not only commented, you are named as an author too when it is published.

Your own draft waits meanwhile, and pages that are only in it are not found until you are back; the message there takes you to them. **Back to your draft** is in the bar above the pages and in the window of that button.

### When the draft is published or taken back

You return to your own pages, and a message says so, also while you are writing. What you wrote there last may not have been sent yet:

| The draft was | What wasn't sent yet |
|---|---|
| published | moves into your own draft, for you to publish |
| taken back from review | still goes to its author. If that isn't possible, it moves into your own draft |

When your own draft says something else in the same lines, the newest words stand, and the message names the page so that you can look it over. The other words are in your draft's commits, under **History** of that page. Text that you typed without a connection, or in another window, goes the same way as soon as it can.

## What changed in a page

Beside the text of a changed page:

| Mark | Means |
|---|---|
| a green line | this is new |
| an amber line | this was changed |
| a red dash | something was here, and is gone |

**Next change**, or **N**, goes from one to the next. Above the page it says how many there are. **What changed** shows the same by the words, without the signs of Markdown: what went and what came. Where only those signs or the address of a link changed, you see the lines as they are written. At the bottom of the page is the next changed page.

A new page has no marks, since all of it is new. A list or a table is marked as a whole.

What is compared is the page as it was on `main` when the draft last took that in. What others published since doesn't show as a change.

## A link to a review

**Copy link** is on the page of a review, and in the author's **In review** window. Who opens the link logs in if needed and sees what the review is about. Their own work stays as it is, and waits when they press **Open this draft**.

The link is for editors. Once the review is over it says what became of it: that it was published, or taken back, and when. For a draft that was never sent it only says that it isn't in review.
