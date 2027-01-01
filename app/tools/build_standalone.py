"""Build the standalone editor: the docs editor with no server, as an installable web app.

It is the same editor (app/web/editor/), with the modules that talk to the server replaced by the
ones in app/standalone/: pages are kept in the browser (a folder of files in IndexedDB) or, where
the browser can open one, in a folder on your disk. There is no git, login or read-mode site.
A manifest, icons and a service worker make it installable and let it start offline.

    python3 app/tools/build_standalone.py               # -> _site/app/
    python3 app/tools/build_standalone.py --out /tmp/app

The output is plain static files with no build step left to do: serve the folder over HTTPS (GitHub
Pages does) or from localhost (python3 -m http.server). Opened as a file:// page it cannot load its
modules. build_pages.py runs this, so the published documentation site carries the app at app/.

Nothing is downloaded and nothing but the Python standard library is used.
"""

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "app" / "web"
EDITOR = WEB / "editor"
STANDALONE = ROOT / "app" / "standalone"
MARK = ".docs-editor-app"        # marks an output folder this script made (and may replace)

# The server's policy (app/server/app.py), as a <meta>, since a static host sends none. connect-src
# also allows data: and blob:, which the editor fetches for pictures it shows (the server's pages
# never fetch those). frame-ancestors can't be set from a <meta>.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; "
       "img-src 'self' data: blob: https: http:; font-src 'self'; connect-src 'self' data: blob:; "
       "worker-src 'self'; manifest-src 'self'; media-src 'self' blob:; frame-src 'none'; "
       "object-src 'none'; base-uri 'none'; form-action 'none'")

HEAD = f"""<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="description" content="A Markdown documentation editor that keeps its pages in your browser or in a folder on your disk.">
<link rel="manifest" href="manifest.json">
<link rel="icon" type="image/png" sizes="192x192" href="icon-192.png">
<link rel="apple-touch-icon" href="icon-192.png">
<link rel="stylesheet" href="editor/editor.css">
<script src="boot.js"></script>
<script type="module" src="editor/editor.js"></script>
"""

# Static imports and re-exports of a module in the same folder: import … from './x.js', import './x.js',
# export … from './x.js'. Dynamic import() is left alone (the standalone app never reaches the one
# the editor has: the site export).
IMPORT = re.compile(r"""^\s*(?:import\s*['"](\.{1,2}/[^'"]+)['"]|(?:import|export)\b[^'"]*?\bfrom\s*['"](\.{1,2}/[^'"]+)['"])""", re.M)


def source(name: str) -> Path:
    """A module's file: the standalone stand-in if there is one, else the editor's own."""
    own = STANDALONE / name
    return own if own.is_file() else EDITOR / name


def modules() -> dict[str, Path]:
    """Every module editor.js needs, by name, following static imports."""
    found, todo = {}, ["editor.js"]
    while todo:
        name = todo.pop()
        if name in found:
            continue
        path = source(name)
        if not path.is_file():
            raise SystemExit(f"{name} is imported but neither app/standalone/ nor app/web/editor/ has it")
        found[name] = path
        for spec in (a or b for a, b in IMPORT.findall(path.read_text(encoding="utf-8"))):
            if not spec.startswith("./") or "/" in spec[2:]:
                raise SystemExit(f"{path.relative_to(ROOT)} imports {spec}: the standalone app only has the editor's own folder")
            todo.append(spec[2:])
    return found


def page() -> str:
    """index.html: the editor's page, without the site, the git styles or the server's paths (HEAD has an icon of its own)."""
    html = (WEB / "editor.html").read_text(encoding="utf-8")
    links = re.findall(r'^<(?:link rel="(?:stylesheet|icon)"(?: type="image/png")? href|script type="module" src)="/static/[^"]+"[^>]*>(?:</script>)?\n', html, re.M)
    if not any("editor/editor.css" in l for l in links) or not any("site/site.js" in l for l in links):
        raise SystemExit("editor.html no longer loads /static/editor/editor.css and site.js (which loads the editor) the way this script expects")
    for l in links:
        html = html.replace(l, "", 1)
    for old, new in (("</head>", HEAD + "</head>"),
                     ('<body class="mode-site">', '<body class="mode-edit">'),
                     ('<div class="site" id="site"></div>\n', "")):
        if html.count(old) != 1:
            raise SystemExit(f"editor.html changed: expected {old!r} once")
        html = html.replace(old, new)
    if "/static/" in html or "/api/" in html:
        raise SystemExit("editor.html still names a server path (/static/ or /api/) after the rewrite")
    return html


def build(out: Path) -> list[str]:
    """Write the app into `out` (replacing an earlier build there) and return its files."""
    if out.exists():
        if any(out.iterdir()) and not (out / MARK).exists():
            raise SystemExit(f"{out} exists and isn't an earlier build (no {MARK} in it): not replacing it")
        shutil.rmtree(out)
    (out / "editor").mkdir(parents=True)

    files = {"index.html": page().encode("utf-8")}
    for name, path in sorted(modules().items()):
        files[f"editor/{name}"] = path.read_bytes()
    files["editor/editor.css"] = (EDITOR / "editor.css").read_bytes()
    for name in ("boot.js", "manifest.json", "icon-192.png", "icon-512.png", "icon-maskable-512.png"):
        files[name] = (STANDALONE / name).read_bytes()
    json.loads(files["manifest.json"])           # a broken manifest silently stops installs

    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode() + b"\0" + files[name] + b"\0")
    version = digest.hexdigest()[:12]
    assets = ["./"] + [f"./{n}" for n in sorted(files)]
    sw = (STANDALONE / "sw.js").read_text(encoding="utf-8")
    for old, new in (("const VERSION = 'dev';", f"const VERSION = '{version}';"),
                     ("const ASSETS = ['./', './index.html'];", "const ASSETS = " + json.dumps(assets) + ";")):
        if sw.count(old) != 1:
            raise SystemExit(f"sw.js changed: expected {old!r} once")
        sw = sw.replace(old, new)
    files["sw.js"] = sw.encode("utf-8")

    for name, data in files.items():
        (out / name).write_bytes(data)
    (out / MARK).write_text(version + "\n")
    return sorted(files)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=ROOT / "_site" / "app", help="where the app goes (default: _site/app/)")
    args = ap.parse_args()
    out = args.out.resolve()
    names = build(out)
    print(f"Built the standalone editor ({len(names)} files) into {out}")


if __name__ == "__main__":
    main()
