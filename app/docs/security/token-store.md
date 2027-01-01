# Token store: how host tokens are kept

Status: implemented in `app/server/tokenstore.py` and `app/server/sessions.py` (phase 1), awaiting review.

Users log in with a token for the upstream's git host (GitHub, GitLab, Gitea/Forgejo, Azure DevOps). The server needs that token again later, for fetch, the backup push and publishing, but it must never store the token in readable form. This page explains how the scheme works, what it protects against and what it does not.

## What is stored where

| Item | Size | Where | Lifetime |
|---|---|---|---|
| `UK`, the user key | 256 random bytes | **nowhere** (rebuilt in memory) | until the token changes |
| `K = HKDF-Expand(server key, label ‖ account ‖ salt)` | 256 bytes | **nowhere** (made again each time) | as `C` |
| `C = encode(token) XOR UK XOR K` | 256 bytes | server, `data/secrets/tokens/<account>.json` | one per account, until its last session ends |
| the record's salt | 16 random bytes | next to `C` | as `C` |
| `tag = HMAC(server key, "uk", v, account, UK)` | 32 bytes | next to `C` | as `C` |
| `P`, the session pad | 256 random bytes | browser only, inside the HttpOnly cookie | one per session |
| `S = UK XOR P` | 256 bytes | server, `data/secrets/sessions/<sha256(sid)>.json` | one per session |
| server key | 32 random bytes | server, `server.key_file` or else `data/secrets/server.key` (0600) | until rotated |

`encode(token)` is a 2-byte length, the token's UTF-8 bytes, then zero fill up to 256 bytes. The fill is masked like the rest, so the record never shows the token's length.

The cookie is `base64url(sid ‖ P)`, where `sid` is a 256-bit random session id. The server names the session record after `SHA-256(sid)`, so the disk holds no usable session id. Cookie attributes: `HttpOnly; SameSite=Strict; Path=/`, plus `Secure` and the `__Host-` prefix when served over HTTPS. Local mode on plain-HTTP loopback leaves out `Secure`.

## How a request gets the token

1. Read the cookie, split it into `sid` and `P`, and load the session record `SHA-256(sid)`. Check its HMAC and timeouts.
2. Compute `UK = S XOR P`.
3. Load `C` and `tag` for the account. Check the record's HMAC, then check `HMAC(server key, "uk", v, account, UK) == tag`. If they differ, the session belongs to an older token or the parts were mixed up: no token.
4. Compute `K` and `token = decode(C XOR UK XOR K)`. Hold it only in memory, for this request or the user's active background work, and never log it.

On login with a token `T`:
- When an account record exists, compute `UK' = C XOR K XOR encode(T)`. If `tag(UK')` matches, it is the same token: keep `UK`, and every existing session stays valid.
- Otherwise it is a new token: draw a fresh `UK`, write a new `C` and `tag`, and end all of the account's other sessions.
- In both cases the new session gets a fresh `P` and stores `S = UK XOR P`.

So there is always exactly one token record per account, and one account id can never have two.

`K` is there for `server.key_file`: with the server key outside the data folder, a copy of that folder opens with no cookie, and a new server key shuts out copies made without the old one. Since `UK` is a one-time pad by itself, `K` can only add to it. Records of version 1 had no `K`; `TokenStore.upgrade()` puts it on top when the server starts (never in an admin command, which may meet an older server still running), and every session goes on, as `UK` stays the same.

## Worked example (checked by `test_vector` in `app/tests/test_tokenstore.py`)

- `UK = 00 01 02 … ff` (bytes 0–255) and token `"tok"`; `K` left out, which goes on top of `C`. Then `encode("tok") = 00 03 74 6f 6b 00 00 …`, and `C` starts `00 02 76 6c 6f 05 06 07`.
- `P = ff fe fd … 00` gives `S = UK XOR P = ff ff ff …`.
- `S XOR P = UK`, and `decode(C XOR UK) = "tok"`.

## Threat model

| Attacker gets | Learns the token? | Why |
|---|---|---|
| The server's disk (C, tags, every S, the server key) | No | Each `S` is `UK` masked by a pad that only a browser has. `C` is the token masked by `UK`. XOR of two records cancels nothing useful: `S1 XOR S2 = P1 XOR P2`. |
| One cookie (P) | No | Without `S` and `C` it is random bytes. With a live session the attacker can act as the user anyway (see limits). |
| The data folder and one cookie | No with `server.key_file` outside it, else yes | Without the server key `K` is missing. |
| The data folder, the server key and one cookie | Yes | This is the design point: all parts are needed. |
| The repository | No | Nothing derived from a token is ever in the repo. The users file holds only id, login, name, email and registration date. |
| A memory dump of the server process during use | Yes, for active users | The token is in memory while it is used (see limits). |
| The disk plus the ability to guess the token | Only if the token is guessable | `tag` lets someone holding the server key test a guess (`C XOR K XOR encode(guess)`). Host tokens are random strings of 128+ bits, so guessing is infeasible. Passwords never go through this store: user-chosen secrets for server-hosted repos use scrypt instead. |

