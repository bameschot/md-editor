"""Server configuration, read from a TOML file. Every outside address (upstream, host API) comes
from here and never from a request (S11)."""

import difflib
import hashlib
import ipaddress
import os
import re
import tomllib
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from . import util
from .files import image_type
from .hosts import web_root

# Upstream kinds. Token hosts identify users through their API; "hosted" is a bare repo the
# server keeps itself, where there are no tokens and everyone is an editor.
TOKEN_KINDS = ("github", "gitlab", "gitea", "azure")
KINDS = TOKEN_KINDS + ("hosted",)

DEFAULT_API = {
    "github": "https://api.github.com",
}


class ConfigError(Exception):
    pass


@dataclass
class Config:
    mode: str  # "server" or "local"
    bind: str
    port: int
    data_dir: str
    public_hosts: list  # Host header values accepted (DNS rebinding guard)
    tls_cert: str | None = None
    tls_key: str | None = None
    key_file: str | None = None  # the server key, kept apart from the data; None: in the data folder
    kind: str = "hosted"
    upstream_url: str = ""
    api_url: str = ""
    branch: str = "main"
    open_registration: bool = False
    session_idle_hours: int = 24
    session_max_days: int = 7
    publish_login_hours: int = 72  # publishing asks for a new login when the last one is longer ago; 0: never
    token_max_days: int = 0  # the longest a host token may have left to live at login; 0: any, also one without an end
    classic_tokens: bool = True  # GitHub's classic tokens, which reach every repository of their owner
    max_body: int = 1 << 20
    login_methods: list = field(default_factory=lambda: ["token"])  # on a git host: "oauth" (logging in there), "token" (pasting one)
    client_id: str = ""  # this server's registration at the host, for "oauth"
    client_secret_file: str | None = None
    client_secret_expires: str = ""  # a day, 2027-12-31: warned about before it comes
    tenant: str = ""  # azure: the company's Microsoft Entra ID
    login_scope: str = ""  # what the host is asked for, if not oauth.py's
    max_connections: int = 2000
    workers: int = 1  # processes that share the work (see workers.py)
    login_limit: int = 10  # logins and registrations a minute from one address, right ones included (app.WRONG_LOGINS: wrong ones)
    quota_mb: int = 500  # disk room per editor (working copy, own git objects, trash); 0: no limit
    commit_interval: int = 600  # an editor's changes are committed this many seconds after the first of them
    presence_interval: int = 10  # seconds between updates about who has which page open, at the least
    fetch_interval: int = 300  # seconds between background fetches while a user is active
    site_title: str = ""  # the docs' own name, on the login page and the site
    site_text: str = ""  # a line below it, on the login page
    site_logo: str | None = None  # a picture file
    site_help: str = ""  # where somebody who can't log in finds help: an address, or mailto:
    templates: str = "templates"  # the repo's templates folder, left out of the site's nav
    local_checkout: str | None = None
    proxy: bool = False  # behind a reverse proxy that serves HTTPS (and may end TLS itself)
    trusted_proxies: list = field(default_factory=list)  # its addresses or networks: only they may connect
    log_level: str = "info"
    log_format: str = "text"
    extra: dict = field(default_factory=dict)

    @property
    def tls(self) -> bool:
        return bool(self.tls_cert)

    @property
    def https(self) -> bool:
        """What the browser sees: HTTPS when the server speaks it, or its proxy does."""
        return self.tls or self.proxy

    @property
    def token_host(self) -> bool:
        return self.kind in TOKEN_KINDS

    @property
    def secrets_dir(self) -> str:
        return os.path.join(self.data_dir, "secrets")

    @property
    def mirror_dir(self) -> str:
        return os.path.join(self.data_dir, "mirror.git")

    @property
    def hosted_repo(self) -> str:
        return os.path.join(self.data_dir, "repos", "docs.git")

    def lock_path(self, name: str) -> str:
        """A lock file: `users-file`, `mirror`, `publish`, or `copy-<account>` for a working copy."""
        return os.path.join(self.data_dir, "locks", name)

    def upstream(self) -> str:
        """The URL or path git talks to."""
        return self.hosted_repo if self.kind == "hosted" else self.upstream_url


