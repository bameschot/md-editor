---
order: 1
tags: [security]
---
# Accounts and login

## How people log in

| Mode | Login | Who they are |
|---|---|---|
| Local | the link printed at start, valid once, for one minute | you; nobody else can log in |
| Git host | [logging in at the host](#logging-in-at-the-host), or a token of their own for it: GitHub, GitLab, Gitea/Forgejo or Azure DevOps | the account the host names, by its immutable id |
| Server-hosted repository | an access key, or their account name and their own secret | the account they registered |

### On a token host

1. You paste a token. The login page links to the place where your host makes them, filled in as far as the host allows. An administrator can ask for [tokens that expire soon enough, and refuse classic ones](#which-tokens-are-taken). The server asks the host who owns it (a stable account id, never the login name, which can be renamed and claimed by someone else) and what it may do on this repository.
2. Write access makes you an editor, read access a viewer. No access: no login.
3. **The first time**, an editor is asked for a display name and the email their commits will carry (the host's no-reply address is suggested where it has one). The server then adds a record to `.docs-editor/users.json` on `main`, committed with your own token. When `main` is protected, it goes through a pull request your token opens and merges; if that needs a review, you can log in once it is merged.
4. The name and the address must not be another editor's here: they are all that git says about who wrote something. Capitals and spaces make no difference. Two people with the same name add something that tells them apart, like a team.
5. Viewers get no record: they are known only for the length of their session.

### Logging in at the host

When the administrator has [set it up](../operations/login-at-the-host.md), the login page has a button, **Log in with GitHub** (or with GitLab; **Sign in with Microsoft** for Azure DevOps; for Gitea and Forgejo it names your host's address). You sign in at the host, with the company's single sign-on where there is one, and come back logged in. From there on it is as above: the same account, the same role, the same first registration.

- It is OAuth 2.0's authorization code flow with PKCE (S256) and a client secret. The code in the address works once, only together with a proof that stays with the browser that started, and only for ten minutes.
- Each login gets **tokens of its own**, which reach what you and the app may both reach. They end after one to eight hours, and the server renews them while you are logged in, beside your work: when the host can't be reached, you go on writing. Logging in on a second device leaves the first alone.
- When the host won't renew a login (you were disabled, or the app was revoked), that session ends, and only that one.
- **Logging out** deletes the tokens here, and tells GitHub and GitLab to forget them. You stay signed in at the host in that browser: on a shared computer, sign out there too. They are also told to forget a login that leads to nothing here: one without access, of another person than the page is for, or never registered.

An administrator can allow only this: `methods = ["oauth"]`.

### Where you come out

After the login you are on the page whose address you opened. Other tabs that wait for a login go on by themselves once you are logged in. Logging out yourself first saves what is open in any tab, asks before it deletes a change the server doesn't have, and then closes your pages in every tab. If the server can't be reached, it says that you are **still logged in**: on a shared computer, don't leave before it worked.

**When your session ends while a page is open**, the page stays. A window over it asks you to log in, and blurs what is behind it. What you typed is kept, in this browser if the server didn't get it yet, and sent as soon as you are back. Only you can go on with that page: the server refuses anybody else's login there. They choose *Log in as someone else*; GitHub and Microsoft then ask which account it is to be. The window also comes up, within a minute, when the login was ended on another device or by an administrator.

**Ten minutes before it ends**, a small message says so, with a button to go on without a break.

### When you have no access

The host may know you and still not show you the repository. The page then says which account you came with and what you can do: switch to another account (GitHub and Microsoft ask which one; at the other hosts, sign out there first), sign in to your organisation where GitHub asks for its single sign-on, or copy a ready-made request for whoever manages the repository.

People who can read but not edit see **Read only** where others have the Edit button. It explains why, and has such a request too.

### Which tokens are taken

A token is worth stealing for as long as it works, and for everything it reaches. Where the host says so, the login page warns about a token without an expiry date (GitHub, GitLab), one of GitHub's classic tokens, and rights the editor never needs. An administrator can refuse them instead:

```toml
[upstream]
token_max_days = 90       # GitHub and GitLab: only tokens that expire within 90 days
classic_tokens = false    # GitHub: fine-grained tokens only
```

Gitea, Forgejo and Azure DevOps don't tell the server when a token expires. There, set the longest lifetime on the host where it offers that.

### On a server-hosted repository

Registering needs an invite code from an administrator (`python3 -m app admin … invite`), unless `open_registration` is on. You then choose how you log in:

- **An access key the server makes for you.** 256 random bits, shown once. The server keeps only its SHA-256, which is enough for a key that can't be guessed. Store it in a password manager.
- **A secret of your own**, at least 16 characters. It is stored only as an scrypt hash with a salt of its own, because a chosen secret can be guessable. You log in with your account name and the secret, so a login costs exactly one scrypt check.

The name and email address must not be those of another editor, as [on a git host](#on-a-token-host). The server can't check that an address is really yours, so give invite codes only to people you know.

Everyone on a server-hosted repository is an editor.

## The users file

`.docs-editor/users.json` on `main` lists the registered editors:

```json
{
  "version": 1,
  "note": "Users of the docs editor. Removing a record removes that user from the editor.",
  "users": [
    {"host": "github", "id": "1234567", "login": "ann", "name": "Ann Example",
     "email": "1234567+ann@users.noreply.github.com", "registered": 1798012800}
  ]
}
```

- It holds no token, no hash of a token and no fingerprint: nothing derived from a credential is ever in the repository.
- The server trusts only the copy on the upstream `main`, never one in somebody's working copy.
- `.docs-editor/` is left out of the site, search, the editor and exports.
- One account id can have only one record and one stored token.

## Removing someone

Delete their record from `.docs-editor/users.json` on `main`, or run `python3 -m app admin … remove-user <account>`. At the next fetch the server removes everything it holds for them: sessions, the stored token, logins and their working copy. Their unpublished work survives only as their backed-up draft branch on the host, if any.

A users file that can't be read removes nobody. When it is not valid JSON, is gone from `main`, or has a record without a valid `host` and `id`, the server keeps everyone and writes an error to its log. When the file as a whole can't be read, nobody can log in or register until a maintainer repairs it; people who are logged in go on working. To remove someone meanwhile, use `remove-user`.

On a token host, the host is asked again: for editors at every background fetch (every `fetch_interval` while the editor is open), for viewers at most once per `fetch_interval` and login when they read. When the host refuses the token (revoked or expired), the sessions that use it end and it is deleted here. When the access is gone, every session of the account ends. The working copy, draft branch and settings stay for the next login with a new token. A host that can't be reached ends nothing.

## Sessions

- A login starts a session with a 256-bit random id, in a cookie that page scripts can't read (`HttpOnly`), that other sites can't send (`SameSite=Strict`) and, over HTTPS, that only this exact host gets (`Secure`, `__Host-` prefix).
- The disk holds only the SHA-256 of a session id, so a copy of the sessions folder can't be used to log in.
- A session ends after 24 hours unused (typing, clicking and scrolling count as use; a page that only stands open doesn't) or 7 days in total (`session_idle_hours`, `session_max_days`), at logout, when you log in again in the same browser, when the account gets a new token, when the host no longer accepts the token or the access, and when the person is removed.
- **Publishing needs a recent login.** When the last one is more than 72 hours ago (`publish_login_hours`), the editor asks for your token, key or secret first, in the page, or opens the host's login in a window; nothing you typed is lost. That window protects against a stolen cookie, not against somebody who sits at your open browser: Microsoft is asked to check your password or second factor again, but the other hosts may send you straight back while you are signed in there. Lock your screen. So someone who gets hold of a cookie can't change what everyone reads for long. Editing, and the backup of your draft, go on without it.
- **Your account menu** (your initials, at the top right of every page) says until when you are logged in and lists your devices, each with a button to log it out. The server keeps only a name such as "Firefox on Windows" for a device, not what the browser sent.
- **Log out on all devices**, in the same menu, ends every session of yours at once. Use it when a laptop is lost. Logging out *one* other device deletes its tokens here. Only GitHub and GitLab can be told about a logout, and only by the device itself or by logging out everywhere.
- When an account's last session ends, its stored token is deleted as well. See [How tokens are kept](token-store.md#lifecycle).
- Each account can have 20 sessions; a new one ends the one used longest ago.
- **Admin commands** list sessions and end them: see [Admin commands](../reference/admin-commands.md).

## A new token

A new token for the same account replaces the stored one; the sessions with the old one end, so other devices log in again. Logins at the host each have their own tokens, and go on. The working copy, draft branch and settings belong to the account and are kept. See [How tokens are kept](token-store.md#lifecycle).
