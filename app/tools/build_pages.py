"""Build the documentation site (docs/ at the repo root) as static pages for GitHub Pages.

The site is made by the editor it documents: the Markdown in docs/ is put in a throw-away git
checkout, the docs editor is started on it in local mode, and its own "Download as HTML" export
(the site's sidebar button) is pressed in a headless Chromium. The zip it downloads is unpacked
into the output folder. So the published site is exactly what anyone gets from that button: the
same nav, contents, tags, backlinks, diagrams and search.

    python3 app/tools/build_pages.py                # docs/ -> _site/
    python3 app/tools/build_pages.py --out /tmp/site --name "Docs editor"

It needs Playwright with Chromium (a build-only dependency, like the browser tests; the editor
itself still needs nothing but Python and git). DE_CHROMIUM may name a Chromium binary to use.

"Last changed" on each page comes from git: every file is committed into the throw-away checkout
with the author and date of the last commit that changed it here. Files with changes that aren't
committed yet get your git identity and the current time.

The build fails when a page links to something that isn't part of the site (another file of this
repo, a page that doesn't exist) or shows a picture that can't be found, so a broken link never
reaches the published site. --allow-broken builds anyway.

The standalone editor (build_standalone.py: the editor with no server, an installable web app that
keeps pages in the browser or a folder on disk) is built into app/ beside the pages, so the site
publishes it at <site>/app/. --no-app leaves it out.

The feature site (build_features.py: what the docs editor does, for people who are looking for one)
goes into features/, with pictures of the app taken here. Only for the editor's own documentation:
with another --src, or without the app it takes files from, it is left out, and with --no-features.
"""

import argparse
import datetime
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_features  # noqa: E402  (beside this file)
import build_standalone  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
BROKEN = ('title="Not part of this export"', "(picture not found)")


def git(*args, cwd, env=None, check=True) -> str:
    p = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True)
    if check and p.returncode:
        raise SystemExit(f"git {' '.join(args)}: {p.stderr.strip()}")
    return p.stdout.strip() if p.returncode == 0 else ""


def last_changes(src: Path, files: list[str]) -> list[tuple[tuple[str, str, str], list[str]]]:
    """[(author name, email, ISO date), files] in date order: who last changed each file here."""
    in_git = git("rev-parse", "--is-inside-work-tree", cwd=src, check=False) == "true"
    me = (git("config", "user.name", cwd=src, check=False) or "Docs build",
          git("config", "user.email", cwd=src, check=False) or "docs-build@localhost")
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    groups: dict[tuple[str, str, str], list[str]] = {}
    for f in files:
        who = None
        if in_git and not git("status", "--porcelain", "--", f, cwd=src, check=False):
            line = git("log", "-1", "--format=%an%x00%ae%x00%aI", "--", f, cwd=src, check=False)
            if line:
                who = tuple(line.split("\x00"))
        groups.setdefault(who or (*me, now), []).append(f)
    return sorted(groups.items(), key=lambda kv: kv[0][2])


def make_checkout(src: Path, dest: Path) -> None:
    files = sorted(str(p.relative_to(src).as_posix()) for p in src.rglob("*")
                   if p.is_file() and not any(part.startswith(".") for part in p.relative_to(src).parts))
    if not files:
        raise SystemExit(f"{src} has no files")
    dest.mkdir(parents=True)
    git("init", "-q", "-b", "main", cwd=dest)
    base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for (name, email, date), group in last_changes(src, files):
        for f in group:
            (dest / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / f, dest / f)
        git("add", "--", *group, cwd=dest)
        env = dict(base, GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=email, GIT_AUTHOR_DATE=date,
                   GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=email, GIT_COMMITTER_DATE=date)
        git("-c", "commit.gpgsign=false", "commit", "-q", "-m", f"Docs as of {date}", cwd=dest, env=env)