def _check_https(url: str, what: str) -> None:
    if ssh := re.fullmatch(r"(?:ssh://)?[\w.-]+@([^/:]+)(?::\d+/|[:/])(.+)", url):
        host, path = ssh.groups()
        raise ConfigError(f"{what} must be an https URL, not one for SSH: people's own logins are used, over https"
                          + ("" if "azure.com" in host or "visualstudio.com" in host else f', as in "https://{host}/{path.lstrip("/")}"'))
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname and parts.username and not parts.password:
        raise ConfigError(f'{what}: leave out "{parts.username}@", as in "https://{parts.netloc.rpartition("@")[2]}{parts.path}"')
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ConfigError(f"{what} must be an https URL without credentials: {url!r}")


# Every setting the file may hold: section -> key -> (type, check or None). Anything else is a
# mistake (a misspelled key would otherwise be ignored and its default used without a word).
def _one_of(*choices):
    def check(v):
        return None if v in choices else "one of " + ", ".join(f'"{c}"' for c in choices)
    return check


def _range(lo, hi=None):
    def check(v):
        if v < lo or (hi is not None and v > hi):
            return f"between {lo} and {hi}" if hi is not None else f"at least {lo}"
        return None
    return check


def _line(longest):
    def check(v):
        return None if len(v) <= longest and v.isprintable() else f"one line of at most {longest} characters"
    return check


SCHEMA = {
    "server": {
        "bind": (str, None),
        "port": (int, _range(1, 65535)),
        "data_dir": (str, None),
        "public_hosts": (list, None),
        "tls_cert": (str, None),
        "tls_key": (str, None),
        "key_file": (str, None),
        "open_registration": (bool, None),
        "session_idle_hours": (int, _range(1, 24 * 365)),
        "session_max_days": (int, _range(1, 3650)),
        "publish_login_hours": (int, _range(0, 24 * 365)),
        "max_body": (int, _range(64 * 1024, 64 << 20)),
        "max_connections": (int, _range(16, 10000)),
        "workers": (int, _range(1, 32)),
        "login_limit": (int, _range(1, 1000)),
        "quota_mb": (int, _range(0)),
        "commit_interval": (int, _range(10, 600)),  # below auth.LIVE_FOR: the backup after it needs the token
        "presence_interval": (int, _range(1, 60)),
        "proxy": (bool, None),
        "trusted_proxies": (list, None),
    },
    "upstream": {
        "kind": (str, None),
        "url": (str, None),
        "api": (str, None),
        "branch": (str, None),
        "fetch_interval": (int, _range(30, 86400)),
        "token_max_days": (int, _range(0, 3650)),
        "classic_tokens": (bool, None),
    },
    "login": {
        "methods": (list, None),
        "client_id": (str, None),
        "client_secret_file": (str, None),
        "client_secret_expires": (str, None),
        "tenant": (str, None),
        "scope": (str, None),
    },
    "site": {
        "templates": (str, None),
        "title": (str, _line(60)),
        "text": (str, _line(200)),
        "logo": (str, None),
        "help": (str, _line(500)),
    },
    "log": {
        "level": (str, _one_of("debug", "info", "warning", "error")),
        "format": (str, _one_of("text", "json")),
    },
}
TYPE_NAMES = {str: "a string in quotes", int: "a whole number (no quotes)", bool: "true or false (no quotes)", list: "a list, like [\"a\", \"b\"]"}
HOST_RE = re.compile(r"([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*|\[[0-9a-f:.]+\])(:[0-9]{1,5})?")


def _suggest(word: str, options) -> str:
    near = difflib.get_close_matches(word, list(options), n=1)
    return f" (did you mean {near[0]!r}?)" if near else ""


def check_schema(raw: dict) -> None:
    """Unknown sections or keys, wrong types and values out of range: a ConfigError naming each."""
    problems = []
    for section, values in raw.items():
        if section not in SCHEMA:
            problems.append(f"unknown section [{section}]{_suggest(section, SCHEMA)}")
            continue
        if not isinstance(values, dict):
            problems.append(f"{section} must be a section, [{section}]")
            continue
        keys = SCHEMA[section]
        for key, v in values.items():
            if key not in keys:
                problems.append(f"unknown setting {section}.{key}{_suggest(key, keys)}")
                continue
            want, check = keys[key]
            # bool is a kind of int in Python: true must not pass as a number, nor 1 as true.
            if not isinstance(v, want) or (want is int and isinstance(v, bool)):
                problems.append(f"{section}.{key} must be {TYPE_NAMES[want]}, not {v!r}")
                continue
            if want is list and not all(isinstance(x, str) for x in v):
                problems.append(f"{section}.{key} must be a list of strings in quotes")
                continue
            why = check(v) if check else None
            if why:
                problems.append(f"{section}.{key} must be {why}, not {v}")
    if problems:
        raise ConfigError("\n  ".join(["the configuration has mistakes:"] + problems))


