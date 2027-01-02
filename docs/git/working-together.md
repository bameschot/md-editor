---
order: 7
tags: [git]
---
# Working together and offline

## Who else is here

On a server, the editor shows who else has a page open in the editor: their initials on the page's tab, its row in the sidebar and the page's header, with their names on hover.

- Only a display name and a page path are shared, only between editors of this server, and only for pages that are on `main`. A page that exists only in someone's draft is never announced.
- Reading the site doesn't count; only having the page open in the editor does.
- Changes show within 10 seconds (`presence_interval` in [the configuration](../reference/configuration.md#server)).
- Someone not heard from for 75 seconds is gone.

Presence is a heads-up, not a lock. To work on the same text before it is published, let one of you [ask for a review](publishing.md#reviews): the others [write in that draft](reviewing.md#commenting-and-fixing). Else each has a draft of their own. Two people can edit the same page; whoever updates or publishes second resolves the overlap in the [conflict view](updates-and-conflicts.md#the-conflict-view).

Local mode has no presence: you're the only one there.

## When the connection drops

The editor keeps working when the connection to the server drops:

- Your changes are saved in the browser (IndexedDB), and a badge in the top bar counts how many wait.
- When the connection is back, each change is sent with the version it was made from, and the server writes it only onto that version.
- If the page changed in the meantime (in another window, or by an update), the two versions are merged by Markdown block, and the comments of both are kept. When both changed the same part, the conflict view asks which to keep.
- Moving, renaming and deleting need the connection.

The page itself needs the server to load: you can't start the editor offline, only keep going.

> [!CAUTION]
> Changes that wait offline, or for a login after your session ended, are kept in the browser unencrypted, under your account. On a shared computer, log out when you're done: logging out tries to send what waits, and asks before deleting anything that couldn't be sent.

## Several windows, several people, one browser

- Two windows of your own share one working copy: what you save in one shows in the other, and when you [open another branch](branches.md) in one, the others go along.
- Every save says which version of the page it was made from. When there is a newer one by then, the two are put together, and your cursor stays where you are typing. Where both changed the same part, what you are typing stays, and a message offers the other version, which is in the page's version history too.
- If someone else logs in in the same browser while your page is open, that page starts over as them instead of mixing your work with theirs. Your unsent offline changes stay queued under your own account, for when you log in again.
