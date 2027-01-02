# The editor (ported from md-editor)

These files are md-editor (`md-editor/md-editor.html`, which stays an untouched reference) split into
ES modules that the server serves as they are, with no build step:

| File | From md-editor |
| --- | --- |
| `editor.css` | the `<style>` block |
| `../editor.html` | the `<body>` markup and the Markdown and Mermaid guides (`<script type="text/markdown">`) |
| `util.js` | `esc()` |
| `md.js` | the `MD` Markdown parser |
| `mm.js` | the `MM` Mermaid renderer |
| `editor.js` | the rest of the app script |
| `queuedb.js` | where the offline queue is kept (its IndexedDB), apart so that the site can look without the editor |
| `backend.js` | new: the connection to the server |
| `git.js`, `git.css` | new: the Publish button and what its window does, the upstream banner, the event stream, discarding changes |
| `api.js` | new: the session and API calls, shared with the site (`backend.js` adds the working copy). An answer for another account (`X-Account`) reloads the page; a stale CSRF token of the same account is renewed once |
| `bridge.js` | new: how the site (`../site/site.js`) and the editor hand over (Edit, Publish, Back to reading) on the same page |
| `diff.js` | new: Myers diff, diff3, and Markdown blocks (replaces md-editor's LCS line diff) |
| `merge.js`, `merge.css` | new: resolving an update's conflicts |
| `compare.js` | new: two versions of a text as one, by line and by word, with the number and place of each change |
| `changes.js` | new: the Changes pane, beside the text in the preview's place: the open page against the version the draft began with (`/api/git/published`) |
| `allchanges.js` | new: every changed page in a large view, and what changed in one page for the Publish window (styles in `git.css`) |
| `commentpane.js` | new: the Comments pane, in the same place: writing, answering and resolving comments on the page |
| `comments.js` | new: how comments are kept in the page's own file, read and written (the server's half is `app/server/comments.py`) |
| `anchors.js` | new: where in the page a comment belongs: its words found again, and followed while the text changes |
| `publish.js` | new: the Publish window: changed pages and what changed in them, the summary, reviews, what was published, and Details (styles in `git.css`) |
| `guest.js` | new: writing in somebody else's draft that is in review: the button's window there, and what is said when the review is over |
| `askreview.js` | new: whom to ask for a review, and the note, in the Publish window |
| `answer.js` | new: what somebody says about a draft in review (Looks good, Please change something), and who said what |
| `relogin.js` | new: logging in without leaving the page: when the session is over, before publishing, or when asked for |
| `account.js`, `account.css` | new: the account menu, for the site too, and the word before a session ends |
| `people.js` | new: initials and colours for people |
| `presence.js` | new: who else has a page open (avatars on tabs, rows and the header) |
| `together.js` | new: two versions of a page put together, its comments one by one (the server's half is `merge` in `app/server/comments.py`) |
| `offline.js` | new: the offline queue and its badge; conflicts go to `merge.js`. Only a lost connection (or 502–504) counts as offline; a full quota or another refusal is said once and the change kept |
| `render.js` | new: Markdown, diagrams and repository pictures outside the editor's preview |
| `htmlexport.js` | md-editor's HTML export stylesheet and overview, shared with the site export, plus the search every HTML export carries (one source: the page's script is written out from its functions) |
| `zip.js` | md-editor's ZIP writer, shared with the site export |
| `mdwrite.js` | new: Markdown from rendered blocks, the way back from `md.js`. For the Visual view |
| `visual.js` | new: the Visual view, the rendered page typed in (WYSIWYG). |
| `vstruct.js` | new: the lines one types in in the Visual view, and the lists, quotes, callouts, code blocks and tables around them: finding, making, moving, joining |
| `vtable.js` | new: the Visual view's tables: cells, and adding, moving, sorting, removing and aligning rows and columns |
| `vtools.js` | new: the Visual view's tools beside the page: the bars over selected text and pictures, a table's handles, the fold button, the menu of the right mouse button |
| `vpanels.js` | new: the Visual view's boxes: the source of a diagram, embedded page, definition list or footnote under it, and the page's details above the page |
| `frontmatter.js` | new: the fields of a page's front matter, read and changed one at a time |
| `vfind.js` | new: find and replace in the Visual view: the text as it is read, not its Markdown |
| `vcopy.js` | new: what is copied from the Visual view or the preview, as the Markdown it stands for, so that pasting it here keeps links to pages, callouts, diagrams and footnotes |
| `vtype.js` | new: which Markdown typed in the Visual view becomes a heading, a list, bold … |

`app/tools/port_editor.py` made the first version and lists every change made to md-editor's code.
Run from the repo root, it would overwrite these files, so it is a record now: changes are made here.

## What differs from md-editor