def load(path: str) -> Config:
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except OSError as e:
        raise ConfigError(f"cannot read {path}: {e.strerror or e}") from None
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path} is not valid TOML: {e}") from None
    check_schema(raw)
    base = os.path.dirname(os.path.abspath(path))
    srv = raw.get("server", {})
    up = raw.get("upstream", {})
    login = raw.get("login", {})
    site = raw.get("site", {})

    def rel(p):
        return p if p is None or os.path.isabs(p) else os.path.normpath(os.path.join(base, p))

    cfg = Config(
        mode="server",
        bind=srv.get("bind", "0.0.0.0"),
        port=srv.get("port", 8443),
        data_dir=rel(srv.get("data_dir", "data")),
        public_hosts=[h.lower() for h in srv.get("public_hosts", [])],
        tls_cert=rel(srv.get("tls_cert")),
        tls_key=rel(srv.get("tls_key")),
        key_file=rel(srv.get("key_file")),
        kind=up.get("kind", "hosted"),
        upstream_url=up.get("url", ""),
        api_url=up.get("api", ""),
        branch=up.get("branch", "main"),
        open_registration=srv.get("open_registration", False),
        session_idle_hours=srv.get("session_idle_hours", 24),
        session_max_days=srv.get("session_max_days", 7),
        publish_login_hours=srv.get("publish_login_hours", 72),
        token_max_days=up.get("token_max_days", 0),
        classic_tokens=up.get("classic_tokens", True),
        login_methods=login.get("methods", ["oauth", "token"] if login else ["token"]),
        client_id=login.get("client_id", ""),
        client_secret_file=rel(login.get("client_secret_file")),
        client_secret_expires=login.get("client_secret_expires", ""),
        tenant=login.get("tenant", ""),
        login_scope=login.get("scope", ""),
        max_body=srv.get("max_body", 1 << 20),
        max_connections=srv.get("max_connections", 2000),
        workers=srv.get("workers", 1),
        login_limit=srv.get("login_limit", 10),
        quota_mb=srv.get("quota_mb", 500),
        commit_interval=srv.get("commit_interval", 600),
        presence_interval=srv.get("presence_interval", 10),
        fetch_interval=up.get("fetch_interval", 300),
        proxy=srv.get("proxy", False),
        trusted_proxies=srv.get("trusted_proxies", []),
        templates=site.get("templates", "templates"),
        site_title=site.get("title", "").strip(),
        site_text=site.get("text", "").strip(),
        site_logo=rel(site.get("logo") or None),
        site_help=site.get("help", "").strip(),
        log_level=raw.get("log", {}).get("level", "info"),
        log_format=raw.get("log", {}).get("format", "text"),
    )
    validate(cfg, login_set=bool(login))
    return cfg


MAX_LOGO = 256 << 10


def read_logo(path: str) -> tuple[bytes, str, str]:
    """site.logo: (the picture, its type, a hash of it)."""
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_LOGO + 1)
    except OSError as e:
        raise ConfigError(f"site.logo: cannot read {path}: {e.strerror or e}") from None
    kind = image_type(data)
    if not kind:
        raise ConfigError(f"site.logo: {path} must be a PNG, JPEG, WebP, AVIF or GIF picture")
    if len(data) > MAX_LOGO:
        raise ConfigError(f"site.logo: {path} is larger than {MAX_LOGO >> 10} KB")
    return data, kind, hashlib.sha256(data).hexdigest()[:16]


def _check_site(cfg: Config) -> None:
    if cfg.site_logo:
        read_logo(cfg.site_logo)
    if cfg.site_help and not re.fullmatch(r"(https://[^\s/?#]+|mailto:[^\s@]+@)\S+", cfg.site_help):
        raise ConfigError(f'site.help must be an https address or "mailto:help@example.com", not {cfg.site_help!r}')


