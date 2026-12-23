---
order: 1
---
# Run it on your machine

Use this to edit a documentation repository you already have checked out, on your own computer.

```sh
git clone https://github.com/<you>/md-editor.git
cd md-editor
python3 -m app local ~/path/to/docs-checkout
```

The editor starts, prints a link and opens it in your browser:

```text
Docs editor running for /Users/you/path/to/docs-checkout
Open: http://127.0.0.1:52817/launch?t=…
(The link works once, for one minute.)
```

That link is the login. It works once, for one minute, so nobody else on the machine or the network can use the editor. If the minute has passed, stop the editor and start it again for a new link.

## Options

| Option | Default | What it does |
|---|---|---|
| `--port N` | a free port | listen on a fixed port, if you want to bookmark it (the link still has to be used once) |
| `--data DIR` | `~/.docs-editor` | where the editor keeps its own state: settings, pins, open tabs and the session |
| `--no-browser` | | only print the link |

## How it treats your checkout

- **It edits the files directly.** What you save in the editor is in your checkout, and you can look at it with any other tool.
- **git runs as you**, with your own git config and credentials (SSH keys, a credential helper). Pushing works exactly as it does in your terminal.
- **It commits only the files it changed.** Your own uncommitted or staged work is left alone.
- **It doesn't commit to `main`.** When the checkout is on `main`, the first change starts a branch `docs/<you>/<date>`. On a branch you checked out yourself, it commits there.
- **Ctrl-C** stops it, after committing whatever was still waiting.

There is no disk quota and no presence in local mode: it's your disk, and you're the only one there.

See [Local checkouts](../git/local-checkouts.md) for the git side in detail: which branch it uses, what publishing does with and without a remote, and how it gets along with work you do in the terminal.

## Opening it again

Each start prints a new link. Your settings, pinned pages and open tabs are kept in the data folder (`~/.docs-editor/local`), so they come back.

## Next

- [Your first change](your-first-change.md)
- [Using the editor](../using/README.md)