## Why XOR shares, why a one-time pad

- **Shares, not key halves.** Cutting a key into halves would give anyone who holds the server's half a head start on the other half. With XOR shares (`S = UK XOR P`), either share alone is uniformly random and tells nothing about `UK`.
- **One-time pad, not a homemade cipher.** Python's standard library has no AES. XOR with a fresh, random pad as long as the message is a one-time pad, which is secure as long as pads are never reused. That avoids writing a cipher.
- **Rules that keep it safe.** Breaking any of these breaks the scheme:
  - Every session gets a fresh `P` from `secrets.token_bytes`.
  - Every token change gets a fresh `UK`.
  - A pad or `UK` is never reused or derived from anything else.
  - Every record is padded to exactly 256 bytes.

## Integrity

- Every record carries an HMAC-SHA256 with the server key over its contents, its account (or session id) and a format version `v`. Each kind of HMAC has its own label (`"C"`, `"uk"`, `"session"`), and the parts are length-prefixed so that two different part lists can never give the same HMAC input.
- A record copied to another account, a session file edited to change its role or account, or a single flipped bit makes the record invalid (covered by tests).
- The token is also checked with the host again: at every background fetch for editors, at most once per fetch interval for viewers. A token the host refuses (401), or access taken away, ends every session of the account and deletes `C`; a host that can't be reached ends nothing.

## Lifecycle

- **Logout:** deletes that session's `S`, clears the cookie and drops the in-memory copy (another open session of the account brings it back with its next request). "Log out on all devices" does so for every session.
- **The last session of an account** takes `C` along, however it ended: logout, expiry (`Auth.tidy`, every 5 minutes) or an admin command. Storing a token with its session, and deleting one because no session is left, each happen under the lock `data/locks/tokens`, so a login meanwhile keeps its token.
- **A login in a browser that has a session** ends that session (ASVS 7.2.4).
- **New token for the same account:** a new `C` and `UK`; the account's other sessions end and those devices log in again. The working copy, branch and settings are untouched, because they belong to the account, not the token.
- **Removing a user** (users file or `python3 -m app admin remove-user`): deletes `C` and every `S`, along with logins, the working copy and settings.
- **Server restart:** sessions continue, because the cookie's `P` with the stored `S` and `C` rebuild the token.
- **Rotating the server key** (delete `server.key`, or a new one in `key_file`): every HMAC fails and `K` is another, so every stored token and session is invalid and all users log in again. What was copied together with the old key isn't protected by that: users have to revoke their tokens on the host.

## Background work: the token in memory (N3)

Fetching upstream and pushing backups run on a timer, outside any request, so they can't rebuild the token from a cookie. Instead:

- Every request of an editor session rebuilds the token as usual and keeps that copy in memory (`Auth.keep()`) for 15 minutes (`LIVE_FOR`). Each further request, and each keep-alive ping of an open event stream (every 20 s, which also re-checks that the session still exists), renews the 15 minutes.
- Background work asks for it with `Auth.live_token(account)`. When the copy is older than 15 minutes it is dropped (`Auth.sweep`, every 2 seconds, which also drops unfinished registrations after 10 minutes and, once a minute, copies whose stored token is gone), and the work waits: no fetch, no push, and never another credential.
- The copy is dropped at once on logout, when the account gets a new token, when the user is removed, and when the host rejects the token (a fetch or push fails authentication). In that last case the session goes on, so editing and local commits continue, and the page shows a "log in again" banner.
- It lives only in the process's memory: never on disk, in a log, in a URL, in git's config or in argv. git gets it through `GIT_ASKPASS` from the environment of the one git process that needs it.
- On every background fetch the host is asked again what the token may do (S4). If the account lost write access, all its sessions end.

So a memory dump of the server reveals the tokens of users active in the last 15 minutes, which is the same exposure as during a request, held longer.

## Known limits

- The scheme is only as safe as cookie and TLS handling. Someone holding a live cookie can act as the user until the session expires or is ended, as with any session cookie. It is HttpOnly (out of reach of page scripts), SameSite=Strict and, on HTTPS, `__Host-`/Secure. Sessions expire after `session_idle_hours` (24 by default) idle or `session_max_days` (7) in total, and publishing asks for a login of the last `publish_login_hours` (72).
- The token sits in server memory while in use. Python can't reliably wipe strings, so a memory dump of the server process during that time reveals it.
- Background work keeps the rebuilt token in memory while the user is active (N3, see below).

## Upgrade path

If a crypto dependency such as `cryptography` is allowed later, encrypt the token with AES-GCM under a key derived from `UK` and the server key (e.g. HKDF), still keeping `UK` split as `S XOR P`. The share layout and lifecycle stay the same, and records carry `v`, so old records can be read once and rewritten.
