---
order: 3
tags: [security]
---
# How tokens are kept

On a token host, the server needs your token again after you log in: for background fetches, backup pushes and publishing. It must never store the token in a form that can be read from its disk. This page explains how it does that, what that protects against, and what it doesn't.

## The idea

The token is masked with bytes made from a random key, and that key is split in two shares. The server keeps one share, your browser's cookie keeps the other. The token can be rebuilt only when both meet, which is during one of your own requests. Making the mask also takes the server key, which can be kept [apart from the data](#the-server-key).

```mermaid
flowchart LR
    subgraph browser [Your browser]
        P["P: session share<br>in the HttpOnly cookie"]
    end
    subgraph disk [Server disk]
        S["S = UK xor P<br>per session"]
        C["C = token xor M<br>per account"]
    end
    subgraph keyfile [Server key file]
        SK["server key"]
    end
    P --> UK["UK = S xor P<br>in memory only"]
    S --> UK
    UK --> M["the mask M, from UK, the server key<br>and the record's salt; in memory only"]
    SK --> M
    M --> T["token = C xor M<br>in memory only"]
    C --> T
```

## What is stored where

| Item | Size | Where | Lifetime |
|---|---|---|---|
| `UK`, the user key | 256 random bytes | **nowhere**; rebuilt in memory | until the token changes |
| `M = HKDF(UK, server key, account, salt)`, the mask | 8160 bytes | **nowhere**; made again each time | as `C` |
| `C = encode(token) XOR M`, and the salt | 8160 + 16 bytes | server: `data/secrets/tokens/<account>.json` | one per account, until its last session ends |
| `W = UK XOR HKDF(token, server key, account, salt)` | 256 bytes | next to `C` | as `C` |
| `tag = HMAC(server key, "uk", v, account, UK)` | 32 bytes | next to `C` | as `C` |
| `P`, the session share | 256 random bytes | browser only, inside the HttpOnly cookie | one per session |
| `S = UK XOR P` | 256 bytes | server: `data/secrets/sessions/<sha256(session id)>.json` | one per session |
| the server key | 32 random bytes | server: `server.key_file`, or else `data/secrets/server.key` (0600) | until rotated |

`encode(token)` is a 2-byte length, the token, then zero fill up to 8160 bytes. The fill is masked like the rest, so the record doesn't even show the token's length. A token can have up to **8158 characters**: room for personal access tokens (under 100) and for OAuth access tokens, which run to some thousand on some hosts. The cookie stays the same size, about 400 characters, however long the token is.

`W` is for logging in with the token that is already stored: with the token in hand it gives `UK`, so your other sessions go on. Without the whole token it gives nothing.

## How a request gets the token

1. Read the cookie, split it into the session id and `P`, load the session record named after `SHA-256(session id)`, and check its HMAC and timeouts.
2. `UK = S XOR P`.
3. Load `C` and `tag` for the account, check the record's HMAC, then check that `tag` matches `UK`. If it doesn't, the session belongs to an older token: no token.
4. Make `M` from `UK`, the server key and the record's salt; `token = decode(C XOR M)`. It is held only in memory and never logged.

## What an attacker learns