- **Storage.** md-editor kept documents in `localStorage` or in a folder opened with the File System
  Access API. Here the editor always works in a "folder": the user's own working copy on the
  server. `backend.js` gives `root`, a directory handle with the part of that API the folder code
  uses (`entries`, `getDirectoryHandle`, `getFileHandle`, `getFile`, `createWritable`, `move`,
  `removeEntry`), backed by `/api/fs/*`. md-editor's disk code (`fsSync`, `fsScan`, …) runs on it
  unchanged. A scan asks for the whole tree once (`/api/fs/tree`), and
  file contents are fetched only when read (`RemoteFile`). The first listing asks for the pages'
  texts too (`?texts=1`), so opening the editor is one request instead of one per page.
- **The listing is reused** by scans and saves while the event stream is heard, since it announces every
  change made elsewhere (checked every 10 minutes all the same). Without the stream, and in local mode,
  where any program may change the files, the editor looks every 30 seconds. So whatever changes a
  working copy on the server must publish `changed` or `files`.
- **Loaded when needed.** An editor's page starts as the site alone: `site.js` imports `editor.js` on
  the first Edit (or an address with `?edit`, or when changes made offline still wait to be sent).
  Whatever the site needs of an editor must therefore not live in the editor's modules.
- **Settings and workspace metadata** (`md-editor:settings`, `md-editor:ws:repo`, collapsed pictures,
  allowed remote pictures) go to `store`, which is kept per user on the server (`/api/state`).
  `localStorage` is shared by everyone who uses the browser, so the editor never uses it.
- **IndexedDB** (pictures pasted earlier) is named per account (`docs-editor:<account>`), and so is
  the offline queue (`docs-editor-queue:<account>`).
- **Templates** are the pages in the repo's templates folder (`[site] templates`, `templates` by
  default), apart from its README; daily notes go to `daily/`.
- **Tabs, the active page and collapsed folders** come back after a reload (md-editor's own
  behaviour when it reopens the same folder; the first port restored an old snapshot instead).
- **Version history** comes from git: the dialog lists the commits that changed the page
  (`/api/site/history`, renames followed) and fetches a version's text when it is shown.
  Restore works as before.
- **Links.** `[[` completion writes standard relative links (`[Setup](../guide/setup.md#install)`);
  a page that doesn't exist yet stays a `[[link]]`. Relative links to other pages open them in the
  editor. Pasted pictures go to `assets/` beside the page, and name clashes get `-2`, `-3`.
- **Read mode.** The editor's page also holds the site (`#site`); the body's `mode-site` or
  `mode-edit` class shows one of the two. The site switches with Edit or `e`; **Back to reading** in the top
  bar saves and goes back to the page.
- **File names** are made from the title in kebab-case (`Setup guide` → `setup-guide.md`).
- **The trash** (`.trash/` to the editor) lives in the repository's git directory, never in the
  tracked files.
- **Version control.** `editor.js` starts `git.js` at boot with these hooks: `flush` (write what is typed before a commit or merge), `rescan` (read the files again after a merge, or after another page of the same user changed them), `activePath` (to say when the open page changed upstream), `marks` (the list shows which pages are changed), `based` (the open page is compared with another version now), `changes` (open the Changes pane) and `toast`. `flush` also writes a new page that is still being typed, which otherwise waits three seconds: publishing takes it along. An update with conflicts opens `merge.js`; the Publish button opens `publish.js`.
- **No workspace switching, service worker or install prompt** with the server: the workspace button's menu logs out.
  The standalone app ([`../../standalone/`](../../standalone/README.md)) has them back: `backend.js`'s `standalone`
  flag turns on md-editor's switching between browser storage (`HOME_WS`, a folder in IndexedDB) and folders on
  disk, its version history from browser snapshots, the install items and a welcome page.
- **Content Security Policy.** Scripts and stylesheets load only from the server; inline style
  *attributes* are allowed (`style-src-attr 'unsafe-inline'`), because the diagram renderer and a few
  rows draw with them. No inline `<style>` or script.
- **Block positions.** `MD.parse(text, {edit: true})` also returns `blocks` (each top-level block's source
  lines and HTML) and notes in that HTML what it would lose (`data-mark`, `data-info`, …). `mdwrite.js`
  writes a changed block back: only the change goes into the source, the rest stays as it was written. Every
  text is parsed again and must show what was asked for; if none does, the answer is `null` and the source
  must stay as it is. Refused are marks that touch each other in long chains (`**a***b***c**`), and
  blocks holding something they don't show (a link definition, cells past a table's last column).
