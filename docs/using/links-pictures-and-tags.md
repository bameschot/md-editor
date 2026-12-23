---
order: 3
tags: [editor]
---
# Links, pictures and tags

## Links between pages

Links between pages are ordinary relative Markdown links to the `.md` file, so they work the same in the editor, the site, the static export, and on GitHub or GitLab:

```markdown
See [Setup](../guide/setup.md) and its [install steps](../guide/setup.md#install).
```

You rarely type them yourself:

- Type **`[[`** and start typing a title. Pick a page, and the editor writes the relative link for you. Type `#` after the title to link to one of its headings.
- A page that doesn't exist yet stays a `[[Title]]` link, shown dashed. Clicking it creates the page.
- Existing `[[wiki links]]` in a repository still work: `[[Title]]`, `[[Title|other text]]`, `[[Title#Heading]]`.

In the editor, a link to another page opens it in a new tab; Ctrl/⌘-click or a middle click opens it in the background.

When a page or folder is renamed or moved, every link that points at it is rewritten in the same commit.

## Section links

Heading anchors follow GitHub's rules: `## Install on macOS` is `#install-on-macos`. So a link like `setup.md#install-on-macos` works on the site and on the host alike.

## Embeds

`![[Title]]` on a line of its own shows that whole page inside this one; `![[Title#Heading]]` shows only that section. Embeds are read-only, with a link to their page on top.

> [!NOTE]
> Embeds are a docs editor extra: GitHub and other tools show them as plain text. Use them where that is acceptable.

## Pictures

- **Paste or drop** a picture into the editor, or use the toolbar's picture button. It is saved in an `assets/` folder beside the page, and linked with a relative path: `![Screenshot](assets/screenshot.png)`. Names that are taken get `-2`, `-3`.
- Pictures can be PNG, JPEG, GIF, WebP or AVIF, and are checked by their content, not their name. SVG and HTML can't be uploaded, because a browser would run the scripts they can contain.
- **Click a picture** in the preview to see it full screen, zoom and pan, and step through the page's pictures with ← and →.
- **Fold a picture** away in the preview with the arrow in its corner. It is folded only for you; the Markdown doesn't change.
- **Pictures from other websites** are blocked until you allow them for that page (**Load remote images**), because loading one tells that website who opened the page, and when. In the site they show as links.

## Tags

A `#word` anywhere in the text is a tag, and so is each entry of `tags:` in the front matter:

```markdown
---
tags: [onboarding, setup]
---
# Setting up

Ask in #support if you get stuck.
```

Tags need at least one letter (`#2024` isn't one) and aren't read inside code, headings or link addresses. `#area/topic` makes a nested tag.

- In the site, a page's tags are listed at its foot, and each opens the list of pages with that tag. `/tags/` lists every tag.
- In the editor, the sidebar can filter by tag.

## Footnotes and more

Footnotes (`[^1]`), callouts, definition lists, a table of contents (`[TOC]`) and the rest are in [Markdown and portability](../repository/markdown.md), and in full in the editor's built-in **Markdown reference**.
