---
order: 8
tags: [editor, site]
---
# Exporting, printing and sharing

## One page

From the editor's ⋯ menu:

| Choice | Gives |
|---|---|
| **Export as HTML** | one self-contained `.html` file: the page with its pictures and diagrams, a light and dark theme, a table of contents and a search box |
| **Download .md** | the page's Markdown |
| **Print / save as PDF** | the browser's print dialog, with the page laid out for paper; folded callouts print open |
| **Copy as rich text** (Ctrl+Shift+C) | the selection, or the page, ready to paste into an email, Google Docs or Word |

[Comments](comments.md) are left out. When the page has some, the menu also has **Export as HTML, with the comments** and **Print with the comments**; **Download .md** always has them.

Select several pages in the sidebar (Ctrl/⌘-click or Shift-click) to export them together as one HTML file, with a contents list and a search across all of them.

## Everything as Markdown

**Export Markdown files (.zip)** in the ⋯ menu packs every page as `.md` files, in their folders.

## The whole site as static pages

**Download as HTML**, at the bottom of the site's sidebar (or **Export the site as HTML (.zip)** in the editor's ⋯ menu), packs the whole site as static pages in a `.zip`:

- the same layout, navigation, table of contents, tags, backlinks and previous and next as the live site;
- the pictures and files the pages use;
- links between pages that work offline;
- a search over every page.

It is what you read: `main` for viewers, and your own copy, with drafts marked, for editors. The pages work from any web server or opened straight from disk. [This site](../README.md) is one; see [Publish this site](../reference/publish-this-site.md) for how it is built.

> [!NOTE]
> Viewers can download the site too: it holds nothing they can't already read.

## Search in every HTML export

Every HTML export has a search box: the site export searches every page, a one-page or several-page export searches itself. Press **/** or **Ctrl/⌘+K** and type.

- Results are grouped by page.
- Each shows the trail of headings the hit is in, such as *Install › On macOS*, and the hit in its sentence, with your words marked.
- **↑ ↓** move through the results, **Enter** opens one, **Esc** closes them.
- Opening a result goes to its section and marks your words there, also on another page.

## What exported pages may do

Exported pages carry a content security policy that lets them run only their own search script and load only their own stylesheet and pictures. They make no requests to anywhere else, so opening one tells nobody that it was read. See [In the browser](../security/in-the-browser.md#exports).