- **The Visual view** (`visual.js`, wired up in `editor.js` under "The Visual view"). A fourth view. The Markdown text stays the document and the textarea always holds it, so saving, history,
  the outline and the commands don't know the difference; every change of the page is written into the text
  at once, only where it changed. One types in lines (`vstruct.js`): paragraphs and headings, also in lists,
  quotes and callouts, a callout's title, code, and a table's cells. What isn't typed in is shown as in the
  preview, and a click opens its source. The browser types and composes inside a line by itself; what crosses lines is
  done in `beforeinput`. Typed Markdown becomes what it means, as a step of its own: Undo or Backspace right
  after it gives back what was typed. A block that can't be written so that it reads back the same is shown,
  not edited. The arrow keys select what isn't typed in on their way past it (`past()`), so that all of it can be
  reached without a mouse. It has its own undo; when the Markdown is shown again, all of it is one step of the textarea's
  undo.
- **Typing on a long page.** A key within a block parses only that block (`within()` in `mdwrite.js`), if it can mean nothing
  elsewhere: no heading, footnote, definition or fence, as many lines as before, blank lines around. The result is
  the same as parsing it all, which `test_visual.py` checks. The textarea gets the text a moment later (`edLater()`);
  its `value` is right at once, and it is put in before a place in it is used.
- **Folding in the Visual view** only hides: the headings in `folds` and the blocks under them get a class. Wherever the
  caret, a match or a jump ends up in what is hidden, it is shown again (`uncover()`), and deleting towards it shows it
  first, so nothing changes unseen. The views tell each other which sections are folded, as lines of the source
  (`foldLines()`, `setFolds()`; `edFoldLines()`, `edFolded()` for the textarea, where a fold is a character).
- **A block selected whole** (a diagram, say) is remembered (`whole` in `visual.js`): with no text beside it, Chromium moves
  the selection to the page's first text at any key or command, and `again()` puts it back before anything acts on it.
- **Tables in the Visual view.** A change goes into the source cell by cell (`carryTable()` in `mdwrite.js`): the
  other cells, the spaces around them and rows without outer bars stay as they were written. In a table written
  in even columns a changed cell keeps its width while the text fits; other rows are never touched to make
  room (Format table does that). `MD.parse()` with `edit` notes each table's line (`data-ln`) for it.
- **Source in the Visual view.** A diagram, embedded page, definition list or footnote opens its source in a box
  under it (`vpanels.js`), as does any block the view can't write back exactly. The box stands beside the page, not
  in it; the block keeps room for it with a margin. `partAt()` in `visual.js` finds the lines of the document the
  block stands for and `setPart()` puts others there with every key, but only if the text around them stays what
  it is; until then the box says so and the page keeps the last text that fitted.
- **Find in the Visual view.** The bar is the same one, but it searches the page's text line by line (`vfind.js`):
  `bold words` is found in `**bold** words`, and what is put there takes the formatting of the first character it
  replaces. Diagrams, embedded pages, definition lists and footnotes are searched as shown; there a match is replaced
  in the source, and only if the source holds the text as often as the page shows it. Matches are painted with the
  CSS Custom Highlight API. The front matter isn't searched here. Many blocks are written at once (`replaceEach()`).
- **Changed elsewhere while open in the Visual view.** `update()` keeps the caret at its text, the page where it is on
  the screen, and an open box if its part is still as it was. While a word is being composed the page can't be drawn
  again: what is typed is merged into the new text line by line (`change()` in `editor.js`). Where both changed the
  same lines the typed ones stay, and the others go to the version history.
- **Another branch is opened.** All windows share one working copy, so another window or the site can open another branch
  under a page that is being typed in. `fsScan()` takes it over in one go: what isn't saved is kept for the branch it was
  typed in (`keep()`, `offline.js`), and only then does `enterWork()` change what this window writes to. Each page has the
  branch its text was read in (`_work`); until it is read again, `elsewhere()` keeps it from being written here. Kept
  text has the branch and the window it is from. It goes when that branch is open again, into your own draft when that
  branch is over (`bringHome()`), and another window sends it when its own was closed (Web Locks say which are there).
- **Page details.** `frontmatter.js` rewrites only the lines of the field that changed, so comments, unknown keys
  and quotes stay. It quotes values so that the editor and the server, which reads YAML more simply
  (`mdindex.py`), both take them for the same text. Values with more structure are shown as kept, not edited.
- **Code in lists.** A code block may open on a list item's first line (`` - ``` ``). `MD.parse()` and
  `MD.fences()` skip it as a whole; md-editor took its closing fence for an opening one, so link definitions
  further down weren't found.
- **Backticks.** ``\` `` is a backtick, not the start of code, also in tables, where cells are found by
  `MD.cellBars()` for the parser, Format table and Tab alike.
- **HTML export** reads the stylesheet's source from `editor.css`, as md-editor read its `<style>`. Exports now
  carry a search box: md-editor's exports allowed no script at all; these allow exactly the search script, by
  its hash, and still no requests. A several-document export searches by document.

Pictures are served from the working copy only as bytes for the editor to fetch
(`Content-Disposition: attachment`, a sandbox policy), shown through `blob:` URLs. SVG and HTML
can't be saved (S1).
