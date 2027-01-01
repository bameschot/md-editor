---
order: 2
tags: [editor]
---
# Writing and editing

The editor is a Markdown editor built for documentation. You write plain Markdown; the editor colours it as you type, suggests what fits, and shows the result beside it. Or you type in the finished page, in the [Visual view](visual-view.md), and never see the Markdown.

## The layout

- **The sidebar** on the left lists the repository's pages and folders. Pin the ones you use most (right-click, **Pin to top**) and drag them into order; sort the rest by last edited, date created or title; filter by tag. The **Outline** tab lists the headings of the open page. Drag the sidebar's edge to resize it.
- **Tabs** above the editor hold the open pages. A click in the sidebar opens a *preview* tab (in italics) that the next click replaces; edit it, or double-click it, to keep it. Tabs, the open page and folded folders come back after a reload.
- **Visual, Markdown, Split and Preview** at the top right change the view. [Visual](visual-view.md) is the finished page, to type in. Markdown is the source, Split shows source and result side by side (scrolling together), and Preview is the rendered page to look at. **Changes** next to them shows [what you changed](../git/publishing.md#looking-at-your-changes) in the page, beside the text, as you type, and **Comments** what people [say about it](comments.md). Ticking a task box in the preview ticks it in the text.
- **The status line** under the editor counts words and characters and estimates the reading time. A **word goal** (⋯ menu, **Set word goal…**) shows your progress towards a length.

## Suggestions while you type

You don't need to remember Markdown: the editor offers it where it fits.

- **`/`** at the start of a line, or after a space, opens the commands: headings, lists, quote, divider, table, code block, a diagram of each type, link, picture, front matter, table of contents, callouts, a definition list, today's date and more. Type to narrow it (`/tab`, `/h2`, `/note`).
- At the start of a line, `#` offers the heading levels, `-` bullets and tasks, `>` quotes and callouts, `|` the rows of a table, and `` ` `` a code block or diagram.
- After an opening code fence, the languages. Picking one closes the fence.
- **`[[`** suggests page titles, and writes a normal relative link to the page you pick. See [Links, pictures and tags](links-pictures-and-tags.md).
- **Ctrl+Space** (**⌥Space** on a Mac) shows what fits at the caret. **Tab** or **Enter** accepts, **Shift+Enter** starts a new line instead, **Esc** closes the list.

Brackets and quotes close themselves (turn this off in the ⋯ menu), and typing `*`, `_`, `` ` ``, `~`, `=`, `"`, `[`, `(` or `{` around a selection wraps it.

## Formatting and tidying

- The **toolbar** and the [keyboard shortcuts](keyboard-shortcuts.md) cover bold, italic, strikethrough, highlight, inline code, links, headings, lists, tasks, quotes and code blocks. The **H** button opens a list to pick from: plain text or a heading of level 1 to 6. The **Note** button does the same for callouts (note, tip, important, warning, caution), and the **Diagram** button for diagrams.
- **Tab** and **Shift+Tab** indent and outdent list items, and move between table cells.
- **Format table** (Ctrl+Alt+T) lines a table's columns up. **Format document** (Shift+Alt+F) tidies the whole page, diagrams included.
- **Alt+↑ / Alt+↓** move a line, **Shift+Alt+↓** duplicates it.

## Pasting

Text copied from a web page, Google Docs or Word comes in as Markdown: headings, paragraphs, emphasis, links, lists, quotes, code and tables. Markdown and code paste as they are. What you copy from the Preview or the Visual view comes back as the Markdown it was, with its links to pages, callouts, diagrams and footnotes. **Ctrl+Shift+V** (⌥⇧⌘V on a Mac) always pastes plain text.

**Pictures in pasted text** are saved beside the page when the browser hands them over:

- **Word:** they come along in browsers that pass on Word's own format (RTF). When one doesn't, or the picture is a drawing that web pages can't show, the editor says how many are missing.
- **Web pages and Google Docs:** you get a link to the picture on that website. It is [not loaded until you allow it](links-pictures-and-tags.md#pictures), and is gone when the website removes it. The editor says so.

To keep a picture that didn't come along, copy just that picture and paste it.

Pasted or dropped pictures are saved into an `assets/` folder beside the page, and linked from it. See [Links, pictures and tags](links-pictures-and-tags.md#pictures).

## Folding

Hover a heading (also one underlined with `===` or `---`), an opening code fence or a list item with nested items, and click the arrow in the margin to fold its section behind a single *⋯ N lines* line. Folding only hides text in the editor: the preview, search, saving and links always use all of it. Folded sections stay folded in the [Visual view](visual-view.md) too.

## Find and replace

**Ctrl+F** finds in the page, **Ctrl+H** (⌘⌥F on a Mac) replaces. Both can match case, whole words or a regular expression. To search all pages, use the sidebar's search, or `/` in the site.

## Go to anything

**Ctrl+P** (⌘P) jumps to a page or folder by name. Start with `>` for commands, or with `#` for a heading in the open page. **Ctrl+Shift+P** opens the commands directly.

## New pages, folders and templates

- **+** in the sidebar makes a new page. Its first line, or a `title:` in its front matter, is its title, and the file name is made from it (`Setup guide` becomes `setup-guide.md`).
- **New folder** makes a folder with a `README.md` titled after it, because git doesn't keep empty folders.
- **New from template…** starts a page from one in the repository's templates folder (`templates/` unless configured otherwise). **Save as template** puts the open page there.
- **Today's note** (Ctrl+Alt+D) opens the page for today in `daily/`, from the template called *Daily* when there is one.

## Renaming, moving and deleting

- **F2** renames a page. **Move to…** moves a page or a folder.
- Links that point at a moved or renamed page or folder are rewritten in the same commit, and so are a moved page's own links to other pages and pictures, so nothing breaks.
- **Move to trash** deletes a page, as a commit. The trash (in the sidebar) keeps deleted pages so you can restore them; it lives in git's own folder, never in the repository's files.

## The link graph

**Link graph** (Ctrl+Alt+G) draws the pages as dots and their links as lines, so you can see what is connected and what stands alone. Its **List** view gives the same as text.

## Saving

Everything is saved as you type, and committed to your draft branch ten minutes after the first change, or when you publish. **Ctrl+S** saves right away. Only you see it until you [publish](../git/publishing.md). See also [Saving and draft branches](../git/saving-and-drafts.md).
