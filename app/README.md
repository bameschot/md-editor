# Docs editor

A web editor for documentation kept as Markdown files in a git repo. It is served by a Python server (standard library only), runs on your own machine or on a shared server, and is built on the editor in `md-editor/`, which stays untouched as the reference the code is ported from.

Status: **all eight phases of the plan are done**: the server, login, self-registration, the token store, sessions, the admin commands, the editor (md-editor's features, ported and checked) working on each editor's own copy of the repo, git (autocommits onto a draft branch, backup pushes, background fetches with notices, updating from main), the documentation site, resolving conflicts, page history, publishing, presence, saving while offline, and hardening (the isolation suite, quotas, the audit log, the running guide). Packaging an installer is left for later.

**[Setup and operations guide](../docs/operations/README.md)**: running it locally or on a server, connecting a git host, backups, and a checklist before going live. [How the server runs](docs/running.md) has technical notes for people who work on it.

**[The documentation site](../docs/README.md)** (`docs/` at the repository's top) describes using the editor, its git workflow and its security for people who use and run it. It is built with the editor's own static HTML export (`tools/build_pages.py`) and published to GitHub Pages by `.github/workflows/pages.yml`.

**[The standalone editor](standalone/README.md)** is the same editor with no server: an installable web app that keeps pages in the browser (a folder of files in IndexedDB) or in a folder on disk, with no git, login or site. `tools/build_standalone.py` builds it as static files; the Pages build publishes it at `app/` beside the documentation.

**The feature site** (`features/`) shows what the editor does to people who are looking for one. `tools/build_features.py` builds it, with pictures of the app taken by `tools/feature_shots.py`; see [Publish this site](../docs/reference/publish-this-site.md).

## Requirements

- Linux or macOS (on Windows: WSL, or the `Dockerfile` at the repository's top)
- Python 3.14 or newer (the start-up check refuses older versions); the free-threaded build, `python3.14t`, works too
- `git` 2.38 or newer on the `PATH`
- For a server: a TLS certificate and key

## Run on your machine

```sh
python3 -m app local ~/path/to/docs-checkout
```

The server listens on `127.0.0.1` only, prints a one-time link (valid for one minute) and opens it in your browser. Nobody else can log in, and git uses your own config and credentials. The editor works on the checkout's files directly, and commits only the files it changed: your own uncommitted or staged work is left alone. Its first commit on `main` starts a branch `docs/<you>/<date>`; on another branch you checked out yourself, it commits there.

## Run as a server

```sh
cp app/docs/config.example.toml docs-editor.toml   # then edit it
python3 -m app check-config -c docs-editor.toml   # what it means, or every mistake in it
python3 -m app serve -c docs-editor.toml
```

Or in a container: the `Dockerfile` and `deploy/docker/compose.yaml`, described in [Run it with Docker](../docs/getting-started/run-with-docker.md).

`GET /healthz` is there for monitors and load balancers; SIGTERM stops the server after committing what was waiting, and SIGHUP (or a changed file) picks up a renewed certificate. It can also run behind a reverse proxy that serves HTTPS (`proxy = true`); see [HTTPS, proxies and networks](../docs/operations/https-and-networks.md).

- **GitHub, GitLab, Gitea/Forgejo, Azure DevOps:** users log in with their own token for that host, or [at the host itself](../docs/operations/login-at-the-host.md) (OAuth; for Azure DevOps with Microsoft Entra ID, so with single sign-on). The host decides their role: push access makes them an editor, read access a viewer. An editor's first login adds them to `.docs-editor/users.json` on `main`, committed with their own token; when `main` is protected, through a pull request their token opens and merges (if it needs a review, they can log in once it is merged). Viewers get no record.
- **Server-hosted repo (`kind = "hosted"`):** everyone is an editor. Registration needs an invite code (`python3 -m app admin -c … invite`), unless `open_registration` is on. Users choose between a server-issued access key and a secret of their own (at least 16 characters).

See [Set it up](../docs/operations/setting-up.md) for the full setup. Each editor works in their own working copy on the server (`data/users/<account>/work`, cloned from the shared mirror on first use), so nobody's edits reach anyone else before they are published.

## The documentation site

Opening the app shows the repository as a documentation site; **Edit** (or `e`) opens the page in the editor and **Back to reading** goes back to it.

- Addresses follow the files: `guide/setup.md` is `/docs/guide/setup`, a folder's `README.md` (or `index.md`) is `/docs/guide/`. A folder without one gets a generated list of its pages. Links between pages are ordinary relative Markdown links (`[Setup](../guide/setup.md#install)`), so the repository reads the same on any git host; `[[wiki links]]` still work.
- The nav follows the folders, ordered by `order:` in the front matter, then by title. A `SUMMARY.md` at the top (mdBook style) replaces that order. Hidden folders, `node_modules`, `assets/` folders and the templates folder (`[site] templates`) are left out; other files (PDFs and such) are listed as downloads.
- Each page has breadcrumbs, a table of contents (h2 and h3), previous and next, the pages that link to it, its tags (`#tag` or `tags:`; `/tags/` lists them) and who changed it last. Search covers titles, headings, tags and text.
- Viewers see `main` as the server last fetched it. Editors see their own copy: pages they changed and haven't published yet are marked as drafts (in amber), in the nav, search and on the page; nobody else sees them.
- **Download as HTML** (in the site's sidebar, or *Export the site as HTML (.zip)* in the editor's ⋯ menu) packs the whole site as static pages in a `.zip`: the same layout, nav, contents, tags, backlinks and previous / next, with the pictures and files the pages use. It is what you read: `main` for viewers, an editor's own copy (drafts marked) for editors. The pages work from any web server or opened straight from disk.
- Every HTML export has a search box (`/` or Ctrl/⌘+K): the site export searches every page, a one-page or several-page export itself. Each result shows the trail of headings the hit is in (*Install › On macOS*) and the hit in its sentence with the words marked; opening it marks the words in that section. Exported pages carry a policy that allows only their own script and stylesheet and makes no requests.
- In the editor, `[[` completion now writes a relative link, pasted pictures go to an `assets/` folder beside the page, a new folder gets a `README.md` titled after it, and moving or renaming a page or folder rewrites the links that point at it (in the same commit).

## How edits become commits

- Saving is automatic: a second after you pause, and every 5 seconds while you keep typing. The editor's changes are committed `commit_interval` seconds (600 by default) after the first of them, with a generated message ("Update guide/setup.md") and the user as author.
- The first commit starts the user's draft branch, `docs/<login>-<account hash>/<date>` (`-2`, `-3` … when the name is taken), for example `docs/ann-1f3a9c2b/2026-12-23`. It collects the edits until they are published. The hash of the account id keeps two people's branches apart even when their logins look alike once made fit for a branch name (`ann` and `ann-`); nobody can choose it.
- The draft branch is pushed upstream as a backup at most once a minute, with the user's own token. Everyone with access to the repository can see it there; the editor says so.
- While the editor is open, upstream is fetched every `fetch_interval` seconds (300 by default), and host access is checked again each time. When `main` moved, a banner names the changed files and their authors, with **Update now**, which merges `main` into the draft branch.
- If a page changed both in the draft and on `main`, nothing changes yet: the merge is worked out first (`git merge-tree`), and a view opens with each such page merged by Markdown block. What changed on one side only is taken; for every block both sides changed, the two versions are shown side by side, rendered (diagrams too), with **Use yours**, **Use main's**, **Use both** and **Edit…**. Pictures, and pages one side deleted, are a choice between the two. **Finish update** makes one merge commit; until then the working copy is untouched, so typing and autocommits go on. **Not now** leaves a banner to come back.
- Each page's history is its git log: in the site (**History** next to "Last changed") and in the editor (**Version history**), any version can be shown rendered or as changes up to now, and restored from the editor.
- The button in the top bar says what there is to publish (**Publish · 2 pages**, **In review**, **Published**) from the first change on. Its window has the changed pages, with what changed in each and **Discard** (with undo), and the branch, its commits, its backup and **Check for updates** under **Details**.

## Publishing

**Publish** shows what goes to `main` (each page, added, edited, moved or deleted) and asks for a summary (suggested from the pages) and an optional description. The draft's commits become **one commit** on `main`, with that summary as its message and the user as author.

1. `main` is merged into the draft first. If the same lines changed, the conflict view opens, and publishing carries on after **Finish update**.
2. Then, by upstream:
   - **GitHub, GitLab, Gitea/Forgejo, Azure DevOps:** the draft branch is pushed, a pull request opened (or the open one reused) and squash-merged, all with the user's own token, so the host's branch protection applies. With **Ask for review** (which also makes the people chosen its reviewers), or when the host asks for approvals or checks first, it stays open: later edits go into the same pull request, and once it is merged on the host the editor notices at its next check.
   - **Server-hosted repo:** the squash commit is pushed to `main`. **Ask for review** puts an empty commit on the draft branch first, with who is asked and a note in its message (`server/asks.py`): others may open the draft from then on, until it is published or taken back.
   - **Local mode:** the squash commit is pushed to your checkout's remote with your own git credentials, and your local `main` follows. Without a remote, your local `main` moves to it. Your other uncommitted work in the checkout is left alone.
3. The draft branch is deleted, here and on the host, and the editor is back on `main`; the next edit starts a new draft. Anything typed while publishing stays in the draft for next time.

If someone published in between, `main` is merged in again and publishing is retried (last merge wins, Q14).

When many publish at once, each waits its turn only for the last step (merging the newest `main` and landing on it). Checking access, pushing the draft, opening the pull request and cleaning up happen outside the queue. A publish that waits longer than two minutes is told to try again; its draft, and its pull request if one was opened, stay for the next try.

## Working together, and offline

- **Presence.** Each editor's tab, sidebar row and page header show who else has that page open in the editor (initials, with the names on hover). Only a display name and a page path are shared, only between editors of this server, and only for pages that are on `main`: a page that exists only in someone's draft is never announced. Reading the site doesn't count; a page not heard from for 75 seconds is gone.
- **Offline.** When the connection drops, the editor keeps saving into the browser (IndexedDB) and a badge in the top bar says how many changes wait. When it is back, each change is sent with the version it was made from; the server writes it only onto that version. If the page changed meanwhile (in another window, or by an update), the two versions are merged by Markdown block, and when both changed the same part, the conflict view asks which to keep. Moving, renaming and deleting need the connection.
- The page itself needs the server to load: there is no offline start (no service worker).

Removing a user's record from `.docs-editor/users.json` removes that user from the server at the next fetch: sessions, stored token, logins and working copy.

## Admin commands (temporary)

```sh
python3 -m app admin -c docs-editor.toml users
python3 -m app admin -c docs-editor.toml usage          # disk room per account, against quota_mb
python3 -m app admin -c docs-editor.toml sessions
python3 -m app admin -c docs-editor.toml end-session <first 8+ characters of the id>
python3 -m app admin -c docs-editor.toml end-sessions <account>
python3 -m app admin -c docs-editor.toml remove-user <account>   # DE_ADMIN_TOKEN=<editor token> for token hosts
python3 -m app admin -c docs-editor.toml invite [--hours 72]
python3 -m app admin -c docs-editor.toml dashboard-password [--off]   # the status page at /admin/
```

## Security

- [Token store](docs/security/token-store.md): how host tokens are kept without ever storing them in readable form.
- Everything under `data/` is private to the server's OS user (umask 077, directories 0700, files 0600).
- The editor's file API reaches only the user's own working copy: paths are checked (no `..`, `.git` or `.docs-editor/`) and opened one folder at a time without following symlinks. Only Markdown and PNG, JPEG, GIF, WebP or AVIF pictures can be saved, checked by content. Files are served as downloads under a sandbox policy, never as pages.
- The offline queue is kept per account in the browser's IndexedDB, unencrypted (S12): on a shared computer, log out when done. Logging out tries to send what waits and asks before deleting anything that couldn't be sent.
- Old versions are served only from commits reachable from the reader's own branch or `main` (viewers: `main`), although working copies share the mirror's object store, which also holds other people's backed-up draft branches.
- Every request is checked against the configured host names. Requests that change state need our own Origin, a request marker header and, once logged in, the session's CSRF token.
- API answers name the account they are for (`X-Account`): a page left open while someone else logs in, in the same browser, starts over as them instead of showing one account's pages with the other's changes. Its unsent offline changes stay queued under their own account.
- Limits: disk room per editor (`quota_mb`), 20 sessions and 4 live connections per account, 10 logins a minute per address, request sizes, connections. See [Limits](../docs/security/operating-safely.md#limits).
- Logs: one line per request (address, method, path without query, status, account) and an audit log of security events (`docs-editor.audit`). Tokens, keys, secrets, invite codes, cookies and page text never appear; a test checks it.
- The server refuses to run as root, closes a data folder open to others, and warns about a readable TLS key.
- [The isolation suite](tests/test_isolation.py) runs two editors on one server and tries every way one could reach the other's work: traversal and look-alike paths, committed and planted symlinks, other people's commit ids and refs, option-like arguments, look-alike logins, event streams, presence, concurrent saves and commits, removal. Its browser half switches accounts in one browser with changes waiting offline.

## Tests

```sh
python3 -m unittest discover -s app/tests -t .
```

Run it, the isolation suite included, before every release; `.github/workflows/tests.yml` runs it on every push and pull request.

The browser tests use Playwright, a test-only dependency, and are skipped when it is missing:

```sh
python3 -m venv .venv-test && .venv-test/bin/pip install playwright && .venv-test/bin/playwright install chromium
.venv-test/bin/python -m unittest app.tests.test_browser app.tests.test_asks_ui app.tests.test_branches_ui app.tests.test_reviews_ui app.tests.test_guests_ui app.tests.test_together_ui app.tests.test_standalone app.tests.test_features app.tests.test_visual app.tests.test_visual_view app.tests.test_visual_blocks app.tests.test_visual_tables app.tests.test_visual_parts app.tests.test_visual_complete app.tests.test_visual_said app.tests.test_visual_comments app.tests.test_visual_app app.tests.test_visual_release app.tests.test_visual_edges app.tests.test_visual_tools app.tests.test_visual_together
```

### At scale

[`tests/test_scale.py`](tests/test_scale.py) plays a team: every person on an address of their own behind the proxy, with a kept-alive connection and an open event stream, all at once. Editors autosave, commit, take in `main` and publish; pairs change the same line and one of them resolves the conflict; others make folders, move pages (links are rewritten) and delete; one imports hundreds of pages with pictures; readers browse, search and look at history throughout; viewers on a pull-request host read while editors publish. Afterwards it checks that every published edit is on `main`, that no draft was ever visible to anyone else (during the run and after), that there were no 5xx answers or server errors, that `git fsck` passes, and that every connection gave its slot back. It prints a latency table per request.

```sh
python3 -m unittest app.tests.test_scale                  # small: part of the suite, about a minute
DE_SCALE=full python3 -m unittest -v app.tests.test_scale # 30 editors and 10 readers on 2,000 pages; a 6,000-page repository
DE_SCALE=huge python3 -m unittest -v app.tests.test_scale # 60 editors, 20,000 pages
```

`DE_SCALE_REPORT=report.txt` also appends the tables to a file.

## Layout

- `server/`: the Python server: `app.py` (routes and request rules), `httpserver.py` (the hardened HTTP/TLS layer), `auth.py` (login and registration), `oauth.py` (logging in at the host), `hosts.py` (host adapters: identity, role, pull requests), `tokenstore.py`, `sessions.py`, `accounts.py` (invites, keys, secrets), `users.py` (mirror and users file), `gitrun.py` (safe git calls), `cli.py`
- `server/files.py` (the guarded file layer), `server/workspace.py` (working copies and per-user editor state), `server/gitcore.py` (autocommits, branches, backup pushes, fetches, updates, conflicts, publishing), `server/branches.py` (which branches somebody may open), `server/gitdiff.py` (what differs between two commits), `server/asks.py` (who can be asked for a review, and the request as a commit) and `server/events.py` (each user's event stream)
- `server/presence.py` (who has which page open), `server/quota.py` (disk room per editor)
- `server/site.py` (the site's nav, pages, search, backlinks and the data for the HTML export: one index of main, shared, with each editor's drafts laid over it), `server/mdindex.py` (what the index reads from a page), `server/upkeep.py` (documentation health, what changed on main, and where moved pages went, from the front matter and git's history) and `server/relink.py` (link rewriting on moves)
- `web/`: the browser side (ES modules, no build step): `app.js` (login), `site/` (the documentation site; `site/export.js` its static HTML export, `site/reviews.js` the drafts in review, `site/marks.js` what changed in their pages, `site/talk.js` comments while reading, `site/branches.js` the branch menu), `editor/` (the ported editor, see [its README](web/editor/README.md)); `editor.html` holds both the site and the editor (whose modules are loaded on the first **Edit**), `site.html` is the viewers' page
- `standalone/`: the editor without a server: stand-ins for the modules that talk to it (`backend.js`, `api.js`, `git.js`, `presence.js`, `offline.js`, `account.js`), browser storage (`idbfs.js`), and the files that make it installable (`boot.js`, `sw.js`, `manifest.json`, icons)
- `features/`: the feature site's pages, template and styles, and the handbook on its pictures (`demo/`).
- `tools/port_editor.py`: the record of how md-editor was ported; `tools/build_pages.py`: builds the documentation site (`docs/`) with the editor's own export, for GitHub Pages (needs Playwright, like the browser tests), and the standalone editor beside it; `tools/build_standalone.py`: builds the standalone editor alone (standard library only)
- `tests/`: unit, integration and browser tests
- `docs/`: [how the server runs](docs/running.md), the configuration example and security notes
