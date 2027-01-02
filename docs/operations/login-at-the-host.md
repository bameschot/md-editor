---
order: 3
tags: [operations, security]
---
# Log in at the git host

Instead of making and pasting a token, people can press a button with the host's logo: **Log in with GitHub**, **Log in with GitLab**, **Sign in with Microsoft** (for Azure DevOps), or for Gitea and Forgejo **Log in with** and the host's address. They sign in at the host itself, with whatever it asks for: a password, a second factor, or the company's single sign-on. The docs editor never sees any of that. It gets a token for that one login, and renews it by itself.

You set this up once: register the docs editor at the host, which gives you a client id and a client secret, and put both into the configuration. How to keep it running is [further down](#managing-it).

| Host | What you register | Who can |
|---|---|---|
| [GitHub](#github) | a GitHub App, installed on the one repository | an owner of the organisation (or you, for a repository of your own) |
| [Azure DevOps](#azure-devops-with-single-sign-on) | an app in the company's Microsoft Entra ID | somebody who may register apps there; often an administrator has to approve its permissions |
| [GitLab](#gitlab) | an application | anyone, for a group: its owner |
| [Gitea, Forgejo](#gitea-and-forgejo) | an OAuth2 application | anyone, for an organisation: its owner |

[Connect the repository](connect-your-git-host.md) first. This page is only about the button.

## The steps

1. Run `check-config`, or look below, for the **redirect address** to register.
2. **Register** the docs editor at your host: [GitHub](#github), [Azure DevOps](#azure-devops-with-single-sign-on), [GitLab](#gitlab), or [Gitea and Forgejo](#gitea-and-forgejo). You get a client id and a client secret.
3. Put [the secret into a file](#the-secrets-file), and add [the settings](#the-settings).
4. `check-config` again, then restart the server.
5. Press the button yourself, and [try what matters](#try-it-before-you-announce-it). Tokens go on working meanwhile.
6. Tell people. When everybody uses the button, [turn tokens off](#take-no-tokens-any-more), if you like.

### The redirect address

It is where the host sends people back to: the address they open, followed by `/login/callback`, for example `https://docs.example.com/login/callback`. It has to match letter for letter.

- With several names in `public_hosts`, register each one.
- Use the port people see in their address bar, if any. When port 443 is passed on to the server's own 8443 (Docker, a firewall, a proxy), the address has no port.
- If the host asks for a logo, use `app/web/icon.png` from the source. People see it on the host's page that asks for their permission, and recognise where they came from.
- Register each docs editor server by itself, with a secret of its own. Then "Log out on all devices" in one doesn't reach the others, and one leaked secret is one server's.

### The secret's file

On Linux, in a folder of its own beside the server key, readable by the server's user only:

```sh
sudo install -d -m 755 /etc/docs-editor
sudo install -m 400 -o docs-editor /dev/stdin /etc/docs-editor/client-secret   # paste it, Enter, Ctrl-D
```

The secret is never in the configuration itself, in the log, in the data folder or in a backup of it.

**Docker:** put it into `client-secret` beside `compose.yaml` (`sudo chown 10001 client-secret && sudo chmod 400 client-secret`), take the `#` off its line under `volumes:`, and set `client_secret_file = "/config/client-secret"`.

**Kubernetes:** keep it in a Secret, mounted next to the configuration:

```yaml
# kubectl create secret generic docs-editor-login --from-file=client-secret
          volumeMounts:
            - {name: login, mountPath: /login, readOnly: true}
      volumes:
        - name: login
          secret: {secretName: docs-editor-login, defaultMode: 0440}   # with client_secret_file = "/login/client-secret"
```

The server then says at each start that others can read the file: that is group 10001, the pod's own.

### The settings

```toml
[login]
client_id = "Iv23liExample"
client_secret_file = "/etc/docs-editor/client-secret"
client_secret_expires = "2028-12-31"     # if the host gives it an end
# tenant = "contoso.onmicrosoft.com"     # Azure DevOps only: your tenant's id or domain
# methods = ["oauth"]                    # no tokens any more: the button only
```

[Configuration](../reference/configuration.md#login) has each of them. Check them as the server's user, who has to be able to read the secret, and restart:

```sh
sudo -u docs-editor python3.14 -m app check-config -c /srv/docs-editor/docs-editor.toml
sudo systemctl restart docs-editor
```

`check-config` can't tell whether the host knows this id and secret: only logging in does. Nobody is logged out by the restart. Somebody who used a token before finds all their work again with the button: the account is the one the host knows, however they log in.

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

**Single sign-on (SAML) on an organisation at github.com.** GitHub hides the organisation's repositories from somebody without a current single sign-on session there. The page after the login then has a link to the organisation's sign-in; after that, logging in works.

**GitHub Enterprise Server** works the same, with its own address in `url`.

If you use an older app that was set not to expire its tokens, add `scope = "offline_access"` under `[login]`: on github.com the logins here then get tokens that end and are renewed.

## Azure DevOps, with single sign-on

People sign in with their work account in Microsoft Entra ID, so the company's rules hold: multi-factor authentication, which devices, from where.

It needs an Azure DevOps organisation that is connected to your Entra ID tenant (**Organization settings → Microsoft Entra**). Personal Microsoft accounts can't log in this way; they use a token.

1. In the **Microsoft Entra admin center → App registrations → New registration**:
   - **Supported account types:** accounts in this organizational directory only.
   - **Redirect URI:** platform **Web**, and the redirect address above.
2. From **Overview**, copy the **Application (client) ID** and the **Directory (tenant) ID**.
3. **API permissions → Add a permission → Azure DevOps → Delegated permissions.** Choose `vso.code_write` (code, read and write, with pull requests), `vso.profile` (who is logging in) and `vso.project` (projects and teams, read: who can be asked for a review). Where only `user_impersonation` is offered, take that: it allows everything in Azure DevOps that the person may do.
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

Do set `client_secret_expires`: [this is why](#before-the-client-secret-ends).

The server must be able to reach `login.microsoftonline.com`, besides `dev.azure.com`.

**An app you set up earlier** may lack `vso.project`. Add it in step 3 and repeat step 4. People have it once their login is renewed, within an hour and a half, or when they log in again. Until then, somebody who asks for a review only finds those who took part in recent pull requests or logged in here.

## GitLab

In the group's **Settings → Applications** (or your own, under **Preferences → Applications**), add one with the redirect address, **Confidential** on, and the scopes `api` and `write_repository`. The Application ID is the client id.

## Gitea and Forgejo

In the organisation's **Settings → Applications** (or your own), create an **OAuth2 application** with the redirect address and **Confidential client** on. Forgejo, and older versions of Gitea, give such a login all of the person's rights, whatever is asked for. If that is too much, have people use [tokens with the two rights](../git/hosts.md#tokens-each-host-needs) instead, and leave `[login]` out.

## Your own name on the login page

People trust a login page that looks like yours. Put the docs' name, a line of text, your logo and a link to help into the configuration:

```toml
[site]
title = "Acme Handbook"
text = "How we work at Acme"
logo = "logo.png"                    # beside this file; PNG, JPEG, WebP, AVIF or GIF
help = "mailto:docs@example.com"     # or an https address
```

All four are optional; the limits are in [the configuration](../reference/configuration.md#site). They work with every way of logging in.

> [!NOTE]
> Everybody who can open the login page can also find out **which repository it is for**: its host, its owner and its name. People need them to log in and to ask for access, so your own title and text only keep them off the first page. Nothing from inside the repository is shown before the login. If the name alone should stay unknown, let only your own network reach the server: see [HTTPS, proxies and networks](https-and-networks.md#only-on-a-private-network).

## Try it before you announce it

These are the things only your own host can show. With Microsoft Entra ID, go through all of them: the docs editor's tests run against a simulated one.

1. **Log in** as somebody who may push. They are an editor, under their own name.
2. **The same person with a token** of theirs, if you allow both: they find the same account and the same drafts.
3. **Somebody who may only read** becomes a viewer, and somebody without access sees a page that says what they can do.
4. **Save a page, commit, and wait two minutes.** Their `docs/…` branch appears on the host: `git push` works with the login.
5. **Publish.** A pull request is opened and merged in their name, or the reason of your branch's rules is shown.
6. **Leave the editor open until the first token has ended** (an hour and a half with Microsoft, an hour with Gitea, two hours with GitLab, eight hours with GitHub), then save and publish once more. The login was renewed by then.
7. **Publish with an old login:** set `publish_login_hours = 1` for the trial, and wait an hour. A window opens for the login, and the page underneath keeps what you typed. Microsoft asks for the password or second factor again.
8. **Disable a test account** at the host. Its session ends when its token is next renewed, or at the next fetch.

If Azure DevOps lets somebody in and then says that it doesn't accept the login, or doesn't let the app ask whether they may push, a permission is missing: add `user_impersonation` in step 3 of its setup.

## Managing it

In this part, `admin` stands for the command [on your kind of server](day-to-day.md).

### Before the client secret ends

Microsoft's secrets always have an end, two years at most; the others' may have none. When it comes, nobody can log in with the button, and nobody's login can be renewed: within hours, everybody is cut off from the host. (What they type is still saved.) So set `client_secret_expires`. From 30 days before, these tell you:

- `admin check`, and with it [the message you get](../security/backups-and-alerts.md#6-a-message-when-something-is-wrong);
- [the dashboard](../reference/dashboard.md);
- the log, at each start and once a day, and `check-config`.

To replace it, without anybody noticing:

1. Make a second secret at the host. The old one still works.
2. Write it into the file, as [above](#the-secrets-file). It counts at once, without a restart. In Docker, write into the same file rather than replace it (`sudo tee client-secret`), or restart the container.
3. Log in once, to see that it works.
4. Delete the old one at the host.
5. Put the new end into `client_secret_expires`, and restart at a quiet moment.

Do the same at once when the secret may have leaked. By itself it opens no account: it takes a person's login as well.

### Who is logged in, and how

`admin sessions` lists every login; the last column says `via host` or `via token`. `admin end-session <id>` ends one, `admin end-sessions <account>` all of one person's. The tokens the server had for them are deleted with them.

| You want | Do |
|---|---|
| One person out, now | take their access away at the host, then `admin end-sessions <account>` |
| One lost laptop out | the person uses **Log out on all devices**; or `admin end-sessions <account>` |
| Everybody out | replace [the server key](../security/token-store.md#the-server-key) |
| The host to forget the logins too | GitHub: in the app's settings, revoke all user tokens; one person: their **Settings → Applications → Authorized GitHub Apps**. Entra ID: the user's **Revoke sessions**. GitLab, Gitea: the person's **Applications** page |

Ended by an administrator, a login's tokens are deleted here, but the host isn't told, because only the person's own browser can open them. They are of no use to anybody then. Logging out in the editor does tell GitHub and GitLab.

### Take no tokens any more

Set `methods = ["oauth"]` and restart. Sessions that began with a token go on until they end by themselves, after `session_max_days` at most. To end them now:

```sh
cd /srv/docs-editor/app-src
admin() { sudo -u docs-editor python3.14 -m app admin -c /srv/docs-editor/docs-editor.toml "$@"; }
admin sessions | grep "via token$" | cut -f1 | while read -r id; do admin end-session "$id" </dev/null; done
```

`admin remove-user` and `admin users` still take a token in `DE_ADMIN_TOKEN`: that is for you, not for a login.

### Going back to tokens

Take `[login]` out and restart. Logins at the host go on until their token ends, some hours at most; then people log in with a token. Nothing of their work is touched.

### Another registration, another host

With a new `client_id`, logins from before can't be renewed: everybody logs in once more within hours. For another repository or host, follow [Changing where the repository lives](day-to-day.md#changing-where-the-repository-lives), and register there anew.

### What the log says

All of it is in the security part of the log (`docs-editor.audit`), except the two marked. None of it holds a token, a code or a secret.

| Line | Means |
|---|---|
| `login at GitHub: github-1234567 (editor) from 203.0.113.9` | somebody logged in |
| `login at GitHub refused (403) from …` | the host knows them, but they have no access |
| `login at GitHub refused by the host (access_denied) from …` | they pressed Cancel, or the host has a rule against it |
| `a login at the host is over, GitHub doesn't renew it …` | disabled, revoked, or unused for months: that session ended |
| `… could not be renewed: could not reach the host` (`docs-editor`) | tried again after half a minute; work goes on |
| `… refuses this server's own registration` (`docs-editor`, error) | client id, secret or redirect address are wrong: **nobody can log in until you mend it.** Said every five minutes at most |

A reverse proxy's log does show the address `/login/callback?code=…`. The code in it has been used by then, and is worth nothing without the secret and the browser that began.

### Backups, moving, shutting down

- [Backups](../security/backups-and-alerts.md) hold no logins, no tokens and no client secret. After putting one back, people log in once more. Keep the secret where you keep the server key, or make a new one at the host.
- On another machine, copy the secret's file too. With another address, register the new redirect address first, and remove the old one afterwards.
- When you shut the server down, delete its registration at the host. That ends everything it was ever given.

[When something is wrong](troubleshooting.md#they-cant-log-in) lists what the login page may say. How the logins are kept is in [How tokens are kept](../security/token-store.md#logins-at-the-host).
