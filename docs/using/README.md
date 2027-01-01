---
order: 2
---
# Using the editor

The docs editor has two faces on one page:

- **The site**, where you read. It is what everyone sees first, and all that viewers see.
- **The editor**, where you write. **Edit** (or `e`) on a page opens it there, at the same address; **Back to reading** saves and brings you back to the page.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Site
    Site --> Editor: Edit or e
    Editor --> Site: Done
    Editor --> Presenting: Present
    Presenting --> Editor: Esc
    Editor --> Focus: Ctrl+Shift+F
    Focus --> Editor: Esc
```

| Page | What it covers |
|---|---|
| [Reading the site](reading-the-site.md) | navigation, search, tags, backlinks, history, what's new, following pages, documentation health, drafts, dark mode |
| [Writing and editing](writing.md) | views, tabs, suggestions, pasting, folding, find and replace, templates |
| [The Visual view](visual-view.md) | typing in the finished page, without seeing Markdown |
| [Comments](comments.md) | asking and answering beside the text, and where that is kept |
| [Links, pictures and tags](links-pictures-and-tags.md) | linking pages and sections, embeds, pictures, tags |
| [Diagrams](diagrams.md) | Mermaid diagrams, drawn offline, with help while you type |
| [Presenting and focus mode](presenting-and-focus.md) | a page as slides; writing without distractions |
| [Exporting, printing and sharing](export-and-print.md) | HTML, PDF, Markdown, rich text, and the whole site as static pages |
| [Keyboard shortcuts](keyboard-shortcuts.md) | every shortcut in one table |

The editor also has two built-in guides, in the ⋯ menu: the **Markdown guide** and the **Mermaid guide**. They cover all the syntax the editor understands, and every example in them can be inserted into the page you're editing.
