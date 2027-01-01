---
order: 1
---
# Getting started

The docs editor runs from the same code in two ways. Pick the one that fits:

| | On your machine | On a server |
|---|---|---|
| For | you, on a checkout you already have | a team |
| Command | `python3 -m app local <checkout>` | `python3 -m app serve -c <config>` |
| Login | a link that works once, printed at start | at your git host with a button, a token for it, or an access key |
| Where edits go | straight into your checkout | each editor's own working copy on the server |
| git credentials | yours (SSH keys, credential helper) | each person's own, from their login |
| Reached over | `http://127.0.0.1` only | HTTPS, from the host names you configure |

Both need:

- **Python 3.14 or newer.** The server refuses to start on an older version.
- **`git`** 2.38 or newer on the `PATH`.
- **Linux or macOS.** Windows doesn't have the file functions the server relies on to keep people's files apart: use WSL or [Docker](run-with-docker.md) there. People who only use a server need nothing but a browser, on any system.

Nothing else is installed: the server uses only Python's standard library, and the browser side is plain JavaScript modules served as they are.

There is also a third way, with no server and no git: the editor alone, [in your browser](in-your-browser.md), keeping pages in the browser or in a folder on your disk. It installs as an app and works offline.

1. [Run it on your machine](run-on-your-machine.md)
2. [Run a server for a team](run-a-server.md)
3. [Run it with Docker](run-with-docker.md)
4. [Use it in your browser, without a server](in-your-browser.md)
5. [Your first change](your-first-change.md): edit a page and publish it, step by step.

To try the team server on your own computer before you set one up, see [Try the team server](../operations/setting-up.md#try-the-team-server-on-your-own-computer). For other situations, and for everything after the first day, there is the [setup and operations guide](../operations/README.md).
