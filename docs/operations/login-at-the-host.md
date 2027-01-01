---
order: 5
tags: [operations, security]
---
# Log in at the git host

Instead of making and pasting a token, people can press **Log in with GitHub** (or Microsoft, GitLab, Gitea / Forgejo). They sign in at the host itself, with whatever it asks for: a password, a second factor, or the company's single sign-on. The docs editor never sees any of that. It gets a token for that one login, and renews it by itself.

You set this up once: register the docs editor at the host, which gives you a client id and a client secret, and put both into the configuration.

| Host | What you register | Who can |
|---|---|---|
| [GitHub](#github) | a GitHub App, installed on the one repository | an owner of the organisation (or you, for a repository of your own) |
| [Azure DevOps](#azure-devops-with-single-sign-on) | an app in the company's Microsoft Entra ID | somebody who may register apps there; often an administrator has to approve its permissions |
| [GitLab](#gitlab) | an application | anyone, for a group: its owner |
| [Gitea, Forgejo](#gitea-and-forgejo) | an OAuth2 application | anyone, for an organisation: its owner |

Azure DevOps **Server** (on your own machines) has no Entra ID. People log in with [tokens](../git/hosts.md#tokens-each-host-needs) there.

## The configuration

```toml
[login]
client_id = "Iv23liExample"
client_secret_file = "/etc/docs-editor/client-secret"
# client_secret_expires = "2028-12-31"   # the server warns you from 30 days before
# tenant = "contoso.onmicrosoft.com"     # Azure DevOps only: your tenant's id or domain
# methods = ["oauth"]                    # no tokens any more: the button only
```

- **The secret** goes into a file of its own, readable by the server's user only. The server reads it each time it is needed, so a new secret counts at once:

  ```sh
  sudo install -d -m 755 /etc/docs-editor
  sudo install -m 400 -o docs-editor /dev/stdin /etc/docs-editor/client-secret   # paste it, Enter, Ctrl-D
  ```

- **The redirect address** is where the host sends people back to: `https://docs.example.com/login/callback`, with the name from `public_hosts`. With several names, register each one. `check-config` prints them:

  ```sh
  sudo -u docs-editor python3.14 -m app check-config -c /srv/docs-editor/docs-editor.toml
  ```

- **Tokens go on working** beside the button unless you set `methods = ["oauth"]`. Try the button first, then decide. Somebody logged in with a token stays logged in until that session ends, after `session_max_days` at most, or at once with `admin end-sessions`.

Somebody who used a token before finds all their work again: the account is the one the host knows, however they log in.

In a container, mount the file as `/config/client-secret`, readable by user 10001, as `compose.yaml` shows.

## GitHub

1. In the organisation's **Settings → Developer settings → GitHub Apps**, choose **New GitHub App**. For a repository of your own, it is in your own settings.
2. Fill in:
   - **Callback URL:** the redirect address above.
   - **Expire user authorization tokens:** leave it on, where there is a choice.
   - **Webhook → Active:** off. The editor uses none.
   - **Repository permissions:** *Contents* read and write, *Pull requests* read and write. (*Metadata* read comes with them.)
   - **Account permissions:** none.
   - **Where can this GitHub App be installed:** only on this account.
3. Create it. Copy the **Client ID** (not the App ID), and **Generate a new client secret**.
4. **Install App**, on your organisation: **Only select repositories**, and choose the documentation's.

The app needs no private key. It does nothing by itself: what somebody does in the editor happens as that person, and can reach only what both the person and the app can reach. That is the gain over a token, which often reaches far more.

**Single sign-on (SAML) on an organisation at github.com.** GitHub hides the organisation's repositories from somebody without a current single sign-on session there. The login page then says so, with a link to the organisation's sign-in; after that, logging in works.

**GitHub Enterprise Server** works the same, with `url` and `api` [as before](../git/hosts.md#self-hosted-hosts).

If you use an older app that was set not to expire its tokens, add `scope = "offline_access"` under `[login]`: on github.com the logins here then get tokens that end and are renewed.

## Azure DevOps, with single sign-on

People sign in with their work account in Microsoft Entra ID, so the company's rules hold: multi-factor authentication, which devices, from where.

It needs an Azure DevOps organisation that is connected to your Entra ID tenant (**Organization settings → Microsoft Entra**). Personal Microsoft accounts can't log in this way; they use a token.

1. In the **Microsoft Entra admin center → App registrations → New registration**:
   - **Supported account types:** accounts in this organizational directory only.
   - **Redirect URI:** platform **Web**, and the redirect address above.
2. From **Overview**, copy the **Application (client) ID** and the **Directory (tenant) ID**.
3. **API permissions → Add a permission → Azure DevOps → Delegated permissions.** Choose `vso.code_write` (code, read and write, with pull requests) and `vso.profile` (who is logging in). Where only `user_impersonation` is offered, take that: it allows everything in Azure DevOps that the person may do.
4. **Grant admin consent** for your tenant, so that nobody is asked. Many companies let nobody but an administrator agree.
5. **Certificates & secrets → New client secret.** Copy its **Value** (not the Secret ID), and note when it ends. Microsoft makes none without an end.

```toml
[upstream]
kind = "azure"
url = "https://dev.azure.com/contoso/Docs/_git/handbook"

[login]
client_id = "11111111-2222-3333-4444-555555555555"
tenant = "66666666-7777-8888-9999-000000000000"
client_secret_file = "/etc/docs-editor/client-secret"
client_secret_expires = "2028-12-31"
```

Set `client_secret_expires`: when the secret ends, nobody can log in, and logins can't be renewed. The server warns in its log from 30 days before, at the start and once a day.

The server must be able to reach `login.microsoftonline.com`, besides `dev.azure.com` and `app.vssps.visualstudio.com`.

### Try it before you announce it

The docs editor's tests run against a simulated Microsoft. These are the things only your own tenant can show, in this order:

1. **Log in** as somebody who may push. The page names them, and they are an editor.
2. **The same person with a token** of theirs, if you allow both: they find the same account and the same drafts.
3. **Somebody who may only read** becomes a viewer, and somebody without access is turned away.
4. **Save a page and wait two minutes.** Their `docs/…` branch appears in Azure DevOps: `git push` works with the login.
5. **Publish.** A pull request is opened and completed in their name, or your branch policy's reason is shown.
6. **Leave the editor open for two hours,** then save and publish once more. The first token has ended by then, so the login was renewed.
7. **Publish after `publish_login_hours`** (set it to `1` for the trial): a Microsoft window asks for the password or second factor again, and the page underneath keeps what you typed.
8. **Disable a test account** in Entra ID. Its session ends at the next renewal or fetch.

If step 1 says that the repository's host doesn't accept the login, or that Azure DevOps doesn't let the app ask whether you may push, the permissions are missing something: try `user_impersonation` in step 3 above.

## GitLab

In the group's **Settings → Applications** (or your own, under **Preferences → Applications**), add one with the redirect address, **Confidential** on, and the scopes `api` and `write_repository`. The Application ID is the client id.

## Gitea and Forgejo

In the organisation's **Settings → Applications** (or your own), create an **OAuth2 application** with the redirect address and **Confidential client** on. Forgejo, and older versions of Gitea, give such a login all of the person's rights, whatever is asked for. If that is too much, have people use [tokens with the two rights](../git/hosts.md#tokens-each-host-needs) instead: `methods = ["token"]`.

## Someone leaves, or a secret leaks

- **Access taken away at the host** ends their sessions at the next check, as with a token.
- **The client secret leaked:** make a new one at the host, put it into the file, and delete the old one at the host. Nobody is logged out. The secret alone opens no account: it also takes a person's login.
- **All logins at once:** `admin end-sessions` for each account here; at the host, revoke the app's user tokens (GitHub) or the person's sessions (Entra ID).

[When something is wrong](troubleshooting.md#they-cant-log-in) lists what the login page may say. How the logins are kept is in [How tokens are kept](../security/token-store.md#logins-at-the-host).
