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
| **Yours** | your own, with the people it still waits for |

Each has what others said about it so far, and how many comments are open. A draft waits for you until you [finish your review](#finishing-your-review), or until it is published or taken back. When its author asks you to look again, it waits for you once more.

## Opening one

Click a title. You see who asks, their note, and which pages are new, edited, moved or deleted. Click a deleted page to read what would go. Then:

- **Open this draft** goes to the first page that changed, or click one of the pages.
- **Back to your draft**, in the bar at the top, takes you back. What you were writing waits until then. See [Reading it, and coming back](branches.md#reading-it-and-coming-back).

Then read, [comment](#commenting-while-you-read), [change the text](#commenting-and-fixing) where that is quicker, and [finish your review](#finishing-your-review).

## Commenting while you read

You don't have to open the editor for it:

1. Select the words you mean. A **Comment** button appears beside them; **Ctrl+Alt+M** (⌥⌘M on a Mac) does the same.
2. Write your comment in the pane beside the page and press **Ctrl+Enter** or **Comment**. It is saved at once. When that isn't possible, without a connection for instance, a message says so, and the comment is kept in your browser until it is.

A comment that you began and didn't send stays where you wrote it: **Back to your draft** and **Finish review** ask you to send it or throw it away first.

**Comments** at the top right shows and hides the pane, and has the number of open comments. When there are some, the pane is open from the start, where the window has room for it. Commented words are marked in the page: click them to go to what was said. Replying and resolving work [as in the editor](../using/comments.md#reading-and-replying).

With nothing selected, **Comment** in the pane is about the whole page. You can comment the same way on the changed pages of your own draft while you read them.

## Finishing your review

Press **Finish review** in the bar above the draft, or on the page that is about it, and choose:

| Choice | Says |
|---|---|
| **Looks good** | it can be published as it is |
| **Please change something** | it isn't ready yet |

Add a few words if you like, and press **Send**. The author gets a message, sees it in their **In review** window, and the draft stops waiting for you. What you wrote in the draft goes with it, and you are back at your own pages.

You can answer more than once: **Change your answer** is on the page of the review, and your last answer counts. When the draft changed after your answer, it says so beside it. New comments don't count as a change.

On a git host your answer is a review on the pull request, under your name:

| Host | Looks good | Please change something |
|---|---|---|
| **GitHub, Gitea/Forgejo** | *Approve* | *Request changes* |
| **GitLab** | *Approve* | a comment, and your approval is taken back if you gave one |
| **Azure DevOps** | *Approve* | *Wait for author* |

Reviews given on the host show up here in the same way. On a repository hosted by this server the answer is a commit without changes on the draft's branch.

Your answer doesn't publish anything. That is up to the author, and on a git host also to its rules.

## Commenting and fixing

To change the text of a draft in review, press **Edit** on a page. A bar above the text says whose draft it is, with the way back. Unless you chose another view before, you see the page as it looks (**Visual**). You write in it as in your own: comments, a typing error, a new paragraph, another page.

- **It goes to the author by itself**, within about two minutes, as commits under your own name. They see who changed which page, next to what they write themselves.
- **The button at the top** says where it stands: **Nothing written yet** before you begin, **Goes to Ann** while something of yours is on its way, **All sent** after that. Press it to read more, or for **Send it now**.
- **The same lines changed by two people** open the [conflict view](updates-and-conflicts.md#the-conflict-view), for whoever comes second.
- **Only the author publishes**, discards pages and takes the draft back from review. When you changed something in a page, and not only commented, you are named as an author too when it is published.

Your own draft waits meanwhile, and pages that are only in it are not found until you are back; the message there takes you to them. **Back to your draft** is in the bar above the pages and in the window of that button.

### When what you wrote isn't there yet

What you write goes to the author by itself, also after you went back to your own draft. Sometimes it can't, and a bar above your pages and in the editor says so until it is solved:

| The bar says | What to do |
|---|---|
| somebody changed the draft in the same places as you did | **Open it**, press **Resolve**, and choose what each place should say |
| it takes a login at the host | **Log in again**, and it is sent |
| it could not be sent | nothing: it is kept and tried again. **Open it** shows what you wrote |

You can't finish your review before the first is settled.

### When the draft is published or taken back

You return to your own pages, and a message says so, also while you are writing. What you wrote there last may not have been sent yet:

| The draft was | What wasn't sent yet |
|---|---|
| published | moves into your own draft, for you to publish |
| taken back from review | still goes to its author. If that isn't possible, it moves into your own draft |

When your own draft says something else in the same lines, the newest words stand, and the message names the page so that you can look it over. The other words are in your draft's commits, under **History** of that page. Text that you typed without a connection, or in another window, goes the same way as soon as it can: a message says which pages it was. So does text that reached the draft just after it was published.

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
