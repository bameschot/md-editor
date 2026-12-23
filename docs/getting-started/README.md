---
order: 1
---
# Getting started

The docs editor runs from the same code in two ways. Pick the one that fits:

| | On your machine | On a server |
|---|---|---|
| For | you, on a checkout you already have | a team |
| Command | `python3 -m app local <checkout>` | `python3 -m app serve -c <config>` |
| Login | a link that works once, printed at start | a token for your git host, or an access key |
| Where edits go | straight into your checkout | each editor's own working copy on the server |
| git credentials | yours (SSH keys, credential helper) | each person's own host token |
| Reached over | `http://127.0.0.1` only | HTTPS, from the host names you configure |

Both need:

- **Python 3.14 or newer.** The server refuses to start on an older version.
- **`git`** on the `PATH`.

Nothing else is installed: the server uses only Python's standard library, and the browser side is plain JavaScript modules served as they are.

There is also a third way, with no server and no git: the editor alone, [in your browser](in-your-browser.md), keeping pages in the browser or in a folder on your disk. It installs as an app and works offline.

1. [Run it on your machine](run-on-your-machine.md)
2. [Run a server for a team](run-a-server.md)
3. [Use it in your browser, without a server](in-your-browser.md)
4. [Your first change](your-first-change.md): edit a page and publish it, step by step.