def _check_repository(cfg: Config) -> None:
    """upstream.url is a repository of this kind of host: a mistake here shows at the first login only."""
    url, parts = cfg.upstream_url, urlsplit(cfg.upstream_url)
    path = [p for p in parts.path.split("/") if p]
    if parts.query or parts.fragment:
        raise ConfigError(f"upstream.url must be the repository's address alone, without what follows ? or #: {url!r}")
    if cfg.kind == "azure":
        host = (parts.hostname or "").lower()
        if host.endswith(".visualstudio.com"):  # from before 2018; the same repository has both addresses
            org, path = host.removesuffix(".visualstudio.com"), [p for p in path if p != "DefaultCollection"]
            path = path if len(path) != 2 else [path[1], *path]
            raise ConfigError(f'upstream.url: write the newer address of this repository, "https://dev.azure.com/{org}/{"/".join(path)}"')
        if host != "dev.azure.com":
            raise ConfigError(f"upstream.url: kind = \"azure\" is Azure DevOps Services, at dev.azure.com. Azure DevOps Server, on machines of your own ({host}), isn't supported")
        if len(path) == 3 and path[1] == "_git":  # Azure shortens it when the project has the same name
            raise ConfigError(f'upstream.url: write the project too, "https://dev.azure.com/{path[0]}/{path[2]}/_git/{path[2]}"')
        if len(path) != 4 or path[2] != "_git":
            raise ConfigError(f'upstream.url: a repository on Azure DevOps looks like "https://dev.azure.com/organisation/project/_git/repository", not {url!r}')
        return
    root = web_root(cfg.api_url, url)
    path = [p for p in url[len(root):].split("/") if p]
    if cfg.kind == "gitlab":
        if len(path) < 2 or "-" in path:
            raise ConfigError(f'upstream.url: a repository on GitLab looks like "{root}/group/repository.git", not {url!r}')
    elif len(path) != 2:
        under = f". If the host itself is under a path, set upstream.api too, like \"https://{parts.netloc}/{path[0]}/api/v1\"" if cfg.kind == "gitea" and len(path) == 3 else ""
        raise ConfigError(f'upstream.url: the repository\'s address looks like "{root}/owner/repository.git", not {url!r}{under}')


def _check_login(cfg: Config, login_set: bool) -> None:
    """[login]: how people log in on a git host."""
    if not cfg.token_host:
        if login_set:
            raise ConfigError("[login] is for a repository on a git host; with kind = \"hosted\" people log in with access keys and secrets")
        return
    methods = cfg.login_methods
    if sorted(map(str, methods)) not in (["oauth"], ["token"], ["oauth", "token"]):
        raise ConfigError('login.methods must be ["oauth", "token"], or one of them')
    if "oauth" not in methods:
        if cfg.client_id or cfg.client_secret_file or cfg.tenant:
            raise ConfigError('login.client_id and the like are for logging in at the host: put "oauth" into login.methods')
        return
    if not re.fullmatch(r"[!-~]{1,200}", cfg.client_id):
        raise ConfigError(f"set login.client_id: the client id of this server's registration on {cfg.kind}")
    if not cfg.client_secret_file:
        raise ConfigError("set login.client_secret_file: a file with the client secret of that registration")
    if cfg.client_secret_expires:
        try:
            util.day(cfg.client_secret_expires)
        except ValueError:
            raise ConfigError(f'login.client_secret_expires must be a day like "2027-12-31", not {cfg.client_secret_expires!r}') from None
    if cfg.kind == "azure":
        if cfg.tenant.lower() in ("", "common", "organizations", "consumers") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", cfg.tenant):
            raise ConfigError("set login.tenant: your own tenant's id in Microsoft Entra ID (Overview, Tenant ID), or its domain")
    elif cfg.tenant:
        raise ConfigError("login.tenant is for azure only")


