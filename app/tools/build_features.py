"""Build the feature site: what the docs editor does, for people who are looking for one.

A few hand-written pages (app/features/pages/) in one template, looking like the editor because they
use its stylesheet, icons and buttons, with pictures of the app itself (feature_shots.py) and a
piece of the real thing to try: demo.js runs the editor's own Markdown and diagram code.

    python3 app/tools/build_features.py                 # into _site/features/, beside a built site
    python3 app/tools/build_features.py --keep-shots    # the pages only, with the pictures of last time

build_pages.py runs this, so the published site has it at features/, next to the documentation and
the standalone editor (app/), whose files it uses. It fails on a link that leads nowhere.

A page starts with `title:`, `nav:` and `description:` lines up to a `---`; then HTML, with
{{icon:name}} for an icon of the editor and {{shot:name|what it shows}} for a picture.
"""

import argparse
import html
import json
import re
import shutil
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feature_shots  # noqa: E402  (beside this file)

ROOT = Path(__file__).resolve().parents[2]
FEATURES = ROOT / "app" / "features"
PAGES = ("index", "writing", "reading", "teamwork", "running")
SIZES = "shots.json"
ADDRESS = "https://bameschot.github.io/md-editor/features/"  # where it is published: a shared link's picture needs the whole address


def icons() -> dict[str, str]:
    """The editor's icons, by name, as inline SVG."""
    sprite = (ROOT / "app" / "web" / "site.html").read_text(encoding="utf-8")
    return {name: f'<svg class="ic" viewBox="{box}" aria-hidden="true">{body}</svg>'
            for name, box, body in re.findall(r'<symbol id="i-([a-z-]+)" viewBox="([^"]+)">(.*?)</symbol>', sprite, re.S)}


def read_page(name: str) -> tuple[dict, str]:
    head, sep, body = (FEATURES / "pages" / f"{name}.html").read_text(encoding="utf-8").partition("\n---\n")
    meta = dict(line.split(": ", 1) for line in head.splitlines())
    if not sep or set(meta) != {"title", "nav", "description"}:
        raise SystemExit(f"{name}.html must start with title:, nav: and description: lines, then ---")
    return meta, body


def picture(name: str, says: str, sizes: dict, first: bool) -> str:
    if name not in sizes:
        raise SystemExit(f"there is no picture called {name!r}: feature_shots.py takes {', '.join(sorted(sizes))}")
    w, h = sizes[name]
    says = html.escape(says, quote=True)
    return (f'<a class="f-shot f-shot-{name}" href="shots/{name}-light.webp" title="Open the picture full size"><picture>'
            f'<source srcset="shots/{name}-dark.webp" media="(prefers-color-scheme: dark)">'
            f'<img src="shots/{name}-light.webp" width="{w}" height="{h}" alt="{says}"{"" if first else " loading=lazy"}></picture></a>')


def render(name: str, metas: dict, body: str, sizes: dict) -> str:
    svg, shots = icons(), [0]

    def fill(m):
        kind, arg = m[1], m[2]
        if kind == "icon":
            if arg not in svg:
                raise SystemExit(f"{name}.html: the editor has no icon {arg!r}")
            return svg[arg]
        shot, _, says = arg.partition("|")
        if not says:
            raise SystemExit(f"{name}.html: say what the picture {shot!r} shows")
        shots[0] += 1
        return picture(shot, says, sizes, name == "index" and shots[0] == 1)

    nav = "".join(f'<a href="{p}.html"{" aria-current=page" if p == name else ""}>{html.escape(metas[p]["nav"])}</a>' for p in PAGES)
    out = (FEATURES / "template.html").read_text(encoding="utf-8")
    for k, v in {"title": html.escape(metas[name]["title"]), "description": html.escape(metas[name]["description"], quote=True), "nav": nav, "body": body,
                 "address": ADDRESS + ("" if name == "index" else f"{name}.html"), "site": ADDRESS}.items():
        out = out.replace("{{" + k + "}}", v)
    out = re.sub(r"\{\{(icon|shot):([^{}]+)\}\}", fill, out)
    if "{{" in out:
        raise SystemExit(f"{name}.html: something in {{{{…}}}} was not filled in: {out[out.index('{{'):][:60]}")
    return out


