---
order: 4
tags: [editor, standalone]
---
# Use it in your browser, without a server

The editor also runs on its own, with no server and no git: **[open Docs Editor in your browser](https://bameschot.github.io/md-editor/app/)**. It keeps your pages in the browser or in a folder on your disk, and you can install it as an app that works offline.

It is the same editor as on the server: completion as you type, tables, [diagrams](../using/diagrams.md), [slides and focus mode](../using/presenting-and-focus.md), templates, daily notes, tags, the link graph and the [exports](../using/export-and-print.md) of one or several pages. What it leaves out is everything that needs the server.

| | In your browser | [On your machine](run-on-your-machine.md) or [a server](run-a-server.md) |
|---|---|---|
| Pages are kept in | the browser, or a folder on your disk | a git checkout |
| Versions | snapshots kept in this browser | git commits |
| Sharing your work | export the files and commit them yourself | a draft branch, published through a pull request |
| Read-mode site, site search, whole-site export | no | yes |
| Login | none: it's yours alone | a link; or your git host, a token or an access key |
| Needs | a browser | Python 3.14 and git |

## Where your pages are kept

Pages are always files: `.md` files in folders, with pictures in an `assets/` folder beside the page that uses them, exactly as in a [documentation repository](../repository/README.md). The button at the top left of the sidebar switches between the places you keep them.

### Browser storage

Where you start. The files are kept in this browser's storage for this site (IndexedDB), on this device only.

- They stay when you close the tab or restart the browser.
- **Clearing the site's data removes them**, and a private window forgets them when it closes.
- The app asks the browser to keep its storage when space runs low. Browsers usually agree for installed apps and sites you use often, but they don't say.

Keep a copy of anything that matters: **Export** at the bottom of the sidebar → **Markdown files (.zip)** downloads every page and picture in its folder.

### A folder on your disk

In Chrome, Edge and other Chromium browsers on a computer, the sidebar's top-left button → **Open folder…** opens a folder of Markdown files. The browser asks once whether the editor may read and save files in it. On a later visit it asks again: press **Allow** on the page the editor shows.

- Pages are saved into the folder as you type, as ordinary `.md` files. Pasted pictures go to `assets/`, and the trash is a `.trash/` folder in it.
- Changes other programs make to the files show up in the editor.
- Hidden folders (such as `.git`) and `node_modules` are skipped.
- Folders you have opened stay in the menu. **Remove “…” from this list** forgets one; its files are untouched.

Firefox and Safari can't open folders from a web page, so there the editor has browser storage only.

> [!TIP]
> The folder can be a git checkout. The editor doesn't run git here, so commit and push with your own tools, or [run the docs editor on your machine](run-on-your-machine.md) on the same checkout when you want it to handle git for you.

## Install it

```mermaid
flowchart LR
    open["Open the app's page"] --> install["Install"]
    install --> window["Its own window and icon"]
    window --> offline["Starts without a connection"]
```

- **Chrome and Edge:** the install button in the address bar, or ⋯ → **Install app** in the editor.
- **Safari on a Mac:** File → **Add to Dock**.
- **iPhone and iPad:** Share → **Add to Home Screen**.

Installed, it opens in a window of its own and starts without a connection: the first visit stores the app's files, and each later start fetches the newest version when it can. ⋯ → **Install status** lists what the browser needs for installing and whether each is in place.

## Version history

⋯ → **Version history** shows earlier versions of the page, compares one with the current text, and restores it (the current text is kept as a version first, so a restore can be undone). A version is kept:

- when a page is opened;
- after 30 seconds without typing, at most one every 5 minutes;
- just before a large change, and before a restore;
- in a folder, when a file changed on disk while you also had changes in the editor.

Everything from the last 24 hours is kept, then the newest version of each day for 30 days, at most 50 per page. Versions are kept in this browser only, not in the files.

## Moving to git

When the pages should go into a repository:

1. **Export** → **Markdown files (.zip)**, and unzip it into a git checkout (or open the checkout as a folder, as above).
2. Commit the files, or [run the docs editor on the checkout](run-on-your-machine.md) and let it make the commits and publish them.

The files are the same on both sides: links are ordinary relative links and pictures sit in `assets/`, so nothing needs converting.

## Run your own copy

The app is plain files with nothing to install. Build it from the docs editor's source and serve the folder:

```sh
python3 app/tools/build_standalone.py --out ~/docs-editor-app
python3 -m http.server --directory ~/docs-editor-app 8000
```

Then open `http://localhost:8000/`. Any static web host works the same way, as long as it serves the folder over HTTPS (or from `localhost`). Opened straight from disk as a `file://` page, it can't load. [Publish this site](../reference/publish-this-site.md) builds the app into the published site at `app/`.

For what the app may and may not do in your browser, see [the standalone app's security](../security/in-the-browser.md#the-standalone-app).
