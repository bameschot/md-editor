---
order: 3
---
# The documentation repository

The repository is the product, not the editor. It is a tree of folders with one Markdown file per page and pictures beside them, with no files that only the docs editor understands. It reads well on GitHub and GitLab, in any text editor and in static site generators, and keeps doing so if you stop using the docs editor.

## A typical layout

```text
README.md                  the site's start page
getting-started/
  README.md                the folder's own page
  installation.md
  configuration.md
  assets/                  pictures for this folder's pages
    config-screen.png
architecture/
  README.md
  overview.md
  services/                folders nest to any depth
    README.md
    auth.md
templates/                 templates for new pages, not in the navigation
  meeting-notes.md
.docs-editor/
  users.json               on a server: the editors who registered (never shown)
```

- **One page is one `.md` file.** Folders are the sections of the site.
- **A folder's page** is its `README.md` (or `index.md`). A folder without one gets a generated list of its pages.
- **Pictures** go in an `assets/` folder beside the pages that show them.
- **Other files**, such as PDFs, are listed in the site as downloads.

| Page | What it covers |
|---|---|
| [Folders and navigation](folders-and-navigation.md) | how the navigation is built and ordered, front matter, `SUMMARY.md`, what is left out, addresses |
| [Markdown and portability](markdown.md) | what the Markdown understands, and what renders elsewhere |

This site's own source is such a repository: the `docs/` folder of the docs editor's repository.