def start_server(checkout: Path, data: Path) -> tuple[subprocess.Popen, str]:
    proc = subprocess.Popen([sys.executable, "-m", "app", "local", str(checkout), "--no-browser", "--data", str(data)],
                            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    found: list[str] = []
    lines: list[str] = []

    def read():
        for line in proc.stdout:
            lines.append(line)
            if line.startswith("Open: ") and not found:
                found.append(line.split(" ", 1)[1].strip())
    t = threading.Thread(target=read, daemon=True)
    t.start()
    for _ in range(300):
        if found or proc.poll() is not None:
            break
        time.sleep(0.1)
    if not found:
        proc.kill()
        raise SystemExit("the docs editor didn't start:\n" + "".join(lines))
    return proc, found[0]


def export_zip(url: str, dest: Path, locale: str) -> None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("Playwright is needed to build the site: python3 -m pip install playwright && python3 -m playwright install chromium")
    exe = os.environ.get("DE_CHROMIUM")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=exe) if exe else pw.chromium.launch()
        try:
            page = browser.new_context(locale=locale, accept_downloads=True).new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            button = page.locator("button.site-export")
            button.wait_for(state="visible", timeout=30_000)
            with page.expect_download(timeout=300_000) as dl:
                button.click()
            dl.value.save_as(dest)
            if errors:
                raise SystemExit("the page reported errors:\n" + "\n".join(errors))
        finally:
            browser.close()


def unpack(zip_path: Path, out: Path) -> list[str]:
    if out.exists():
        if any(out.iterdir()) and not (out / ".nojekyll").exists():
            raise SystemExit(f"{out} exists and isn't an earlier build (no .nojekyll in it): not replacing it")
        shutil.rmtree(out)
    out.mkdir(parents=True)
    pages = []
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            parts = PurePosixPath(info.filename).parts[1:]       # drop the zip's top folder
            if not parts or info.is_dir():
                continue
            if any(p in ("", ".", "..") for p in parts) or PurePosixPath(info.filename).is_absolute():
                raise SystemExit(f"unexpected path in the export: {info.filename}")
            target = out.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(info))
            if target.suffix == ".html":
                pages.append("/".join(parts))
    (out / ".nojekyll").write_text("")      # serve the files as they are, without Jekyll
    return pages


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--src", type=Path, default=ROOT / "docs", help="the Markdown folder (default: docs/)")
    ap.add_argument("--out", type=Path, default=ROOT / "_site", help="where the site goes (default: _site/)")
    ap.add_argument("--name", default="Docs editor", help="the site's name, shown top left and in titles")
    ap.add_argument("--locale", default="en-GB", help="the language dates are written in")
    ap.add_argument("--allow-broken", action="store_true", help="build even with links or pictures that go nowhere")
    ap.add_argument("--no-app", action="store_true", help="leave out the standalone editor (app/)")
    ap.add_argument("--no-features", action="store_true", help="leave out the feature site (features/)")
    args = ap.parse_args()
    if "/" in args.name or args.name.startswith("."):
        raise SystemExit("--name can't contain / or start with a dot")

    with tempfile.TemporaryDirectory(prefix="docs-pages-") as tmp:
        tmp = Path(tmp)
        checkout = tmp / args.name
        make_checkout(args.src.resolve(), checkout)
        proc, url = start_server(checkout, tmp / "data")
        try:
            export_zip(url, tmp / "site.zip", args.locale)
        finally:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
        out = args.out.resolve()
        pages = unpack(tmp / "site.zip", out)

    broken = []
    for rel in pages:
        text = (out / rel).read_text(encoding="utf-8")
        for mark in BROKEN:
            if mark in text:
                broken.append(f"{rel}: {'a link to something outside the site' if 'title' in mark else 'a picture that was not found'}")
    print(f"Built {len(pages)} pages into {out}")
    if not args.no_app:
        if (out / "app").exists():
            raise SystemExit("the documentation has its own app/ folder, where the standalone editor goes: rename it or use --no-app")
        files = build_standalone.build(out / "app")
        print(f"Built the standalone editor ({len(files)} files) into {out / 'app'}")
    if broken:
        print("\n".join(broken), file=sys.stderr)
        if not args.allow_broken:
            raise SystemExit(f"{len(broken)} broken links or pictures (--allow-broken builds anyway)")
    if not (args.no_app or args.no_features) and args.src.resolve() == ROOT / "docs":
        if (out / "features").exists():
            raise SystemExit("the documentation has its own features/ folder, where the feature site goes: rename it or use --no-features")
        print(f"Built the feature site ({len(build_features.build(out, start_server))} pages) into {out / 'features'}")


if __name__ == "__main__":
    main()
