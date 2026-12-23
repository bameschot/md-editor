---
order: 4
tags: [git]
---
# Page history

A page's history is its git log: every commit that changed it, following it through renames.

## In the site

**History**, next to *Last changed* at the top of a page, lists its versions with their date, author and message. Open one to see it:

- **This version**: the page as it was, rendered, diagrams included;
- **Changes since**: what changed from that version up to now.

## In the editor

**Version history** (⋯ menu, or the command palette) shows the same list next to the page you're editing. Show a version, compare it with now, and **Restore this version** to make it the page's text again. Restoring is an ordinary change: it is committed to your draft and published like any other.

## Which versions you can see

Versions come only from commits on `main` and, for editors, on your own draft branch. Other people's unpublished drafts never show up in your history, even though they may be on the host as backups.

## Deleted pages

**Move to trash** deletes a page as a commit. Deleted pages stay in the editor's trash (in the sidebar), where you can restore them. The trash is kept in git's own folder, never among the repository's files. Once a deletion is published, the page is still in `main`'s history.
