"""Pictures of the docs editor for the feature site: the app itself, on a small made-up handbook.

The Markdown in app/features/demo/ becomes a git repository with a few colleagues' commits in it; the
docs editor is started on a checkout of it, in local mode, and a headless Chromium goes through the
screens worth showing. Each is taken in the light and in the dark theme. So the pictures always
show the version they are published with: a renamed button or a new look needs no new screenshots,
and a screen that is gone fails the build.

The login page is that of a server for a git host, one per kind of host; it asks the host nothing
until somebody presses its button, so no host is needed.

build_features.py runs this (it needs Playwright, like build_pages.py).
"""

import base64
import datetime
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEMO = Path(__file__).resolve().parents[1] / "features" / "demo"
SIZE = {"width": 1280, "height": 800}
SCALE = 1.5  # sharp on most screens, at half the bytes of 2
ME, NOOR, MIKA, SAM = "Alex", "Noor", "Mika", "Sam"

VISITORS = """# Visitors without a booking

Somebody ties up and has not booked. That is fine: there is room for them until six.

1. Ask how long they stay.
2. Look for a free berth on the map.
3. Make the booking for them.
"""
BUILD = "    merge([Merge]) --> build[Build]\n    build --> tests{Tests pass?}\n"


def git(*args, cwd, who=ME, days=0.0) -> str:
    at = (datetime.datetime.now().astimezone() - datetime.timedelta(days=days)).isoformat(timespec="seconds")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    mail = f"{who.lower()}@example.com"
    env.update(GIT_AUTHOR_NAME=who, GIT_AUTHOR_EMAIL=mail, GIT_AUTHOR_DATE=at, GIT_COMMITTER_NAME=who, GIT_COMMITTER_EMAIL=mail, GIT_COMMITTER_DATE=at)
    p = subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=cwd, env=env, capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(f"git {' '.join(args)}: {p.stderr.strip()}")
    return p.stdout.strip()


class Demo:
    """The handbook: `work` is Alex's checkout, `other` is where the colleagues commit to main."""

    def __init__(self, tmp: Path):
        self.bare, self.other, self.work = tmp / "handbook.git", tmp / "other", tmp / "Harbour handbook"
        git("init", "-q", "--bare", "-b", "main", str(self.bare), cwd=tmp)
        git("clone", "-q", str(self.bare), str(self.other), cwd=tmp)
        git("checkout", "-q", "-B", "main", cwd=self.other)
        today = datetime.date.today()
        dates = {"REVIEW_PAST": today - datetime.timedelta(days=24), "REVIEW_SOON": today + datetime.timedelta(days=19), "REVIEW_LATER": today + datetime.timedelta(days=300)}
        pages = {}
        for p in sorted(DEMO.rglob("*.md")):
            text = p.read_text(encoding="utf-8")
            for k, d in dates.items():
                text = text.replace(k, d.isoformat())
            pages[p.relative_to(DEMO).as_posix()] = text
        late = {"ops/backups.md": pages["ops/backups.md"], "product/glossary.md": pages["product/glossary.md"]}
        first = {("guide/laptop.md" if p == "start/setup.md" else p): t for p, t in pages.items() if p not in late}
        first["ops/on-call.md"] = first["ops/on-call.md"].replace("You carry the phone, not the whole company.", "")
        self.publish(first, "Move the handbook to git", NOOR, 63)
        self.publish({"product/glossary.md": late["product/glossary.md"]}, "Explain the words we use", NOOR, 20)
        (self.other / "start").mkdir(exist_ok=True)
        git("mv", "guide/laptop.md", "start/setup.md", cwd=self.other)
        self.publish({}, "Bring everything for new people together", NOOR, 9)
        self.publish({"ops/on-call.md": pages["ops/on-call.md"]}, "On call: say what the job is not", SAM, 3)
        self.publish({"ops/backups.md": late["ops/backups.md"]}, "Describe the nightly backup", SAM, 1)
        self.pages = pages
        git("clone", "-q", str(self.bare), str(self.work), cwd=tmp)
        git("config", "user.name", ME, cwd=self.work)
        git("config", "user.email", "alex@example.com", cwd=self.work)

    def publish(self, files: dict, message: str, who: str, days: float) -> None:
        for p, text in files.items():
            (self.other / p).parent.mkdir(parents=True, exist_ok=True)
            (self.other / p).write_text(text, encoding="utf-8")
        git("add", "-A", cwd=self.other)
        git("commit", "-q", "-m", message, cwd=self.other, who=who, days=days)
        git("push", "-q", "origin", "HEAD:main", cwd=self.other)


