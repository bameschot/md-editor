"""Logging in at the git host (OAuth 2.0 authorization code flow with PKCE), in place of a pasted token.

    page       POST /api/login/oauth          → the host's address to go to, and a flow cookie
    browser    signs in at the host (with the company's single sign-on, where the host has it)
    host       GET /login/callback?code&state → the code is swapped for tokens, and a session starts
    page       /login/done, which asks POST /api/login/oauth/result how it went

The flow cookie ties the way back to the browser that set out: it holds the `state` and the PKCE
verifier, signed, for ten minutes. It has to be SameSite=Lax, since the host sends the browser back
here; the session's cookie stays Strict. Nothing about a login is kept in memory or in an address.

What the host gives is a Grant: an access token that works for an hour (Microsoft, Gitea) to eight
(GitHub), and a refresh token for a new pair. Auth keeps one per session and renews it in time.

GitHub, Azure DevOps (Microsoft Entra ID), GitLab, and Gitea or Forgejo. Python's standard library only.
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets
from dataclasses import dataclass
from urllib.parse import quote, urlencode, urlsplit

from . import util
from .hosts import Bearer, HostError, _json, _text, http_form, http_send, web_root
from .tokenstore import MAX_TOKEN, mac

log = logging.getLogger("docs-editor")

FLOW_TTL = 600  # seconds to sign in at the host
SETUP_TOLD = 300  # seconds between complaints in the log about the same wrong registration
SECRET_SOON = 30 * 86400  # how long before its end the client secret is warned about
AZURE_DEVOPS = "499b84ac-1321-427f-aa17-267ca6975798"  # Azure DevOps in every Entra tenant
# What a token endpoint answers when the login itself is over (RFC 6749, 5.2; GitHub's and Microsoft's own).
OVER = {"invalid_grant", "bad_refresh_token", "bad_verification_code", "interaction_required", "login_required", "consent_required"}
# And when the registration of this server is wrong: only its administrator can do something about it.
SETUP = {"invalid_client", "incorrect_client_credentials", "unauthorized_client", "redirect_uri_mismatch", "invalid_scope"}


class Refused(Exception):
    """The host gives no token any more for this code or refresh token: log in again."""


@dataclass
class Grant:
    access: Bearer
    refresh: str = ""  # "": there is none, and the login ends with the access token
    expires: int | None = None  # None: the host set no end
    redirect: str = ""  # the address it was made for (GitLab wants it again)

    def lasts(self, seconds: int) -> bool:
        """Whether the access token works for more than this many seconds from now, as far as is known."""
        return self.expires is None or self.expires - util.now() > seconds

    def to_text(self) -> str:
        return json.dumps({"a": self.access, "r": self.refresh, "e": self.expires, "u": self.redirect}, separators=(",", ":"))

    @classmethod
    def from_text(cls, text: str) -> "Grant":
        d = json.loads(text)
        return cls(Bearer(d["a"]), d["r"], d["e"], d["u"])


def read_secret(path: str) -> str:
    """login.client_secret_file, read for each use: a new secret counts without a restart."""
    try:
        with open(path, encoding="ascii") as f:
            secret = f.read(5000).strip()
    except (OSError, ValueError) as e:
        raise HostError(f"login.client_secret_file: cannot read {path}: {getattr(e, 'strerror', None) or 'it is not plain text'}") from None
    if not secret or len(secret) > 2000 or not all("!" <= c <= "~" for c in secret):
        raise HostError(f"login.client_secret_file: {path} must hold the client secret, on one line")
    return secret


def secret_ends(cfg) -> str:
    """A warning when login.client_secret_expires is near or over, else ""."""
    if not cfg.client_secret_expires:
        return ""
    left = util.day(cfg.client_secret_expires) - util.now()
    if left > SECRET_SOON:
        return ""
    when = f"ends on {cfg.client_secret_expires}" if left > 0 else f"ended on {cfg.client_secret_expires}"
    return f"the client secret for logins {when}: make a new one at the host and put it into {cfg.client_secret_file} (and its end into login.client_secret_expires). Without it nobody can log in"


class Provider:
    """Where a host has its two OAuth addresses, and what it is asked for."""

    label = ""
    can_switch = False  # whether the host can be told to ask which account it is to be
    SCOPE = ""
    AUTHORIZE = TOKEN = ""  # paths below `web`

    def __init__(self, cfg, form=http_form, send=http_send):
        self.cfg, self.form, self.send = cfg, form, send
        self.web = web_root(cfg.api_url, cfg.upstream_url)
        self.scope = cfg.login_scope or self.SCOPE
        self._told = 0  # when the log last had that the registration is wrong

    def authorize_url(self, redirect: str, state: str, verifier: str, ask: str = "") -> str:
        """Where the browser goes. `ask`, of somebody signed in there already: "login", to log in all the
        same, or "account", which account it is to be. Not every host can."""
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        q = {"client_id": self.cfg.client_id, "response_type": "code", "redirect_uri": redirect, "state": state,
             "code_challenge": challenge, "code_challenge_method": "S256"}
        if self.scope:
            q["scope"] = self.scope
        return f"{self.web}{self.AUTHORIZE}?{urlencode({**q, **self.prompt(ask)}, quote_via=quote)}"

    def prompt(self, ask: str) -> dict:
        return {}

    def exchange(self, code: str, verifier: str, redirect: str) -> Grant:
        return self._token({"grant_type": "authorization_code", "code": code, "code_verifier": verifier, "redirect_uri": redirect}, redirect)

    def renew(self, g: Grant) -> Grant:
        """A new grant for an old one, whose tokens may stop working at that moment."""
        new = self._token({"grant_type": "refresh_token", "refresh_token": g.refresh, "redirect_uri": g.redirect}, g.redirect)
        new.refresh = new.refresh or g.refresh  # a host may leave it out when it goes on (RFC 6749, 6)
        return new

    def _token(self, fields: dict, redirect: str) -> Grant:
        fields = {"client_id": self.cfg.client_id, "client_secret": read_secret(self.cfg.client_secret_file), **fields}
        asked = util.now()
        status, _, body = self.form(self.web + self.TOKEN, {"Accept": "application/json"}, fields)
        try:
            d = _json(body)
        except HostError:
            d = None
        if not isinstance(d, dict):
            raise HostError(f"{self.label}'s login answered {status} without an answer that can be read")
        error = _text(d.get("error"))
        if error or status != 200:  # GitHub sends errors with status 200
            said = _text((d.get("error_description") or error or "").split("\n")[0] if isinstance(d.get("error_description") or error, str) else "")
            if error in OVER:
                raise Refused(said)
            if error in SETUP:
                if util.now() - self._told >= SETUP_TOLD:  # not for every login that wants to be renewed
                    self._told = util.now()
                    log.error("%s refuses this server's own registration (%s): %s. See login.client_id and login.client_secret_file", self.label, error, said)
                raise HostError(f"{self.label} doesn't accept this server's registration ({error}): tell the administrator")
            log.warning("%s's login answered %d: %s", self.label, status, f"{error} {said}".strip() or "no reason given")
            raise HostError(f"{self.label} answered {status}: {said or 'no reason given'}")
        access, refresh, lasts = d.get("access_token"), d.get("refresh_token") or "", d.get("expires_in")
        for t in (access, refresh):
            if not isinstance(t, str) or not all("!" <= c <= "~" for c in t):
                raise HostError(f"{self.label} sent a token that can't be used")
        if not access:
            raise HostError(f"{self.label} sent no token")
        g = Grant(Bearer(access), refresh, asked + int(lasts) if isinstance(lasts, (int, float)) and lasts > 0 else None, redirect)
        if len(g.to_text()) > MAX_TOKEN:
            raise HostError(f"{self.label}'s tokens are too long to be kept ({len(g.to_text())} characters, {MAX_TOKEN} at most)")
        return g

    def revoke(self, g: Grant, everywhere: bool) -> None:
        """Logged out: the host may forget the token. `everywhere`: all of this person's for this server.
        Hosts without a way to do that do nothing; the tokens are deleted here in any case."""

    @staticmethod
    def _told_of_logout(status: int) -> None:
        if status >= 400 and status != 404:  # 404: it knows that token no longer
            raise HostError(f"it answered {status}")


class GitHubLogin(Provider):
    """A GitHub App: what its tokens reach is set at GitHub, not with a scope."""

    label = "GitHub"
    can_switch = True
    AUTHORIZE, TOKEN = "/login/oauth/authorize", "/login/oauth/access_token"

    def prompt(self, ask):
        return {"prompt": "select_account"} if ask == "account" else {}

    def revoke(self, g, everywhere):
        basic = base64.b64encode(f"{self.cfg.client_id}:{read_secret(self.cfg.client_secret_file)}".encode()).decode()
        status, _, _ = self.send("DELETE", f"{self.cfg.api_url.rstrip('/')}/applications/{quote(self.cfg.client_id, safe='')}/{'grant' if everywhere else 'token'}",
                  {"Authorization": f"Basic {basic}", "Accept": "application/vnd.github+json"}, {"access_token": g.access})
        self._told_of_logout(status)


class EntraLogin(Provider):
    """Azure DevOps Services: an app in the company's Microsoft Entra ID. `.default` asks for the
    permissions that are set on the app there; offline_access is what brings a refresh token."""

    label = "Microsoft"
    can_switch = True
    SCOPE = f"{AZURE_DEVOPS}/.default offline_access"

    def __init__(self, cfg, *a, **kw):
        super().__init__(cfg, *a, **kw)
        self.web = f"https://login.microsoftonline.com/{quote(cfg.tenant, safe='')}"
        self.AUTHORIZE, self.TOKEN = "/oauth2/v2.0/authorize", "/oauth2/v2.0/token"

    def prompt(self, ask):
        return {"prompt": {"login": "login", "account": "select_account"}[ask]} if ask else {}

    def _token(self, fields, redirect):
        return super()._token({"scope": self.scope, **fields}, redirect)


class GitLabLogin(Provider):
    label = "GitLab"
    SCOPE = "api write_repository"
    AUTHORIZE, TOKEN = "/oauth/authorize", "/oauth/token"

    def revoke(self, g, everywhere):
        status, _, _ = self.form(self.web + "/oauth/revoke", {"Accept": "application/json"},
                                 {"client_id": self.cfg.client_id, "client_secret": read_secret(self.cfg.client_secret_file), "token": g.access})
        self._told_of_logout(status)


class GiteaLogin(Provider):
    """Gitea, and Forgejo (which gives every token all of its owner's rights, whatever the scope)."""

    SCOPE = "read:user write:repository"
    AUTHORIZE, TOKEN = "/login/oauth/authorize", "/login/oauth/access_token"

    def __init__(self, cfg, *a, **kw):
        super().__init__(cfg, *a, **kw)
        self.label = urlsplit(cfg.upstream_url).netloc  # which of the two it is can't be told: people know it by its address


PROVIDERS = {"github": GitHubLogin, "azure": EntraLogin, "gitlab": GitLabLogin, "gitea": GiteaLogin}


def provider_for(cfg) -> Provider | None:
    return PROVIDERS[cfg.kind](cfg) if "oauth" in cfg.login_methods else None


# ---- the flow cookie ----------------------------------------------------------------------------


AGAIN = "again."  # how the state begins when a page waits for the outcome: known also once the cookie is gone


def new_flow(again: bool, **more) -> dict:
    return {"state": (AGAIN if again else "") + secrets.token_urlsafe(32), "again": again, "verifier": secrets.token_urlsafe(48), **more}


def seal(key: bytes, what: str, data: dict) -> str:
    """`data` as a cookie's value, for FLOW_TTL seconds. Signed, not hidden: it goes back to the browser it is about."""
    text = util.b64e(json.dumps({**data, "until": util.now() + FLOW_TTL}, ensure_ascii=False).encode())
    return f"{text}.{mac(key, 'login flow', what, text)}"


def unseal(key: bytes, what: str, value: str | None) -> dict | None:
    text, _, tag = (value or "").partition(".")
    if not text or len(text) > 4000 or not hmac.compare_digest(tag.encode(), mac(key, "login flow", what, text).encode()):
        return None
    d = json.loads(util.b64d(text))
    return d if d.pop("until") >= util.now() else None
