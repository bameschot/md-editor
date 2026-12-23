"""The one-time port of md-editor/md-editor.html into app/web ES modules (md-editor is never changed).

A record of how the editor was made and of every change to md-editor's code. Running it again (from
the repo root) overwrites app/web/editor.html and app/web/editor/{editor.css,util.js,md.js,mm.js,
editor.js}, so changes made there since would be lost: use it to compare with a newer md-editor.
Every patch must match exactly once, so a changed reference fails loudly.
"""

import os
import sys

SRC = "md-editor/md-editor.html"
OUT = "app/web"
lines = open(SRC, encoding="utf-8").read().split("\n")


def L(a, b):
    """Lines a..b (1-based, inclusive)."""
    return "\n".join(lines[a - 1:b])


def expect(n, text):
    if lines[n - 1].strip() != text:
        sys.exit(f"line {n}: expected {text!r}, got {lines[n - 1]!r}")


expect(40, "<style>"); expect(945, "</style>"); expect(947, "<body>")
expect(2196, "<script>"); expect(2197, "(() => {"); expect(2198, "'use strict';")
expect(2218, "const MD = (() => {"); expect(3098, "})();")
expect(3105, "const MM = (() => {"); expect(5359, "})();")
expect(14212, "})();"); expect(14213, "</script>")


def patch(text, pairs, where):
    for old, new in pairs:
        n = text.count(old)
        if n != 1:
            sys.exit(f"{where}: {n} matches for {old[:90]!r}")
        text = text.replace(old, new)
    return text


HEADER = "// Ported from md-editor/md-editor.html (the reference, never edited). See app/web/editor/README.md.\n"

# ---- CSS ---------------------------------------------------------------------------------------
css = L(41, 944) + "\n"
os.makedirs(f"{OUT}/editor", exist_ok=True)
open(f"{OUT}/editor/editor.css", "w").write("/* Ported from md-editor/md-editor.html (the reference, never edited). */\n" + css)

# ---- MD and MM -----------------------------------------------------------------------------------
open(f"{OUT}/editor/util.js", "w").write(HEADER + L(2205, 2206).replace("const esc", "export const esc") + "\n")
md = L(2215, 3098).replace("const MD = (() => {", "export const MD = (() => {", 1)
open(f"{OUT}/editor/md.js", "w").write(HEADER + "import { esc } from './util.js';\n\n" + md + "\n")
mm = L(3100, 5359).replace("const MM = (() => {", "export const MM = (() => {", 1)
open(f"{OUT}/editor/mm.js", "w").write(HEADER + "import { esc } from './util.js';\nimport { MD } from './md.js';\n\n" + mm + "\n")