class Camera:
    def __init__(self, browser, page, out: Path):
        self.page, self.out, self.taken = page, out, {}
        self.press = browser.new_page()  # turns PNG into WebP, a tenth of the size

    def shoot(self, name: str, clip: dict | None = None) -> None:
        for theme in ("light", "dark"):
            self.page.emulate_media(color_scheme=theme, reduced_motion="reduce")
            self.page.wait_for_timeout(250)
            png = self.page.screenshot(clip=clip, animations="disabled", caret="hide")
            data, w, h = self.press.evaluate("""async src => {
                const im = new Image(); im.src = src; await im.decode();
                const c = document.createElement('canvas'); c.width = im.width; c.height = im.height;
                c.getContext('2d').drawImage(im, 0, 0);
                return [c.toDataURL('image/webp', .86).split(',')[1], im.width, im.height];
            }""", "data:image/png;base64," + base64.b64encode(png).decode())
            (self.out / f"{name}-{theme}.webp").write_bytes(base64.b64decode(data))
            self.taken[name] = (w, h)
        self.page.emulate_media(color_scheme="light", reduced_motion="reduce")


def take(url: str, demo: Demo, browser, out: Path) -> dict:
    """Every picture into `out`; {name: (width, height)}. `url` logs in to a server on demo.work."""
    out.mkdir(parents=True, exist_ok=True)
    ctx = browser.new_context(viewport=SIZE, device_scale_factor=SCALE, locale="en-GB", reduced_motion="reduce")
    ctx.set_default_timeout(15_000)
    p = ctx.new_page()
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    cam = Camera(browser, p, out)
    base = re.match(r"https?://[^/]+", url)[0]

    def site(path, heading):
        p.goto(base + path)
        p.locator(".site-doc h1", has_text=heading).wait_for()

    def edit(path, name, view="edit"):
        p.goto(base + path + "?edit")
        p.wait_for_function("n => document.querySelector('#docName')?.textContent === n", arg=name)
        p.wait_for_selector("html[data-ready]", state="attached")
        p.locator(f"button[data-view={view}]").click()
        # The view puts the caret back in the next frame, which can be late: not over one set here.
        p.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")

    def caret(after, more=""):
        """The caret behind some text of the page, then type `more`."""
        p.locator("#editor").evaluate("(e, t) => { const i = e.value.indexOf(t) + t.length; e.focus(); e.setSelectionRange(i, i); }", after)
        if more:
            p.keyboard.type(more)

    def replace(old, new):
        p.locator("#editor").evaluate("""(e, [a, b]) => {
            const i = e.value.indexOf(a);
            if (i < 0) throw new Error('not on the page: ' + a);
            e.focus(); e.setSelectionRange(i, i + a.length); document.execCommand('insertText', false, b);
        }""", [old, new])

    # ---- reading ----
    p.goto(url)
    p.locator(".site-doc h1").wait_for()
    site("/docs/ops/", "Running Harbour")
    p.locator(".site-follow").click()
    site("/docs/ops/on-call", "On call")
    cam.shoot("page")
    site("/health", "Documentation health")
    cam.shoot("health")
    site("/docs/ops/on-call?history", "History of On call")
    site(p.locator(".site-versions a").nth(1).get_attribute("href") + "&show=changes", "History of On call")
    p.locator(".site-diff .add").first.wait_for()
    cam.shoot("history")
    site("/changes", "What’s new")
    cam.shoot("news")

    # ---- writing ----
    edit("/docs/ops/releasing", "Releasing", "split")
    p.locator("#preview svg.mm-svg").first.wait_for()
    cam.shoot("editor")
    edit("/docs/ops/releasing", "Releasing", "visual")
    p.locator("#visual svg.mm-svg").first.wait_for()
    p.locator("#visual p").first.click()
    p.evaluate("""words => {
        const text = document.querySelector('#visual p').firstChild, i = text.data.indexOf(words), s = getSelection();
        s.setBaseAndExtent(text, i, text, i + words.length);
    }""", "if it goes wrong")
    p.locator("#visualText").wait_for()
    cam.shoot("select")
    # The same for a shared link: in the shape and the format that other sites and chats take.
    p.set_viewport_size({"width": 1200, "height": 630})
    p.screenshot(path=out / "share.jpg", type="jpeg", quality=86, scale="css", animations="disabled", caret="hide")
    p.set_viewport_size(SIZE)
    p.keyboard.press("ArrowRight")
    p.locator("#visual td", has_text="on call").click()
    p.locator("#visualTable").wait_for()
    cam.shoot("visual")
    edit("/docs/product/bookings", "How a booking works")
    caret("the harbour master says yes or no.\n", "\n/ta")
    p.locator(".mc-pop").wait_for()
    cam.shoot("commands")
    p.keyboard.press("Escape")
    for _ in "\n/ta":
        p.keyboard.press("Backspace")
    replace("    Paid --> [*]\n", "    Paid --> Moored: boat arrives\n    Moored --> [*]\n")
    p.locator(".mm-float svg.mm-svg").wait_for()
    p.wait_for_timeout(600)
    cam.shoot("diagram")
    p.keyboard.press("Escape")
    p.locator("#moreBtn").click()
    p.get_by_role("menuitem", name=re.compile("^Link graph")).click()
    p.locator("#graphCanvas").wait_for()
    p.wait_for_timeout(1500)
    cam.shoot("graph")
    p.keyboard.press("Escape")
    edit("/docs/ops/releasing", "Releasing")
    p.locator("#presentBtn").click()
    p.locator(".present .pr-stage").wait_for()
    p.keyboard.press("ArrowRight")
    p.locator(".present .pr-stage svg.mm-svg").wait_for()
    p.wait_for_timeout(2600)  # its controls fade
    cam.shoot("slides")
    p.keyboard.press("Escape")

    # ---- git: Alex and Mika both change the pipeline ----
    mine = BUILD.replace("Tests pass?", "Tests and<br>checks pass?")
    replace(BUILD, mine)
    replace("Tell people in #releases.", "Tell people in #releases, and say why.")
    p.wait_for_timeout(1800)
    p.locator("#newBtn").click()
    p.wait_for_function("() => document.querySelector('#editor').value === ''")
    p.locator("#editor").evaluate("(e, t) => { e.focus(); document.execCommand('insertText', false, t); }", VISITORS)
    p.wait_for_function("() => document.querySelector('#gitLabel').textContent === 'Publish · 3 pages'")  # with the bookings of before
    edit("/docs/ops/releasing", "Releasing", "visual")
    p.locator("#visual svg.mm-svg").first.wait_for()
    p.locator("#changesBtn").click()
    p.locator("#changesPane .add").first.wait_for()
    cam.shoot("changes")
    p.get_by_role("button", name="All pages").click()
    p.locator(".all-dlg .add").first.wait_for()
    cam.shoot("all")
    p.keyboard.press("Escape")
    p.locator("#changesBtn").click()
    p.locator("button[data-view=edit]").click()
    p.wait_for_function("() => /Publish · /.test(document.querySelector('#gitLabel').textContent)")
    p.locator("#gitBtn").click()
    p.locator(".pub-row").first.click()
    p.locator(".pub-diff .add").first.wait_for()
    p.locator("#pubTitle").fill("Releasing: the checks count too")
    p.wait_for_function("() => ![...document.querySelectorAll('.toast')].some(t => t.checkVisibility({ opacityProperty: true }))")
    cam.shoot("publish")
    p.keyboard.press("Escape")
    theirs = demo.pages["ops/releasing.md"].replace("build[Build]\n", "build[Build and sign]\n").replace("before three o'clock", "before two o'clock")
    demo.publish({"ops/releasing.md": theirs}, "Releases are signed now", MIKA, 0)
    p.locator("#gitBtn").click()
    p.locator("#pubDetails summary").click()
    p.get_by_role("button", name="Check for updates").click()
    p.locator(".pub-note").wait_for()
    p.keyboard.press("Escape")
    p.locator("#gitBar").get_by_role("button", name="Update now").click()
    p.locator(".merge-dlg .mg-conflict .mg-theirs svg.mm-svg").wait_for()
    cam.shoot("conflict")
    ctx.close()
    if errors:
        raise SystemExit("the app reported errors while its pictures were taken:\n" + "\n".join(errors))
    return cam.taken


