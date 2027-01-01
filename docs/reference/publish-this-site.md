---
order: 4
---
# Publish this site

This documentation is a docs editor repository of its own: the `docs/` folder of the docs editor's source, Markdown files in folders, ordered by `order:` in their front matter. It is published to GitHub Pages with the docs editor's own [static HTML export](../using/export-and-print.md#the-whole-site-as-static-pages), so it doubles as a demonstration of what that export makes. The [standalone editor](../getting-started/in-your-browser.md) is published with it, at `app/`, and so is the [feature site](https://bameschot.github.io/md-editor/features/), at `features/`: a tour for people who don't know the docs editor yet.

## Edit it

Edit the files in `docs/` with any editor, or with the docs editor itself:

```sh
python3 -m app local .
```

Its site shows the whole repository; these pages are under `docs/`. Pages link to each other with relative links, so they read the same on GitHub.

## Build it

```sh
python3 -m pip install playwright
python3 -m playwright install chromium
python3 app/tools/build_pages.py            # docs/ -> _site/
```

The build script:

1. copies `docs/` into a throw-away git repository, committing each file with the author and date of the last commit that changed it here, so every page's *Last changed* line is right;
2. starts the docs editor on it in local mode;
3. presses **Download as HTML** in a headless Chromium and unpacks the zip into `_site/`;
4. fails when a page links to something that isn't part of the site, or shows a picture that can't be found;
5. builds the standalone editor into `_site/app/` with `app/tools/build_standalone.py`: the editor's modules with the ones that talk to the server swapped for browser-only ones, plus a manifest, icons and a service worker. That step needs nothing but Python;
6. builds the feature site into `_site/features/` with `app/tools/build_features.py`: takes pictures of the app, in light and dark, on a made-up handbook, puts them in the pages, and fails when one of their links leads nowhere. Every page of the documentation gets a link to it, at the bottom of the navigation.

Playwright is needed only to build the site, as for the browser tests. The docs editor itself still needs nothing but Python and git.

Open `_site/index.html` in a browser to look at the result; it works straight from disk. The standalone editor and the piece to try on the feature site need a web server: `python3 -m http.server -d _site`.

| Option | Default | |
|---|---|---|
| `--src DIR` | `docs/` | the Markdown folder |
| `--out DIR` | `_site/` | where the site goes (replaced only if it holds an earlier build) |
| `--name NAME` | `Docs editor` | the site's name, top left and in page titles |
| `--locale LOCALE` | `en-GB` | the language dates are written in |
| `--allow-broken` | | build even with links or pictures that go nowhere |
| `--no-app` | | leave out the standalone editor, and the feature site with it |
| `--no-features` | | leave out the feature site |

With another `--src` the feature site is left out too: it is about the docs editor, not about your handbook.

## Edit the feature site

It is in `app/features/`: a page of HTML each in `pages/`, one `template.html` around them, and `features.css` for what the editor's own stylesheet doesn't have. Write `{{icon:name}}` for one of the editor's icons and `{{shot:name|what it shows}}` for a picture. The pictures are listed in `app/tools/feature_shots.py`, and the handbook on them is in `demo/`. The login page is that of a server set up for a git host; the host itself isn't asked anything. `share.jpg` is the picture that chats and other sites show for a shared link; they need its whole address, so change `ADDRESS` in `build_features.py` when you publish somewhere else.

The pictures take most of the time. To see a change in the text at once, keep the ones that are there:

```sh
python3 app/tools/build_features.py --keep-shots
```

## Publish it

`.github/workflows/pages.yml` builds the site, the standalone editor and the feature site and deploys them to GitHub Pages on every push to `main` that changes `docs/`, the editor's code or the build itself. It can also be run by hand from the repository's **Actions** tab. The tests build the site too, without deploying it, so a pull request shows whether it can be built.

To turn it on once: in the repository's **Settings → Pages**, set **Source** to **GitHub Actions**.