# ---- The app ------------------------------------------------------------------------------------
app = L(2199, 2204) + "\n" + L(2207, 2214) + "\n" + L(3099, 3099) + L(5360, 14211) + "\n"
app = app.replace("localStorage.", "store.")
app = app.replace("localStorage[", "store[")
app = patch(app, [
    # Storage probe: the store is the server's.
    ("try { store.setItem('md-editor:probe', '1'); store.removeItem('md-editor:probe'); }\n"
     "catch { setTimeout(() => toast('Local storage is unavailable, so documents will not be kept after you close this tab.'), 400); }\n", ""),
    # IndexedDB (history, pictures pasted before) is per account, never shared by users of one browser.
    ("indexedDB.open('md-editor', 3)", "indexedDB.open('docs-editor:' + session.user.account, 3)"),
    # The folder workspace is the server's working copy, always.
    ("const FS_OK = typeof window.showDirectoryPicker === 'function';", "const FS_OK = true;"),
    ("const url = URL.createObjectURL(r.file);", "const url = URL.createObjectURL(await r.file.blob());"),
    ("await blobToB64(r.file)", "await blobToB64(await r.file.blob())"),
    ("    catch (e) { if (turn === wsEntering) toast(`Could not read “${ws.name}”: ${e.message || e}`); ws = null; }\n",
     "    catch (e) {\n"
     "      if (turn === wsEntering) { toast(`Could not read “${ws.name}”: ${e.message || e}`); showGate('loading'); $('#emptyTitle').textContent = 'Could not open the documents'; $('#emptyText').textContent = 'Reload the page to try again.'; }\n"
     "      return;\n"
     "    }\n"),
    ("  b.title = !FS_OK ? '' : FS ? `Folder “${FS.name}” · switch storage` : 'Browser storage · switch storage';",
     "  b.title = `${FS ? FS.name : ''} · signed in as ${session.user.login}`;"),
    ("""$('#wsBtn').addEventListener('click', e => {
  if (!FS_OK) return;
  const cur = FS ? FS.id : null;
  openMenu(e.currentTarget, [
    { label: 'Browser storage', icon: cur ? 'file' : 'check', action: () => switchWorkspace(null) },
    ...wsSaved().map(w => ({ label: w.name, icon: w.id === cur ? 'check' : 'folder', action: () => switchWorkspace(w.id) })),
    '-',
    { label: 'Open folder…', icon: 'folder-plus', action: openFolder },
    FS && { label: `Remove “${FS.name}” from this list`, icon: 'x', action: () => forgetFolder(FS.id) },
  ]);
});""", """$('#wsBtn').addEventListener('click', e => {
  openMenu(e.currentTarget, [
    { label: `Log out ${session.user.login}`, icon: 'x', action: async () => { flushSave(); histFlush(); await fsQueue; await logout(); } },
  ]);
});"""),
    # Boot: open the working copy.
    ("const bootWs = FS_OK && settings.workspace ? wsSaved().find(w => w.id === settings.workspace) : null;\n"
     "if (bootWs) { FS = { id: bootWs.id, name: bootWs.name, root: null, ready: false, onDisk: new Map() }; docs = []; folders = []; }\n"
     "else settings.workspace = null;\n",
     "FS = { id: 'repo', name: root.name, root, ready: false, onDisk: new Map() }; docs = []; folders = [];\n"),
    ("if (FS) fsBoot();\n", "if (FS) { showGate('loading'); wsEnter({ id: 'repo', name: root.name, root }, true).then(() => { document.documentElement.dataset.ready = '1'; }); }\n"),
    # Repo format: a document's file is named from its title in kebab-case ("Setup guide" -> setup-guide.md).
    ("const docFileShown = d => FS && d.file && d.file !== fileNameOf(d, '.md') ? d.file : '';",
     "const docFileShown = d => FS && d.file && d.file !== fsDocName(d) ? d.file : '';"),
    ("  const fileFor = () => FS ? fsSafe(titleFull(d), 'Untitled') + '.md' : undefined;",
     "  const fileFor = () => FS ? fsDocName(d) : undefined;"),
    ("      if (!d.file) d.file = fsSafe(titleFull(d), 'Untitled') + '.md';",
     "      if (!d.file) d.file = fsDocName(d);"),
    ("const isDocItem = x => 'content' in x;",
     "const fsSlug = t => String(t).normalize('NFKD').replace(/[\\u0300-\\u036f]/g, '').toLowerCase()\n"
     "  .replace(/[^\\p{L}\\p{N}]+/gu, '-').replace(/^-+|-+$/g, '').slice(0, 80).replace(/-+$/, '') || 'untitled';\n"
     "const fsDocName = d => fsSlug(titleFull(d)) + '.md';\n"
     "const isDocItem = x => 'content' in x;"),
    # No service worker or install prompt here.
    ("!isStandalone() && !window.MDAndroid && { label: 'Install status'", "false && { label: 'Install status'"),
    # The stylesheet is a file now: export reads its source text from there.
    ("  const sheet = Array.from(document.styleSheets).find(sh => { try { return sh.ownerNode && sh.ownerNode.tagName === 'STYLE'; } catch { return false; } });\n"
     "  const src = sheet ? cssSourceRules(sheet.ownerNode) : [];\n",
     "  const src = cssSourceRules(CSS_SOURCE);\n"),
    ("$('#wsName').textContent = FS ? FS.name : 'MD Editor';", "$('#wsName').textContent = FS ? FS.name : 'Docs Editor';"),
    ("$('#docName').textContent = 'MD Editor'; $('#docSub').textContent = ''; document.title = 'MD Editor';",
     "$('#docName').textContent = 'Docs Editor'; $('#docSub').textContent = ''; document.title = 'Docs Editor';"),
    ("document.title = `${t} · MD Editor`;", "document.title = `${t} · Docs Editor`;"),
], "editor.js")

prelude = HEADER + """import { esc } from './util.js';
import { MD } from './md.js';
import { MM } from './mm.js';
import { session, store, root, logout } from './backend.js';

// Start-up record the ⋯ menu's diagnostics read (md-editor kept it in an inline script for its service worker).
const mdBoot = { errors: [], sw: 'not used', installPrompt: null, promptSeen: false };
// The stylesheet's source text, for HTML export (exportCss() copies rules from it).
const CSS_SOURCE = { textContent: await (await fetch('/static/editor/editor.css', { credentials: 'same-origin' })).text() };

"""
open(f"{OUT}/editor/editor.js", "w").write(prelude + app)

# ---- The page --------------------------------------------------------------------------------------
body = L(948, 2195)
page = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="referrer" content="no-referrer">
<title>Docs Editor</title>
<meta name="theme-color" content="#fcfcfb" id="themeColorMeta">
<link rel="stylesheet" href="/static/editor/editor.css">
<script type="module" src="/static/editor/editor.js"></script>
</head>
<body>
""" + body + "\n</body>\n</html>\n"
open(f"{OUT}/editor.html", "w").write(page)
print("ported:", {f: sum(1 for _ in open(f"{OUT}/{f}")) for f in ("editor.html", "editor/editor.css", "editor/md.js", "editor/mm.js", "editor/editor.js")})