def take_logins(browser, out: Path, tmp: Path) -> dict:
    """The login page of a server for GitHub and of one for Azure DevOps."""
    sys.path.insert(0, str(ROOT))
    from app.server.app import App
    from app.server.config import Config
    from app.server.httpserver import Server

    taken = {}
    (tmp / "client-secret").write_text("not a secret, and never used\n")
    for name, kind, url, tenant in (("login-github", "github", "https://git.example.com/harbour/handbook", ""),
                                    ("login-azure", "azure", "https://dev.azure.com/contoso/Docs/_git/handbook", "contoso.onmicrosoft.com")):
        app = App(Config(mode="server", bind="127.0.0.1", port=0, data_dir=str(tmp / name), public_hosts=["127.0.0.1"], kind=kind, upstream_url=url,
                         site_title="Harbour handbook", login_methods=["oauth", "token"], client_id="harbour", client_secret_file=str(tmp / "client-secret"), tenant=tenant))
        srv = Server(("127.0.0.1", 0), app)
        app.port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            ctx = browser.new_context(viewport={"width": 460, "height": 440}, device_scale_factor=2, locale="en-GB", reduced_motion="reduce")
            p = ctx.new_page()
            p.goto(f"http://127.0.0.1:{app.port}/")
            p.locator(".host-logo").first.wait_for()
            cam = Camera(browser, p, out)
            cam.shoot(name)
            taken |= cam.taken
            ctx.close()
        finally:
            srv.shutdown()
            srv.server_close()
    return taken


def shoot(out: Path, tmp: Path, start_server) -> dict:
    """Start the app on the demo, take the pictures, stop it. start_server: build_pages.py's."""
    from playwright.sync_api import sync_playwright

    demo = Demo(tmp)
    proc, url = start_server(demo.work, tmp / "demo-data")
    exe = os.environ.get("DE_CHROMIUM")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=exe) if exe else pw.chromium.launch()
            try:
                return take(url, demo, browser, out) | take_logins(browser, out, tmp)
            finally:
                browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(tmp / "demo-data", ignore_errors=True)
