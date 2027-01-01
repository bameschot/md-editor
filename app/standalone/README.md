# The standalone editor

The docs editor with no server: an installable web app that keeps pages in the browser or in a folder
on disk, as md-editor (`md-editor/`, the untouched reference) does. User documentation:
[Use it in your browser](../../docs/getting-started/in-your-browser.md).

```sh
python3 app/tools/build_standalone.py --out /tmp/app       # standard library only
python3 -m http.server --directory /tmp/app 8000           # then open http://localhost:8000/
```

`tools/build_pages.py` builds it into the documentation site at `app/`, so GitHub Pages publishes it.

## How it is made

There is one editor. The build copies the modules `editor.js` imports (following its static imports) from
`app/web/editor/`, except that a file of the same name here takes the place of the server's:

| File | Instead of the server's | |
| --- | --- | --- |
| `backend.js` | the session, per-user settings and the working copy | one local user; settings in `localStorage` under `docs-editor:*` (never md-editor's `md-editor:*` keys: every GitHub Pages project of an account shares one origin); `root` is browser storage; `standalone = true` |
| `idbfs.js` | | browser storage: a directory handle over IndexedDB (`docs-editor:standalone:files`, stores `meta` and `data`), the same part of the File System Access API the server's working copy offers |
| `api.js` | API calls | none |
| `git.js`, `presence.js`, `offline.js`, `account.js` | version control, presence, the offline queue, the account menu | nothing to do |

`index.html` is `app/web/editor.html` without the site (`#site`, `site.css`, `site.js`), the git and merge
styles and the server's `/static/` paths, with a Content-Security-Policy `<meta>` (the server's policy, since a
static host sends no headers), the manifest, the icons and `boot.js`.

In `editor.js`, `standalone` turns on what md-editor had and the server version leaves out:

- switching between browser storage (`HOME_WS`) and folders opened with `showDirectoryPicker` (where the
  browser has it), the folder used last reopening at start;
- version history from the snapshots kept in IndexedDB, not git;
- ⋯ → Install app / Install status, and the welcome page written into empty browser storage;
- no Done button and no "Export the site" (there is no site).

## Installing

- `boot.js` registers `sw.js` and keeps the install prompt and start-up errors in `window.mdBoot` (md-editor's
  inline script; inline scripts aren't allowed here).
- `sw.js` caches every file of the app when it installs and answers network-first with `cache: 'no-cache'`, so an
  installed app starts offline and an online start gets the latest version. The build writes in the file list and a
  version (a hash of the files), so a new build replaces the old cache. It never handles requests to other sites.
- `manifest.json` and the icons (copied from md-editor) are real files, as installing needs.

## Tests

`app/tests/test_standalone.py`: the build without a browser, and the app in Playwright (browser storage,
installing and starting offline, version history, and a folder on disk stood in for by the origin-private file
system).
