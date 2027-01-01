---
order: 6
tags: [editor]
---
# Diagrams

Diagrams are written as text, in a code block whose language is `mermaid`. The docs editor draws them itself, offline, following Mermaid's syntax, so the same block also renders on GitHub and GitLab.

````markdown
```mermaid
flowchart LR
    Write --> Save --> Publish
```
````

```mermaid
flowchart LR
    Write --> Save --> Publish
```

## What it draws

Flowcharts, sequence diagrams, state diagrams, class diagrams, entity-relationship diagrams and pie charts. The editor's **Mermaid guide** (⋯ menu, or the toolbar's diagram button) shows how to write each of them: every option with an example you can insert, and the few things that aren't supported.

A diagram can have up to 1,500 boxes, 1,500 lines between them and 100 KB of text. Past that, and when its lines would take too many turns, you see its text with a note to split it: nobody could read it, and drawing it would stop your browser for a while.

```mermaid
sequenceDiagram
    participant You
    participant Editor
    participant Git as Your draft branch
    You->>Editor: type
    Editor->>Git: commit, within ten minutes
    Note over Editor,Git: Update guide/setup.md
```

## Help while you type

- **A floating preview** follows the caret while it is inside a diagram, so you see the drawing change as you type.
- **Colours** set keywords, names, labels and arrows apart.
- **Errors**: shortly after you stop typing, the line a diagram fails on gets a wavy red underline.
- **Suggestions** offer the keywords that fit the spot, the names already in the diagram, node shapes, arrow types and ready-made styles, which suit both the light and the dark theme. Blocks such as `subgraph`, `loop` and `alt` get their closing `end` too. They also open in the [Visual view](visual-view.md), in the box with a diagram's source.
- **Format document** (Shift+Alt+F) indents and spaces diagrams consistently, but only when the diagram draws exactly the same afterwards.

## Looking at a diagram

- **Ctrl + wheel** (⌘ + wheel) or a pinch zooms a diagram in the preview; drag to move it, double-click to reset it.
- Hover a diagram for **SVG** (copy), **PNG** (download) and **⤢**, which opens it full screen.
- The ⋯ menu switches the page's diagrams between curved and straight lines.
- Printing and every export show whole diagrams. The static site export draws them into its pages as SVG, so they need no script to show.