class Links(HTMLParser):
    def __init__(self, text: str):
        super().__init__()
        self.to, self.ids = [], set()
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k in ("href", "src", "srcset") and v:
                self.to.append(v)
            elif k == "id" and v:
                self.ids.add(v)


def check_links(out: Path) -> list[str]:
    """What the pages link to on this site and isn't there."""
    bad, seen = [], {}

    def ids(p: Path) -> set:
        if p not in seen:
            seen[p] = Links(p.read_text(encoding="utf-8")).ids
        return seen[p]

    for name in PAGES:
        page = out / f"{name}.html"
        for to in Links(page.read_text(encoding="utf-8")).to:
            if re.match(r"[a-z]+:", to):
                continue
            path, _, frag = to.partition("#")
            at = (page.parent / path).resolve() if path else page
            if at.is_dir():
                at = at / "index.html"
            if not at.is_file() or (frag and frag not in ids(at) and "h-" + frag not in ids(at)):
                bad.append(f"features/{name}.html: {to}")
    return bad


def link_back(site: Path) -> None:
    """The documentation's pages get a link to this site, above the line that says when they were made."""
    for page in site.rglob("*.html"):
        if page.relative_to(site).parts[0] in ("app", "features"):
            continue
        text = page.read_text(encoding="utf-8")
        up = "../" * (len(page.relative_to(site).parts) - 1)
        mark = '<div class="site-side-foot">'
        if mark in text and "site-tour" not in text:
            page.write_text(text.replace(mark, f'{mark}<p class="site-synced site-tour"><a href="{up}features/index.html">What it does, with pictures</a></p>', 1), encoding="utf-8")


def renderer(site: Path) -> str:
    """render.js, which the standalone app doesn't need, using the parser that app has."""
    text = (ROOT / "app" / "web" / "editor" / "render.js").read_text(encoding="utf-8")
    for spec in re.findall(r"from '\./([^']+)'", text):
        if not (site / "app" / "editor" / spec).is_file():
            raise SystemExit(f"render.js imports {spec}, which the standalone app doesn't have")
    return text.replace("from './", "from '../app/editor/")


def build(site: Path, start_server, keep_shots: bool = False) -> list[str]:
    """Write features/ into `site`, a folder build_pages.py made (with app/ in it); its pages."""
    if not (site / "app" / "editor" / "editor.css").is_file():
        raise SystemExit(f"{site} has no app/: the feature site uses the standalone editor's files (build_pages.py builds both)")
    out = site / "features"
    if not (keep_shots and (out / "shots" / SIZES).is_file()):
        if out.exists():
            shutil.rmtree(out)
        with tempfile.TemporaryDirectory(prefix="docs-features-") as tmp:
            sizes = feature_shots.shoot(out / "shots", Path(tmp), start_server)
        (out / "shots" / SIZES).write_text(json.dumps(sizes))
    sizes = json.loads((out / "shots" / SIZES).read_text())
    pages = {name: read_page(name) for name in PAGES}
    metas = {name: meta for name, (meta, _) in pages.items()}
    for name, (_, body) in pages.items():
        (out / f"{name}.html").write_text(render(name, metas, body, sizes), encoding="utf-8")
    for f in ("features.css", "demo.js"):
        shutil.copyfile(FEATURES / f, out / f)
    (out / "render.js").write_text(renderer(site), encoding="utf-8")
    link_back(site)
    bad = check_links(out)
    if bad:
        raise SystemExit("\n".join(bad) + f"\n{len(bad)} broken links on the feature site")
    return [f"{n}.html" for n in PAGES]


def main() -> None:
    import build_pages

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--site", type=Path, default=ROOT / "_site", help="a site build_pages.py built (default: _site/)")
    ap.add_argument("--keep-shots", action="store_true", help="use the pictures that are there")
    args = ap.parse_args()
    site = args.site.resolve()
    print(f"Built the feature site ({len(build(site, build_pages.start_server, args.keep_shots))} pages) into {site / 'features'}")


if __name__ == "__main__":
    main()
