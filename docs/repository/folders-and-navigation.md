---
order: 1
---
# Folders and navigation

## How the navigation is built

The navigation follows the folders. Within a folder, pages and subfolders are sorted:

1. by `order:` in their front matter, lowest first (a folder uses its `README.md`'s `order:`);
2. then the ones without `order:`, by title, A to Z.

```markdown
---
order: 2
---
# Configuration
```

Previous and next at the bottom of each page follow the same order.

### Or write the order down: `SUMMARY.md`

A `SUMMARY.md` at the top of the repository, in mdBook's format, replaces the folder order with your own:

```markdown
# Summary

[Introduction](README.md)

# Guides

- [Getting started](getting-started/README.md)
  - [Installation](getting-started/installation.md)
  - [Configuration](getting-started/configuration.md)
- [Architecture](architecture/README.md)
```

`# Headings` start groups, indented items nest, and links outside a list are pages before or after the groups. Pages it leaves out are still on the site, just not in the navigation.

## Titles

A page's title is the `title:` in its front matter, else its first heading, else its file name.

## Front matter

An optional block of YAML at the very top of a page:

```yaml
---
title: Setting up
order: 1
tags: [onboarding, setup]
description: Install the tools and get access.
owner: Ann Example
review: 2027-06
---
```

| Key | Does |
|---|---|
| `title` | the page's title, in the navigation, search and links |
| `order` | its place in the navigation |
| `tags` | tags, as well as `#tags` in the text |
| `description` | a one-line summary, for other tools such as static site generators (the docs editor doesn't show it) |
| `owner` | who looks after the page: a name, or several as `[Ann, Bo]`. Any name will do; it is shown on the page and gives nobody extra rights |
| `review` | when the page is to be checked again: `2027-06-30`, or `2027-06` for the end of that month. After that day the page says that it may be out of date, and it is listed under [Documentation health](../using/reading-the-site.md#documentation-health) |
| `reviewed` | when somebody last checked it, shown on the page (optional) |

Front matter is kept in the file but left out of the rendered page. GitHub shows it as a small table at the top of the file.

## What is left out of the navigation

- folders starting with a dot, and `node_modules`;
- `assets/` folders (the pictures in them still show on their pages);
- the templates folder (`templates/` unless configured otherwise);
- `SUMMARY.md` itself;
- `.docs-editor/`, which holds the server's users file, is left out everywhere: navigation, search and exports.

## Addresses

The site's addresses follow the files:

| File | Address |
|---|---|
| `README.md` | `/docs/` |
| `guide/setup.md` | `/docs/guide/setup` |
| `guide/README.md` | `/docs/guide/` |
| a heading `## Install on macOS` | `…#install-on-macos` |

Moving a file changes its address, and the [old address](../using/reading-the-site.md#old-addresses) goes on to the new one. In the static export only the new address works.

In the [static export](../using/export-and-print.md#the-whole-site-as-static-pages) `guide/setup.md` becomes `guide/setup.html` and `guide/README.md` becomes `guide/index.html`.

## Files and folders the editor makes

- A new page's file name comes from its title, in kebab-case: *Setup guide* is `setup-guide.md`. A taken name gets `-2`, `-3`.
- A new folder starts with a `README.md` titled after it, because git keeps no empty folders.
- Pasted pictures go into `assets/` beside the page.
- Daily notes go into `daily/`.
