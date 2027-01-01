---
order: 5
tags: [security]
---
# Security

The docs editor holds two things worth protecting: people's **git host tokens**, which can do more than edit documentation, and people's **unpublished work**, which nobody else should see or change before it is published. Its security design follows from those two.

## The principles

- **Each editor's work is theirs alone until it is published.** Every editor has a working copy of their own. Which one a request reaches is decided by the server's session, never by anything the browser sends. See [Keeping editors apart](isolation.md).
- **Each person's git work runs with their own credentials.** There is no service account. The host's own permissions, branch protection and reviews apply to everyone. See [Git hosts and tokens](../git/hosts.md).
- **No token is ever stored readably.** The server keeps a masked copy, and the other half of the key lives only in the browser's cookie. Either half alone reveals nothing. See [How tokens are kept](token-store.md).
- **Nothing in the repository comes from a token.** The users file holds names and emails, never a token, a hash of one or a fingerprint.
- **Pages can't carry code.** HTML in Markdown is shown as text, uploads are limited to Markdown and a few picture formats, and the browser is told to run only the server's own scripts. See [In the browser](in-the-browser.md).
- **Few moving parts.** Python's standard library, `git` and plain JavaScript modules, nothing else: no packages to keep patched, no build step, no CDN.

## What protects what

```mermaid
flowchart TB
    browser["Browser"] -- "HTTPS, Host check,<br>Origin + CSRF, cookie" --> server["Docs editor server"]
    server -- "session decides<br>the working copy" --> work["Your working copy"]
    server -- "your token, via<br>GIT_ASKPASS only" --> git["git subprocess<br>(clean environment)"]
    git --> host[("Git host:<br>your permissions apply")]
    server --- store[("Token store:<br>masked, needs your cookie")]
```

| Threat | What stands in the way |
|---|---|
| Someone reads another editor's drafts or changes them | per-person working copies chosen by the session; path checks; commit ids checked against your own branches; per-person event streams. [Keeping editors apart](isolation.md) |
| The server's disk is stolen | tokens are masked with a key half that only browsers hold, and with the server key, which can be kept elsewhere. [How tokens are kept](token-store.md) |
| A malicious page in the repository | raw HTML shown as text, a strict content security policy, no SVG or HTML uploads, files served as downloads under a sandbox, limits on what a page may take to show. [In the browser](in-the-browser.md) |
| Another website acts in your name | SameSite=Strict cookie, Origin check, a request header forms can't send, a CSRF token. [In the browser](in-the-browser.md) |
| DNS rebinding | every request's `Host` must be one of the configured names |
| A session cookie is stolen | sessions end after 24 hours unused or 7 days, publishing asks for a login of the last 72 hours, and you can log out on all devices. [Accounts and login](accounts-and-login.md#sessions) |
| Someone loses access on the host, or their token is revoked | checked again at every background fetch for editors and at most once per fetch interval for viewers; their sessions end and the stored token is deleted |
| Someone registers as somebody else | a name or email address that another editor has is refused. [Accounts and login](accounts-and-login.md#on-a-server-hosted-repository) |
| Someone changes a backup | hooks, filters and other settings that run programs are left out when it is put back, and links are refused. [Backups](backups-and-alerts.md#put-a-backup-back) |
| A person is removed | deleting their record from the users file removes their sessions, token, logins and working copy. [Accounts and login](accounts-and-login.md) |
| Somebody is tricked into a login that isn't theirs, or a login's code is stolen on the way | the way back from the host counts only in the browser that started it (signed state), with a proof only the server and that browser have (PKCE), and once. [Logging in at the host](accounts-and-login.md#logging-in-at-the-host) |
| Guessing logins | 10 wrong attempts a minute per address (IPv6: per /64 network), also when more logins are allowed; secrets stored with scrypt; access keys of 256 bits |
| Someone who isn't logged in uses up the server | large bodies are kept in memory for editors only; limits on headers and on the time a request takes; a cap on connections. [Operating it safely](operating-safely.md#limits) |
| A request hidden inside another, past the proxy | one plain `Content-Length` or none, no chunked bodies, no body on a GET; anything else is refused and the connection closed |
| One editor fills the disk | a disk quota per editor, in which every saved version counts. [Operating it safely](operating-safely.md#limits) |

## Pages in this section

| Page | What it covers |
|---|---|
| [Accounts and login](accounts-and-login.md) | the login methods, registration, the users file, sessions, removing people |
| [Keeping editors apart](isolation.md) | working copies, path checks, how git is run, the shared mirror, the isolation tests |
| [How tokens are kept](token-store.md) | the token store: what is stored where, the threat model and its limits |
| [In the browser](in-the-browser.md) | content security policy, cookies, CSRF, uploads, offline data, exports |
| [Operating it safely](operating-safely.md) | the OS user, TLS, a hardened systemd unit, limits, how many people it handles, logs, backups, a checklist |
| [Set up backups, logs and alerts](backups-and-alerts.md) | step by step: a backup every night, putting one back, log limits, a message when something is wrong |