def validate(cfg: Config, login_set: bool = False) -> None:
    if cfg.mode == "local":
        cfg.kind = "local"
    elif cfg.kind not in KINDS:
        raise ConfigError(f"upstream.kind must be one of {', '.join(KINDS)}, not {cfg.kind!r}")
    if cfg.mode == "server":
        try:
            ipaddress.ip_address(cfg.bind)
        except ValueError:
            raise ConfigError(f"server.bind must be an IP address, like 0.0.0.0, 127.0.0.1, :: (IPv6 and, where the system allows, IPv4) or ::1, not {cfg.bind!r}") from None
        if cfg.proxy:
            if not cfg.trusted_proxies:
                raise ConfigError("with server.proxy = true, set server.trusted_proxies: the addresses (or networks) the proxy connects from")
            for p in cfg.trusted_proxies:
                try:
                    ipaddress.ip_network(p, strict=False)
                except ValueError:
                    raise ConfigError(f"server.trusted_proxies: {p!r} is not an IP address or network, like \"127.0.0.1\" or \"10.0.0.0/8\"") from None
        elif cfg.trusted_proxies:
            raise ConfigError("server.trusted_proxies is only used with server.proxy = true")
        if bool(cfg.tls_cert) != bool(cfg.tls_key):
            raise ConfigError("set both server.tls_cert and server.tls_key, or (behind a proxy) neither")
        if not cfg.tls_cert and not cfg.proxy:
            raise ConfigError("the server serves HTTPS itself: set server.tls_cert and server.tls_key, or put it behind an HTTPS proxy (server.proxy = true)")
        for what, path in (("server.tls_cert", cfg.tls_cert), ("server.tls_key", cfg.tls_key)):
            if path is None:
                continue
            if not os.path.isfile(path):
                raise ConfigError(f"{what}: no file at {path}")
            if not os.access(path, os.R_OK):
                raise ConfigError(f"{what}: {path} can't be read by this user")
        if cfg.workers > 1:
            from .workers import available

            if not available():
                raise ConfigError("server.workers above 1 needs Linux or macOS")
        if not cfg.public_hosts:
            raise ConfigError("set server.public_hosts, the host names users reach the server by")
        for h in cfg.public_hosts:
            bracketed = re.fullmatch(r"\[([^\]]*)\](:[0-9]+)?", h)
            if bracketed:
                try:
                    ipaddress.IPv6Address(bracketed.group(1))
                except ValueError:
                    raise ConfigError(f"server.public_hosts: {h!r} is not an IPv6 address in brackets") from None
            if not HOST_RE.fullmatch(h):
                raise ConfigError(f"server.public_hosts: {h!r} is not a host name (no https://, no path), like \"docs.example.com\" , \"docs.example.com:8443\" or \"[2001:db8::1]:8443\"")
        if cfg.kind in TOKEN_KINDS:
            if not cfg.upstream_url:
                raise ConfigError(f"set upstream.url, the https address of the repository on {cfg.kind}")
            _check_https(cfg.upstream_url, "upstream.url")
            if not cfg.api_url:
                cfg.api_url = _default_api(cfg)
            _check_https(cfg.api_url, "upstream.api")
            _check_repository(cfg)
        elif cfg.upstream_url or cfg.api_url:
            raise ConfigError("upstream.url and upstream.api are not used with kind = \"hosted\" (the repository is data/repos/docs.git): remove them, or set kind")
        _check_login(cfg, login_set)
        _check_site(cfg)
        if cfg.token_max_days and cfg.kind not in ("github", "gitlab"):
            raise ConfigError("upstream.token_max_days works with github and gitlab only: " + (f"{cfg.kind} doesn't say when a token expires" if cfg.token_host else "there are no host tokens here"))
        if not cfg.classic_tokens and cfg.kind != "github":
            raise ConfigError("upstream.classic_tokens = false is for github only, which has two kinds of tokens")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_. -]{0,99}", cfg.templates):
        raise ConfigError("site.templates must be a plain folder name")
    if cfg.quota_mb < 0:
        raise ConfigError("server.quota_mb must be 0 (no limit) or more")
    if cfg.fetch_interval < 30:
        raise ConfigError("upstream.fetch_interval must be at least 30 seconds")
    if not cfg.branch or cfg.branch.startswith("-") or ".." in cfg.branch:
        raise ConfigError("upstream.branch is not a valid branch name")


def _default_api(cfg: Config) -> str:
    """The API on the upstream's own host, so a token only ever goes where the repository is:
    github.com's is api.github.com; GitHub Enterprise Server's is /api/v3 on its own host."""
    parts = urlsplit(cfg.upstream_url)
    if cfg.kind == "github":
        return DEFAULT_API["github"] if parts.hostname == "github.com" else f"https://{parts.netloc}/api/v3"
    if cfg.kind == "gitlab":
        return f"https://{parts.netloc}/api/v4"
    if cfg.kind == "gitea":
        return f"https://{parts.netloc}/api/v1"
    if cfg.kind == "azure":
        return f"https://{parts.netloc}"
    raise ConfigError("set upstream.api")


def local(checkout: str, data_dir: str, port: int) -> Config:
    """Local mode: one user, loopback only, plain HTTP, the user's own checkout and git credentials."""
    cfg = Config(
        mode="local",
        bind="127.0.0.1",
        port=port,
        data_dir=data_dir,
        public_hosts=[],
        kind="local",
        local_checkout=os.path.abspath(checkout),
        quota_mb=0,  # your own disk
        session_idle_hours=72,  # only you get here, and a new login means starting it again
        session_max_days=30,
    )
    validate(cfg)
    return cfg
