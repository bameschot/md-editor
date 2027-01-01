"""Command line: run the server, run locally, and the temporary admin commands."""

import argparse
import datetime
import hashlib
import ipaddress
import json
import logging
import os
import re
import signal
import stat
import sys
import threading
import webbrowser

from . import backup, check, util, workers
from . import config as config_mod
from .app import WRONG_LOGINS, App
from .gitrun import GitError, keep_files_private
from .httpserver import CertReloader, Server, ssl_context
from .hosts import HostError
from .oauth import provider_for, read_secret, secret_ends
from .tokenstore import KEY_FILE, TokenError, read_server_key
from .users import UsersError

log = logging.getLogger("docs-editor")

TEXT_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


class JsonFormatter(logging.Formatter):
    """One JSON object per line, for log collectors. The same messages as the text format, so the
    same guarantee holds: no token, key, secret, invite, cookie or page text is ever in them."""

    def format(self, record):
        d = {
            "time": datetime.datetime.fromtimestamp(record.created, datetime.UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            d["error"] = self.formatException(record.exc_info)
        return json.dumps(d, ensure_ascii=False)


def setup_logging(level: str = "info", fmt: str = "text") -> None:
    """Everything goes to standard error (the journal under systemd, the container log under
    Docker). The logger name tells request lines (docs-editor) from security events
    (docs-editor.audit)."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter() if fmt == "json" else logging.Formatter(TEXT_FORMAT))
    logging.basicConfig(level=getattr(logging, level.upper()), handlers=[handler], force=True)


MIN_PYTHON = (3, 14)


def _housekeeping(app, stop: threading.Event):
    """Drop expired sessions now and then, and stored tokens without a session."""
    warned = util.now()  # at the start, by preflight
    while not stop.wait(300):
        try:
            app.auth.tidy()
            if util.now() - warned > 86400 and app.auth.provider:
                warned = util.now()
                if w := secret_ends(app.cfg):
                    log.warning("%s", w)
        except Exception as e:
            log.error("housekeeping failed: %s", e.__class__.__name__)


def preflight(cfg) -> list[str]:
    """Checks before serving (plan: Hardening). Returns warnings; raises SystemExit on a refusal."""
    if not hasattr(hashlib, "scrypt"):  # G9: needs Python built with OpenSSL 1.1+
        raise SystemExit("this Python has no hashlib.scrypt (it needs OpenSSL 1.1 or newer)")
    warnings = []
    if cfg.mode != "server":
        return warnings
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        raise SystemExit("don't run the server as root: give it its own user account (see docs/operations/setting-up.md)")
    for what, path in (("the TLS key", cfg.tls_key), ("the server key", cfg.key_file), ("the client secret", cfg.client_secret_file), ("the data folder", cfg.data_dir)):
        if not path:  # behind a proxy, without TLS of its own; or the server key is in the data folder
            continue
        try:
            mode = os.stat(path).st_mode
        except OSError:
            continue
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            if what == "the data folder":
                os.chmod(path, stat.S_IMODE(mode) & 0o700)
                warnings.append(f"{path} was open to other users; it is now private to this one")
            else:
                warnings.append(f"{what} {path} can be read by other users of this machine: chmod 600 it")
    unused = os.path.join(cfg.secrets_dir, KEY_FILE)
    if cfg.key_file and os.path.exists(unused) and os.path.realpath(unused) != os.path.realpath(cfg.key_file):
        warnings.append(f"{unused} is no longer used (server.key_file is): delete it")
    if "oauth" in cfg.login_methods and (w := secret_ends(cfg)):
        warnings.append(w)
    if cfg.proxy and not cfg.tls:
        apart = [p for p in cfg.trusted_proxies if not ipaddress.ip_network(p, strict=False).is_loopback]
        if apart:
            warnings.append(f"what the proxy sends here ({', '.join(apart)}) isn't encrypted, logins and host tokens included: unless the proxy runs "
                            "on this machine, set server.tls_cert and server.tls_key too, and let it connect over HTTPS")
    return warnings


def raise_file_limit(want: int) -> None:
    """Room for every connection the settings allow: each is an open file, each git call a few more,
    and the usual soft limit is 1024. Raised as far as the hard limit lets it."""
    try:
        import resource
    except ImportError:  # Windows
        return
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft == resource.RLIM_INFINITY or soft >= want:
        return
    new = want if hard == resource.RLIM_INFINITY else min(want, hard)
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (new, hard))
    except (OSError, ValueError):
        new = soft
    if new < want:
        log.warning("this process may open %d files, but max_connections needs up to %d: raise its limit (LimitNOFILE, ulimit -n)", new, want)


def serve(cfg, open_browser=False) -> None:
    os.umask(0o077)  # everything the server writes is private to its OS user
    for w in preflight(cfg):
        log.warning("%s", w)
    # Requests, event streams, and room for git and files. Between workers a connection is a socket more
    # on both sides, and one worker may have more than its part of the people.
    raise_file_limit((2 if cfg.workers == 1 else 3) * cfg.max_connections + 512)
    claim = workers.claim_data(cfg) if cfg.mode == "server" else None  # held until this process ends
    if cfg.workers > 1:
        serve_with_workers(cfg, claim)
        return
    app = App(cfg)
    app.tokens.upgrade()
    ctx = ssl_context(cfg.tls_cert, cfg.tls_key) if cfg.tls else None
    srv = Server((cfg.bind, cfg.port), app, ctx, cfg.max_connections)
    app.port = srv.server_address[1]

    def ready():
        if cfg.mode == "local":
            url = f"http://127.0.0.1:{app.port}/launch?t={app.auth.new_launch_token()}"
            print(f"Docs editor running for {cfg.local_checkout}\nOpen: {url}\n(The link works once, for one minute.)", flush=True)
            if open_browser:
                webbrowser.open(url)
        else:
            announce(cfg, app.port)

    run(cfg, app, srv, ready)
    if claim:
        claim.release()


def announce(cfg, port: int) -> None:
    how = "https" if cfg.tls else "http for its HTTPS proxy"
    by = f", with {cfg.workers} workers" if cfg.workers > 1 else ""
    print(f"Docs editor serving {how} on {cfg.bind}:{port} for {', '.join(cfg.public_hosts)}{by}", flush=True)
    for url in public_urls(cfg, port):
        print(f"Open: {url}", flush=True)


def public_urls(cfg, port: int) -> list:
    """The address people open, for each public host. A host given with a port keeps it. Otherwise the
    server's own port is added when it serves HTTPS itself on a port other than 443; behind a proxy,
    which serves the port people use, nothing is added."""
    urls = []
    for h in cfg.public_hosts:
        has_port = re.search(r":[0-9]+$", h) and not h.endswith("]")
        if not has_port and cfg.tls and port != 443:
            h = f"{h}:{port}"
        urls.append(f"https://{h}/")
    return urls


def _stop_on_sigterm() -> None:
    """SIGTERM (systemd, Docker, kill) stops it as Ctrl-C does: pending changes are committed first."""
    def _term(signum, frame):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)  # a second one must not cut the last commits short
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _term)


def serve_with_workers(cfg, claim) -> None:
    """The supervisor: see workers.py."""
    boss = workers.Supervisor(cfg, claim)
    try:
        if threading.current_thread() is threading.main_thread():
            _stop_on_sigterm()
            if hasattr(signal, "SIGHUP"):  # systemctl reload: every worker has the certificate
                signal.signal(signal.SIGHUP, lambda signum, frame: boss.signal(signum))
        boss.start()
        boss.wait_ready()
        announce(cfg, boss.port)
        while True:
            boss.look(60)
    except KeyboardInterrupt:
        pass
    finally:
        boss.stop()
        claim.release()


def run(cfg, app, srv, ready, housekeeping: bool = True) -> None:
    """Serve until told to stop, then commit what is waiting. `ready` is called when all is set up."""
    ctx = srv.ssl_ctx
    stop = threading.Event()
    if housekeeping:
        threading.Thread(target=_housekeeping, args=(app, stop), daemon=True).start()
    reloader = CertReloader(srv, cfg.tls_cert, cfg.tls_key) if ctx else None
    if reloader:
        threading.Thread(target=reloader.run, args=(stop,), name="cert-reload", daemon=True).start()
    app.gitsvc.start()  # autocommits, backup pushes and background fetches
    if threading.current_thread() is threading.main_thread():
        _stop_on_sigterm()
        if reloader and hasattr(signal, "SIGHUP"):
            signal.signal(signal.SIGHUP, lambda signum, frame: reloader.wake.set())  # systemctl reload
    try:
        ready()
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        if reloader:
            reloader.wake.set()
        app.gitsvc.stop()
        app.gitsvc.flush()  # commit what is still pending, so nothing waits uncommitted for a restart
        srv.server_close()


def look_after(cfg, args) -> int | None:
    """The admin commands that do without the application: starting it would make files in a data folder
    that is to be restored. None: another command."""
    if args.cmd == "backup":
        path = backup.backup(cfg, args.folder, args.keep)
        if not args.quiet:
            print(f"{path} ({os.path.getsize(path) / (1 << 20):.1f} MB)")
    elif args.cmd == "restore":
        if args.test:
            print(backup.try_restore(args.file))
        else:
            print(backup.restore(cfg, args.file, args.replace))
            print("Start the server again; everyone logs in anew." + (" Open invite codes are gone: make new ones." if cfg.kind == "hosted" else ""))
    elif args.cmd == "check":
        found = check.problems(cfg, args.backups, args.max_age)
        for line in found:
            print(line)
        if not found and not args.quiet:
            print("all is well")
        return 1 if found else 0
    else:
        return None
    return 0


def admin(cfg, args) -> int:
    os.umask(0o077)
    done = look_after(cfg, args)
    if done is not None:
        return done
    app = App(cfg)
    if args.cmd == "users":
        token = os.environ.get("DE_ADMIN_TOKEN")
        if cfg.kind == "hosted":
            app.mirror.refresh(force=True)
        elif token and app.adapter:
            app.mirror.refresh(token, app.adapter.git_username(app.adapter.check(token).identity), force=True)
        else:
            print("(as last fetched; set DE_ADMIN_TOKEN to fetch first)", file=sys.stderr)
        registered = set(app.auth.registered_accounts())
        for u in app.mirror.users():
            print(f"{u.account}\t{u.login}\t{u.name}\t{u.email}\t{'active' if u.account in registered else 'not logged in yet'}")
    elif args.cmd == "usage":
        from .quota import folder_size

        users = os.path.join(cfg.data_dir, "users")
        limit = f"{cfg.quota_mb} MB" if cfg.quota_mb else "no limit"
        for account in sorted(os.listdir(users)) if os.path.isdir(users) else []:
            if os.path.isdir(os.path.join(users, account)):
                print(f"{account}\t{folder_size(os.path.join(users, account)) / (1 << 20):.1f} MB\t(of {limit})")
    elif args.cmd == "sessions":
        for s in app.sessions.all():
            via = "\tvia host" if s.grant else "\tvia token" if cfg.token_host else ""
            print(f"{s.id[:16]}\t{s.account}\t{s.role}\t{s.info.get('login', '')}\tcreated {s.created}\tseen {s.seen}{via}")
    elif args.cmd == "end-session":
        matches = [s for s in app.sessions.all() if s.id.startswith(args.id)] if len(args.id) >= 8 else []
        if len(matches) != 1:
            print("give at least 8 characters of exactly one session id", file=sys.stderr)
            return 1
        had = app.tokens.stored(matches[0].account)
        app.sessions.delete(matches[0].id)
        left = app.auth.forget_unused(matches[0].account)
        print("session ended" + ("; it was the last one with the account's token, so its stored token was deleted" if had and not left else ""))
    elif args.cmd == "end-sessions":
        if not util.valid_account_key(args.account):
            print("give an account as `sessions` lists it, like github-1234567", file=sys.stderr)
            return 1
        print(f"{app.sessions.delete_account(args.account)} sessions ended" + ("; the stored token was deleted" if cfg.token_host and app.tokens.stored(args.account) else ""))
        app.auth.forget_unused(args.account)
    elif args.cmd == "remove-user":
        token = os.environ.get("DE_ADMIN_TOKEN")
        username = ""
        if token and app.adapter:
            username = app.adapter.git_username(app.adapter.check(token).identity)
        try:
            removed = app.auth.remove_user(args.account, token, username)
        finally:  # done first, whatever becomes of the record
            print(f"{args.account}: sessions, token, logins and working copy removed on this server.", flush=True)
        if removed:
            print("The record was removed from .docs-editor/users.json upstream.")
        elif cfg.token_host and not token:
            print("Remove the record from .docs-editor/users.json on the host too (or set DE_ADMIN_TOKEN to an editor's token and run this again), or the user can log in again.")
    elif args.cmd == "dashboard-password":
        password = app.dashboard.password
        if args.off:
            print("the dashboard is off" if password.off() else "the dashboard was off already")
            return 0
        print(f"The dashboard is on, at {public_urls(cfg, cfg.port)[0]}admin/\n"
              f"Shown once; a password from before no longer works:\n  user:     admin\n  password: {password.create()}")
    elif args.cmd == "invite":
        if cfg.kind != "hosted":
            print("invite codes are only for server-hosted repositories; token hosts register with their host token", file=sys.stderr)
            return 1
        print(app.accounts.create_invite(args.hours))
    return 0


def describe(cfg) -> list[str]:
    """What a configuration means, in a few lines (check-config)."""
    if cfg.kind == "hosted":
        repo = f"server-hosted, in {cfg.hosted_repo}; {'open registration (anyone who reaches the server)' if cfg.open_registration else 'registration with invite codes'}"
    else:
        repo = f"{cfg.kind} {cfg.upstream_url}; logins are checked at {cfg.api_url}"
        rules = ([f"that expire within {cfg.token_max_days} days"] if cfg.token_max_days else []) + ([] if cfg.classic_tokens else ["that are fine-grained"])
        if rules and "token" in cfg.login_methods:
            repo += f", only tokens {' and '.join(rules)}"
    if cfg.proxy:
        served = [f"serves {'https' if cfg.tls else 'plain http'} on {cfg.bind}:{cfg.port}, only to its proxies "
                  f"({', '.join(cfg.trusted_proxies)}), which serve https for {', '.join(cfg.public_hosts)}"]
    else:
        served = [f"serves https on {cfg.bind}:{cfg.port} for {', '.join(cfg.public_hosts)}"]
    if cfg.tls:
        served.append(f"certificate {cfg.tls_cert}, key {cfg.tls_key} (picked up again when they change, or on SIGHUP)")
    logins = []
    if "oauth" in cfg.login_methods:
        provider = provider_for(cfg)
        logins = [f"people log in with {provider.label}" + (" or a token" if "token" in cfg.login_methods else ", not with tokens") +
                  f"; the registration there needs the redirect address {', '.join(u + 'login/callback' for u in public_urls(cfg, cfg.port))}"]
        if public_urls(cfg, cfg.port) != public_urls(cfg, 443):
            logins[0] += f" (without :{cfg.port} if people open the server without it, as when port 443 is passed on to it)"
        if w := secret_ends(cfg):
            logins.append(w)
    return served + [
        f"repository: {repo}; published branch {cfg.branch}",
        *logins,
        f"data in {cfg.data_dir}; " + (f"the server key in {cfg.key_file}" if cfg.key_file else "the server key too (server.key_file keeps it apart)"),
        f"sessions end after {cfg.session_idle_hours} h unused or {cfg.session_max_days} days; "
        + (f"publishing asks for a login of the last {cfg.publish_login_hours} h; " if cfg.publish_login_hours else "") +
        f"{cfg.max_connections} connections at once; {cfg.quota_mb or 'no'} MB per editor",
        f"{cfg.login_limit} logins a minute from one address, at most {min(cfg.login_limit, WRONG_LOGINS)} of them wrong",
        f"{cfg.workers} worker processes" if cfg.workers > 1 else "one process (server.workers)",
        f"commits every {cfg.commit_interval} s, who is here every {cfg.presence_interval} s, fetches every {cfg.fetch_interval} s",
        f"logs: {cfg.log_level} and up, as {cfg.log_format}, to standard error",
    ]


def _at_least_one(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("at least 1")
    return n


def main(argv=None) -> int:
    if sys.version_info < MIN_PYTHON:
        print(f"docs-editor needs Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer (this is {sys.version.split()[0]})", file=sys.stderr)
        return 2
    p = argparse.ArgumentParser(prog="python3 -m app", description="Git-backed documentation editor")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("serve", help="run the server (HTTPS, many users)")
    s.add_argument("-c", "--config", required=True)

    k = sub.add_parser("check-config", help="read a configuration file and say what it means, or what is wrong with it")
    k.add_argument("-c", "--config", required=True)

    l = sub.add_parser("local", help="run on this machine for one user, on a local checkout")
    l.add_argument("checkout")
    l.add_argument("--port", type=int, default=0, help="0 picks a free port")
    l.add_argument("--data", default=os.path.join(os.path.expanduser("~"), ".docs-editor"))
    l.add_argument("--no-browser", action="store_true")

    a = sub.add_parser("admin", help="temporary admin commands")
    a.add_argument("-c", "--config", required=True)
    asub = a.add_subparsers(dest="cmd", required=True)
    asub.add_parser("users", help="list users from the users file")
    asub.add_parser("sessions", help="list sessions")
    asub.add_parser("usage", help="disk room each account uses, against server.quota_mb")
    e = asub.add_parser("end-session", help="end one session")
    e.add_argument("id")
    e = asub.add_parser("end-sessions", help="end every session of an account")
    e.add_argument("account")
    e = asub.add_parser("remove-user", help="remove a user completely (DE_ADMIN_TOKEN for token hosts)")
    e.add_argument("account")
    e = asub.add_parser("invite", help="create a one-time invite code (server-hosted repos)")
    e.add_argument("--hours", type=int, default=72)
    e = asub.add_parser("dashboard-password", help="turn the dashboard at /admin/ on, with a new password")
    e.add_argument("--off", action="store_true", help="turn it off")
    e = asub.add_parser("backup", help="back up the data folder, also while the server runs")
    e.add_argument("folder", help="where to put it: a folder outside the data folder")
    e.add_argument("--keep", type=_at_least_one, help="delete the oldest backups there, so that this many are left")
    e.add_argument("--quiet", action="store_true", help="say something only when it goes wrong (for cron)")
    e = asub.add_parser("restore", help="put a backup back (stop the server first)")
    e.add_argument("file")
    how = e.add_mutually_exclusive_group()
    how.add_argument("--test", action="store_true", help="only try whether the backup is whole; changes nothing")
    how.add_argument("--replace", action="store_true", help="move what is in the data folder aside first")
    e = asub.add_parser("check", help="tell what needs attention; ends with 1 if anything does")
    e.add_argument("--backups", metavar="FOLDER", help="the last backup there is looked at too")
    e.add_argument("--max-age", type=float, default=26, metavar="HOURS", help="how old it may be (26)")
    e.add_argument("--quiet", action="store_true", help="say something only when something does (for cron)")

    args = p.parse_args(argv)
    setup_logging()
    keep_files_private()
    try:
        if args.command == "serve":
            cfg = config_mod.load(args.config)
            setup_logging(cfg.log_level, cfg.log_format)
            serve(cfg)
        elif args.command == "check-config":
            cfg = config_mod.load(args.config)
            if cfg.key_file:
                read_server_key(cfg.key_file)
            if "oauth" in cfg.login_methods:
                read_secret(cfg.client_secret_file)
            print(f"{args.config}: no mistakes found")
            for line in describe(cfg):
                print("  " + line)
        elif args.command == "local":
            if not os.path.exists(os.path.join(args.checkout, ".git")):  # a worktree's .git is a file
                print(f"{args.checkout} is not a git checkout", file=sys.stderr)
                return 2
            serve(config_mod.local(args.checkout, os.path.join(args.data, "local"), args.port), open_browser=not args.no_browser)
        else:
            cfg = config_mod.load(args.config)
            setup_logging(cfg.log_level, cfg.log_format)
            try:
                return admin(cfg, args)
            except (UsersError, GitError, backup.BackupError) as e:
                print(f"{args.cmd}: {e}", file=sys.stderr)
                return 1
    except (config_mod.ConfigError, TokenError, HostError) as e:
        print(f"config: {e}", file=sys.stderr)
        return 2
    return 0
