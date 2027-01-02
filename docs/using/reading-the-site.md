---
order: 1
tags: [site]
---
# Reading the site

Opening the docs editor shows the repository as a documentation site. Each page is a Markdown file, rendered with its diagrams, callouts and pictures.

## Finding your way

- **Navigation.** The tree on the left follows the repository's folders. A folder with a `README.md` (or `index.md`) opens that page; a folder without one gets a generated list of its pages. Files that aren't pages or pictures, such as PDFs, are listed under **Files** as downloads.
- **Addresses follow the files.** `guide/setup.md` is at `/docs/guide/setup`, and the `README.md` of `guide/` is at `/docs/guide/`. When a page or a folder has moved, its [old address](#old-addresses) leads to the new one.
- **On this page.** The second- and third-level headings of the page are listed on the right, and the breadcrumbs at the top show where the file is in the repository.
- **Previous and next** at the bottom follow the order of the navigation.

How the navigation is ordered, and how to change it, is in [Folders and navigation](../repository/folders-and-navigation.md).

## Search

Press `/` (or click the search box), type and press **Enter**. Search covers titles, headings, tags and the text of every page. Each result shows the page's title, its file and the passage that matched.

## What else is on a page

- **Last changed** names who changed the page last, and when. **History** next to it lists every commit that changed the page: open any version rendered, or as the changes from it up to now. See [Page history](../git/history.md).
- **Looked after by** names the page's owner, and **Next review by** says when it is to be checked again. Once that date has passed, a notice at the top warns that the page may be out of date. Both come from the page's [front matter](../repository/folders-and-navigation.md#front-matter).
- **Tags**, written as `#tag` in the text or as `tags:` in the front matter, are listed at the bottom of the page. Each opens a list of the pages with that tag; `/tags/` lists them all.
- **Pages that link here** lists the pages that link to this one.

## What's new, and following pages

**What's new**, at the bottom of the navigation, lists what was published on `main`, newest first: who, when, the message, and the pages that are new, changed, moved or deleted. A merged pull request is one entry. Drafts aren't in it.

**Follow**, at the top of a page, marks that page as one you care about. On a folder's own page the button follows every page in the folder, and on the home page every page there is.

- A number next to **What's new** counts the pages you follow that somebody else changed since you last looked.
- **What you follow**, on that page, shows only those changes, and is where you stop following something.
- What was published since your last visit is marked **New**.
- A page that moves is still followed at its new place.

An editor's list goes with their account, to every device. The server keeps nothing about viewers, so a viewer's list stays in the browser they made it in. There are no emails or other messages: the number shows when you open the site.

## Old addresses

When a page is moved or renamed, in the editor or with git, its old address goes on to the new one, over several moves if need be, and a line at the top says where it came from. The same holds for folders, and for links in pages that still point to the old place.

This is found in the repository's history, so there is nothing to set up. Git recognises a move when most of the text stayed the same: a page that was moved and rewritten in one commit counts as deleted and new. If a new page takes the old address, that page is shown. The address of a deleted page says who deleted it, and when.

## Documentation health

**Documentation health** lists the pages that need attention:

| List | What is in it |
|---|---|
| Due for a review | pages whose `review` date has passed |
| Broken links | links to pages or files that don't exist, and `[[Titles]]` no page has |
| Missing pictures | pictures that aren't in the repository |
| Dates that can't be read | a `review` or `reviewed` that isn't a date, such as `review: soon` |
| Pages nothing links to | pages you only find through the navigation or search |
| Reviews coming up | in the next 60 days |

Choose a name at **Looked after by** to see one person's pages. As an editor you see your own drafts in it, so a page you repair leaves your list at once and everybody else's when you publish. Links to other websites and to sections of a page (`#section`) are not checked. Templates are left out.

The link to it is shown to editors, who can repair things. Viewers can open it at `/health`.

## Reviews

For editors on a server: the drafts that wait for your review, with their number beside the link. See [Reviewing a draft](../git/reviewing.md).

## Drafts

As an editor, you see your own copy of the repository: the pages you changed but haven't published yet are marked **Draft** in amber, in the navigation, in search and on the page. Nobody else sees them. Viewers see `main`, as the server last fetched it.

The branch button at the top opens something else to read: a colleague's draft that is in review, `main` without your changes, or another branch. See [Opening another branch](../git/branches.md).

## Dark mode and small screens

The site follows your system's light or dark setting. Pick another under **Appearance** in the account menu: your initials, at the top right. On a narrow screen the navigation folds away behind the **Show pages** button at the top left.

In the [static HTML export](export-and-print.md#the-whole-site-as-static-pages) (such as this site), the moon button at the top right switches between light and dark.

## Keys

| Key | Does |
|---|---|
| `/` | search |
| `e` | edit this page (editors) |
| `Esc` | close the navigation on a small screen |
