---
order: 1
tags: [site]
---
# Reading the site

Opening the docs editor shows the repository as a documentation site. Each page is a Markdown file, rendered with its diagrams, callouts and pictures.

## Finding your way

- **Navigation.** The tree on the left follows the repository's folders. A folder with a `README.md` (or `index.md`) opens that page; a folder without one gets a generated list of its pages. Files that aren't pages or pictures, such as PDFs, are listed under **Files** as downloads.
- **Addresses follow the files.** `guide/setup.md` is at `/docs/guide/setup`, and the `README.md` of `guide/` is at `/docs/guide/`. Links you share keep working as long as the file stays where it is.
- **On this page.** The second- and third-level headings of the page are listed on the right, and the breadcrumbs at the top show where the file is in the repository.
- **Previous and next** at the bottom follow the order of the navigation.

How the navigation is ordered, and how to change it, is in [Folders and navigation](../repository/folders-and-navigation.md).

## Search

Press `/` (or click the search box), type and press **Enter**. Search covers titles, headings, tags and the text of every page. Each result shows the page's title, its file and the passage that matched.

## What else is on a page

- **Last changed** names who changed the page last, and when. **History** next to it lists every commit that changed the page: open any version rendered, or as the changes from it up to now. See [Page history](../git/history.md).
- **Tags**, written as `#tag` in the text or as `tags:` in the front matter, are listed at the bottom of the page. Each opens a list of the pages with that tag; `/tags/` lists them all.
- **Pages that link here** lists the pages that link to this one.

## Drafts

As an editor, you see your own copy of the repository: the pages you changed but haven't published yet are marked **Draft** in amber, in the navigation, in search and on the page. Nobody else sees them. Viewers see `main`, as the server last fetched it.

## Dark mode and small screens

The site follows your system's light or dark setting; editors can also pick one with the theme button in the editor's top bar. On a narrow screen the navigation folds away behind the **Show pages** button at the top left.

In the [static HTML export](export-and-print.md#the-whole-site-as-static-pages) (such as this site), the moon button at the top right switches between light and dark.

## Keys

| Key | Does |
|---|---|
| `/` | search |
| `e` | edit this page (editors) |
| `Esc` | close the navigation on a small screen |
