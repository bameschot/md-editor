---
order: 2
---
# Markdown and portability

The docs editor reads standard CommonMark and GitHub-flavoured Markdown, plus a few extras. This page says what renders where, so you can choose what to use. The editor's built-in **Markdown guide** (⋯ menu) shows how to write all of it, with examples to insert.

## Works everywhere

These render on GitHub, GitLab and most other tools, as well as in the docs editor:

- headings, paragraphs, **bold**, *italic*, ~~strikethrough~~, `inline code`;
- lists, numbered lists and task lists (`- [ ]`);
- links, relative links between pages, and pictures;
- tables, with column alignment;
- fenced code blocks, with syntax highlighting;
- blockquotes and dividers;
- footnotes (`[^1]`);
- callouts: a quote that starts with `[!NOTE]`, `[!TIP]`, `[!IMPORTANT]`, `[!WARNING]` or `[!CAUTION]`;
- `mermaid` diagrams (GitHub and GitLab draw them too);
- YAML front matter.

> [!TIP]
> A callout looks like this. Write `> [!TIP]` on its first line.

## Docs editor extras

These work in the docs editor, its site and its exports. Elsewhere they show as plain text, so use them where that is acceptable:

| Extra | Written as | Elsewhere |
|---|---|---|
| Foldable callouts | `> [!NOTE]-` (starts closed) or `> [!NOTE]+` | a normal callout, or a quote |
| Wiki links | `[[Title]]`, `[[Title#Heading]]` | text in brackets |
| Embeds | `![[Title]]` on a line of its own | text |
| Highlight | `==text==` | `==text==` |
| Definition lists | a term, then `: definition` | a paragraph |
| Table of contents | `[TOC]` on a line of its own | `[TOC]` |
| Tags | `#word` in the text | text |
| [Comments on the page](../using/comments.md) | `<!-- comments` … `-->` at the end | hidden, as any HTML comment |

The editor writes standard relative links, never wiki links, when you pick a page from the `[[` suggestions, so new pages stay portable.

## Not supported

- **HTML in Markdown** is shown as text, never run: no `<details>`, `<br>` or comments (but for the one with the [comments on the page](../using/comments.md#where-they-are-kept), which isn't shown). Use a foldable callout instead of `<details>`.
- Maths (`$…$`), sub- and superscript, emoji shortcodes (`:smile:`) and custom heading ids (`{#id}`).
- Links with `javascript:` and similar addresses are dropped; only web, mail and relative addresses work.

That HTML is never run is a security choice: a page can't carry a script into the site or into anyone's editor. See [In the browser](../security/in-the-browser.md).
