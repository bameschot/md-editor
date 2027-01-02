---
order: 2
tags: [security]
---
# Keeping editors apart

On a server, many editors share one program and one disk. Nobody's unpublished edits may reach anyone else, by mistake or on purpose. This page describes how the server keeps them apart.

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
- **Old versions are checked.** A commit id from the browser is used only if it is reachable from your own branch, `main` or the branch you have open (for viewers: `main`). Working copies borrow the mirror's object store, which also holds other people's backed-up drafts, so this check is what keeps those out of reach.
- **Which branches can be opened** is decided by the server for each request. Somebody's draft is readable for other editors only while it is in review: it has an open pull request into `main`, from this repository and not from a fork. In a repository the server hosts itself, the newest request on the branch counts, a commit that only the server writes, when its author asks for a review or takes that back. Any other draft gets the answer of a branch that doesn't exist. A draft in review can be written in by every editor, each in their own working copy; their commits go to the author's branch with their own login, never over anything that is there, and never to a branch that is gone. They can't publish or discard it, or take it back. Once its review is over, the server refuses it. Everything else that is opened this way can't be changed: the server refuses every write to it. See [Opening another branch](../git/branches.md).
- **Live channels are per person.** Each event stream carries only its own account's events. Presence shares a display name and a path of a page on `main`, nothing else.
- **One lock per working copy.** git commands and file writes on a working copy take turns; temporary files stay inside it; writes are atomic.

## Between workers

With [several workers](operating-safely.md#several-workers), a request may arrive at one process and belong to another, which has that person's working copy. It is made very hard for an answer to reach the wrong person, even if there were a mistake in the program:

```mermaid
sequenceDiagram
    participant B as Bo's browser
    participant W0 as Worker 0
    participant W1 as Worker 1 (has Bo)
    B->>W0: Save a page (HTTPS, Bo's cookie)
    Note over W0: From the cookie: Bo, worker 1
    W0->>W1: The request and a random number, on a connection made for it
    Note over W1: From the cookie again: Bo. Is Bo mine? Yes
    Note over W1: Saves in Bo's working copy
    W1->>W0: The answer, the same number, "for Bo"
    Note over W0: Number and name fit? If not: dropped, and an alarm in the log
    W0->>B: Saved
```

- **A connection per request.** Each request between workers gets a private connection, made for it and closed after it. Two requests never share one, and no other program can connect to them.
- **Looked up twice.** The worker that has the working copy finds out from the cookie itself who is asking. It doesn't take the other worker's word, and refuses if the two disagree.
- **Checked on return.** An answer carries the random number of its request and the account it was made for. If either doesn't fit, nobody gets it: the browser is told that something went wrong, and the log has a `CRITICAL` line of `docs-editor.audit`. It should never appear; if it does, please report it.
- **Only your own worker opens your files.** The code that opens working copies, settings and event streams checks once more that the account belongs to this worker.
- **One server per data folder.** A second server started on the same data refuses to run, and all workers of a server run the same version of the program.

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

There is no host to enforce permissions, so the server does: each person's work is pushed only to their own `docs/…` draft branches and, as long as somebody's draft is in review, to that one; and only the server's publishing code updates `main`.

## Disk room

Each editor has a quota (`quota_mb`, 500 MB by default) for their working copy, its own git objects and their trash. Every saved version counts, because git keeps it. At the limit, saving is refused, and the editor says so; deleting always works. [The details](operating-safely.md#limits)

## The isolation tests

The test suite has an isolation part that runs two editors on one server and tries every way one could reach the other's work: traversal and look-alike paths, committed and planted symbolic links, other people's commit ids and refs, option-like arguments, look-alike logins, event streams, presence, concurrent saves and commits, and removal. It runs a second time with three workers, and more tests have many people at once share connections while workers crash, and send answers and requests to the wrong place on purpose. Its browser half switches accounts in one browser with changes waiting offline. Run it before every release:

```sh
python3 -m unittest discover -s app/tests -t .
```
