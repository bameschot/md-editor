---
order: 3
tags: [editor]
---
# The Visual view

**Visual**, the first of the view buttons at the top right, shows the finished page and lets you type in it, as in Word or Google Docs. You don't see any Markdown. The page is still saved as Markdown, and only what you change is rewritten: the rest of the file stays exactly as it was, so a small edit is a small change in git.

You can switch views at any moment. The editor remembers the last one, and a phone has its own choice. Making the window narrow, or turning the phone, leaves you in the Visual view.

## Formatting

The toolbar, the [keyboard shortcuts](keyboard-shortcuts.md) and `/` work as in the Markdown view. `/` opens everything you can insert: headings, lists, tables, code, callouts, diagrams, pictures, footnotes. `[[` suggests pages to link to.

If you know some Markdown, type it, and it becomes what it means:

| Type | It becomes |
|---|---|
| `#` to `######` and a space, at the start of a line | a heading |
| `-` or `1.` and a space | a list |
| `[]` and a space | a task |
| `>` and a space | a quote |
| `> [!TIP]` and a space, or `NOTE`, `IMPORTANT`, `WARNING`, `CAUTION` | a callout; inside a callout, one within it |
| ```` ``` ```` and Enter, with a language if you like | a code block |
| ```` ```mermaid ```` | a diagram, of the type you pick from the list |
| `---` and Enter | a divider |
| `[toc]` and Enter | a table of contents |
| `![[Page]]` and Enter | that page, shown in this one |
| `[^1]`, if the page has that footnote | a mark that points to it |
| `**bold**`, `*italic*`, `***both***`, `~~struck~~`, `==marked==`, `` `code` `` | that formatting |

**Select text** and a small bar appears over it: bold, italic, highlight, code, link, and **Turn into** for a heading, list or quote, or plain text again.

Not what you meant? **Backspace** or **Ctrl+Z** right after it gives back what you typed.

**Links:** Ctrl+K makes one. Type an address, or part of the name of a page or of a heading on this page, and pick it from the list; `Page#` lists the headings of that page. Pasting an address over text makes a link too. An address you type or paste in the text becomes a link by itself. If a page's name looks like an address, such as Node.js, choose it with the arrow keys; Enter alone takes what you typed. With the caret in a link, a small bar opens, changes or removes it. Ctrl-click follows it.

**Pictures:** click one for its bar. You can write its description, replace it, link it or remove it. From the keyboard, press **Ctrl+Enter** with the caret beside it. In a task, where that ticks the task, press **Shift+F10** for a menu with the same.

**Comments:** the speech bubble in the bar over selected words puts a [comment](comments.md) on them.

## The right mouse button

It opens a menu with what fits the spot: a link, a picture, a table, code, a heading. For the browser's own menu, with its spelling suggestions, hold **Shift** and click, or use a touch screen's long press as always.

## Folding sections

Point at a heading and click the arrow beside it to hide what is under it. On a touch screen, tap the heading for the arrow. Click the arrow or the **⋯** to show it again. **Ctrl+Shift+[** and **Ctrl+Shift+]** (⌘⌥[ and ⌘⌥] on a Mac) do the same for the section the caret is in, and **Fold all sections** is in the command palette. Folding only changes what you see. Searching, or typing there, shows a section again, and what you copy includes what is folded. Sections stay folded when you switch to the Markdown view and back, or open another page in between, until you close or reload the editor. Lists and code that you folded in the Markdown view are open here, and folded again when you go back.

## Lists, quotes and code

- **Enter** starts the next item, and on an empty item leaves the list. **Tab** and **Shift+Tab** move an item in and out.
- **Enter** on an empty line at the end of a quote or callout leaves it. A callout's title holds text and links; a picture you paste or drop there goes below it. Click a callout's icon to pick another kind, or to turn it back into plain text.
- Code is typed straight into its block. The language is in the block's corner. **Ctrl+Enter** goes on below it.

## Tables

- Click a cell and type. **Tab** goes to the next cell and **Enter** to the next row. Both add a row at the end of the table.
- Point at the table for its handles. The **+** along the bottom and the right side adds a row or column. Drag the handle at the left of a row, or above a column, to move it, or click it for more.
- The bar above the table adds, moves and deletes rows and columns, aligns columns, and sorts the rows by the column you are in. Numbers sort by size; the header stays on top.
- Drag over cells to select several, to copy, clear or format them. Cells copied from a spreadsheet paste as cells.

A cell holds one line of text. Markdown tables have no line breaks or merged cells.

## Diagrams, embedded pages and footnotes

These are shown finished. Click one, and its source opens in a box under it. The page follows as you type, and the box says so if there is a mistake. **Done** or **Esc** closes it.

- A **diagram** opens as its Mermaid text, with the same [suggestions](diagrams.md#help-while-you-type) as in the Markdown view: they open as you type, or with **Ctrl+Space** (Mac: ⌥Space). **Tab** or **Enter** accepts one, and **Esc** closes the list first, then the box. Brackets and quotes close themselves, unless you turned that off in the ⋯ menu. See [Diagrams](diagrams.md).
- For an **embedded page** you choose which page or section to show.
- For a **footnote**, click its number.
- A **definition list** opens as its Markdown.

## Page details

**Page details** above the page has fields for its front matter: title, tags, description, owner and dates. `/details` opens it too. Anything it has no field for stays as it is.

## With the keyboard only

- The arrow keys select a diagram, divider or embedded page on their way past it. **Ctrl+Enter** then opens its source, **Enter** starts a line below it, and **Delete** removes it.
- **Ctrl+Enter** in a task ticks it. After a footnote's number, it opens the footnote.
- **Esc**, then **Tab** leaves the text. If the caret is in a table or link, that takes you to the bar with its buttons first; **Esc** goes back to the text.

A screen reader is told what is selected and how to open it. When a list of suggestions opens, here or in the Markdown view, it is told how many there are and which one is chosen.

## Good to know

- Formatting that Markdown has no way to write, such as underlining or colours, isn't offered. When you paste it, the text comes in without it.
- Blank lines left empty aren't kept. To set parts of a page apart, use a heading or a divider.
- In rare cases a change can't be written as Markdown. The editor then takes it back and says so.
- **Find and replace** searches the text you see, so `bold words` is found even where only *bold* is bold. Page details aren't searched. Some matches in embedded pages and diagrams can't be replaced from here; a message says how many were left.
- **Format document** and the coloured source are only in the Markdown and Split views.
- Undo goes back through what you did in this view. What you changed in another view in between is undone in one step, here and there.
- Typing stays quick on long pages. You only start to notice the length above about 1 MB of text.
