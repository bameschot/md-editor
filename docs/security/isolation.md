---
order: 2
tags: [security]
---
# Keeping editors apart

On a server, many editors share one process and one disk. Nobody's unpublished edits may reach anyone else, by mistake or on purpose. This page describes how the server keeps them apart.

## A working copy each

Every editor gets a working copy of their own, `data/users/<account>/work`, cloned from the server's shared mirror the first time they edit. Their edits, autocommits and draft branch live there, and nowhere else on the server.

```mermaid
flowchart LR
    host[("Git host")] -- "fetch, with the token<br>of whoever is active" --> mirror[("Shared mirror<br>fetched only, never pushed to")]
    mirror -- "objects borrowed" --> ann["Ann's working copy"]
    mirror -- "objects borrowed" --> bo["Bo's working copy"]
    ann -- "Ann's token" --> host
    bo -- "Bo's token" --> host
```

- **The session decides.** Which working copy a request reaches comes from the server-side session only. No request names a user, a repository or an absolute path.
- **The mirror is read-only to editors.** It is only ever fetched from the host; working copies never push to it. Unpublished commits therefore never enter shared storage on the server.
- **Old versions are checked.** A commit id from the browser is used only if it is reachable from your own branch or `main` (for viewers: `main`). Working copies borrow the mirror's object store, which also holds other people's backed-up drafts, so this check is what keeps those out of reach.
- **Live channels are per person.** Each event stream carries only its own account's events. Presence shares a display name and a path of a page on `main`, nothing else.
- **One lock per working copy.** git commands and file writes on a working copy take turns; temporary files stay inside it; writes are atomic.

## Paths

Every path from the browser is checked before it touches the disk:

- it is relative to the working copy and normalised;
- `..`, absolute paths, NUL characters, `.git`, `.docs-editor/` and names starting with `-` are refused;
- each folder on the way is opened one at a time without following symbolic links, and the result must still be inside the working copy;
- clones use `core.symlinks=false`, so a symbolic link committed to the repository can't point anywhere.

## How git is run

Every git command for a user runs in a separate process with:

- **an environment built from scratch**: none of the server's own git configuration, a home folder per user;
- **forced settings**: hooks off, fsmonitor off, no symbolic links, unsafe file names refused (`protectHFS`, `protectNTFS`), no submodules, no stored credentials, no HTTP redirects, and only the transports needed;
- **arguments as a list**, never through a shell, with `--` before paths;
- **the token only through `GIT_ASKPASS`**, from that one process's environment, answering only for the expected host. The token is never in the command line (visible to other users of the machine), a URL, a config file or a log.

Remote commands (fetch, push) use only the acting user's token. If there is none (not logged in, expired, revoked) the command doesn't run; nothing falls back to another credential.

In local mode git runs as you, in your own checkout, with your own configuration and credentials; only hooks and fsmonitor are turned off for the editor's own commands.

## On a server-hosted repository

There is no host to enforce permissions, so the server does: each person may push only to their own `docs/…` draft branches, and only the server's publishing code updates `main`.

## Disk room

Each editor has a quota (`quota_mb`, 500 MB by default) for their working copy, its own git objects and their trash. Saving something larger is refused, and the editor says so; making things smaller, deleting and moving always work.

## The isolation tests

The test suite has an isolation part that runs two editors on one server and tries every way one could reach the other's work: traversal and look-alike paths, committed and planted symbolic links, other people's commit ids and refs, option-like arguments, look-alike logins, event streams, presence, concurrent saves and commits, and removal. Its browser half switches accounts in one browser with changes waiting offline. Run it before every release:

```sh
python3 -m unittest discover -s app/tests -t .
```