| Attacker gets | Learns the token? | Why |
|---|---|---|
| The server's disk: every `C`, `W`, `S`, tag and the server key | **No** | Each `S` is `UK` masked by a share only a browser has; making `M` takes `UK`, and opening `W` takes the token itself. Two records XORed cancel nothing useful: `S1 XOR S2 = P1 XOR P2`. |
| One cookie | **No** | Without `S` and `C` it is random bytes. (With a live session they can act as you until it ends, as with any session cookie.) |
| The data folder **and** a cookie | **No**, when the server key is [kept apart](#the-server-key); yes, when it is in the data folder | Without the server key, `M` can't be made. |
| The data folder, the server key **and** a cookie | Yes | Nothing is missing then. |
| The repository | **No** | Nothing derived from a token is ever in the repository. |
| A memory dump of the running server | Yes, for people active in the last 15 minutes | The token is in memory while it is used (see below). |
| The disk, and a good guess of the token | Only if all of it is guessable | The tag lets someone with the server key test a guess of the whole token. Host tokens hold 128 random bits or more, so guessing is not feasible. Knowing a part, such as the beginning of a JWT, gives nothing of the rest. |

## Logins at the host

Somebody who [logs in at the host](accounts-and-login.md#logging-in-at-the-host) brings no token that outlives the session, so each of these sessions has a record to itself, `data/secrets/grants/<sha256(session id)>.json`. It is made exactly as above, with the session's id in the place of the account's, and holds two tokens: the access token, and the refresh token that gets the next pair.

- **Renewal** writes the record again under the same `UK` with a new salt, so a new mask. It happens beside your requests, when the access token has less than five minutes left or the host refuses it, and once for all of a session's pages. Saving never waits for it. The background work of an open editor goes on for as long as the session does, and no longer.
- **The record goes with its session**, however that ends, and no other session can open it.
- **The client secret** is in a file you name, and is never copied, logged or sent anywhere but to the host.
- A copy of the data folder gives what it gives with pasted tokens: nothing, without a cookie. And what an old copy and an old cookie could give has usually ended: refresh tokens work once (GitHub, GitLab), and the editor has used them since.
- Should the server stop at the moment between the host's new tokens and writing them down, that login is over, and the person logs in again.

## Why it is made this way

- **Shares, not key halves.** Cutting a key into halves gives whoever holds one half a head start on the other. With XOR shares, either share alone is uniformly random and tells nothing about the key.
- **A mask from HKDF, not a homemade cipher.** Python's standard library has no AES. It does have HMAC-SHA256, and HKDF (RFC 5869) is the standard way to make as many bytes from a key as are needed. The cookie then only has to hold a key's share, not one as long as the token: browsers take no cookie over 4 KB.
- **One mask for the whole token.** OAuth tokens are often JWTs, and the first hundreds of bytes of those can be guessed (who issued it, for which application). Whoever guesses a part learns that part of the mask, and HKDF makes sure that this says nothing about the key or the rest of the mask.
- **The rules that keep it safe:** every session gets a fresh `P`; every token change gets a fresh `UK`; every record gets a fresh salt, so no mask is ever used twice; `UK` itself never masks any part of the token; every record has the same length.

## The server key

The [setup recipes](../operations/setting-up.md) make the server key in a place of its own. Without `key_file`, it is in the data folder, `data/secrets/server.key`. Anyone who copies the whole folder (a disk image, a snapshot, a backup tool of your own) then has the key as well. Kept somewhere else, such a copy is worth nothing, not even together with a cookie. To move it there on a server that runs already:

1. Stop the server.
2. Move the key out of the data folder, to a file only the server's user can read:

   ```sh
   sudo install -d -m 755 /etc/docs-editor
   sudo mv /srv/docs-editor/data/secrets/server.key /etc/docs-editor/server.key
   ```

3. Set `key_file = "/etc/docs-editor/server.key"` under `[server]`, and start the server. Nobody is logged out.

The file holds 32 random bytes, or the same as 64 hexadecimal digits (`openssl rand -hex 32`), so a secret manager can put it there too. The server never makes this file itself: when it is missing, it refuses to start, rather than log everybody out. Don't put it into the same backup as the data. It needs no backup at all: with a new key, everyone just logs in again.

The admin commands need to read it too, so run them as the server's user, as always.

## Integrity

Every record carries an HMAC-SHA256 under the server key over its contents, its account or session and a format version, with a label of its own per kind of record and length-prefixed parts. A record copied to another account, a session edited to change its role, or one flipped bit makes the record invalid. The token is also checked with the host again: at every background fetch for editors, and at most once per fetch interval for viewers.

## Background work

Fetches and backup pushes run on a timer, outside any request, so they can't rebuild the token from a cookie. Instead, each request of an editor keeps the rebuilt token in memory for 15 minutes, renewed by every further request and by the open editor's keep-alive. Background work uses only that copy; when it is older than 15 minutes it is dropped within seconds, whether anything asked for it or not, and the work waits until you are back. The token of someone who doesn't finish registering goes after 10 minutes in the same way. The copy is also dropped at once at logout, on a new token, when you are removed, and when the host rejects the token.

## Lifecycle

- **Logout** deletes that session's `S` and clears the cookie.
- **The account's last session** takes the stored token along: when you log out everywhere you were logged in, or the last session runs out or is ended by an administrator, `C` is deleted too (within five minutes of a session running out). The next login brings the token again, under a new `UK`, so old copies of a cookie and its `S` don't open it. The login page then reminds you that **the token itself still works on the host**: the editor can't revoke it, so delete it there if you no longer need it.
- **Logging in again in the same browser** ends the session it had.
- **A new token for the same account** gets a new `C` and `UK`; the sessions with the old one end. Your working copy, draft and settings are kept.
- **A token the host refuses** (revoked or expired), or access taken away on the host, deletes `C` and the sessions' `S` at the next check. The working copy, draft and settings are kept for a login with a new token.
- **Removing a user** deletes `C` and every `S`, along with logins, working copy and settings.
- **A server restart** changes nothing: the cookie's `P` and the stored `S` and `C` rebuild the token.
- **Records of older versions**, for tokens up to 254 characters, go on working: nobody is logged out by the update, and the next login with the token writes a new one. An older version of the editor can't read the new ones: after going back to it, everyone logs in again.
- **Rotating the server key** (deleting `data/secrets/server.key`, or putting a new one in `key_file`) makes every stored token and session invalid, so everyone logs in again. It protects nothing that was copied **together with the old key**: after a suspected compromise, people have to revoke their tokens on the host as well.

## Known limits

- The masking is made from HKDF and HMAC-SHA256, which are standards, but together they are not a standard cipher such as AES-GCM, which Python's standard library doesn't have. Reviews against OWASP ASVS (11.3.2) or FIPS will note that.
- It is only as safe as cookie and TLS handling. Someone holding a live cookie can act as you until the session ends (after 7 days at most), but can't publish once your last login is more than 72 hours ago. The cookie is HttpOnly, SameSite=Strict and, over HTTPS, `Secure` with the `__Host-` prefix.
- The token sits in the server's memory while in use, and Python can't reliably wipe strings.
- **Upgrade path:** if a cryptography package is allowed later, the token can be encrypted with AES-GCM under a key derived from `UK` and the server key, keeping the same shares and lifecycle. Records carry a version, so old ones can be read once and rewritten.

The worked example and the test vectors are in the source, `app/docs/security/token-store.md`.
