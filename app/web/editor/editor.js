// Ported from md-editor/md-editor.html (the reference, never edited). See app/web/editor/README.md.
import { esc } from './util.js';
import { MD } from './md.js';
import { MM } from './mm.js';
import { session, store, root, logout, config, standalone, filesKnown, filesMark, forgetListing, enterWork, workChanges, workNow, keep } from './backend.js';
import { accountMenu } from './account.js';
import { allChanges, canAsk, discardPage, helping, isChanged, publish, startGit } from './git.js';
import { createChanges } from './changes.js';
import { createComments } from './commentpane.js';
import { locate as locatePlace, nameOf, placeOf, readPage, rowOf, sourceOf, startsOf, trimmed } from './anchors.js';
import { commentsHtml, readComments, withCommentsOf, withoutComments } from './comments.js';
import { bridge } from './bridge.js';
import { diff3, diffLines, follower } from './diff.js';
import { api, sessions } from './api.js';
import { avatarsHtml, othersOn, setActive as presenceActive, startPresence, whoText } from './presence.js';
import { count as unsaved, settle, startOffline, sync as sendKept, waiting } from './offline.js';
import { mergePage } from './together.js';
import { exportPage as exportPageOf, navList } from './htmlexport.js';
import { makeZip } from './zip.js';
import { createVisual } from './visual.js';
import { createPart, createDetails } from './vpanels.js';
import { createTools } from './vtools.js';
import { markdownOf, putBoard, boardMd, keepBoard } from './vcopy.js';
import { altGr } from './vstruct.js';
import { picturesOf } from './pastepics.js';
// Used by those above only: named here so the browser fetches them along with those, not after reading them.
import './mdwrite.js';
import './vstruct.js';
import './vtable.js';
import './vfind.js';
import './vtype.js';
import './frontmatter.js';

// Start-up record the ⋯ menu's diagnostics read. The standalone app's boot.js fills it in (its service
// worker and the install prompt), as md-editor's inline script did; the server has neither.
const mdBoot = window.mdBoot || { errors: [], sw: 'not used', installPrompt: null, promptSeen: false };
// The stylesheet's source text, for HTML export (htmlexport.js copies rules from it).
const CSS_SOURCE = { textContent: await (await fetch(new URL('./editor.css', import.meta.url), { credentials: 'same-origin' })).text() };


/* =====================================================================
   Utils
   ===================================================================== */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
const isMac = /Mac|iPhone|iPad|iPod/.test(navigator.platform || navigator.userAgent);
const K = isMac ? { mod: '⌘', ctrl: '⌃', alt: '⌥', shift: '⇧', sep: '' } : { mod: 'Ctrl', ctrl: 'Ctrl', alt: 'Alt', shift: 'Shift', sep: '+' };
const combo = (...keys) => keys.map(k => K[k] || k).join(K.sep);
const icon = name => `<svg class="ic" aria-hidden="true"><use href="#i-${name}"/></svg>`;
// Letter/digit of a key press that works with Alt on every platform without hijacking AltGr characters.
const keyOf = e => (isMac ? e.code.replace(/^(Key|Digit)/, '') : e.key).toLowerCase();


/* =====================================================================
   Storage
   ===================================================================== */
const K_DOCS = 'md-editor:docs';
const K_SETTINGS = 'md-editor:settings';
const K_FOLDERS = 'md-editor:folders';
const DEFAULT_SETTINGS = { collapsed: [], theme: 'auto', view: 'split', mobileView: null, activeId: null, sidebar: true, sideTab: 'docs', seeded: false, split: 0.5, mmCurve: 'smooth',
  findCase: false, findWord: false, findRegex: false };

function readJSON(key, fallback) {
  try { const v = store.getItem(key); return v ? JSON.parse(v) : fallback; }
  catch { return fallback; }
}
function writeJSON(key, value) {
  try { store.setItem(key, JSON.stringify(value)); return null; }
  catch (e) { return e; }
}
const toTime = v => {
  if (typeof v === 'number' && Number.isFinite(v) && v > 0) return v;
  if (typeof v === 'string') { if (/^\d+$/.test(v)) return +v; const t = Date.parse(v); if (!isNaN(t)) return t; }
  return null;
};
function normDoc(d) {
  if (!d || typeof d !== 'object') return null;
  const content = typeof d.content === 'string' ? d.content : typeof d.body === 'string' ? d.body : typeof d.text === 'string' ? d.text : null;
  if (content === null) return null;
  const updated = toTime(d.updated) ?? toTime(d.updatedAt) ?? Date.now();
  return {
    id: typeof d.id === 'string' && d.id ? d.id : uid(),
    content: content.replace(/\r\n?/g, '\n'),
    created: toTime(d.created) ?? toTime(d.createdAt) ?? updated,
    updated,
    pinned: !!d.pinned,
    pinnedAt: toTime(d.pinnedAt) ?? 0,   // last pin/unpin/reorder; 0 = never (older data)
    pinRank: Number.isFinite(+d.pinRank) ? +d.pinRank : 0,   // place among the pinned items (low first; 0 = older data)
    deleted: !!d.deleted,                // in the trash
    deletedAt: toTime(d.deletedAt) ?? 0, // last move to / from the trash; 0 = never
    folder: typeof d.folder === 'string' && d.folder ? d.folder : null,
    movedAt: toTime(d.movedAt) ?? 0,     // last move between folders
    trashedWith: typeof d.trashedWith === 'string' && d.trashedWith ? d.trashedWith : null,   // folder it was trashed with
    goal: Number.isInteger(+d.goal) && +d.goal > 0 ? Math.min(+d.goal, 1e7) : 0,   // word target, 0 = none
    goalAt: toTime(d.goalAt) ?? 0,       // last change of the target
  };
}
function normFolder(f) {
  if (!f || typeof f !== 'object' || typeof f.id !== 'string' || !f.id) return null;
  const updated = toTime(f.updated) ?? Date.now();
  return {
    id: f.id, name: String(f.name || 'Folder').slice(0, 80),
    parent: typeof f.parent === 'string' && f.parent ? f.parent : null,
    created: toTime(f.created) ?? updated, updated,
    deleted: !!f.deleted, deletedAt: toTime(f.deletedAt) ?? 0,
    trashedWith: typeof f.trashedWith === 'string' && f.trashedWith ? f.trashedWith : null,
    pinned: !!f.pinned, pinnedAt: toTime(f.pinnedAt) ?? 0, pinRank: Number.isFinite(+f.pinRank) ? +f.pinRank : 0,
  };
}
// Pin state is merged separately from content: it changes without touching `updated`.
const pinStamp = d => d.pinnedAt || d.updated;
const stampOf = d => Math.max(d.updated, d.pinnedAt || 0, d.deletedAt || 0, d.movedAt || 0, d.goalAt || 0);
const TRASH_DAYS = 30;

/* =====================================================================
   State
   ===================================================================== */
let docs = (readJSON(K_DOCS, []) || []).map(normDoc).filter(Boolean);
let storedIds = new Set(docs.map(d => d.id));   // ids last known to be in storage, to tell remote deletes from local creates
let folders = (readJSON(K_FOLDERS, []) || []).map(normFolder).filter(Boolean);
let storedFolderIds = new Set(folders.map(f => f.id));
let settings = Object.assign({}, DEFAULT_SETTINGS, readJSON(K_SETTINGS, {}));
MM.setCurve(settings.mmCurve);   // diagram lines: 'smooth' or 'step' (right angles), see toggleMmCurve()
let active = null;            // the open document object
let lastHeadings = [], headingsStale = false, previewStale = false;
// The open document's headings; parsed on demand when the hidden preview skipped a render.
function headingsNow() {
  if (headingsStale && active) { lastHeadings = MD.parse(active.content).headings; headingsStale = false; }
  return lastHeadings;
}
const viewState = new Map();  // per-document caret + scroll, for this session
const collapsed = new Set(Array.isArray(settings.collapsed) ? settings.collapsed : []);   // collapsed folder ids

const app = $('#app'), editor = $('#editor'), preview = $('#preview'), previewPane = $('#previewPane'), editorPane = $('#editorPane');
const docList = $('#docList'), outlineEl = $('#outline'), search = $('#search');
const narrowMQ = matchMedia('(max-width: 760px)');
/* ---------- Tabs ----------
   Several documents open at once, each at most once. `tabs` holds their ids in order; `tabPreview` is the
   one preview tab (italic): a single click in the sidebar or a search result opens there, replacing the
   previous preview, and it becomes a normal tab when its document is edited, its tab or row is
   double-clicked, the tab is dragged, or a link is followed from it. openDoc(id, {tab}) files the document:
   'open' (default: a normal tab right after the active one), 'preview', 'bg' (a normal tab, not shown) or
   'keep' (tabs as they are, e.g. switching tabs). A document that already has a tab is switched to and
   its tab flashes. Tabs of trashed, purged or vanished documents close (tabGone() for the active one);
   closed tabs can be reopened (tabClosed). Saved in settings.tabs, per workspace through wsStash(). */
let tabs = [], tabPreview = null, tabClosed = [], tabFlash = null, tabHtml = '', tabSet = new Set(), tabShown = '', tabRaf = 0;
const tabDoc = id => docs.find(d => d.id === id && !d.deleted);
function tabsSave() { settings.tabs = { ids: tabs.slice(), preview: tabPreview, ...(workNow() ? { work: workNow() } : {}) }; saveSettings(); }
// Your own tabs wait while another branch is open (settings.ownTabs): most of their pages may not be in it.
function tabsLeave() { const t = settings.tabs; if (t && Array.isArray(t.ids) && !t.work) settings.ownTabs = { ids: t.ids, preview: t.preview, active: settings.activeId }; }
function tabsBack() {
  const t = settings.ownTabs;
  if (workNow() || !t) return null;
  delete settings.ownTabs;
  return t;
}
function tabsPrune() {
  const n = tabs.length;
  if (n) { const live = new Set(docs.filter(d => !d.deleted).map(d => d.id)); tabs = tabs.filter(id => live.has(id)); }
  if (tabPreview && !tabs.includes(tabPreview)) tabPreview = null;
  if (tabs.length !== n) tabsSave();
}
// Puts `id` among the tabs for openDoc() (see above).
function tabFile(id, mode) {
  if (mode === 'keep') { if (!tabs.includes(id)) { tabs.push(id); tabsSave(); } return; }
  const cur = active ? tabs.indexOf(active.id) : -1;
  if (tabs.includes(id)) {
    if (mode !== 'preview' && tabPreview === id) tabPreview = null;
    if (!active || active.id !== id || mode === 'bg') tabFlash = id;
  } else if (mode === 'preview' && tabPreview && tabs.includes(tabPreview)) {
    tabs[tabs.indexOf(tabPreview)] = id; tabPreview = id;
  } else {
    tabs.splice(cur < 0 ? tabs.length : cur + 1, 0, id);
    if (mode === 'preview') tabPreview = id;
    if (mode === 'bg') tabFlash = id;
  }
  tabsSave();
}
// A preview tab becomes a normal one.
function tabKeep(id) { if (id && tabPreview === id) { tabPreview = null; tabsSave(); renderTabs(); } }
// The tab next to `id` in `old` that is still open: the one after it, else the one before.
function tabNeighbour(old, id) {
  const i = old.indexOf(id);
  for (let k = i + 1; k < old.length; k++) if (tabs.includes(old[k])) return old[k];
  for (let k = i - 1; k >= 0; k--) if (tabs.includes(old[k])) return old[k];
  return null;
}
function closeTabs(ids) {
  const old = tabs.slice(), gone = new Set(ids.filter(id => old.includes(id)));
  if (!gone.size) return;
  tabs = old.filter(id => !gone.has(id));
  if (gone.has(tabPreview)) tabPreview = null;
  tabClosed = [...[...gone].reverse(), ...tabClosed.filter(x => !gone.has(x))].slice(0, 20);
  tabsSave();
  if (active && gone.has(active.id)) openDoc(tabNeighbour(old, active.id), { tab: 'keep' });
  else { renderTabs(); renderList(); }
}
const closeTab = id => closeTabs([id]);
// The active document was trashed, purged or vanished: show its neighbour tab, else nothing.
function tabGone() {
  const old = tabs.slice(), id = active && active.id;
  tabsPrune();
  openDoc((id && tabNeighbour(old, id)) || null, { tab: 'keep' });
}
function reopenTab() {
  while (tabClosed.length) {
    const id = tabClosed.shift();
    if (tabDoc(id) && !tabs.includes(id)) { openDoc(id, { focus: true }); return; }
  }
  toast('No closed tab to reopen.');
}
function stepTab(dir) {
  if (tabs.length < 2) return;
  const i = active ? tabs.indexOf(active.id) : -1;
  openDoc(tabs[(i + dir + tabs.length) % tabs.length], { tab: 'keep', focus: true });
}
// Open tabs, and the active one, as the app starts or enters a workspace (settings.tabs; before tabs
// existed: the last document).
function tabsStart() {
  if (workNow()) tabsLeave();
  const back = tabsBack(), t = back || settings.tabs;
  if (back) settings.activeId = back.active;
  if (t && Array.isArray(t.ids)) {
    tabs = t.ids.filter(id => tabDoc(id));
    tabPreview = tabs.includes(t.preview) ? t.preview : null;
    tabClosed = [];
    openDoc(tabs.includes(settings.activeId) ? settings.activeId : tabs[0] || null, { tab: 'keep' });
    return;
  }
  tabs = []; tabPreview = null; tabClosed = [];
  const start = docs.find(d => d.id === settings.activeId && !d.deleted) || sortedDocs()[0];
  openDoc(start ? start.id : null);
}
const tabList = $('#tabList');
function renderTabs() {
  tabsPrune();
  presenceActive(active && !active.deleted ? active._path : null);
  const h = tabs.map(id => {
    const d = tabDoc(id), t = titleOf(d), on = active && active.id === id;
    const where = FS ? d._path || '' : folderOf(d) ? folderPath(d.folder) : '';
    return `<div class="tab${on ? ' active' : ''}${tabPreview === id ? ' preview' : ''}" role="tab" aria-selected="${!!on}" tabindex="${on ? 0 : -1}" data-id="${esc(id)}" draggable="true"` +
      ` title="${esc(titleFull(d) + (where ? '\n' + where : '') + (tabPreview === id ? '\nPreview: double-click to keep it open' : ''))}">` +
      `<span class="tab-t">${esc(t)}</span>${avatarsHtml(d._path, esc)}<button type="button" class="tab-x" tabindex="-1" aria-label="Close ${esc(t)}">${icon('x')}</button></div>`;
  }).join('');
  tabSet = new Set(tabs);
  if (h !== tabHtml) { tabList.innerHTML = h; tabHtml = h; }
  app.classList.toggle('has-tabs', tabs.length > 0);
  // Scrolling the active tab into view reads layout. renderTabs() runs from every renderList(), often
  // right after the editor or preview changed, where that read forced a layout of the whole page
  // (40-80 ms with a 5,000-line document), so it waits for the next frame and runs only when the
  // active tab or the strip changed, or a tab should flash.
  const key = (active ? active.id : '') + '\n' + h;
  if (key !== tabShown || tabFlash) { tabShown = key; if (!tabRaf) tabRaf = requestAnimationFrame(tabReveal); }
}
function tabReveal() {
  tabRaf = 0;
  const el = active && tabList.querySelector('.tab.active');
  if (el) {         // keep the active tab in view
    const l = el.offsetLeft - tabList.offsetLeft, r = l + el.offsetWidth;
    if (l < tabList.scrollLeft) tabList.scrollLeft = l - 24;
    else if (r > tabList.scrollLeft + tabList.clientWidth) tabList.scrollLeft = r - tabList.clientWidth + 24;
  }
  if (tabFlash) {
    const f = tabList.querySelector(`.tab[data-id="${CSS.escape(tabFlash)}"]`);
    tabFlash = null;
    if (f) { if (f !== el) f.scrollIntoView({ block: 'nearest', inline: 'nearest' }); f.classList.remove('flash'); void f.offsetWidth; f.classList.add('flash'); }
  }
}
const tabOf = e => e.target.closest('.tab');
tabList.addEventListener('click', e => {
  const t = tabOf(e);
  if (!t) return;
  if (e.target.closest('.tab-x')) { closeTab(t.dataset.id); return; }
  if (!active || active.id !== t.dataset.id) openDoc(t.dataset.id, { tab: 'keep', focus: true });
});
tabList.addEventListener('dblclick', e => { const t = tabOf(e); if (t && !e.target.closest('.tab-x')) tabKeep(t.dataset.id); });
tabList.addEventListener('mousedown', e => { if (e.button === 1 && tabOf(e)) e.preventDefault(); });   // no auto-scroll
tabList.addEventListener('auxclick', e => { const t = tabOf(e); if (t && e.button === 1) { e.preventDefault(); closeTab(t.dataset.id); } });
tabList.addEventListener('contextmenu', e => { const t = tabOf(e); if (t) { e.preventDefault(); tabMenu(t); } });
tabList.addEventListener('keydown', e => {
  const t = tabOf(e);
  if (!t) return;
  const all = $$('.tab', tabList), i = all.indexOf(t);
  let to = null;
  if (e.key === 'ArrowRight') to = all[(i + 1) % all.length];
  else if (e.key === 'ArrowLeft') to = all[(i - 1 + all.length) % all.length];
  else if (e.key === 'Home') to = all[0];
  else if (e.key === 'End') to = all[all.length - 1];
  else if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); closeTab(t.dataset.id); tabList.querySelector('.tab.active')?.focus(); return; }
  else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openDoc(t.dataset.id, { tab: 'keep', focus: true }); return; }
  else if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) { e.preventDefault(); tabMenu(t); return; }
  if (!to) return;
  e.preventDefault();
  openDoc(to.dataset.id, { tab: 'keep' });
  tabList.querySelector(`.tab[data-id="${CSS.escape(to.dataset.id)}"]`)?.focus();
});
// A wheel over the strip scrolls it sideways.
tabList.addEventListener('wheel', e => {
  if (Math.abs(e.deltaY) > Math.abs(e.deltaX) && tabList.scrollWidth > tabList.clientWidth) { tabList.scrollLeft += e.deltaY; e.preventDefault(); }
}, { passive: false });
// Drag to reorder (a dragged preview tab is kept).
let tabDrag = null;
tabList.addEventListener('dragstart', e => {
  const t = tabOf(e);
  if (!t) return;
  tabDrag = t.dataset.id;
  e.dataTransfer.effectAllowed = 'move';
  e.dataTransfer.setData('application/x-md-tab', tabDrag);
  t.classList.add('dragging');
});
const tabDropAt = e => {
  const all = $$('.tab', tabList).filter(x => x.dataset.id !== tabDrag);
  const i = all.findIndex(x => { const r = x.getBoundingClientRect(); return e.clientX < r.left + r.width / 2; });
  return i < 0 ? all.length : i;
};
tabList.addEventListener('dragover', e => {
  if (!tabDrag) return;
  e.preventDefault(); e.dataTransfer.dropEffect = 'move';
  const all = $$('.tab', tabList).filter(x => x.dataset.id !== tabDrag), i = tabDropAt(e);
  $$('.tab', tabList).forEach(x => x.classList.remove('drop-before', 'drop-after'));
  if (all[i]) all[i].classList.add('drop-before'); else if (all.length) all[all.length - 1].classList.add('drop-after');
});
tabList.addEventListener('drop', e => {
  if (!tabDrag) return;
  e.preventDefault();
  const id = tabDrag, i = tabDropAt(e);
  tabs = tabs.filter(x => x !== id);
  tabs.splice(i, 0, id);
  if (tabPreview === id) tabPreview = null;
  tabsSave(); renderTabs();
});
tabList.addEventListener('dragend', () => {
  tabDrag = null;
  $$('.tab', tabList).forEach(x => x.classList.remove('dragging', 'drop-before', 'drop-after'));
});
function tabMenu(t) {
  const id = t.dataset.id, d = tabDoc(id), i = tabs.indexOf(id);
  if (!d) return;
  openMenu(t, [
    { label: 'Close', icon: 'x', hint: isMac ? combo('ctrl', 'W') : combo('alt', 'W'), action: () => closeTab(id) },
    tabs.length > 1 && { label: 'Close others', icon: 'x', action: () => closeTabs(tabs.filter(x => x !== id)) },
    i < tabs.length - 1 && { label: 'Close tabs to the right', icon: 'x', action: () => closeTabs(tabs.slice(i + 1)) },
    { label: 'Close all', icon: 'x', action: () => closeTabs(tabs.slice()) },
    '-',
    tabPreview === id && { label: 'Keep open', icon: 'pin', action: () => tabKeep(id) },
    { label: 'Reveal in sidebar', icon: 'sidebar', action: () => revealDoc(id) },
    { label: 'Rename…', icon: 'file', hint: 'F2', action: () => { if (!active || active.id !== id) openDoc(id, { tab: 'keep' }); renameDoc(id); } },
    { label: 'Copy link', icon: 'link', action: () => navigator.clipboard.writeText(`[[${titleFull(d)}]]`).then(() => toast('Link copied'), () => toast('Could not copy to the clipboard.')) },
  ]);
}
// Every open tab, for the ⌄ button at the end of the strip.
$('#tabAll').addEventListener('click', e => {
  if (!tabs.length) return;
  openMenu(e.currentTarget, [
    ...tabs.map(id => { const d = tabDoc(id); return { label: (active && active.id === id ? '● ' : '') + titleOf(d) + (tabPreview === id ? ' (preview)' : ''), icon: 'file', action: () => openDoc(id, { tab: 'keep', focus: true }) }; }),
    '-',
    { label: 'Reopen closed tab', icon: 'restore', hint: isMac ? combo('ctrl', 'shift', 'T') : combo('alt', 'shift', 'T'), action: reopenTab },
    { label: 'Close all', icon: 'x', action: () => closeTabs(tabs.slice()) },
  ]);
});
// Shows a document's row in the sidebar (its folders opened).
function revealDoc(id) {
  const d = tabDoc(id);
  if (!d) return;
  if (search.value) { search.value = ''; setHlTerms(); }
  tagFilter = null; trashView = false;
  for (const f of folderChain(d.folder)) collapsed.delete(f);
  saveCollapsed();
  if (settings.sideTab !== 'docs') setSideTab('docs');
  if (narrowMQ.matches) openDrawer(); else if (!settings.sidebar) { settings.sidebar = true; saveSettings(); applySidebar(); }
  renderList();
  const li = docLi(id);
  if (li) { li.scrollIntoView({ block: 'center' }); li.querySelector('.doc-main').focus({ preventScroll: true }); li.classList.add('flash'); setTimeout(() => li.classList.remove('flash'), 1300); }
}
const darkMQ = matchMedia('(prefers-color-scheme: dark)');

// The first page in the standalone app's browser storage (the server's repository has its own pages).
const WELCOME = `# Welcome to Docs Editor

A Markdown editor for documentation that runs entirely in your browser. Nothing you write is sent anywhere.

## Where your pages are kept

- **Browser storage** (where this page is): a folder of \`.md\` files and pictures kept in this browser on this device. It stays when you close the tab, but clearing the site's data removes it.
- **A folder on your disk**: in Chrome and Edge, the button at the top left opens a folder of Markdown files. Pages are saved there as ordinary \`.md\` files, pictures go to \`assets/\` beside the page, and changes made by other programs show up here.

To move pages out of the browser, export them: **Export** at the bottom of the sidebar → *Markdown files (.zip)* gives the same files and folders, ready for a folder or a git repository.

## The basics

- Create a page with the **+** button in the sidebar. The first heading is its title, and the file is named after it.
- Folders in the sidebar are folders of files. Drag pages into them.
- Link to another page by typing \`[[\`: the link is written as a normal relative link.
- **Visual** at the top right lets you type in the finished page, without seeing any Markdown. *Markdown*, *Split* and *Preview* are the other views.
- ⋯ has **Present as slides**, **Focus mode**, **Export as HTML** and **Print**.
- Every page keeps **version history** in this browser: ⋯ → *Version history*.

## Diagrams

\`\`\`mermaid
flowchart LR
    write[Write Markdown] --> preview[Preview]
    preview --> present[Present]
    preview --> export[Export as HTML]
\`\`\`

## Install it

In Chrome or Edge, ⋯ → *Install app* (or the install button in the address bar) adds Docs Editor to your computer. It then opens in its own window and works offline.
`;

/* =====================================================================
   Document helpers
   ===================================================================== */
// Strips inline Markdown for titles and search text. Underscores and # inside words
// (snake_case, C#) are content, not markup, so they are kept.
const stripInline = s => s
  .replace(/\[\[([^\[\]|\n]+?)(?:\|([^\[\]\n]+?))?\]\]/g, (_, t, a) => (a || t).trim())
  .replace(/\[\^[^\]\s]+\]:?/g, '')
  .replace(/==(?=[^\s=])([\s\S]*?[^\s=])==/g, '$1')
  .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
  .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
  .replace(/[*~`]+/g, '')
  .replace(/(?<![\p{L}\p{N}])_+|_+(?![\p{L}\p{N}])/gu, '')
  .replace(/(^|\s)#+(?=\s|$)/g, '$1');
// Titles take a document (cached per id, recomputed only when its content changed) or a string.
const titleOf = x => { const t = titleFull(x); return t.length > 90 ? t.slice(0, 90) + '…' : t; };
const titleDocCache = new Map(), titleCache = new Map();
// The full (untruncated) title: what [[links]] resolve against.
function titleFull(x) {
  if (x && typeof x === 'object') {
    const c = titleDocCache.get(x.id);
    if (c && c.content === x.content) return c.title;
    const title = computeTitle(x.content);
    titleDocCache.set(x.id, { content: x.content, title });
    return title;
  }
  const c = titleCache.get(x);
  if (c !== undefined) return c;
  const t = computeTitle(x);
  if (titleCache.size > 50) titleCache.clear();
  titleCache.set(x, t);
  return t;
}
// A front matter `title:` (top-level key) as plain text, or '' when there is none or it is empty.
// Handles quoted values, a trailing # comment and block scalars (| or >, joined on one line).
function fmTitle(lines, end) {
  for (let i = 1; i < end; i++) {
    const m = /^title[ \t]*:(?:[ \t]+(.*))?$/.exec(lines[i]);
    if (!m) continue;
    let v = (m[1] || '').trim();
    if (/^[|>][+-]?\d*(\s+#.*)?$/.test(v)) {
      const parts = [];
      for (let j = i + 1; j < end && (/^\s/.test(lines[j]) || !lines[j].trim()); j++) parts.push(lines[j].trim());
      v = parts.join(' ');
    } else if (v[0] === '"') {
      const q = /^"((?:[^"\\]|\\.)*)"/.exec(v);
      v = q ? q[1].replace(/\\(.)/g, (_, c) => /[ntr]/.test(c) ? ' ' : c) : v.slice(1);
    } else if (v[0] === "'") {
      const q = /^'((?:[^']|'')*)'/.exec(v);
      v = q ? q[1].replace(/''/g, "'") : v.slice(1);
    } else {
      v = v.replace(/(^|\s)#.*$/, '');
      if (/^(~|null)$/i.test(v.trim())) v = '';
    }
    return v.replace(/\s+/g, ' ').trim();
  }
  return '';
}
function computeTitle(content) {
  let lines = content.split('\n');
  const fm = MD.frontMatter(lines);
  if (fm > 0) { const t = fmTitle(lines, fm); if (t) return t; }
  const code = MD.codeLines(lines);
  for (let i = fm + 1; i < lines.length; i++) {
    const raw = lines[i];
    if (code[i] || !raw.trim() || /^\s*([-*_=])(\s*\1){2,}\s*$/.test(raw) || /^\s*\[toc\]\s*$/i.test(raw) || /^\s*>\s*\[![a-z]+\]\s*$/i.test(raw)) continue;
    const t = raw
      .replace(/^\s*(#{1,6}\s+|(?:>\s*)+|[-*+]\s+(\[[ xX]\]\s+)?|\d+[.)]\s+)/, '');
    const t2 = stripInline(t).trim();
    if (t2) return t2;
  }
  return 'Untitled';
}
const plainCache = new Map();
function plainOf(doc) {
  const c = plainCache.get(doc.id);
  if (c && c.content === doc.content) return c.plain;
  const plain = plainText(doc.content);
  plainCache.set(doc.id, { content: doc.content, plain });
  return plain;
}
// After a workspace opens, make the plain text (search) of every document in idle moments, a few at
// a time, so the first search keystroke does not pay for hundreds of documents at once.
let plainWarmGen = 0;
function plainWarm() {
  const gen = ++plainWarmGen, list = docs.slice();
  let i = 0;
  const step = deadline => {
    if (gen !== plainWarmGen) return;                   // another workspace opened since
    const end = performance.now() + 8;
    while (i < list.length && (deadline && deadline.timeRemaining ? deadline.timeRemaining() > 2 : performance.now() < end)) plainOf(list[i++]);
    if (i < list.length) window.requestIdleCallback ? requestIdleCallback(step, { timeout: 2000 }) : setTimeout(step, 30);
  };
  setTimeout(step, 1500);
}
function plainText(content) {
  const lines = withoutComments(content).split('\n'), fm = MD.frontMatter(lines);   // front matter is metadata, not text
  for (const f of MD.fences(lines)) { lines[f.a] = ' '; if (!f.open) lines[f.b] = ' '; }   // the fence lines, not the code
  return stripInline(lines.slice(fm + 1).join('\n')
    .replace(/^[ \t]*\[toc\][ \t]*$/gim, ' ')
    .replace(/^([ \t]*>[ \t]*)\[!(?:note|tip|important|warning|caution)\]/gim, '$1')
    .replace(/^[ \t]*(?:>[ \t]?)+/gm, '')
    .replace(/^[ \t]*(#{1,6}|[-*+]|\d+[.)])[ \t]+(\[[ xX]\][ \t]+)?/gm, '')
    .replace(/^[ \t]*\|?[ \t]*:?-{3,}.*$/gm, ' ')
    .replace(/\|/g, ' '))
    .replace(/\s+/g, ' ')
    .trim();
}
// The sidebar snippet needs only the start of a document: with hundreds of documents, making plain
// text of every whole document was most of the time a folder took to open. Search still uses plainOf().
const snipCache = new Map(), SNIP_HEAD = 3000;
function snippetOf(doc) {
  const c = snipCache.get(doc.id);
  if (c && c.content === doc.content) return c.snip;
  const t = titleFull(doc);
  const cut = (p) => {
    // Leave out the title when the text starts with it as whole words ("Big doc" must not cut "Big document").
    const rest = p.startsWith(t) && !/[\p{L}\p{N}_]/u.test(p[t.length] || '') ? p.slice(t.length).trim() : p;
    return rest.slice(0, 160);
  };
  const full = plainCache.get(doc.id), text = doc.content;
  let snip = null;
  // A long front matter block could end past the cut, so documents with one take the whole text.
  if (!(full && full.content === text) && text.length > SNIP_HEAD * 2 && !text.startsWith('---')) {
    const nl = text.indexOf('\n', SNIP_HEAD);
    const head = cut(plainText(nl < 0 ? text : text.slice(0, nl)));
    if (head.length === 160) snip = head;
  }
  if (snip == null) snip = cut(plainOf(doc));
  snipCache.set(doc.id, { content: text, snip });
  return snip;
}
function relTime(ts) {
  const d = new Date(ts), now = new Date(), diff = (now - d) / 1000;
  if (diff < 45) return 'Just now';
  if (diff < 3600) return `${Math.round(diff / 60)} min ago`;
  const sameDay = d.toDateString() === now.toDateString();
  if (sameDay) return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  const y = new Date(now); y.setDate(now.getDate() - 1);
  if (d.toDateString() === y.toDateString()) return 'Yesterday';
  if (diff < 6 * 86400) return d.toLocaleDateString([], { weekday: 'long' });
  return d.toLocaleDateString([], { day: 'numeric', month: 'short', year: d.getFullYear() === now.getFullYear() ? undefined : 'numeric' });
}
const liveDocs = () => docs.filter(d => !d.deleted);
/* ---------- Folders ---------- */
// Folder lookups by id go through a Map, rebuilt when `folders` is replaced or grows or shrinks
// (folders are never replaced in place and keep their id). A linear find here made the sidebar
// cost documents × folders² with a few hundred folders (isTemplate() per document, parentOf() chains).
let fIdx = null, fIdxOf = null, fIdxLen = -1;
const folderById = id => {
  if (fIdxOf !== folders || fIdxLen !== folders.length) {
    fIdx = new Map(); fIdxOf = folders; fIdxLen = folders.length;
    for (const f of folders) if (!fIdx.has(f.id)) fIdx.set(f.id, f);   // the first one wins, as with find()
  }
  return fIdx.get(id);
};
const liveFolders = () => folders.filter(f => !f.deleted);
const liveFolderId = id => { const f = id && folderById(id); return f && !f.deleted ? f.id : null; };
// Effective parent: missing or trashed parents (and cycles from merges) count as the root.
function parentOf(f) {
  const p = liveFolderId(f.parent), seen = new Set([f.id]);
  for (let x = p; x; x = liveFolderId(folderById(x).parent)) { if (seen.has(x)) return null; seen.add(x); }
  return p;
}
const folderOf = d => liveFolderId(d.folder);
function folderChain(id) { const out = []; for (let x = liveFolderId(id); x && !out.includes(x); x = parentOf(folderById(x))) out.unshift(x); return out; }
const folderPath = id => folderChain(id).map(x => folderById(x).name).join(' / ');
function subtreeFolders(id) {
  const out = [id];
  for (let i = 0; i < out.length; i++) for (const f of liveFolders()) if (parentOf(f) === out[i] && !out.includes(f.id)) out.push(f.id);
  return out;
}
const makeFolder = (name, parent = null) => { const now = Date.now(); return { id: uid(), name, parent, created: now, updated: now, deleted: false, deletedAt: 0, trashedWith: null }; };
const byName = (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' });
const folderStamp = f => Math.max(f.updated, f.deletedAt || 0, f.pinnedAt || 0);
function saveFolders() {
  if (FS) { fsSchedule(); return true; }
  const err = writeJSON(K_FOLDERS, folders);
  if (err) { toast('Could not save folders to local storage.'); return false; }
  storedFolderIds = new Set(folders.map(f => f.id));
  return true;
}
const saveCollapsed = () => { settings.collapsed = [...collapsed]; saveSettings(); };
// Collapse every folder, in the tree and in the Pinned section; or open them all.
function collapseAllFolders(on) {
  if (on) for (const f of liveFolders()) { collapsed.add(f.id); if (f.pinned) collapsed.add('p:' + f.id); }
  else collapsed.clear();
  saveCollapsed(); renderList();
}
/* ---------- Tags (#word in the text, outside code and headings) ---------- */
const RE_DOC_TAG = /(^|[\s(])#([\p{L}\p{N}_](?:[\p{L}\p{N}_\/-]*[\p{L}\p{N}_])?)/gu;
const tagCache = new Map();
function tagsOf(doc) {
  const c = tagCache.get(doc.id);
  if (c && c.content === doc.content) return c.tags;
  const tags = new Set(), lines = doc.content.split('\n'), code = MD.codeLines(lines);
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (code[i] || /^ {0,3}#{1,6}(\s|$)/.test(line) || /^ {4}/.test(line) || !line.includes('#')) continue;
    const plain = line.replace(/(`+)[\s\S]*?\1/g, ' ').replace(/\]\([^)]*\)/g, '] ');
    for (const m of plain.matchAll(RE_DOC_TAG)) if (/\p{L}/u.test(m[2])) tags.add(m[2].toLowerCase());
  }
  tagCache.set(doc.id, { content: doc.content, tags });
  return tags;
}
// Sidebar order: pinned first, then by the chosen key (settings.sort).
const SORTS = { updated: 'Last edited', created: 'Date created', title: 'Title A–Z' };
const sortKey = () => (SORTS[settings.sort] ? settings.sort : 'updated');
function compareDocs(a, b) {
  const k = sortKey();
  if (k === 'title') return titleFull(a).localeCompare(titleFull(b), undefined, { numeric: true, sensitivity: 'base' }) || (b.updated - a.updated);
  if (k === 'created') return (b.created - a.created) || (b.updated - a.updated);
  return b.updated - a.updated;
}
const sortedDocs = () => liveDocs().sort((a, b) => (b.pinned - a.pinned) || compareDocs(a, b));
// Pinned documents and folders ({type, x}) in their own order: pinRank, then (equal ranks, older data)
// folders A–Z before documents in the sidebar order. pinRank and pinned merge together on pinnedAt.
const pinOrder = items => items.map((it, i) => [it, i]).sort((a, b) => (a[0].x.pinRank || 0) - (b[0].x.pinRank || 0) || a[1] - b[1]).map(a => a[0]);
const pinnedItems = () => pinOrder([...liveFolders().filter(f => f.pinned).sort(byName).map(x => ({ type: 'folder', x })),
  ...sortedDocs().filter(d => d.pinned).map(x => ({ type: 'doc', x }))]);
// Pin or unpin a document or folder (`x`); a new pin goes to the end of the Pinned section.
function setPinned(x, on, now = Date.now()) {
  if (!!x.pinned === on) return false;
  if (on) x.pinRank = Math.max(0, ...[...docs, ...folders].filter(y => y.pinned).map(y => y.pinRank || 0)) + 1;
  x.pinned = on; x.pinnedAt = now;
  return true;
}
// Give the pinned items the order of `items` (all of them, from pinnedItems()).
function reorderPins(items) {
  const now = Date.now();
  let fch = false;
  items.forEach((it, i) => { if (it.x.pinRank !== i + 1) { it.x.pinRank = i + 1; it.x.pinnedAt = now; if (it.type === 'folder') fch = true; } });
  saveDocsNow(); if (fch) saveFolders();
  renderList();
}
function movePin(type, id, delta) {
  const items = pinnedItems(), i = items.findIndex(it => it.type === type && it.x.id === id), j = i + delta;
  if (i < 0 || j < 0 || j >= items.length) return;
  [items[i], items[j]] = [items[j], items[i]];
  reorderPins(items);
}
// Menu entries to move a pinned item within the Pinned section.
function pinMoveItems(type, id) {
  const items = pinnedItems(), i = items.findIndex(it => it.type === type && it.x.id === id);
  if (i < 0) return [];
  return [i > 0 && { label: 'Move up', icon: 'up', action: () => movePin(type, id, -1) },
    i < items.length - 1 && { label: 'Move down', icon: 'down', action: () => movePin(type, id, 1) }];
}
// Recently opened documents (ids, newest first), kept in settings.
function noteRecent(id) {
  const r = (Array.isArray(settings.recent) ? settings.recent : []).filter(x => x !== id);
  r.unshift(id);
  settings.recent = r.slice(0, 20);
}
const recentDocs = () => (Array.isArray(settings.recent) ? settings.recent : []).map(id => docs.find(d => d.id === id && !d.deleted)).filter(Boolean);
const trashDocs = () => docs.filter(d => d.deleted).sort((a, b) => b.deletedAt - a.deletedAt);
// What the trash view lists: folders and documents trashed on their own (not along with a folder).
const trashTop = () => [...folders.filter(f => f.deleted && !f.trashedWith).map(f => ({ f, at: f.deletedAt })),
  ...docs.filter(d => d.deleted && !d.trashedWith).map(d => ({ d, at: d.deletedAt }))].sort((a, b) => b.at - a.at);
const makeDoc = (content = '', folder = null) => { const now = Date.now(); return { id: uid(), content, created: now, updated: now, pinned: false, pinnedAt: 0, pinRank: 0, deleted: false, deletedAt: 0, folder, movedAt: 0, trashedWith: null, goal: 0, goalAt: 0 }; };
const fileNameOf = (doc, ext) => (titleOf(doc).replace(/…$/, '').replace(/[\\/:*?"<>|#]+/g, '').replace(/\s+/g, ' ').trim().slice(0, 80) || 'Untitled') + ext;

/* =====================================================================
   Saving
   ===================================================================== */
const SAVE_IDLE = 1000, SAVE_MAX = 5000;   // saved after this long without typing, and this often while typing goes on
let saveTimer = 0, saveBy = 0, saveFailed = false;
let FS = null;   // the open folder workspace, or null for browser storage (see "Folder workspaces")
const saveStateEl = $('#saveState');
function setSaveState(kind) {
  saveStateEl.className = 'save' + (kind === 'pending' ? ' pending' : kind === 'error' ? ' err' : '');
  saveStateEl.textContent = kind === 'pending' ? 'Saving…' : kind === 'error' ? 'Not saved' : 'Saved';
}
function saveDocsNow() {
  clearTimeout(saveTimer); saveTimer = saveBy = 0;
  if (FS) { fsSchedule(); return true; }        // a folder: written to disk, never to localStorage
  const err = writeJSON(K_DOCS, docs);
  if (err) {
    setSaveState('error');
    if (!saveFailed) toast(err.name === 'QuotaExceededError' || /quota/i.test(err.message)
      ? 'Storage is full. Export a backup and delete some documents.'
      : 'Could not save to local storage in this browser.');
    saveFailed = true;
    return false;
  }
  saveFailed = false;
  storedIds = new Set(docs.map(d => d.id));
  setSaveState('saved');
  return true;
}
function scheduleSave() {
  setSaveState('pending');
  clearTimeout(saveTimer);
  saveBy ||= Date.now() + SAVE_MAX;
  saveTimer = setTimeout(saveDocsNow, Math.max(0, Math.min(SAVE_IDLE, saveBy - Date.now())));
}
function flushSave() { if (active && effView() === 'visual') { visPart.flush(); vis.flush(); } if (saveTimer) saveDocsNow(); }
const saveSettings = () => writeJSON(K_SETTINGS, settings);

/* =====================================================================
   Rendering: sidebar
   ===================================================================== */
function markTerms(text, terms) {
  if (!terms.length) return esc(text);
  const re = new RegExp('(' + terms.map(t => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|') + ')', 'gi');
  return text.split(re).map((p, i) => (i % 2 ? `<mark>${esc(p)}</mark>` : esc(p))).join('');
}
let trashView = false, tagFilter = null;
const matchesTerms = (d, terms) => { const hay = (titleOf(d) + ' ' + plainOf(d)).toLowerCase(); return terms.every(t => hay.includes(t)); };
const svgIc = (name, cls) => `<svg class="ic ${cls}" aria-hidden="true"><use href="#i-${name}"/></svg>`;
function renderList() {
  renderTabs();
  if (docList.querySelector('.folder-rename')) return;      // do not clobber an inline rename
  renderSelBar();
  const q = search.value.trim().toLowerCase();
  const terms = q ? q.split(/\s+/).filter(Boolean) : [];
  renderTrashBtn();
  renderTagBar();
  if (trashView) { renderTrash(terms); return; }
  if (terms.length || tagFilter) {
    const tf = templatesFolder();
    const items = sortedDocs().filter(d => (!terms.length || matchesTerms(d, terms)) && (!tagFilter || (tagsOf(d).has(tagFilter) && !isTemplate(d, tf))));
    drawRows(items.length ? items.map(d => docRow(d, terms, 0, true))
      : [`<li class="sb-note">${tagFilter && !terms.length ? `No documents tagged #${esc(tagFilter)}.` : 'No documents match your search.'}</li>`]);
    return;
  }
  // Pinned section (documents and expandable folders, in pin order), then the tree: per level the
  // pinned items first, then folders (A–Z) and documents.
  const counts = new Map(), live = sortedDocs(), byFolder = new Map();
  for (const d of live) {
    for (const f of folderChain(d.folder)) counts.set(f, (counts.get(f) || 0) + 1);
    const k = folderOf(d); if (!byFolder.has(k)) byFolder.set(k, []); byFolder.get(k).push(d);
  }
  const pins = pinnedItems(), tree = [], rows = [];
  { const fs = liveFolders(), b = $('#collapseBtn'); b.hidden = !fs.length; b.disabled = !fs.some(f => !collapsed.has(f.id) || (f.pinned && !collapsed.has('p:' + f.id))); }
  treeKids = null;
  treeRows(null, 0, counts, byFolder, tree);
  if (pins.length) {
    rows.push('<li class="sb-section">Pinned</li>');
    for (const it of pins) if (it.type === 'doc') rows.push(docRow(it.x, [], 0, true, true)); else folderRows(it.x, 0, counts, byFolder, rows, true);
    if (tree.length) rows.push('<li class="sb-section">Documents</li>');
  }
  rows.push(...tree);
  treeKids = null;
  drawRows(rows.length ? rows : ['<li class="sb-note">No documents yet.</li>']);
}
// The sidebar list, one <li> per entry. Only the entries whose HTML changed are replaced, so typing
// (which changes one document's row) does not rebuild the whole list. Code that changes a row's DOM
// itself (an inline rename) clears listRows, so the next draw starts over.
let listRows = null;
function drawRows(rows) {
  const prev = listRows, kids = docList.children;
  listRows = rows;
  // A redrawn row loses keyboard focus (e.g. its snippet changed after Format document from the sidebar):
  // remember the focused row and control, and focus the same one in the new row.
  const ae = document.activeElement, row = ae && ae !== docList && docList.contains(ae) ? ae.closest('#docList li[data-id], #docList li[data-fid]') : null;
  const ctl = r => [r, ...r.querySelectorAll('button, a, input, [tabindex]')];
  const at = row ? ctl(row).indexOf(ae) : -1;
  const refocus = () => {
    if (!row || row.isConnected) return;
    const sel = (row.dataset.id ? `li[data-id="${CSS.escape(row.dataset.id)}"]` : `li[data-fid="${CSS.escape(row.dataset.fid)}"]`) + (row.dataset.pinrow ? '[data-pinrow]' : ':not([data-pinrow])');
    const nr = docList.querySelector(sel);
    if (nr) (ctl(nr)[at] || nr).focus({ preventScroll: true });
  };
  if (prev && prev.length === rows.length && kids.length === rows.length) {
    const diff = [];
    for (let k = 0; k < rows.length; k++) if (rows[k] !== prev[k]) diff.push(k);
    // Row by row only while few changed: replacing many rows one at a time is far slower than
    // setting the whole list (each search keystroke changes every row's marks).
    if (diff.length <= 24) {
      for (const k of diff) {
        const t = document.createElement('template'); t.innerHTML = rows[k];
        kids[k].replaceWith(t.content);
      }
      refocus();
      return;
    }
  }
  docList.innerHTML = rows.join('');
  refocus();
}
// A folder row and, when open, its contents. `pinRow`: the copy at the top of the Pinned section,
// which opens and closes on its own (collapsed key 'p:' + id, in data-ck) and can be dragged to reorder.
function folderRows(f, depth, counts, byFolder, out, pinRow) {
  const ck = pinRow ? 'p:' + f.id : f.id, open = !collapsed.has(ck), n = counts.get(f.id) || 0;
  out.push(`<li class="folder" data-fid="${esc(f.id)}"${pinRow ? ` data-ck="${esc(ck)}" data-pinrow="1"` : ''} style="--depth:${depth}" draggable="true">
      <button type="button" class="folder-main" data-act="toggle" aria-expanded="${open}">${svgIc('chev', 'chev')}${svgIc(open ? 'folder-open' : 'folder', 'fic')}<span class="folder-name">${esc(f.name)}</span>${f.pinned ? svgIc('pin-fill', 'pic') : ''}<span class="folder-count">${n || ''}</span></button>
      <button type="button" class="icon-btn doc-more" data-act="fmenu" aria-label="Actions for folder ${esc(f.name)}" aria-haspopup="menu">${icon('more')}</button>
    </li>`);
  if (open) {
    const n0 = out.length;
    treeRows(f.id, depth + 1, counts, byFolder, out);
    if (out.length === n0) out.push(`<li class="folder-empty" style="--depth:${depth + 1}">Empty folder</li>`);
  }
}
let treeKids = null;
function treeRows(parent, depth, counts, byFolder, out) {
  // Pinned items also stay in their folder, on top (in pin order); the Pinned section is a shortcut to them.
  if (!treeKids) {    // child folders per parent, once per renderList()
    treeKids = new Map();
    for (const f of liveFolders()) { const k = parentOf(f); if (!treeKids.has(k)) treeKids.set(k, []); treeKids.get(k).push(f); }
  }
  const subs = treeKids.get(parent) || [], ds = byFolder.get(parent) || [];
  const pins = pinOrder([...subs.filter(f => f.pinned).sort(byName).map(x => ({ type: 'folder', x })), ...ds.filter(d => d.pinned).map(x => ({ type: 'doc', x }))]);
  for (const it of pins) if (it.type === 'folder') folderRows(it.x, depth, counts, byFolder, out, false); else out.push(docRow(it.x, [], depth, false));
  for (const f of subs.filter(x => !x.pinned).sort(byName)) folderRows(f, depth, counts, byFolder, out, false);
  for (const d of ds) if (!d.pinned) out.push(docRow(d, [], depth, false));
}
// The sidebar row of a folder or document: the one in the tree, else its copy in the Pinned section.
const folderLi = fid => docList.querySelector(`.folder[data-fid="${CSS.escape(fid)}"]:not([data-pinrow])`) || docList.querySelector(`.folder[data-fid="${CSS.escape(fid)}"]`);
const docLi = id => docList.querySelector(`.doc[data-id="${CSS.escape(id)}"]:not([data-pinrow])`) || docList.querySelector(`.doc[data-id="${CSS.escape(id)}"]`);
// The file name a row shows in brackets: only in a folder, and only when it is not the name the title gives.
const docFileShown = d => FS && d.file && d.file !== fsDocName(d) ? d.file : '';
function docRow(d, terms, depth, showPath, pinRow) {
  {
    const title = titleOf(d);
    let snip;
    if (terms.length) {
      const p = plainOf(d), low = p.toLowerCase();
      const at = Math.min(...terms.map(t => { const k = low.indexOf(t); return k < 0 ? Infinity : k; }));
      const from = at === Infinity ? 0 : Math.max(0, at - 40);
      snip = (from > 0 ? '…' : '') + markTerms(p.slice(from, from + 160), terms);
    }
    const path = showPath && folderOf(d) ? ' · ' + folderPath(d.folder) : '';
    const sel = selecting && selected.has(d.id);
    const meta = (sortKey() === 'created' ? 'Created ' + relTime(d.created).replace(/^Just now$/, 'just now') : relTime(d.updated)) + path;
    // Without a search the row is just the title, plus the file name when it is not the title's
    // (renamed on disk, or a clash suffix); the date and folder move to the tooltip.
    const compact = !terms.length, file = compact && docFileShown(d);
    const mark = isChanged(d._path) ? '<span class="draft-dot" role="img" aria-label="Not published yet" title="' + (helping() ? 'Changed in this draft' : 'Changed by you, not published yet') + '"></span>' : '';
    return `<li class="doc${compact ? ' compact' : ''}${active && d.id === active.id ? ' active' : ''}${tabSet.has(d.id) ? ' tabbed' : ''}${sel ? ' selected' : ''}" data-id="${esc(d.id)}"${pinRow ? ' data-pinrow="1"' : ''}${depth ? ` style="--depth:${depth}"` : ''} draggable="${!selecting}">
      ${selecting ? '<span class="sel-box" aria-hidden="true"></span>' : ''}<button type="button" class="doc-main" data-act="open"${selecting ? ` aria-pressed="${sel}"` : active && d.id === active.id ? ' aria-current="true"' : ''}${compact ? ` title="${esc(titleFull(d) + (file ? ' (' + file + ')' : '') + '\n' + meta)}"` : ''}>
        ${compact ? `${svgIc('file', 'dic')}<span class="doc-text"><span class="doc-title">${d.pinned ? icon('pin-fill') : ''}${esc(title)}</span>${file ? `<span class="doc-file">${esc(file)}</span>` : ''}</span>${mark}${avatarsHtml(d._path, esc)}`
          : `<span class="doc-title">${d.pinned ? icon('pin-fill') : ''}<span>${markTerms(title, terms)}</span>${mark}${avatarsHtml(d._path, esc)}</span>`}
        ${compact ? '' : `<span class="doc-snippet">${snip}</span>
        <span class="doc-meta">${esc(meta)}</span>`}
      </button>
      <button type="button" class="icon-btn doc-more" data-act="menu" aria-label="Actions for ${esc(title)}" aria-haspopup="menu">${icon('more')}</button>
    </li>`;
  }
}
let tagBarHtml = '';
function renderTagBar() {
  const bar = $('#tagBar'), counts = new Map(), tf = templatesFolder();
  for (const d of liveDocs()) if (!isTemplate(d, tf)) for (const t of tagsOf(d)) counts.set(t, (counts.get(t) || 0) + 1);
  if (tagFilter && !counts.has(tagFilter)) counts.set(tagFilter, 0);
  bar.hidden = trashView || settings.sideTab !== 'docs' || !counts.size;
  if (bar.hidden) { bar.innerHTML = ''; tagBarHtml = ''; return; }
  const tags = [...counts].sort((a, b) => (b[0] === tagFilter) - (a[0] === tagFilter) || b[1] - a[1] || a[0].localeCompare(b[0]));
  const html = tags.map(([t, n]) => `<button type="button" class="tag-chip" data-tag="${esc(t)}" aria-pressed="${t === tagFilter}">#${esc(t)}<i>${n}</i></button>`).join('');
  if (html !== tagBarHtml) { bar.innerHTML = html; tagBarHtml = html; }
}
function setTagFilter(t) {
  tagFilter = t && t !== tagFilter ? t : null;
  if (trashView) trashView = false;
  if (settings.sideTab !== 'docs') setSideTab('docs');
  renderList();
  $('#sbBody').scrollTop = 0;
}
function renderTrashBtn() {
  const n = trashTop().length, b = $('#trashBtn');
  if (n) b.dataset.count = n > 99 ? '99+' : String(n); else delete b.dataset.count;
  b.setAttribute('aria-pressed', String(trashView));
  b.setAttribute('aria-label', n ? `Trash, ${n} ${n === 1 ? 'item' : 'items'}` : 'Trash');
}
function renderTrash(terms) {
  const all = trashTop();
  const items = terms.length ? all.filter(x => x.d ? matchesTerms(x.d, terms) : terms.every(t => x.f.name.toLowerCase().includes(t))) : all;
  const head = `<li class="trash-head"><button type="button" class="back" data-act="back">${icon('chev')}Back</button><h3>Trash</h3>` +
    `<button type="button" class="empty-trash" data-act="empty"${all.length ? '' : ' disabled'}>Empty</button></li>` +
    `<li class="trash-note">Deleted items are removed permanently after ${TRASH_DAYS} days.</li>`;
  listRows = null;
  if (!items.length) { docList.innerHTML = head + `<li class="sb-note">${all.length ? 'Nothing in the trash matches your search.' : 'The trash is empty.'}</li>`; return; }
  docList.innerHTML = head + items.map(({ d, f, at }) => {
    const title = d ? titleOf(d) : f.name;
    const left = Math.max(0, Math.ceil((at + TRASH_DAYS * 864e5 - Date.now()) / 864e5));
    const inner = f ? docs.filter(x => x.deleted && x.trashedWith === f.id).length : 0;
    return `<li class="doc trashed" ${d ? `data-id="${esc(d.id)}"` : `data-fid="${esc(f.id)}"`}>
      <button type="button" class="doc-main" data-act="trashmenu" aria-haspopup="menu">
        <span class="doc-title">${f ? icon('folder') : ''}<span>${terms.length ? markTerms(title, terms) : esc(title)}</span></span>
        <span class="doc-meta">${f ? `Folder · ${inner} ${inner === 1 ? 'document' : 'documents'} · ` : ''}Deleted ${esc(relTime(at).replace(/^Just now$/, 'just now'))} · ${left} ${left === 1 ? 'day' : 'days'} left</span>
      </button>
      <button type="button" class="icon-btn doc-restore" data-act="restore" aria-label="Restore ${esc(title)}" title="Restore">${icon('restore')}</button>
      <button type="button" class="icon-btn doc-more" data-act="trashmenu" aria-label="Actions for ${esc(title)}" aria-haspopup="menu">${icon('more')}</button>
    </li>`;
  }).join('');
}
function setTrashView(on) {
  trashView = on;
  if (on && selecting) { selecting = false; selected.clear(); }
  if (on) tagFilter = null;
  if (on && settings.sideTab !== 'docs') setSideTab('docs');
  if (on) { if (narrowMQ.matches) openDrawer(); else if (!settings.sidebar) { settings.sidebar = true; saveSettings(); applySidebar(); } }
  renderList();
  $('#sbBody').scrollTop = 0;
}
function renderOutline() {
  if (!active) { outlineEl.innerHTML = ''; return; }
  const heads = headingsNow();
  if (!heads.length) { outlineEl.innerHTML = '<p class="sb-note">Headings in this document will appear here.</p>'; return; }
  const min = Math.min(...heads.map(h => h.level));
  outlineEl.innerHTML = heads.map(h =>
    `<button type="button" class="ol-item" data-level="${h.level - min + 1}" style="--lvl:${h.level - min}" data-id="${esc(h.id)}" data-line="${h.line}" title="${esc(h.text)}">${esc(h.text)}</button>`
  ).join('');
}
function setSideTab(tab) {
  settings.sideTab = tab; saveSettings();
  $$('.sb-tabs [role=tab]').forEach(b => b.setAttribute('aria-selected', String(b.dataset.tab === tab)));
  docList.hidden = tab !== 'docs';
  $('#tagBar').hidden = tab !== 'docs' || trashView || !$('#tagBar').children.length;
  outlineEl.hidden = tab !== 'outline';
  if (tab === 'outline') renderOutline();
}

/* =====================================================================
   Rendering: header, preview, stats
   ===================================================================== */
function renderHeader() {
  if (!active) { $('#docName').textContent = 'Docs Editor'; $('#docSub').textContent = ''; document.title = 'Docs Editor'; return; }
  const t = titleOf(active);
  $('#docName').textContent = t;
  const path = FS ? (active._path || 'New file') + ' · ' : folderOf(active) ? folderPath(active.folder) + ' · ' : '';
  const others = othersOn(active._path);
  $('#docSub').textContent = path + 'Edited ' + relTime(active.updated).replace(/^Just now$/, 'just now') + (others.length ? ' · ' + whoText(others) : '');
  document.title = `${t} · ${config.title || 'Docs Editor'}`;
}
const countWords = text => (text.match(/[\p{L}\p{N}][\p{L}\p{N}'’_-]*/gu) || []).length;
let goalSeen = { id: null, done: false };      // to celebrate reaching a goal once, while writing
function renderStats() {
  if (!active) return;
  const text = withoutComments(active.content);
  const words = countWords(text);
  const mins = Math.max(1, Math.round(words / 220));
  $('#stats').textContent = `${words.toLocaleString()} ${words === 1 ? 'word' : 'words'} · ${text.length.toLocaleString()} characters · ${mins} min read`;
  renderGoal(words);
}
function renderGoal(words) {
  const btn = $('#goalBtn'), g = active.goal || 0, done = g > 0 && words >= g;
  btn.classList.toggle('set', g > 0); btn.classList.toggle('done', done);
  $('#goalFill').style.width = g ? Math.min(100, (words / g) * 100).toFixed(1) + '%' : '0';
  $('#goalLabel').textContent = g ? `${words.toLocaleString()} / ${g.toLocaleString()}` : 'Set goal';
  const label = g ? `Word goal: ${words.toLocaleString()} of ${g.toLocaleString()} words${done ? ', reached' : ''}. Change goal` : 'Set a word goal for this document';
  btn.title = label; btn.setAttribute('aria-label', label);
  if (goalSeen.id !== active.id) goalSeen = { id: active.id, done };
  else if (done && !goalSeen.done) { goalSeen.done = true; toast(`Goal reached: ${g.toLocaleString()} words`); }
  else if (!done) goalSeen.done = false;
}
async function setGoal() {
  if (!active) return;
  const d = active, words = countWords(withoutComments(d.content));
  const v = await promptDialog(d.goal ? `Word goal (now ${words.toLocaleString()} words). Leave empty to remove it.` : `Word goal for this document (now ${words.toLocaleString()} words)`,
    'e.g. 1000', d.goal ? 'Save' : 'Set goal', ['250', '500', '1000', '1500', '2000', '5000']);
  if (v == null) return;
  const n = parseInt(v.replace(/[^\d]/g, ''), 10);
  if (v.trim() && !(n > 0)) { toast('Enter a number of words, or leave it empty to remove the goal.'); return; }
  d.goal = v.trim() ? Math.min(n, 1e7) : 0; d.goalAt = Date.now();
  goalSeen = { id: d.id, done: d.goal > 0 && words >= d.goal };
  saveDocsNow();
  if (active === d) renderStats();
  toast(d.goal ? `Goal set: ${d.goal.toLocaleString()} words` : 'Goal removed');
}
let renderTimer = 0;
/* ---------- Collapsible images in the preview ----------
   Each image gets a wrapper (.img-box) with a collapse button; a collapsed one shows a one-line bar
   instead. Which images are collapsed is kept per document in this browser (imgFolds: doc id → image
   keys); the Markdown never changes, and print and exports show every image. */
const IMGC_KEY = 'md-editor:imgfold';
const imgFolds = (() => { try { const o = JSON.parse(store.getItem(IMGC_KEY)); return o && typeof o === 'object' ? o : {}; } catch { return {}; } })();
const imgcSave = () => { try { store.setItem(IMGC_KEY, JSON.stringify(imgFolds)); } catch {} };
function imgKey(im) {                              // the same image (by source) is the same key everywhere in the document
  const k = im.dataset.img ? 'img:' + im.dataset.img : im.dataset.rel != null ? 'rel:' + im.dataset.rel : im.dataset.remote || im.getAttribute('src') || '';
  if (k.length <= 300) return k;
  let h = 0x811c9dc5;                              // a data: URI: store a hash, not the image
  for (let i = 0; i < k.length; i++) { h ^= k.charCodeAt(i); h = Math.imul(h, 16777619); }
  return 'h:' + (h >>> 0).toString(36) + ':' + k.length;
}
const imgcSet = doc => new Set((doc && imgFolds[doc.id]) || []);
function imgcStore(doc, set) {
  if (set.size) imgFolds[doc.id] = [...set]; else delete imgFolds[doc.id];
  imgcSave();
}
function imgDecorate(root) {
  if (!active) return;
  const set = imgcSet(active);
  for (const im of root.querySelectorAll('img')) {
    if (im.closest('.img-box, .mmd')) continue;
    const key = imgKey(im);
    if (!key) continue;
    const box = document.createElement('span');
    box.className = 'img-box'; box.dataset.ik = key;
    im.replaceWith(box);
    box.append(im);
    box.insertAdjacentHTML('beforeend', '<button type="button" class="img-bg"><svg class="ic"><use href="#i-contrast"/></svg></button>'
      + '<button type="button" class="img-fold" aria-label="Collapse image" title="Collapse image"><svg class="ic"><use href="#i-chev"/></svg></button>'
      + '<button type="button" class="img-bar" aria-label="Expand image" title="Expand image"><svg class="ic img-chev"><use href="#i-chev"/></svg><svg class="ic"><use href="#i-image"/></svg><span class="img-name"></span><span class="img-dims"></span></button>');
    box.querySelector('.img-name').textContent = (im.getAttribute('alt') || '').trim() || 'Image';
    const loaded = () => {
      const w = im.naturalWidth, h = im.naturalHeight;
      if (!w) return;
      box.classList.toggle('img-small', w < 64 || h < 40);   // an icon-sized image gets no button over it
      box.querySelector('.img-dims').textContent = `${w} × ${h}`;
    };
    im.addEventListener('load', loaded);
    loaded();
    if (set.has(key)) imgcApply(box, true);
  }
  imgBgButtons(root);
}
/* Image backgrounds: by default an image's transparent parts show the theme's background; flipping
   (settings.imgBg) gives every image the opposite one (white in dark mode, black in light mode), so
   dark line art stays visible in dark mode and light art in light mode. Only the background changes. */
function imgBgLabel() {
  const dark = themeDark(), on = !!settings.imgBg;
  const to = on ? 'theme background' : dark ? 'white background' : 'black background';
  return `Show images on ${to}`;
}
// The same setting in the diagram viewer shows the diagram in the other theme's colours (background,
// text, lines and fills), since only a white background behind dark-theme lines would hide them.
function mmBgLabel() {
  return settings.imgBg ? 'Show diagram in theme colours' : `Show diagram in ${themeDark() ? 'light' : 'dark'} colours`;
}
const mmDiagramShown = () => mmDlg.open && !mmDlg.classList.contains('img-mode');
function imgBgButtons(root) {
  const on = !!settings.imgBg, label = imgBgLabel();
  for (const b of (root || document).querySelectorAll('.img-bg, #mmBg')) {
    const l = b.closest('.mm-dlg:not(.img-mode)') ? mmBgLabel() : label;
    b.setAttribute('aria-pressed', on); b.title = l; b.setAttribute('aria-label', l);
  }
}
function applyImgBg() {
  const on = !!settings.imgBg, dark = themeDark(), h = document.documentElement.classList;
  h.toggle('img-bg-flip', on); h.toggle('mm-flip-light', on && dark); h.toggle('mm-flip-dark', on && !dark);
  imgBgButtons();
}
function toggleImgBg() {
  settings.imgBg = !settings.imgBg;
  saveSettings(); applyImgBg();
  if (mmDiagramShown()) toast(settings.imgBg ? `Diagram in ${themeDark() ? 'light' : 'dark'} colours` : 'Diagram in theme colours');
  else toast(settings.imgBg ? `Images on ${themeDark() ? 'white' : 'black'} background` : 'Images on theme background');
}
// Diagram lines, app-wide: smooth curves or right angles ('step'). A diagram whose config names a
// curve (front matter config: … curve:, %%{init}%%, linkStyle … interpolate) keeps its own.
const hasDiagrams = d => !!d && /^ {0,3}(```|~~~)\s*mermaid\b/m.test(d.content);
const mmCurveLabel = () => `Diagram lines: ${settings.mmCurve === 'step' ? 'smooth curves' : 'right angles'}`;
function toggleMmCurve() {
  settings.mmCurve = settings.mmCurve === 'step' ? 'smooth' : 'step';
  saveSettings(); MM.setCurve(settings.mmCurve);
  pvBlocks = null; if (active) renderPreview();       // every diagram is drawn again
  mfShown = ''; mfUpdate();
  toast(settings.mmCurve === 'step' ? 'Diagram lines now turn at right angles' : 'Diagram lines are now smooth curves');
}
// Per diagram: the line-style switch in a diagram's hover bar (preview), the floating preview's head
// and the viewer writes the diagram's own curve into its source (MM.withCurve()) as one edit(). A diagram
// is found by `ln`, the document line of its first source line, and its source `src`: each source line
// is the end of its document line, so what stands before it (a list item's indent, `> `) is kept.
const mmSrcOf = new WeakMap();      // preview .mmd -> its source (data-src is dropped once it is drawn)
const mmCurveTip = kind => kind === 'step' ? 'Smooth lines for this diagram' : 'Right-angle lines for this diagram';
const mmCurveIcon = kind => `<svg class="ic"><use href="#i-${kind === 'step' ? 'lcurve' : 'lstep'}"/></svg>`;
function mmCurveSet(btn, src) {      // show and label a switch for the diagram drawn from `src`, or hide it
  const c = src != null && MM.curveOf(src);
  btn.hidden = !c;
  if (!c) return;
  btn.innerHTML = mmCurveIcon(c.kind);
  btn.title = mmCurveTip(c.kind); btn.setAttribute('aria-label', btn.title);
}
// The diagram behind a preview block, or null (embeds and other documents' diagrams have no line).
function mmOrigin(mmd) {
  return mmd && mmd.closest('#preview') && mmd.dataset.ln != null && mmSrcOf.has(mmd) ? { ln: +mmd.dataset.ln, src: mmSrcOf.get(mmd) } : null;
}
// The preview's switch; keyboard focus goes to the redrawn block's switch.
function mmPreviewCurve(mmd) {
  const o = mmOrigin(mmd), kb = document.activeElement && document.activeElement.closest && document.activeElement.closest('.mmd');
  if (!o || mmFlipCurve(o.ln, o.src) == null) return;
  if (kb) { const b = preview.querySelector(`.mmd[data-ln="${o.ln}"] [data-mm="curve"]`); if (b) b.focus({ preventScroll: true }); }
}
// Switch the diagram at `ln` to the other line style. Returns its new source, or null.
function mmFlipCurve(ln, src) {
  const c = src != null && MM.curveOf(src);
  if (!active || !c) return null;
  const kind = c.kind === 'step' ? 'smooth' : 'step', out = MM.withCurve(src, kind);
  if (out == null) { toast('Could not change this diagram: its config is written on one line. Add curve: under config yourself.'); return null; }
  if (out === src) return src;
  const doc = active.content.split('\n'), body = src.split('\n'), nb = out.split('\n'), pre = [];
  for (let k = 0; k < body.length; k++) {
    const d = doc[ln + k];
    if (d == null || !d.endsWith(body[k])) { toast('Could not find this diagram in the document.'); return null; }
    pre.push(d.slice(0, d.length - body[k].length));
  }
  let a = 0, b = 0;
  while (a < body.length && a < nb.length && body[a] === nb[a]) a++;
  while (b < body.length - a && b < nb.length - a && body[body.length - 1 - b] === nb[nb.length - 1 - b]) b++;
  const lead = pre.find((p, k) => body[k].trim()) ?? '';
  const repl = nb.slice(a, nb.length - b).map(l => (l ? lead + l : lead.trimEnd()));
  const A = ln + a, B = ln + body.length - b;     // document lines [A, B) become repl
  // The viewer is modal, which makes the editor inert: step out of it for the edit (no repaint in
  // between), so the change still goes through the native undo history.
  const modal = mmDlg.open, top = edScroll.scrollTop, pvTop = previewPane.scrollTop, had = document.activeElement;
  if (modal) mmDlg.close();
  withEditor(() => {
    toView(A, true); if (B > A) toView(B - 1, true);   // open folds holding those lines
    const v = editor.value, va = toView(A);
    let from = lineStart(v, va), to = from, text = repl.join('\n');
    if (B > A) {
      to = v.indexOf('\n', lineStart(v, toView(B - 1)));
      if (to < 0) to = v.length;
      if (!repl.length) { if (to < v.length) to++; else if (from > 0) from--; }
    } else text += '\n';
    const d = text.length - (to - from), at = p => (p <= from ? p : p >= to ? p + d : from + text.length);
    edit(from, to, text, at(editor.selectionStart), at(editor.selectionEnd));
  });
  expectEd = top; edScroll.scrollTop = top;
  renderPreview();
  expectPv = pvTop; previewPane.scrollTop = pvTop;
  if (modal) { mmDlg.showModal(); }
  if (had && had !== editor && had !== document.body && had.isConnected) had.focus({ preventScroll: true });
  toast(kind === 'step' ? 'This diagram now has right-angle lines' : 'This diagram now has smooth lines');
  return out;
}
function imgcApply(box, on) {
  box.classList.toggle('img-collapsed', on);
  const im = box.querySelector('img'), dims = box.querySelector('.img-dims');
  // A collapsed lazy image never loads: take its size from the stored record.
  if (on && !dims.textContent && im && im.dataset.img) IDB.get('images', im.dataset.img).then(r => { if (r && r.w && !dims.textContent) dims.textContent = `${r.w} × ${r.h}`; }, () => {});
}
function imgToggle(box, from) {
  if (!active || !box) return;
  const key = box.dataset.ik, on = !box.classList.contains('img-collapsed'), set = imgcSet(active);
  if (on) set.add(key); else set.delete(key);
  imgcStore(active, set);
  for (const b of preview.querySelectorAll('.img-box')) if (b.dataset.ik === key) imgcApply(b, on);
  if (from && document.activeElement === from) box.querySelector(on ? '.img-bar' : '.img-fold').focus({ preventScroll: true });
}
function imgcAll(on) {
  if (!active) return;
  if (previewStale || pvDoc !== active.id || !preview.children.length) renderPreview();
  const boxes = [...preview.querySelectorAll('.img-box')].filter(b => !on || !b.classList.contains('img-small'));   // icons stay
  if (!boxes.length) { toast('This document has no images to collapse.'); return; }
  imgcStore(active, on ? new Set(boxes.map(b => b.dataset.ik)) : new Set());
  for (const b of boxes) imgcApply(b, on);
  toast(on ? 'All images collapsed' : 'All images expanded');
}
const hasComments = doc => !!doc && doc.content.includes('<!-- comments') && readComments(doc.content).length > 0;
const hasImages = doc => !!doc && /!\[/.test(doc.content);
/* Remote images: a picture on another site would tell that site who opened the document and when,
   so the parser leaves it without a src (data-remote) and nothing is fetched until the document is
   allowed to load them: the bar above the preview (#remoteBar), the ⋯ menu or the palette. The
   allowed document ids are kept in store['md-editor:remoteimg']. */
const REMOTE_KEY = 'md-editor:remoteimg';
const remoteDocs = (() => { try { const a = JSON.parse(store.getItem(REMOTE_KEY)); return new Set(Array.isArray(a) ? a.filter(x => typeof x === 'string') : []); } catch { return new Set(); } })();
const remoteSave = () => { try { store.setItem(REMOTE_KEY, JSON.stringify([...remoteDocs])); } catch {} };
const remoteOk = doc => !!doc && remoteDocs.has(doc.id);
const hasRemote = doc => !!doc && (remoteOk(doc) || !!preview.querySelector('img[data-remote]') || /!\[[^\]]*\]\(\s*<?(?:[a-z][\w+.-]*:)?[\\/]{2}/i.test(doc.content));
// Fills in (allowed) or marks as blocked the remote pictures under root.
function resolveRemote(root, doc) {
  const ok = remoteOk(doc);
  for (const im of root.querySelectorAll('img[data-remote]')) {
    const blocked = im.classList.contains('remote-img');
    if (ok) {
      if (blocked) { im.classList.remove('remote-img', 'missing-img'); im.alt = im.dataset.alt || ''; delete im.dataset.alt; }
      if (!im.getAttribute('src')) im.src = im.dataset.remote;
    } else if (!blocked) {
      let host = '';
      try { host = new URL(im.dataset.remote, location.href).host; } catch {}
      im.dataset.alt = im.alt; im.classList.add('missing-img', 'remote-img');
      im.alt = (im.alt ? im.alt + ' ' : '') + `(remote image${host ? ' from ' + host : ''} blocked)`;
    }
  }
}
function setRemote(doc, on) {
  if (!doc) return;
  if (on) remoteDocs.add(doc.id); else remoteDocs.delete(doc.id);
  remoteSave();
  if (doc === active) {
    if (on) resolveRemote(preview, doc);
    else { pvBlocks = null; renderPreview(); }                 // drop the loaded pictures
    renderRemoteBar();
  }
  toast(on ? 'Remote images load in this document' : 'Remote images are blocked in this document');
}
function renderRemoteBar() {
  const bar = $('#remoteBar');
  const n = active && !remoteOk(active) ? preview.querySelectorAll('img.remote-img').length : 0;
  bar.hidden = !n;
  if (n) $('#remoteMsg').textContent = `${n === 1 ? '1 remote image is' : n + ' remote images are'} blocked to protect your privacy.`;
}

function renderPreview() {
  clearTimeout(renderTimer); renderTimer = 0;
  if (!active) return;
  const { headings, parts } = MD.parse(active.content, { ...mdOpts(active), parts: true });
  const all = active.content.trim() && parts.length ? parts.slice() : ['<p class="empty-doc">Nothing to preview yet.</p>'];
  const back = backlinksHtml(active);
  if (back) all.push(back);
  if (printNoted) all.push(commentsHtml(active.content));
  if (!pvPatch(all)) {
    preview.innerHTML = all.join('');
    const kids = preview.children;
    pvBlocks = kids.length === all.length ? all.map((h, k) => ({ html: h, key: pvKey(h), el: kids[k] })) : null;
    pvDoc = active.id;
    resolveImages(preview);
    imgDecorate(preview);
    renderDiagrams(preview, active.id);
  }
  pvZoomRestore();
  renderRemoteBar();
  lastHeadings = headings; headingsStale = false; previewStale = false;
  if (settings.sideTab === 'outline') renderOutline();
  renderStats();
  visFollow();
  changes.update();
  comments.update(); comments.repaint();
  requestAnimationFrame(() => { computeAnchors(); if (document.activeElement === editor) queueSync('ed'); });
}
// The preview's top-level blocks as last drawn ({html, key, el}; key: the HTML without line numbers).
// A re-render keeps every block whose key is unchanged, so typing rebuilds and lays out only the
// blocks it touched, and their diagrams, images and zoom stay as they are. Blocks after an inserted
// or deleted line keep their element and only get their line numbers updated (pvRenumber()).
let pvBlocks = null, pvDoc = null;
// Copied from the preview: with the Markdown it was made from.
preview.addEventListener('copy', e => {
  const sel = getSelection(), r = sel.rangeCount && !sel.isCollapsed ? sel.getRangeAt(0) : null;
  if (!r || !e.clipboardData || !active || !pvBlocks || pvDoc !== active.id || !preview.contains(r.commonAncestorContainer) || e.target.closest('input,textarea')) return;
  let got = null;
  try { got = markdownOf(r, pvBlocks.map(x => x.el), active.content, mdOpts(active)); } catch {}
  if (!got) return;
  e.preventDefault();
  putBoard(e.clipboardData, String(sel), got.md, got.inline, mdOpts(active));
});
const pvKey = h => h.replace(/ data-(?:line|ln)="\d+"/g, '');
function pvPatch(all) {
  const old = pvBlocks, kids = preview.children;
  if (!old || pvDoc !== active.id || kids.length !== old.length || old.some((x, k) => kids[k] !== x.el)) return false;
  const keys = all.map(pvKey), n = all.length, m = old.length;
  let a = 0, b = 0;
  while (a < n && a < m && keys[a] === old[a].key) a++;
  while (b < n - a && b < m - a && keys[n - 1 - b] === old[m - 1 - b].key) b++;
  const mid = all.slice(a, n - b), t = document.createElement('template');
  t.innerHTML = mid.join('');
  const made = [...t.content.children];
  if (made.length !== mid.length) return false;                  // a part that is not one element: draw it all
  t.content.replaceChildren(...made);                            // (without the newlines between them)
  for (let k = a; k < m - b; k++) old[k].el.remove();
  preview.insertBefore(t.content, b ? old[m - b].el : null);
  const next = [...old.slice(0, a), ...mid.map((h, k) => ({ html: h, key: keys[a + k], el: made[k] })), ...old.slice(m - b)];
  const fresh = made.slice();
  for (let k = 0; k < n; k++) {
    const x = next[k];
    if (x.html === all[k]) continue;
    if (!pvRenumber(x.el, all[k])) {                              // (a diagram whose error names a line)
      const r = document.createElement('template'); r.innerHTML = all[k];
      const el = r.content.firstElementChild;
      x.el.replaceWith(el); x.el = el; fresh.push(el);
    }
    x.html = all[k];
  }
  pvBlocks = next;
  for (const el of fresh) { resolveImages(el); imgDecorate(el); }
  // Diagrams: draw the new ones. Every block's key is its index among the document's diagrams, so
  // kept blocks after an inserted or removed diagram are renamed, and their zoom goes with them.
  const mmds = preview.querySelectorAll('.mmd'), views = new Map(), keptKeys = new Set();
  mmRecount(active.id, mmds.length);
  for (const el of mmds) if (el.dataset.src == null && el.dataset.zk) keptKeys.add(el.dataset.zk);
  mmds.forEach((el, k) => {
    const zk = active.id + ':' + k;
    if (el.dataset.src != null) {
      const src = el.dataset.src, ln = el.dataset.ln;
      el.removeAttribute('data-src'); el.dataset.zk = zk;
      if (!keptKeys.has(zk) && pvZoom.views.has(zk)) views.set(zk, pvZoom.views.get(zk));   // an edited diagram keeps its zoom
      mmFill(el, src, zk, ln != null ? +ln : null);
    } else {
      if (pvZoom.views.has(el.dataset.zk)) views.set(zk, pvZoom.views.get(el.dataset.zk));
      el.dataset.zk = zk;
    }
  });
  pvZoom.views = views;
  return true;
}
// Move a kept block's line numbers (data-line, data-ln) to the new HTML's. False when that cannot be
// done in place: the element no longer matches the HTML, or a diagram shows an error with a line number.
function pvRenumber(el, html) {
  if (el.querySelector('.mmd-err')) return false;
  const tags = html.match(/<[a-z][^>]*? data-(?:line|ln)="\d+"[^>]*>/g) || [];
  const els = [...(el.matches('[data-line],[data-ln]') ? [el] : []), ...el.querySelectorAll('[data-line],[data-ln]')];
  if (els.length !== tags.length) return false;
  els.forEach((x, k) => {
    const l = / data-line="(\d+)"/.exec(tags[k]), n = / data-ln="(\d+)"/.exec(tags[k]);
    if (l) x.dataset.line = l[1];
    if (n) x.dataset.ln = n[1];
  });
  return true;
}
// While typing. In the Edit view the preview pane is hidden: keep the stats and the outline
// current and draw the preview once it is shown again (applyView).
function scheduleRender() {
  clearTimeout(renderTimer);
  renderTimer = setTimeout(effView() === 'edit' || effView() === 'visual' || sideOn() ? renderHiddenPreview : renderPreview, active && active.content.length > 60000 ? 260 : 90);
}
function renderHiddenPreview() {
  renderTimer = 0;
  if (!active) return;
  if (/^(?:split|preview)$/.test(effView()) && !sideOn()) { renderPreview(); return; }      // (shown since)
  previewStale = headingsStale = true;
  if (settings.sideTab === 'outline') renderOutline();
  renderStats();
  visFollow();
  changes.update();
  comments.update(); comments.repaint();
}

/* =====================================================================
   Scroll sync (split view)
   A hidden mirror div with the textarea's exact metrics tells us where each
   source line sits; top-level preview blocks carry data-line, so the two
   panes can be mapped onto each other piecewise-linearly.
   ===================================================================== */
const mirror = document.createElement('div');
mirror.className = 'mirror'; mirror.setAttribute('aria-hidden', 'true');
editorPane.appendChild(mirror);
const MIRROR_PROPS = ['fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'lineHeight', 'letterSpacing', 'wordSpacing', 'tabSize',
  'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'textTransform', 'textIndent', 'fontVariantLigatures', 'fontFeatureSettings'];
// Copied once per geometry change (hlGeometry(), the editor's width observer), not per lookup: reading
// computed styles and the width forces a style recalc and a layout, and the popup positions itself
// on every keystroke.
let mirrorOk = false;
function prepMirror() {
  if (mirrorOk) return;
  mirrorOk = true;
  const cs = getComputedStyle(editor);
  for (const p of MIRROR_PROPS) mirror.style[p] = cs[p];
  mirror.style.width = editor.clientWidth + 'px';
}
// Source line index of offset `pos`.
function lineOf(text, pos) {
  let n = 0;
  for (let p = text.indexOf('\n'); p !== -1 && p < pos; p = text.indexOf('\n', p + 1)) n++;
  return n;
}
// The text's lines, reusing the overlay's split when it shows this text.
const srcLines = text => (text === hlFor ? hlSrc : text.split('\n'));
// The overlay can answer position questions when it shows exactly this text: its line divs have
// the textarea's metrics, so a line's offsetTop is where that source line starts. Only the
// caret's own line then goes into the mirror, instead of laying out the whole document.
function hlReady(text) { return !hlRaw && text === hlFor && editorPane.classList.contains('hl-on') && hlEls.length === hlLines.length; }
// Position of character `pos` in the textarea's content coordinates (y: top of its visual line).
// `mark` puts a zero-width character there, so x is right even at the end of a wrapped row.
function posXY(text, pos, mark) {
  prepMirror();
  const sp = document.createElement('span');
  if (mark) sp.textContent = '\u200b';
  let a = 0, b = text.length, y0 = 0;
  const el = hlReady(text) ? hlEls[lineOf(text, pos)] : null;
  if (el) {
    a = text.lastIndexOf('\n', pos - 1) + 1; b = text.indexOf('\n', pos); if (b < 0) b = text.length;
    y0 = el.offsetTop - (parseFloat(mirror.style.paddingTop) || 0);
  }
  mirror.replaceChildren(text.slice(a, pos), sp, text.slice(pos, b) + '\u200b');
  const r = { x: sp.offsetLeft, y: y0 + sp.offsetTop };
  mirror.replaceChildren();
  return r;
}
function offsetY(text, pos) { return posXY(text, pos, false).y; }
function measureLines(text, wanted) {
  if (hlReady(text)) return wanted.map(l => (hlEls[l] ? hlEls[l].offsetTop : 0));
  prepMirror();
  const want = new Set(wanted), spans = new Map(), src = text.split('\n'), frag = document.createDocumentFragment();
  let acc = '';
  for (let i = 0; i < src.length; i++) {
    if (want.has(i)) { if (acc) { frag.append(acc); acc = ''; } const sp = document.createElement('span'); spans.set(i, sp); frag.append(sp); }
    acc += src[i] + (i < src.length - 1 ? '\n' : '');
  }
  frag.append(acc + '\u200b');
  mirror.replaceChildren(frag);
  const out = wanted.map(l => (spans.get(l) ? spans.get(l).offsetTop : 0));
  mirror.replaceChildren();
  return out;
}
/* =====================================================================
   Editor source highlighting (overlay under a transparent-text textarea)
   ===================================================================== */
const HL_MAX = 300000;           // above this many characters, fall back to plain text
const hl = document.createElement('div'), hlIn = document.createElement('div');
hl.className = 'hl'; hl.setAttribute('aria-hidden', 'true'); hlIn.className = 'hl-in';
hl.append(hlIn);
const edScroll = document.createElement('div'), edDoc = document.createElement('div');
edScroll.className = 'ed-scroll'; edDoc.className = 'ed-doc';
editorPane.insertBefore(edScroll, editor); edDoc.append(hl, editor); edScroll.append(edDoc);
let hlRaw = false;    // above HL_MAX the overlay holds the plain text, only to give the scroller its height
let hlLines = [], hlCur = -1, hlTerms = [], hlCache = new Map();
// Incremental state: the text and source lines last drawn, and the scanner state at the start
// of each line ([fence, fenceMm, table, mmCtx]), so the next pass can start at the first change.
let hlFor = null, hlSrc = [], hlSt = [], hlFm = -2, hlFull = true, hlSig = '';
// Find & replace state. `matches` are [s, e) offsets in editor.value (plus the exec result
// for regex replacements); `pos` is the offset the current match is pinned to across edits.
const find = { open: false, q: '', re: null, err: '', matches: [], capped: false, text: null, sig: '', cur: -1, pos: 0, from: null };      // (from: where typing in the bar searches from, in the Visual view)
const HL_PROPS = ['fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'lineHeight', 'letterSpacing', 'wordSpacing', 'tabSize',
  'paddingTop', 'paddingBottom', 'textTransform', 'textIndent', 'fontVariantLigatures', 'fontFeatureSettings'];
function hlGeometry() {
  mirrorOk = false;
  const cs = getComputedStyle(editor);
  for (const p of HL_PROPS) hl.style[p] = cs[p];
  hl.style.width = editor.clientWidth + 'px';
  hl.style.setProperty('--hl-pl', cs.paddingLeft);
  hl.style.setProperty('--hl-pr', cs.paddingRight);
  // A little more room than the textarea's own padding, so a new line fits before the re-render.
  hl.style.paddingBottom = `calc(${cs.paddingBottom} + 100px)`;
  hlScroll();
}
// The textarea is as tall as the overlay, so it never needs to scroll itself. If it does (a
// paste that outgrows it before the overlay re-renders), hand the offset to the scroller.
function hlScroll() { if (editor.scrollTop) { edScroll.scrollTop += editor.scrollTop; editor.scrollTop = 0; } }

// Inline tokens. `ranges` are search-match [start, end) offsets within the line; leaf text
// is split on them so matches show even across token boundaries.
let hlRanges = [];
function hlText(text, off) {
  if (!hlRanges.length) return esc(text);
  let out = '', k = 0;
  for (const [a, b, cls] of hlRanges) {
    const s0 = Math.max(a - off, k), e0 = Math.min(b - off, text.length);
    if (e0 <= s0) continue;
    out += esc(text.slice(k, s0)) + (cls ? `<mark class="${cls}">` : '<mark>') + esc(text.slice(s0, e0)) + '</mark>';
    k = e0;
  }
  return out + esc(text.slice(k));
}
const span = (cls, inner) => `<span class="${cls}">${inner}</span>`;
const RE_HL_DELIM = /^ *\|? *:?-+:? *(?:\| *:?-+:? *)*\|? *$/;
const RE_HL_INLINE = new RegExp([
  String.raw`(\`+)([^\`]|[^\`][\s\S]*?[^\`])\1(?!\`)`,                                // 1,2 code span (same rule as the preview)
  String.raw`\\[!-\/:-@\[-\`{-~]`,                                                     // escape
  String.raw`(!?\[)((?:[^\[\]]|\[[^\[\]]*\])*)(\]\()([^()\s]*(?:\([^()\s]*\)[^()\s]*)*(?:\s+"[^"]*")?)(\))`, // 3-7 link/image
  String.raw`(!?\[)((?:[^\[\]]|\[[^\[\]]*\])+)(\]\[)([^\]]*)(\])`,                    // 8-12 reference link
  String.raw`<(?:https?|mailto|ftp):[^\s<>]+>|(?:https?:\/\/|www\.)[^\s<>]*[^\s<>.,:;"'!?)\]*_~]`, // url
  String.raw`(\*\*|__)(?=\S)([\s\S]*?\S)\13`,                                         // 13,14 strong
  String.raw`(~~)(?=\S)([\s\S]*?\S)~~`,                                                // 15,16 strike
  String.raw`(\*|_)(?=[^\s*_])([\s\S]*?[^\s*_])\17`,                                  // 17,18 em
  String.raw`(\[\[)([^\[\]|\n]+)(\|[^\[\]\n]*)?(\]\])`,                                // 19-22 [[wiki|link]]
  String.raw`(==)(?=[^\s=])([\s\S]*?[^\s=])==`,                                      // 23,24 ==highlight==
].join('|'), 'g');
const RE_HL_TAG = /(^|[\s(])#([\p{L}\p{N}_](?:[\p{L}\p{N}_\/-]*[\p{L}\p{N}_])?)/gu;
let hlTagsOff = false;
function hlPlain(text, off) {
  if (hlTagsOff || !text.includes('#')) return hlText(text, off);
  let out = '', k = 0, m;
  RE_HL_TAG.lastIndex = 0;
  while ((m = RE_HL_TAG.exec(text))) {
    if (!/\p{L}/u.test(m[2])) continue;
    const a = m.index + m[1].length, b = a + 1 + m[2].length;
    out += hlText(text.slice(k, a), off + k) + span('tg', hlText(text.slice(a, b), off + a));
    k = b;
  }
  return out + hlText(text.slice(k), off + k);
}
function hlInline(str, off) {
  let out = '', last = 0, m;
  const re = new RegExp(RE_HL_INLINE.source, 'g');
  while ((m = re.exec(str))) {
    const at = m.index, all = m[0];
    // _emphasis_ only at word boundaries (snake_case stays plain)
    if ((m[13] === '__' || m[17] === '_') && (/\w/.test(str[at - 1] || '') || /\w/.test(str[at + all.length] || ''))) { re.lastIndex = at + 1; continue; }
    out += hlPlain(str.slice(last, at), off + last);
    const o = off + at;
    if (m[1] !== undefined) out += span('c', hlText(all, o));
    else if (all[0] === '\\' && all.length === 2) out += span('m', hlText('\\', o)) + hlText(all[1], o + 1);
    else if (m[3] !== undefined || m[8] !== undefined) {
      const g = m[3] !== undefined ? 3 : 8;
      let k = o;
      const part = (cls, t) => { const h = cls ? span(cls, hlText(t, k)) : hlText(t, k); k += t.length; return h; };
      out += part('m', m[g]) + span('lt', hlInline(m[g + 1], k)); k += m[g + 1].length;
      out += part('m', m[g + 2]) + part('u', m[g + 3]) + part('m', m[g + 4]);
    }
    else if (m[13] !== undefined) out += span('b', span('m', hlText(m[13], o)) + hlInline(m[14], o + 2) + span('m', hlText(m[13], o + 2 + m[14].length)));
    else if (m[15] !== undefined) out += span('s', span('m', hlText('~~', o)) + hlInline(m[16], o + 2) + span('m', hlText('~~', o + 2 + m[16].length)));
    else if (m[17] !== undefined) out += span('i', span('m', hlText(m[17], o)) + hlInline(m[18], o + 1) + span('m', hlText(m[17], o + 1 + m[18].length)));
    else if (m[23] !== undefined) out += span('hi', span('m', hlText('==', o)) + hlInline(m[24], o + 2) + span('m', hlText('==', o + 2 + m[24].length)));
    else if (m[19] !== undefined) {
      const t = m[20], al = m[21] || '';
      out += span('m', hlText('[[', o)) + span('wl', hlText(t, o + 2)) +
        (al ? span('m', hlText('|', o + 2 + t.length)) + hlText(al.slice(1), o + 3 + t.length) : '') + span('m', hlText(']]', o + 2 + t.length + al.length));
    }
    else out += span('u', hlText(all, o));
    last = at + all.length;
  }
  return out + hlPlain(str.slice(last), off + last);
}

// One source line -> HTML, given the fence state and whether the next line underlines it (setext).
// `state`: 'f' inside a fence, 'o' an opening fence line, 't' a table row, '' anything else.
function hlLine(line, state, setext) {
  let m;
  if (state === 'y') return span('fmt', hlText(line, 0));   // YAML front matter
  if (state === 'c') return span('own', hlText(line, 0));   // comments on the page
  if (state === 'f' || state.startsWith('fm')) return /^ {0,3}(`{3,}|~{3,})[ \t]*$/.test(line) ? span('m', hlText(line, 0)) : state !== 'f' ? hlMermaid(line, state) : span('cb', hlText(line, 0));
  if (state === 't') return hlTableRow(line, 0);
  if (state === 'o' && (m = line.match(/^( {0,3})(`{3,}|~{3,})(.*)$/))) return hlText(m[1], 0) + span('m', hlText(m[2], m[1].length)) + span('li', hlText(m[3], m[1].length + m[2].length));
  if ((m = line.match(/^( {0,3})(#{1,6})([ \t].*|)$/))) {
    const lvl = m[2].length, rest = m[3];
    const close = rest.match(/^(.*?)([ \t]+#+[ \t]*)?$/);
    hlTagsOff = true;
    try { return span(`h h${lvl}`, hlText(m[1], 0) + span('m', hlText(m[2], m[1].length)) + hlInline(close[1], m[1].length + lvl) +
      (close[2] ? span('m', hlText(close[2], m[1].length + lvl + close[1].length)) : '')); } finally { hlTagsOff = false; }
  }
  if (/^ {0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$/.test(line) || /^ {0,3}=+[ \t]*$/.test(line)) return span('hr', hlText(line, 0));
  if (setext) { hlTagsOff = true; try { return span(`h h${setext}`, hlInline(line, 0)); } finally { hlTagsOff = false; } }
  if ((m = line.match(/^( {0,3}\[\^[^\]\s]+\]:)/))) return span('lt', hlText(m[1], 0)) + hlInline(line.slice(m[1].length), m[1].length);   // footnote
  if ((m = line.match(/^( {0,3}\[[^\]]+\]:)([ \t]*)/))) return span('lt', hlText(m[1], 0)) + hlText(m[2], m[1].length) + span('u', hlText(line.slice(m[0].length), m[0].length));
  let pre = '', off = 0;
  if ((m = line.match(/^( {0,3}(?:>[ \t]?)+)/))) {
    pre += span('m', hlText(m[1], 0)); off = m[1].length;
    return pre + span('q', hlBody(line.slice(off), off));
  }
  return hlBody(line, 0);
}
// Mermaid source inside a ```mermaid fence. `state` is 'fm:<context>' (MD.mmNext), plus '!'
// when the diagram fails on this line (underlined from its first non-blank character).
function hlMermaid(line, state) {
  const err = state.endsWith('!'), ctx = state.replace(/^fm:?|!$/g, '') || 'pre';
  let out = '', k = 0;
  const lead = err ? /^\s*/.exec(line)[0].length : -1;
  for (const [cls, t] of MD.mmTokens(line, ctx)) {
    if (k <= lead && lead < k + t.length && lead > k) {           // split a token at the underline start
      const a = t.slice(0, lead - k), b = t.slice(lead - k);
      out += (cls ? span('hl-' + cls, hlText(a, k)) : hlText(a, k)) + '<span class="mm-err">' + (cls ? span('hl-' + cls, hlText(b, lead)) : hlText(b, lead));
    } else {
      if (k === lead) out += '<span class="mm-err">';
      out += cls ? span('hl-' + cls, hlText(t, k)) : hlText(t, k);
    }
    k += t.length;
  }
  return err && lead < line.length ? out + '</span>' : out;
}
function hlBody(line, off) {
  let m, pre = '';
  if ((m = line.match(/^([ \t]*)([-*+]|\d{1,9}[.)])([ \t]+)(\[[ xX]\](?=[ \t]|$))?/))) {
    pre = hlText(m[1], off) + span('li', hlText(m[2], off + m[1].length)) + hlText(m[3], off + m[1].length + m[2].length);
    let k = m[1].length + m[2].length + m[3].length;
    if (m[4]) { pre += span('tk', hlText(m[4], off + k)); k += m[4].length; }
    const ws = line.slice(k).match(/^[ \t]*/)[0], rest = line.slice(k + ws.length);
    pre += hlText(ws, off + k); k += ws.length;
    return pre + (m[4] && /x/i.test(m[4]) ? span('s', hlInline(rest, off + k)) : hlInline(rest, off + k));
  }
  if ((m = line.match(/^( {0,3}:)([ \t]+)(?=\S)/))) return span('li', hlText(m[1], off)) + hlText(m[2], off + m[1].length) + hlInline(line.slice(m[0].length), off + m[0].length);   // a definition
  return hlInline(line, off);
}
// Table row: dim the pipes and the delimiter row, highlight cell contents.
function hlTableRow(line, off) {
  if (RE_HL_DELIM.test(line)) return span('tbl', hlText(line, off));
  let out = '', k = 0;
  for (const part of line.split(/(?<!\\)(\|)/)) { out += part === '|' ? span('tbl', hlText('|', off + k)) : hlInline(part, off + k); k += part.length; }
  return out;
}
function hlRangesFor(line) {
  if (!hlTerms.length) return [];
  const low = line.toLowerCase(), r = [];
  for (const t of hlTerms) { let i = low.indexOf(t); while (i >= 0) { r.push([i, i + t.length]); i = low.indexOf(t, i + t.length); } }
  r.sort((a, b) => a[0] - b[0]);
  const merged = [];
  for (const x of r) { const last = merged[merged.length - 1]; if (last && x[0] <= last[1]) last[1] = Math.max(last[1], x[1]); else merged.push(x); }
  return merged;
}
// The overlay's lines (.hl-ln) sit in blocks (.hl-blk) of about HL_BLK lines, so an edit makes
// the browser lay out one block rather than every line of the document. Blocks hold a varying
// number of lines: inserted lines join the block of their neighbour, a block past 2 × HL_BLK is
// split and an emptied one removed, so nothing shifts lines between blocks. Address a line only
// through hlEls (line index -> element), never by position among hlIn's children.
const HL_BLK = 64;
let hlEls = [];
// Replace `del` lines at line index `at` with new lines built from the HTML strings `htmls`.
function hlSplice(at, del, htmls) {
  const after = hlEls[at + del] || null, before = at > 0 ? hlEls[at - 1] : null;
  for (let k = at; k < at + del; k++) {
    const el = hlEls[k], blk = el.parentNode;
    el.remove();
    if (blk && !blk.firstChild) blk.remove();
  }
  let els = [];
  if (htmls.length) {
    const tpl = document.createElement('template');
    tpl.innerHTML = htmls.map(h => `<div class="hl-ln">${h}</div>`).join('');
    els = Array.from(tpl.content.children);
    let blk;
    if (after) { blk = after.parentNode; blk.insertBefore(tpl.content, after); }
    else if (before) { blk = before.parentNode; blk.append(tpl.content); }
    else { blk = document.createElement('div'); blk.className = 'hl-blk'; hlIn.append(blk); blk.append(tpl.content); }
    if (blk.childElementCount > 2 * HL_BLK) {
      const lines = Array.from(blk.children);
      let ref = blk;
      for (let i = HL_BLK; i < lines.length; i += HL_BLK) {
        const nb = document.createElement('div'); nb.className = 'hl-blk';
        nb.append(...lines.slice(i, i + HL_BLK));
        ref.after(nb); ref = nb;
      }
    }
  }
  hlEls = hlEls.slice(0, at).concat(els, hlEls.slice(at + del));
}
function renderEditorHL() {
  // An insert that outgrew the textarea (it is only as tall as the overlay was) made the
  // browser scroll the textarea itself to reveal the caret. Undo that once the overlay has
  // grown, and reveal the caret through the shared scroller instead.
  const inner = editor.scrollTop;
  renderEditorLines();
  if (inner) { editor.scrollTop = 0; revealCaret(); }
}
function renderEditorLines() {
  const text = editor.value;
  findSync(text);
  const on = text.length <= HL_MAX;
  editorPane.classList.toggle('hl-on', on);
  if (!on) {
    const ln = document.createElement('div'); ln.className = 'hl-ln'; ln.textContent = text + '​';
    hlIn.replaceChildren(ln); hlEls = []; hlLines = []; hlCur = -1; hlRaw = true; hlFor = null; hlSrc = []; hlSt = []; hlFull = true;
    return;
  }
  if (hlRaw) { hlIn.replaceChildren(); hlEls = []; hlRaw = false; }
  const lines = text.split('\n'), N = lines.length, fmEnd = MD.frontMatter(lines);
  // Find-bar matches (global offsets) replace the sidebar-search marks while the bar has a query.
  const fm = find.open && find.re && effView() !== 'visual' ? find.matches : null;
  // A full pass when what every line depends on changed (find marks, search terms, front matter,
  // diagram errors: hlFull); otherwise start at the first changed line and stop as soon as the
  // scanner state matches the last pass again in the unchanged tail.
  const own = MD.commentBlocks(lines), isOwn = k => own.some(c => k >= c.a && k <= c.b);      // (the page's comments)
  const sig = (fm ? 'F' : '') + '\u0001' + own.map(c => c.b - c.a).join() + '\u0001' + hlTerms.join('\u0001');
  const full = hlFull || !!fm || sig !== hlSig || fmEnd !== hlFm || !hlSrc.length || hlCache.size > 2 * N + 2000;
  hlFull = false; hlSig = sig; hlFm = fmEnd;
  const next = new Array(N), st = new Array(N), cache = full ? new Map() : hlCache;
  let fence = null, fenceMm = false, table = false, mmCtx = 'pre';
  let i = 0, sfx = N, delta = 0;
  if (!full) {
    const old = hlSrc, on2 = old.length;
    let a = 0, b = 0;
    while (a < N && a < on2 && lines[a] === old[a]) a++;
    while (b < N - a && b < on2 - a && lines[N - 1 - b] === old[on2 - 1 - b]) b++;
    i = Math.max(0, a - 1);                   // the line above a change can turn into a setext heading or a table head
    sfx = N - b; delta = N - on2;
    for (let k = 0; k < i; k++) { next[k] = hlLines[k]; st[k] = hlSt[k]; }
    if (hlSt[i]) [fence, fenceMm, table, mmCtx] = hlSt[i];
  }
  let fp = 0, ls = 0;
  for (; i < N; i++) {
    if (i >= sfx) {
      const o = hlSt[i - delta];
      if (o && o[0] === fence && o[1] === fenceMm && o[2] === table && o[3] === mmCtx) {
        for (let k = i; k < N; k++) { next[k] = hlLines[k - delta]; st[k] = hlSt[k - delta]; }
        break;
      }
    }
    st[i] = [fence, fenceMm, table, mmCtx];
    const l = lines[i];
    let rs = null, rkey = '';
    if (fm) {
      const le = ls + l.length;
      while (fp < fm.length && fm[fp].e <= ls) fp++;
      rs = [];
      for (let q = fp; q < fm.length && fm[q].s <= le; q++) {
        const a = Math.max(fm[q].s, ls) - ls, b = Math.min(fm[q].e, le) - ls;
        if (b > a) rs.push([a, b, q === find.cur ? 'cur' : '']);
      }
      rkey = 'F' + rs.map(r => r.join(',')).join(';');
      ls = le + 1;
    }
    let setext = 0;
    if (i > fmEnd && !fence && l.trim() && i + 1 < N) {
      const nx = lines[i + 1];
      if (/^ {0,3}=+[ \t]*$/.test(nx)) setext = 1;
      else if (/^ {0,3}-+[ \t]*$/.test(nx) && !/^\s*([-*+>#]|\d+[.)]|`{3}|~{3})/.test(l)) setext = 2;
    }
    // Tables: a row with pipes followed by a delimiter row starts one; it runs to the next blank line.
    if (i > fmEnd && !fence && !table && l.includes('|') && i + 1 < N && RE_HL_DELIM.test(lines[i + 1]) && lines[i + 1].includes('-')) table = true;
    else if (table && !l.trim()) table = false;
    const mine = own.length > 0 && isOwn(i);
    if (mine) { fence = null; table = false; setext = 0; }
    const f = i > fmEnd && !mine ? l.match(/^ {0,3}(`{3,}|~{3,})(.*)$/) : null;
    const opens = !fence && !!f && !(f[1][0] === '`' && f[2].includes('`'));
    if (opens) table = false;
    let state = mine ? 'c' : i <= fmEnd ? 'y' : fence ? 'f' : opens ? 'o' : table ? 't' : '';
    if (fence && fenceMm) { state = 'fm:' + mmCtx + (mmErr.get(i) === l ? '!' : ''); mmCtx = MD.mmNext(mmCtx, l); }
    const key = state + '\u0001' + setext + '\u0001' + rkey + '\u0001' + l;
    let h = cache.get(key) ?? hlCache.get(key);
    if (h === undefined) { hlRanges = rs || hlRangesFor(l); h = (isFoldTok(l) ? foldPh(l) : hlLine(l, state, setext)) || '​'; hlRanges = []; }
    cache.set(key, h);
    next[i] = h;
    if (opens) { fence = f[1]; fenceMm = MD.fenceLang(f[2]) === 'mermaid'; mmCtx = 'pre'; }
    else if (fence && f && f[1][0] === fence[0] && f[1].length >= fence.length && !f[2].trim()) fence = null;
  }
  // A full pass keeps only what this text uses, so the cache never outgrows the document.
  hlCache = cache;
  // Patch the DOM: keep the common prefix and suffix; in between, lines that only changed in
  // place are updated one by one, so far-apart changes (find marks) do not rebuild the middle.
  const prev = hlLines;
  let a = 0, b = 0;
  while (a < prev.length && a < N && prev[a] === next[a]) a++;
  while (b < prev.length - a && b < N - a && prev[prev.length - 1 - b] === next[N - 1 - b]) b++;
  const kids = hlEls;
  if (hlCur >= 0 && kids[hlCur]) kids[hlCur].classList.remove('cur');
  if (prev.length === N) {
    for (let k = a; k < N - b; k++) if (prev[k] !== next[k]) kids[k].innerHTML = next[k];
  } else hlSplice(a, prev.length - a - b, next.slice(a, N - b));
  hlLines = next; hlSrc = lines; hlSt = st; hlFor = text;
  hlCur = -1;
  mmBrackets.key = null; curKey = null;
  for (const el of paraEls) el.classList.remove('para');   // indices shifted
  paraEls = []; paraRange = [-1, -1];
  updateCurLine();
  mfUpdate();       // (the textarea scrolling itself is handed over by its scroll event: reading scrollTop here would force a layout)
  clearTimeout(mmErrTimer);
  if (text !== mmErrText) mmErrTimer = setTimeout(mmCheck, 900);
}
// Diagram errors, found after a pause in typing: doc line index -> that line's text (a mark is shown
// only while the line still reads the same, so an edit never leaves it on the wrong line).
let mmErr = new Map(), mmErrText = null, mmErrTimer = 0;
// Each block's error line (within its source, or -1) by source. Kept here rather than relying on
// MM.render()'s cache: a document with more blocks than that cache holds would draw every block again
// on every check. Only the sources of the last check are kept.
let mmErrSrc = new Map();
function mmCheck() {
  const text = editor.value;
  mmErrText = text;
  const next = new Map(), seen = new Map();
  if (active && editorPane.classList.contains('hl-on')) {
    const lines = text.split('\n');
    for (const f of mfScan(text)) {
      if (!f.src.trim()) continue;
      let el = seen.get(f.src) ?? mmErrSrc.get(f.src);
      if (el === undefined) { const r = MM.render(f.src); el = r.error && r.line != null ? r.line : -1; }
      seen.set(f.src, el);
      const i = el >= 0 ? f.a + 1 + el : -1;
      if (i > f.a && (f.open ? i <= f.b : i < f.b)) next.set(i, lines[i]);
    }
  }
  mmErrSrc = seen;
  if (next.size === mmErr.size && [...next].every(([i, t]) => mmErr.get(i) === t)) return;
  mmErr = next;
  hlFull = true;
  renderEditorLines();
}
// The bracket pair at the caret inside a diagram: matched pairs get one colour, a lone bracket another.
const BR_OK = !!(window.CSS && CSS.highlights && typeof Highlight === 'function');
const BR_OPEN = '([{', BR_CLOSE = ')]}';
function mmBrackets() {
  if (!BR_OK) return;
  const good = [], bad = [];
  if (document.activeElement === editor && editor.selectionStart === editor.selectionEnd && editorPane.classList.contains('hl-on')) {
    const text = editor.value, pos = editor.selectionStart;
    const line = lineOf(text, pos);
    const f = mfScan(text).find(x => line > x.a && (x.open ? line <= x.b : line < x.b));
    if (f) {
      const lines = srcLines(text), at = [];     // [line, col, char] of every bracket that counts
      let ctx = 'pre';
      for (let i = f.a + 1; i <= (f.open ? f.b : f.b - 1); i++) {
        const l = lines[i], kind = ctx.split('.')[0];
        // Not brackets: comments, quoted text, ER cardinalities (}o, |{), sequence arrows (-), --)).
        const skip = new Array(l.length).fill(false), mark = re => { for (const m of l.matchAll(re)) for (let k = m.index; k < m.index + m[0].length; k++) skip[k] = true; };
        mark(/%%.*$/g); mark(/"[^"]*"?/g);
        if (kind === 'er') mark(/[|}][|o](?:--|\.\.)[|o][|{]/g);
        if (kind === 'seq') mark(/--?\)/g);
        for (let c = 0; c < l.length; c++) {
          const ch = l[c];
          if (skip[c]) continue;
          if (BR_OPEN.includes(ch) || BR_CLOSE.includes(ch)) at.push([i, c, ch]);
          else if (ch === '>' && kind === 'flow' && c && /[\p{L}\p{N}_]/u.test(l[c - 1])) at.push([i, c, '>']);   // A>text] (asymmetric shape)
        }
        ctx = MD.mmNext(ctx, l);
      }
      const pair = new Map(), stack = [];
      for (let k = 0; k < at.length; k++) {
        const ch = at[k][2];
        if (ch === '>' || BR_OPEN.includes(ch)) { stack.push(k); continue; }
        const want = BR_OPEN[BR_CLOSE.indexOf(ch)];
        const top = stack.length ? at[stack[stack.length - 1]][2] : null;
        if (top === want || (ch === ']' && top === '>')) { const o = stack.pop(); pair.set(o, k); pair.set(k, o); }
      }
      const col = pos - (text.lastIndexOf('\n', pos - 1) + 1);
      let k = at.findIndex(b => b[0] === line && b[1] === col - 1);
      if (k < 0) k = at.findIndex(b => b[0] === line && b[1] === col);
      if (k >= 0) {
        if (pair.has(k)) good.push(at[k], at[pair.get(k)]);
        else if (at[k][2] !== '>') bad.push(at[k]);
      }
    }
  }
  const key = JSON.stringify([good, bad]);
  if (key === mmBrackets.key && CSS.highlights.has('mm-br') === !!good.length) return;
  mmBrackets.key = key;
  const range = ([i, c]) => {
    const el = hlEls[i];
    if (!el) return null;
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n, k = 0; (n = w.nextNode()); k += n.length) if (c < k + n.length) { const r = document.createRange(); r.setStart(n, c - k); r.setEnd(n, c - k + 1); return r; }
    return null;
  };
  const set = (name, list) => { const rs = list.map(range).filter(Boolean); if (rs.length) CSS.highlights.set(name, new Highlight(...rs)); else CSS.highlights.delete(name); };
  set('mm-br', good); set('mm-br-bad', bad);
}
// Runs on input, selection changes, keyup, focus...: several times per keystroke, so it returns at
// once when nothing it depends on changed (renderEditorLines clears curKey after redrawing lines).
let curKey = null;
function updateCurLine() {
  const v = editor.value, s0 = editor.selectionStart, e0 = editor.selectionEnd, foc = document.activeElement === editor, view = effView();
  if (curKey && curKey[0] === v && curKey[1] === s0 && curKey[2] === e0 && curKey[3] === foc && curKey[4] === view && curKey[5] === focusOn) return;
  curKey = [v, s0, e0, foc, view, focusOn];
  mmBrackets();
  let idx = -1;
  if (document.activeElement === editor && editor.selectionStart === editor.selectionEnd) {
    const v = editor.value, s = editor.selectionStart;
    idx = lineOf(v, s);
  }
  updatePara();
  if (idx === hlCur) { mfUpdate(); return; }
  const kids = hlEls;
  if (hlCur >= 0 && kids[hlCur]) kids[hlCur].classList.remove('cur');
  if (idx >= 0 && kids[idx]) kids[idx].classList.add('cur');
  hlCur = idx;
  mfUpdate();
}
// Focus mode: mark the lines of the paragraph (run of non-blank lines) around the caret.
let paraRange = [-1, -1], paraEls = [];
function updatePara() {
  const kids = hlEls;
  let a = -1, b = -1;
  if (focusOn && editorPane.classList.contains('hl-on')) {
    const v = editor.value, s = editor.selectionStart, src = srcLines(v);
    const line = lineOf(v, s);
    a = b = line;
    if (src[line] && src[line].trim()) {
      while (a > 0 && src[a - 1].trim()) a--;
      while (b < src.length - 1 && src[b + 1].trim()) b++;
    }
  }
  if (a === paraRange[0] && b === paraRange[1]) return;
  for (const el of paraEls) el.classList.remove('para');
  paraEls = [];
  for (let i = a; i >= 0 && i <= b; i++) if (kids[i]) { kids[i].classList.add('para'); paraEls.push(kids[i]); }
  paraRange = [a, b];
}
function setHlTerms() {
  const q = search.value.trim().toLowerCase();
  const terms = q ? q.split(/\s+/).filter(Boolean) : [];
  if (terms.join('\u0001') === hlTerms.join('\u0001')) return;
  hlTerms = terms; hlCache.clear(); renderEditorHL(); visFind();
}
editor.addEventListener('scroll', hlScroll, { passive: true });
document.addEventListener('selectionchange', () => { if (document.activeElement === editor) updateCurLine(); });
editor.addEventListener('focus', updateCurLine);
editor.addEventListener('blur', updateCurLine);
editor.addEventListener('select', updateCurLine);
editor.addEventListener('keyup', updateCurLine);
editor.addEventListener('pointerup', updateCurLine);

let anchors = null, expectEd = null, expectPv = null, syncRaf = 0;
function computeAnchors() {
  anchors = null;
  if (!active || app.dataset.view !== 'split' || sideOn() || narrowMQ.matches) return;
  const blocks = Array.from(preview.children).filter(el => el.dataset.line !== undefined);
  if (!blocks.length) return;
  const edY = measureLines(editor.value, blocks.map(b => toView(+b.dataset.line)));
  const base = previewPane.getBoundingClientRect().top - previewPane.scrollTop;
  const ed = [0], pv = [0];
  blocks.forEach((b, i) => {
    const y1 = edY[i], y2 = b.getBoundingClientRect().top - base;
    if (y1 > ed[ed.length - 1] && y2 > pv[pv.length - 1]) { ed.push(y1); pv.push(y2); }
  });
  ed.push(Math.max(ed[ed.length - 1] + 1, edScroll.scrollHeight));
  pv.push(Math.max(pv[pv.length - 1] + 1, previewPane.scrollHeight));
  anchors = { ed, pv };
}
function interp(y, a, b) {
  let i = 0;
  while (i < a.length - 2 && y >= a[i + 1]) i++;
  const r = (y - a[i]) / ((a[i + 1] - a[i]) || 1);
  return b[i] + r * (b[i + 1] - b[i]);
}
function queueSync(from) {
  if (!anchors) return;
  cancelAnimationFrame(syncRaf);
  syncRaf = requestAnimationFrame(() => {
    if (!anchors) return;
    const [src, dst, a, b] = from === 'ed' ? [edScroll, previewPane, anchors.ed, anchors.pv] : [previewPane, edScroll, anchors.pv, anchors.ed];
    const sMax = src.scrollHeight - src.clientHeight, dMax = dst.scrollHeight - dst.clientHeight;
    let t = sMax > 0 && src.scrollTop >= sMax - 1 ? dMax : interp(src.scrollTop, a, b);
    t = Math.round(Math.max(0, Math.min(dMax, t)));
    if (Math.abs(dst.scrollTop - t) > 1) {
      if (from === 'ed') expectPv = t; else expectEd = t;
      dst.scrollTop = t;
    }
  });
}
edScroll.addEventListener('scroll', () => {
  if (expectEd !== null && Math.abs(edScroll.scrollTop - expectEd) < 2) { expectEd = null; return; }
  expectEd = null; queueSync('ed');
}, { passive: true });
previewPane.addEventListener('scroll', () => {
  if (expectPv !== null && Math.abs(previewPane.scrollTop - expectPv) < 2) { expectPv = null; return; }
  expectPv = null; queueSync('pv');
}, { passive: true });
let resizeRaf = 0;
const paneRO = new ResizeObserver(() => { cancelAnimationFrame(resizeRaf); resizeRaf = requestAnimationFrame(() => { hlGeometry(); computeAnchors(); queueSync('ed'); }); });
paneRO.observe($('#panes')); paneRO.observe(editorPane);
// The text width also changes when the scroller's scrollbar appears or goes. Watched here rather
// than read after every keystroke, which would force a layout of the whole document each time.
let edWidth = -1;
new ResizeObserver(es => {
  const w = es[es.length - 1].contentRect.width;
  if (w === edWidth) return;
  edWidth = w; mirrorOk = false;
  if (editor.clientWidth && hl.style.width !== editor.clientWidth + 'px') hl.style.width = editor.clientWidth + 'px';
}).observe(editor);
preview.addEventListener('load', () => { cancelAnimationFrame(resizeRaf); resizeRaf = requestAnimationFrame(computeAnchors); }, true);

function lineStart(text, line) { let pos = 0; for (let k = 0; k < line && pos !== -1; k++) { pos = text.indexOf('\n', pos); if (pos !== -1) pos++; } return pos < 0 ? text.length : pos; }
function goToHeading(id, line) {
  if (narrowMQ.matches) sideOff();
  const view = app.dataset.view;
  if (view === 'visual') {
    const k = headingsNow().findIndex(h => h.id === id), hs = vis.headings(), el = hs.length === headingsNow().length ? hs[k] : null;
    visPart.close();
    if (el) {
      const show = () => { visualPane.scrollTop += el.getBoundingClientRect().top - visualPane.getBoundingClientRect().top - 24; };
      if (!narrowMQ.matches) vis.goToLine(el);
      show(); requestAnimationFrame(show);         // (Safari first shows where the caret was before)
    }
    else visShowLine(line);
    if (narrowMQ.matches) closeDrawer();
    return;
  }
  if (view !== 'edit') {
    const el = preview.querySelector('#' + CSS.escape('h-' + id));
    if (el) {
      const t = el.getBoundingClientRect().top - previewPane.getBoundingClientRect().top + previewPane.scrollTop - 16;
      expectPv = Math.round(Math.max(0, Math.min(previewPane.scrollHeight - previewPane.clientHeight, t)));
      previewPane.scrollTop = expectPv;
    }
  }
  if (view !== 'preview') {
    line = toView(line, true);
    const y = measureLines(editor.value, [line])[0];
    expectEd = Math.round(Math.max(0, Math.min(edScroll.scrollHeight - edScroll.clientHeight, y - 24)));
    edScroll.scrollTop = expectEd;
    const pos = lineStart(editor.value, line);
    editor.setSelectionRange(pos, pos);
    if (!narrowMQ.matches) editor.focus({ preventScroll: true });
  }
  if (narrowMQ.matches) closeDrawer();
}

/* ---------- Folding ----------
   A folded section's lines leave the textarea: they are replaced by one line holding a single
   private-use "token" character, and foldTexts maps the token to the text it stands for (which
   may hold tokens of folds inside it). The document itself (active.content, saving, preview,
   search, links) is always the full text, unfoldText(editor.value). Folding and unfolding go
   through edit(), so each is one native undo step, and undo can bring a token back at any time,
   which is why foldTexts never forgets one. The overlay draws a token line as a "⋯ N lines"
   label (foldPh) over the transparent token, so line metrics stay identical. Deleting a token
   deletes what it stands for, like deleting any other text. */
const foldTexts = new Map();
const RE_FOLD_TOK = /[-]/, RE_FOLD_TOKS = /[-]/g;
let foldNext = 0xE000;
const isFoldTok = l => l.length === 1 && foldTexts.has(l);
const hasFolds = v => foldTexts.size > 0 && RE_FOLD_TOK.test(v);
function unfoldText(v) {
  if (!hasFolds(v)) return v;
  return v.replace(RE_FOLD_TOKS, c => (foldTexts.has(c) ? unfoldText(foldTexts.get(c)) : c));
}
function foldTok(v) {
  const full = unfoldText(v);
  for (let k = 0; k < 6400; k++) {
    const c = String.fromCharCode(foldNext);
    foldNext = foldNext >= 0xF8FF ? 0xE000 : foldNext + 1;
    if (!foldTexts.has(c) && !full.includes(c)) return c;
  }
  return null;
}
const foldLabel = c => { const n = unfoldText(foldTexts.get(c)).split('\n').length; return `⋯ ${n} line${n === 1 ? '' : 's'}`; };
const foldPh = c => `<span class="fold-ph" data-label="${foldLabel(c)}">${c}</span>`;
const RE_FOLD_H = /^ {0,3}(#{1,6})(?:[ \t]|$)/, RE_FOLD_LI = /^(\s*)(?:[-*+]|\d+[.)])[ \t]/;
// The view lines [a, b] that folding line L hides: a heading's section (up to the next heading of
// the same or a higher level), a fenced block's body, or a list item's indented children; trailing
// blank lines stay visible. Null when L does not fold or is folded already.
let foldInfo = null;
function foldLinesInfo(lines) {
  if (foldInfo && foldInfo.lines === lines) return foldInfo;
  const code = MD.codeLines(lines), fm = MD.frontMatter(lines), under = new Map(), heads = new Map();
  for (const h of MD.underlined(lines, code, isFoldTok)) { under.set(h.k, h); for (let k = h.k + 1; k <= h.u; k++) heads.set(k, h.k); }
  return (foldInfo = { lines, code, fences: MD.fences(lines), fm, under, heads });
}
// An underlined heading has more lines than one: the first, for any of them; and the last, for the first.
const foldHead = (lines, L) => foldLinesInfo(lines).heads.get(L) ?? L;
const foldHeadEnd = (lines, L) => foldLinesInfo(lines).under.get(L)?.u ?? L;
function foldLevel(lines, L) {
  const { code, fm, under } = foldLinesInfo(lines), m = L > fm && !code[L] && RE_FOLD_H.exec(lines[L]);
  return m ? m[1].length : under.get(L)?.level || 0;
}
function foldRangeAt(lines, L) {
  const line = lines[L], z = foldHeadEnd(lines, L);
  if (line == null || !line.trim() || (lines[z + 1] != null && isFoldTok(lines[z + 1]))) return null;
  const { code, fences, fm } = foldLinesInfo(lines);
  if (L <= fm) return null;
  const own = MD.commentBlocks(lines).find(c => c.a > L);          // (the page's comments are in no section)
  const trim = (a, b) => { if (own) b = Math.min(b, own.a - 1); while (b >= a && !lines[b].trim()) b--; return b >= a ? { a, b } : null; };
  const fence = fences.find(f => f.a === L);
  if (fence) return trim(L + 1, fence.open ? fence.b : fence.b - 1);
  if (code[L]) return null;
  const lvl = foldLevel(lines, L);
  if (lvl) {
    let b = lines.length - 1;
    for (let k = z + 1; k < lines.length; k++) { const n = foldLevel(lines, k); if (n && n <= lvl) { b = k - 1; break; } }
    return trim(z + 1, b);
  }
  const m = RE_FOLD_LI.exec(line);
  if (m) {
    const ind = m[1].length;
    let b = L;
    for (let k = L + 1; k < lines.length; k++) {
      if (!lines[k].trim()) continue;
      if (/^\s*/.exec(lines[k])[0].length > ind || isFoldTok(lines[k])) b = k; else break;
    }
    return b > L ? trim(L + 1, b) : null;
  }
  return null;
}
// The line a fold command at view line L acts on: L itself, or the nearest heading above whose section holds L.
function foldTarget(lines, L) {
  L = foldHead(lines, L);
  if (foldRangeAt(lines, L)) return L;
  for (let k = L - 1; k >= 0; k--) { const r = foldLevel(lines, k) && foldRangeAt(lines, k); if (r && r.b >= L) return k; }
  return -1;
}
function foldAt(L) {
  const v = editor.value, lines = srcLines(v), r = foldRangeAt(lines, L);
  if (!r) return false;
  const start = lineStart(v, r.a), end = lineStart(v, r.b) + lines[r.b].length, c = foldTok(v);
  if (!c) return false;
  foldTexts.set(c, v.slice(start, end));
  const map = p => (p < start ? p : p > end ? p - (end - start) + 1 : start - 1);
  const s = map(editor.selectionStart), e = map(editor.selectionEnd), top = edScroll.scrollTop;
  edit(start, end, c, s, e);
  edScroll.scrollTop = top;
  return true;
}
// Unfold the token at offset p; the caret goes to the start of the text unless it was elsewhere.
function unfoldAt(p, caretIn) {
  const v = editor.value, c = v[p];
  if (!foldTexts.has(c)) return false;
  const t = foldTexts.get(c), d = t.length - 1;
  const map = x => (x <= p ? x : x + d);
  const s = caretIn ? p : map(editor.selectionStart), e = caretIn ? p : map(editor.selectionEnd), top = edScroll.scrollTop;
  edit(p, p + 1, t, s, e);
  edScroll.scrollTop = top;
  return true;
}
// View line L's fold: the token on the line after it (a folded line) or on L itself (the placeholder).
function unfoldLine(L, caretIn) {
  const v = editor.value, lines = srcLines(v);
  for (const k of [foldHeadEnd(lines, foldHead(lines, L)) + 1, L]) if (lines[k] != null && isFoldTok(lines[k])) return unfoldAt(lineStart(v, k), caretIn);
  return false;
}
function toggleFoldAt(L) { if (!unfoldLine(L)) { const lines = srcLines(editor.value), t = foldTarget(lines, L); if (t >= 0) foldAt(t); } }
// Unfold everything in one edit (one undo step), keeping the caret on the same text.
function unfoldAll() {
  const v = editor.value;
  if (!hasFolds(v)) return false;
  let a = -1, b = -1;
  for (let i = 0; i < v.length; i++) if (foldTexts.has(v[i])) { if (a < 0) a = i; b = i; }
  if (a < 0) return false;
  const mid = unfoldText(v.slice(a, b + 1)), d = mid.length - (b + 1 - a);
  const map = x => (x <= a ? x : x > b ? x + d : a + unfoldText(v.slice(a, x)).length);
  const s = map(editor.selectionStart), e = map(editor.selectionEnd), top = edScroll.scrollTop;
  edit(a, b + 1, mid, s, e);
  edScroll.scrollTop = top;
  return true;
}
// Fold every heading's section, innermost first, so the outline is all that shows (a lone top-level
// title heading stays open). One undo step.
function foldAll() {
  if (!active) return;
  const v = unfoldText(editor.value), lines = v.split('\n'), hs = lines.map((_, k) => ({ k, lvl: foldLevel(lines, k) })).filter(h => h.lvl);
  if (!hs.length) { toast('No headings to fold.'); return; }
  const min = Math.min(...hs.map(h => h.lvl)), skip = hs.filter(h => h.lvl === min).length === 1 ? min : 0;
  foldAllApply(foldedText(lines, hs.filter(h => h.lvl !== skip).map(h => h.k)), editor.value);
}
// The text with what these of its lines can fold folded.
function foldedText(lines, which) {
  // They nest, so folding from the last up puts inner folds' tokens inside outer ones.
  // `cur` keeps one slot per full line: a fold's first line becomes its token, the rest null.
  const cur = lines.slice(), used = new Set(lines.join('\n').match(RE_FOLD_TOKS) || []), done = [];
  for (const L of [...which].sort((a, b) => b - a)) {
    const r = foldRangeAt(lines, L);
    if (!r || done.some(x => x.a <= r.b && x.b > r.b)) continue;
    let c = null;
    for (let n = 0; n < 6400 && !c; n++) { const t = String.fromCharCode(foldNext); foldNext = foldNext >= 0xF8FF ? 0xE000 : foldNext + 1; if (!foldTexts.has(t) && !used.has(t)) c = t; }
    if (!c) break;
    foldTexts.set(c, cur.slice(r.a, r.b + 1).filter(x => x !== null).join('\n'));
    cur[r.a] = c; cur.fill(null, r.a + 1, r.b + 1);
    while (done.length && done[done.length - 1].b <= r.b) done.pop();
    done.push(r);
  }
  return cur.filter(x => x !== null).join('\n');
}
/* What is folded stays so from view to view, and when a document is opened again: the Visual view tells which headings'
   sections it has folded, as lines of the whole text, and here is where the textarea says and takes the same. Lists and
   code can only be folded here: the Visual view leaves them open, and they are folded again after it. */
let foldsDue = null;                             // {id, text, lines}: folded in the Visual view, not yet here
let foldsElse = null;                            // {id, text, lines}: what was folded here that the Visual view doesn't
function edFoldLines() {
  const v = editor.value, out = [];
  if (!hasFolds(v)) return out;
  const lines = unfoldText(v).split('\n');
  let n = 0;
  (function walk(t) {
    for (const l of t.split('\n')) if (isFoldTok(l)) { if (n) out.push(foldHead(lines, n - 1)); walk(foldTexts.get(l)); } else n++;
  })(v);
  return out.sort((a, b) => a - b);
}
// … the text with exactly those folded, or null if it is that way.
function edFolded(want) {
  const lines = unfoldText(editor.value).split('\n'), now = [...new Set(want)].filter(L => foldRangeAt(lines, L)).sort((a, b) => a - b);
  return now.join() === edFoldLines().join() ? null : foldedText(lines, now);
}
// Lines of one text in another that it became. Those that are gone are left out.
function followLines(lines, was, now) {
  if (was === now || !lines.length) return lines;
  const at = new Map(), want = new Set(lines), parts = diffLines(was.split('\n'), now.split('\n'));
  let a = 0, b = 0;
  for (let k = 0; k < parts.length;) {
    if (parts[k][0] === '=') { at.set(a++, b++); k++; continue; }
    let gone = 0, came = 0;
    for (; k < parts.length && parts[k][0] !== '='; k++) if (parts[k][0] === '-') gone++; else came++;
    if (gone === came) for (let n = 0; n < gone; n++) at.set(a + n, b + n);               // (changed where they stand)
    a += gone; b += came;
  }
  return [...want].filter(L => at.has(L)).map(L => at.get(L));
}
// All that is folded while the Visual view is on.
function visFoldLines() {
  const own = vis.foldLines();
  if (!foldsElse || foldsElse.id !== visDoc) return own;
  const now = vis.text(), lines = now.split('\n'), here = now === foldsElse.text ? -1 : vis.line();     // (not over what was just written)
  return [...own, ...followLines(foldsElse.lines, foldsElse.text, now).filter(L => { const r = foldRangeAt(lines, L); return r && !(here >= r.a && here <= r.b); })];
}
const foldsOf = d => (d && active && d.id === active.id && d.text === active.content ? d.lines : null);
// A place in the whole text, in the text as it is shown here; in a folded section, the end of its heading.
function edPos(pos) {
  const v = editor.value;
  if (!hasFolds(v)) return pos;
  let i = 0, f = 0;
  for (const m of v.matchAll(RE_FOLD_TOKS)) {
    if (!foldTexts.has(m[0])) continue;
    if (f + m.index - i >= pos) break;
    f += m.index - i; i = m.index;
    const n = unfoldText(m[0]).length;
    if (f + n > pos) return Math.max(0, i - 1);
    f += n; i++;
  }
  return Math.min(v.length, i + pos - f);
}
function foldAllApply(nv, cur) {
  if (nv === cur) return;
  let a = 0; while (a < cur.length && a < nv.length && cur[a] === nv[a]) a++;
  let b = 0; while (b < cur.length - a && b < nv.length - a && cur[cur.length - 1 - b] === nv[nv.length - 1 - b]) b++;
  edit(a, cur.length - b, nv.slice(a, nv.length - b), Math.min(editor.selectionStart, a), Math.min(editor.selectionStart, a));
}
// Per view line, the full-text line it starts on (cached per editor text).
let foldStarts = null;
function viewStarts() {
  const v = editor.value;
  if (foldStarts && foldStarts.v === v) return foldStarts;
  const lines = srcLines(v), starts = new Array(lines.length);
  let f = 0;
  for (let k = 0; k < lines.length; k++) { starts[k] = f; f += RE_FOLD_TOK.test(lines[k]) ? unfoldText(lines[k]).split('\n').length : 1; }
  return (foldStarts = { v, starts, total: f });
}
// Full-text line -> view line; with reveal, folds holding that line are opened first.
function toView(fullLine, reveal) {
  for (let guard = 0; guard < 64; guard++) {
    if (!hasFolds(editor.value)) return fullLine;
    const { starts } = viewStarts();
    let lo = 0, hi = starts.length - 1;
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (starts[mid] <= fullLine) lo = mid; else hi = mid - 1; }
    const k = lo, span = (k + 1 < starts.length ? starts[k + 1] : viewStarts().total) - starts[k];
    if (span <= 1 || !reveal) return k;
    const v = editor.value, line = srcLines(v)[k], off = [...line].findIndex(ch => foldTexts.has(ch));
    if (off < 0 || !unfoldAt(lineStart(v, k) + off)) return k;
  }
  return fullLine;
}
// The line under a pointer position, from the overlay's line divs.
function lineAtY(clientY) {
  if (!hlEls.length) return -1;
  const y = clientY - hl.getBoundingClientRect().top;
  let lo = 0, hi = hlEls.length - 1;
  while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (hlEls[mid].offsetTop <= y) lo = mid; else hi = mid - 1; }
  return lo;
}
// The fold button: shown in the left margin beside the foldable (or folded) line under the pointer.
// ⌘⇧[ / ⌘⇧] switch tabs in macOS browsers, so the Mac shortcut uses ⌥ (both work everywhere).
const FOLD_KEYS = isMac ? [combo('mod', 'alt', '['), combo('mod', 'alt', ']')] : [combo('mod', 'shift', '['), combo('mod', 'shift', ']')];
const foldBtn = document.createElement('button');
foldBtn.type = 'button'; foldBtn.className = 'fold-btn'; foldBtn.hidden = true; foldBtn.tabIndex = -1;
editorPane.append(foldBtn);
let foldHover = -1, foldRaf = 0;
function foldBtnAt(clientY) {
  const lines = srcLines(editor.value), L = foldHead(lines, lineAtY(clientY)), z = foldHeadEnd(lines, L);
  if (L < 0 || !hlEls[L]) { foldBtn.hidden = true; foldHover = -1; return; }
  const folded = lines[z + 1] != null && isFoldTok(lines[z + 1]);
  if (!folded && !foldRangeAt(lines, L)) { foldBtn.hidden = true; foldHover = -1; return; }
  foldHover = L;
  const pr = editorPane.getBoundingClientRect(), r = hlEls[L].getBoundingClientRect();
  const lh = parseFloat(getComputedStyle(editor).lineHeight) || 25;
  foldBtn.innerHTML = svgIc('chev', 'ic');
  foldBtn.classList.toggle('folded', folded);
  foldBtn.setAttribute('aria-label', folded ? 'Unfold' : 'Fold');
  foldBtn.title = folded ? `Unfold (${FOLD_KEYS[1]})` : `Fold (${FOLD_KEYS[0]})`;
  foldBtn.style.top = Math.round(r.top - pr.top + (lh - 20) / 2) + 'px';
  foldBtn.style.left = Math.max(2, Math.round(r.left - pr.left - 24)) + 'px';
  foldBtn.hidden = false;
}
editor.addEventListener('mousemove', e => { cancelAnimationFrame(foldRaf); const y = e.clientY; foldRaf = requestAnimationFrame(() => foldBtnAt(y)); });
editorPane.addEventListener('mouseleave', () => { foldBtn.hidden = true; foldHover = -1; });
edScroll.addEventListener('scroll', () => { foldBtn.hidden = true; }, { passive: true });
foldBtn.addEventListener('mousedown', e => e.preventDefault());
foldBtn.addEventListener('click', () => { if (foldHover >= 0) { toggleFoldAt(foldHover); foldBtn.hidden = true; } });
// A click on a placeholder unfolds it; typing on one unfolds it instead of typing beside the token.
// Checked a moment after the click: a click inside a selection collapses it only after the click event.
editor.addEventListener('click', () => setTimeout(() => {
  if (editor.selectionStart !== editor.selectionEnd || !hasFolds(editor.value)) return;
  const v = editor.value, p = editor.selectionStart, ls = v.lastIndexOf('\n', p - 1) + 1;
  if (isFoldTok(v.slice(ls, ls + 1)) && (v[ls + 1] === '\n' || ls + 1 === v.length)) unfoldAt(ls, true);
}));
function foldKey(e) {
  const mod = (e.ctrlKey || e.metaKey) && !altGr(e, isMac);
  if (mod && (e.shiftKey || e.altKey) && (e.code === 'BracketLeft' || e.code === 'BracketRight')) {
    const L = lineOf(editor.value, editor.selectionStart);
    if (e.code === 'BracketRight') { if (!unfoldLine(L)) { const lines = srcLines(editor.value), t = foldTarget(lines, L); if (t >= 0) unfoldLine(t); } }
    else { const lines = srcLines(editor.value), t = foldTarget(lines, L); if (t >= 0 && !foldAt(t)) unfoldLine(t); }
    return true;
  }
  if (!mod && !e.altKey && (e.key.length === 1 || e.key === 'Enter') && editor.selectionStart === editor.selectionEnd && hasFolds(editor.value)) {
    const v = editor.value, p = editor.selectionStart, ls = v.lastIndexOf('\n', p - 1) + 1;
    if (isFoldTok(v.slice(ls, ls + 1)) && (v[ls + 1] === '\n' || ls + 1 === v.length) && p > ls) return unfoldAt(ls, true);
  }
  return false;
}
// Copying or cutting across a fold copies the text it stands for.
for (const type of ['copy', 'cut']) editor.addEventListener(type, e => {
  const s = editor.selectionStart, en = editor.selectionEnd, sel = editor.value.slice(s, en);
  if (!hasFolds(sel) || !e.clipboardData) return;
  e.preventDefault();
  e.clipboardData.setData('text/plain', unfoldText(sel));
  if (type === 'cut') edit(s, en, '');
});

/* =====================================================================
   Opening / creating / deleting documents
   ===================================================================== */
function rememberView() {
  if (effView() === 'visual') { visPart.close(); vis.flush(); }
  const vf = effView() === 'visual' ? visFoldLines() : foldsOf(foldsDue);
  if (active) viewState.set(active.id, { vf, t: active.content, s: editor.selectionStart, e: editor.selectionEnd, ed: edScroll.scrollTop, pv: previewPane.scrollTop, vi: visualPane.scrollTop, v: hasFolds(editor.value) ? editor.value : null });
}
function showEmpty(on) {
  app.classList.toggle('no-doc', on);
  $('#empty').hidden = !on;
  if (!on) return;
  if (liveDocs().length) {           // documents exist, but every tab is closed
    $('#emptyTitle').textContent = 'No document open';
    $('#emptyText').textContent = `Pick one in the sidebar, press ${combo('mod', 'P')} to find one, or create a new document.` + (tabClosed.length ? ` ${isMac ? combo('ctrl', 'shift', 'T') : combo('alt', 'shift', 'T')} reopens the last closed tab.` : '');
    $('#emptyNew').hidden = false; $('#emptyImport').hidden = true;
    $('#emptyAllow').hidden = $('#emptyLocal').hidden = true;
    return;
  }
  $('#emptyTitle').textContent = 'No documents';
  $('#emptyText').textContent = FS ? `The folder “${FS.name}” has no Markdown files yet. Create a new document, or import files.` : 'Create a new document, or import a JSON backup or Markdown files.';
  $('#emptyNew').hidden = $('#emptyImport').hidden = false;
  $('#emptyAllow').hidden = $('#emptyLocal').hidden = true;
}
function openDoc(id, { focus = false, tab = 'open' } = {}) {
  if (id && tab !== 'keep' && tabDoc(id)) {
    if (tab === 'bg' && active) {         // a tab in the background: nothing else changes
      if (active.id !== id) tabFile(id, 'bg');
      renderList();
      return;
    }
    tabFile(id, tab === 'bg' ? 'open' : tab);
  }
  mainField.pairs = [];
  flushSave(); comments.keep();
  rememberView();
  flushSave();
  histFlush();
  checkRename(); wlClose();
  const doc = docs.find(d => d.id === id && !d.deleted);
  if (!doc) { active = null; settings.activeId = null; saveSettings(); showEmpty(true); renderHeader(); renderList(); renderOutline(); return; }
  active = doc;
  if (!tabs.includes(doc.id)) tabFile(doc.id, 'keep');
  noteRecent(doc.id);
  titleBase = titleFull(doc);
  settings.activeId = doc.id;
  for (const f of folderChain(doc.folder)) collapsed.delete(f);   // reveal it in the tree
  settings.collapsed = [...collapsed]; saveSettings();
  snapshot(doc.id, doc.content, 'open');
  showEmpty(false);
  // Folds of this session come back while the text is unchanged since.
  const vs0 = viewState.get(doc.id);
  editor.value = vs0 && vs0.v && unfoldText(vs0.v) === doc.content ? vs0.v : doc.content;
  foldsDue = vs0 && vs0.vf && vs0.t === doc.content ? { id: doc.id, text: doc.content, lines: vs0.vf } : null;
  if (foldsDue && !/^(?:visual|preview)$/.test(effView())) { editor.value = edFolded(foldsDue.lines) ?? editor.value; foldsDue = null; }
  find.pos = vs0?.s ?? 0;
  visBase = null;
  renderEditorHL();
  renderPreview();
  renderHeader();
  renderList();
  const vs = viewState.get(doc.id), held = document.activeElement;
  requestAnimationFrame(() => {
    expectEd = vs ? vs.ed : 0; edScroll.scrollTop = expectEd;
    expectPv = vs ? vs.pv : 0; previewPane.scrollTop = expectPv;
    visualPane.scrollTop = vs && vs.vi || 0;
    if (vs) editor.setSelectionRange(vs.s, vs.e); else editor.setSelectionRange(0, 0);
    const now = document.activeElement;            // (not away from somebody who went on to write a comment or to search)
    if (focus && (now === held || !now || !now.closest('#commentsPane, #find'))) focusDoc();
  });
  if (narrowMQ.matches) closeDrawer();
}
function newDoc(content = '', folder = active ? folderOf(active) : null, caret = content.length) {
  const d = makeDoc(content, folder);
  if (content) viewState.set(d.id, { s: caret, e: caret, ed: 0, pv: 0 });
  docs.push(d);
  saveDocsNow();
  if (search.value) { search.value = ''; setHlTerms(); }
  tagFilter = null; trashView = false;
  if (effView() === 'preview') setView(narrowMQ.matches ? 'edit' : 'split');
  openDoc(d.id, { focus: true });
  return d;
}
// Deleting moves a document to the trash; it is purged after TRASH_DAYS days.
function deleteDoc(id) {
  const d = docs.find(x => x.id === id && !x.deleted);
  if (!d) return;
  if (active && active.id === id) flushSave();
  d.deleted = true; d.deletedAt = Date.now();
  saveDocsNow();
  if (active && active.id === id) tabGone(); else renderList();
  toast(`Moved “${titleOf(d)}” to the trash`, { label: 'Undo', fn: () => restoreDoc(id, true) });
}
function restoreDoc(id, open) {
  const d = docs.find(x => x.id === id && x.deleted);
  if (!d) return;
  d.deleted = false; d.deletedAt = Date.now(); d.trashedWith = null;
  if (d.folder && !liveFolderId(d.folder)) { d.folder = null; d.movedAt = d.deletedAt; }   // its folder is gone: back to the root
  saveDocsNow();
  if (open) openDoc(id); else renderList();
  if (!open) toast(`Restored “${titleOf(d)}”`);
}
function purgeDocs(ids) {
  const set = new Set(ids);
  docs = docs.filter(d => !set.has(d.id));
  for (const id of ids) { viewState.delete(id); plainCache.delete(id); tagCache.delete(id); linkCache.delete(id); }
  if (ids.some(id => imgFolds[id])) { for (const id of ids) delete imgFolds[id]; imgcSave(); }
  if (ids.some(id => remoteDocs.has(id))) { for (const id of ids) remoteDocs.delete(id); remoteSave(); }
  histRemove(ids);
  saveDocsNow();
  renderList();
}
async function deleteForever(id) {
  const d = docs.find(x => x.id === id && x.deleted);
  if (!d) return;
  if (await confirmDialog('Delete permanently?', `“${titleOf(d)}” will be deleted permanently. This cannot be undone.`, 'Delete')) purgeDocs([id]);
}
async function emptyTrash() {
  const ids = trashDocs().map(d => d.id), fids = folders.filter(f => f.deleted).map(f => f.id);
  if (!ids.length && !fids.length) return;
  const n = trashTop().length;
  if (await confirmDialog('Empty the trash?', `${n} ${n === 1 ? 'item' : 'items'} will be deleted permanently. This cannot be undone.`, 'Empty trash')) {
    purgeFolderIds(fids); purgeDocs(ids); toast('Trash emptied');
  }
}
function purgeFolderIds(fids) {
  if (!fids.length) return;
  const set = new Set(fids);
  folders = folders.filter(f => !set.has(f.id));
  fids.forEach(id => collapsed.delete(id));
  saveFolders();
}
// A trashed folder goes together with the folders and documents trashed along with it.
function purgeFolder(fid) {
  purgeFolderIds(folders.filter(f => f.id === fid || f.trashedWith === fid).map(f => f.id));
  purgeDocs(docs.filter(d => d.deleted && d.trashedWith === fid).map(d => d.id));
}
async function deleteFolderForever(fid) {
  const f = folderById(fid);
  if (!f || !f.deleted) return;
  const n = docs.filter(d => d.deleted && d.trashedWith === fid).length;
  if (await confirmDialog('Delete permanently?', `The folder “${f.name}”${n ? ` and its ${n} ${n === 1 ? 'document' : 'documents'}` : ''} will be deleted permanently. This cannot be undone.`, 'Delete')) purgeFolder(fid);
}
function purgeExpired() {
  const cutoff = Date.now() - TRASH_DAYS * 864e5;
  for (const f of folders.filter(x => x.deleted && !x.trashedWith && x.deletedAt < cutoff)) purgeFolder(f.id);
  const old = docs.filter(d => d.deleted && !d.trashedWith && d.deletedAt < cutoff).map(d => d.id);
  if (old.length) purgeDocs(old);
}

/* ---------- Folder actions ---------- */
function newFolder(parent = null) {
  const f = makeFolder('New folder', parent);
  folders.push(f); saveFolders();
  if (parent) { collapsed.delete(parent); saveCollapsed(); }
  if (search.value) { search.value = ''; setHlTerms(); }
  tagFilter = null; trashView = false;
  if (settings.sideTab !== 'docs') setSideTab('docs');
  renderList();
  renameFolder(f.id);
}
function renameFolder(fid) {
  const li = folderLi(fid), f = folderById(fid);
  if (!li || !f) return;
  listRows = null;
  li.draggable = false;
  const row = document.createElement('div');
  row.className = 'folder-main renaming';
  row.style.paddingRight = '8px';
  row.innerHTML = svgIc('folder', 'fic');
  const inp = document.createElement('input');
  inp.className = 'folder-rename'; inp.value = f.name; inp.setAttribute('aria-label', 'Folder name'); inp.maxLength = 80;
  row.append(inp);
  li.replaceChildren(row);
  inp.focus(); inp.select();
  let done = false;
  const finish = ok => {
    if (done) return; done = true;
    const v = inp.value.trim();
    if (ok && v && v !== f.name) { f.name = v; f.updated = Date.now(); saveFolders(); }
    row.remove();
    renderList(); renderHeader();
  };
  inp.addEventListener('keydown', e => {
    e.stopPropagation();
    if (e.key === 'Enter') { e.preventDefault(); finish(true); }
    else if (e.key === 'Escape') { e.preventDefault(); finish(false); }
  });
  inp.addEventListener('blur', () => finish(true));
}
function trashFolder(fid) {
  const f = folderById(fid);
  if (!f || f.deleted) return;
  const ids = subtreeFolders(fid), set = new Set(ids), now = Date.now();
  const inside = liveDocs().filter(d => set.has(folderOf(d)));        // before the folders change state
  const wasActive = active && inside.some(d => d.id === active.id);
  if (wasActive) flushSave();
  for (const id of ids) { const x = folderById(id); x.deleted = true; x.deletedAt = now; x.trashedWith = id === fid ? null : fid; }
  for (const d of inside) { d.deleted = true; d.deletedAt = now; d.trashedWith = fid; }
  saveFolders(); saveDocsNow();
  if (wasActive) tabGone();
  else { renderList(); renderHeader(); }
  toast(`Moved “${f.name}” to the trash` + (inside.length ? ` with ${inside.length} ${inside.length === 1 ? 'document' : 'documents'}` : ''), { label: 'Undo', fn: () => restoreFolder(fid, true) });
}
function restoreFolder(fid, quiet) {
  const f = folderById(fid);
  if (!f || !f.deleted) return;
  const now = Date.now();
  for (const x of folders) if (x.id === fid || (x.deleted && x.trashedWith === fid)) { x.deleted = false; x.deletedAt = now; x.trashedWith = null; }
  if (f.parent && !liveFolderId(f.parent)) { f.parent = null; f.updated = now; }
  let n = 0;
  for (const d of docs) if (d.deleted && d.trashedWith === fid) { d.deleted = false; d.deletedAt = now; d.trashedWith = null; n++; }
  saveFolders(); saveDocsNow();
  renderList(); renderHeader();
  if (!quiet) toast(`Restored “${f.name}”` + (n ? ` with ${n} ${n === 1 ? 'document' : 'documents'}` : ''));
}
// "Move to…": a folder picker for documents and folders (drag and drop does not work with touch).
let moveSubject = null;
function openMoveDialog(item) {
  if (item.type === 'docs') {
    const list = item.ids.map(id => docs.find(x => x.id === id && !x.deleted)).filter(Boolean);
    if (!list.length) return;
    item = list.length === 1 ? { type: 'doc', id: list[0].id } : { type: 'docs', ids: list.map(x => x.id), folders: new Set(list.map(folderOf)) };
  }
  const many = item.type === 'docs', isDoc = item.type === 'doc', d = isDoc && docs.find(x => x.id === item.id), f = item.type === 'folder' && folderById(item.id);
  if (!d && !f && !many) return;
  moveSubject = item;
  const current = many ? (item.folders.size === 1 ? [...item.folders][0] : undefined) : isDoc ? folderOf(d) : parentOf(f);
  const blocked = new Set(f ? subtreeFolders(f.id) : []);
  const opt = (id, name, depth, iconName) => {
    const here = id === current, no = blocked.has(id);
    return `<li><button type="button" class="move-opt" data-target="${id ? esc(id) : ''}" style="--depth:${depth}"${here || no ? ' disabled' : ''}>` +
      `${icon(iconName)}<span>${esc(name)}</span>${here ? '<small>Current</small>' : ''}</button></li>`;
  };
  const tree = (parent, depth) => liveFolders().filter(x => parentOf(x) === parent).sort(byName)
    .map(x => opt(x.id, x.name, depth, 'folder') + (blocked.has(x.id) ? '' : tree(x.id, depth + 1))).join('');
  $('#moveTitle').textContent = many ? `Move ${item.ids.length} documents to` : `Move “${isDoc ? titleOf(d) : f.name}” to`;
  $('#moveList').innerHTML = opt(null, 'Documents (top level)', 0, 'file') + tree(null, 1);
  closeMenu();
  $('#moveDialog').showModal();
  ($('#moveList .move-opt:not(:disabled)') || $('#moveClose')).focus();
}
$('#moveList').addEventListener('click', e => {
  const b = e.target.closest('.move-opt');
  if (!b || b.disabled || !moveSubject) return;
  const item = moveSubject;
  $('#moveDialog').close();
  moveItem(item, b.dataset.target || null);
});
$('#moveList').addEventListener('keydown', e => {
  if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
  e.preventDefault();
  const its = $$('#moveList .move-opt:not(:disabled)'), i = its.indexOf(document.activeElement);
  const n = its[(i + (e.key === 'ArrowDown' ? 1 : -1) + its.length) % its.length];
  if (n) n.focus();
});
$('#moveClose').addEventListener('click', () => $('#moveDialog').close());
$('#moveDialog').addEventListener('click', e => { if (e.target === e.currentTarget) e.currentTarget.close(); });
$('#moveDialog').addEventListener('close', () => { moveSubject = null; });
function moveItem(item, target) {
  const now = Date.now(), name = target ? folderById(target).name : 'Documents';
  if (item.type === 'docs') {
    let n = 0;
    for (const id of item.ids) { const d = docs.find(x => x.id === id && !x.deleted); if (d && folderOf(d) !== target) { d.folder = target; d.movedAt = now; n++; } }
    saveDocsNow();
    if (target && collapsed.has(target)) { collapsed.delete(target); saveCollapsed(); }
    setSelecting(false); renderHeader();
    toast(n ? `Moved ${n} ${n === 1 ? 'document' : 'documents'} to “${name}”` : `Already in “${name}”`);
    return;
  }
  if (item.type === 'doc') {
    const d = docs.find(x => x.id === item.id);
    if (!d) return;
    d.folder = target; d.movedAt = now; saveDocsNow();
  } else {
    const f = folderById(item.id);
    if (!f) return;
    f.parent = target; f.updated = now; saveFolders();
  }
  if (target && collapsed.has(target)) { collapsed.delete(target); saveCollapsed(); }
  renderList(); renderHeader();
  toast(`Moved to “${name}”`);
}
// Promise-based confirmation using the native <dialog>.
function confirmDialog(title, msg, okLabel, danger = true) {
  const dlg = $('#confirmDialog');
  $('#confirmTitle').textContent = title; $('#confirmMsg').textContent = msg; $('#confirmOk').textContent = okLabel;
  $('#confirmOk').className = 'btn ' + (danger ? 'danger' : 'primary');
  dlg.returnValue = '';
  dlg.showModal();
  $('#confirmOk').focus();
  return new Promise(res => dlg.addEventListener('close', () => res(dlg.returnValue === 'ok'), { once: true }));
}
$('#confirmDialog').addEventListener('click', e => { if (e.target === e.currentTarget) e.currentTarget.close('cancel'); });
function duplicateDoc(id) {
  const src = docs.find(d => d.id === id);
  if (!src) return;
  const lines = withoutComments(src.content).split('\n');    // (they are about the other page)
  const k = lines.findIndex(l => l.trim());
  if (k >= 0 && /^\s*#{1,6}\s+\S/.test(lines[k])) lines[k] = lines[k].replace(/\s*#*\s*$/, '') + ' (copy)';
  const d = makeDoc(lines.join('\n'), folderOf(src));
  docs.push(d); saveDocsNow(); openDoc(d.id);
  toast('Document duplicated');
}
function togglePin(id) {
  const d = docs.find(x => x.id === id);
  if (!d) return;
  setPinned(d, !d.pinned);
  saveDocsNow(); renderList();
}
function toggleFolderPin(fid) {
  const f = folderById(fid);
  if (!f) return;
  setPinned(f, !f.pinned);
  saveFolders(); renderList();
}
function onContentChanged(e) {
  if (!active || visReplay) return;
  if (tabPreview === active.id) tabKeep(active.id);        // an edited preview tab stays open
  const before = active.content;
  active.content = unfoldText(editor.value);
  histOnChange(active, before);
  comments.typed();
  if (edOwn !== null) edOwn = edOwn === before ? active.content : null;
  active.updated = Date.now();
  if (effView() === 'visual') { if (e) { visBase ??= before; visPart.close(); vis.update(active.content, true); } }   // (a command changed it, or, without e, visual.js did)
  else renderEditorHL();
  scheduleSave();
  scheduleRender();
  scheduleListRender();
  if (e && effView() !== 'visual') { wlUpdate(); mcUse(mainField); mcOnInput(e); }
  clearTimeout(titleTimer); titleTimer = setTimeout(checkRename, 1200);
}
let listTimer = 0;
function scheduleListRender() {
  clearTimeout(listTimer);
  listTimer = setTimeout(() => { renderList(); renderHeader(); }, 300);
}

/* =====================================================================
   Import / export
   ===================================================================== */
// Every file the app saves goes through saveBlob(). In the Android app (android/: a WebView, where a
// download link to a blob: URL does nothing) the bytes go to the native side (window.MDAndroid),
// which asks where to save them.
function saveBlob(blob, name) {
  if (window.MDAndroid) {
    blobToB64(blob).then(b64 => MDAndroid.saveFile(name, blob.type || 'application/octet-stream', b64), () => toast('Could not save the file.'));
    return;
  }
  const url = URL.createObjectURL(blob), a = document.createElement('a');
  a.href = url; a.download = name;
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}
const download = (name, text, type) => saveBlob(new Blob([text], { type }), name);
async function exportBackup() {
  flushSave();
  if (!docs.length) { toast('There are no documents to export.'); return; }
  const live = liveDocs().length, trashed = docs.length - live;
  const data = {
    app: 'md-editor', version: 2, exportedAt: new Date().toISOString(),
    folders: folders.map(f => ({ ...f })),
    documents: [...sortedDocs(), ...trashDocs()].map(d => ({ id: d.id, title: titleOf(d), content: d.content, created: d.created, updated: d.updated,
      pinned: d.pinned, pinnedAt: d.pinnedAt, ...(d.pinRank ? { pinRank: d.pinRank } : {}), ...(d.deleted || d.deletedAt ? { deleted: d.deleted, deletedAt: d.deletedAt } : {}),
      ...(d.folder || d.movedAt ? { folder: d.folder, movedAt: d.movedAt } : {}), ...(d.trashedWith ? { trashedWith: d.trashedWith } : {}),
      ...(d.goal || d.goalAt ? { goal: d.goal, goalAt: d.goalAt } : {}) })),
  };
  const images = await exportImages(docs.map(d => d.content));
  if (images.length) data.images = images;
  const day = new Date().toISOString().slice(0, 10);
  download(`md-editor-backup-${day}.json`, JSON.stringify(data, null, 2), 'application/json');
  toast(`Exported ${live} ${live === 1 ? 'document' : 'documents'}` + (trashed ? ` and ${trashed} in the trash` : ''));
}
function mergeBackup(data) {
  const list = Array.isArray(data) ? data : data && (Array.isArray(data.documents) ? data.documents : Array.isArray(data.docs) ? data.docs : null);
  if (!list) throw new Error('No documents found in this file.');
  const r = { added: 0, updated: 0, same: 0, activeChanged: false };
  if (data && Array.isArray(data.folders)) {
    for (const raw of data.folders) {
      const f = normFolder(raw);
      if (!f) continue;
      const ex = folderById(f.id);
      if (!ex) { folders.push(f); continue; }
      if (f.updated > ex.updated) { ex.name = f.name; ex.parent = f.parent; ex.updated = f.updated; }
      if (f.deletedAt > (ex.deletedAt || 0) && f.deleted !== ex.deleted) { ex.deleted = f.deleted; ex.deletedAt = f.deletedAt; ex.trashedWith = f.trashedWith; }
      if (f.pinnedAt > (ex.pinnedAt || 0) && (f.pinned !== !!ex.pinned || f.pinRank !== (ex.pinRank || 0))) { ex.pinned = f.pinned; ex.pinnedAt = f.pinnedAt; ex.pinRank = f.pinRank; }
    }
    saveFolders();
  }
  for (const raw of list) {
    const d = normDoc(raw);
    if (!d) continue;
    const ex = docs.find(x => x.id === d.id);
    if (!ex) { docs.push(d); r.added++; }
    else {
      let changed = false;
      const newerPin = pinStamp(d) > pinStamp(ex) && (d.pinned !== ex.pinned || (d.pinned && d.pinRank !== (ex.pinRank || 0)));   // decide before ex.updated changes
      const newerDel = d.deletedAt > (ex.deletedAt || 0) && d.deleted !== ex.deleted;
      const newerMove = (d.movedAt || 0) > (ex.movedAt || 0) && d.folder !== ex.folder;
      const newerGoal = (d.goalAt || 0) > (ex.goalAt || 0) && d.goal !== ex.goal;
      if (d.updated > ex.updated && d.content !== ex.content) {
        ex.content = d.content; ex.updated = d.updated; changed = true;
        if (active && ex.id === active.id) r.activeChanged = true;
      }
      if (newerPin) { ex.pinned = d.pinned; ex.pinnedAt = d.pinnedAt || d.updated; ex.pinRank = d.pinRank; changed = true; }
      if (newerDel) { ex.deleted = d.deleted; ex.deletedAt = d.deletedAt; ex.trashedWith = d.trashedWith; changed = true; if (active && ex.id === active.id) r.activeChanged = true; }
      if (newerMove) { ex.folder = d.folder; ex.movedAt = d.movedAt; changed = true; }
      if (newerGoal) { ex.goal = d.goal; ex.goalAt = d.goalAt; changed = true; }
      if (changed) r.updated++; else r.same++;
    }
  }
  return r;
}
async function importFiles(files) {
  if (!files.length) return;
  flushSave();
  let imagesAdded = 0, added = 0, updated = 0, same = 0, mdAdded = 0, failed = 0, skipped = 0, lastNew = null, activeChanged = false;
  for (const f of files) {
    try {
      const isJson = /\.json$/i.test(f.name) || f.type === 'application/json';
      const isText = /\.(md|markdown|mdown|mkd|txt|text)$/i.test(f.name) || /^text\//.test(f.type);
      if (!isJson && !isText) { skipped++; continue; }
      const text = await f.text();
      if (isJson) {
        const data = JSON.parse(text);
        const r = mergeBackup(data);
        if (data && Array.isArray(data.images)) imagesAdded += await importImages(data.images);
        added += r.added; updated += r.updated; same += r.same; activeChanged = activeChanged || r.activeChanged;
      } else {
        const d = makeDoc(text.replace(/\r\n?/g, '\n'), active ? folderOf(active) : null);
        if (!d.content.trim()) d.content = `# ${f.name.replace(/\.[^.]+$/, '')}\n`;
        docs.push(d); lastNew = d; mdAdded++;
      }
    } catch { failed++; }
  }
  saveDocsNow();
  if (lastNew && files.length === 1) openDoc(lastNew.id);
  else if (activeChanged && active && active.deleted) tabGone();
  else if (!active) { renderList(); showEmpty(true); }
  else {
    if (activeChanged) { editor.value = active.content; titleBase = titleFull(active); renderEditorHL(); renderPreview(); }
    renderList(); renderHeader();
  }
  const parts = [];
  if (added) parts.push(`${added} added`);
  if (updated) parts.push(`${updated} updated`);
  if (same) parts.push(`${same} unchanged`);
  if (imagesAdded) { parts.push(`${imagesAdded} ${imagesAdded === 1 ? 'image' : 'images'} restored`); if (active) renderPreview(); }
  if (mdAdded) parts.push(`${mdAdded} Markdown ${mdAdded === 1 ? 'file' : 'files'} added`);
  if (failed) parts.push(`${failed} could not be read`);
  if (skipped) parts.push(`${skipped} skipped (not Markdown, text or JSON)`);
  toast(parts.length ? 'Import: ' + parts.join(', ') : 'Nothing to import.');
}

/* =====================================================================
   Editing helpers
   ===================================================================== */
// Replace a range while keeping the browser's native undo history when possible.
// Chrome's undoable insertText costs about (inserted lines × document lines): ~8 ms per inserted line
// in a 5,500-line document, in a bare textarea too. A change past this budget is made with
// setRangeText instead, which is instant but clears the textarea's undo history, so a toast offers
// Undo for it (and says Ctrl+Z will not).
const EDIT_BUDGET = 300000;
function edit(start, end, text, selStart, selEnd) {
  const nl = text.length > 200 ? (text.match(/\n/g) || []).length : 0;
  if (nl && nl * srcLines(editor.value).length > EDIT_BUDGET) { bigEdit(start, end, text, selStart, selEnd); return; }
  editIn(editor, start, end, text, selStart, selEnd);
}
function editIn(el, start, end, text, selStart, selEnd) {
  el.focus({ preventScroll: true });
  el.setSelectionRange(start, end);
  let ok = false;
  // execCommand acts on whatever has focus; only use it when that is really the field
  // (the editor cannot take focus while hidden in Preview mode).
  if (document.activeElement === el) {
    try { ok = text ? document.execCommand('insertText', false, text) : (start === end || document.execCommand('delete')); } catch { ok = false; }
  }
  if (!ok) {
    el.setRangeText(text, start, end, 'end');
    el.dispatchEvent(new Event('input', { bubbles: true }));
  }
  const a = selStart ?? start + text.length;
  el.setSelectionRange(a, selEnd ?? a);
}
function bigEdit(start, end, text, selStart, selEnd) {
  const before = editor.value, top = edScroll.scrollTop;
  editor.setRangeText(text, start, end, 'end');
  editor.dispatchEvent(new Event('input', { bubbles: true }));
  const a = selStart ?? start + text.length;
  editor.setSelectionRange(a, selEnd ?? a);
  edScroll.scrollTop = top;
  const after = editor.value, doc = active;
  // After the caller's own toast, which this one replaces.
  setTimeout(() => toast('Done. This change is too large for Ctrl+Z', { label: 'Undo', fn: () => {
    if (active !== doc || editor.value !== after) { toast('The text has changed since.'); return; }
    editor.setRangeText(before, 0, after.length, 'start');
    editor.dispatchEvent(new Event('input', { bubbles: true }));
    editor.setSelectionRange(Math.min(start, before.length), Math.min(start, before.length));
  } }), 0);
}
function wrapSel(before, after = before, placeholder = 'text') {
  const v = editor.value;
  let s = editor.selectionStart, e = editor.selectionEnd;
  while (s < e && /\s/.test(v[s])) s++;
  while (e > s && /\s/.test(v[e - 1])) e--;
  const sel = v.slice(s, e);
  if (before === '*' || before === '**') {
    let l = 0, r = 0;
    while (v[s - 1 - l] === '*') l++;
    while (v[e + r] === '*') r++;
    const wrapped = before === '*' ? (l % 2 === 1 && r % 2 === 1) : (l >= 2 && r >= 2);
    if (wrapped) { edit(s - before.length, e + after.length, sel, s - before.length, e - before.length); return; }
  } else if (v.slice(s - before.length, s) === before && v.slice(e, e + after.length) === after) {
    edit(s - before.length, e + after.length, sel, s - before.length, e - before.length); return;
  }
  if (sel.length > before.length + after.length && sel.startsWith(before) && sel.endsWith(after)) {
    const inner = sel.slice(before.length, sel.length - after.length);
    edit(s, e, inner, s, s + inner.length); return;
  }
  const inner = sel || placeholder;
  edit(s, e, before + inner + after, s + before.length, s + before.length + inner.length);
}
function transformLines(fn) {
  const v = editor.value, s = editor.selectionStart, e = editor.selectionEnd;
  const ls = v.lastIndexOf('\n', s - 1) + 1;
  const ee = e > s && v[e - 1] === '\n' ? e - 1 : e;
  let le = v.indexOf('\n', ee); if (le < 0) le = v.length;
  const old = v.slice(ls, le), lines = old.split('\n'), out = fn(lines).join('\n');
  if (out === old) { editor.focus(); return; }
  if (lines.length === 1 && s === e) {
    const pos = Math.max(ls, Math.min(ls + out.length, s + out.length - old.length));
    edit(ls, le, out, pos, pos);
  } else edit(ls, le, out, ls, ls + out.length);
}
const LIST_PREFIX = /^(\s*)(?:[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+)?/;
/* ---------- Indent / outdent whole lines (toolbar, Ctrl+] / Ctrl+[, Tab on list items) ----------
   A list item moves one list level: indenting puts it under the previous sibling's text (3 spaces
   under "1. ", 2 under "- "), outdenting back to its parent's indent. Other lines (and every line in
   fenced code) move 2 spaces. The item's nested lines move with it, every line by the same amount,
   and folded sections in the range are opened by the same edit. */
const LIST_ITEM = /^([ \t]*)([-*+]|\d{1,9}[.)])( +|\t|$)/;
const indentCols = ws => { let c = 0; for (const ch of ws) c = ch === '\t' ? c + 4 - (c % 4) : c + 1; return c; };
const leadOf = l => /^[ \t]*/.exec(l)[0];
function listItemAt(lines, code, k) {             // {ind, col}: indent and content column of a list item line, or null
  if (code[k]) return null;
  const m = LIST_ITEM.exec(lines[k]);
  if (!m) return null;
  const ind = indentCols(m[1]), gap = m[3] === '' ? 1 : m[3] === '\t' || m[3].length > 4 ? 1 : m[3].length;
  return { ind, col: ind + m[2].length + gap };
}
function indentLines(dir) {
  const v = editor.value, s = editor.selectionStart, e = editor.selectionEnd;
  const lines = srcLines(v), code = MD.codeLines(lines);
  const first = lineOf(v, s), ee = e > s && v[e - 1] === '\n' ? e - 1 : e;
  let last = lineOf(v, ee);
  const vis = k => (isFoldTok(lines[k]) ? unfoldText(lines[k]).split('\n')[0] : lines[k]);   // a folded line counts as its first line
  const blank = k => !vis(k).trim();
  let F = first;
  while (F < last && blank(F)) F++;
  const item = listItemAt(lines, code, F);
  let delta = dir * 2;
  if (item) {
    const i = item.ind;
    let target = -1;
    for (let k = F - 1, n = 0; k >= 0 && n < 400; k--, n++) {
      if (blank(k) || code[k]) continue;
      const it = listItemAt(lines, code, k), ind = indentCols(leadOf(vis(k)));
      if (it) {
        if (dir > 0 && it.ind === i) { target = it.col; break; }          // the previous sibling: go under its text
        if (it.ind < i) { if (dir < 0) target = it.ind; break; }          // the parent: outdent to its level
      } else if (ind === 0) break;                                           // a paragraph outside the list
    }
    if (target >= 0 && Math.sign(target - i) === dir) delta = target - i;
    // The item's nested lines go with it.
    let k = last + 1, keep = last;
    while (k < lines.length && (blank(k) || indentCols(leadOf(vis(k))) > i)) { if (!blank(k)) keep = k; k++; }
    last = keep;
  }
  const ls = lines.slice(0, first).reduce((a, l) => a + l.length + 1, 0);
  const old = lines.slice(first, last + 1).join('\n'), le = ls + old.length;
  const folded = hasFolds(old);
  const shift = l => {
    if (!l.trim()) return l;
    if (delta > 0) return ' '.repeat(delta) + l;
    if (l[0] === '\t') return l.slice(1);
    const sp = /^ */.exec(l)[0].length;
    return l.slice(Math.min(sp, -delta));
  };
  const src = folded ? unfoldText(old) : old, outLines = src.split('\n').map(shift), out = outLines.join('\n');
  if (out === src && !folded) { editor.focus(); return; }
  if (folded) { edit(ls, le, out, ls, ls + out.length); return; }
  // Keep the selection on the same text: each position moves with its line.
  const inLines = old.split('\n'), starts = [];
  let a = ls, b = ls;
  const map = p => {
    let k = 0, ia = ls, ib = ls;
    while (k < inLines.length - 1 && p > ia + inLines[k].length) { ia += inLines[k].length + 1; ib += outLines[k].length + 1; k++; }
    const d = outLines[k].length - inLines[k].length;
    return Math.max(ib, p + (ib - ia) + d);
  };
  edit(ls, le, out, map(Math.max(s, ls)), map(Math.min(e, le)));
}
const CMDS = {
  indent: () => indentLines(1),
  outdent: () => indentLines(-1),
  bold: () => wrapSel('**', '**', 'bold text'),
  highlight: () => wrapSel('==', '==', 'highlighted text'),
  italic: () => wrapSel('*', '*', 'italic text'),
  strike: () => wrapSel('~~', '~~', 'text'),
  code: () => wrapSel('`', '`', 'code'),
  h1: () => setHeading(1, true), h2: () => setHeading(2, true), h3: () => setHeading(3, true),
  quote: () => transformLines(lines => {
    const ne = lines.filter(l => l.trim());
    const all = ne.length && ne.every(l => /^\s*>/.test(l));
    return lines.map(l => all ? l.replace(/^(\s*)>\s?/, '$1') : (l.trim() ? '> ' + l : '>'));
  }),
  ul: () => transformLines(lines => {
    const ne = lines.filter(l => l.trim());
    const all = ne.length && ne.every(l => /^\s*[-*+]\s+(?!\[[ xX]\])/.test(l));
    return lines.map(l => !l.trim() ? l : all ? l.replace(/^(\s*)[-*+]\s+/, '$1') : l.replace(LIST_PREFIX, '$1- '));
  }),
  ol: () => transformLines(lines => {
    const ne = lines.filter(l => l.trim());
    const all = ne.length && ne.every(l => /^\s*\d+[.)]\s/.test(l));
    let n = 0;
    return lines.map(l => !l.trim() ? l : all ? l.replace(/^(\s*)\d+[.)]\s+/, '$1') : l.replace(LIST_PREFIX, `$1${++n}. `));
  }),
  task: () => transformLines(lines => {
    const ne = lines.filter(l => l.trim());
    const all = ne.length && ne.every(l => /^\s*[-*+]\s+\[[ xX]\]\s/.test(l));
    return lines.map(l => !l.trim() ? l : all ? l.replace(/^(\s*)[-*+]\s+\[[ xX]\]\s+/, '$1') : l.replace(LIST_PREFIX, '$1- [ ] '));
  }),
  link: () => {
    const v = editor.value, s = editor.selectionStart, e = editor.selectionEnd, sel = v.slice(s, e);
    if (/^(https?:\/\/|www\.)\S+$/.test(sel.trim())) { edit(s, e, `[](${sel.trim()})`, s + 1, s + 1); return; }
    const text = sel || 'link text';
    const at = s + text.length + 3;
    edit(s, e, `[${text}](https://)`, sel ? at : s + 1, sel ? at + 8 : s + 1 + text.length);
  },
  image: () => {
    const v = editor.value, s = editor.selectionStart, e = editor.selectionEnd, sel = v.slice(s, e);
    const alt = sel || 'description';
    const at = s + alt.length + 4;
    edit(s, e, `![${alt}](https://)`, sel ? at : s + 2, sel ? at + 8 : s + 2 + alt.length);
  },
  codeblock: () => {
    const v = editor.value, s = editor.selectionStart, e = editor.selectionEnd;
    const ls = v.lastIndexOf('\n', s - 1) + 1;
    let le = v.indexOf('\n', e > s && v[e - 1] === '\n' ? e - 1 : e); if (le < 0) le = v.length;
    const body = v.slice(ls, le);
    if (!body.trim()) { edit(ls, le, '```\n\n```', ls + 4, ls + 4); return; }
    edit(ls, le, '```\n' + body + '\n```', ls + 3, ls + 3);
  },
  table: () => {
    const v = editor.value, s = editor.selectionStart;
    const ls = v.lastIndexOf('\n', s - 1) + 1;
    let le = v.indexOf('\n', s); if (le < 0) le = v.length;
    const lineEmpty = !v.slice(ls, le).trim();
    const tpl = '| Column | Column |\n| ------ | ------ |\n|        |        |\n';
    if (lineEmpty) edit(ls, le, tpl.replace(/\n$/, ''), ls + 2, ls + 8);
    else { const ins = '\n\n' + tpl; edit(le, le, ins.replace(/\n$/, ''), le + 4, le + 10); }
  },
  formatTable: () => { if (!formatTable(0)) toast('Put the cursor in a table to format it.'); },
  formatDoc: () => formatDocument(),
  diagram: () => insertDiagram('flowchart'),
  hr: () => {
    const v = editor.value, s = editor.selectionStart;
    const ls = v.lastIndexOf('\n', s - 1) + 1;
    let le = v.indexOf('\n', s); if (le < 0) le = v.length;
    const prevBlank = ls === 0 || !v.slice(v.lastIndexOf('\n', ls - 2) + 1, ls - 1).trim();
    if (!v.slice(ls, le).trim()) { const t = (prevBlank ? '' : '\n') + '---\n'; edit(ls, le, t, ls + t.length, ls + t.length); }
    else edit(le, le, '\n\n---\n', le + 6, le + 6);
  },
};
function setHeading(level, toggle) {
  transformLines(lines => {
    const first = (lines.find(l => l.trim()) || '').match(/^\s{0,3}(#{1,6})\s/);
    const cur = first ? first[1].length : 0;
    const target = toggle && cur === level ? 0 : level;
    return lines.map(l => {
      if (!l.trim()) return target && lines.length === 1 ? '#'.repeat(target) + ' ' : l;      // (an empty line: one goes on to type it)
      const body = l.replace(/^\s{0,3}#{1,6}\s+/, '').replace(/^\s+/, '');
      return target ? '#'.repeat(target) + ' ' + body : body;
    });
  });
}
// The level of the heading at the caret, 0: none.
function headingLevel() {
  const v = editor.value, m = /^ {0,3}(#{1,6})[ \t]/.exec(v.slice(v.lastIndexOf('\n', editor.selectionStart - 1) + 1));
  return m ? m[1].length : 0;
}
// The toolbar's button: a list of the levels, for the lines that are selected.
function headingMenu(b) {
  const visual = app.dataset.view === 'visual';
  if (visual) visPart.close(true);
  const block = visual ? vis.state().block : '', now = !visual ? headingLevel() : block === 'p' ? 0 : +(/^h(\d)$/.exec(block) || [])[1];
  openMenu(b, [0, 1, 2, 3, 4, 5, 6].map(n => ({
    name: 'h' + n, label: n ? `Heading ${n}` : 'Text', checked: now === n, hint: n < 4 && (n || visual) ? combo('mod', 'alt', String(n)) : '',
    action: () => { if (visual) { vis.focus(); vis.cmd(n ? 'h' + n : 'p', { exact: true }); } else setHeading(n); },
  })));
}
/* ---------- Notes (callouts): the toolbar's button ---------- */
const calloutItems = (now, set) => [
  ...MD_CALLOUTS.map(c => { const t = c.toLowerCase(); return { name: t, label: callCase(c), svg: `<span class="callout-ic callout-${t}">${MD.calloutIcons[t]}</span>`, checked: t === now, action: () => set(t) }; }),
  ...(now ? ['-', { name: 'off', label: 'No note, only its text', action: () => set('off') }] : []),
];
function noteMenu(b) {
  const visual = app.dataset.view === 'visual';
  if (visual) visPart.close(true);
  const at = visual ? null : calloutHere();
  openMenu(b, calloutItems(visual ? vis.state().callout : at && at.type, t => { if (visual) { vis.focus(); vis.cmd('callout', t); } else setCalloutHere(t); }));
}
const QUOTED = /^([ \t]*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)*)((?:>[ \t]{0,4})*)/;
const quotesOf = l => QUOTED.exec(l)[2].split('>').length - 1;
// The callout the caret is in: {a, z: its lines, depth: how many quotes it is in, itself included, pre: what stands
// before [! on its first line, type, title, lines: all of the text}, or null.
function calloutHere() {
  const v = editor.value, lines = srcLines(v), line = lineOf(v, editor.selectionStart);
  if (MD.fences(lines).some(f => line >= f.a && line <= f.b)) return null;
  for (let a = line, most = quotesOf(lines[line]); a >= 0 && quotesOf(lines[a]); a--) {
    const depth = quotesOf(lines[a]), pre = QUOTED.exec(lines[a])[0], m = /^\[!(note|tip|important|warning|caution)\][-+]?[ \t]*(.*)$/i.exec(lines[a].slice(pre.length));
    if (m && depth <= most && (!a || quotesOf(lines[a - 1]) < depth)) {
      let z = a; while (z + 1 < lines.length && quotesOf(lines[z + 1]) >= depth) z++;
      return { a, z, depth, pre, type: m[1].toLowerCase(), title: m[2].trim(), lines };
    }
    most = Math.min(most, depth);
  }
  return null;
}
// Another type for the callout at the caret, or none ('off'); without one, the blocks the selection reaches become one.
function setCalloutHere(type) {
  const v = editor.value, s = editor.selectionStart, e = editor.selectionEnd, c = calloutHere(), lines = srcLines(v);
  const startOf = l => lines.slice(0, l).reduce((n, x) => n + x.length + 1, 0);
  // Lines a … z replaced. Line a + k is out[to(k)] then, with the caret as far from its end as it was.
  const put = (a, z, out, to) => {
    const at = startOf(a), place = p => {
      const l = Math.min(z, Math.max(a, lineOf(v, p))), j = Math.max(0, Math.min(out.length - 1, to(l - a))), back = Math.max(0, startOf(l) + lines[l].length - p);
      return at + out.slice(0, j).reduce((n, x) => n + x.length + 1, 0) + Math.max(0, out[j].length - back);
    };
    edit(at, startOf(z) + lines[z].length, out.join('\n'), place(s), place(e));
  };
  if (c && type === 'off') {
    const body = c.lines.slice(c.a + 1, c.z + 1).map(l => { let k = 0; return l.replace(/>[ \t]?/g, x => (++k === c.depth ? '' : x)); });
    const outer = c.pre.replace(/>[ \t]*$/, ''), head = c.title ? [outer + c.title, ...(body.length ? [outer.replace(/[-*+\d.)]/g, ' ').trimEnd()] : [])] : [];
    const out = [...head, ...body];
    put(c.a, c.z, out.length ? out : [''], k => (k ? k - 1 + head.length : 0));
    return;
  }
  if (c) {
    const at = startOf(c.a) + c.pre.length + 2, d = type.length - c.type.length, place = p => (p > at ? Math.max(at, p + d) : p);
    edit(at, at + c.type.length, type.toUpperCase(), place(s), place(e));
    return;
  }
  if (type === 'off') return;
  const mark = `> [!${type.toUpperCase()}]`, a0 = lineOf(v, s), z0 = lineOf(v, e > s && v[e - 1] === '\n' ? e - 1 : e);
  if (a0 <= MD.frontMatter(lines)) { editor.focus(); return; }
  const hit = MD.parse(v, { ...mdOpts(active), edit: true }).blocks.filter(b => b.a <= z0 && b.b > a0);
  let a = Math.min(a0, ...hit.map(b => b.a)), z = Math.max(z0, ...hit.map(b => b.b - 1));
  while (a < z && !lines[a].trim()) a++;
  while (z > a && !lines[z].trim()) z--;
  if (!lines[a].trim()) { insertBlock(mark + '\n> ', mark.length + 3); return; }
  const old = lines.slice(a, z + 1), quoted = old.every(l => /^ {0,3}>/.test(l));       // (a quote only gets the first line)
  const pre = [...(a && lines[a - 1].trim() ? [''] : []), mark];
  put(a, z, [...pre, ...old.map(l => (quoted ? l : l.trim() ? '> ' + l : '>')), ...(z + 1 < lines.length && lines[z + 1].trim() ? [''] : [])], k => pre.length + k);
}
function runCmd(name) { if (!active || app.dataset.view === 'preview') return; if (app.dataset.view === 'visual') { visPart.close(true); vis.cmd(name); return; } const f = CMDS[name]; if (f) f(); }

function handleEnter() {
  const v = editor.value, s = editor.selectionStart;
  if (s !== editor.selectionEnd) return false;
  const ls = v.lastIndexOf('\n', s - 1) + 1;
  let le = v.indexOf('\n', s); if (le < 0) le = v.length;
  const before = v.slice(ls, s), after = v.slice(s, le);
  if (inFence(v, ls)) {
    const ind = before.match(/^[ \t]*/)[0];
    if (!ind) return false;
    edit(s, s, '\n' + ind); return true;
  }
  let m = /^ {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,})$/.test(before) ? null : before.match(/^(\s*)([-*+]|(\d+)([.)]))(\s+)(\[[ xX]\]\s+)?(.*)$/);
  if (m) {
    const [, ind, mark, num, dl, sp, task, rest] = m;
    if (!rest.trim() && !after.trim()) { edit(ls, le, ind.length >= 2 ? ind.slice(2) + before.slice(ind.length) : '', null); if (ind.length < 2) editor.setSelectionRange(ls, ls); return true; }
    // Lazy numbering (the same number on every item) stays lazy.
    const nextLine = v.slice(le + 1, (v.indexOf('\n', le + 1) + 1 || v.length + 1) - 1);
    const prevLine = ls ? v.slice(v.lastIndexOf('\n', ls - 2) + 1, ls - 1) : '';
    const sameNum = num !== undefined && new RegExp('^' + ind + num + reEscape(dl) + '(?=[ \t]|$)');
    const lazy = !!sameNum && (sameNum.test(nextLine) || sameNum.test(prevLine));
    const next = num !== undefined ? (lazy ? num : parseInt(num, 10) + 1) + dl : mark;
    const ins = '\n' + ind + next + (sp.length > 4 ? ' ' : sp) + (task ? '[ ] ' : '');
    if (num !== undefined && !lazy) {
      // Shift the following siblings up by one so the list stays sequential (one undo step).
      const r = renumberAfter(v, le, ind, dl, parseInt(num, 10) + 2);
      if (r) { edit(s, r.end, ins + v.slice(s, le) + r.text, s + ins.length, s + ins.length); return true; }
    }
    edit(s, s, ins);
    return true;
  }
  m = before.match(/^(\s*(?:>\s?)+)(.*)$/);
  if (m) {
    if (!m[2].trim() && !after.trim()) { edit(ls, le, '', ls, ls); return true; }
    edit(s, s, '\n' + m[1]); return true;
  }
  const ind = before.match(/^[ \t]*/)[0];
  if (ind && before.trim()) { edit(s, s, '\n' + ind); return true; }
  return false;
}

// Following items of an ordered list at indent `ind` (from line end `from`), renumbered from `n`.
// Returns null when they already continue past the new item (e.g. "1." lazy numbering is kept).
function renumberAfter(v, from, ind, dl, n) {
  const re = new RegExp('^' + ind + '(\\d{1,9})' + reEscape(dl) + '(?=[ \\t]|$)');
  let pos = from, out = '', first = true, blank = 0;
  while (pos < v.length) {
    let le = v.indexOf('\n', pos + 1); if (le < 0) le = v.length;
    const line = v.slice(pos + 1, le);
    if (!line.trim()) { if (++blank > 1) break; out += '\n' + line; pos = le; continue; }
    const m = line.match(re);
    const deeper = (line.match(/^[ \t]*/)[0].length > ind.length) && !m;
    if (!m && !deeper) break;
    blank = 0;
    if (m) {
      if (first && +m[1] >= n) return null;
      first = false;
      out += '\n' + ind + (n++) + line.slice(ind.length + m[1].length);
    } else out += '\n' + line;
    pos = le;
  }
  if (first) return null;
  // Stop at the last renumbered/continued line; trailing blanks stay untouched.
  const trimmed = out.replace(/(\n[ \t]*)+$/, '');
  return { text: trimmed, end: from + trimmed.length };
}

/* ---------- Tables: format, and Tab / Shift+Tab between cells ---------- */
const WIDE = /[ᄀ-ᅟ⺀-꓏가-힣豈-﫿︰-﹏＀-｠￠-￦\u{1F300}-\u{1FAFF}]/u;
const textWidth = t => { let w = 0; for (const c of t) w += WIDE.test(c) ? 2 : 1; return w; };
const rowCells = MD.rowCells;            // the cells of a row as written, escapes and all
// Whether the line starting at offset ls is inside a fenced code block (its body or closing fence).
let fenceMemo = { text: null, list: [] };
function inFence(v, ls) {
  if (fenceMemo.text !== v) fenceMemo = { text: v, list: MD.fences(srcLines(v)) };
  const line = lineOf(v, ls);
  return fenceMemo.list.some(f => line > f.a && line <= f.b);
}
// The table around offset `pos`: { start, end, lines } with lines[1] the delimiter row.
function tableAt(v, pos) {
  const ls = v.lastIndexOf('\n', pos - 1) + 1;
  let le = v.indexOf('\n', pos); if (le < 0) le = v.length;
  const isRow = l => l.includes('|') && l.trim();
  if (!isRow(v.slice(ls, le)) || inFence(v, ls)) return null;
  let start = ls, end = le;
  while (start > 0) { const p = v.lastIndexOf('\n', start - 2) + 1; if (!isRow(v.slice(p, start - 1))) break; start = p; }
  while (end < v.length) { let n = v.indexOf('\n', end + 1); if (n < 0) n = v.length; if (!isRow(v.slice(end + 1, n))) break; end = n; }
  let lines = v.slice(start, end).split('\n');
  // The block may start above the header (rows of text with pipes): find the delimiter row.
  const d = lines.findIndex((l, i) => i > 0 && RE_HL_DELIM.test(l) && l.includes('-'));
  if (d < 1) return null;
  const skip = lines.slice(0, d - 1).reduce((a, l) => a + l.length + 1, 0);
  start += skip; lines = lines.slice(d - 1);
  if (pos < start) return null;
  return { start, end, lines };
}
function formatTableLines(lines) {
  const rows = lines.map(rowCells);
  const cols = Math.max(...rows.map(r => r.length));
  const align = Array.from({ length: cols }, (_, k) => {
    const d = (rows[1][k] || '').trim();
    return d.startsWith(':') && d.endsWith(':') && d.length > 1 ? 'c' : d.endsWith(':') ? 'r' : d.startsWith(':') ? 'l' : '';
  });
  const w = Array.from({ length: cols }, (_, k) => Math.max(3, ...rows.map((r, i) => (i === 1 ? 0 : textWidth(r[k] || '')))));
  const pad = (t, k) => {
    const gap = w[k] - textWidth(t);
    if (align[k] === 'r') return ' '.repeat(gap) + t;
    if (align[k] === 'c') return ' '.repeat(gap >> 1) + t + ' '.repeat(gap - (gap >> 1));
    return t + ' '.repeat(gap);
  };
  const delim = k => { const a = align[k]; return (a === 'l' || a === 'c' ? ':' : '-') + '-'.repeat(w[k] - 2) + (a === 'r' || a === 'c' ? ':' : '-'); };
  return rows.map((r, i) => '| ' + Array.from({ length: cols }, (_, k) => (i === 1 ? delim(k) : pad(r[k] || '', k))).join(' | ') + ' |');
}
// [start, end) of cell `k`'s content in a formatted row (trimmed; empty cells give a caret spot).
function cellSpan(line, k) {
  const bars = MD.cellBars(line);
  const a = bars[k] + 1, b = bars[k + 1];
  const inner = line.slice(a, b), l = inner.length - inner.trimStart().length, t = inner.trim().length;
  return t ? [a + l, a + l + t] : [a + 1, a + 1];
}
const cellIndexAt = (line, col) => Math.max(0, MD.cellBars(line).filter(b => b < col).length - 1);
function formatTable(moveDir = 0) {
  const v = editor.value, s = editor.selectionStart;
  const t = tableAt(v, s);
  if (!t) return false;
  // Where the caret is: row index and cell index in the formatted table.
  let row = v.slice(t.start, s).split('\n').length - 1;
  const ls = v.lastIndexOf('\n', s - 1) + 1;
  const raw = t.lines[row];
  const piped = raw.trimStart().startsWith('|');           // rows may omit the leading pipe
  let cell = piped ? cellIndexAt(raw, s - ls) : cellIndexAt('|' + raw, s - ls + 1);
  let out = formatTableLines(t.lines);
  const cols = rowCells(out[0]).length;
  if (moveDir) {
    cell += moveDir;
    if (row === 1) { row = moveDir > 0 ? 2 : 0; cell = moveDir > 0 ? 0 : cols - 1; }
    if (cell >= cols) { cell = 0; row++; if (row === 1) row = 2; }
    if (cell < 0) { if (row === 0) cell = 0; else { row--; if (row === 1) row = 0; cell = cols - 1; } }
    if (row >= out.length) out = formatTableLines([...out, '|' + ' |'.repeat(cols)]);   // Tab past the end adds a row
  }
  const text = out.join('\n');
  const rowStart = t.start + out.slice(0, row).reduce((a, l) => a + l.length + 1, 0);
  const [a, b] = row === 1 ? [3, 3] : cellSpan(out[row], Math.min(cell, cols - 1));
  if (text === v.slice(t.start, t.end)) editor.setSelectionRange(rowStart + a, rowStart + b);
  else edit(t.start, t.end, text, rowStart + a, rowStart + b);
  return true;
}

/* ---------- Whole-document formatting ---------- */
// Tidies Markdown without changing what it renders to: aligns every table, normalises
// heading markers, puts blank lines around headings and before tables, collapses runs of
// blank lines and strips trailing whitespace (keeping two-space hard breaks).
// Fenced code and front matter are left exactly as they are.
function formatMarkdown(src) {
  const lines = src.split('\n'), out = [];
  const RE_FENCE = /^([ \t]*)(`{3,}|~{3,})/, RE_ATX = /^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$/;
  const blankLast = () => !out.length || !out[out.length - 1].trim();
  const pushBlank = () => { if (!blankLast()) out.push(''); };
  let i = 0;
  // YAML front matter
  const e = MD.frontMatter(lines);
  if (e > 0) { out.push(...lines.slice(0, e + 1)); i = e + 1; }
  while (i < lines.length) {
    const line = lines[i];
    // Fenced code: copied verbatim up to the closing fence.
    const f = line.match(RE_FENCE);
    if (f && !(f[2][0] === '`' && line.slice(f[0].length).includes('`'))) {
      out.push(line.replace(/[ \t]+$/, '')); i++;
      const from = out.length;
      let closed = false;
      while (i < lines.length) {
        const c = lines[i].match(/^[ \t]*(`{3,}|~{3,})[ \t]*$/);
        out.push(lines[i]); i++;
        if (c && c[1][0] === f[2][0] && c[1].length >= f[2].length) { out[out.length - 1] = lines[i - 1].replace(/[ \t]+$/, ''); closed = true; break; }
      }
      // A closed mermaid fence: its body is tidied by formatMermaid() (indented under the fence).
      if (closed && MD.fenceLang(line.slice(f[0].length)) === 'mermaid') {
        const body = out.slice(from, -1), ind = f[1];
        if (body.every(l => !l.trim() || l.startsWith(ind))) {
          const nb = formatMermaid(body.map(l => l.slice(ind.length)));
          if (nb) out.splice(from, body.length, ...nb.map(l => (l ? ind + l : '')));
        }
      }
      continue;
    }
    // Blank lines: at most one in a row, none at the start.
    if (!line.trim()) { if (out.length) pushBlank(); i++; continue; }
    // ATX heading: "#  Title" -> "# Title", blank lines around it.
    const h = line.match(RE_ATX);
    if (h) {
      if (out.length) pushBlank();
      out.push(h[1] + (h[2] ? ' ' + h[2] : ''));
      if (i + 1 < lines.length && lines[i + 1].trim()) out.push('');
      i++; continue;
    }
    // Table: header row, delimiter row, then the rows that follow.
    if (line.includes('|') && !/^\s*>/.test(line) && i + 1 < lines.length && RE_HL_DELIM.test(lines[i + 1]) && lines[i + 1].includes('-') &&
        rowCells(line).length === rowCells(lines[i + 1]).length) {
      const ind = line.match(/^[ \t]*/)[0];
      let j = i + 2;
      while (j < lines.length && lines[j].trim() && lines[j].includes('|') && !RE_FENCE.test(lines[j]) && !/^\s*>/.test(lines[j])) j++;
      if (!ind && out.length) pushBlank();
      out.push(...formatTableLines(lines.slice(i, j)).map(l => ind + l));
      i = j; continue;
    }
    // Trailing whitespace: two or more spaces before a following text line are a hard break.
    const t = line.replace(/[ \t]+$/, '');
    const hard = / {2,}$/.test(line) && i + 1 < lines.length && lines[i + 1].trim();
    out.push(hard ? t + '  ' : t);
    i++;
  }
  while (out.length && !out[out.length - 1].trim()) out.pop();
  return out.join('\n') + (/\n\s*$/.test(src) && out.length ? '\n' : '');
}
/* Mermaid source tidied line by line in the overlay's line contexts (MD.mmNext / MD.mmTokens):
   4-space indentation per block level, one space around links, a fixed style around label
   colons, single spaces between tokens, at most one blank line in a row. Text inside tokens
   (names, labels, quoted text, shape and |link| labels, comments) is never changed: only the
   whitespace between tokens is. The front matter and %%{init}%% directives are copied as they
   are. Returns the new lines, or null to keep the diagram as it is: a type the editor does not
   draw, a diagram with an error, or one whose tidied text would draw differently (then the
   indentation alone is tried). */
const MM_CFG = /^(style|classDef|linkStyle|cssClass|click|link|callback|direction)$/;
const MM_OPEN = { flow: /^subgraph(?![\w-])/, seq: /^(loop|alt|opt|par|critical|break|rect|box)(?![\w-])/ };
const MM_MID = /^(else|and|option)(?![\w-])/;
function mmTidyLine(line, base, ctx) {
  const toks = MD.mmTokens(line.trim(), ctx);
  const kind0 = toks.find(t => t[1].trim());
  if (kind0 && kind0[0] === 'com') return line.trim();
  const cfg = kind0 && kind0[0] === 'kw' && (MM_CFG.test(kind0[1]) || (base !== 'class' && kind0[1] === 'class'));
  // Split leading and trailing blanks off the tokens into separators, except where they are part
  // of a label: text right after an opening bracket or pipe (flowchart shape and link labels).
  const items = [];             // { c, t, ws } — ws: blank text came before this token
  let ws = false, prev = null;
  for (const [c, t] of toks) {
    if (!t.trim()) { ws = true; continue; }
    const keep = c === 'str' && prev && prev[0] === 'pun' && /[\[({|>\/\\]$/.test(prev[1]) && t[0] !== '"';
    const lead = keep ? '' : /^\s*/.exec(t)[0], body = keep ? t : t.trim() || t;
    if (lead) ws = true;
    items.push({ c, t: keep ? t : body, ws });
    ws = !keep && /\s$/.test(t);
    prev = [c, t];
  }
  const arrows = !cfg && base !== 'pie';
  const isTag = it => arrows && it.c === 'tag';
  const colon = it => it.c === 'pun' && it.t === ':' && !cfg && base !== 'flow';
  const before = base === 'seq' || (base === 'state' && items.some(isTag)) ? '' : ' ';   // "A ->> B: hi", "A ||--o{ B : places"
  let s = '', pipe = 0;
  items.forEach((it, k) => {
    if (k) {
      const p = items[k - 1];
      let sep = it.ws ? ' ' : '';
      if (isTag(p) && isTag(it)) sep = '';                                        // ->>+  (activation)
      else if (isTag(it)) sep = ' ';
      else if (isTag(p)) sep = it.c === 'pun' && it.t === '|' ? '' : ' ';         // -->|label|
      if (base === 'flow' && p.c === 'pun' && p.t === '|' && pipe === 2) sep = ' ';
      if (base === 'flow' && ((it.c === 'pun' && it.t === '&') || (p.c === 'pun' && p.t === '&'))) sep = ' ';
      if (colon(it)) sep = before;
      if (colon(p)) sep = ' ';
      if (it.c === 'pun' && it.t === ';') sep = '';
      if (it.c === 'pun' && it.t === '{' && k === items.length - 1 && /^(class|er|state)$/.test(base)) sep = ' ';
      s += sep;
    }
    if (base === 'flow' && it.c === 'pun' && it.t === '|') pipe = pipe === 1 ? 2 : 1; else if (pipe === 2) pipe = 0;
    s += it.t;
  });
  return s;
}
// The tidied lines; with full false only the indentation and blank lines change.
function mmTidy(body, full) {
  const out = [];
  let ctx = 'pre', depth = 0;
  for (const raw of body) {
    const line = raw.replace(/\t/g, '    '), t = line.trim(), base = ctx.split('.')[0];
    const next = MD.mmNext(ctx, raw);
    if (!t) { if (out.length && out[out.length - 1] !== '') out.push(''); ctx = next; continue; }
    if (ctx === 'yaml' || (ctx === 'pre' && (t === '---' || t.startsWith('%%{')))) { out.push(raw.replace(/\s+$/, '')); ctx = next; continue; }
    let d = depth, text = full ? (ctx === 'state.note' ? t : mmTidyLine(line, base, ctx)) : t;
    if (ctx === 'pre') {
      if (!t.startsWith('%%')) depth = 1;
      d = 0;
    } else if (ctx === 'state.note') {
      if (/^end\s+note\b/i.test(t)) depth = Math.max(1, depth - 1);
      d = depth;
    } else if (!t.startsWith('%%')) {
      const closes = (base === 'flow' || base === 'seq') ? /^end\s*;?$/.test(t) : t.startsWith('}');
      if (closes) { depth = Math.max(1, depth - 1); d = depth; }
      else if (base === 'seq' && MM_MID.test(t)) d = Math.max(1, depth - 1);
      else if ((MM_OPEN[base] && MM_OPEN[base].test(t)) || (/^(class|er|state)$/.test(base) && /\{$/.test(t))) depth++;
      else if (base === 'state' && /^note\s+(?:left|right)\s+of\s+[^:]+$/i.test(t)) depth++;
    }
    out.push(' '.repeat(4 * d) + text);
    ctx = next;
  }
  while (out.length && out[out.length - 1] === '') out.pop();
  return out;
}
function formatMermaid(body) {
  const src = body.join('\n'), r = MM.render(src);
  if (r.error) return null;
  for (const full of [true, false]) {
    const nb = mmTidy(body, full), ns = nb.join('\n');
    if (ns === src) return null;
    const r2 = MM.render(ns);
    if (!r2.error && r2.svg === r.svg) return nb;
  }
  return null;
}
// Runs fn with the editor focusable (Preview view hides it), then gives focus back to where it was.
function withEditor(fn) {
  const prev = document.activeElement, hidden = !editor.offsetParent;
  if (hidden) app.classList.add('ed-ghost');
  try { return fn(); }
  finally {
    if (hidden) app.classList.remove('ed-ghost');
    if (prev && prev !== editor && prev !== document.body && prev.isConnected) prev.focus({ preventScroll: true });
    else if (hidden) editor.blur();
  }
}
// Format document from anywhere (Shift+Alt+F outside the editor, the command palette): stays in the view.
function formatAnywhere() {
  if (!active) return;
  if (document.activeElement === editor) { formatDocument(); return; }
  const top = edScroll.scrollTop;
  withEditor(() => formatDocument(true));
  edScroll.scrollTop = top;
}
function formatDocument(away) {
  const v = editor.value, nv = formatMarkdown(unfoldText(v));
  if (nv === unfoldText(v)) { toast('Already formatted'); return; }
  // Replace only the changed span (one undo step) and keep the caret near the same text.
  let a = 0; const max = Math.min(v.length, nv.length);
  while (a < max && v[a] === nv[a]) a++;
  let b = 0;
  while (b < max - a && v[v.length - 1 - b] === nv[nv.length - 1 - b]) b++;
  const map = p => (p <= a ? p : p >= v.length - b ? p - v.length + nv.length : Math.min(p, nv.length - b));
  const s = map(editor.selectionStart), e = map(editor.selectionEnd);
  const top = edScroll.scrollTop;
  edit(a, v.length - b, nv.slice(a, nv.length - b), s, e);
  edScroll.scrollTop = top;
  // Away from the editor Ctrl+Z would not reach it, so the toast offers Undo.
  toast('Document formatted', away ? { label: 'Undo', fn: () => withEditor(() => { if (editor.value === nv) { editor.focus({ preventScroll: true }); document.execCommand('undo'); } }) } : null);
}

/* ---------- Line operations ---------- */
function selLines() {
  const v = editor.value, s = editor.selectionStart, e = editor.selectionEnd;
  const ls = v.lastIndexOf('\n', s - 1) + 1;
  let le = v.indexOf('\n', e > s && v[e - 1] === '\n' ? e - 1 : e); if (le < 0) le = v.length;
  return { v, s, e, ls, le };
}
function moveLines(dir) {
  const { v, s, e, ls, le } = selLines();
  const block = v.slice(ls, le);
  if (dir < 0) {
    if (ls === 0) return;
    const ps = v.lastIndexOf('\n', ls - 2) + 1, prev = v.slice(ps, ls - 1);
    const d = prev.length + 1;
    edit(ps, le, block + '\n' + prev, s - d, e - d);
  } else {
    if (le >= v.length) return;
    let ne = v.indexOf('\n', le + 1); if (ne < 0) ne = v.length;
    const next = v.slice(le + 1, ne), d = next.length + 1;
    edit(ls, ne, next + '\n' + block, s + d, e + d);
  }
}
function duplicateLines(dir) {
  const { v, s, e, ls, le } = selLines();
  const block = v.slice(ls, le), d = block.length + 1;
  if (dir > 0) edit(le, le, '\n' + block, s + d, e + d);
  else edit(ls, ls, block + '\n', s, e);
}
function toggleTaskLines() {
  const { v, ls, le } = selLines();
  const lines = v.slice(ls, le).split('\n');
  const RE_T = /^(\s*(?:>\s?)*\s*(?:[-*+]|\d+[.)])\s+)\[([ xX])\]/;
  if (!lines.some(l => RE_T.test(l))) { runCmd('task'); return; }
  const allDone = lines.filter(l => RE_T.test(l)).every(l => l.match(RE_T)[2] !== ' ');
  const s = editor.selectionStart, e = editor.selectionEnd;
  const out = lines.map(l => l.replace(RE_T, (_, p) => p + (allDone ? '[ ]' : '[x]'))).join('\n');
  edit(ls, le, out, s, e);
}
// Backspace right after the marker of an empty list item removes the marker.
function handleBackspace() {
  const v = editor.value, s = editor.selectionStart;
  if (s !== editor.selectionEnd) return false;
  const ls = v.lastIndexOf('\n', s - 1) + 1;
  let le = v.indexOf('\n', s); if (le < 0) le = v.length;
  if (v.slice(s, le).trim()) return false;
  const m = v.slice(ls, s).match(/^(\s*(?:>\s?)*\s*)(?:[-*+]|\d{1,9}[.)])[ \t]+(?:\[[ xX]\][ \t]*)?$/);
  if (!m || inFence(v, ls)) return false;
  edit(ls + m[1].length, s, '');
  return true;
}
// Typing a pair character over a selection wraps it instead of replacing it.
const WRAP_PAIRS = { '*': '*', '_': '_', '`': '`', '~': '~', '=': '=', '"': '"', '[': ']', '(': ')', '{': '}' };
function handleWrapKey(key, f = mainField) {
  const s = f.el.selectionStart, e = f.el.selectionEnd;
  if (s === e || !(key in WRAP_PAIRS)) return autoPairKey(key, f);
  const sel = f.el.value.slice(s, e);
  f.edit(s, e, key + sel + WRAP_PAIRS[key], s + 1, e + 1);
  return true;
}
/* Auto-closing pairs (settings.autoPair, on unless false): ( [ { ` " type their closing half too, when
   what follows is a space, the line's end or closing punctuation (and, for ` and ", not right after a
   letter or digit, so "it"s" and fences (```) type as before). Each closer added is remembered in
   the field's `pairs` by its distance from the end of the text, which typing in front of it does not change:
   typing that closer right before it steps over it, and Backspace between it and its opener removes
   both. They are forgotten when the caret is moved by mouse or by keys that leave the line. */
/* A text field that closes pairs and gets suggestions: el; edit(start, end, text, selStart, selEnd); pairs; host: what the
   list of suggestions stands in; on(): in use; place(start): the list, near that character; enter(): the new line of Enter,
   false: as the browser makes it; diagram: all its text is one diagram. This is the Markdown editor; partField, below, is
   the source of a diagram in the Visual view. */
const mainField = { el: editor, edit, pairs: [], host: editorPane, on: () => !!active && effView() !== 'preview', enter: handleEnter,
  place(start) {
    const { x, y } = caretXY(start), lh = parseFloat(getComputedStyle(editor).lineHeight) || 25;
    const top = y - edScroll.scrollTop + lh + 4, h = mcPop.offsetHeight, w = mcPop.offsetWidth;
    mcPop.style.left = Math.max(8, Math.min(x, editorPane.clientWidth - w - 8)) + 'px';
    mcPop.style.top = (top + h > editorPane.clientHeight - 8 ? Math.max(8, top - h - lh - 8) : top) + 'px';
  } };
const AP_OPEN = { '(': ')', '[': ']', '{': '}', '`': '`', '"': '"' };
const apOn = () => settings.autoPair !== false;
const apTop = (f, v) => { const t = f.pairs[f.pairs.length - 1]; return t && v.length - t.fromEnd; };
function autoPairKey(key, f) {
  if (!apOn()) return false;
  const v = f.el.value, s = f.el.selectionStart;
  if (s !== f.el.selectionEnd) return false;
  // Step over a closer this added.
  const at = apTop(f, v);
  if (at === s && f.pairs[f.pairs.length - 1].ch === key && v[s] === key) { f.pairs.pop(); f.el.setSelectionRange(s + 1, s + 1); return true; }
  if (!(key in AP_OPEN)) return false;
  const next = v[s] || '\n', prev = s ? v[s - 1] : '\n';
  if (!/[\s)\]}.,;:!?'"]/.test(next) || (next === key && key !== '(' && key !== '[' && key !== '{')) return false;
  if ((key === '`' || key === '"') && (/[\p{L}\p{N}`"\\]/u.test(prev))) return false;
  if (prev === '\\') return false;                              // an escaped bracket
  mcBusy = true;                                 // suggestions follow once the caret is between the pair
  try { f.edit(s, s, key + AP_OPEN[key], s + 1, s + 1); } finally { mcBusy = false; }
  f.pairs.push({ fromEnd: f.el.value.length - (s + 1), ch: AP_OPEN[key] });
  mcUse(f);
  mcUpdate(false);
  return true;
}
function autoPairBackspace(f = mainField) {
  if (!apOn() || !f.pairs.length) return false;
  const v = f.el.value, s = f.el.selectionStart;
  if (s !== f.el.selectionEnd || apTop(f, v) !== s) return false;
  const t = f.pairs[f.pairs.length - 1];
  if (v[s] !== t.ch || AP_OPEN[v[s - 1]] !== t.ch) return false;
  f.pairs.pop();
  f.edit(s - 1, s + 1, '');
  return true;
}
editor.addEventListener('mousedown', () => { mainField.pairs = []; });
function toggleAutoPair() {
  settings.autoPair = !apOn(); saveSettings(); mainField.pairs = []; partField.pairs = [];
  toast(apOn() ? 'Brackets and quotes now close themselves.' : 'Brackets and quotes no longer close themselves.');
}

let tabEscape = false;
function handleTab(shift) {
  const v = editor.value, s = editor.selectionStart, e = editor.selectionEnd;
  const ls = v.lastIndexOf('\n', s - 1) + 1;
  let le = v.indexOf('\n', s); if (le < 0) le = v.length;
  const multi = v.slice(s, e).includes('\n');
  if (!multi && formatTable(shift ? -1 : 1)) return;
  const isList = /^\s*([-*+]|\d+[.)])(\s|$)/.test(v.slice(ls, le));
  if (shift) { indentLines(-1); return; }
  if (multi || isList) { indentLines(1); return; }
  edit(s, e, '  ');
}

editor.addEventListener('input', onContentChanged);
editor.addEventListener('keydown', e => {
  if (e.isComposing || e.keyCode === 229) return;
  mcUse(mainField);
  if (mcKey(e)) { e.preventDefault(); return; }       // Mermaid and Markdown suggestions (and Ctrl+Space)
  if (foldKey(e)) { e.preventDefault(); return; }
  if (!e.metaKey && !e.ctrlKey && !e.altKey && wlKey(e)) { e.preventDefault(); return; }
  const mod = (e.metaKey || e.ctrlKey) && !altGr(e, isMac);
  if (e.key === 'Escape') { tabEscape = true; if (find.open) { closeFind(); e.preventDefault(); } return; }
  if (e.key === 'Tab' && !mod && !e.altKey) {
    if (tabEscape) { tabEscape = false; return; }
    e.preventDefault(); handleTab(e.shiftKey); return;
  }
  tabEscape = false;
  if (/^(Enter|ArrowUp|ArrowDown|Home|End|PageUp|PageDown)$/.test(e.key)) mainField.pairs = [];
  if (e.key === 'Enter' && !mod && !e.shiftKey && !e.altKey) { if (handleEnter()) e.preventDefault(); return; }
  if (e.key === 'Backspace' && !mod && !e.altKey && !e.shiftKey) { if (autoPairBackspace() || handleBackspace()) e.preventDefault(); return; }
  if ((e.key === 'ArrowUp' || e.key === 'ArrowDown') && e.altKey && !mod) {
    e.preventDefault();
    const dir = e.key === 'ArrowUp' ? -1 : 1;
    if (e.shiftKey) duplicateLines(dir); else moveLines(dir);
    return;
  }
  if (!mod && !e.altKey && e.key.length === 1 && handleWrapKey(e.key)) { e.preventDefault(); return; }
  if (!mod && e.altKey && e.shiftKey && e.code === 'KeyF') { e.preventDefault(); runCmd('formatDoc'); return; }
  if (!mod) return;
  if (e.key === 'Enter' && !e.altKey && !e.shiftKey) { e.preventDefault(); toggleTaskLines(); return; }
  const k = keyOf(e);
  let cmd = null;
  if (!e.altKey && !e.shiftKey) cmd = { b: 'bold', i: 'italic', k: 'link', e: 'code' }[e.key.toLowerCase()] || { BracketRight: 'indent', BracketLeft: 'outdent' }[e.code];
  else if (!e.altKey && e.shiftKey) cmd = { KeyX: 'strike', KeyH: 'highlight', Digit7: 'ol', Digit8: 'ul', Digit9: 'task', Period: 'quote' }[e.code];
  else if (e.altKey && !e.shiftKey) cmd = { 1: 'h1', 2: 'h2', 3: 'h3', c: 'codeblock', t: 'formatTable' }[k];
  if (cmd) { e.preventDefault(); runCmd(cmd); }
});
/* ---------- Paste formatted text (web pages, Google Docs, Word) as Markdown ----------
   htmlToMd(html) converts clipboard HTML: headings, paragraphs, line breaks, bold, italic,
   strikethrough, highlight, inline code, links, images (http/https, and those saved by pastedPictures()), lists (nested, numbered,
   tasks), quotes, code blocks, tables and rules. It returns null when the HTML has none of
   those (plain text, or code copied from a code editor, which is coloured spans only), so the
   browser pastes the plain text. The HTML is parsed into an inert document: nothing runs or loads. */
const PASTE_BLOCK = new Set(['P', 'DIV', 'SECTION', 'ARTICLE', 'HEADER', 'FOOTER', 'MAIN', 'ASIDE', 'NAV', 'FIGURE', 'FIGCAPTION', 'DL', 'DT', 'DD', 'ADDRESS', 'CENTER', 'BODY', 'HTML', 'FORM', 'FIELDSET', 'DETAILS', 'SUMMARY']);
const PASTE_SKIP = new Set(['SCRIPT', 'STYLE', 'HEAD', 'TITLE', 'META', 'LINK', 'NOSCRIPT', 'TEMPLATE', 'IFRAME', 'OBJECT', 'SVG', 'CANVAS', 'VIDEO', 'AUDIO', 'BUTTON', 'SELECT', 'TEXTAREA']);
const URL_ESC = { '(': '%28', ')': '%29' };
function htmlToMd(html) {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const root = doc.body;
  if (!root) return null;
  const st = el => (el.getAttribute && el.getAttribute('style') || '').toLowerCase();
  const isBold = el => /^(B|STRONG)$/.test(el.tagName) ? !/font-weight\s*:\s*(normal|[1-5]00)\b/.test(st(el)) : /font-weight\s*:\s*(bold|[6-9]00)\b/.test(st(el));
  const isItal = el => /^(I|EM|CITE|VAR|DFN)$/.test(el.tagName) ? !/font-style\s*:\s*normal/.test(st(el)) : /font-style\s*:\s*italic/.test(st(el));
  const isStrike = el => /^(S|STRIKE|DEL)$/.test(el.tagName) || /text-decoration[^;]*line-through/.test(st(el));
  // Structure check: anything Markdown can express beyond plain text.
  const structured = [...root.querySelectorAll('*')].some(el =>
    /^(H[1-6]|UL|OL|TABLE|BLOCKQUOTE|PRE|HR|IMG|CODE|MARK)$/.test(el.tagName) || (el.tagName === 'A' && /^(https?:|mailto:)/i.test(el.getAttribute('href') || '')) ||
    isBold(el) || isItal(el) || isStrike(el));
  if (!structured) return null;
  const esc = t => t.replace(/([\\`*\[\]])/g, '\\$1').replace(/(^|[^\p{L}\p{N}])_|_(?=[^\p{L}\p{N}]|$)/gu, m => m.replace('_', '\\_')).replace(/~~/g, '\\~\\~').replace(/==/g, '\\=\\=');
  const ticks = (t, min) => { let n = min; for (const m of t.match(/`+/g) || []) n = Math.max(n, m.length + 1); return '`'.repeat(n); };
  const fmt = { b: false, i: false, s: false };
  // Inline content of a node: Markdown text with \n for hard breaks.
  function inline(node, pre) {
    let out = '';
    for (const n of node.childNodes) {
      if (n.nodeType === 3) { out += pre ? n.data : esc(n.data.replace(/\s+/g, ' ')); continue; }
      if (n.nodeType !== 1 || PASTE_SKIP.has(n.tagName)) continue;
      const el = n, tag = el.tagName;
      if (tag === 'BR') { out += '\n'; continue; }
      if (tag === 'IMG') {
        const src = el.getAttribute('src') || '';
        const to = pastedRefs.get(src) || (/^https?:\/\//i.test(src) ? src.replace(/[()\s]/g, c => URL_ESC[c] || '%20') : '');
        if (to) out += `![${esc((el.getAttribute('alt') || '').replace(/\s+/g, ' ').trim())}](${to})`;
        continue;
      }
      if (/^(UL|OL|TABLE|PRE|BLOCKQUOTE|H[1-6]|HR)$/.test(tag) || PASTE_BLOCK.has(tag) || tag === 'LI') { out += ' ' + inline(el, pre) + ' '; continue; }
      if (tag === 'INPUT') continue;
      if (tag === 'CODE' || tag === 'KBD' || tag === 'SAMP' || tag === 'TT') {
        const t = el.textContent.replace(/\s+/g, ' ');
        if (t.trim()) { const q = ticks(t, 1); out += q + (/^`|`$/.test(t) ? ' ' + t + ' ' : t) + q; }
        continue;
      }
      if (tag === 'A') {
        const href = (el.getAttribute('href') || '').trim(), inner = inline(el, pre).replace(/\n/g, ' ');
        if (/^(https?:|mailto:)/i.test(href) && inner.trim()) {
          const plain = el.textContent.trim();
          out += plain === href || 'mailto:' + plain === href ? plain : `[${inner.trim()}](${href.replace(/[()\s]/g, c => URL_ESC[c] || '%20')})`;
        } else out += inner;
        continue;
      }
      // Emphasis: markers go round the trimmed text, spaces stay outside; nested same marks are not doubled.
      const marks = [];
      if (isBold(el) && !fmt.b) marks.push(['b', '**']);
      if (isItal(el) && !fmt.i) marks.push(['i', '*']);
      if (isStrike(el) && !fmt.s) marks.push(['s', '~~']);
      if (tag === 'MARK') marks.push(['m', '==']);
      for (const [k] of marks) fmt[k] = true;
      const inner = inline(el, pre);
      for (const [k] of marks) fmt[k] = false;
      if (!marks.length || !inner.trim()) { out += inner; continue; }
      const m = /^(\s*)([\s\S]*?)(\s*)$/.exec(inner), open = marks.map(x => x[1]).join(''), close = marks.map(x => x[1]).reverse().join('');
      out += m[1] + m[2].split('\n').map(l => (l.trim() ? open + l.trim() + close : l)).join('\n') + m[3];
    }
    return out;
  }
  const clean = t => t.split('\n').map(l => l.replace(/[ \t]+/g, ' ').trim()).join('  \n').replace(/^(\s*)([#>+-]|\d+[.)])(?=\s)/, '$1\\$2');
  // Blocks: an array of Markdown blocks (joined with blank lines), each possibly several lines.
  function blocks(node, out = []) {
    let para = '';
    const flush = () => { const t = clean(para); if (t.replace(/\\/g, '').trim()) out.push(t); para = ''; };
    for (const n of node.childNodes) {
      if (n.nodeType === 3) { para += esc(n.data.replace(/\s+/g, ' ')); continue; }
      if (n.nodeType !== 1 || PASTE_SKIP.has(n.tagName)) continue;
      const el = n, tag = el.tagName;
      const h = /^H([1-6])$/.exec(tag);
      if (h) { flush(); const t = clean(inline(el)).replace(/ {2}\n/g, ' '); if (t) out.push('#'.repeat(+h[1]) + ' ' + t); continue; }
      if (tag === 'UL' || tag === 'OL') { flush(); const l = list(el, 0); if (l) out.push(l); continue; }
      if (tag === 'LI') { flush(); const l = list({ children: [el], tagName: 'UL' }, 0); if (l) out.push(l); continue; }
      if (tag === 'PRE') {
        flush();
        const code = el.querySelector('br') ? [...el.childNodes].map(x => x.nodeName === 'BR' ? '\n' : x.textContent).join('') : el.textContent;
        const lang = (/(?:lang(?:uage)?-)([\w+#-]+)/.exec((el.className || '') + ' ' + ((el.querySelector('code') || {}).className || '')) || [])[1] || '';
        const t = code.replace(/\n$/, ''), q = ticks(t, 3);
        out.push(q + lang + '\n' + t + '\n' + q);
        continue;
      }
      if (tag === 'BLOCKQUOTE') { flush(); const inner = blocks(el, []); if (inner.length) out.push(inner.join('\n\n').split('\n').map(l => (l ? '> ' + l : '>')).join('\n')); continue; }
      if (tag === 'HR') { flush(); out.push('---'); continue; }
      if (tag === 'TABLE') { flush(); const t = table(el); if (t) out.push(t); continue; }
      // Word list paragraphs: <p class="MsoListParagraph…" style="mso-list:…"> with the bullet in an mso-list:Ignore span.
      if (tag === 'P' && /mso-list/.test(st(el))) {
        flush();
        const ign = el.querySelector('[style*="mso-list:Ignore" i]'), mark = ign ? ign.textContent.trim() : '';
        if (ign) ign.remove();
        const lvl = +((/level(\d+)/.exec(st(el)) || [])[1] || 1);
        const num = /^\d+[.)]$/.test(mark) ? mark.replace(')', '.') : '-';
        const t = clean(inline(el)).replace(/ {2}\n/g, ' ');
        const item = '  '.repeat(lvl - 1) + num + ' ' + t;
        if (out.length && out[out.length - 1].__list) { out[out.length - 1] = Object.assign(new String(out[out.length - 1] + '\n' + item), { __list: true }); }
        else out.push(Object.assign(new String(item), { __list: true }));
        continue;
      }
      if (PASTE_BLOCK.has(tag)) {
        // A block holding only inline content is a paragraph; one holding blocks recurses.
        const hasBlock = [...el.children].some(c => /^(H[1-6]|UL|OL|LI|PRE|BLOCKQUOTE|HR|TABLE)$/.test(c.tagName) || PASTE_BLOCK.has(c.tagName));
        flush();
        if (hasBlock) blocks(el, out); else { para = inline(el); flush(); }
        continue;
      }
      // An inline element wrapping blocks (Google Docs wraps everything in <b style="font-weight:normal">).
      if ([...el.children].some(c => /^(H[1-6]|UL|OL|LI|PRE|BLOCKQUOTE|HR|TABLE)$/.test(c.tagName) || PASTE_BLOCK.has(c.tagName))) { flush(); blocks(el, out); continue; }
      para += inline({ childNodes: [el] });
    }
    flush();
    return out;
  }
  function list(el, depth) {
    const ol = el.tagName === 'OL';
    let n = ol ? +(el.getAttribute && el.getAttribute('start') || 1) || 1 : 0;
    const lines = [];
    for (const li of el.children) {
      if (li.tagName !== 'LI') { if (li.tagName === 'UL' || li.tagName === 'OL') lines.push(list(li, depth + 1)); continue; }
      // Google Docs keeps nesting in aria-level on flat lists.
      const lvl = Math.max(depth, (+li.getAttribute('aria-level') || 1) - 1);
      const box = li.querySelector(':scope > input[type=checkbox], :scope > p > input[type=checkbox], :scope > label > input[type=checkbox]');
      const marker = (ol ? n++ + '.' : '-') + (box ? (box.checked || box.hasAttribute('checked') ? ' [x]' : ' [ ]') : '');
      const ind = '  '.repeat(lvl), cont = ind + ' '.repeat(marker.replace(/ \[.\]$/, '').length + 1);
      const sub = [], body = doc.createElement('div');     // in the inert document: nothing loads
      for (const c of [...li.childNodes]) { if (c.nodeType === 1 && (c.tagName === 'UL' || c.tagName === 'OL')) sub.push(c); else body.appendChild(c.cloneNode(true)); }
      const parts = blocks(body, []).map(String);
      const first = (parts.shift() || '').split('\n');
      lines.push(ind + marker + ' ' + first[0] + first.slice(1).map(l => '\n' + cont + l).join(''));
      for (const p of parts) lines.push('\n' + p.split('\n').map(l => (l ? cont + l : '')).join('\n'));
      for (const s of sub) lines.push(list(s, lvl + 1));
    }
    return lines.filter(Boolean).join('\n');
  }
  function table(el) {
    const rows = [...el.querySelectorAll('tr')].filter(tr => tr.closest('table') === el);
    if (!rows.length) return '';
    const cells = rows.map(tr => [...tr.children].filter(c => /^T[HD]$/.test(c.tagName)).map(c => clean(inline(c)).replace(/ {2}\n/g, '<br>').replace(/\|/g, '\\|')));
    const cols = Math.max(...cells.map(r => r.length));
    if (!cols) return '';
    const row = r => '| ' + Array.from({ length: cols }, (_, k) => r[k] || '').join(' | ') + ' |';
    const lines = [row(cells[0]), '|' + ' --- |'.repeat(cols), ...cells.slice(1).map(row)];
    return formatTableLines(lines).join('\n');
  }
  const md = blocks(root).map(String).join('\n\n').replace(/\n{3,}/g, '\n\n').trim();
  return md || null;
}
// Markdown source copied as it is (a raw .md shown in a browser, GitHub's raw view, an editor) comes
// as HTML holding one <pre>: htmlToMd() would fence the whole file. When the result is a single fenced
// block and the plain text reads as Markdown (or the fence says md/markdown), the plain text is pasted.
function pastedMdSource(md, plain) {
  const f = /^(`{3,})([\w+#-]*)\n[\s\S]*\n\1$/.exec(md);
  if (!f || new RegExp('\n' + f[1] + '[^\n]*\n').test(md.slice(f[1].length + f[2].length, -f[1].length))) return false;
  return /^(md|markdown)$/i.test(f[2]) || looksMd(plain);
}
function looksMd(plain) {
  const lines = plain.split(/\r?\n/);
  let strong = 0, weak = 0;
  if (/^!?\[[^[\]\n]*\]\([^\s()]+(?: "[^"\n]*")?\)$/.test(plain.trim())) return true;                    // a link or picture
  if (lines.some((l, i) => i && lines[i - 1].includes('|') && l.includes('|') && /^ {0,3}\|?(?: *:?-+:? *\|)* *(?::?-+:? *)?$/.test(l) && /-/.test(l))) return true;      // a table
  for (const l of lines) {
    if (/^ {0,3}(#{1,6} \S|```|~~~|---\s*$|\|? *:?-{3,}:? *\|)/.test(l)) strong++;
    else if (/^\s*([-*+] (\[[ xX]\] )?\S|\d+[.)] \S|> ?\S)/.test(l) || /\*\*\S[^*]*\*\*|\[[^\]\n]+\]\([^)\s]+\)|\[\[[^\]\n]+\]\]/.test(l)) weak++;
  }
  return strong > 0 && strong + weak >= 2 || weak >= 3;
}
// Formatted text as Markdown; null: paste the plain text.
function pastedMd(html, plain) {
  let md = null;
  try { md = htmlToMd(html); } catch {}
  return md && !pastedMdSource(md, plain) ? md : null;
}
/* The pictures that come with pasted text are saved first, beside the page (pastepics.js); then the text is
   pasted, with links to them. True when that is going on. Of pictures that don't come along, or stay on
   their website, it says so. */
const pastedRefs = new Map();                   // what stands for a saved picture in the HTML -> its link
let pasting = false;
function pastedPictures(html, rtf, plain) {
  const p = pasting ? null : picturesOf(html, rtf);
  if (!p) return false;
  const tell = lost => {
    const away = remoteOk(active) ? 0 : p.away, n = lost + away, some = k => (k === 1 ? '1 picture' : k + ' pictures');
    if (!n) return;
    const says = [lost && `${some(lost)} could not be pasted along`, away && `${lost ? away : some(away)} ${away === 1 ? 'stays' : 'stay'} on ${away === 1 ? 'its' : 'their'} website`].filter(Boolean).join(', and ');
    toast(`${says}. To keep ${n === 1 ? 'it' : 'one'}, copy just that picture and paste it here.`);
  };
  if (!p.pics.length) { tell(p.lost); return false; }
  (async () => {
    const doc = active, slow = setTimeout(() => toast('Saving the pictures…'), 500), saved = new Map();
    let lost = p.lost;
    for (const { im, file } of p.pics) {
      try {
        const bmp = await createImageBitmap(file), dot = bmp.width * bmp.height <= 4;
        bmp.close();
        if (dot) { im.remove(); continue; }     // (it only keeps a place for one that loads later)
        const ref = FS ? await fsStoreImage(file, doc) : 'img:' + await storeImage(file), key = 'pasted:' + uid();
        saved.set(key, ref); pastedRefs.set(key, ref); im.setAttribute('src', key);
      } catch { lost++; im.remove(); }
    }
    clearTimeout(slow);
    if (active !== doc) {
      if (FS) for (const ref of saved.values()) await fsRemove(pJoin(docDir(doc), decodeURIComponent(ref))).catch(() => {});
      toast('You went to another page while the pictures were being saved, so nothing was pasted.');
    } else {
      pasting = true;
      try { if (effView() === 'visual') vis.pasteIn(plain, p.doc.body.innerHTML, ''); else pasteHtml(p.doc.body.innerHTML, plain); } finally { pasting = false; }
      hideToast();
      tell(lost);
    }
    for (const key of saved.keys()) pastedRefs.delete(key);
  })();
  return true;
}
// Ctrl+Shift+V (⌘⇧V) pastes plain text: the keydown marks the paste that follows.
let plainPaste = false;
editor.addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.code === 'KeyV') { plainPaste = true; setTimeout(() => (plainPaste = false), 0); } }, true);
// Where pasted text must stay as it is: fenced code (diagrams too), front matter and inline code.
function plainSpot(pos) {
  const v = editor.value, lines = srcLines(v), ln = lineOf(v, pos);
  if (MD.codeLines(lines)[ln]) return true;
  const fm = MD.frontMatter(lines);
  if (fm > 0 && ln <= fm) return true;
  const before = v.slice(v.lastIndexOf('\n', pos - 1) + 1, pos);
  return ((before.match(/`/g) || []).length % 2) === 1;
}
editor.addEventListener('paste', e => {
  // An image on the clipboard (and no text, e.g. a screenshot) is stored and inserted.
  const imgs = Array.from((e.clipboardData && e.clipboardData.files) || []).filter(f => /^image\//.test(f.type));
  if (imgs.length && !(e.clipboardData.getData('text/plain') || '').trim()) { e.preventDefault(); insertImages(imgs); return; }
  const t = (e.clipboardData && e.clipboardData.getData('text/plain') || '').trim();
  const s = editor.selectionStart, en = editor.selectionEnd;
  if (s !== en && /^https?:\/\/\S+$/.test(t)) {
    const sel = editor.value.slice(s, en);
    if (!sel.includes('\n') && !/^https?:\/\//.test(sel)) { e.preventDefault(); edit(s, en, `[${sel}](${t})`); return; }
  }
  const html = e.clipboardData && e.clipboardData.getData('text/html');
  if (!html || plainPaste || plainSpot(s)) return;
  const all = e.clipboardData.getData('text/plain') || '', own = boardMd(all, e.clipboardData.getData('text/markdown'));
  if (own ? pasteMd(own) : pastedPictures(html, e.clipboardData.getData('text/rtf'), all) || pasteHtml(html, all)) e.preventDefault();
});
const pasteHtml = (html, plain) => pasteMd(pastedMd(html, plain) || '');
function pasteMd(md) {
  md = md.replace(/\n+$/, '');
  if (!md) return false;
  // Blocks go on lines of their own; one short paragraph pastes inline.
  const s = editor.selectionStart, en = editor.selectionEnd, v = editor.value, ls = v.lastIndexOf('\n', s - 1) + 1, le = (v.indexOf('\n', en) + 1 || v.length + 1) - 1;
  const multi = /\n/.test(md) || /^(#{1,6} |[-*+] |\d+\. |> |```|\|)/.test(md) || md === '---';
  let ins = md;
  if (multi) {
    const pre = v.slice(ls, s), post = v.slice(en, le);
    if (pre.trim()) ins = '\n\n' + ins; else if (ls > 0 && v[ls - 2] !== '\n' && v.slice(0, ls).trim()) ins = '\n' + ins;
    if (post.trim()) ins += '\n\n';
  }
  edit(s, en, ins);
  return true;
}



/* =====================================================================
   IndexedDB (version history; later: images). Every call fails soft:
   without IndexedDB the app still works, just without history.
   ===================================================================== */
const IDB = (() => {
  let dbp = null;
  function open() {
    if (!dbp) dbp = new Promise((res, rej) => {
      if (!window.indexedDB) { rej(new Error('IndexedDB unavailable')); return; }
      const r = indexedDB.open('docs-editor:' + session.user.account, 3);
      r.onupgradeneeded = () => {
        const db = r.result;
        if (!db.objectStoreNames.contains('history')) db.createObjectStore('history', { keyPath: ['docId', 'ts'] });
        if (!db.objectStoreNames.contains('images')) db.createObjectStore('images', { keyPath: 'id' });
        if (!db.objectStoreNames.contains('fs')) db.createObjectStore('fs', { keyPath: 'id' });     // folder handles {id, handle}
      };
      r.onsuccess = () => { r.result.onversionchange = () => { r.result.close(); dbp = null; }; res(r.result); };   // let a newer tab upgrade
      r.onerror = () => rej(r.error);
      r.onblocked = () => rej(new Error('IndexedDB blocked'));
    });
    return dbp;
  }
  const done = r => new Promise((res, rej) => { r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error); });
  async function run(store, mode, fn) {
    const db = await open();
    const t = db.transaction(store, mode);
    const out = fn(t.objectStore(store));
    await new Promise((res, rej) => { t.oncomplete = res; t.onerror = () => rej(t.error); t.onabort = () => rej(t.error); });
    return out instanceof IDBRequest ? out.result : out;
  }
  return {
    getAll: (store, range) => run(store, 'readonly', s => s.getAll(range)),
    get: (store, key) => run(store, 'readonly', s => s.get(key)),
    keys: store => run(store, 'readonly', s => s.getAllKeys()),
    put: (store, val) => run(store, 'readwrite', s => s.put(val)),
    del: (store, keyOrRange) => run(store, 'readwrite', s => s.delete(keyOrRange)),
    delMany: (store, keys) => run(store, 'readwrite', s => { for (const k of keys) s.delete(k); }),
    done,
  };
})();

/* ---------- Version history ----------
   Snapshots {docId, ts, content, kind}: 'open' (baseline when a doc is opened),
   'auto' (after a pause in typing; one per 5 minutes), 'big' (the text just before a
   large change), 'restore' (the text just before restoring an older version).
   Kept: everything from the last 24 h, then the latest per day for 30 days, max 50. */
const HIST_IDLE = 30000, HIST_GAP = 5 * 60e3, HIST_DAYS = 30, HIST_MAX = 50, HIST_BIG = 200;
const histRange = id => IDBKeyRange.bound([id, 0], [id, Infinity]);
const histLast = new Map();          // docId and whose work -> newest snapshot (or null), cached
// A page of the same name in another branch is another text: its snapshots are its own (`work`: none for your own draft).
const histWork = () => (FS && FS.id === HOME_WS.id ? workNow() : ''), histKey = (id, work) => id + '\0' + work;
let histTimer = 0, histTimerDoc = null;
async function histList(id, work = histWork()) {
  try { return (await IDB.getAll('history', histRange(id))).filter(r => (r.work || '') === work).sort((a, b) => b.ts - a.ts); } catch { return []; }
}
async function histLatest(id, work) {
  const key = histKey(id, work);
  if (!histLast.has(key)) histLast.set(key, (await histList(id, work))[0] || null);
  return histLast.get(key);
}
async function snapshot(id, content, kind) {
  const work = histWork();
  try {
    const last = await histLatest(id, work), now = Date.now();
    if (last && last.content === content) return;
    if (!content.trim() && (!last || kind === 'auto')) return;          // nothing worth keeping
    // Consecutive auto snapshots within HIST_GAP collapse into the newest one.
    if (kind === 'auto' && last && last.kind === 'auto' && now - last.ts < HIST_GAP) await IDB.del('history', [id, last.ts]);
    const rec = { docId: id, ts: now, content, kind, ...(work ? { work } : {}) };
    await IDB.put('history', rec);
    histLast.set(histKey(id, work), rec);
    await histPrune(id, work);
  } catch {}
}
async function histPrune(id, work) {
  const all = await histList(id, work), now = Date.now(), keep = [], seenDays = new Set(), drop = [];
  for (const r of all) {
    const age = now - r.ts, day = new Date(r.ts).toDateString();
    if (age > HIST_DAYS * 864e5) drop.push(r);
    else if (age <= 864e5) keep.push(r);
    else if (!seenDays.has(day)) { seenDays.add(day); keep.push(r); }
    else drop.push(r);
  }
  drop.push(...keep.slice(HIST_MAX));
  if (drop.length) await IDB.delMany('history', drop.map(r => [r.docId, r.ts]));
}
async function histRemove(ids) {
  for (const id of ids) { for (const k of [...histLast.keys()]) if (k.startsWith(id + '\0')) histLast.delete(k); try { await IDB.del('history', histRange(id)); } catch {} }
}
// Called on every edit with the text from before it.
function histOnChange(doc, before) {
  const after = doc.content;
  if (Math.abs(after.length - before.length) >= HIST_BIG || (before.length > 400 && after.length < before.length / 2)) snapshot(doc.id, before, 'big');
  clearTimeout(histTimer);
  histTimerDoc = doc;
  histTimer = setTimeout(histFlush, HIST_IDLE);
}
function histFlush() {
  clearTimeout(histTimer); histTimer = 0;
  const id = histTimerDoc && histTimerDoc.id; histTimerDoc = null;
  const d = id && docs.find(x => x.id === id);
  if (d && !d.deleted) snapshot(d.id, d.content, 'auto');
}

/* ---------- Line diff: Myers (diff.js) ---------- */
const lineDiff = diffLines;
function renderDiff(oldText, newText) {
  const d = lineDiff(oldText.split('\n'), newText.split('\n'));
  if (!d.some(x => x[0] !== '=')) return '<p class="hist-empty">This version is identical to the current text.</p>';
  const show = new Uint8Array(d.length), C = 3;
  d.forEach((x, i) => { if (x[0] !== '=') for (let k = Math.max(0, i - C); k <= Math.min(d.length - 1, i + C); k++) show[k] = 1; });
  let out = '', gap = 0;
  const flush = () => { if (gap) out += `<div class="gap">⋯ ${gap} unchanged ${gap === 1 ? 'line' : 'lines'}</div>`; gap = 0; };
  d.forEach(([op, t], i) => {
    if (!show[i]) { gap++; return; }
    flush();
    out += `<div${op === '+' ? ' class="add"' : op === '-' ? ' class="del"' : ''}>${esc(t) || ' '}</div>`;
  });
  flush();
  return '<p class="hist-legend"><span class="del">− only in this version</span> &nbsp; <span class="add">+ only in the current text</span></p><div class="diff">' + out + '</div>';
}

/* ---------- History dialog ---------- */
const histDlg = $('#histDialog');
let histItems = [], histSel = 0, histMode = 'diff', histDocId = null;
// Versions come from git (Q13): every commit that changed the page, following renames. A version's
// text is fetched when it is shown. The page's comments are no part of its versions: an older one is shown without
// them, and when it is restored those of now stay.
async function openHistory() {
  if (!active) return;
  flushSave(); histFlush();
  histDocId = active.id;
  histItems = [];
  if (standalone) {
    // No git: the snapshots this browser kept as you wrote (md-editor's history).
    await snapshot(active.id, active.content, 'auto');     // make sure "now" is in the list
    histItems = (await histList(active.id)).map(r => ({ ...r, content: withoutComments(r.content) })).filter((r, k, all) => r.content !== histNow(r.content) && !(k && all[k - 1].content === r.content));   // identical versions add nothing
  } else if (active._path) {
    try {
      const { versions } = await api('GET', '/api/site/history?path=' + encodeURIComponent(active._path));
      histItems = versions.map(v => ({ ...v, ts: v.at * 1000, content: null }));
      // With what somebody else had written where yours was kept (fsTogether): it may never have been a commit.
      const others = (await histList(active.id)).filter(r => r.kind === 'disk').map(r => ({ ...r, content: withoutComments(r.content) })).filter(r => r.content !== histNow(r.content));
      if (others.length) histItems = [...histItems, ...others].sort((a, b) => b.ts - a.ts);
    } catch (e) { toast('Could not read the history: ' + (e.message || e)); }
  }
  histSel = 0;
  $('#histDoc').textContent = titleOf(active);
  renderHistList(); renderHistView();
  if (!histDlg.open) histDlg.showModal();
  const first = $('#histList .hist-item'); if (first) first.focus();
}
// The page as it is now, to compare a version with. (Comments leave one line end before them, whatever there was.)
function histNow(was) {
  const t = active ? withoutComments(active.content) : '';
  return active && t !== active.content && t.trimEnd() === was.trimEnd() ? was : t;
}
const KIND_LABEL = { open: 'Opened', big: 'Before a large change', restore: 'Before restore', disk: standalone ? 'Changed on disk' : 'Written elsewhere' };
const wordsOf = t => (t.match(/[\p{L}\p{N}][\p{L}\p{N}'’_-]*/gu) || []).length;
function renderHistList() {
  if (!histItems.length) {
    $('#histList').innerHTML = `<li class="hist-empty">${standalone ? 'No earlier versions yet. Versions are saved in this browser as you write.'
      : active && active._path ? 'No versions yet. Edits become a version (a commit) automatically after a while, and when you publish.' : 'Not saved yet.'}</li>`;
    return;
  }
  $('#histList').innerHTML = histItems.map((r, i) => {
    const d = new Date(r.ts);
    const when = relTime(r.ts) + (Date.now() - r.ts >= 3600e3 && d.toDateString() !== new Date().toDateString() ? ' ' + d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '');
    if (!r.commit) {   // a snapshot kept in this browser
      const cur = histNow(r.content), delta = r.content.length - cur.length;
      const meta = r.content === cur ? 'Same as current' : `${wordsOf(r.content).toLocaleString()} words · ${delta === 0 ? 'same length' : (delta > 0 ? '+' : '−') + Math.abs(delta).toLocaleString() + ' chars vs now'}`;
      return `<li><button type="button" class="hist-item" role="option" data-i="${i}" aria-selected="${i === histSel}" title="${esc(d.toLocaleString())}">` +
        `<span class="hist-when">${esc(when)}${KIND_LABEL[r.kind] ? `<span class="hist-tag">${esc(KIND_LABEL[r.kind])}</span>` : ''}</span>` +
        `<span class="hist-meta">${esc(meta)}</span></button></li>`;
    }
    return `<li><button type="button" class="hist-item" role="option" data-i="${i}" aria-selected="${i === histSel}" title="${esc(d.toLocaleString() + ' (' + r.commit.slice(0, 10) + ')')}">` +
      `<span class="hist-when">${esc(when)}<span class="hist-tag">${esc(r.name)}</span></span>` +
      `<span class="hist-meta">${esc(r.message)}${r.path !== (active && active._path) ? ` <small>(${esc(r.path)})</small>` : ''}</span></button></li>`;
  }).join('');
}
function renderHistView() {
  const r = histItems[histSel], box = $('#histContent');
  $$('#histDialog [data-hv]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.hv === histMode)));
  $('#histRestore').disabled = $('#histCopy').disabled = !r || r.content == null;
  if (!r) { box.innerHTML = ''; return; }
  if (r.content == null) {
    box.innerHTML = '<p class="hist-empty">Loading this version…</p>';
    if (!r.loading) {
      r.loading = fetch(`/api/site/version?path=${encodeURIComponent(r.path)}&commit=${r.commit}`, { headers: { 'X-Docs-Editor': '1' }, credentials: 'same-origin' })
        .then(res => (res.ok ? res.text() : Promise.reject(new Error(`The server refused (${res.status})`))))
        .then(t => { r.content = withoutComments(t); }, e => { r.content = ''; toast('Could not read that version: ' + e.message); })
        .then(() => { if (histItems[histSel] === r) renderHistView(); });
    }
    return;
  }
  const cur = histNow(r.content);
  $('#histRestore').disabled = r.content === cur;
  if (histMode === 'diff') box.innerHTML = renderDiff(r.content, cur);
  else if (histMode === 'preview') { box.innerHTML = `<article class="md">${r.content.trim() ? MD.parse(r.content, { relImg: !!FS }).html : '<p class="empty-doc">This version is empty.</p>'}</article>`; resolveImages(box, docs.find(d => d.id === histDocId)); renderDiagrams(box, null); }
  else box.innerHTML = `<pre class="hist-src">${esc(r.content)}</pre>`;
  box.scrollTop = 0;
}
$('#histList').addEventListener('click', e => {
  const b = e.target.closest('.hist-item'); if (!b) return;
  histSel = +b.dataset.i;
  $$('#histList .hist-item').forEach(x => x.setAttribute('aria-selected', String(x === b)));
  renderHistView();
});
$('#histList').addEventListener('keydown', e => {
  if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp' && e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
  e.preventDefault();
  const its = $$('#histList .hist-item'), i = its.indexOf(document.activeElement);
  const n = its[Math.max(0, Math.min(its.length - 1, i + (e.key === 'ArrowDown' || e.key === 'ArrowRight' ? 1 : -1)))];
  if (n) { n.focus(); n.click(); }
});
$$('#histDialog [data-hv]').forEach(b => b.addEventListener('click', () => { histMode = b.dataset.hv; renderHistView(); }));
$('#histContent').addEventListener('click', e => {
  const a = e.target.closest('a[href^="#"]');
  if (!a) return;
  e.preventDefault();
  const box = $('#histContent'), id = decodeURIComponent(a.getAttribute('href').slice(1));
  const el = id && (box.querySelector('#' + CSS.escape(id)) || box.querySelector('#' + CSS.escape('h-' + id)));
  if (el) box.scrollTop += el.getBoundingClientRect().top - box.getBoundingClientRect().top - 16;
});
$('#histClose').addEventListener('click', () => histDlg.close());
$('#histCopy').addEventListener('click', () => {
  const r = histItems[histSel];
  if (r && navigator.clipboard) navigator.clipboard.writeText(r.content).then(() => toast('Version copied'), () => toast('Could not copy to the clipboard.'));
});
$('#histRestore').addEventListener('click', async () => {
  const r = histItems[histSel];
  if (!r || !active || active.id !== histDocId) return;
  await snapshot(active.id, active.content, 'restore');   // the current text stays recoverable
  histDlg.close();
  if (effView() === 'preview') setView(narrowMQ.matches ? 'edit' : 'split');
  edit(0, editor.value.length, hasComments(active) ? withCommentsOf(r.content, active.content) : r.content, 0, 0);           // one undo step in the editor too
  edScroll.scrollTop = 0;
  toast('Version restored. Undo or open history to go back.');
});


/* =====================================================================
   [[Links]] between documents: resolve by title, backlinks, autocomplete,
   and rewriting links when a document's title changes.
   ===================================================================== */
const RE_WIKI = /\[\[([^\[\]|\n]+?)(?:\|([^\[\]\n]+?))?\]\]/g;
// Newest live document with this title (case-insensitive).
function docByTitle(t) {
  const k = t.trim().toLowerCase();
  let best = null;
  for (const d of docs) if (!d.deleted && titleFull(d).toLowerCase() === k && (!best || d.updated > best.updated)) best = d;
  return best;
}
// Lower-case title -> document (newest wins, as docByTitle), for code that resolves many links at once.
function titleIndex() {
  const m = new Map();
  for (const d of docs) {
    if (d.deleted) continue;
    const k = titleFull(d).toLowerCase(), o = m.get(k);
    if (!o || d.updated > o.updated) m.set(k, d);
  }
  return m;
}
// [[link]] check for MD.parse: the document exists, and so does the heading when one is named.
const wikiIn = idx => (t, h) => { const d = idx.get(t.trim().toLowerCase()); return !!d && (!h || !!headingOf(d, h)); };
// A document's headings ({level, text, id, line}), parsed once per content.
const headCache = new Map();
function headsOf(doc) {
  if (doc === active) return headingsNow();
  const c = headCache.get(doc.id);
  if (c && c.content === doc.content) return c.heads;
  const heads = MD.parse(doc.content).headings;
  headCache.set(doc.id, { content: doc.content, heads });
  return heads;
}
// The heading a [[Doc#Heading]] names: its text (any case) or its slug.
function headingOf(doc, h) {
  const q = h.trim().toLowerCase(), sq = q.replace(/[^\p{L}\p{N}\s-]/gu, '').replace(/\s+/g, '-');
  const hs = headsOf(doc);
  return hs.find(x => x.text.toLowerCase() === q) || hs.find(x => x.id === q || x.id === sq) || null;
}
/* ---------- ![[Doc]] / ![[Doc#Heading]] embeds ----------
   MD.parse calls opts.embed(title, heading) for a paragraph that is only an embed; the result goes in
   <div class="embed">. The embedded document is parsed with the same options, so embeds nest, up to
   EMBED_DEPTH; `chain` holds the documents being shown, so one that embeds itself (directly or
   through others) gets a note instead. Embedded HTML loses data-line/data-ln (scroll sync and task
   toggles belong to the open document), heading ids and checkbox actions: it is read-only. */
const EMBED_DEPTH = 3, EMBEDS = 200;   // (the second: in one page, those in its embeds counted too)
function mdOpts(doc, idx = titleIndex(), chain = doc ? [doc.id] : [], count = { n: 0 }) {
  const wiki = wikiIn(idx);
  return { wiki, relImg: !!FS, embed: (t, h) => embedHtml(t, h, idx, chain, count) };
}
function embedHtml(t, h, idx, chain, count) {
  const d = idx.get(t.trim().toLowerCase());
  const head = (label, cls = '') => `<div class="embed-head"><a class="wikilink${cls}" href="#" data-wl="${esc(t)}"${h ? ` data-wh="${esc(h)}"` : ''}>${esc(label)}</a></div>`;
  const name = h ? `${t} › ${h}` : t;
  if (!d) return head(name, ' missing') + `<p class="embed-note">There is no document called “${esc(t)}” yet.</p>`;
  if (chain.includes(d.id)) return head(name) + `<p class="embed-note">Not shown here: this would embed a document inside itself.</p>`;
  if (chain.length > EMBED_DEPTH) return head(name) + `<p class="embed-note">Embedded too deeply to show here.</p>`;
  if (++count.n > EMBEDS) return head(name) + `<p class="embed-note">Not shown here: this page embeds too many documents.</p>`;
  let src = d.content;
  if (h) {
    const hd = headingOf(d, h);
    if (!hd) return head(name, ' missing') + `<p class="embed-note">“${esc(titleOf(d))}” has no heading “${esc(h)}”.</p>`;
    const hs = headsOf(d), lines = src.split('\n');
    const next = hs.find(x => x.line > hd.line && x.level <= hd.level);
    src = lines.slice(hd.line, next ? next.line : lines.length).join('\n');
  }
  const html = MD.parse(src, mdOpts(d, idx, [...chain, d.id], count)).html
    .replace(/ data-(?:line|ln)="[^"]*"/g, '')
    .replace(/ id="(?:h-|fn)[^"]*"/g, '')
    .replace(/<input type="checkbox"/g, '<input type="checkbox" disabled');
  return head(name) + `<div class="embed-body" data-embed="${esc(d.id)}">${html}</div>`;
}
const linkCache = new Map();
function linksOf(doc) {
  const c = linkCache.get(doc.id);
  if (c && c.content === doc.content) return c.links;
  const links = new Set();
  if (doc.content.includes('[[')) {
    const lines = doc.content.split('\n'), code = MD.codeLines(lines);
    const text = lines.filter((_, i) => !code[i]).join('\n').replace(/(`+)[^`\n][\s\S]*?\1/g, '');
    for (const m of text.matchAll(RE_WIKI)) { if (MD.isImgName(m[1])) continue; const w = MD.wikiTarget(m[1], m[1].includes('#') ? t => !!docByTitle(t) : null); if (w && w.title) links.add(w.title.toLowerCase()); }
  }
  linkCache.set(doc.id, { content: doc.content, links });
  return links;
}
// The repo paths a document links to with ordinary relative links ([text](../guide/setup.md)).
const pathLinkCache = new Map();
function pathLinksOf(doc) {
  const c = pathLinkCache.get(doc.id);
  if (c && c.content === doc.content && c.path === doc._path) return c.paths;
  const paths = new Set();
  if (doc.content.includes('](')) {
    const lines = doc.content.split('\n'), code = MD.codeLines(lines);
    const text = lines.filter((_, i) => !code[i]).join('\n').replace(/(`+)[^`\n][\s\S]*?\1/g, '');
    for (const m of text.matchAll(/\]\([ \t]*(?:<([^<>\n]*)>|([^\s<>()]+))/g)) { const p = linkTarget(doc, m[1] ?? m[2]); if (p) paths.add(p); }
  }
  pathLinkCache.set(doc.id, { content: doc.content, path: doc._path, paths });
  return paths;
}
// The paths that lead to a document: its own, and its folder's when it is that folder's page.
const pathsTo = d => (!d._path ? [] : /^(readme|index)\.md$/i.test(pBase(d._path)) && pDir(d._path) ? [d._path, pDir(d._path)] : [d._path]);
function backlinksHtml(doc) {
  const k = titleFull(doc).toLowerCase();
  const named = docByTitle(k) === doc, at = pathsTo(doc);   // another doc with the same title takes the [[links]]
  const from = sortedDocs().filter(d => d !== doc && ((named && linksOf(d).has(k)) || at.some(p => pathLinksOf(d).has(p))));
  if (!from.length) return '';
  return `<aside class="backlinks"><h4>Linked from</h4><ul>${from.map(d => `<li><button type="button" data-open="${esc(d.id)}">${esc(titleOf(d))}` +
    `${folderOf(d) ? `<small>${esc(folderPath(d.folder))}</small>` : ''}</button></li>`).join('')}</ul></aside>`;
}
// A link opens its document in a tab right after this one (bg: in the background, Ctrl/⌘-click or a
// middle click); following a link keeps a preview tab open.
async function followWiki(t, h, bg = false) {
  const d = t ? docByTitle(t) : active;
  if (active && d !== active) tabKeep(active.id);
  if (d && h) {
    if (d !== active) { openDoc(d.id, { tab: bg ? 'bg' : 'open' }); if (bg) return; }
    const hd = headingOf(d, h);
    if (hd) requestAnimationFrame(() => goToHeading(hd.id, hd.line)); else toast(`No heading “${h}” in this document.`);
    return;
  }
  if (d) { openDoc(d.id, { tab: bg ? 'bg' : 'open' }); return; }
  if (!await confirmDialog(`Create “${t}”?`, 'There is no document with this title yet. Create it in the same folder as this one?', 'Create', false)) return;
  newDoc(`# ${t}\n\n`, active ? folderOf(active) : null);
}

/* ---------- Title changes rewrite [[links]] in other documents ---------- */
let titleBase = null, titleTimer = 0;
// Point [[old]] links (any case, keeping a |label) in every document but `self` at `now`, unless another
// document still has the old title. Returns [{d, before, after}] for Undo; the caller saves.
function relinkTitle(old, now, self) {
  if (!old || old === 'Untitled' || /[\[\]|]/.test(now) || now === 'Untitled' || docByTitle(old)) return [];
  const re = new RegExp(String.raw`\[\[\s*` + reEscape(old) + String.raw`\s*((?:#[^\[\]|\n]*)?(?:\|[^\[\]\n]*)?)\]\]`, 'gi');
  const changed = [], ts = Date.now();
  for (const d of docs) {
    if (d === self || d.deleted || !d.content.includes('[[')) continue;
    const next = d.content.replace(re, (_, alias) => `[[${now}${alias || ''}]]`);
    if (next !== d.content) { changed.push({ d, before: d.content, after: next }); d.content = next; d.updated = ts; }
  }
  return changed;
}
// `content` with its title set to `name`: the front matter `title:` when there is one, else the text
// of the line computeTitle() takes the title from (a heading keeps its #s, a list item or quote its
// marker), else a new `# name` heading.
function retitle(content, name) {
  const lines = content.split('\n'), fm = MD.frontMatter(lines);
  for (let i = 1; i < fm; i++) {
    const m = /^title[ \t]*:(?:[ \t]+(.*))?$/.exec(lines[i]);
    if (!m) continue;
    let n = 1;
    if (/^[|>][+-]?\d*(\s+#.*)?$/.test((m[1] || '').trim())) while (i + n < fm && (/^\s/.test(lines[i + n]) || !lines[i + n].trim())) n++;   // a block scalar's lines
    const plain = /^[\p{L}\p{N}(][^:#]*$/u.test(name) && !/^(true|false|yes|no|null|on|off|~)$/i.test(name) && !/\s$/.test(name);
    lines.splice(i, n, 'title: ' + (plain ? name : JSON.stringify(name)));
    return lines.join('\n');
  }
  const code = MD.codeLines(lines);
  for (let i = fm + 1; i < lines.length; i++) {
    const raw = lines[i];
    if (code[i] || !raw.trim() || /^\s*([-*_=])(\s*\1){2,}\s*$/.test(raw) || /^\s*\[toc\]\s*$/i.test(raw) || /^\s*>\s*\[![a-z]+\]\s*$/i.test(raw)) continue;
    const pre = /^\s*(#{1,6}\s+|(?:>\s*)+|[-*+]\s+(\[[ xX]\]\s+)?|\d+[.)]\s+)?/.exec(raw)[0];
    const rest = raw.slice(pre.length);
    if (!stripInline(rest).trim()) continue;                // e.g. an empty list item: computeTitle() skips it too
    lines[i] = pre + name;
    return lines.join('\n');
  }
  lines.splice(fm + 1, 0, '# ' + name, ...(lines.slice(fm + 1).some(l => l.trim()) ? [''] : []));
  return lines.join('\n').replace(/\n+$/, '\n');
}
// Rename a document: inline in its sidebar row when that is on screen, else in a dialog.
function renameDoc(id) {
  const d = docs.find(x => x.id === id && !x.deleted);
  if (!d) return;
  if (!trashView && settings.sideTab === 'docs' && (narrowMQ.matches ? app.classList.contains('sb-open') : settings.sidebar)) {
    const li = docLi(id);
    if (li) { renameDocInline(d, li); return; }
  }
  promptDialog('Rename document', 'Title', 'Rename', [], titleFull(d)).then(v => { if (v != null) applyRename(d, v); });
}
function renameDocInline(d, li) {
  listRows = null;
  li.draggable = false;
  li.scrollIntoView({ block: 'nearest' });
  const row = document.createElement('div');
  row.className = 'folder-main renaming';
  row.style.paddingRight = '8px';
  row.innerHTML = svgIc('file', 'fic');
  const inp = document.createElement('input');
  inp.className = 'folder-rename'; inp.value = titleFull(d); inp.setAttribute('aria-label', 'Document title'); inp.maxLength = 200;
  row.append(inp);
  li.replaceChildren(row);
  inp.focus(); inp.select();
  let done = false;
  const finish = ok => {
    if (done) return; done = true;
    row.remove();
    if (ok) applyRename(d, inp.value);
    renderList();
    if (ok === false && d === active) editor.focus({ preventScroll: true });
  };
  inp.addEventListener('keydown', e => {
    e.stopPropagation();
    if (e.key === 'Enter') { e.preventDefault(); finish(true); }
    else if (e.key === 'Escape') { e.preventDefault(); finish(false); }
  });
  inp.addEventListener('blur', () => finish(true));
}
// Set a document's title (retitle()), point [[links]] at the new title and, in a folder workspace,
// rename its file to match. The open document changes through edit() (one undo step); the toast's
// Undo reverts all of it while nothing was edited since.
function applyRename(d, raw) {
  const name = String(raw).replace(/\s+/g, ' ').trim();
  if (!name || d.deleted) return;
  const old = titleFull(d), file0 = d.file, before = d.content;
  const fileFor = () => FS ? fsDocName(d) : undefined;
  if (name === old) { if (FS && d.file !== fileFor()) { d.file = fileFor(); saveDocsNow(); renderHeader(); } return; }
  setContent(d, retitle(d.content, name));
  const after = d.content;
  if (d === active) { clearTimeout(titleTimer); titleTimer = 0; titleBase = titleFull(d); }
  const changed = relinkTitle(old, titleFull(d), d);
  if (FS) d.file = fileFor();
  saveDocsNow(); renderList(); renderHeader();
  if (changed.length && active && active !== d) renderPreview();
  toast(`Renamed to “${titleOf(d)}”` + (changed.length ? ` · updated links in ${changed.length} ${changed.length === 1 ? 'document' : 'documents'}` : ''), {
    label: 'Undo', fn: () => {
      for (const c of changed) if (c.d.content === c.after) { c.d.content = c.before; c.d.updated = Date.now(); if (c.d === active) setContent(c.d, c.before); }
      if (d.content === after) { setContent(d, before); if (d === active) titleBase = titleFull(d); if (FS) d.file = file0; }
      saveDocsNow(); renderList(); renderHeader(); if (active) renderPreview();
    },
  });
}
// Replace a document's text: the open one through edit() over the changed span (one undo step, caret
// kept), another one directly.
function setContent(d, text) {
  if (d !== active) { d.content = text; d.updated = Date.now(); return; }
  const v = editor.value;
  if (v === text) return;
  let a = 0; while (a < v.length && a < text.length && v[a] === text[a]) a++;
  let b = 0; while (b < v.length - a && b < text.length - a && v[v.length - 1 - b] === text[text.length - 1 - b]) b++;
  const s0 = editor.selectionStart, s1 = editor.selectionEnd, delta = text.length - v.length;
  const map = x => x <= a ? x : x >= v.length - b ? x + delta : a + (text.length - a - b);
  edit(a, v.length - b, text.slice(a, text.length - b), map(s0), map(s1));
}
function checkRename() {
  clearTimeout(titleTimer); titleTimer = 0;
  if (!active || titleBase === null) return;
  const old = titleBase, now = titleFull(active);
  if (now === old) return;
  titleBase = now;
  if (!old || old === 'Untitled' || /[\[\]|]/.test(now) || now === 'Untitled') return;
  const changed = relinkTitle(old, now, active);
  if (!changed.length) return;
  saveDocsNow(); renderList(); renderPreview();
  toast(`Updated links in ${changed.length} ${changed.length === 1 ? 'document' : 'documents'}`, {
    label: 'Undo', fn: () => {
      for (const c of changed) if (c.d.content === c.after) { c.d.content = c.before; c.d.updated = Date.now(); }
      saveDocsNow(); renderList(); renderPreview();
    },
  });
}

/* ---------- What a screen reader is told of a list of suggestions ----------
   The keyboard stays in the field `el`, so the field says which entry is chosen, and a line that is only read out
   (#listSaid) how many there are, once typing pauses. */
const listSaid = $('#listSaid');
let listTold = '', listAt = '', listNo = 0, listSoon = 0, listKeys = false;
function listSay(text, wait = 700) {
  clearTimeout(listSoon);
  listSaid.textContent = '';                     // (so that the same words are read out again)
  listSoon = setTimeout(() => { listSaid.textContent = text; }, wait);
}
// The list `pop` is shown for `el`, or another entry of it is chosen.
function listShown(el, pop) {
  const all = $$('[role="option"]', pop), at = all.find(b => b.getAttribute('aria-selected') === 'true');
  const name = at ? at.getAttribute('aria-label') || at.textContent : '';
  if (name !== listAt) { listAt = name; listNo++; }      // (another entry has another id, or it isn't read out)
  all.forEach((b, i) => { b.id = pop.id + listNo + '-' + i; });
  el.setAttribute('aria-controls', pop.id);
  if (at) el.setAttribute('aria-activedescendant', at.id);
  const now = pop.id + all.length;
  if (now === listTold) return;
  listTold = now;
  listSay((all.length === 1 ? '1 suggestion' : all.length + ' suggestions') + (listKeys ? '' : '. Up and Down to choose, Tab or Enter to take one, Escape to close.'));
  listKeys = true;
}
function listGone(el, pop) {
  if (el.getAttribute('aria-controls') !== pop.id) return;
  el.removeAttribute('aria-controls'); el.removeAttribute('aria-activedescendant');
  listTold = listAt = ''; clearTimeout(listSoon); listSaid.textContent = '';
}
const listName = (t, hint) => esc(hint ? t + ', ' + hint : t);      // (an entry's two parts, read one after the other)

/* ---------- Autocomplete after typing [[ ---------- */
const wlPop = document.createElement('div');
wlPop.className = 'wl-pop'; wlPop.id = 'linkPop'; wlPop.setAttribute('role', 'listbox'); wlPop.setAttribute('aria-label', 'Pages and headings'); wlPop.hidden = true;
editorPane.append(wlPop);
let wlState = null;
function caretXY(pos) { return posXY(editor.value, pos, true); }
function wlClose() { if (wlState) { wlState = null; wlPop.hidden = true; listGone(editor, wlPop); } }
function wlUpdate() {
  if (!active || document.activeElement !== editor || editor.selectionStart !== editor.selectionEnd) return wlClose();
  const v = editor.value, s = editor.selectionStart, ls = v.lastIndexOf('\n', s - 1) + 1;
  const m = v.slice(ls, s).match(/\[\[([^\[\]|\n]*)$/);
  if (!m) return wlClose();
  const ln = lineOf(v, s);                       // not in code (a diagram's [[subroutine]])
  if (MD.fences(srcLines(v)).some(f => ln > f.a && ln <= f.b)) return wlClose();
  const f = wlFind(m[1]);
  if (!f) return wlClose();
  wlShow({ start: s - f.back, items: f.items, sel: wlState && wlState.q === f.q ? Math.min(wlState.sel, f.items.length - 1) : 0, q: f.q }, f.hl);
}
// The documents or headings for what is typed after [[: {items, q, hl: what to mark in them, back: the length it replaces}, or null.
function wlFind(typed) {
  // After "#": the headings of that document ([[#…]]: this one).
  const hash = typed.indexOf('#');
  if (hash >= 0 && !docByTitle(typed.trim())) {
    const t = typed.slice(0, hash).trim(), d = t ? docByTitle(t) : active, hq = typed.slice(hash + 1).trim().toLowerCase();
    if (!d) return null;
    const items = headsOf(d).filter(h => !hq || h.text.toLowerCase().includes(hq))
      .sort((a, b) => b.text.toLowerCase().startsWith(hq) - a.text.toLowerCase().startsWith(hq)).slice(0, 8)
      .map(h => ({ t: h.text, head: true, level: h.level, id: h.id, d }));
    return items.length ? { items, q: '#' + hq, hl: hq, back: typed.length - hash - 1 } : null;
  }
  const q = typed.trim().toLowerCase();
  const tf = templatesFolder();
  const items = liveDocs().filter(d => d !== active && !isTemplate(d, tf)).map(d => ({ d, t: titleFull(d) }))
    .filter(x => !q || x.t.toLowerCase().includes(q))
    .sort((a, b) => (b.t.toLowerCase().startsWith(q) - a.t.toLowerCase().startsWith(q)) || (b.d.updated - a.d.updated))
    .slice(0, 8);
  const exact = items.some(x => x.t.toLowerCase() === q);
  if (q && !exact) items.push({ t: typed.trim(), isNew: true });
  return items.length ? { items, q, hl: q, back: typed.length } : null;
}
function wlHtml(items, sel, q) {
  const hi = t => { const i = q ? t.toLowerCase().indexOf(q) : -1; return i < 0 ? esc(t) : esc(t.slice(0, i)) + `<mark>${esc(t.slice(i, i + q.length))}</mark>` + esc(t.slice(i + q.length)); };
  return items.map((x, i) => `<button type="button" class="wl-item${x.isNew ? ' wl-new' : ''}" role="option" data-i="${i}" aria-selected="${i === sel}" aria-label="${x.isNew ? listName(`Link to new “${x.t}”`, 'creates it when you follow the link') : listName(x.t, x.head ? 'heading level ' + x.level : folderOf(x.d) ? folderPath(x.d.folder) : '')}" tabindex="-1">` +
    (x.isNew ? `Link to new “${esc(x.t)}”<small>Creates it when you follow the link</small>` : x.head ? '<span class="wl-h">' + '#'.repeat(x.level) + '</span> ' + hi(x.t) : hi(x.t) + (folderOf(x.d) ? `<small>${esc(folderPath(x.d.folder))}</small>` : '')) + '</button>').join('');
}
function wlShow(st, q) {
  wlState = st;
  wlPop.innerHTML = wlHtml(st.items, st.sel, q);
  wlPop.hidden = false;
  const { x, y } = caretXY(wlState.start - 2), lh = parseFloat(getComputedStyle(editor).lineHeight) || 25;
  const top = y - edScroll.scrollTop + lh + 4, h = wlPop.offsetHeight, w = wlPop.offsetWidth;
  wlPop.style.left = Math.max(8, Math.min(x, editorPane.clientWidth - w - 8)) + 'px';
  wlPop.style.top = (top + h > editorPane.clientHeight - 8 ? Math.max(8, top - h - lh - 8) : top) + 'px';
  listShown(editor, wlPop);
}
// A picked document or heading becomes a standard relative link, [Title](../guide/setup.md#install),
// which any Markdown viewer and git host follows. A page that doesn't exist yet stays a [[link]].
function wlAccept(i) {
  const it = wlState && wlState.items[i];
  if (!it) return;
  const v = editor.value, s = editor.selectionStart;
  const end = v.slice(s, s + 2) === ']]' ? s + 2 : s;
  const start = wlState.start;
  wlClose();
  const open = v.lastIndexOf('[[', start), md = open >= 0 && wlLink(it);
  if (md) edit(open, end, md); else edit(start, end, it.t + ']]');
}
function wlLink(it) {
  if (!FS || !it.d || it.isNew || (it.d !== active && !it.d._path)) return null;
  const to = it.d === active ? '' : relLink(docDir(active), it.d._path), label = it.head ? it.t : titleFull(it.d);
  return `[${label.replace(/([\[\]\\])/g, '\\$1')}](${to}${it.head ? '#' + it.id : ''})`;
}
function wlKey(e) {
  if (!wlState) return false;
  const n = wlState.items.length;
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    wlState.sel = (wlState.sel + (e.key === 'ArrowDown' ? 1 : -1) + n) % n;
    $$('.wl-item', wlPop).forEach((b, i) => b.setAttribute('aria-selected', String(i === wlState.sel)));
    listShown(editor, wlPop);
    return true;
  }
  if (e.key === 'Enter' || e.key === 'Tab') { wlAccept(wlState.sel); return true; }
  if (e.key === 'Escape') { wlClose(); return true; }
  return false;
}
wlPop.addEventListener('mousedown', e => e.preventDefault());
wlPop.addEventListener('click', e => { const b = e.target.closest('.wl-item'); if (b) wlAccept(+b.dataset.i); });
editor.addEventListener('blur', () => setTimeout(() => { if (document.activeElement !== editor) wlClose(); }, 0));
edScroll.addEventListener('scroll', wlClose, { passive: true });
editor.addEventListener('pointerdown', wlClose);
editor.addEventListener('keyup', e => { if (wlState && /^(ArrowLeft|ArrowRight|Home|End)$/.test(e.key)) wlUpdate(); });

/* ---------- Suggestions inside a ```mermaid block ----------
   Opens by itself while a word is typed, on a symbol that starts something (a node shape after an id,
   @{, a quote, %%, a style value after ':' …), or with Ctrl+Space (⌥Space on a Mac; Alt+Esc) anywhere in the block.
   What it offers depends on the diagram type and on what comes before the caret on the line (mcItems()),
   and covers what the diagram parsers read: types, keywords (block keywords insert their closing
   end / }), directions, line types, node shapes and @{ shape: … }, participant types, note positions,
   cardinalities, member and attribute types, multiplicities, style properties and their values, line
   styles (interpolate, curve:), click / link targets, accTitle / accDescr, comments and %%{init}%%, the
   diagram's front matter, label markup, and the names already used in the diagram (tokens the
   highlighter calls 'fn') and its classDef names. Tab or Enter accepts (Shift+Enter: a plain new line). */
const mcPop = document.createElement('div');
mcPop.className = 'wl-pop mc-pop'; mcPop.id = 'mcPop'; mcPop.setAttribute('role', 'listbox'); mcPop.setAttribute('aria-label', 'Suggestions'); mcPop.hidden = true;
editorPane.append(mcPop);
let mc = null, mcBusy = false;      // {start, caret, items, sel, nav}; mcBusy while inserting a choice
let mcF = mainField;                // the field they are for
function mcUse(f) {
  if (f === mcF) return;
  mcClose(); mcF = f;
  mcPop.style.maxHeight = '';
  f.host.append(mcPop);
}
const MCS = MM.SYNTAX;
const MC_TYPES = ['flowchart', 'graph', 'sequenceDiagram', 'stateDiagram-v2', 'stateDiagram', 'classDiagram', 'erDiagram', 'pie'];
const MC_TYPE_HINT = { graph: 'diagram (= flowchart)', stateDiagram: 'diagram (older name)' };
const MC_DIRS = ['TB', 'TD', 'BT', 'LR', 'RL'];
const MC_DIR_HINT = { TB: 'top to bottom', TD: 'top down', BT: 'bottom to top', LR: 'left to right', RL: 'right to left' };
const MC_PROP_HINT = { fill: 'fill colour', stroke: 'line colour', 'stroke-width': 'line width', 'stroke-dasharray': 'dashed line', opacity: 'see-through',
  'fill-opacity': 'see-through fill', 'stroke-opacity': 'see-through line', color: 'text colour', 'font-weight': 'bold text', 'font-style': 'italic text' };
// Colours: a colour in a diagram is fixed, so the suggestions offer only kinds that read on the light and
// the dark themes: tints (about 15% opaque, they shade whatever is behind them and the text keeps the
// theme's colour) for fills and regions, mid tones for lines, and solid fills that set white text.
// [name, r g b, mid tone (lines, tint base), solid fill, solid border]. Tints in style / classDef are
// 8-digit hex: Mermaid splits a style at commas, so rgba() works only in rect and box.
const MC_HUES = [['blue', '59, 130, 246', '#3b82f6', '#2563eb', '#1d4ed8'], ['green', '34, 197, 94', '#22c55e', '#16a34a', '#15803d'],
  ['amber', '245, 158, 11', '#f59e0b', '#d97706', '#b45309'], ['red', '239, 68, 68', '#ef4444', '#dc2626', '#b91c1c'],
  ['purple', '168, 85, 247', '#a855f7', '#9333ea', '#7e22ce'], ['teal', '20, 184, 166', '#14b8a6', '#0d9488', '#0f766e'],
  ['pink', '236, 72, 153', '#ec4899', '#db2777', '#be185d'], ['gray', '100, 116, 139', '#64748b', '#475569', '#334155']];
const MC_TINT = '26';     // hex alpha of a tint (0x26 ≈ 15%)
const mcRegion = a => MC_HUES.map(([n, rgb]) => ({ t: `rgba(${rgb}, ${a})`, hint: n + ' region', key: n, sw: true }));
// Values after fill: / stroke: / color: (back: a '#' typed before the word).
const mcColorItems = (p, back) => {
  const it = (t, hint, key) => ({ t, hint, key, sw: true, back });
  if (p === 'fill') return [...MC_HUES.map(([n, , mid]) => it(mid + MC_TINT, n + ' tint', n)), ...MC_HUES.map(([n, , , solid]) => it(solid, n + ' solid (set color:#fff)', n))];
  if (p === 'color') return [it('#fff', 'white, on solid fills', 'white'), ...MC_HUES.map(([n, , mid]) => it(mid, n, n))];
  return MC_HUES.map(([n, , mid]) => it(mid, n, n));
};
// Whole styles after style X / classDef name (and a line colour for linkStyle).
const mcStyleItems = link => link
  ? MC_HUES.map(([n, , mid]) => ({ t: `stroke:${mid},stroke-width:2px`, hint: n + ' line', key: n, sw: [mid, mid] }))
  : [...MC_HUES.map(([n, , mid]) => ({ t: `fill:${mid}${MC_TINT},stroke:${mid}`, hint: n + ' tint', key: n, sw: [mid + MC_TINT, mid] })),
    ...MC_HUES.map(([n, , , solid, bd]) => ({ t: `fill:${solid},stroke:${bd},color:#fff`, hint: n + ' solid', key: n, sw: [solid, bd] }))];
const MC_OPAC = ['0.25', '0.5', '0.75', '1'];
const MC_VALUES = { 'stroke-width': ['1px', '2px', '3px', '4px'], 'stroke-dasharray': ['5 5', '3 3', '10 5', '2 4'], 'font-weight': ['bold', 'normal', '600'],
  'font-style': ['italic', 'normal'], opacity: MC_OPAC, 'fill-opacity': MC_OPAC, 'stroke-opacity': MC_OPAC };
// Line styles: what curve: / interpolate take here (every other Mermaid curve draws like basis).
const MC_CURVES = [['basis', 'smooth curves'], ['step', 'right angles'], ['stepBefore', 'right angles'], ['stepAfter', 'right angles']];
// Node shapes: MM's shape names → what they look like, in the order offered.
const MC_SHAPE_HINT = { rect: 'rectangle', round: 'rounded', stadium: 'stadium (pill)', subroutine: 'subroutine', cyl: 'database (cylinder)', circle: 'circle',
  dcircle: 'double circle', diamond: 'diamond (decision)', hex: 'hexagon', 'lean-r': 'parallelogram', 'lean-l': 'parallelogram, other way',
  'trap-b': 'trapezoid', 'trap-t': 'trapezoid, upside down', odd: 'flag' };
const MC_SHAPE_ORDER = Object.keys(MC_SHAPE_HINT);
const MC_SHAPE_MAIN = ['rect', 'rounded', 'stadium', 'subroutine', 'cyl', 'circle', 'dbl-circ', 'diamond', 'hex', 'lean-r', 'lean-l', 'trap-b', 'trap-t', 'odd'];
const MC_CLASS_TYPES = ['String', 'int', 'long', 'double', 'float', 'bool', 'boolean', 'char', 'void', 'Date', 'Object', 'List~T~', 'Set~T~'];
const MC_ER_TYPES = ['string', 'int', 'bigint', 'float', 'decimal', 'boolean', 'date', 'datetime', 'timestamp', 'varchar(255)', 'text', 'uuid', 'json', 'blob'];
const MC_MULT = [['"1"', 'exactly one'], ['"0..1"', 'zero or one'], ['"1..*"', 'one or more'], ['"*"', 'many'], ['"0..*"', 'zero or more'], ['"n"', 'n']];
const MC_KW = {
  flow: ['subgraph', 'end', 'direction', 'classDef', 'class', 'style', 'linkStyle', 'click'],
  seq: ['participant', 'actor', 'create', 'destroy', 'activate', 'deactivate', 'autonumber', 'Note', 'loop', 'alt', 'else', 'opt', 'par', 'and', 'critical',
    'option', 'break', 'rect', 'box', 'end', 'title', 'link', 'links'],
  state: ['state', 'note', 'direction', 'classDef', 'class', 'style', 'hide empty description'],
  class: ['class', 'namespace', 'note', 'direction', 'classDef', 'cssClass', 'style', 'click', 'link'],
  er: ['direction', 'classDef', 'class', 'style'],
  pie: ['title', 'showData'],
};
const MC_KW_HINT = { subgraph: 'group … end', end: 'close the block', direction: 'layout direction', classDef: 'define a style', class: 'apply a style',
  style: 'style one item', linkStyle: 'style links', click: 'link a node', participant: 'declare', actor: 'declare (figure)', create: 'appears later',
  destroy: 'ends its lifeline', activate: 'activation bar', deactivate: 'end activation', autonumber: 'number the messages', Note: 'note', note: 'note',
  loop: 'repeat … end', alt: 'if … else … end', else: 'otherwise', opt: 'optional … end', par: 'parallel … and … end', and: 'parallel branch',
  critical: 'critical … option … end', option: 'other outcome', break: 'stop … end', rect: 'shaded region … end', box: 'group participants … end',
  title: 'title', link: 'link on a participant', links: 'several links', state: 'declare a state', 'hide empty description': 'no box for plain states',
  namespace: 'group classes { }', cssClass: 'apply a style', showData: 'show the values' };
const MC_KW_HINT_IN = { class: { class: 'declare a class', click: 'link a class', link: 'link a class' } };
// Keywords that insert a whole block: its lines (later ones become their own branch), the closing line,
// and what to select in the first line (otherwise the caret goes into the body).
const MC_BLK = {
  subgraph: { blk: ['subgraph id [Title]'], sel: [9, 19], close: 'end' },
  loop: { blk: ['loop condition'], sel: [5, 14], close: 'end' },
  opt: { blk: ['opt condition'], sel: [4, 13], close: 'end' },
  break: { blk: ['break condition'], sel: [6, 15], close: 'end' },
  alt: { blk: ['alt condition', 'else otherwise'], sel: [4, 13], close: 'end' },
  par: { blk: ['par first', 'and second'], sel: [4, 9], close: 'end' },
  critical: { blk: ['critical action', 'option failure'], sel: [9, 15], close: 'end' },
  rect: { blk: ['rect rgba(59, 130, 246, 0.14)'], sel: [5, 29], close: 'end' },
  box: { blk: ['box Title'], sel: [4, 9], close: 'end' },
  namespace: { blk: ['namespace Name {'], sel: [10, 14], close: '}' },
};
const MC_ARGS = new Set(['subgraph', 'direction', 'classDef', 'class', 'style', 'linkStyle', 'click', 'participant', 'actor', 'create', 'destroy', 'activate', 'deactivate',
  'Note', 'note', 'loop', 'alt', 'else', 'opt', 'par', 'and', 'critical', 'option', 'break', 'rect', 'box', 'title', 'state', 'namespace', 'cssClass', 'link', 'links', 'flowchart', 'graph', 'pie']);
// Line types per diagram: [text, description, selection to make inside it after inserting].
const MC_ARROWS = {
  flow: [['-->', 'arrow'], ['---', 'line'], ['-.->', 'dotted arrow'], ['-.-', 'dotted line'], ['==>', 'thick arrow'], ['===', 'thick line'],
    ['~~~', 'invisible link'], ['--o', 'circle end'], ['--x', 'cross end'], ['o--o', 'circles at both ends'], ['x--x', 'crosses at both ends'],
    ['<-->', 'arrows at both ends'], ['<-.->', 'dotted, both ends'], ['<==>', 'thick, both ends'],
    ['-->|text|', 'arrow with a label', [4, 8]], ['-- text -->', 'arrow with a label', [3, 7]],
    ['--->', 'longer arrow (one rank more)'], ['---->', 'longer arrow (two ranks more)'], ['-..->', 'longer dotted arrow'], ['===>', 'longer thick arrow']],
  seq: [['->>', 'message (solid arrow)'], ['-->>', 'reply (dotted arrow)'], ['->', 'solid line, no head'], ['-->', 'dotted line, no head'],
    ['-x', 'solid, cross end'], ['--x', 'dotted, cross end'], ['-)', 'solid, async (open arrow)'], ['--)', 'dotted, async (open arrow)'],
    ['<<->>', 'solid, both ways'], ['<<-->>', 'dotted, both ways'], ['->>+', 'message, activates the receiver'], ['-->>-', 'reply, deactivates the sender']],
  state: [['-->', 'transition']],
  class: [['<|--', 'inheritance'], ['--|>', 'inheritance'], ['*--', 'composition'], ['--*', 'composition'], ['o--', 'aggregation'], ['--o', 'aggregation'],
    ['-->', 'association'], ['<--', 'association'], ['--', 'link (solid)'], ['..>', 'dependency'], ['<..', 'dependency'], ['..|>', 'realization'], ['<|..', 'realization'],
    ['..', 'link (dashed)'], ['<|--|>', 'inheritance, both ways'], ['<-->', 'association, both ways'], ['()--', 'lollipop interface'], ['--()', 'lollipop interface']],
  er: [['|o--o|', 'zero or one to zero or one'], ['|o--||', 'zero or one to exactly one'], ['|o--o{', 'zero or one to zero or more'], ['|o--|{', 'zero or one to one or more'],
    ['||--o|', 'exactly one to zero or one'], ['||--||', 'exactly one to exactly one'], ['||--o{', 'exactly one to zero or more'], ['||--|{', 'exactly one to one or more'],
    ['}o--o|', 'zero or more to zero or one'], ['}o--||', 'zero or more to exactly one'], ['}o--o{', 'zero or more to zero or more'], ['}o--|{', 'zero or more to one or more'],
    ['}|--o|', 'one or more to zero or one'], ['}|--||', 'one or more to exactly one'], ['}|--o{', 'one or more to zero or more'], ['}|--|{', 'one or more to one or more'],
    ['|o..o|', 'zero or one to zero or one, dashed'], ['|o..||', 'zero or one to exactly one, dashed'], ['|o..o{', 'zero or one to zero or more, dashed'], ['|o..|{', 'zero or one to one or more, dashed'],
    ['||..o|', 'exactly one to zero or one, dashed'], ['||..||', 'exactly one to exactly one, dashed'], ['||..o{', 'exactly one to zero or more, dashed'], ['||..|{', 'exactly one to one or more, dashed'],
    ['}o..o|', 'zero or more to zero or one, dashed'], ['}o..||', 'zero or more to exactly one, dashed'], ['}o..o{', 'zero or more to zero or more, dashed'], ['}o..|{', 'zero or more to one or more, dashed'],
    ['}|..o|', 'one or more to zero or one, dashed'], ['}|..||', 'one or more to exactly one, dashed'], ['}|..o{', 'one or more to zero or more, dashed'], ['}|..|{', 'one or more to one or more, dashed']],
};
const MC_ER_CARDS = ['zero or one', 'zero or more', 'one or more', 'only one'];
const MC_ER_CARD = String.raw`(?:one or zero|zero or one|one or more|one or many|many\(1\)|1\+|zero or more|zero or many|many\(0\)|0\+|only one|1)`;   // = MM's ER_WORD
// The caret's diagram: block, the line's context, the text before the word being typed, that word.
function mcContext() {
  const el = mcF.el, text = el.value, pos = el.selectionStart;
  if (el.selectionEnd !== pos) return null;
  const line = lineOf(text, pos);
  const f = mcF.diagram ? { a: -1, b: srcLines(text).length - 1, open: true } : mfScan(text).find(x => line > x.a && (x.open ? line <= x.b : line < x.b));
  if (!f) return null;
  const lines = srcLines(text);
  let ctx = 'pre';
  for (let i = f.a + 1; i < line; i++) ctx = MD.mmNext(ctx, lines[i]);
  const ls = text.lastIndexOf('\n', pos - 1) + 1, head = text.slice(ls, pos);
  const word = /[\p{L}\p{N}_][\p{L}\p{N}_-]*$/u.exec(head)?.[0] || '';
  // A line type being typed (-, -., ==, |o, <|, x-…): starts with a symbol, or with o/x after a space.
  const ap = /(?:(?<=\s)[ox](?=[-.=])|[-=.<~|*}(])[-=.<>~|*}{()+ox]*$/.exec(head)?.[0] || '';
  return { f, lines, line, ctx, kind: ctx.split('.')[0], before: head.slice(0, head.length - word.length), word, start: pos - word.length,
    ap, pre: head.slice(0, head.length - ap.length), apStart: pos - ap.length };
}
// Names used in the diagram (ids, participants, classes, states, entities), and its classDef names.
function mcNames(c) {
  const names = new Set(), classes = new Set();
  let ctx = 'pre';
  for (let i = c.f.a + 1; i <= (c.f.open ? c.f.b : c.f.b - 1); i++) {
    const l = i === c.line ? c.lines[i].slice(0, c.start - (mcF.el.value.lastIndexOf('\n', c.start - 1) + 1)) : c.lines[i];
    for (const [cls, t] of MD.mmTokens(l, ctx)) if (cls === 'fn') names.add(t.trim());
    const d = /^\s*(?:classDef|cssClass\s+"[^"]*")\s+([\w,-]+)/.exec(l);
    if (d) d[1].split(',').forEach(x => x && classes.add(x));
    ctx = MD.mmNext(ctx, c.lines[i]);
  }
  names.delete('');
  return { names: [...names], classes: [...classes] };
}
// The line types that fit after `pre` (the line up to the line type), or null when no link can start there.
const MC_SPOT = {
  flow: /[\p{L}\p{N}_\])}]\s*$/u,
  seq: /^\s*[^\s:]+\s*$/u,
  state: /^\s*(?:\[\*\]|[\p{L}\p{N}_]\S*)\s*$/u,
  class: /^\s*[\p{L}\p{N}_][^\s"]*(?:\s*"[^"]*")?\s*$/u,
  er: /^\s*[\p{L}\p{N}_]\S*\s*$/u,
};
function mcArrows(c, pre) {
  const k = c.kind;
  if (k === 'state' && !pre.trim()) return [{ t: '--', hint: 'concurrent region separator', sp: false }];
  const first = /^\s*([\w-]+)/.exec(pre)?.[1];
  if (!MC_SPOT[k] || /^\s*%%/.test(pre) || (first && MC_KW[k].some(w => w.toLowerCase() === first.toLowerCase()))) return null;
  const p = pre.replace(/"[^"]*"/g, k === 'class' ? '""' : 'x').replace(/:::[\w-]+/g, '');
  // After a `:` comes a label (a message, description or relation label); in a flowchart a `:` is only
  // ever inside a node's text or a |label|, which the depth check below handles.
  if ((k !== 'flow' && p.includes(':')) || !MC_SPOT[k].test(p)) return null;
  if (k === 'flow') {                                // not inside a node's text or a |label|
    let depth = 0;
    for (const ch of p) depth += '[({'.includes(ch) ? 1 : ')]}'.includes(ch) ? -1 : 0;
    if (depth > 0 || (p.split('|').length - 1) % 2) return null;
  }
  const sp = /\s$/.test(pre);
  return MC_ARROWS[k].map(([t, hint, sel]) => ({ t, hint, sp, chain: !sel, sel, arrow: true }));
}
// Blocks: what opens one on a line, and whether a line closes one, per diagram kind.
function mcOpener(k, l) {
  if (/^\s*%%/.test(l)) return null;
  if (k === 'flow') return /^\s*subgraph(?![\w-])/.test(l) ? 'subgraph' : null;
  if (k === 'seq') return /^\s*(loop|alt|opt|par|critical|break|rect|box)\b/i.exec(l)?.[1].toLowerCase() || null;
  return /\{\s*$/.test(l) && !l.includes('}') ? '{' : null;
}
const mcCloses = (k, l) => (k === 'flow' || k === 'seq' ? /^\s*end\s*;?\s*$/i.test(l) : /^\s*\}\s*;?\s*$/.test(l));
// The blocks open at the caret's line, innermost last.
function mcStack(c) {
  const st = [];
  let ctx = 'pre';
  for (let i = c.f.a + 1; i < c.line; i++) {
    const l = c.lines[i];
    if (ctx !== 'pre' && ctx !== 'yaml' && ctx !== 'state.note') { const o = mcOpener(c.kind, l); if (o) st.push(o); else if (mcCloses(c.kind, l)) st.pop(); }
    ctx = MD.mmNext(ctx, l);
  }
  return st;
}
// Blocks open at the caret minus the closing lines below that have no block of their own: positive,
// some block still needs its end; negative, a closing line below waits for a block (so a new block
// must not add one).
function mcOpenCount(c) {
  let d = 0, u = 0;
  for (let i = c.line + 1; i <= (c.f.open ? c.f.b : c.f.b - 1); i++) {
    const l = c.lines[i];
    if (mcOpener(c.kind, l)) d++;
    else if (mcCloses(c.kind, l)) { if (d) d--; else u++; }
  }
  return mcStack(c).length - u;
}
// The config section a diagram's curve goes under (front matter, %%{init}%%): from its header line.
function mcCurveKey(c) {
  if (c.kind !== 'pre' && c.kind !== 'yaml') return { flow: 'flowchart', state: 'state', class: 'class', er: 'er' }[c.kind] || null;
  for (let i = c.line; i <= (c.f.open ? c.f.b : c.f.b - 1); i++) {
    const m = /^\s*(flowchart|graph|stateDiagram-v2|stateDiagram|classDiagram|erDiagram|sequenceDiagram|pie)\b/.exec(c.lines[i]);
    if (m) return MCS.curveKey[m[1]] || (m[1] === 'classDiagram' ? 'class' : null);
  }
  return 'flowchart';
}
// A flowchart's links in the order linkStyle counts them (A & B --> C is two), each with its line.
function mcLinks(c) {
  const out = [];
  let ctx = 'pre';
  for (let i = c.f.a + 1; i <= (c.f.open ? c.f.b : c.f.b - 1) && out.length < 60; i++) {
    const l = c.lines[i];
    if (ctx === 'flow' && !/^\s*(?:%%|subgraph\b|classDef\b|class\b|style\b|linkStyle\b|click\b|direction\b)/.test(l)) {
      const segs = [0];
      let prev = [];
      for (const [cls, t] of MD.mmTokens(l, ctx)) {
        if (!t.trim()) continue;
        if (cls === 'tag' && !(prev[0] === 'str' && prev[1] === 'tag')) segs.push(0);   // A -- text --> B: one link
        else if (cls === 'fn') segs[segs.length - 1]++;
        prev = [cls, prev[0]];
      }
      for (let j = 1; j < segs.length; j++) for (let n = Math.max(1, segs[j - 1]) * Math.max(1, segs[j]); n-- > 0;) out.push(l.trim());
    }
    ctx = MD.mmNext(ctx, l);
  }
  return out;
}
// Whether the text before the caret ends inside a label (node text, |label|, a quote, text after a ':').
function mcInLabel(k, p) {
  if (((p.match(/"/g) || []).length % 2) === 1) return true;
  p = p.replace(/"[^"]*"/g, '""');
  if (k === 'flow') {
    let depth = 0;
    for (const ch of p) depth += '[({'.includes(ch) ? 1 : ')]}'.includes(ch) ? -1 : 0;
    return depth > 0 || (p.split('|').length - 1) % 2 === 1;
  }
  if (k === 'class') return /(?:--|\.\.)[^:]*:/.test(p);
  return k !== 'pie' && p.includes(':');
}
// The flowchart shape opener being typed right after a node id (A[  A((  A[/  A@{), or null.
function mcShapeSpot(c) {
  const h = c.before;
  for (let n = 3; n >= 1; n--) {
    const s = h.slice(-n), pre = h.slice(0, -n);
    if (s.length < n || !/[\p{L}\p{N}_]$/u.test(pre)) continue;
    if (!(s === '@' || s === '@{' || MCS.shapes.some(([o]) => o.startsWith(s)))) continue;
    const first = /^\s*([\w-]+)/.exec(pre)?.[1];
    if (first && MC_KW.flow.some(w => w.toLowerCase() === first.toLowerCase()) && first !== 'end') return null;
    if (mcInLabel('flow', pre.replace(/[\p{L}\p{N}_.-]+$/u, ''))) return null;
    return s;
  }
  return null;
}
const mcBlock = (t, hint, o) => ({ t, hint, ...o });
// What fits at the caret: [{t: text shown (and inserted unless ins), hint, sp: add a space after, ins,
// sel: [a, b] within the insert (selected after), back (typed text before the word it replaces), blk
// (block lines) + close, chain (reopen afterwards), sw (colour swatch)}]. out.sym: offer this list right
// after a symbol was typed (no word yet); out.max: how many to list.
function mcItems(c) {
  const b = c.before, k = c.kind, out = [], add = (list, hint, sp) => list.forEach(t => out.push({ t, hint, sp }));
  const push = (...its) => out.push(...its), sym = () => { out.sym = true; return out; };
  const atStart = /^\s*$/.test(b);
  let names;
  const lazy = () => names || (names = mcNames(c));
  let m;
  // Comments and %%{init}%% (also before the header).
  if (c.ctx !== 'yaml' && (m = /^\s*(%{1,2}\{?)$/.exec(b))) {
    push({ t: '%%', ins: '%% ', hint: 'comment', back: m[1] });
    const key = mcCurveKey(c);
    if (key) { const ins = `%%{init: {"${key}": {"curve": "step"}}}%%`, i = ins.indexOf('step'); push({ t: '%%{init: …}%%', ins, sel: [i, i + 4], hint: 'line style of this diagram', back: m[1] }); }
    return sym();
  }
  if (/^\s*%%/.test(b)) return out;
  if (c.ctx === 'pre') {
    if ((m = /^\s*(-{1,3})$/.exec(b))) { push({ t: '---', ins: '---\ntitle: \n---', sel: [11, 11], hint: 'front matter: title, line style', back: m[1] }); return sym(); }
    if (atStart) {
      MC_TYPES.forEach(t => push({ t, hint: MC_TYPE_HINT[t] || 'diagram', sp: null }));
      if (!c.word && !c.lines.slice(c.f.a + 1, c.line).some(l => l.trim())) push({ t: '---', ins: '---\ntitle: \n---', sel: [11, 11], hint: 'front matter: title, line style' });
    }
    else if (/^\s*(?:flowchart|graph)\s+$/.test(b)) MC_DIRS.forEach(t => push({ t, hint: MC_DIR_HINT[t] }));
    else if ((m = /^\s*pie\s+(showData\s+)?$/.exec(b))) add(m[1] ? ['title'] : ['showData', 'title'], 'keyword', true);
    return out;
  }
  if (c.ctx === 'yaml') {
    const key = mcCurveKey(c);
    if (/^\s*curve\s*:\s*$/.test(b)) { MC_CURVES.forEach(([t, hint]) => push({ t, hint })); return sym(); }
    if (atStart && !b) {
      push({ t: 'title:', hint: 'diagram title', sp: true });
      if (key) push({ t: 'config:', ins: `config:\n  ${key}:\n    curve: `, hint: 'line style', chain: true });
    } else if (atStart) {
      push({ t: 'curve:', hint: 'line style', sp: true });
      if (key) push({ t: key + ':', hint: 'config section' });
    }
    return out;
  }
  if (c.ctx === 'class.body') {
    if (/^\s*$/.test(b)) {
      add(['<<interface>>', '<<abstract>>', '<<service>>', '<<enumeration>>'], 'annotation');
      if (!c.word) [['+', 'public'], ['-', 'private'], ['#', 'protected'], ['~', 'package']].forEach(([t, hint]) => push({ t, hint, chain: true }));
      MC_CLASS_TYPES.forEach(t => push(mcType(t, true)));
      return out;
    }
    return mcMember(c, b, out);
  }
  if (c.ctx === 'er.body') {
    if (atStart) MC_ER_TYPES.forEach(t => push({ t, hint: 'type', sp: true }));
    else {
      if (/^\s*\S+\s+\S+\s+(?:(?:PK|FK|UK)\s*,\s*)?$/.test(b)) add(['PK', 'FK', 'UK'], /,\s*$/.test(b) ? 'key' : 'primary / foreign / unique key');
      if ((m = /^\s*\S+\s+\S+\s+(?:(?:PK|FK|UK)(?:\s*,\s*(?:PK|FK|UK))*\s+)?("?)$/.exec(b))) { push({ t: '"comment"', sel: [1, 8], hint: 'comment', back: m[1] }); if (m[1]) sym(); }
      if (/,\s*$/.test(b)) sym();
    }
    return out;
  }
  if (c.ctx === 'state.note') { if (atStart) add(['end note'], 'keyword'); return out; }
  // Label markup: <br> and bold / italic, inside a label.
  if (/<$/.test(b) && mcInLabel(k, b.slice(0, -1))) {
    push({ t: '<br>', hint: 'line break', back: '<' }, { t: '<b>text</b>', sel: [3, 7], hint: 'bold', back: '<' }, { t: '<i>text</i>', sel: [3, 7], hint: 'italic', back: '<' });
    return sym();
  }
  if (/^\s*(?:direction\s+|.*\sdirection\s+)$/.test(b)) { MC_DIRS.forEach(t => push({ t, hint: MC_DIR_HINT[t] })); return out; }
  if (/:::$/.test(b)) { add(lazy().classes, 'classDef'); return sym(); }
  // Styles: properties, their values, a link's line style.
  if ((m = /^\s*(classDef\s+[\w,-]+|style\s+\S+|linkStyle\s+[\w,]+)\s+(.*)$/.exec(b))) {
    const r = m[2];
    let v;
    if ((v = /(?:^|,)\s*([\w-]+)\s*:\s*(#?)$/.exec(r))) {
      const p = v[1].toLowerCase();
      if (/^(?:fill|stroke|color)$/.test(p)) { push(...mcColorItems(p, v[2])); if (p !== 'color') push({ t: 'none', hint: 'no ' + (p === 'fill' ? 'fill' : 'line'), back: v[2] }); }
      else (MC_VALUES[p] || []).forEach(t => push({ t, hint: MC_PROP_HINT[p] }));
      out.max = 30;
      return sym();
    }
    if (/(?:^|,)\s*interpolate\s+$/.test(r)) { MC_CURVES.forEach(([t, hint]) => push({ t, hint })); return out; }
    if (/(?:^|,)\s*$/.test(r)) {
      if (!r) { mcStyleItems(/^linkStyle/.test(m[1])).forEach(x => push(x)); out.max = 40; }     // ready-made styles first
      MCS.props.forEach(p => push({ t: p + ':', hint: MC_PROP_HINT[p] || 'style', chain: true }));
      if (/^linkStyle/.test(m[1]) && !/interpolate/.test(r)) push({ t: 'interpolate', hint: 'line style of these links', sp: true });
      if (/,\s*$/.test(r)) sym();
    }
    return out;
  }
  if (/^\s*classDef\s+$/.test(b)) { push({ t: 'default', hint: 'every node', sp: true }); return out; }
  if (k === 'flow' && (m = /^\s*linkStyle\s+((?:(?:\d+|default)\s*,\s*)*)$/.exec(b))) {
    if (!m[1]) push({ t: 'default', hint: 'every link', sp: true });
    mcLinks(c).forEach((l, i) => push({ t: String(i), hint: l, sp: true }));
    out.max = 60;
    return m[1] ? sym() : out;
  }
  if (k !== 'class' && /^\s*class\s+\S+\s+$/.test(b)) { add(lazy().classes, 'classDef'); return out; }
  if (/^\s*cssClass\s+"[^"]*"\s+$/.test(b)) { add(lazy().classes, 'classDef'); return out; }
  if (k === 'class' && /^\s*cssClass\s+$/.test(b)) { lazy().names.forEach(n => push({ t: `"${n}"`, hint: 'class', sp: true })); return out; }
  if (/^\s*(?:style|click|callback)\s+$/.test(b) || (k === 'class' && /^\s*link\s+$/.test(b)) || (k !== 'class' && /^\s*class\s+(?:\S+,)?$/.test(b))) {
    add(lazy().names, 'name', !/^\s*callback/.test(b));      // then the next list (style → properties, click → href …)
    return /,$/.test(b) ? sym() : out;
  }
  // click / link: href, the address, a tooltip, the window.
  if ((k === 'flow' || k === 'class') && /^\s*click\s+\S+\s+$/.test(b)) {
    add(['href'], 'keyword', true);
    if (k === 'flow') push({ t: '"https://"', sel: [9, 9], hint: 'address' });
    return out;
  }
  if ((k === 'flow' || k === 'class') && (m = /^\s*(?:click\s+\S+\s+href|link\s+\S+)\s+("?)$/.exec(b))) { push({ t: '"https://"', sel: [9, 9], hint: 'address', back: m[1] }); return m[1] ? sym() : out; }
  if ((k === 'flow' || k === 'class') && /^\s*(?:click\s+\S+\s+(?:href\s+)?|link\s+\S+\s+)"[^"]*"\s+(?:"[^"]*"\s+)?$/.test(b)) {
    if (!/"\s+"/.test(b)) push({ t: '"tooltip"', sel: [1, 8], hint: 'text on hover' });
    [['_blank', 'new tab'], ['_self', 'same tab'], ['_parent', 'parent frame'], ['_top', 'whole window']].forEach(([t, hint]) => push({ t, hint }));
    return out;
  }
  const seqStack = () => mcStack(c);
  if (k === 'seq') {
    if ((m = /^\s*(?:create\s+)?participant\s+[^\s@"]+(@\{?)$/.exec(b))) {
      MCS.seqTypes.forEach(t => push({ t: `@{ "type": "${t}" }`, hint: 'drawn as a symbol', back: m[1] }));
      return sym();
    }
    if ((m = /@\{\s*"?type"?\s*:\s*("?)$/.exec(b))) { MCS.seqTypes.forEach(t => push({ t: m[1] ? `"${t}"` : t, ins: `${m[1] ? '' : '"'}${m[1] ? `"${t}"` : t}"`, hint: 'symbol', back: m[1] })); return sym(); }
    if (/^\s*(?:create\s+)?(?:participant|actor)\s+[^\s"]+(?:@\{[^}]*\})?\s+$/.test(b)) { add(['as'], 'display name', true); return out; }
    if (/^\s*create\s+$/.test(b)) { add(['participant', 'actor'], 'keyword', true); return out; }
    if (/^\s*note\s+$/i.test(b)) { add(['left of', 'right of', 'over'], 'position', true); return out; }
    if (/^\s*(?:note\s+(?:left of|right of|over)\s+(?:[^:,]+,\s*)?|activate\s+|deactivate\s+|destroy\s+)$/i.test(b)) { add(lazy().names, 'participant'); return /,\s*$/.test(b) ? sym() : out; }
    if ((m = /^\s*(links?)\s+$/.exec(b))) {
      for (const n of lazy().names) {
        const ins = m[1] === 'link' ? `${n}: Docs @ https://` : `${n}: {"Docs": "https://"}`, i = ins.indexOf('Docs');
        push({ t: n, ins, sel: [i, i + 4], hint: m[1] === 'link' ? 'name @ address' : 'JSON of name: address' });
      }
      return out;
    }
    if (/^\s*autonumber\s+$/.test(b)) { push({ t: 'off', hint: 'stop numbering' }, { t: '10 10', hint: 'start, step' }); return out; }
    if (/^\s*box\s+$/.test(b)) { [...mcRegion('0.12'), { t: 'transparent', hint: 'no colour', sw: true }].forEach(x => push({ ...x, sp: true })); return sym(); }
    if (/^\s*rect\s+$/.test(b)) { mcRegion('0.14').forEach(x => push(x)); return sym(); }     // sym: opens right after the space (mcOnInput())
    if (new RegExp(String.raw`^\s*[^\s:]+\s*(?:<<-->>|<<->>|-->>|->>|-->|->|--x|-x|--\)|-\))[+-]?\s*$`).test(b)) { add(lazy().names, 'participant'); return out; }
  }
  if (k === 'state') {
    if (/(?:^\s*|-->\s*)\[$/.test(b)) { push({ t: '[*]', hint: 'start / end', back: '[' }); return sym(); }
    if (/^\s*note\s+$/i.test(b)) { add(['left of', 'right of'], 'position', true); return out; }
    if (/^\s*note\s+(?:left|right)\s+of\s+$/i.test(b)) { add(lazy().names, 'state'); return out; }
    if (/^\s*state\s+"[^"]*"\s+$/.test(b)) { add(['as'], 'id', true); return out; }
    if (/^\s*state\s+(?:"[^"]*"\s+as\s+)?[^\s"]+\s+$/.test(b)) {
      [['<<fork>>', 'split'], ['<<join>>', 'merge'], ['<<choice>>', 'decision']].forEach(([t, hint]) => push({ t, hint }));
      push(mcBlock('{', 'composite: states inside', { blk: ['{'], close: '}' }));
      return out;
    }
    if (/-->\s*$/.test(b)) { add(['[*]'], 'start / end'); add(lazy().names, 'state'); return out; }
  }
  if (k === 'class') {
    if ((m = /^\s*(<{1,2})$/.exec(b))) { ['interface', 'abstract', 'service', 'enumeration'].forEach(a => push({ t: `<<${a}>>`, hint: 'annotation, then the class', sp: true, back: m[1] })); return sym(); }
    if (/^\s*<<[^>]*>>\s+$/.test(b)) { add(lazy().names, 'class'); return out; }
    if (/^\s*note\s+$/.test(b)) { add(['for'], 'keyword', true); push({ t: '"text"', sel: [1, 5], hint: 'note' }); return out; }
    if (/^\s*note\s+for\s+$/.test(b)) { add(lazy().names, 'class'); return out; }
    if ((m = /^\s*note\s+for\s+\S+\s+("?)$/.exec(b))) { push({ t: '"text"', sel: [1, 5], hint: 'note', back: m[1] }); return m[1] ? sym() : out; }
    if (/^\s*class\s+[^\s{]+\s+$/.test(b)) {
      push(mcBlock('{', 'members', { blk: ['{'], close: '}' }));
      ['interface', 'abstract', 'service', 'enumeration'].forEach(a => push({ t: `<<${a}>>`, hint: 'annotation' }));
      return out;
    }
    // Multiplicities on either side of a relation.
    if (new RegExp(String.raw`^\s*(?!(?:note|class|cssClass|link|click|style|classDef|namespace)\s)[^\s"]+\s+"$|(?:--|\.\.)(?:\|>|\*|o|>|\(\))?\s*"$`).test(b)) { MC_MULT.forEach(([t, hint]) => push({ t, hint, sp: true, back: '"' })); return sym(); }
    if ((m = /^\s*[^\s:"<]+(?:~[^~]*~)?\s*:\s*(.*)$/.exec(b)) && !/(?:--|\.\.)/.test(b)) return mcMember(c, m[1], out);
  }
  if (k === 'er') {
    if (/^\s*[\p{L}\p{N}_-]+\[$/u.test(b)) { push({ t: '[Alias]', sel: [1, 6], hint: 'display name', back: '[' }); return sym(); }
    if (/^\s*[^\s{]+\s*\{$/.test(b)) { push(mcBlock('{', 'attributes', { blk: ['{'], close: '}', back: '{' })); return sym(); }
  }
  // A relation's label (class, ER, state).
  if (k === 'er' || k === 'class' || k === 'state') {
    const rel = { er: String.raw`(?:[|}][|o](?:--|\.\.)[|o][|{]|\s(?:${MC_ER_CARD})\s+(?:optionally to|to)\s+(?:${MC_ER_CARD}))`,
      class: String.raw`(?:"[^"]*"\s*)?(?:<\||\*|o|<|\(\))?(?:--|\.\.)(?:\|>|\*|o|>|\(\))?\s*(?:"[^"]*"\s*)?`, state: '-->' }[k];
    if ((m = new RegExp(String.raw`^\s*\S+\s*${rel}\s*[\p{L}\p{N}_][^\s"]*\s+(:?)$`, 'iu').exec(b)) && !/:/.test(b.slice(0, -1))) {
      push({ t: ': label', sel: [2, 7], hint: 'label', back: m[1] });
      return m[1] ? sym() : out;
    }
  }
  if (k === 'er') {
    const ent = String.raw`^\s*\S+\s+`, rel = String.raw`${MC_ER_CARD}\s+(?:optionally to|to)\s+`, part = '((?:[a-z]+\\s+)*)$';
    if (/[|}][|o](?:--|\.\.)[|o][|{]\s*$/.test(b) || new RegExp(ent + rel + MC_ER_CARD + String.raw`\s+$`, 'i').test(b)) { add(lazy().names, 'entity'); return out; }
    const phrase = (list, hint, back) => list.forEach(t => out.push({ t, hint, sp: true, back, m: [0, back.length + c.word.length] }));
    if ((m = new RegExp(ent + rel + part, 'i').exec(b))) { phrase(MC_ER_CARDS, 'cardinality', m[1]); return out; }
    if ((m = new RegExp(ent + MC_ER_CARD + String.raw`\s+` + part, 'i').exec(b))) { phrase(['to', 'optionally to'], 'identifying / not', m[1]); return out; }
    if ((m = new RegExp(ent + part, 'i').exec(b))) {
      if (!m[1]) { out.push(...(mcArrows(c, b) || [])); push(mcBlock('{', 'attributes', { blk: ['{'], close: '}' })); }
      phrase(MC_ER_CARDS, 'cardinality', m[1]);
      return out;
    }
  }
  if (k === 'flow') {
    // Text right after a shape's opener or a |: plain or a Markdown string.
    if (/[\[({>/\\|]"$/.test(b)) {
      push({ t: '"text"', sel: [1, 5], hint: 'quoted text', back: '"' }, { t: '"`**Markdown** text`"', sel: [2, 19], hint: 'Markdown: **bold**, *italic*, new lines', back: '"' });
      return sym();
    }
    const sh = mcShapeSpot(c);
    if (sh != null) {
      if (sh[0] === '@') push({ t: '@{ shape: … }', ins: '@{ shape:  }', sel: [10, 10], hint: 'shape by name', chain: true, back: sh });
      else {
        const list = [...MCS.shapes].sort((x, y) => MC_SHAPE_ORDER.indexOf(x[2]) - MC_SHAPE_ORDER.indexOf(y[2]));
        for (const [o, cl, name] of list) push({ t: o + 'Text' + cl, sel: [o.length, o.length + 4], hint: MC_SHAPE_HINT[name] || name, back: sh });
      }
      out.max = 20;
      return sym();
    }
    if ((m = /@\{([^}]*)$/.exec(b))) {
      const inner = m[1];
      if (/\bshape\s*:\s*$/.test(inner)) {
        const al = Object.entries(MCS.shapeAlias), main = MC_SHAPE_MAIN.filter(a => MCS.shapeAlias[a]);
        main.forEach(a => push({ t: a, hint: MC_SHAPE_HINT[MCS.shapeAlias[a]] }));
        al.filter(([a]) => !main.includes(a)).forEach(([a, n]) => push({ t: a, hint: '= ' + (MC_SHAPE_HINT[n] || n) }));
        out.max = 60;
        return sym();
      }
      if (/(?:^|,)\s*$/.test(inner)) {
        const g = /,$/.test(inner) ? ' ' : '';     // after a comma: a space first
        if (!/\bshape\s*:/.test(inner)) push({ t: 'shape:', ins: g + 'shape:', hint: 'shape name', sp: true });
        if (!/\blabel\s*:/.test(inner)) push({ t: 'label:', ins: g + 'label: "Text"', sel: [g.length + 8, g.length + 12], hint: 'node text' });
        return sym();
      }
      return out;
    }
  }
  if (k === 'pie') {
    if (atStart) {
      MC_KW.pie.forEach(t => push({ t, hint: MC_KW_HINT[t] || 'keyword' }));
      push({ t: '"Label" : 42', sel: [1, 6], hint: 'slice' });
      return out;
    }
    if (/^\s*"$/.test(b)) { push({ t: '"Label" : 42', sel: [1, 6], hint: 'slice', back: '"' }); return sym(); }
    return out;
  }
  // After a link or relation: the names to link to.
  if ((k === 'flow' && /(?:-{2,}[>ox]|-{3,}|={2,}[>ox]|={3,}|-\.+-[>ox]?|~{3,}|\||&)\s*$/.test(b)) || (k === 'class' && /(?:<\||\*|o|<|\(\))?(?:--|\.\.)(?:\|>|\*|o|>|\(\))?\s*(?:"[^"]*"\s*)?$/.test(b) && !atStart)) {
    add(lazy().names, k === 'class' ? 'class' : 'node'); return out;
  }
  if (atStart) {
    const st = k === 'flow' || k === 'seq' ? seqStack() : [], top = st[st.length - 1];
    for (const w of MC_KW[k] || []) {
      if (w === 'end' && (!st.length || mcOpenCount(c) <= 0)) continue;
      if ((w === 'else' && top !== 'alt') || (w === 'and' && top !== 'par') || (w === 'option' && top !== 'critical')) continue;
      if (w === 'box' && st.length) continue;
      if (MC_BLK[w]) push({ t: w, hint: MC_KW_HINT[w], ...MC_BLK[w] });
      else push({ t: w, hint: MC_KW_HINT_IN[k]?.[w] || MC_KW_HINT[w] || 'keyword', sp: null });
    }
    if (k === 'state') push(mcBlock('state … { }', 'composite state', { blk: ['state Name {'], sel: [6, 10], close: '}' }),
      { t: 'state "…" as id', ins: 'state "Description" as id', sel: [7, 18], hint: 'state with a description' },
      (n => mcBlock('note … end note', 'note over several lines', { blk: ['note right of ' + n], sel: [14, 14 + n.length], close: 'end note', free: true }))(lazy().names[0] || 'State'));
    if (k === 'class') push(mcBlock('class … { }', 'class with members', { blk: ['class Name {'], sel: [6, 10], close: '}' }),
      { t: 'note "text"', ins: 'note "text"', sel: [6, 10], hint: 'note' });
    push({ t: 'accTitle:', ins: 'accTitle: ', hint: 'title for screen readers' }, { t: 'accDescr:', ins: 'accDescr: ', hint: 'description for screen readers' },
      mcBlock('accDescr { … }', 'longer description', { blk: ['accDescr {'], close: '}' }));
    add(lazy().names, k === 'seq' ? 'participant' : k === 'er' ? 'entity' : k === 'class' ? 'class' : k === 'state' ? 'state' : 'node');
    if (k === 'state') add(['[*]'], 'start / end');
    return out;
  }
  if (/\s$/.test(b)) out.push(...(mcArrows(c, b) || []));    // after a name and a space: the line types
  return out;
}
// A class member typed in `rest` (inside a class body or after `Class :`): visibility, types, return types.
const mcType = (t, sp) => { const g = t.indexOf('~'); return { t, hint: 'type', sp, sel: g > 0 ? [g + 1, t.length - 1] : undefined }; };
function mcMember(c, rest, out) {
  if (/^\s*$/.test(rest)) {
    if (!c.word) [['+', 'public'], ['-', 'private'], ['#', 'protected'], ['~', 'package']].forEach(([t, hint]) => out.push({ t, hint, chain: true }));
    MC_CLASS_TYPES.forEach(t => out.push(mcType(t, true)));
    return out;
  }
  if (/^\s*[+\-#~]$/.test(rest)) { MC_CLASS_TYPES.forEach(t => out.push(mcType(t, true))); out.sym = true; return out; }
  if (/\)\s+$/.test(rest)) { MC_CLASS_TYPES.forEach(t => out.push(mcType(t, false))); return out; }
  if (!c.word && /[\w)~]$/.test(rest)) out.push({ t: '$', hint: 'static' }, { t: '*', hint: 'abstract' });
  return out;
}
function mcClose() { if (mc) { mc = null; mcPop.hidden = true; listGone(mcF.el, mcPop); } }
// Whether accepting an item does more than leave the word as typed.
const mcDoes = x => (x.sp ?? (x.ins == null && MC_ARGS.has(x.t))) || x.chain || x.ins != null || x.blk || x.sel;
// Show the suggestions for the caret (force: Ctrl+Space, also without a typed word); outside a diagram,
// mdSuggest()'s. False where there is nothing to suggest (code), so Ctrl+Space keeps its default.
// next: right after a line type was accepted, so what follows it (not that line type again).
function mcUpdate(force, next) {
  if (document.activeElement !== mcF.el || !mcF.on()) { mcClose(); return false; }
  const c = mcContext();
  if (!c && mcF.diagram) { mcClose(); return false; }
  if (!c) {                                          // plain Markdown
    const r = mdSuggest(force);
    if (!r || !r.items.length) { mcClose(); return !!r; }
    return mcShow(r.start, r.q, r.items);
  }
  // Items starting with q (a phrase's words or a symbol typed before it, `back`, included). One typed in
  // full stays, listed first, only when accepting it still does something (a space and the next list,
  // a snippet, a block).
  const pick = (list, q, max) => {
    const seen = new Set(), qq = x => (x.back || '').toLowerCase() + q;
    return list.filter(x => {
      const low = x.t.toLowerCase();
      if (seen.has(x.t) || !(low.startsWith(qq(x)) || (q && x.key && !x.back && x.key.startsWith(q))) || (q && low === qq(x) && !mcDoes(x))) return false;
      seen.add(x.t); return true;
    }).sort((a, b) => (q && b.t.toLowerCase() === qq(b)) - (q && a.t.toLowerCase() === qq(a))).slice(0, max);
  };
  // A line type being typed (`A -.`) takes precedence; otherwise the word (or nothing, with Ctrl+Space).
  let q = c.ap, start = c.apStart, items = c.ap && !next ? pick(mcArrows(c, c.pre) || [], q, 60) : [];
  if (!items.length) {
    const list = mcItems(c);
    if (!force && !c.word && !list.sym) { mcClose(); return true; }
    q = c.word.toLowerCase(); start = c.start;
    // A word typed in full that is already complete: nothing to offer while typing (Ctrl+Space still lists).
    if (!force && q && list.some(x => !x.back && x.t.toLowerCase() === q && !mcDoes(x))) { mcClose(); return true; }
    items = pick(list, q, Infinity);
    items = items.slice(0, items.some(x => x.arrow) ? 60 : list.max || (q ? 12 : 40));
  }
  if (!items.length) { mcClose(); return true; }
  return mcShow(start, q, items);
}
function mcShow(start, q, items) {
  const keep = mc && mc.start === start && mc.items.length === items.length && mc.items.every((x, i) => x.t === items[i].t);
  mc = { start, caret: mcF.el.selectionStart, items, sel: keep ? mc.sel : 0, nav: keep && mc.nav };
  mcPop.innerHTML = items.map((x, i) => {
    const n = (x.back || '').length + q.length;
    return `<button type="button" class="wl-item mc-item" role="option" data-i="${i}" aria-selected="${i === mc.sel}" aria-label="${x.sw || x.arrow ? listName(x.hint, x.t) : listName(x.t, x.hint)}" tabindex="-1">` +
      (x.sw ? `<i class="mc-sw" style="background:${esc(Array.isArray(x.sw) ? x.sw[0] : x.t)}${Array.isArray(x.sw) ? ';border-color:' + esc(x.sw[1]) : ''}"></i>` : '') +
      `<span class="mc-t${x.name ? ' mc-name' : ''}">${mcMark(x.t, x.m !== undefined ? x.m : n ? [0, n] : null)}</span><small>${esc(x.hint)}</small></button>`;
  }).join('');
  mcPop.hidden = false;
  mcF.place(start);
  mcPop.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' });
  if (mc) listShown(mcF.el, mcPop);
  return true;
}
const mcMark = (t, m) => m ? esc(t.slice(0, m[0])) + `<mark>${esc(t.slice(m[0], m[1]))}</mark>` + esc(t.slice(m[1])) : esc(t);
// The closers auto-pairing added after the symbols typed (`back`), e.g. ]) after [(.
const mcPairs = b => [...(b || '')].reverse().map(ch => ({ '(': ')', '[': ']', '{': '}', '"': '"' })[ch] || '').join('');
function mcAccept(i) {
  const it = mc && mc.items[i];
  if (!it) return;
  if (it.md) return mdAccept(it);
  const c = it.blk && !it.free ? mcContext() : null;
  const v = mcF.el.value, s = mcF.el.selectionStart;
  const tail = it.arrow ? '' : /^[\p{L}\p{N}_-]*/u.exec(v.slice(s))[0];   // the rest of a word the caret is inside
  let end = s + tail.length;
  const eat = mcPairs(it.back);                    // A[ typed as A[] by auto-pairing: replace the ] too
  for (let n = eat.length; n > 0; n--) if (v.startsWith(eat.slice(0, n), end)) { end += n; break; }
  const start = mc.start - (it.back || '').length;
  const ls = v.lastIndexOf('\n', start - 1) + 1, ind = /^[ \t]*/.exec(v.slice(ls, start))[0];
  let le = v.indexOf('\n', end); if (le < 0) le = v.length;
  let text = it.ins ?? it.t, sel = it.sel;
  if (it.blk) {                                    // the block's lines, an empty body each, and its closing line
    text = it.blk[0];
    if (!v.slice(end, le).trim() && !(c && mcOpenCount(c) < 0)) {
      text = it.blk.map(l => l + '\n    \n').join('') + it.close;
      if (!sel) sel = [it.blk[0].length + 5, it.blk[0].length + 5];
    }
  }
  const wantSp = it.blk ? false : it.ins != null ? !!it.sp : (it.sp ?? MC_ARGS.has(it.t));
  const sp = wantSp && v[end] !== ' ' ? ' ' : '';
  if (text.includes('\n')) {                       // later lines indented like this one
    const shift = o => o + ind.length * (text.slice(0, o).split('\n').length - 1);
    if (sel) sel = [shift(sel[0]), shift(sel[1])];
    text = text.replace(/\n/g, '\n' + ind);
  }
  mcClose();
  mcF.pairs = [];
  mcBusy = true;
  try { mcF.edit(start, end, text + sp, sel ? start + sel[0] : undefined, sel ? start + sel[1] : undefined); } finally { mcBusy = false; }
  if (sel && sel[0] !== sel[1]) return;            // a placeholder is selected, to type over
  if (sp || it.chain) mcUpdate(true, it.arrow);    // the next part (e.g. Note → left of → a participant)
  if (mc && !mc.items.length) mcClose();
}
function mcKey(e) {
  // Ctrl+Space; on a Mac also ⌥Space, since macOS takes Ctrl+Space to switch the input source (not
  // elsewhere: Alt+Space opens Windows' window menu); Alt+Esc (⌥Esc) everywhere.
  if ((e.ctrlKey && !e.altKey && !e.metaKey && e.code === 'Space') || (isMac && e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey && e.code === 'Space') ||
    (e.altKey && !e.ctrlKey && !e.metaKey && e.key === 'Escape')) {
    const took = mcUpdate(true);
    if (!mc) listSay('No suggestions here', 50);
    return took;
  }
  if (!mc || e.ctrlKey || e.metaKey || e.altKey) return false;
  const n = mc.items.length;
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    mc.sel = (mc.sel + (e.key === 'ArrowDown' ? 1 : -1) + n) % n; mc.nav = true;
    $$('.mc-item', mcPop).forEach((b, i) => b.setAttribute('aria-selected', String(i === mc.sel)));
    listShown(mcF.el, mcPop);
    mcPop.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' });
    return true;
  }
  if ((e.key === 'Tab' || e.key === 'Enter') && !e.shiftKey) { mcAccept(mc.sel); return true; }
  if (e.key === 'Escape') { mcClose(); return true; }
  if (e.key === 'Enter') { mcClose(); return mcF.enter(); }   // Shift+Enter: the new line Enter makes without the list
  return false;
}
// While typing: open on a word character or a symbol that starts something, follow Backspace while
// open; anything else closes it.
const onPhone = matchMedia('(pointer: coarse)');
function mcOnInput(e) {
  if (mcBusy) return;
  // (a phone's keyboard hands over the word it is at, whole, with every letter)
  const word = e && e.inputType === 'insertCompositionText' && onPhone.matches;
  const typed = e && e.data && (word || (e.inputType === 'insertText' && e.data.length <= 2)) && /[\p{L}\p{N}_\-=.<>~|*}{()+\/#`\[\]@"%:,]$/u.test(e.data);
  // A space after `rect` or `box` opens their colours (mcItems() offers them only in a sequence diagram).
  const rectSp = e && e.inputType === 'insertText' && e.data === ' ' && /^[ \t]*(?:rect|box) $/.test(mcF.el.value.slice(mcF.el.value.lastIndexOf('\n', mcF.el.selectionStart - 1) + 1, mcF.el.selectionStart));
  if (typed || rectSp || (mc && e && e.inputType === 'deleteContentBackward')) mcUpdate(false);
  else mcClose();
}
mcPop.addEventListener('mousedown', e => e.preventDefault());
mcPop.addEventListener('click', e => { const b = e.target.closest('.mc-item'); if (b) mcAccept(+b.dataset.i); });
editor.addEventListener('blur', () => setTimeout(() => { if (document.activeElement !== mcF.el) mcClose(); }, 0));
editor.addEventListener('pointerdown', mcClose);
edScroll.addEventListener('scroll', () => { if (mc) mcClose(); }, { passive: true });
document.addEventListener('selectionchange', () => { const el = mcF.el; if (mc && document.activeElement === el && (el.selectionStart !== mc.caret || el.selectionEnd !== mc.caret)) mcClose(); });

/* ---------- Suggestions in Markdown (outside diagrams) ----------
   The same popup and keys as the Mermaid list: mcUpdate() asks mdSuggest() when the caret is not in a
   diagram. It offers `/` commands (at a line start, after a list or quote marker, or after a space),
   the Markdown forms that start with the symbol typed at a line start (# - * + > | ` ~), and a code
   fence's language; Ctrl+Space with none of those lists the commands that fit at the caret. Never in
   code, inline code or front matter. An item is {t, hint, md: true, ins, sel: [a, b] within ins
   (selected afterwards; default: caret after it), end (absolute end of what it replaces), tail (also
   replace the word after the caret), block (on lines of its own, kept apart from the text around),
   then: 'mc' (reopen the list, e.g. a fence's language) | 'wl' (document links), m (marked range)}. */
const MD_LANGS = [['js', 'JavaScript'], ['ts', 'TypeScript'], ['json', 'JSON'], ['html', 'HTML'], ['css', 'CSS'], ['python', 'Python'],
  ['bash', 'shell'], ['sql', 'SQL'], ['yaml', 'YAML'], ['diff', 'diff'], ['mermaid', 'diagram'], ['java', 'Java'], ['c', 'C'], ['cpp', 'C++'],
  ['csharp', 'C#'], ['go', 'Go'], ['rust', 'Rust'], ['swift', 'Swift'], ['kotlin', 'Kotlin'], ['php', 'PHP'], ['xml', 'XML'], ['jsx', 'React JSX'],
  ['tsx', 'React TSX'], ['scss', 'SCSS'], ['text', 'plain text']];
const MD_CALLOUTS = ['NOTE', 'TIP', 'IMPORTANT', 'WARNING', 'CAUTION'];
const MD_MERMAID = [['flowchart', 'Flowchart'], ['sequence', 'Sequence diagram'], ['class', 'Class diagram'], ['state', 'State diagram'], ['er', 'ER diagram'], ['pie', 'Pie chart']];
const MD_TABLE = '| Column 1 | Column 2 | Column 3 |\n| -------- | -------- | -------- |\n|          |          |          |\n|          |          |          |';
const callCase = c => c[0] + c.slice(1).toLowerCase();
// The / commands. at: where they fit: 'any', 'lead' (line start, also after a list or quote marker),
// 'line' (only spaces before: blocks), 'top' (the first line, no front matter yet).
const MD_CMDS = [
  ...[1, 2, 3, 4, 5, 6].map(n => ({ name: `Heading ${n}`, hint: '#'.repeat(n), ins: '#'.repeat(n) + ' ', at: 'lead', keys: `h${n} title` })),
  { name: 'Bullet list', hint: '-', ins: '- ', at: 'lead', keys: 'unordered ul' },
  { name: 'Numbered list', hint: '1.', ins: '1. ', at: 'lead', keys: 'ordered ol' },
  { name: 'Task list', hint: '- [ ]', ins: '- [ ] ', at: 'lead', keys: 'todo checkbox checklist' },
  { name: 'Quote', hint: '>', ins: '> ', at: 'lead', keys: 'blockquote' },
  { name: 'Horizontal rule', hint: '---', ins: '---', at: 'line', block: true, keys: 'divider separator hr line' },
  { name: 'Table', hint: '3 columns × 2 rows', ins: MD_TABLE, sel: [2, 10], at: 'line', block: true, keys: 'grid' },
  { name: 'Code block', hint: '```', ins: '```\n\n```', sel: [3, 3], at: 'line', block: true, then: 'mc', keys: 'fence pre snippet' },
  ...MD_MERMAID.map(([k, n]) => {
    const src = MM.TEMPLATES[k], c = 11 + src.split('\n')[0].length;
    return { name: `Diagram: ${n}`, hint: '```mermaid', ins: '```mermaid\n' + src + '\n```', sel: [c, c], at: 'line', block: true, keys: 'mermaid chart graph' };
  }),
  { name: 'Link', hint: '[text](url)', ins: '[text](https://)', sel: [1, 5], at: 'any', keys: 'url href' },
  { name: 'Image', hint: '![alt](url)', ins: '![alt text](https://)', sel: [2, 10], at: 'any', keys: 'picture img photo' },
  { name: 'Front matter', hint: '--- title: ---', ins: '---\ntitle: \n---', sel: [11, 11], at: 'top', block: true, keys: 'yaml metadata properties' },
  { name: 'Table of contents', hint: '[TOC]', ins: '[TOC]', at: 'line', block: true, keys: 'toc outline' },
  ...MD_CALLOUTS.map(c => ({ name: `Callout: ${callCase(c)}`, hint: `> [!${c}]`, ins: `> [!${c}]\n> `, at: 'line', block: true, keys: 'admonition alert' })),
  { name: 'Foldable callout', hint: '> [!NOTE]- Title', ins: '> [!NOTE]- Title\n> ', sel: [11, 16], at: 'line', block: true, keys: 'collapsible details summary toggle spoiler expand' },
  { name: 'Definition list', hint: 'Term / : definition', ins: 'Term\n: Definition', sel: [0, 4], at: 'line', block: true, keys: 'dl glossary term' },
  { name: 'Bold', hint: '**text**', ins: '**text**', sel: [2, 6], at: 'any', keys: 'strong' },
  { name: 'Italic', hint: '*text*', ins: '*text*', sel: [1, 5], at: 'any', keys: 'emphasis em' },
  { name: 'Strikethrough', hint: '~~text~~', ins: '~~text~~', sel: [2, 6], at: 'any', keys: 'strike delete del' },
  { name: 'Inline code', hint: '`text`', ins: '`text`', sel: [1, 5], at: 'any', keys: 'code monospace' },
  { name: 'Highlight', hint: '==text==', ins: '==text==', sel: [2, 6], at: 'any', keys: 'mark' },
  { name: 'Today', hint: () => isoDate(), ins: () => isoDate(), at: 'any', keys: 'date day' },
  { name: 'Now', hint: () => mdNow(), ins: () => mdNow(), at: 'any', keys: 'date time timestamp' },
  { name: 'Link to document', hint: '[[…]]', ins: '[[', at: 'any', then: 'wl', keys: 'wiki page note backlink' },
];
const mdNow = (d = new Date()) => `${isoDate(d)} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
const mdCells = row => row.trim().replace(/^\|/, '').replace(/(?<!\\)\|$/, '').split(/(?<!\\)\|/);
const mdIsRow = l => /^\s*\|.*\|\s*$/.test(l || '');
const mdIsSep = l => /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$/.test(l || '') && (l || '').includes('-');
// The commands that fit after `b` (the line's text before the slash), filtered by the typed query q.
// Whether what was typed asks for a command: {rank, m} (0 best; m: the part of its name that matches), or null.
function cmdMatch(name, keys, q) {
  if (!q) return { rank: 0 };
  const low = name.toLowerCase(), i = low.startsWith(q) ? 0 : low.indexOf(' ' + q) + 1 || -1;      // the name or one of its words
  if (i >= 0) return { rank: i ? 1 : 0, m: [i, i + q.length] };
  return keys.split(' ').some(k => k.startsWith(q)) ? { rank: 2, m: null } : null;
}
function mdCommands(b, line, lines, q) {
  const spot = { any: true, lead: /^\s*(?:(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?|>\s*)*$/.test(b), line: /^\s*$/.test(b), top: line === 0 && !b && MD.frontMatter(lines) < 0 };
  const out = [];
  for (const c of MD_CMDS) {
    if (!spot[c.at]) continue;
    const hit = cmdMatch(c.name, c.keys, q);
    if (!hit) continue;
    const { rank, m } = hit;
    const hint = typeof c.hint === 'function' ? c.hint() : c.hint;
    out.push({ t: c.name, hint, md: true, name: true, ins: c.ins, sel: c.sel, at: c.at, block: c.block, then: c.then, m, rank });
  }
  return out.sort((x, y) => x.rank - y.rank);
}
// What to suggest at the caret outside a diagram: {start, q, items}, or null (nothing here; in code).
function mdSuggest(force) {
  const text = editor.value, pos = editor.selectionStart;
  if (editor.selectionEnd !== pos) return null;
  const ls = text.lastIndexOf('\n', pos - 1) + 1, head = text.slice(ls, pos);
  const fenceM = /^( {0,3})(`{3,}|~{3,})([^\s`]*)$/.exec(head);
  const slashM = /(?:^|\s)\/([\p{L}\p{N}]*)$/u.exec(head);
  const symM = /^((?:\s*>)*\s*)(#{1,6}|-{1,3}|\*{1,3}|\+|>|\||`{1,2}|~{1,2})$/.exec(head);
  if (!force && !fenceM && !slashM && !symM) return null;            // the common case: no work
  const lines = srcLines(text), line = lineOf(text, pos);
  if (line <= MD.frontMatter(lines)) return null;
  const fs = MD.fences(lines), inFence = fs.find(f => line >= f.a && line <= f.b);
  let le = text.indexOf('\n', pos); if (le < 0) le = text.length;
  if (fenceM && inFence && inFence.a === line && !(fenceM[2][0] === '`' && text.slice(pos, le).includes('`'))) {
    // A fence's language. An unclosed fence gets its closing line and the caret goes into the body (also
    // for the language already typed in full, then listed first); for a diagram the list of its types follows.
    const q = fenceM[3].toLowerCase(), start = pos - fenceM[3].length, ind = fenceM[1];
    const fence = fenceM[2], body = lines[line + 1];
    const items = MD_LANGS.filter(([l, h]) => l.startsWith(q) || h.toLowerCase().startsWith(q)).map(([l, hint]) => {
      const it = { t: l, hint, md: true, ins: l, tail: true, then: l === 'mermaid' ? 'mc' : null, m: l.startsWith(q) && q ? [0, q.length] : null };
      if (l === 'mermaid') { if (inFence.open) { it.ins = l + '\n' + ind + '\n' + ind + fence; it.sel = [l.length, l.length]; it.end = le; } }
      else if (inFence.open) { it.ins = l + '\n' + ind; it.sel = [it.ins.length, it.ins.length]; it.ins += '\n' + ind + fence; it.end = le; }
      else if (line + 1 < inFence.b && !body.trim()) { it.ins = l + '\n' + ind; it.end = le + 1 + body.length; }
      return it;
    }).filter(it => it.t !== q || it.end !== undefined).sort((a, b) => (b.t === q) - (a.t === q));
    // A diagram without anything in it yet: its types, each with an example.
    if (q.length > 2 && 'mermaid'.startsWith(q) && (inFence.open || !lines.slice(line + 1, inFence.b).some(l => l.trim()))) return { start, q, items: MD_MERMAID.map(([k, n]) => {
      const src = MM.TEMPLATES[k].replace(/\n/g, '\n' + ind), body = 'mermaid\n' + ind + src, at = 8 + ind.length + src.split('\n')[0].length;
      return { t: n, hint: 'mermaid', name: true, md: true, m: null, ins: inFence.open ? body + '\n' + ind + fence : body, sel: [at, at], end: inFence.open ? le : lines.slice(0, inFence.b).join('\n').length };
    }) };
    // A language typed in full on a fence that needs nothing more: offer no longer ones (Enter accepts).
    if (!force && MD_LANGS.some(([l]) => l === q) && !items.some(it => it.t === q)) return { start, q, items: [] };
    return { start, q, items };
  }
  if (inFence) return null;
  if (slashM) {
    const sl = pos - slashM[1].length - 1, b = head.slice(0, sl - ls);
    if (((b.match(/`/g) || []).length % 2) === 0 && !/\[\[[^\]]*$/.test(b)) return { start: sl, q: slashM[1].toLowerCase(), items: mdCommands(b, line, lines, slashM[1].toLowerCase()) };
  }
  if (symM) {
    const lead = symM[1], q = symM[2], start = ls + lead.length, plain = /^\s*$/.test(lead), items = [];
    const empty = !text.slice(pos, le).trim();          // nothing after the caret on the line
    const add = (t, hint, ins, more) => { if (t.startsWith(q) && ins !== q) items.push({ t, hint, md: true, ins, ...more }); };
    if (q[0] === '#' && !/ {4}$/.test(lead.replace(/^.*>/, ''))) {      // not indented code
      for (let n = 1; n <= 6; n++) add('#'.repeat(n), `Heading ${n}`, '#'.repeat(n) + ' ');
    } else if ('-*+'.includes(q[0])) {
      const c = q[0];
      add(c, 'Bullet list', c + ' '); add(c + ' [ ]', 'Task', c + ' [ ] '); add(c + ' [x]', 'Done task', c + ' [x] ');
      if (c !== '+' && plain && lead.length < 4) {
        if (c === '-' && line === 0 && !lead) add('---', 'Front matter', '---\ntitle: \n---', { sel: [11, 11], block: true });
        else add(c.repeat(3), 'Horizontal rule', c.repeat(3), { block: true });
      }
    } else if (q === '>' && plain) {
      add('>', 'Quote', '> '); add('> >', 'Nested quote', '> > ');
      for (const c of MD_CALLOUTS) add(`> [!${c}]`, `${callCase(c)} callout`, `> [!${c}]\n> `, { block: true });
      for (const c of MD_CALLOUTS) add(`> [!${c}]-`, `${callCase(c)} callout, folded`, `> [!${c}]- Title\n> `, { block: true, sel: [c.length + 6, c.length + 11] });
    } else if (q === '|' && plain && empty) {
      const prev = lines[line - 1];
      if (mdIsRow(prev)) {
        const cells = mdCells(prev), n = cells.length;
        if (!mdIsSep(prev) && !mdIsRow(lines[line - 2])) {
          const sep = '| ' + cells.map(c => '-'.repeat(Math.max(3, c.trim().length))).join(' | ') + ' |';
          add(sep, 'Separator row', sep);
        }
        const row = '|' + '   |'.repeat(n);
        add(row, `Row, ${n} column${n > 1 ? 's' : ''}`, row, { sel: [2, 2] });
      } else {
        add('| Column 1 | Column 2 |', 'Header row, 2 columns', '| Column 1 | Column 2 |', { sel: [2, 10] });
        add('| Column 1 | Column 2 | Column 3 |', 'Header row, 3 columns', '| Column 1 | Column 2 | Column 3 |', { sel: [2, 10] });
      }
    } else if ('`~'.includes(q[0]) && plain && lead.length < 4 && empty) {
      if (q[0] === '`') {
        add('```', 'Code block', '```\n\n```', { sel: [3, 3], block: true, then: 'mc' });
        add('```mermaid', 'Diagram', '```mermaid\n\n```', { sel: [10, 10], block: true, then: 'mc' });
      } else add('~~~', 'Code block (tildes)', '~~~\n\n~~~', { sel: [3, 3], block: true, then: 'mc' });
    }
    if (items.length) return { start, q, items };
  }
  if (!force) return null;
  // Ctrl+Space anywhere else: the commands that fit at the caret, inserted there.
  if (((head.match(/`/g) || []).length % 2) === 1) return null;
  return { start: pos, q: '', items: mdCommands(head, line, lines, '') };
}
// Insert a Markdown suggestion (one edit()); a block goes on lines of its own, indented like its line.
function mdAccept(it) {
  const v = editor.value, s = editor.selectionStart;
  let start = mc.start, end = it.end ?? s + (it.tail ? /^[\p{L}\p{N}_+#-]*/u.exec(v.slice(s))[0].length : 0);
  let ins = typeof it.ins === 'function' ? it.ins() : it.ins, sel = it.sel || [ins.length, ins.length];
  if (it.block) {
    const ls = v.lastIndexOf('\n', start - 1) + 1, indent = v.slice(ls, start);
    let le = v.indexOf('\n', end); if (le < 0) le = v.length;
    if (!v.slice(end, le).trim()) end = le;
    const shift = o => o + indent.length * (ins.slice(0, o).split('\n').length - 1);
    sel = [shift(sel[0]), shift(sel[1])];
    ins = ins.replace(/\n/g, '\n' + indent);
    const prevBlank = ls === 0 || !v.slice(v.lastIndexOf('\n', ls - 2) + 1, ls - 1).trim();
    const pre = prevBlank ? '' : '\n';
    let post = '';
    if (end < le) post = / $/.test(ins) ? '' : '\n\n' + indent;       // the rest of the line: a callout's text, else a paragraph
    else if (end < v.length) { const ne = v.indexOf('\n', end + 1); if (v.slice(end + 1, ne < 0 ? v.length : ne).trim()) post = '\n'; }
    ins = pre + indent + ins + post;
    sel = [sel[0] + pre.length + indent.length, sel[1] + pre.length + indent.length];
    start = ls;
  }
  mcClose();
  mcBusy = true;
  try { edit(start, end, ins, start + sel[0], start + sel[1]); } finally { mcBusy = false; }
  if (it.then === 'wl') wlUpdate();
  else if (it.then === 'mc') { mcUpdate(true); if (mc && !mc.items.length) mcClose(); }
}



/* =====================================================================
   Images: pasted / dropped / picked images are stored as they come (full size,
   not re-encoded) in IndexedDB; the Markdown refers to them as img:<id>.
   ===================================================================== */
const RE_IMG_REF = /\(img:([\w-]+)\)/g;
const imgUrls = new Map();    // id -> object URL (or null when missing), for this session
async function imgUrl(id) {
  if (imgUrls.has(id)) return imgUrls.get(id);
  let url = null;
  try { const rec = await IDB.get('images', id); if (rec && rec.blob) url = URL.createObjectURL(rec.blob); } catch {}
  imgUrls.set(id, url);
  return url;
}
// `sel` narrows a folder's pictures to resolve again (fsImgRefresh()).
function resolveImages(root, doc = active, sel) {
  if (!sel) resolveRemote(root, doc);
  const miss = (im, why, bad) => {
    if (im.classList.contains('missing-img')) return;
    if (bad) im.dataset.bad = bad;
    im.dataset.alt = im.alt; im.classList.add('missing-img');
    im.alt = (im.alt ? im.alt + ' ' : '') + why;
  };
  const fill = im => u => {
    if (!u) { miss(im, '(image not found)'); return; }
    if (im.dataset.bad === u) return;
    if (im.classList.contains('missing-img')) { im.classList.remove('missing-img'); im.alt = im.dataset.alt || ''; delete im.dataset.alt; }
    im.onerror = () => miss(im, '(this browser cannot show this picture format)', u);   // HEIC, TIFF …
    if (im.src !== u) im.src = u;
  };
  if (!sel) for (const im of root.querySelectorAll('img[data-img]')) imgUrl(im.dataset.img).then(fill(im));
  for (const im of root.querySelectorAll(sel || 'img[data-rel]')) fsImgUrl(im.dataset.rel, doc).then(fill(im), () => fill(im)(null));   // files in a folder workspace
}
const canvasBlob = (c, type, q) => new Promise(r => c.toBlob(r, type, q));
// Formats every browser shows are kept byte for byte; anything else the browser can decode (BMP, …) becomes a lossless PNG.
const IMG_KEEP = /^image\/(png|jpeg|webp|gif|svg\+xml|avif)$/i;
async function prepareImage(file) {
  let bmp = null;
  try { if (!/svg/i.test(file.type)) bmp = await createImageBitmap(file); } catch {}
  const w = bmp ? bmp.width : 0, h = bmp ? bmp.height : 0;
  let blob = file;
  if (bmp && !IMG_KEEP.test(file.type)) {
    const c = document.createElement('canvas'); c.width = w; c.height = h;
    c.getContext('2d').drawImage(bmp, 0, 0);
    blob = (await canvasBlob(c, 'image/png')) || file;
  }
  if (bmp && bmp.close) bmp.close();
  return { blob, w, h };
}
async function storeImage(file) {
  const { blob, w, h } = await prepareImage(file);
  const id = 'i' + uid();
  await IDB.put('images', { id, blob, type: blob.type, w, h, size: blob.size, created: Date.now() });
  imgUrls.set(id, URL.createObjectURL(blob));
  return id;
}
async function insertImages(files) {
  if (!active || !files.length) return;
  if (effView() === 'preview') setView(narrowMQ.matches ? 'edit' : 'split');
  const parts = [];
  for (const f of files) {
    try {
      const ref = FS ? await fsStoreImage(f, active) : 'img:' + await storeImage(f);    // a folder: a file in assets/
      const alt = f.name && !/^image\.\w+$/i.test(f.name) ? f.name.replace(/\.[^.]+$/, '').replace(/[\[\]\\]/g, '') : 'image';
      parts.push(`![${alt}](${ref})`);
    } catch { toast(FS ? 'Could not save that image in the folder.' : window.indexedDB ? 'Could not add that image.' : 'Images need IndexedDB, which this browser does not allow here.'); }
  }
  if (!parts.length) return;
  if (effView() === 'visual') { vis.insert(parts.join('\n\n')); return; }
  const v = editor.value, s = editor.selectionStart, e = editor.selectionEnd;
  const pre = s > 0 && v[s - 1] !== '\n' ? '\n' : '', post = e < v.length && v[e] !== '\n' ? '\n' : '';
  edit(s, e, pre + parts.join('\n') + post);
}
const blobToB64 = b => new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(String(r.result).split(',')[1] || ''); r.onerror = () => rej(r.error); r.readAsDataURL(b); });
const b64ToBlob = (b64, type) => { const bin = atob(b64), u = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i); return new Blob([u], { type }); };
const imageIdsIn = text => Array.from(text.matchAll(RE_IMG_REF), m => m[1]);
const imgIdCache = new Map();          // doc id -> {content, ids}: a folder's metadata is saved after every write
function imageIdsOf(doc) {
  const c = imgIdCache.get(doc.id);
  if (c && c.content === doc.content) return c.ids;
  const ids = doc.content.includes('(img:') ? imageIdsIn(doc.content) : [];
  imgIdCache.set(doc.id, { content: doc.content, ids });
  return ids;
}
// Images used by these texts, as {id, type, w, h, data(base64)} for a JSON backup.
async function exportImages(texts) {
  const out = [];
  for (const id of new Set(texts.flatMap(imageIdsIn))) {
    try { const rec = await IDB.get('images', id); if (rec) out.push({ id, type: rec.type, w: rec.w, h: rec.h, data: await blobToB64(rec.blob) }); } catch {}
  }
  return out;
}
async function importImages(list) {
  let n = 0;
  for (const im of list || []) {
    if (!im || typeof im.id !== 'string' || !/^[\w-]+$/.test(im.id) || typeof im.data !== 'string') continue;
    try {
      if (await IDB.get('images', im.id)) continue;
      const blob = b64ToBlob(im.data, typeof im.type === 'string' && /^image\//.test(im.type) ? im.type : 'image/png');
      await IDB.put('images', { id: im.id, blob, type: blob.type, w: im.w || 0, h: im.h || 0, size: blob.size, created: Date.now() });
      imgUrls.delete(im.id); n++;
    } catch {}
  }
  return n;
}
// Remove stored images no document (trash included) or saved version refers to any more.
async function imageGC() {
  try {
    const keys = await IDB.keys('images');
    if (!keys.length) return;
    const used = new Set(docs.flatMap(d => imageIdsIn(d.content)));
    // Also those of browser storage while a folder is open, and those of every folder workspace.
    if (FS) for (const d of readJSON(K_DOCS, []) || []) if (d && typeof d.content === 'string') imageIdsIn(d.content).forEach(id => used.add(id));
    for (const w of wsSaved()) for (const id of (readJSON(wsMetaKey(w.id), {}) || {}).imgs || []) used.add(id);
    for (const r of await IDB.getAll('history')) for (const id of imageIdsIn(r.content)) used.add(id);
    const stale = [];
    for (const id of keys) if (!used.has(id)) { const rec = await IDB.get('images', id); if (rec && Date.now() - rec.created > 3600e3) stale.push(id); }
    if (stale.length) await IDB.delMany('images', stale);
  } catch {}
}
$('#imgInput').addEventListener('change', () => { const f = Array.from($('#imgInput').files), im = visSwap; $('#imgInput').value = ''; visSwap = null; if (im && im.isConnected && f.length) swapImage(im, f[0]); else insertImages(f); });
$('#imgInput').addEventListener('cancel', () => { visSwap = null; });
// Choose pictures from the device: to put in, or one in the place of `im`.
function askPictures(im = null) { visSwap = im; $('#imgInput').multiple = !im; $('#imgInput').click(); }
async function swapImage(im, f) {
  try { const src = FS ? await fsStoreImage(f, active) : 'img:' + await storeImage(f); vis.focus(); if (!vis.setPicture(im, { src })) toast('The text has changed since. Choose the picture again.'); }
  catch { toast(FS ? 'Could not save that image in the folder.' : 'Could not add that image.'); }
}


/* =====================================================================
   Export one document as a standalone, styled HTML file: the preview's
   CSS and the current theme's colours inlined, local images embedded.
   ===================================================================== */
// The stylesheet, overview and search every HTML export shares live in htmlexport.js.
const exportNavList = navList;
// Headings (h1–h3 with ids) of a rendered box, for the overview; `skip` leaves out a first
// heading that only repeats the document's title.
function exportHeads(box, skip) {
  const hs = [...box.querySelectorAll('h1[id],h2[id],h3[id]')].filter(h => !h.closest('.embed'))
    .map(h => ({ level: +h.tagName[1], id: h.id, text: h.textContent.trim() }));
  if (skip && hs.length && hs[0].text.toLowerCase() === skip.trim().toLowerCase()) hs.shift();
  return hs;
}
// Local pictures in rendered Markdown (stored img: ids, a folder's relative paths) become data URIs.
// Returns how many could not be found.
async function inlineImages(box, doc) {
  let missing = 0;
  // Remote pictures: kept as links to the other site when the document allows them, else a link.
  const ok = remoteOk(doc);
  for (const im of box.querySelectorAll('img[data-remote]')) {
    const u = im.dataset.remote;
    im.classList.remove('remote-img', 'missing-img');
    if (im.dataset.alt != null) { im.alt = im.dataset.alt; delete im.dataset.alt; }
    im.removeAttribute('data-remote');
    if (ok) { im.setAttribute('src', u); continue; }
    const a = document.createElement('a');
    a.href = u; a.textContent = im.alt || u;
    im.replaceWith(a);
  }
  for (const im of box.querySelectorAll('img[data-img]')) {
    const id = im.dataset.img;
    im.removeAttribute('data-img'); im.removeAttribute('loading');
    try {
      const rec = await IDB.get('images', id);
      if (rec && rec.blob) { im.src = `data:${rec.type || rec.blob.type || 'image/png'};base64,${await blobToB64(rec.blob)}`; continue; }
    } catch {}
    missing++; im.alt = (im.alt ? im.alt + ' ' : '') + '(image not found)';
  }
  for (const im of box.querySelectorAll('img[data-rel]')) {
    const rel = im.dataset.rel;
    im.removeAttribute('data-rel'); im.removeAttribute('loading');
    try {
      const r = await fsImgFile(rel, doc);
      if (r) { im.src = `data:${r.file.type || 'image/png'};base64,${await blobToB64(await fileBlob(r.file))}`; continue; }
    } catch {}
    im.setAttribute('src', rel); missing++;
  }
  return missing;
}
/* Copy as rich text (copyRich(): ⋯ menu, palette, Ctrl+Shift+C / ⌘⇧C): the selection (the editor's
   Markdown, or what is selected in the preview), else the whole document, as formatted HTML for
   email, Google Docs or Word, plus the Markdown as plain text. Pasted HTML keeps no stylesheet, so
   it is rendered off screen in light colours (.rc-light) and the look that matters is inlined from
   computed styles (colours, backgrounds, borders, padding, code fonts); classes, ids, buttons and
   icons go. Diagrams become PNG images, pictures data URIs, [[links]] their text, task boxes ☐ / ☑
   and folded callouts open boxes. The clipboard is written at once with promised blobs, so the
   browser still counts it as part of the click or key press while the images are made. */
function copyRich() {
  if (!active) return;
  flushSave();
  const doc = active, md = mdOpts(doc), box = document.createElement('div');
  let plain = withoutComments(doc.content), part = false, own = '';
  const sel = getSelection(), inPv = sel && sel.rangeCount && !sel.isCollapsed && (effView() === 'visual' ? visualEl : preview).contains(sel.anchorNode) && effView() !== 'edit';
  if (inPv) {
    const r = sel.getRangeAt(0);
    box.append(r.cloneContents());
    plain = sel.toString(); part = true;
    try { own = effView() === 'visual' ? vis.taken(r).md : markdownOf(r, pvBlocks.map(x => x.el), active.content, mdOpts(active))?.md; } catch {}
  } else if (document.activeElement === editor && editor.selectionStart !== editor.selectionEnd) {
    plain = unfoldText(editor.value.slice(editor.selectionStart, editor.selectionEnd)); part = true;
    box.innerHTML = MD.parse(plain, md).html;
  } else box.innerHTML = MD.parse(doc.content, md).html;
  keepBoard(plain, inPv ? own : plain);           // (pasted here it is the Markdown again, not pictures of its diagrams)
  box.className = 'md rc-light';
  box.style.cssText = 'position:fixed;left:-10000px;top:0;width:760px;pointer-events:none';
  document.body.append(box);
  const html = richHtml(box, doc).finally(() => box.remove());
  const done = () => toast(part ? 'Selection copied with formatting' : 'Document copied with formatting');
  if (navigator.clipboard && window.ClipboardItem) {
    const item = new ClipboardItem({
      'text/html': html.then(h => new Blob([h], { type: 'text/html' })),
      'text/plain': new Blob([plain], { type: 'text/plain' }),
    });
    navigator.clipboard.write([item]).then(done, () => toast('Could not copy to the clipboard.'));
    return;
  }
  // No ClipboardItem: a copy event, once the HTML is ready (the browser may refuse it by then).
  html.then(h => {
    const on = e => { e.clipboardData.setData('text/html', h); e.clipboardData.setData('text/plain', plain); e.preventDefault(); };
    document.addEventListener('copy', on, { once: true });
    const ok = document.execCommand('copy');
    document.removeEventListener('copy', on);
    if (ok) done(); else toast('Could not copy to the clipboard.');
  });
}
const RC_PROPS = ['color', 'background-color', 'border-top', 'border-right', 'border-bottom', 'border-left', 'border-radius', 'padding', 'margin-top', 'margin-bottom'];
async function richHtml(box, doc) {
  // What the preview's own markup adds: zoom bars, copy buttons, image wrappers, icons.
  box.querySelectorAll('.cb-bar,.mmd-bar,.mf-zoom,.img-fold,.img-bar,.img-bg,.callout-title svg,.mmd-err').forEach(el => el.remove());
  box.querySelectorAll('.img-box').forEach(el => el.replaceWith(...el.childNodes));
  // Diagrams: from source (in a copied selection the preview's drawn copy is used as it is).
  renderDiagrams(box, null);
  for (const mmd of box.querySelectorAll('.mmd')) {
    const svg = mmd.querySelector('svg.mm-svg');
    if (!svg) { mmd.remove(); continue; }
    svg.removeAttribute('style'); svg.style.transform = '';
    const w = +svg.getAttribute('width'), h = +svg.getAttribute('height');
    const img = document.createElement('img');
    try { img.src = await svgPngUrl(svg, w, h); } catch { mmd.remove(); continue; }
    const k = Math.min(1, 680 / w);
    img.width = Math.round(w * k); img.height = Math.round(h * k);
    img.alt = svg.getAttribute('aria-label') || 'Diagram';
    const p = document.createElement('p'); p.append(img);
    mmd.replaceWith(p);
  }
  box.querySelectorAll('a.wikilink').forEach(a => a.replaceWith(document.createTextNode(a.textContent)));
  box.querySelectorAll('input[type=checkbox]').forEach(cb => {
    const t = document.createTextNode(cb.checked ? '☑ ' : '☐ '), next = cb.nextElementSibling, li = cb.closest('li');
    if (next && next.tagName === 'P' && cb.nextSibling === next) next.prepend(t); else cb.after(t);
    cb.remove();
    if (li) li.dataset.task = '';
  });
  for (const d of box.querySelectorAll('details')) {
    const div = document.createElement('div');
    for (const a of d.attributes) if (a.name !== 'open') div.setAttribute(a.name, a.value);
    for (const c of [...d.childNodes]) {
      if (c.nodeName === 'SUMMARY') { const t = document.createElement('div'); t.className = c.className; t.append(...c.childNodes); div.append(t); }
      else div.append(c);
    }
    d.replaceWith(div);
  }
  await inlineImages(box, doc);
  // Inline the look, from the light-coloured copy, where it differs from plain text.
  const base = getComputedStyle(box).color;
  const els = [...box.querySelectorAll('*')];
  const styles = els.map(el => {
    if (el.closest('pre') && el.tagName !== 'PRE') return '';
    const cs = getComputedStyle(el), out = [];
    for (const p of RC_PROPS) {
      const v = cs.getPropertyValue(p);
      if (p === 'color' ? v === base : p === 'background-color' ? /rgba\(0, 0, 0, 0\)|transparent/.test(v) : p.startsWith('border-') && p !== 'border-radius' ? /^0px/.test(v) || /none/.test(v) : /^0px( 0px)*$/.test(v)) continue;
      out.push(`${p}:${v}`);
    }
    if (/^(PRE|CODE|KBD)$/.test(el.tagName)) out.push(`font-family:${cs.fontFamily}`, `font-size:${cs.fontSize}`);
    if (el.tagName === 'PRE') out.push('white-space:pre-wrap');
    if (el.tagName === 'TABLE') out.push('border-collapse:collapse');
    if (/^(TH|TD)$/.test(el.tagName) && cs.textAlign !== 'start' && cs.textAlign !== 'left') out.push(`text-align:${cs.textAlign}`);
    if (+cs.fontWeight >= 600 && !/^(H[1-6]|B|STRONG|TH)$/.test(el.tagName) && !el.closest('b,strong,h1,h2,h3,h4,h5,h6,th')) out.push(`font-weight:${cs.fontWeight}`);
    if (el.dataset.task != null) out.push('list-style:none');
    if (cs.textDecorationLine.includes('line-through') && !/^(DEL|S)$/.test(el.tagName) && !el.closest('del,s')) out.push('text-decoration:line-through');
    return out.join(';');
  });
  els.forEach((el, k) => {
    for (const a of [...el.attributes]) if (!/^(href|src|alt|width|height|colspan|rowspan|start|title)$/.test(a.name)) el.removeAttribute(a.name);
    if (styles[k]) el.setAttribute('style', styles[k]);
  });
  box.querySelectorAll('button,svg').forEach(el => el.remove());
  return `<meta charset="utf-8"><div style="color:${base}">${box.innerHTML}</div>`;
}
// A rendered diagram as a PNG data URL at twice its size, on a white background.
function svgPngUrl(svgEl, w, h) {
  return new Promise((res, rej) => {
    const url = URL.createObjectURL(new Blob([mmStandalone(svgEl)], { type: 'image/svg+xml' }));
    const img = new Image();
    img.onload = () => {
      const c = document.createElement('canvas');
      c.width = Math.ceil(w * 2); c.height = Math.ceil(h * 2);
      const g = c.getContext('2d');
      g.scale(2, 2); g.drawImage(img, 0, 0, w, h);
      URL.revokeObjectURL(url);
      res(c.toDataURL('image/png'));
    };
    img.onerror = () => { URL.revokeObjectURL(url); rej(new Error('diagram')); };
    img.src = url;
  });
}
// A document rendered for export: diagrams drawn, local images inlined, editor-only bits removed.
// wiki(a) handles each [[link]] (by default: replaced by its text, as the target only exists here).
async function exportBox(doc, wiki) {
  const box = document.createElement('div');
  box.innerHTML = MD.parse(doc.content, mdOpts(doc)).html;
  renderDiagrams(box, null);
  box.querySelectorAll('.cb-bar,.mmd-bar').forEach(el => el.remove());
  box.querySelectorAll('[data-ln]').forEach(el => el.removeAttribute('data-ln'));
  // In-page links to headings ([TOC], #slug links) point at the h- prefixed ids.
  box.querySelectorAll('a[href^="#"]:not(.wikilink)').forEach(a => {
    const id = decodeURIComponent(a.getAttribute('href').slice(1));
    if (id && !box.querySelector('#' + CSS.escape(id)) && box.querySelector('#' + CSS.escape('h-' + id))) a.setAttribute('href', '#h-' + id);
  });
  box.querySelectorAll('[data-line]').forEach(el => el.removeAttribute('data-line'));
  box.querySelectorAll('input[type=checkbox]').forEach(el => { el.disabled = true; el.removeAttribute('data-line'); });
  box.querySelectorAll('.tag').forEach(el => { el.removeAttribute('role'); el.removeAttribute('tabindex'); });
  box.querySelectorAll('a.wikilink').forEach(a => {
    if (wiki && wiki(a)) return;
    const sp = document.createElement('span');
    sp.className = a.className; sp.textContent = a.textContent; sp.title = a.dataset.wl;
    a.replaceWith(sp);
  });
  const missing = await inlineImages(box, doc);
  return { box, missing };
}
const exportPage = (title, body, css = '', nav = '', searchLabel = 'Search this document') =>
  exportPageOf({ title, body, css, nav, cssSrc: CSS_SOURCE.textContent, lang: document.documentElement.lang || 'en', searchLabel });
async function exportHtml(doc, noted) {
  if (!doc) return;
  flushSave();
  const { box, missing } = await exportBox(doc);
  if (noted) box.insertAdjacentHTML('beforeend', commentsHtml(doc.content));
  const nav = exportNavList(exportHeads(box));
  download(fileNameOf(doc, '.html'), await exportPage(titleOf(doc), box.innerHTML, '', nav), 'text/html');
  toast(missing ? `Exported as HTML (${missing} ${missing === 1 ? 'image was' : 'images were'} not found)` : 'Exported as HTML');
}
/* Several documents in one HTML file (the selection bar's Export → HTML), in the order given (the
   order they were selected): a table of contents, then each document in <section id="dN">, starting on a
   new page when printed. Heading and footnote ids get the "dN-" prefix so documents cannot clash, and
   their #links with them; a [[link]] to another exported document (or its heading) jumps there, others
   become text. */
async function exportHtmlMany(list) {
  if (!list.length) return;
  flushSave();
  const at = new Map(list.map((d, k) => [d, k]));
  const parts = [], navItems = [];
  let missing = 0;
  for (const [k, doc] of list.entries()) {
    const pre = `d${k}-`, own = /^(h|fn|fnref)-/;
    const { box, missing: m } = await exportBox(doc, a => {
      const t = a.dataset.wl, target = t ? docByTitle(t) : doc;
      if (!target || !at.has(target)) return false;
      const j = at.get(target), h = a.dataset.wh && headingOf(target, a.dataset.wh);
      a.setAttribute('href', '#d' + j + (h ? `-h-${h.id}` : ''));
      a.removeAttribute('title'); a.classList.remove('missing');
      return true;
    });
    missing += m;
    box.querySelectorAll('[id]').forEach(el => { if (own.test(el.id)) el.id = pre + el.id; });
    box.querySelectorAll('a[href^="#"]:not(.wikilink)').forEach(a => {
      const id = decodeURIComponent(a.getAttribute('href').slice(1));
      if (own.test(id)) a.setAttribute('href', '#' + pre + id);
    });
    navItems.push({ level: 1, id: 'd' + k, text: titleOf(doc), cls: 'mdx-doc' }, ...exportHeads(box, titleFull(doc)).map(h => ({ ...h, level: h.level + 1 })));
    parts.push(`<section class="doc-part" id="d${k}" data-mdx-title="${esc(titleOf(doc))}">\n${box.innerHTML}\n</section>`);
  }
  const toc = `<nav class="doc-toc mdx-skip" aria-label="Contents"><h1>Contents</h1><ol>${list.map((d, k) => `<li><a href="#d${k}">${esc(titleOf(d))}</a></li>`).join('')}</ol></nav>`;
  const css = `
.doc-part{margin-top:3.5em;padding-top:2.5em;border-top:1px solid var(--border)}
.doc-toc ol{padding-left:1.4em}
.doc-toc + .doc-part{margin-top:0;padding-top:0;border-top:0}
@media print{.doc-part{break-before:page;margin-top:0;padding-top:0;border-top:0}}`;
  const name = `md-editor-${list.length}-documents-${isoDate()}`;
  download(name + '.html', await exportPage(`${list.length} documents`, toc + '\n' + parts.join('\n'), css, exportNavList(navItems), 'Search these documents'), 'text/html');
  toast(`Exported ${list.length} documents as one HTML file` + (missing ? ` (${missing} ${missing === 1 ? 'image was' : 'images were'} not found)` : ''));
}



/* =====================================================================
   Templates (documents in a top-level "Templates" folder) and Today's note
   (named after today's ISO date, in a top-level "Daily" folder).
   Placeholders: {{date}} {{time}} {{title}} (asked for) {{cursor}}.
   ===================================================================== */
const rootFolderNamed = name => liveFolders().find(f => !parentOf(f) && f.name.trim().toLowerCase() === name.toLowerCase()) || null;
function ensureRootFolder(name) {
  let f = rootFolderNamed(name);
  if (!f) { f = makeFolder(name, null); folders.push(f); saveFolders(); }
  return f.id;
}
// In loops over documents pass the Templates folder (templatesFolder()) as `t`: looking it up per document is slow.
// The repo's templates folder (the server's [site] templates, "templates" by default): its pages are
// offered as templates, apart from a README.md there (which explains the folder).
const TEMPLATES_DIR = config.templates || 'templates';
const templatesFolder = () => rootFolderNamed(TEMPLATES_DIR);
const isTemplate = (d, t = templatesFolder()) => !!t && !!d.folder && folderChain(d.folder).includes(t.id);
const templateDocs = () => { const t = templatesFolder(); return sortedDocs().filter(d => isTemplate(d, t) && !/(^|\/)readme\.md$/i.test(d._path || '')).sort((a, b) => titleFull(a).localeCompare(titleFull(b), undefined, { numeric: true, sensitivity: 'base' })); };
const pad2 = n => String(n).padStart(2, '0');
const isoDate = (d = new Date()) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
function fillTemplate(text, title) {
  const now = new Date();
  const out = text
    .replace(/\{\{\s*date\s*\}\}/gi, isoDate(now))
    .replace(/\{\{\s*time\s*\}\}/gi, `${pad2(now.getHours())}:${pad2(now.getMinutes())}`)
    .replace(/\{\{\s*title\s*\}\}/gi, () => title || '');
  const at = out.search(/\{\{\s*cursor\s*\}\}/i);
  const clean = out.replace(/\{\{\s*cursor\s*\}\}/gi, '');
  return { text: clean, caret: at >= 0 ? at : clean.length };
}
// Where new documents from a template go: the current folder, but never into Templates.
const newDocFolder = () => (active && !isTemplate(active) ? folderOf(active) : null);
async function newFromTemplate(tpl, folder = newDocFolder()) {
  let title = '';
  if (/\{\{\s*title\s*\}\}/i.test(tpl.content)) {
    const t = await promptDialog('Title for the new document', 'Title', 'Create');
    if (t == null) return;
    title = t.trim();
  }
  const { text, caret } = fillTemplate(tpl.content, title);
  newDoc(text, folder, caret);
}
function saveAsTemplate(d) {
  const fid = ensureRootFolder(TEMPLATES_DIR);
  const copy = makeDoc(withoutComments(d.content), fid);
  docs.push(copy); saveDocsNow(); renderList();
  toast(`Saved “${titleOf(d)}” as a template`, { label: 'Open', fn: () => openDoc(copy.id) });
}
function createSampleTemplate() {
  const fid = ensureRootFolder(TEMPLATES_DIR);
  newDoc('# {{title}}\n\n_Created {{date}} at {{time}}_\n\n{{cursor}}\n', fid, 2);
  toast('Edit this template; {{title}}, {{date}}, {{time}} and {{cursor}} are filled in when it is used.');
}
function pickTemplate(folder) {
  if (!templateDocs().length) {
    confirmDialog('No templates yet', `Templates are the pages in the “${TEMPLATES_DIR}” folder. Create a first one to start from?`, 'Create template', false)
      .then(ok => { if (ok) createSampleTemplate(); });
    return;
  }
  openSwitcher('', { kind: 'tpl', folder });
}
async function openToday() {
  const date = isoDate();
  const existing = docByTitle(date);
  if (existing) { if (trashView) setTrashView(false); openDoc(existing.id, { focus: true }); return; }
  const fid = ensureRootFolder('daily');
  const tpl = templateDocs().find(d => titleFull(d).trim().toLowerCase() === 'daily');
  let { text, caret } = tpl ? fillTemplate(tpl.content, date) : { text: '', caret: 0 };
  if (tpl) {
    // A "Daily" template's own heading would be "Daily": make sure the note is titled by the date.
    const lines = text.split('\n'), k = lines.findIndex(l => l.trim());
    if (k >= 0 && /^\s{0,3}#{1,6}\s+daily\s*#*\s*$/i.test(lines[k])) { const old = lines[k]; lines[k] = '# ' + date; caret += lines[k].length - old.length; text = lines.join('\n'); }
  }
  if (titleFull(text) !== date) { const head = `# ${date}\n\n`; text = head + text; caret += head.length; }
  newDoc(text, fid, Math.min(caret, text.length));
}

/* =====================================================================
   Quick switcher (Ctrl/Cmd+P): documents and folders, recent documents
   when empty, "> " for commands and "# " for headings in this document.
   ===================================================================== */
const qsDlg = $('#qsDialog'), qsInput = $('#qsInput'), qsList = $('#qsList');
let qsItems = [], qsSel = 0, qsPick = null;   // qsPick: {kind:'tpl', folder} while choosing a template
const COMMANDS = () => [
  { label: 'New document', icon: 'plus', hint: combo('mod', 'alt', 'N'), run: () => newDoc() },
  { label: 'New folder', icon: 'folder-plus', run: () => newFolder(null) },
  { label: "Today's note", icon: 'file', hint: combo('mod', 'alt', 'D'), run: openToday },
  { label: 'New from template…', icon: 'copy', run: () => setTimeout(() => pickTemplate(newDocFolder())) },
  active && !isTemplate(active) && { label: 'Save document as template', icon: 'copy', run: () => saveAsTemplate(active) },
  active && { label: 'Find and replace', icon: 'replace', hint: isMac ? combo('mod', 'alt', 'F') : combo('mod', 'H'), run: () => { if (effView() === 'preview') setView(narrowMQ.matches ? 'edit' : 'split'); setTimeout(() => openFind(true)); } },
  active && { label: 'Format document', icon: 'format', hint: combo('shift', 'alt', 'F'), run: () => setTimeout(formatAnywhere) },
  active && !/^(?:preview|visual)$/.test(effView()) && { label: 'Indent lines', icon: 'indent', hint: combo('mod', ']'), run: () => setTimeout(() => { editor.focus(); runCmd('indent'); }) },
  active && !/^(?:preview|visual)$/.test(effView()) && { label: 'Outdent lines', icon: 'outdent', hint: combo('mod', '['), run: () => setTimeout(() => { editor.focus(); runCmd('outdent'); }) },
  active && !/^(?:preview|visual)$/.test(effView()) && { label: 'Fold all sections', icon: 'chev', run: () => setTimeout(() => withEditor(foldAll)) },
  active && effView() === 'visual' && { label: 'Fold all sections', icon: 'chev', run: () => setTimeout(() => { vis.focus(); if (vis.foldAll(true)) visTell('All sections folded.'); else toast('No headings to fold.'); }) },
  active && effView() === 'visual' && vis.hasFolds() && { label: 'Unfold all', icon: 'chev', run: () => setTimeout(() => { vis.focus(); vis.foldAll(false); visTell('All sections shown.'); }) },
  active && effView() !== 'visual' && hasFolds(editor.value) && { label: 'Unfold all', icon: 'chev', run: () => setTimeout(() => withEditor(unfoldAll)) },
  liveFolders().length > 0 && { label: 'Collapse all folders', icon: 'collapse', run: () => collapseAllFolders(true) },
  liveFolders().length > 0 && { label: 'Expand all folders', icon: 'folder', run: () => collapseAllFolders(false) },
  hasImages(active) && { label: 'Collapse all images', icon: 'image', run: () => imgcAll(true) },
  hasImages(active) && { label: 'Expand all images', icon: 'image', run: () => imgcAll(false) },
  hasImages(active) && { label: settings.imgBg ? 'Image backgrounds: follow theme' : `Image backgrounds: ${themeDark() ? 'white' : 'black'}`, icon: 'contrast', run: toggleImgBg },
  hasRemote(active) && { label: remoteOk(active) ? 'Block remote images in this document' : 'Load remote images in this document', icon: 'image', run: () => setRemote(active, !remoteOk(active)) },
  { label: mmCurveLabel(), icon: 'diagram', run: toggleMmCurve },
  active && { label: 'Focus mode', icon: 'focus', hint: combo('mod', 'shift', 'F'), run: () => setFocus(true) },
  active && { label: 'Version history', icon: 'history', run: openHistory },
  active && hasGit && { label: changesOn ? 'Hide changes' : 'Changes in this page', icon: 'diff', run: () => setChanges(!changesOn) },
  active && { label: 'Comment', icon: 'comment', hint: combo('mod', 'alt', 'M'), run: () => setTimeout(commentHere) },
  active && { label: commentsOn ? 'Hide comments' : 'Comments on this page', icon: 'comment', run: () => setComments(!commentsOn) },
  hasGit && !ownBranch && !helping() && { label: 'All changed pages', icon: 'diff', run: () => allChanges(active && active._path) },
  canAsk() && { label: 'Ask for a review', icon: 'review', run: () => publish(true) },
  { label: 'Link graph', icon: 'graph', hint: combo('mod', 'alt', 'G'), run: openGraph },
  active && { label: active.goal ? 'Change word goal…' : 'Set word goal…', icon: 'target', run: setGoal },
  active && { label: 'View: Visual', icon: 'file', run: () => setView('visual') },
  active && effView() === 'visual' && { label: 'Page details', icon: 'file', run: () => setTimeout(() => visDetails.show()) },
  active && !narrowMQ.matches && { label: 'View: Markdown', icon: 'file', run: () => setView('edit') },
  active && !narrowMQ.matches && { label: 'View: Split', icon: 'file', run: () => setView('split') },
  active && { label: 'View: Preview', icon: 'file', hint: combo('mod', 'alt', 'P'), run: () => setView('preview') },
  active && { label: 'Rename document…', icon: 'file', hint: 'F2', run: () => renameDoc(active.id) },
  active && { label: 'Close tab', icon: 'x', hint: isMac ? combo('ctrl', 'W') : combo('alt', 'W'), run: () => closeTab(active.id) },
  active && tabs.length > 1 && { label: 'Close other tabs', icon: 'x', run: () => closeTabs(tabs.filter(x => x !== active.id)) },
  tabs.length > 0 && { label: 'Close all tabs', icon: 'x', run: () => closeTabs(tabs.slice()) },
  tabClosed.length > 0 && { label: 'Reopen closed tab', icon: 'restore', hint: isMac ? combo('ctrl', 'shift', 'T') : combo('alt', 'shift', 'T'), run: reopenTab },
  tabs.length > 1 && { label: 'Next tab', icon: 'chev', hint: combo('ctrl', 'alt', '→'), run: () => stepTab(1) },
  tabs.length > 1 && { label: 'Previous tab', icon: 'chev', hint: combo('ctrl', 'alt', '←'), run: () => stepTab(-1) },
  active && tabPreview === active.id && { label: 'Keep tab open', icon: 'pin', run: () => tabKeep(active.id) },
  active && { label: active.pinned ? 'Unpin document' : 'Pin document', icon: 'pin', run: () => togglePin(active.id) },
  active && { label: 'Move document to…', icon: 'folder', run: () => openMoveDialog({ type: 'doc', id: active.id }) },
  active && { label: 'Duplicate document', icon: 'copy', run: () => duplicateDoc(active.id) },
  active && { label: 'Export as HTML', icon: 'file', run: () => exportHtml(active) },
  active && { label: 'Download .md', icon: 'download', run: () => download(fileNameOf(active, '.md'), active.content, 'text/markdown') },
  active && { label: 'Print / save as PDF', icon: 'print', run: () => printDoc() },
  active && hasComments(active) && { label: 'Export as HTML, with the comments', icon: 'comment', run: () => exportHtml(active, true) },
  active && hasComments(active) && { label: 'Print with the comments', icon: 'comment', run: () => printDoc(true) },
  standalone && { label: settings.commentName ? `Change your name for comments (${settings.commentName})` : 'Your name for comments', icon: 'comment', run: () => comments.rename() },
  active && { label: 'Copy as rich text', icon: 'copy', hint: combo('mod', 'shift', 'C'), run: copyRich },
  active && { label: 'Present as slides', icon: 'present', run: () => setTimeout(present) },
  active && { label: 'Present from this slide', icon: 'present-here', hint: combo('shift', 'F5'), run: (l => () => setTimeout(() => presentHere(l)))(presentLine()) },
  { label: apOn() ? 'Turn off auto-closing brackets and quotes' : 'Turn on auto-closing brackets and quotes', icon: 'code', run: toggleAutoPair },
  active && { label: 'Move document to trash', icon: 'trash', run: () => deleteDoc(active.id) },
  FS_OK && { label: 'Open folder…', icon: 'folder-plus', run: openFolder },
  FS_OK && FS && FS.id !== HOME_WS.id && { label: 'Switch to browser storage', icon: 'file', run: () => switchWorkspace(HOME_WS.id) },
  ...(FS_OK ? wsSaved().filter(w => !FS || w.id !== FS.id).map(w => ({ label: 'Switch to folder: ' + w.name, icon: 'folder', run: () => switchWorkspace(w.id) })) : []),
  { label: 'Export backup (JSON)', icon: 'download', run: exportBackup },
  { label: 'Export Markdown files (.zip)', icon: 'download', run: exportAllZip },
  !standalone && { label: 'Export the site as HTML (.zip)', icon: 'download', run: exportSiteZip },
  { label: 'Import…', icon: 'upload', run: () => pickFiles() },
  { label: 'Open trash', icon: 'trash', run: () => setTrashView(true) },
  ...Object.entries(SORTS).map(([k, v]) => ({ label: 'Sort by: ' + v, icon: k === sortKey() ? 'check' : 'sort', run: () => setSort(k) })),
  { label: 'Change theme', icon: 'auto', run: cycleTheme },
  { label: 'Toggle sidebar', icon: 'sidebar', run: toggleSidebar },
  { label: 'Keyboard shortcuts', icon: 'keyboard', run: showShortcuts },
  { label: 'Markdown guide (syntax reference)', icon: 'file', run: showMarkdownRef },
  { label: 'Mermaid guide (diagram syntax reference)', icon: 'diagram', run: showMermaidRef },
].filter(Boolean);
// Every word must appear; earlier and word-start matches in the title rank higher.
function qsScore(title, extra, terms) {
  const t = title.toLowerCase(), x = (extra || '').toLowerCase();
  let score = 0;
  for (const w of terms) {
    const i = t.indexOf(w);
    if (i === 0) score += 12;
    else if (i > 0) score += /[\s\-_/([]/.test(t[i - 1]) ? 8 : 4;
    else if (x.includes(w)) score += 1;
    else return -1;
  }
  if (t === terms.join(' ')) score += 20;
  return score;
}
function qsRender() {
  const raw = qsInput.value, mode = qsPick ? 'tpl' : raw.startsWith('>') ? 'cmd' : raw.startsWith('#') ? 'head' : 'go';
  const q = (mode === 'go' ? raw : raw.slice(1)).trim().toLowerCase(), terms = q.split(/\s+/).filter(Boolean);
  const items = [];
  let head = '';
  if (mode === 'tpl') {
    head = 'Templates';
    for (const d of templateDocs()) { const t = titleFull(d), sc = terms.length ? qsScore(t, '', terms) : 0; if (sc >= 0) items.push({ kind: 'tpl', d, title: titleOf(d), sc }); }
    if (terms.length) items.sort((a, b) => b.sc - a.sc);
  } else if (mode === 'cmd') {
    for (const c of COMMANDS()) { const sc = terms.length ? qsScore(c.label, '', terms) : 0; if (sc >= 0) items.push({ ...c, kind: 'cmd', title: c.label, sc }); }
    if (terms.length) items.sort((a, b) => b.sc - a.sc);
  } else if (mode === 'head') {
    if (active) headingsNow().forEach((h, i) => { const sc = terms.length ? qsScore(h.text, '', terms) : 0; if (sc >= 0) items.push({ kind: 'head', title: h.text, level: h.level, h, sc, i }); });
    if (terms.length) items.sort((a, b) => b.sc - a.sc || a.i - b.i);
  } else if (!terms.length) {
    // The other open tabs first (in tab order), then recent documents that have no tab.
    for (const id of tabs) { const d = tabDoc(id); if (d && d !== active) items.push({ kind: 'doc', d, title: titleOf(d), sec: 'Open tabs' }); }
    const rec = recentDocs().filter(d => d !== active && !tabs.includes(d.id));
    for (const d of (rec.length ? rec : sortedDocs().filter(d => d !== active && !tabs.includes(d.id))).slice(0, 8)) items.push({ kind: 'doc', d, title: titleOf(d), sec: 'Recent' });
  } else {
    const rank = new Map(recentDocs().map((d, i) => [d.id, i]));
    for (const d of liveDocs()) {
      const title = titleFull(d), path = folderOf(d) ? folderPath(d.folder) : '';
      const sc = qsScore(title, path, terms);
      if (sc >= 0) items.push({ kind: 'doc', d, title: titleOf(d), sc, r: tabs.includes(d.id) ? -1 : rank.has(d.id) ? rank.get(d.id) : 99 });
    }
    for (const f of liveFolders()) {
      const sc = qsScore(f.name, folderPath(parentOf(f)), terms);
      if (sc >= 0) items.push({ kind: 'folder', f, title: f.name, sc: sc + 0.5, r: 99 });
    }
    items.sort((a, b) => b.sc - a.sc || a.r - b.r || ((b.d ? b.d.updated : 0) - (a.d ? a.d.updated : 0)));
  }
  qsItems = items.slice(0, 50);
  qsSel = Math.min(qsSel, Math.max(0, qsItems.length - 1));
  const hi = t => (terms.length ? markTerms(t, terms) : esc(t));
  const row = (it, i) => {
    let lead, meta = '';
    if (it.kind === 'tpl') { lead = icon('copy'); meta = snippetOf(it.d).slice(0, 80); }
    else if (it.kind === 'doc') { lead = icon(it.d.pinned ? 'pin-fill' : 'file'); meta = [it.d === active ? 'Open, current' : tabs.includes(it.d.id) ? 'Open' : '', folderOf(it.d) ? folderPath(it.d.folder) : '', relTime(it.d.updated)].filter(Boolean).join(' · '); }
    else if (it.kind === 'folder') { lead = icon('folder'); meta = 'Folder' + (parentOf(it.f) ? ' in ' + folderPath(parentOf(it.f)) : ''); }
    else if (it.kind === 'head') lead = `<span class="qs-h">H${it.level}</span>`;
    else lead = icon(it.icon || 'command');
    return `<li><button type="button" class="qs-item" role="option" id="qs-${i}" data-i="${i}" aria-selected="${i === qsSel}" tabindex="-1">${lead}` +
      `<span class="qs-main"><span class="qs-title">${hi(it.title)}</span>${meta ? `<span class="qs-meta">${esc(meta)}</span>` : ''}</span>` +
      `${it.hint ? `<kbd>${esc(it.hint)}</kbd>` : ''}</button></li>`;
  };
  const empty = mode === 'head' && !active ? 'Open a document to jump to its headings.'
    : mode === 'head' ? (headingsNow().length ? 'No matching heading.' : 'This document has no headings.')
    : mode === 'cmd' ? 'No matching command.' : mode === 'tpl' ? 'No matching template.' : terms.length ? 'No matching document or folder.' : 'No documents yet.';
  let sec = head;
  qsList.innerHTML = qsItems.length ? (head ? `<li class="qs-head">${head}</li>` : '') + qsItems.map((it, i) => (it.sec && it.sec !== sec ? `<li class="qs-head">${esc(sec = it.sec)}</li>` : '') + row(it, i)).join('') : `<li class="qs-empty">${empty}</li>`;
  qsInput.setAttribute('aria-activedescendant', qsItems.length ? 'qs-' + qsSel : '');
}
function qsMove(dir) {
  if (!qsItems.length) return;
  qsSel = (qsSel + dir + qsItems.length) % qsItems.length;
  $$('.qs-item', qsList).forEach((b, i) => b.setAttribute('aria-selected', String(i === qsSel)));
  const el = qsList.querySelector(`[data-i="${qsSel}"]`);
  if (el) el.scrollIntoView({ block: 'nearest' });
  qsInput.setAttribute('aria-activedescendant', 'qs-' + qsSel);
}
function qsRun(i) {
  const it = qsItems[i];
  if (!it) return;
  qsDlg.close();
  const pick = qsPick; qsPick = null;
  if (it.kind === 'tpl') newFromTemplate(it.d, pick ? pick.folder : newDocFolder());
  else if (it.kind === 'doc') { if (trashView) setTrashView(false); openDoc(it.d.id, { focus: true }); }
  else if (it.kind === 'folder') revealFolder(it.f.id);
  else if (it.kind === 'head') goToHeading(it.h.id, it.h.line);
  else it.run();
}
function openSwitcher(prefix = '', pick = null) {
  closeMenu();
  if (document.querySelector('dialog[open]') && !qsDlg.open) return;
  qsPick = pick;
  qsInput.placeholder = pick ? 'Choose a template…' : 'Go to a document or folder…  > commands  # headings';
  qsInput.value = prefix; qsSel = 0;
  qsRender();
  if (!qsDlg.open) qsDlg.showModal();
  qsInput.focus();
  qsInput.setSelectionRange(prefix.length, prefix.length);
}
// Show a folder in the sidebar: clear filters, expand its parents (and it), scroll to it.
function revealFolder(fid) {
  if (search.value) { search.value = ''; setHlTerms(); }
  tagFilter = null; trashView = false;
  for (const x of folderChain(fid)) collapsed.delete(x);
  saveCollapsed();
  if (settings.sideTab !== 'docs') setSideTab('docs');
  if (narrowMQ.matches) openDrawer(); else if (!settings.sidebar) { settings.sidebar = true; saveSettings(); applySidebar(); }
  renderList();
  const li = folderLi(fid);
  if (li) { li.scrollIntoView({ block: 'center' }); li.querySelector('.folder-main').focus({ preventScroll: true }); li.classList.add('flash'); setTimeout(() => li.classList.remove('flash'), 1300); }
}
function setSort(k) {
  settings.sort = k; saveSettings(); renderList();
  toast('Sorted by ' + SORTS[k].toLowerCase().replace('a–z', 'A–Z'));
}
qsInput.addEventListener('input', () => { qsSel = 0; qsRender(); });
qsInput.addEventListener('keydown', e => {
  if (e.isComposing) return;
  if (e.key === 'ArrowDown') { e.preventDefault(); qsMove(1); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); qsMove(-1); }
  else if (e.key === 'Enter') { e.preventDefault(); qsRun(qsSel); }
});
qsList.addEventListener('mousedown', e => e.preventDefault());
qsList.addEventListener('click', e => { const b = e.target.closest('.qs-item'); if (b) qsRun(+b.dataset.i); });
qsDlg.addEventListener('click', e => { if (e.target === qsDlg) qsDlg.close(); });
qsDlg.addEventListener('close', () => { qsPick = null; });
$('#sortBtn').addEventListener('click', e => openMenu(e.currentTarget, Object.entries(SORTS).map(([k, v]) => ({ label: v, icon: k === sortKey() ? 'check' : 'none', action: () => setSort(k) }))));
$('#sortBtn').title = 'Sort documents';


/* =====================================================================
   Multi-select: a Select mode with checkboxes (touch-friendly), plus
   Ctrl/Cmd-click and Shift-click on desktop. Acts on documents.
   ===================================================================== */
let selecting = false, selAnchor = null;
const selected = new Set();
function setSelecting(on) {
  selecting = on;
  if (!on) { selected.clear(); selAnchor = null; }
  else if (trashView) trashView = false;
  if (on && settings.sideTab !== 'docs') setSideTab('docs');
  renderList();
}
function renderSelBar() {
  for (const id of [...selected]) if (!docs.some(d => d.id === id && !d.deleted)) selected.delete(id);
  docList.classList.toggle('selecting', selecting);
  $('#selectBtn').setAttribute('aria-pressed', String(selecting));
  $('#selBar').hidden = !selecting;
  if (!selecting) return;
  const n = selected.size, ds = [...selected].map(id => docs.find(d => d.id === id));
  $('#selCount').textContent = n ? `${n} selected` : 'Select documents';
  $$('#selBar [data-sel]').forEach(b => { b.disabled = !n; });
  const allPinned = n && ds.every(d => d.pinned);
  $('#selBar [data-sel="pin"] span').textContent = allPinned ? 'Unpin' : 'Pin';
  const vis = visibleDocIds();
  $('#selAll').textContent = vis.length && vis.every(id => selected.has(id)) ? 'Select none' : 'Select all';
}
const visibleDocIds = () => [...new Set($$('.doc:not(.trashed)', docList).map(li => li.dataset.id))];
function toggleSelect(id, range) {
  if (range && selAnchor) {
    const ids = visibleDocIds(), a = ids.indexOf(selAnchor), b = ids.indexOf(id);
    if (a >= 0 && b >= 0) { for (const x of ids.slice(Math.min(a, b), Math.max(a, b) + 1)) selected.add(x); renderList(); return; }
  }
  if (selected.has(id)) selected.delete(id); else selected.add(id);
  selAnchor = id;
  renderList();
}
const selDocs = () => [...selected].map(id => docs.find(d => d.id === id && !d.deleted)).filter(Boolean);
function trashMany(list) {
  if (!list.length) return;
  const now = Date.now(), wasActive = active && list.includes(active);
  if (wasActive) flushSave();
  for (const d of list) { d.deleted = true; d.deletedAt = now; d.trashedWith = null; }
  saveDocsNow();
  setSelecting(false);
  if (wasActive) tabGone(); else renderList();
  toast(`Moved ${list.length} ${list.length === 1 ? 'document' : 'documents'} to the trash`, {
    label: 'Undo', fn: () => {
      const t = Date.now();
      for (const d of list) if (d.deleted && d.deletedAt === now) { d.deleted = false; d.deletedAt = t; if (d.folder && !liveFolderId(d.folder)) { d.folder = null; d.movedAt = t; } }
      saveDocsNow();
      renderList();
    },
  });
}
function pinMany(list) {
  const pin = !list.every(d => d.pinned), now = Date.now();
  for (const d of list) setPinned(d, pin, now);
  saveDocsNow(); renderList();
  toast(`${pin ? 'Pinned' : 'Unpinned'} ${list.length} ${list.length === 1 ? 'document' : 'documents'}`);
}
// Adds #tag to each document: on its last line when that line holds only tags, else on a new line.
async function tagMany(list) {
  const tf = templatesFolder();
  const known = [...new Set(liveDocs().filter(d => !isTemplate(d, tf)).flatMap(d => [...tagsOf(d)]))].sort();
  const raw = await promptDialog(`Add a tag to ${list.length} ${list.length === 1 ? 'document' : 'documents'}`, 'tag', 'Add tag', known);
  if (raw == null) return;
  const tag = raw.trim().replace(/^#+/, '').replace(/\s+/g, '-').replace(/[^\p{L}\p{N}_\/-]/gu, '').replace(/^[-/]+|[-/]+$/g, '');
  if (!tag || !/\p{L}/u.test(tag)) { toast('A tag needs at least one letter (letters, digits, - _ /).'); return; }
  const k = tag.toLowerCase(), now = Date.now();
  let n = 0;
  for (const d of list) {
    if (tagsOf(d).has(k)) continue;
    const own = d.content.split('\n'), c = MD.commentBlocks(own).pop(), end = c && !own.slice(c.b + 1).some(l => l.trim()) ? c.a : own.length;      // (before the page's comments)
    const body = own.slice(0, end).join('\n').replace(/\s+$/, ''), last = body.slice(body.lastIndexOf('\n') + 1);
    const onlyTags = /^(\s*#[\p{L}\p{N}_][\p{L}\p{N}_\/-]*)+\s*$/u.test(last) && !/^ {0,3}#{1,6}\s/.test(last);
    d.content = (onlyTags ? body + ' #' + tag : (body ? body + '\n\n' : '') + '#' + tag) + '\n' + (end < own.length ? '\n' + own.slice(end).join('\n') : '');
    d.updated = now; n++;
    if (d === active) { const s = editor.selectionStart, e = editor.selectionEnd; editor.value = d.content; editor.setSelectionRange(s, e); renderEditorHL(); renderPreview(); }
  }
  saveDocsNow(); renderList(); renderHeader();
  toast(n ? `Tagged ${n} ${n === 1 ? 'document' : 'documents'} #${tag}` : `All already tagged #${tag}`);
}
// Promise-based text prompt (null when cancelled).
function promptDialog(title, placeholder, okLabel, suggestions = [], value = '') {
  const dlg = $('#promptDialog'), inp = $('#promptInput');
  $('#promptTitle').textContent = title; $('#promptOk').textContent = okLabel;
  inp.value = value; inp.placeholder = placeholder;
  $('#promptList').innerHTML = suggestions.map(t => `<option value="${esc(t)}">`).join('');
  dlg.returnValue = '';
  dlg.showModal(); inp.focus(); if (value) inp.select();
  return new Promise(res => dlg.addEventListener('close', () => res(dlg.returnValue === 'ok' ? inp.value : null), { once: true }));
}
$('#promptDialog').addEventListener('click', e => { if (e.target === e.currentTarget) e.currentTarget.close('cancel'); });
// Enter in the field confirms (implicit submission would use the first button, Cancel).
$('#promptInput').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); $('#promptDialog').close('ok'); } });
$('#selectBtn').title = 'Select documents';
$('#selectBtn').addEventListener('click', () => setSelecting(!selecting));
$('#selDone').addEventListener('click', () => setSelecting(false));
$('#selAll').addEventListener('click', () => {
  const ids = visibleDocIds();
  if (ids.length && ids.every(id => selected.has(id))) selected.clear(); else ids.forEach(id => selected.add(id));
  renderList();
});
$('#selBar').addEventListener('click', e => {
  const b = e.target.closest('[data-sel]'); if (!b || b.disabled) return;
  const list = selDocs(); if (!list.length) return;
  const act = b.dataset.sel;
  if (act === 'move') openMoveDialog({ type: 'docs', ids: list.map(d => d.id) });
  else if (act === 'tag') tagMany(list);
  else if (act === 'pin') pinMany(list);
  else if (act === 'trash') trashMany(list);
  else if (act === 'export') openMenu(b, [
    { label: 'Markdown (.zip)', icon: 'download', action: () => exportZip(list, null, `md-editor-${list.length}-documents-${isoDate()}`, false) },
    { label: 'Export HTML', icon: 'file', action: () => exportHtmlMany(list) },
  ]);
});


/* =====================================================================
   Markdown export as .zip: documents as .md files in folders mirroring
   the sidebar, images in assets/ with the links rewritten to them.
   Hand-written ZIP writer: deflate via CompressionStream when available,
   stored otherwise; UTF-8 names.
   ===================================================================== */
const safeName = n => (n.replace(/[\\/:*?"<>|#\u0000-\u001f]+/g, '').replace(/\s+/g, ' ').trim().replace(/^\.+/, '').slice(0, 80) || 'Untitled');
const IMG_EXT = { 'image/webp': 'webp', 'image/jpeg': 'jpg', 'image/png': 'png', 'image/gif': 'gif', 'image/svg+xml': 'svg', 'image/avif': 'avif' };
// list: documents to export; base: folder id the paths are relative to (null = the top level).
async function exportZip(list, base, zipName, withFolders = true) {
  flushSave();
  if (!list.length) { toast('There are no documents to export.'); return; }
  const enc = new TextEncoder(), files = [], usedNames = new Set();
  const relDirs = id => { const chain = folderChain(id), i = base ? chain.indexOf(base) : -1; return (base ? (i < 0 ? [] : chain.slice(i + 1)) : chain); };
  const dirPath = id => relDirs(id).map(x => safeName(folderById(x).name)).join('/');
  const unique = path => { let p = path, n = 2; while (usedNames.has(p.toLowerCase())) p = path.replace(/(\.[^./]+)?$/, ` (${n++})$1`); usedNames.add(p.toLowerCase()); return p; };
  // Folder entries (also empty folders) for whole-library and folder exports.
  if (withFolders) {
    const scope = base ? subtreeFolders(base).filter(x => x !== base) : liveFolders().map(f => f.id);
    for (const fid of scope) {
      const dp = dirPath(fid);
      if (dp && !usedNames.has(dp.toLowerCase() + '/')) { usedNames.add(dp.toLowerCase() + '/'); files.push({ name: dp + '/', date: folderById(fid).updated }); }
    }
  }
  // Images used by these documents.
  const exts = new Map();
  for (const id of new Set(list.flatMap(d => imageIdsIn(d.content)))) {
    try {
      const rec = await IDB.get('images', id);
      if (!rec || !rec.blob) continue;
      const ext = IMG_EXT[rec.type || rec.blob.type] || 'png';
      exts.set(id, ext);
      files.push({ name: `assets/${id}.${ext}`, data: new Uint8Array(await rec.blob.arrayBuffer()), date: rec.created, store: true });
    } catch {}
  }
  for (const d of list) {
    const dir = dirPath(d.folder), path = unique((dir ? dir + '/' : '') + fileNameOf(d, '.md'));
    const up = '../'.repeat(dir ? dir.split('/').length : 0);
    const text = d.content.replace(RE_IMG_REF, (all, id) => (exts.has(id) ? `(${up}assets/${id}.${exts.get(id)})` : all));
    files.push({ name: path, data: enc.encode(text), date: d.updated });
  }
  const blob = await makeZip(files);
  saveBlob(blob, safeName(zipName) + '.zip');
  const n = list.length, m = exts.size;
  toast(`Exported ${n} ${n === 1 ? 'document' : 'documents'}${m ? ` and ${m} ${m === 1 ? 'image' : 'images'}` : ''} as .zip`);
}
// The whole site as static HTML pages with search (../site/export.js), from what was just saved.
async function exportSiteZip() {
  try {
    await saveAll();
    toast('Exporting the site…');
    const { exportSite } = await import('../site/export.js');
    const repo = config.title || HOME_WS.name;
    const r = await exportSite({ repoName: repo, lang: document.documentElement.lang || 'en', onProgress: t => toast(t) });
    saveBlob(r.blob, r.name);
    toast(`Exported ${r.pages} ${r.pages === 1 ? 'page' : 'pages'} as a site` + (r.missing ? ` (${r.missing} ${r.missing === 1 ? 'file' : 'files'} could not be read)` : ''));
  } catch (e) { toast('Could not export the site: ' + (e.message || e)); }
}
const exportAllZip = () => exportZip(sortedDocs(), null, `md-editor-${isoDate()}`);
function exportFolderZip(fid) {
  const f = folderById(fid); if (!f) return;
  const set = new Set(subtreeFolders(fid));
  exportZip(sortedDocs().filter(d => set.has(folderOf(d))), fid, f.name);
}


/* =====================================================================
   Link graph: documents as nodes, [[links]] as edges, in a force layout
   on a canvas. Drag nodes, pan, zoom (wheel / pinch / buttons); click a
   node to open it. A List view gives the same information as text.
   ===================================================================== */
// Validated categorical palette (fixed order; light and dark steps). Tags past 7 share "other".
const TAG_HUES = { light: ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2'], dark: ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef'] };
const G = { nodes: [], edges: [], byId: new Map(), sc: 1, tx: 0, ty: 0, alpha: 0, raf: 0, hover: null, view: 'graph', pointers: new Map(), gesture: null, autoFit: true, tagColor: new Map(), dpr: 1 };
const gCanvas = $('#graphCanvas'), gCtx = gCanvas.getContext('2d'), gDlg = $('#graphDialog');
const themeDark = () => document.documentElement.dataset.theme === 'dark' || (settings.theme === 'auto' && darkMQ.matches);
function graphBuild() {
  const tf = templatesFolder(), pool = liveDocs().filter(d => !isTemplate(d, tf)), ids = new Set(pool.map(d => d.id));
  const all = [], seen = new Set(), idx = titleIndex();
  const byPath = new Map(pool.flatMap(d => pathsTo(d).map(p => [p, d])));
  for (const d of pool) for (const to of [...[...linksOf(d)].map(t => idx.get(t.trim().toLowerCase())), ...[...pathLinksOf(d)].map(p => byPath.get(p))]) {
    if (to && to !== d && ids.has(to.id) && !seen.has(d.id + '>' + to.id)) { seen.add(d.id + '>' + to.id); all.push([d.id, to.id]); }
  }
  let keep = new Set(ids);
  const local = $('#graphLocal').checked && active && ids.has(active.id);
  if (local) { keep = new Set([active.id]); for (const [a, b] of all) { if (a === active.id) keep.add(b); if (b === active.id) keep.add(a); } }
  const deg = new Map();
  const edges = all.filter(([a, b]) => keep.has(a) && keep.has(b));
  for (const [a, b] of edges) { deg.set(a, (deg.get(a) || 0) + 1); deg.set(b, (deg.get(b) || 0) + 1); }
  if (!$('#graphOrphans').checked) for (const id of [...keep]) if (!deg.get(id) && !(active && id === active.id)) keep.delete(id);
  // Tag colours follow the tag (ranked over the whole library), not what is on screen.
  const counts = new Map();
  for (const d of pool) for (const t of tagsOf(d)) counts.set(t, (counts.get(t) || 0) + 1);
  const top = [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, 7).map(x => x[0]);
  G.tagColor = new Map(top.map((t, i) => [t, i]));
  const old = G.byId, w = gCanvas.clientWidth || 600, h = gCanvas.clientHeight || 400;
  G.nodes = pool.filter(d => keep.has(d.id)).map((d, i) => {
    const o = old.get(d.id), a = i * 2.4, r = 30 + 9 * Math.sqrt(i);
    const tags = [...tagsOf(d)], slot = tags.map(t => G.tagColor.get(t)).filter(x => x !== undefined).sort((x, y) => x - y)[0];
    return { id: d.id, d, title: titleOf(d), deg: deg.get(d.id) || 0, slot, tags,
      x: o ? o.x : Math.cos(a) * r, y: o ? o.y : Math.sin(a) * r, vx: 0, vy: 0, fixed: false };
  });
  G.byId = new Map(G.nodes.map(n => [n.id, n]));
  G.edges = edges.filter(([a, b]) => G.byId.has(a) && G.byId.has(b)).map(([a, b]) => [G.byId.get(a), G.byId.get(b)]);
  G.alpha = 1; G.autoFit = true;
  gCanvas.setAttribute('aria-label', `Link graph: ${G.nodes.length} documents, ${G.edges.length} links. Use the List view for a text version.`);
  $('#graphEmpty').hidden = !!G.nodes.length;
  $('#graphEmpty').textContent = 'No documents to show. Link documents to see them connected: type [[ and pick a title.';
  renderGraphLegend();
  if (G.view === 'list') renderGraphList(); else graphKick();
  void w; void h;
}
function renderGraphLegend() {
  const lg = $('#graphLegend'), on = $('#graphTags').checked && G.view === 'graph' && G.tagColor.size > 0;
  lg.hidden = !on;
  if (!on) return;
  const pal = TAG_HUES[themeDark() ? 'dark' : 'light'];
  const used = new Set(G.nodes.map(n => n.slot));
  lg.innerHTML = [...G.tagColor].filter(([, i]) => used.has(i)).map(([t, i]) => `<span><i style="background:${pal[i]}"></i>#${esc(t)}</span>`).join('') +
    (used.has(undefined) ? `<span><i style="background:${getComputedStyle(document.documentElement).getPropertyValue('--faint')}"></i>Other / untagged</span>` : '');
}
function renderGraphList() {
  const out = new Map(), inn = new Map();
  for (const [a, b] of G.edges) { (out.get(a.id) || out.set(a.id, []).get(a.id)).push(b); (inn.get(b.id) || inn.set(b.id, []).get(b.id)).push(a); }
  const names = l => (l && l.length ? l.map(n => esc(n.title)).join(', ') : '—');
  const rows = [...G.nodes].sort((a, b) => b.deg - a.deg || a.title.localeCompare(b.title));
  $('#graphList').innerHTML = rows.length ? `<table><thead><tr><th>Document</th><th>Links to</th><th>Linked from</th></tr></thead><tbody>${rows.map(n =>
    `<tr><td><button type="button" data-open="${esc(n.id)}">${esc(n.title)}</button></td><td>${names(out.get(n.id))}</td><td>${names(inn.get(n.id))}</td></tr>`).join('')}</tbody></table>`
    : '<p class="hist-empty">No documents to show.</p>';
}
function graphKick() { if (!G.raf) G.raf = requestAnimationFrame(graphFrame); }
function graphFrame() {
  G.raf = 0;
  if (!gDlg.open || G.view !== 'graph') return;
  if (G.alpha > 0.02) { graphTick(); G.alpha *= 0.975; }
  if (G.autoFit) graphFit();          // keep the settling layout in view until the user takes over
  graphDraw();
  if (G.alpha > 0.02 || G.gesture) graphKick();
}
function graphTick() {
  const ns = G.nodes, a = G.alpha;
  for (let i = 0; i < ns.length; i++) for (let j = i + 1; j < ns.length; j++) {
    const p = ns[i], q = ns[j];
    let dx = q.x - p.x, dy = q.y - p.y, d2 = dx * dx + dy * dy;
    if (d2 < 1) { dx = Math.random() - 0.5; dy = Math.random() - 0.5; d2 = 1; }
    if (d2 > 160000) continue;
    const f = (1400 / d2) * a;
    p.vx -= dx * f; p.vy -= dy * f; q.vx += dx * f; q.vy += dy * f;
  }
  for (const [p, q] of G.edges) {
    const dx = q.x - p.x, dy = q.y - p.y, d = Math.sqrt(dx * dx + dy * dy) || 1, k = ((d - 80) / d) * 0.06 * a;
    p.vx += dx * k; p.vy += dy * k; q.vx -= dx * k; q.vy -= dy * k;
  }
  for (const n of ns) {
    n.vx -= n.x * 0.012 * a; n.vy -= n.y * 0.012 * a;
    if (n.fixed) { n.vx = n.vy = 0; continue; }
    n.vx *= 0.55; n.vy *= 0.55;
    n.x += Math.max(-30, Math.min(30, n.vx)); n.y += Math.max(-30, Math.min(30, n.vy));
  }
}
const nodeR = n => 5 + Math.min(7, Math.sqrt(n.deg) * 1.8);
function graphFit() {
  const w = gCanvas.clientWidth, h = gCanvas.clientHeight;
  if (!G.nodes.length || !w) { G.sc = 1; G.tx = w / 2; G.ty = h / 2; return; }
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const n of G.nodes) { x0 = Math.min(x0, n.x); y0 = Math.min(y0, n.y); x1 = Math.max(x1, n.x); y1 = Math.max(y1, n.y); }
  const pad = 70, sc = Math.min(1.6, (w - pad * 2) / Math.max(1, x1 - x0), (h - pad * 2) / Math.max(1, y1 - y0));
  G.sc = Math.max(0.15, sc);
  G.tx = w / 2 - ((x0 + x1) / 2) * G.sc; G.ty = h / 2 - ((y0 + y1) / 2) * G.sc;
}
function graphDraw() {
  const w = gCanvas.clientWidth, h = gCanvas.clientHeight, dpr = window.devicePixelRatio || 1;
  if (gCanvas.width !== Math.round(w * dpr) || gCanvas.height !== Math.round(h * dpr)) { gCanvas.width = Math.round(w * dpr); gCanvas.height = Math.round(h * dpr); }
  const cs = getComputedStyle(document.documentElement), v = n => cs.getPropertyValue(n).trim();
  const surface = v('--panel'), edge = v('--border-strong'), accent = v('--accent'), ink = v('--text'), ink2 = v('--muted'), other = v('--faint');
  const pal = TAG_HUES[themeDark() ? 'dark' : 'light'], useTags = $('#graphTags').checked;
  const c = gCtx;
  c.setTransform(dpr, 0, 0, dpr, 0, 0);
  c.clearRect(0, 0, w, h);
  c.setTransform(dpr * G.sc, 0, 0, dpr * G.sc, dpr * G.tx, dpr * G.ty);
  const focus = G.hover || null, near = new Set();
  if (focus) { near.add(focus); for (const [p, q] of G.edges) { if (p === focus) near.add(q); if (q === focus) near.add(p); } }
  const cur = active && G.byId.get(active.id);
  // Edges: thin, recessive; the hovered node's links in the accent colour.
  c.lineWidth = 1.2 / G.sc;
  for (const [p, q] of G.edges) {
    const hot = focus && (p === focus || q === focus);
    c.globalAlpha = focus && !hot ? 0.25 : 1;
    c.strokeStyle = hot ? accent : edge;
    c.beginPath(); c.moveTo(p.x, p.y); c.lineTo(q.x, q.y); c.stroke();
  }
  // Nodes with a 2px surface ring; the open document gets an accent halo.
  for (const n of G.nodes) {
    const r = nodeR(n);
    c.globalAlpha = focus && !near.has(n) ? 0.3 : 1;
    if (n === cur) { c.beginPath(); c.arc(n.x, n.y, r + 4 / G.sc, 0, Math.PI * 2); c.fillStyle = accent; c.fill(); }
    c.beginPath(); c.arc(n.x, n.y, r, 0, Math.PI * 2);
    c.fillStyle = useTags && n.slot !== undefined ? pal[n.slot] : useTags ? other : (n === cur ? accent : ink2);
    c.fill();
    c.lineWidth = 2 / G.sc; c.strokeStyle = surface; c.stroke();
  }
  // Labels in text inks: always for the open/hovered node and its neighbours, else when zoomed in or well linked.
  c.font = `${12 / G.sc}px ${v('--font-ui')}`; c.textAlign = 'center'; c.textBaseline = 'top';
  for (const n of G.nodes) {
    const show = n === cur || near.has(n) || G.sc > 0.85 || n.deg >= 3 || G.nodes.length <= 12;
    if (!show) continue;
    c.globalAlpha = focus && !near.has(n) ? 0.3 : 1;
    const t = n.title.length > 32 ? n.title.slice(0, 31) + '…' : n.title, y = n.y + nodeR(n) + 4 / G.sc;
    c.lineWidth = 3 / G.sc; c.strokeStyle = surface; c.lineJoin = 'round'; c.strokeText(t, n.x, y);
    c.fillStyle = n === cur || n === focus ? ink : ink2; c.fillText(t, n.x, y);
  }
  c.globalAlpha = 1;
}
const toWorld = (sx, sy) => ({ x: (sx - G.tx) / G.sc, y: (sy - G.ty) / G.sc });
function nodeAt(sx, sy) {
  const p = toWorld(sx, sy);
  let best = null, bd = Infinity;
  for (const n of G.nodes) { const d = Math.hypot(n.x - p.x, n.y - p.y), lim = nodeR(n) + 6 / G.sc; if (d < lim && d < bd) { bd = d; best = n; } }
  return best;
}
function graphZoom(f, sx = gCanvas.clientWidth / 2, sy = gCanvas.clientHeight / 2) {
  G.autoFit = false;
  const sc = Math.max(0.15, Math.min(4, G.sc * f)), k = sc / G.sc;
  G.tx = sx - (sx - G.tx) * k; G.ty = sy - (sy - G.ty) * k; G.sc = sc;
  graphDraw();
}
function showTip(n, sx, sy) {
  const tip = $('#graphTip');
  if (!n) { tip.hidden = true; return; }
  const outN = G.edges.filter(e => e[0] === n).length, inN = G.edges.filter(e => e[1] === n).length;
  tip.innerHTML = `<b>${esc(n.title)}</b><span>${[folderOf(n.d) ? esc(folderPath(n.d.folder)) : '', `${outN} ${outN === 1 ? 'link' : 'links'} · ${inN} ${inN === 1 ? 'backlink' : 'backlinks'}`, n.tags.length ? esc(n.tags.map(t => '#' + t).join(' ')) : ''].filter(Boolean).join('<br>')}</span>`;
  tip.hidden = false;
  const W = gCanvas.clientWidth, tw = tip.offsetWidth, th = tip.offsetHeight;
  tip.style.left = Math.max(8, Math.min(W - tw - 8, sx + 14)) + 'px';
  tip.style.top = Math.max(8, sy - th - 12) + 'px';
}
const localXY = e => { const r = gCanvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
gCanvas.addEventListener('pointerdown', e => {
  gCanvas.setPointerCapture(e.pointerId);
  const p = localXY(e);
  G.pointers.set(e.pointerId, p);
  if (G.pointers.size === 2) {
    const [a, b] = [...G.pointers.values()];
    if (G.gesture && G.gesture.node) G.gesture.node.fixed = false;
    G.gesture = { pinch: true, dist: Math.hypot(a.x - b.x, a.y - b.y), mid: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 } };
    return;
  }
  const n = nodeAt(p.x, p.y);
  G.gesture = n ? { node: n, start: p, moved: false } : { pan: true, start: p, tx: G.tx, ty: G.ty, moved: false };
  if (n) { n.fixed = true; showTip(null); }
  gCanvas.classList.toggle('grabbing', !n);
});
gCanvas.addEventListener('pointermove', e => {
  const p = localXY(e), g = G.gesture;
  if (G.pointers.has(e.pointerId)) G.pointers.set(e.pointerId, p);
  if (!g) {
    const n = nodeAt(p.x, p.y);
    gCanvas.classList.toggle('on-node', !!n);
    if (n !== G.hover) { G.hover = n; graphDraw(); }
    showTip(n, p.x, p.y);
    return;
  }
  if (g.pinch && G.pointers.size < 2) {
    // One finger lifted after a pinch: carry on as a pan from here.
    G.gesture = { pan: true, start: p, tx: G.tx, ty: G.ty, moved: true };
    return;
  }
  if (g.pinch) {
    const [a, b] = [...G.pointers.values()], d = Math.hypot(a.x - b.x, a.y - b.y), mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
    G.tx += mid.x - g.mid.x; G.ty += mid.y - g.mid.y;
    graphZoom(d / (g.dist || d), mid.x, mid.y);
    g.dist = d; g.mid = mid;
    return;
  }
  if (Math.hypot(p.x - g.start.x, p.y - g.start.y) > 4) g.moved = true;
  if (g.node) {
    const w = toWorld(p.x, p.y);
    g.node.x = w.x; g.node.y = w.y;
    if (g.moved) { G.alpha = Math.max(G.alpha, 0.3); G.autoFit = false; graphKick(); }
  } else if (g.pan) { if (g.moved) G.autoFit = false; G.tx = g.tx + p.x - g.start.x; G.ty = g.ty + p.y - g.start.y; graphDraw(); }
});
function endGesture(e) {
  G.pointers.delete(e.pointerId);
  const g = G.gesture;
  if (!g) return;
  if (g.pinch) { if (!G.pointers.size) G.gesture = null; return; }
  if (G.pointers.size) return;          // another finger is still down
  G.gesture = null;
  gCanvas.classList.remove('grabbing');
  if (g.node) {
    g.node.fixed = false;
    if (!g.moved && e.type === 'pointerup') { gDlg.close(); openDoc(g.node.id, { focus: true }); }
  }
}
gCanvas.addEventListener('pointerup', endGesture);
gCanvas.addEventListener('pointercancel', endGesture);
gCanvas.addEventListener('pointerleave', () => { if (!G.gesture && G.hover) { G.hover = null; showTip(null); graphDraw(); } });
gCanvas.addEventListener('wheel', e => { e.preventDefault(); const p = localXY(e); graphZoom(Math.exp(-e.deltaY * 0.0015), p.x, p.y); }, { passive: false });
$('#graphWrap').addEventListener('click', e => {
  const z = e.target.closest('[data-z]'); if (!z) return;
  if (z.dataset.z === 'fit') { G.autoFit = true; graphFit(); graphDraw(); } else graphZoom(z.dataset.z === 'in' ? 1.25 : 0.8);
});
gDlg.addEventListener('keydown', e => {
  if (G.view !== 'graph' || e.target.tagName === 'INPUT') return;
  if (e.key === '+' || e.key === '=') graphZoom(1.25); else if (e.key === '-') graphZoom(0.8); else if (e.key === '0') { graphFit(); graphDraw(); }
});
new ResizeObserver(() => { if (gDlg.open && G.view === 'graph') graphDraw(); }).observe($('#graphWrap'));
function setGraphView(v) {
  G.view = v;
  $$('#graphDialog [data-gv]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.gv === v)));
  $('#graphWrap').hidden = v !== 'graph'; $('#graphList').hidden = v !== 'list';
  renderGraphLegend();
  if (v === 'list') renderGraphList(); else { G.autoFit = true; graphKick(); }
}
function openGraph() {
  closeMenu();
  const canLocal = !!active && !isTemplate(active);
  $('#graphLocal').disabled = !canLocal;
  if (!canLocal) $('#graphLocal').checked = false;
  if (!gDlg.open) gDlg.showModal();
  setGraphView(G.view);
  graphBuild();
}
$$('#graphDialog [data-gv]').forEach(b => b.addEventListener('click', () => setGraphView(b.dataset.gv)));
['graphLocal', 'graphOrphans'].forEach(id => $('#' + id).addEventListener('change', graphBuild));
$('#graphTags').addEventListener('change', () => { renderGraphLegend(); graphDraw(); });
$('#graphClose').addEventListener('click', () => gDlg.close());
$('#graphList').addEventListener('click', e => { const b = e.target.closest('[data-open]'); if (b) { gDlg.close(); openDoc(b.dataset.open, { focus: true }); } });
gDlg.addEventListener('close', () => { cancelAnimationFrame(G.raf); G.raf = 0; G.gesture = null; G.pointers.clear(); G.hover = null; showTip(null); });

/* =====================================================================
   Find & replace (current document)
   ===================================================================== */
const findEl = $('#find'), findInput = $('#findInput'), replInput = $('#replInput'), findCount = $('#findCount');
const FIND_MAX = 10000;
const reEscape = t => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
function buildFindRe(q) {
  if (!q) return { re: null, err: '' };
  const src = settings.findRegex ? q : reEscape(q), ci = settings.findCase ? '' : 'i';
  const tries = settings.findWord
    ? [[String.raw`(?<![\p{L}\p{N}_])(?:${src})(?![\p{L}\p{N}_])`, 'gmu' + ci], [String.raw`\b(?:${src})\b`, 'gm' + ci]]
    : [[src, 'gmu' + ci], [src, 'gm' + ci]];
  for (const [p, f] of tries) { try { return { re: new RegExp(p, f), err: '' }; } catch {} }
  return { re: null, err: 'Invalid pattern' };
}
// The page's comments are not its text, in this view neither: replacing a word must not change who said what.
// A function of a match, from s to e: where to go on behind the comments it is in, or 0.
function findSkip(text) {
  const lines = text.includes('<!-- comments') ? srcLines(text) : null, all = lines ? MD.commentBlocks(lines).map(c => [startsOf(text)[c.a], startsOf(text)[c.b] + lines[c.b].length]) : [];
  return (s, e) => { const c = all.find(([a, b]) => s < b && e > a); return c ? c[1] : 0; };
}
// Recompute matches when the text or the query changed; keep the current match pinned to `pos`.
function findSync(text) {
  if (!find.open || effView() === 'visual') return;      // (there it is the page that is searched: visFind())
  const sig = find.q + '\u0001' + settings.findCase + settings.findWord + settings.findRegex;
  if (text === find.text && sig === find.sig) return;
  find.text = text;
  if (sig !== find.sig) { find.sig = sig; Object.assign(find, buildFindRe(find.q)); }
  const ms = [];
  find.capped = false;
  if (find.re) {
    const re = find.re, skip = findSkip(text); re.lastIndex = 0;
    let m;
    while ((m = re.exec(text))) {
      if (!m[0]) { re.lastIndex++; continue; }        // zero-length matches are not results
      const over = skip(m.index, m.index + m[0].length);
      if (over) { re.lastIndex = Math.max(over, m.index + 1); continue; }
      if (ms.length >= FIND_MAX) { find.capped = true; break; }
      ms.push({ s: m.index, e: m.index + m[0].length, m: settings.findRegex ? m : null });
    }
  }
  find.matches = ms;
  let i = ms.findIndex(x => x.s >= find.pos);
  if (i < 0) i = ms.length ? 0 : -1;
  find.cur = i;
  renderFindCount();
}
function renderFindCount() {
  const n = find.matches.length;
  $('#findField').classList.toggle('err', !!find.err);
  findCount.classList.toggle('err', !!find.err);
  findCount.textContent = find.err ? find.err : !find.q ? '' : !n ? 'No results' : `${find.cur + 1} of ${n}${find.capped ? '+' : ''}`;
  for (const id of ['findPrev', 'findNext', 'replOne', 'replAll']) $('#' + id).disabled = !n;
}
// Replacement text for one match: literal, or with $1 / $<name> / $& / \n / \t in regex mode.
function replacementFor(mt, text) {
  const r = replInput.value;
  if (!settings.findRegex || !mt.m) return r;
  const m = mt.m;
  return r.replace(/\\([nt\\])|\$(\$|&|`|'|\d{1,2}|<([^>]*)>)/g, (all, bs, t, name) => {
    if (bs) return bs === 'n' ? '\n' : bs === 't' ? '\t' : '\\';
    if (t === '$') return '$';
    if (t === '&') return m[0];
    if (t === '`') return text.slice(0, m.index);
    if (t === "'") return text.slice(m.index + m[0].length);
    if (name !== undefined) return (m.groups && m.groups[name]) ?? '';
    const n = +t;
    if (n > 0 && n < m.length) return m[n] ?? '';
    if (t.length === 2 && +t[0] > 0 && +t[0] < m.length) return (m[+t[0]] ?? '') + t[1];
    return all;
  });
}
function revealMatch() {
  const m = find.matches[find.cur];
  if (!m) return;
  if (effView() === 'visual') { vis.find.show(m, findEl.offsetTop + findEl.offsetHeight + 16); return; }
  editor.setSelectionRange(m.s, m.e);
  const y = offsetY(editor.value, m.s), lh = parseFloat(getComputedStyle(editor).lineHeight) || 25;
  const top = edScroll.scrollTop + findEl.offsetTop + findEl.offsetHeight + 6, bottom = edScroll.scrollTop + edScroll.clientHeight - lh - 16;
  if (y < top || y > bottom) edScroll.scrollTop = Math.max(0, Math.round(y - edScroll.clientHeight / 3));
}
function refreshFind(reveal) {
  find.text = null;                        // force a recount
  if (effView() === 'visual') visFind(true); else renderEditorHL();
  if (!find.open) renderFindCount();
  if (reveal) revealMatch();
}
function openFind(withReplace) {
  if (narrowMQ.matches) sideOff();
  if (!active || effView() === 'preview') return false;     // (there the browser's own find works)
  if (effView() === 'visual') {
    visPart.close();
    const r = vis.selected(), t = r ? r.toString().replaceAll('\ufeff', '') : '';
    if (t.trim() && !t.includes('\n') && t.length <= 200) findInput.value = settings.findRegex ? reEscape(t) : t;
    find.open = true; find.q = findInput.value; find.pos = find.from = vis.caretRange(); find.sig = '';
    return showFind(withReplace);
  }
  unfoldAll();     // matches inside folded sections must be found and replaced too
  const v = editor.value, s = editor.selectionStart, e = editor.selectionEnd, sel = v.slice(s, e);
  if (sel && !sel.includes('\n') && sel.length <= 200) findInput.value = settings.findRegex ? reEscape(sel) : sel;
  find.open = true; find.q = findInput.value; find.pos = s; find.sig = '';
  return showFind(withReplace);
}
function showFind(withReplace) {
  findEl.hidden = false;
  if (withReplace) setReplace(true);
  findPlace();
  refreshFind(false);
  const target = withReplace && findInput.value ? replInput : findInput;
  target.focus(); target.select();
  return true;
}
function closeFind(focusEditor = true) {
  if (!find.open) return;
  visFindLate();
  const m = find.matches[find.cur];
  find.open = false; find.matches = []; find.cur = -1; find.text = null;
  findEl.hidden = true;
  findPlace();
  if (app.dataset.view === 'visual') {
    visFind();
    if (focusEditor) { if (!m) vis.focus(); else if (m.p.fixed) vis.pick(m.p.el); else vis.select(vis.find.rangeOf(m)); }
    return;
  }
  renderEditorHL();
  if (focusEditor && app.dataset.view !== 'preview') {
    editor.focus({ preventScroll: true });
    if (m) editor.setSelectionRange(m.s, m.e);
  }
}
function setReplace(on) {
  $('#replRow').hidden = !on;
  $('#findReplToggle').setAttribute('aria-expanded', String(on));
  if (find.open) findPlace();
}
function stepFind(dir) {
  visFindLate();
  const n = find.matches.length;
  if (!n) return;
  const cur = find.matches[find.cur];
  if (effView() === 'visual') {
    find.cur = (find.cur + dir + n) % n;
    const r = vis.has(document.activeElement) && vis.caretRange();
    if (r) {
      const same = vis.selected(), k = vis.find.from(find.matches, r, dir > 0 && !!same);
      find.cur = dir > 0 ? Math.max(0, k) : ((k < 0 ? n : vis.find.from(find.matches, r)) - 1 + n) % n;
    }
    const m = find.matches[find.cur];
    find.pos = find.from = { i: m.i, s: m.s };
    visFindShow(); revealMatch();
    if (r && !m.p.fixed) vis.select(vis.find.rangeOf(m));
    return;
  }
  // From the caret when the user moved it, otherwise from the current match.
  find.cur = (find.cur + dir + n) % n;
  if (cur && editor.selectionStart !== cur.s && document.activeElement === editor) {
    const at = editor.selectionStart;
    const i = dir > 0 ? find.matches.findIndex(x => x.s >= at + (editor.selectionEnd > at ? 1 : 0)) : find.matches.map(x => x.s < at).lastIndexOf(true);
    find.cur = i < 0 ? (dir > 0 ? 0 : n - 1) : i;
  }
  find.pos = find.matches[find.cur].s;
  renderEditorHL(); renderFindCount(); revealMatch();
}
function replaceOne() {
  visFindLate();
  const m = find.matches[find.cur];
  if (!m) return;
  if (effView() === 'visual') { visReplace(m); return; }
  const back = document.activeElement, text = editor.value, rep = replacementFor(m, text);
  find.pos = m.s + rep.length;             // continue after the replacement
  edit(m.s, m.e, rep);
  revealMatch();
  if (back && back !== editor && findEl.contains(back)) back.focus({ preventScroll: true });
}
function replaceAll() {
  visFindLate();
  const ms = find.matches;
  if (!ms.length) return;
  if (effView() === 'visual') { visReplace(null); return; }
  const back = document.activeElement, text = editor.value;
  // Re-run without the result cap so "All" really means all.
  const all = [];
  const re = find.re, skip = findSkip(text); re.lastIndex = 0;
  let m;
  while ((m = re.exec(text))) { const over = m[0] ? skip(m.index, m.index + m[0].length) : 0; if (!m[0] || over) { re.lastIndex = Math.max(over, m.index + 1); continue; } all.push({ s: m.index, e: m.index + m[0].length, m: settings.findRegex ? m : null }); }
  let out = '', k = all[0].s;
  for (const x of all) { out += text.slice(k, x.s) + replacementFor(x, text); k = x.e; }
  find.pos = all[0].s;
  const top = edScroll.scrollTop;
  edit(all[0].s, all[all.length - 1].e, out);   // one edit = one undo step
  edScroll.scrollTop = top;
  if (back && back !== editor && findEl.contains(back)) back.focus({ preventScroll: true });
  toast(`Replaced ${all.length.toLocaleString()} ${all.length === 1 ? 'occurrence' : 'occurrences'}`);
}
findInput.addEventListener('input', () => { find.q = findInput.value; find.pos = effView() === 'visual' ? find.from : editor.selectionStart; refreshFind(true); });
findEl.addEventListener('keydown', e => {
  if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeFind(); return; }
  if (e.key !== 'Enter' || e.isComposing) return;
  e.preventDefault();
  if (e.target === replInput) { if ((e.metaKey || e.ctrlKey) && e.altKey) replaceAll(); else replaceOne(); }
  else if (e.target === findInput) stepFind(e.shiftKey ? -1 : 1);
});
$$('.find-opt').forEach(b => {
  b.setAttribute('aria-pressed', String(!!settings[b.dataset.opt]));
  b.addEventListener('mousedown', e => e.preventDefault());
  b.addEventListener('click', () => {
    settings[b.dataset.opt] = !settings[b.dataset.opt]; saveSettings();
    b.setAttribute('aria-pressed', String(settings[b.dataset.opt]));
    refreshFind(true);
  });
});
$('#findReplToggle').addEventListener('click', () => { const on = $('#replRow').hidden; setReplace(on); (on ? replInput : findInput).focus(); });
$('#findPrev').addEventListener('click', () => stepFind(-1));
$('#findNext').addEventListener('click', () => stepFind(1));
$('#findClose').addEventListener('click', () => closeFind());
$('#replOne').addEventListener('click', replaceOne);
$('#replAll').addEventListener('click', replaceAll);
/* In the Visual view the page is searched as it is read (vfind.js). find.matches are its matches then, and
   find.pos is where the current one is looked for: a Range (the caret), or a place {i: piece of text, s}. */
const visFindSee = new MutationObserver(() => {
  if (effView() !== 'visual') return;
  if (visFindTook > 4) { clearTimeout(visFindTimer); visFindTimer = setTimeout(visFindLate, 250); return; }
  visFindRaf ||= requestAnimationFrame(visFindLate);
});
// A search that takes long (a long page, thousands of matches) waits for a pause in the typing. What uses the
// matches before that asks for them first: visFindLate().
let visFindRaf = 0, visFindTimer = 0, visFindTook = 0;
function visFindLate() { if (visFindRaf || visFindTimer) visFind(true); }
// The bar stands over the page, which is the pane that scrolls: beside it then.
// The page keeps room for it at its top, so its first lines can be seen too.
function findPlace() {
  const to = effView() === 'visual' ? panesEl : editorPane;
  if (findEl.parentNode !== to) to.prepend(findEl);
  const room = to === panesEl && !findEl.hidden ? findEl.offsetTop + findEl.offsetHeight + 2 : 0, had = parseFloat(visualPane.style.paddingTop) || 0;
  if (room === had) return;
  const top = visualPane.scrollTop;
  visualPane.style.paddingTop = room ? room + 'px' : '';
  visualPane.scrollTop = top ? top + room - had : 0;
}
function visFindShow() {
  const v = vis.find, terms = effView() === 'visual' && !find.open && hlTerms.length ? v.find(new RegExp(hlTerms.map(reEscape).join('|'), 'giu'), FIND_MAX).list : [];
  const ms = find.open && effView() === 'visual' ? find.matches : [];
  v.paint(ms, ms[find.cur] || null, terms);
  if (find.open) renderFindCount();
}
// Search again; `keep`: with the current match the one at find.pos.
function visFind(keep) {
  const visual = effView() === 'visual', on = visual && (find.open || hlTerms.length > 0);
  visFindSee.disconnect();
  cancelAnimationFrame(visFindRaf); clearTimeout(visFindTimer); visFindRaf = visFindTimer = 0;
  const began = performance.now();
  if (!visual && !find.open) { vis.find.paint([], null, []); return; }
  if (on) visFindSee.observe(visualEl, { childList: true, characterData: true, subtree: true });
  if (visual && find.open) {
    Object.assign(find, buildFindRe(find.q), { matches: [], capped: false });
    if (find.re) { const f = vis.find.find(find.re, FIND_MAX); find.matches = f.list; find.capped = f.capped; }
    const p = find.pos, ms = find.matches;
    let i = !keep || !p ? 0 : p instanceof Range ? (vis.has(p.startContainer) ? vis.find.from(ms, p) : 0) : ms.findIndex(m => m.i > p.i || (m.i === p.i && m.s >= p.s));
    if (i < 0) i = 0;
    find.cur = ms.length ? i : -1;
    if (ms.length) find.pos = { i: ms[i].i, s: ms[i].s };
  }
  visFindShow();
  visFindTook = performance.now() - began;
}
// The current match replaced, or all of them (null).
function visReplace(m) {
  const rep = (mt, text) => replacementFor({ m: mt }, text), re = find.re, back = document.activeElement;
  if (m) {
    const put = rep(m.m, m.p.t);
    if (vis.find.replaceOne(m, find.matches, re, rep)) find.pos = { i: m.i, s: m.s + put.length };
    else { toast(m.p.el.closest('.embed') ? 'This text is in another page. Open that page to change it.' : 'This one can’t be replaced from here. Click it to change its source.'); stepFind(1); return; }
  } else {
    const all = vis.find.find(re).list.length, n = vis.find.replaceAll(re, rep), left = all - n;
    toast((n ? `Replaced ${n.toLocaleString()} ${n === 1 ? 'occurrence' : 'occurrences'}` : 'Nothing was replaced') + (left ? ` · ${left.toLocaleString()} left in diagrams, embedded pages or other parts shown from source` : ''));
  }
  visFind(true); revealMatch();
  if (back && findEl.contains(back)) (back.disabled ? findInput : back).focus({ preventScroll: true });     // (a button that is off takes no keys)
}

/* =====================================================================
   Mermaid diagrams in the app: preview blocks, the floating preview in
   the editor, the zoom/pan viewer, Copy SVG and Download PNG.
   ===================================================================== */
const mmLast = new Map();   // block key -> last SVG that rendered (shown dimmed while the source has an error)
// Keys are "<doc>:<block index>". When a document's number of diagrams changes the indexes shift,
// so its old drawings are dropped instead of being shown for the wrong block.
const mmCounts = new Map();
function mmRecount(prefix, n) {
  if (mmCounts.get(prefix) === n) return;
  mmCounts.set(prefix, n);
  for (const k of [...mmLast.keys()]) if (k.startsWith(prefix + ':')) mmLast.delete(k);
}
let mmSeq = 0;
const mmPrefix = () => 'mm' + (++mmSeq).toString(36);
const mmUnique = svg => svg.split(MM.PREFIX).join(mmPrefix());
// Fill `el` with the diagram for `src`. `ln` is the document line of the source's first line (0-based).
function mmFill(el, src, key, ln, bar = true) {
  const r = MM.render(src);
  let svg = r.svg || null, err = '';
  if (svg) {
    if (key) { mmLast.delete(key); mmLast.set(key, svg); if (mmLast.size > 200) mmLast.delete(mmLast.keys().next().value); }
  } else {
    err = (r.line != null && ln != null ? `Line ${ln + r.line + 1}: ` : '') + r.error;
    svg = key ? mmLast.get(key) || null : null;
  }
  el.classList.toggle('stale', !!(err && svg));
  el.classList.toggle('failed', !!(err && !svg));
  const cv = svg && bar && key && ln != null && MM.curveOf(src);   // a document's diagram: its own line style
  if (bar && key && ln != null) mmSrcOf.set(el, src); else mmSrcOf.delete(el);
  el.innerHTML = (svg && bar ? '<div class="mmd-bar">' + (key ? '<button type="button" data-mm="zin" title="Zoom in (Ctrl + wheel)" aria-label="Zoom in">+</button>' +
    '<button type="button" data-mm="zout" title="Zoom out" aria-label="Zoom out">−</button><button type="button" data-mm="zfit" title="Normal size (double-click)" aria-label="Reset zoom">⟲</button>' : '') +
    (cv ? `<button type="button" data-mm="curve" title="${mmCurveTip(cv.kind)}" aria-label="${mmCurveTip(cv.kind)}">${mmCurveIcon(cv.kind)}</button>` : '') +
    '<button type="button" data-mm="svg" title="Copy as SVG">SVG</button>' +
    '<button type="button" data-mm="png" title="Download as PNG">PNG</button>' +
    '<button type="button" data-mm="zoom" title="Open in the viewer (zoom and pan)" aria-label="Open in the viewer">⤢</button></div>' : '') +
    (svg ? `<div class="mmd-canvas">${mmUnique(svg)}</div>` : `<pre class="mmd-src"><code>${MD.highlight(src, 'mermaid')}</code></pre>`) +
    (err ? `<div class="mmd-err" role="status">${esc(err)}</div>` : '');
}
// Render every ```mermaid block in a container MD.parse() output went into (like resolveImages()).
// `key` (the document id) lets a block keep showing its last good diagram while it has an error.
function renderDiagrams(root, key) {
  const blocks = root.querySelectorAll('.mmd[data-src]');
  if (key) mmRecount(key, blocks.length);
  blocks.forEach((el, k) => {
    const src = el.dataset.src, ln = el.dataset.ln;
    el.removeAttribute('data-src');
    if (key) el.dataset.zk = key + ':' + k;          // zoom key in the preview pane (pvZoom)
    mmFill(el, src, key ? key + ':' + k : null, ln != null ? +ln : null);
  });
}
// A self-contained copy of a rendered diagram: computed colours and fonts inlined, theme background.
const MM_PAINT = ['fill', 'stroke', 'stroke-width', 'stroke-dasharray', 'opacity', 'fill-opacity', 'stroke-opacity'];
const MM_FONT = ['font-family', 'font-size', 'font-weight', 'font-style'];
function mmStandalone(svgEl) {
  const clone = svgEl.cloneNode(true);
  const from = [svgEl, ...svgEl.querySelectorAll('*')], to = [clone, ...clone.querySelectorAll('*')];
  from.forEach((el, i) => {
    const t = to[i], tag = el.tagName.toLowerCase();
    t.removeAttribute('class');
    if (tag === 'tspan' || tag === 'title' || tag === 'defs' || tag === 'marker' || tag === 'a') return;
    const cs = getComputedStyle(el);
    const props = tag === 'svg' || tag === 'text' ? MM_PAINT.concat(MM_FONT) : MM_PAINT;
    t.setAttribute('style', props.map(p => `${p}:${cs.getPropertyValue(p)}`).join(';'));
  });
  clone.style.removeProperty('max-width'); clone.style.removeProperty('max-height');
  const bg = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
  bg.setAttribute('width', '100%'); bg.setAttribute('height', '100%');
  bg.setAttribute('fill', getComputedStyle(svgEl.closest('.mm-stage, .rc-light') || document.body).backgroundColor);   // the viewer's flipped colours too
  clone.insertBefore(bg, clone.querySelector('defs').nextSibling);
  return new XMLSerializer().serializeToString(clone);
}
function mmCopySvg(svgEl) {
  const s = mmStandalone(svgEl);
  if (!navigator.clipboard) { toast('Copying needs clipboard access.'); return; }
  navigator.clipboard.writeText(s).then(() => toast('Diagram copied as SVG'), () => toast('Could not copy to the clipboard.'));
}
function mmPng(svgEl) {
  const w = +svgEl.getAttribute('width'), h = +svgEl.getAttribute('height'), scale = 2;
  const url = URL.createObjectURL(new Blob([mmStandalone(svgEl)], { type: 'image/svg+xml' }));
  const img = new Image();
  img.onload = () => {
    const c = document.createElement('canvas');
    c.width = Math.ceil(w * scale); c.height = Math.ceil(h * scale);
    const g = c.getContext('2d');
    g.scale(scale, scale); g.drawImage(img, 0, 0, w, h);
    URL.revokeObjectURL(url);
    c.toBlob(b => {
      if (!b) { toast('Could not create the PNG.'); return; }
      saveBlob(b, active ? fileNameOf(active, ' diagram.png') : 'diagram.png');
      toast('Diagram downloaded as PNG');
    }, 'image/png');
  };
  img.onerror = () => { URL.revokeObjectURL(url); toast('Could not create the PNG.'); };
  img.src = url;
}
// `origin` ({ln, src}, see mmFlipCurve()): the document's diagram, which the viewer can switch.
function mmAction(kind, svgEl, origin) {
  if (!svgEl) return;
  if (kind === 'svg') mmCopySvg(svgEl);
  else if (kind === 'png') mmPng(svgEl);
  else if (kind === 'zoom') openViewer(svgEl, origin);
}

/* ---------- Viewer: zoom (wheel, pinch, buttons, + − 0) and pan (drag) ---------- */
const mmDlg = $('#mmDialog'), mmStage = $('#mmStage'), mmPan = $('#mmPan');
// fit: the view is still the fitted one (a resize refits it); drag: the pointer moved since it went down,
// so the click that follows is not a click on a link in the diagram.
const mmV = { s: 1, x: 0, y: 0, w: 1, h: 1, ptrs: new Map(), last: null, fit: true, down: null, drag: false };
const mmApply = () => {
  mmPan.style.transform = `translate(${mmV.x}px,${mmV.y}px) scale(${mmV.s})`;
  mmPan.classList.toggle('px', mmV.s >= 3);           // an image this close shows its pixels instead of a blur
};
function mmFit() {
  const r = mmStage.getBoundingClientRect();
  // An image fits at no more than its own size; a diagram may grow to 2×.
  mmV.s = Math.max(0.05, Math.min((r.width - 48) / mmV.w, (r.height - 48) / mmV.h, mmImg.list.length ? 1 : 2));
  mmV.x = (r.width - mmV.w * mmV.s) / 2; mmV.y = (r.height - mmV.h * mmV.s) / 2;
  mmV.fit = true; mmStageW = r.width; mmStageH = r.height;
  mmApply();
}
function mmMove(dx, dy) { mmV.x += dx; mmV.y += dy; mmV.fit = false; mmApply(); }
function mmZoom(f, cx, cy) {
  const r = mmStage.getBoundingClientRect();
  if (cx == null) { cx = r.width / 2; cy = r.height / 2; }
  const s = Math.min(mmImg.list.length ? 40 : 10, Math.max(0.05, mmV.s * f));
  mmV.x = cx - (cx - mmV.x) * s / mmV.s; mmV.y = cy - (cy - mmV.y) * s / mmV.s; mmV.s = s;
  mmV.fit = false;
  mmApply();
}
// A window resize (or a phone turning) refits an untouched view, and otherwise keeps what was at the
// centre in the centre.
let mmStageW = 0, mmStageH = 0;
new ResizeObserver(() => {
  if (!mmDlg.open) return;
  const r = mmStage.getBoundingClientRect();
  if (!r.width || !r.height) return;
  if (mmV.fit) mmFit();
  else { mmV.x += (r.width - mmStageW) / 2; mmV.y += (r.height - mmStageH) / 2; mmStageW = r.width; mmStageH = r.height; mmApply(); }
}).observe(mmStage);
let mmOrig = null;                  // the viewer's diagram in the document ({ln, src}), for its line-style switch
function openViewer(svgEl, origin) {
  // Fresh ids, so the copy's arrowheads don't point at markers inside a hidden pane.
  const m = svgEl.querySelector('marker');
  let html = svgEl.outerHTML;
  if (m) { const old = m.id.slice(0, m.id.lastIndexOf('-') + 1); html = html.split(old).join(mmPrefix() + '-'); }
  mmViewerSvg(html);
  mmImgMode(null);
  mmOrig = origin || null;
  mmCurveSet(mmCurveBtn, mmOrig && mmOrig.src);
  mmDlg.showModal();
  requestAnimationFrame(mmFit);
}
function mmViewerSvg(html) {
  mmPan.innerHTML = html;
  const svg = mmPan.querySelector('svg');
  svg.style.transform = svg.style.maxHeight = '';     // a preview's zoom or size limit is not the viewer's
  mmV.w = +svg.getAttribute('width') || 1; mmV.h = +svg.getAttribute('height') || 1;
  $('#mmTitle').textContent = svg.getAttribute('aria-label') || 'Diagram';
}
// The viewer's switch: the diagram is redrawn in place, still fitted if it was, else around the same centre.
const mmCurveBtn = $('#mmCurve');
mmCurveBtn.addEventListener('click', () => {
  if (!mmOrig) return;
  const out = mmFlipCurve(mmOrig.ln, mmOrig.src);
  if (out == null) return;
  mmOrig.src = out;
  mmCurveSet(mmCurveBtn, out);
  const r = MM.render(out);
  if (!r.svg) return;
  const w0 = mmV.w, h0 = mmV.h;
  mmViewerSvg(mmUnique(r.svg));
  if (mmV.fit) mmFit();
  else { mmV.x -= (mmV.w - w0) * mmV.s / 2; mmV.y -= (mmV.h - h0) * mmV.s / 2; mmApply(); }
});

/* The same viewer shows the preview's images at full size: ← / → step through the document's images. */
const mmImg = { list: [], i: 0, el: null, blob: null };
function mmImgMode(list) {
  mmImg.list = list || []; mmImg.blob = mmImg.el = null;
  mmDlg.classList.toggle('img-mode', !!list);
  mmDlg.classList.toggle('img-multi', !!list && list.length > 1);
  $('#mmInfo').textContent = '';
  imgBgButtons(mmDlg);
}
const viewableImg = im => !im.closest('a[href]') && !im.classList.contains('missing-img') && !!im.getAttribute('src');
function openImageViewer(img) {
  const list = [...preview.querySelectorAll('img')].filter(viewableImg);
  if (!list.includes(img)) return;
  mmImgMode(list);
  mmImg.i = list.indexOf(img);
  mmShowImage();
  if (!mmDlg.open) mmDlg.showModal();
}
const fmtBytes = n => n < 1024 ? n + ' B' : n < 1048576 ? Math.round(n / 1024) + ' KB' : (n / 1048576).toFixed(n < 10485760 ? 1 : 0) + ' MB';
function mmShowImage() {
  const { list, i } = mmImg, src = list[i].currentSrc || list[i].src, alt = (list[i].getAttribute('alt') || '').trim();
  const el = new Image();
  el.className = 'mm-img'; el.alt = alt; el.draggable = false;
  mmImg.el = el; mmImg.blob = null;
  mmPan.replaceChildren(el);
  mmPan.style.transform = 'scale(0)';                  // nothing shows until it is sized
  $('#mmTitle').textContent = alt || 'Image';
  const count = list.length > 1 ? `${i + 1} of ${list.length}` : '';
  const info = (...p) => { if (mmImg.el === el) $('#mmInfo').textContent = [count, ...p].filter(Boolean).join(' · '); };
  info();
  el.onload = () => {
    if (mmImg.el !== el) return;
    const w = el.naturalWidth || 300, h = el.naturalHeight || 150;
    el.width = mmV.w = w; el.height = mmV.h = h;
    mmFit();
    const dims = el.naturalWidth ? `${w} × ${h} px` : '';
    info(dims);
    if (/^(blob|data):/.test(src)) mmImgBlob().then(b => { if (mmImg.el === el) info(dims, fmtBytes(b.size)); }, () => {});
  };
  el.onerror = () => info('Could not load this image');
  el.src = src;
}
function mmStep(d) {
  const n = mmImg.list.length;
  if (n < 2) return;
  mmImg.i = (mmImg.i + d + n) % n;
  mmShowImage();
}
async function mmImgBlob() {
  if (!mmImg.blob) {
    const r = await fetch(mmImg.el.src);
    if (!r.ok) throw new Error('fetch failed');
    mmImg.blob = await r.blob();
  }
  return mmImg.blob;
}
function mmImgPng() {                                    // what the clipboard takes: PNG
  return mmImgBlob().then(b => b.type === 'image/png' ? b : null, () => null).then(b => b || new Promise((res, rej) => {
    const el = mmImg.el, c = document.createElement('canvas');
    c.width = el.naturalWidth; c.height = el.naturalHeight;
    try { c.getContext('2d').drawImage(el, 0, 0); c.toBlob(x => x ? res(x) : rej(new Error('no png')), 'image/png'); } catch (err) { rej(err); }   // another site's image taints the canvas
  }));
}
function mmImgCopy() {
  if (!mmImg.el || !navigator.clipboard || !window.ClipboardItem) { toast('Copying images needs clipboard access.'); return; }
  // The item gets a promise, so the write starts inside the click (Safari needs that).
  navigator.clipboard.write([new ClipboardItem({ 'image/png': mmImgPng() })])
    .then(() => toast('Image copied'), () => toast('Could not copy this image.'));
}
async function mmImgDownload() {
  const el = mmImg.el;
  if (!el) return;
  let b;
  try { b = await mmImgBlob(); } catch { window.open(el.src, '_blank', 'noopener,noreferrer'); return; }    // another site's image: open it there
  const base = (el.alt || '').replace(/[\\/:*?"<>|#]+/g, '').replace(/\s+/g, ' ').trim().slice(0, 80) || (active ? fileNameOf(active, ' image') : 'image');
  const ext = IMG_EXT[b.type] || (/\.(\w{1,5})(?:[?#]|$)/.exec(el.src) || [])[1] || 'png';
  saveBlob(b, `${base}.${ext}`);
}
$('#mmClose').addEventListener('click', () => mmDlg.close());
mmDlg.addEventListener('close', () => {
  if (mmDlg.open) return;              // closed and opened again at once (mmFlipCurve() steps out of the modal)
  mmPan.replaceChildren(); mmV.ptrs.clear(); mmImgMode(null); mmOrig = null;
});
mmDlg.addEventListener('click', e => {
  const b = e.target.closest('[data-mmv]');
  if (b && b.dataset.mmv === 'icopy') { mmImgCopy(); return; }
  if (b && b.dataset.mmv === 'idl') { mmImgDownload(); return; }
  if (b && b.dataset.mmv === 'ibg') { toggleImgBg(); return; }
  if (b) { mmAction(b.dataset.mmv, mmPan.querySelector('svg')); return; }
  const nav = e.target.closest('[data-nav]');
  if (nav) { mmStep(+nav.dataset.nav); return; }
  const z = e.target.closest('[data-z]');
  if (z) { if (z.dataset.z === 'fit') mmFit(); else mmZoom(z.dataset.z === 'in' ? 1.25 : 0.8); }
});
mmDlg.addEventListener('keydown', e => {
  if (e.target.closest('button') && (e.key === 'Enter' || e.key === ' ')) return;
  if (e.key === '+' || e.key === '=') { e.preventDefault(); mmZoom(1.25); }
  else if (e.key === '-' || e.key === '_') { e.preventDefault(); mmZoom(0.8); }
  else if (e.key === '0') { e.preventDefault(); mmFit(); }
  else if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && mmImg.list.length > 1 && !e.altKey && !e.ctrlKey && !e.metaKey) { e.preventDefault(); mmStep(e.key === 'ArrowLeft' ? -1 : 1); }
  else if (/^Arrow(Left|Right|Up|Down)$/.test(e.key) && !e.altKey && !e.ctrlKey && !e.metaKey) {
    // Arrows pan (← / → step through images instead when there are several); Shift pans further.
    e.preventDefault();
    const d = e.shiftKey ? 160 : 40;
    mmMove(e.key === 'ArrowLeft' ? d : e.key === 'ArrowRight' ? -d : 0, e.key === 'ArrowUp' ? d : e.key === 'ArrowDown' ? -d : 0);
  }
});
// As in the preview: Ctrl/⌘ + wheel (and a trackpad pinch, which arrives as Ctrl + wheel) zooms at the
// pointer; a plain wheel or a two-finger swipe pans, in both directions.
mmStage.addEventListener('wheel', e => {
  e.preventDefault();
  const r = mmStage.getBoundingClientRect();
  if (e.ctrlKey || e.metaKey) { mmZoom(zWheel(e), e.clientX - r.left, e.clientY - r.top); return; }
  const k = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? r.height : 1;
  mmMove(-e.deltaX * k, -e.deltaY * k);
}, { passive: false });
mmStage.addEventListener('pointerdown', e => {
  if (e.target.closest('.graph-zoom, .mm-nav')) return;
  // The pointer is captured only once it moves: capturing at once would send the click to the stage,
  // so links in the diagram (click / link) could not be followed.
  if (!mmV.ptrs.size) { mmV.down = [e.clientX, e.clientY]; mmV.drag = false; }
  mmV.ptrs.set(e.pointerId, [e.clientX, e.clientY]); mmV.last = null;
  mmStage.classList.add('dragging');
});
mmStage.addEventListener('pointermove', e => {
  if (!mmV.ptrs.has(e.pointerId)) return;
  if (!mmV.drag && mmV.down && Math.hypot(e.clientX - mmV.down[0], e.clientY - mmV.down[1]) < 4 && mmV.ptrs.size === 1) return;
  if (!mmStage.hasPointerCapture(e.pointerId)) mmStage.setPointerCapture(e.pointerId);
  mmV.drag = true;
  const prev = mmV.ptrs.get(e.pointerId);
  mmV.ptrs.set(e.pointerId, [e.clientX, e.clientY]);
  if (mmV.ptrs.size === 1) { mmMove(e.clientX - prev[0], e.clientY - prev[1]); return; }
  const [a, b] = [...mmV.ptrs.values()], r = mmStage.getBoundingClientRect();
  const d = Math.hypot(a[0] - b[0], a[1] - b[1]), mid = [(a[0] + b[0]) / 2 - r.left, (a[1] + b[1]) / 2 - r.top];
  if (mmV.last) { mmV.x += mid[0] - mmV.last.mid[0]; mmV.y += mid[1] - mmV.last.mid[1]; mmZoom(d / mmV.last.d, mid[0], mid[1]); }
  mmV.last = { d, mid };
});
const mmUp = e => { mmV.ptrs.delete(e.pointerId); mmV.last = null; if (!mmV.ptrs.size) mmStage.classList.remove('dragging'); };
mmStage.addEventListener('pointerup', mmUp);
mmStage.addEventListener('pointerleave', e => { if (!mmStage.hasPointerCapture(e.pointerId)) mmUp(e); });
// The click that ends a drag is not a click on what is under the pointer (a link in the diagram).
mmStage.addEventListener('click', e => { if (mmV.drag) { mmV.drag = false; e.preventDefault(); e.stopPropagation(); } }, true);
mmStage.addEventListener('pointercancel', mmUp);
mmStage.addEventListener('dblclick', mmFit);

/* ---------- Floating preview in the editor while the caret is in a ```mermaid block ---------- */
const mmFloat = $('#mmFloat'), mmFloatBody = $('#mmFloatBody');
let mfText = null, mfFences = [], mfHidden = null, mfCur = null, mfShown = '', mfTimer = 0, mfDockRaf = 0, mfF = null;
// An editor line's document line (folds above it hold more lines).
const mfLine = v => (hasFolds(editor.value) ? viewStarts().starts[v] : v);
// Top-level ```mermaid fences of the editor text: {a: opening line, b: closing (or last) line, k, src}.
function mfScan(text) {
  if (text === mfText) return mfFences;
  const lines = srcLines(text), out = MD.fences(lines).filter(f => MD.fenceLang(f.info) === 'mermaid');
  out.forEach((x, k) => { x.k = k; x.src = lines.slice(x.a + 1, x.open ? x.b + 1 : x.b).join('\n'); });
  mfText = text; mfFences = out;
  return out;
}
function mfUpdate() {
  clearTimeout(mfTimer); mfTimer = 0;
  let f = null;
  if (active && effView() === 'edit') {
    const text = editor.value, pos = editor.selectionStart;
    const line = lineOf(text, pos);
    const fs = mfScan(text);
    mmRecount('f:' + active.id, fs.length);
    f = fs.find(x => line >= x.a && line <= x.b) || null;
  }
  const id = f ? active.id + ':' + f.k : null;
  mfF = f;
  if (mfHidden && mfHidden !== id) mfHidden = null;   // leaving the block brings the preview back next time
  mfCur = id;
  if (!f || mfHidden === id) { mmFloat.hidden = true; return; }
  const sig = id + '\u0001' + f.src;
  if (sig !== mfShown) {
    // Typing in the same block re-renders after a short pause; moving into a block renders at once.
    if (!mmFloat.hidden && mfShown.startsWith(id + '\u0001')) { mfTimer = setTimeout(() => { mfShown = ''; mfUpdate(); }, 160); }
    else { mfShown = sig; mmFill(mmFloatBody, f.src, 'f:' + id, f.a + 1, false); mfDecorate(id); mmCurveSet($('#mfCurve'), f.src); }
  }
  mmFloat.hidden = false;
  mfDock();
}
// Docked bottom right; moves to the top when the caret is behind it.
function mfDock() {
  cancelAnimationFrame(mfDockRaf);
  mfDockRaf = requestAnimationFrame(() => {
    if (mmFloat.hidden) return;
    // Fit the diagram inside the panel's height limit (46% of the pane, at most 440px).
    const svg = mmFloatBody.querySelector('.mmd-canvas svg'), err = mmFloatBody.querySelector('.mmd-err');
    if (svg) svg.style.maxHeight = Math.max(60, Math.min(editorPane.clientHeight * 0.46, 440) - 37 - 26 - (err ? err.offsetHeight : 0)) + 'px';
    const y = offsetY(editor.value, editor.selectionStart) - edScroll.scrollTop, ph = editorPane.clientHeight, fh = mmFloat.offsetHeight;
    mmFloat.classList.toggle('top', y > ph - fh - 40 && y > fh + 40);
  });
}
edScroll.addEventListener('scroll', () => { if (!mmFloat.hidden) mfDock(); }, { passive: true });
mmFloat.addEventListener('mousedown', e => e.preventDefault());   // keep the caret (and focus) in the editor
mmFloat.addEventListener('click', e => {
  const b = e.target.closest('[data-mf]');
  if (!b) return;
  if (b.dataset.mf === 'close') { mfHidden = mfCur; mmFloat.hidden = true; editor.focus(); }
  else if (b.dataset.mf === 'curve') { if (mfF) mmFlipCurve(mfLine(mfF.a + 1), mfF.src); }
  else mmAction('zoom', mmFloatBody.querySelector('svg.mm-svg'), mfF && { ln: mfLine(mfF.a + 1), src: mfF.src });
});
// Zoom and pan of a drawn diagram (.mmd-canvas), shared by the floating preview and the preview
// pane. A view v = {s, x, y} is a CSS transform on the canvas's svg relative to its fitted place
// (transform-origin 0 0); the canvas clips it and gets .zoomed while it is not at normal size.
// Ctrl/⌘ + wheel or a pinch zooms at the pointer, a drag pans (zDrag), buttons zoom or reset.
const zNormal = v => v.s === 1 && !v.x && !v.y;
function zApply(c, v) {
  const svg = c && c.querySelector('svg');
  if (!svg) return;
  svg.style.transform = zNormal(v) ? '' : `translate(${v.x}px,${v.y}px) scale(${v.s})`;
  c.classList.toggle('zoomed', !zNormal(v));
}
// Zoom by f around a client point (default: the middle of the canvas).
function zZoom(c, v, f, clientX, clientY) {
  const svg = c && c.querySelector('svg');
  if (!svg) return;
  const r = svg.getBoundingClientRect(), L0 = r.left - v.x, T0 = r.top - v.y;   // the fitted (untransformed) corner
  if (clientX == null) { const cr = c.getBoundingClientRect(); clientX = cr.left + cr.width / 2; clientY = cr.top + cr.height / 2; }
  const cx = clientX - L0, cy = clientY - T0, s = Math.min(10, Math.max(0.25, v.s * f));
  v.x = cx - (cx - v.x) * s / v.s; v.y = cy - (cy - v.y) * s / v.s; v.s = s;
  zApply(c, v);
}
function zReset(c, v) { v.s = 1; v.x = v.y = 0; zApply(c, v); }
// A wheel event's zoom factor. A mouse notch sends ~100 at once, a pinch many small steps: each
// step is capped at about 1.5×.
const zWheel = e => Math.exp(-Math.max(-50, Math.min(50, e.deltaMode === 1 ? e.deltaY * 25 : e.deltaY)) * 0.008);
// Drag to pan (one pointer) and pinch (two) on the canvases inside `root`. pick(e) returns
// {c, v} for a pointerdown that should start a drag, or null.
function zDrag(root, pick) {
  const ptrs = new Map();
  let cur = null, last = null;
  root.addEventListener('pointerdown', e => {
    if (e.button > 0) return;
    const t = cur && ptrs.size ? cur : pick(e);
    if (!t || (cur && t.c !== cur.c)) return;
    cur = t;
    t.c.setPointerCapture(e.pointerId);
    ptrs.set(e.pointerId, [e.clientX, e.clientY]); last = null;
    t.c.classList.add('dragging');
  });
  root.addEventListener('pointermove', e => {
    if (!ptrs.has(e.pointerId) || !cur) return;
    const prev = ptrs.get(e.pointerId), { c, v } = cur;
    ptrs.set(e.pointerId, [e.clientX, e.clientY]);
    if (ptrs.size === 1) { v.x += e.clientX - prev[0]; v.y += e.clientY - prev[1]; zApply(c, v); return; }
    const [a, b] = [...ptrs.values()];
    const d = Math.hypot(a[0] - b[0], a[1] - b[1]), mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    if (last) { v.x += mid[0] - last.mid[0]; v.y += mid[1] - last.mid[1]; zZoom(c, v, d / last.d, mid[0], mid[1]); }
    last = { d, mid };
  });
  const up = e => {
    ptrs.delete(e.pointerId); last = null;
    if (!ptrs.size && cur) { cur.c.classList.remove('dragging'); cur = null; }
  };
  root.addEventListener('pointerup', up);
  root.addEventListener('pointercancel', up);
}

// The floating preview: its view survives redraws while the caret stays in the same diagram
// (mfV.id) and resets when it moves to another one. Buttons always shown, double-click resets.
const mfV = { s: 1, x: 0, y: 0, id: null };
const MF_ZOOM = '<div class="mf-zoom" role="group" aria-label="Zoom"><button type="button" data-fz="in" title="Zoom in (Ctrl + wheel)" aria-label="Zoom in">+</button>' +
  '<button type="button" data-fz="out" title="Zoom out" aria-label="Zoom out">−</button><button type="button" data-fz="fit" title="Show the whole diagram (double-click)" aria-label="Reset zoom">⟲</button></div>';
const mfCanvas = () => mmFloatBody.querySelector('.mmd-canvas');
// After a (re)draw: the zoom buttons and the current view.
function mfDecorate(id) {
  if (mfV.id !== id) { mfV.id = id; mfV.s = 1; mfV.x = mfV.y = 0; }
  const c = mfCanvas();
  if (c && !c.querySelector('.mf-zoom')) c.insertAdjacentHTML('beforeend', MF_ZOOM);
  zApply(c, mfV);
}
mmFloatBody.addEventListener('click', e => {
  const b = e.target.closest('[data-fz]');
  if (!b) return;
  if (b.dataset.fz === 'fit') zReset(mfCanvas(), mfV); else zZoom(mfCanvas(), mfV, b.dataset.fz === 'in' ? 1.25 : 0.8);
});
mmFloatBody.addEventListener('dblclick', e => { if (!e.target.closest('.mf-zoom') && e.target.closest('.mmd-canvas')) zReset(mfCanvas(), mfV); });
mmFloat.addEventListener('wheel', e => {
  if (e.ctrlKey || e.metaKey) {                       // Ctrl/⌘ + wheel, and trackpad pinches
    if (!e.target.closest('.mmd-canvas')) return;
    e.preventDefault();
    zZoom(mfCanvas(), mfV, zWheel(e), e.clientX, e.clientY);
    return;
  }
  // A plain wheel scrolls the editor underneath (the panel is not inside its scroller), unless
  // the panel's own content needs scrolling.
  if (mmFloatBody.scrollHeight > mmFloatBody.clientHeight + 1 && e.target.closest('.mm-float-body')) return;
  e.preventDefault();
  const k = e.deltaMode === 1 ? 25 : e.deltaMode === 2 ? edScroll.clientHeight : 1;
  edScroll.scrollTop += e.deltaY * k;
}, { passive: false });
zDrag(mmFloatBody, e => {
  const c = e.target.closest('.mmd-canvas');
  return c && !e.target.closest('.mf-zoom') && c.querySelector('svg') ? { c, v: mfV } : null;
});

// The preview pane: each diagram's view (by its block key, data-zk) lasts while the document is
// open, across redraws; renderPreview() restores it. Dragging pans only once a diagram is zoomed,
// so at normal size the page scrolls as usual. Buttons are in the diagram's hover bar.
const pvZoom = { doc: null, views: new Map() };
function pvView(mmd) {
  const k = mmd.dataset.zk;
  if (!pvZoom.views.has(k)) pvZoom.views.set(k, { s: 1, x: 0, y: 0 });
  return pvZoom.views.get(k);
}
function pvZoomRestore() {
  if (!active) return;
  if (pvZoom.doc !== active.id) { pvZoom.doc = active.id; pvZoom.views.clear(); }
  for (const mmd of preview.querySelectorAll('.mmd[data-zk]')) {
    const v = pvZoom.views.get(mmd.dataset.zk);
    if (v && !zNormal(v)) zApply(mmd.querySelector('.mmd-canvas'), v);
  }
}
function pvZoomButton(b) {
  const mmd = b.closest('.mmd[data-zk]'), c = mmd && mmd.querySelector('.mmd-canvas');
  if (!c) return;
  const v = pvView(mmd);
  if (b.dataset.mm === 'zfit') zReset(c, v); else zZoom(c, v, b.dataset.mm === 'zin' ? 1.25 : 0.8);
}
preview.addEventListener('wheel', e => {
  if (!(e.ctrlKey || e.metaKey)) return;
  const mmd = e.target.closest('.mmd[data-zk]'), c = mmd && e.target.closest('.mmd-canvas');
  if (!c || !c.querySelector('svg')) return;
  e.preventDefault();
  zZoom(c, pvView(mmd), zWheel(e), e.clientX, e.clientY);
}, { passive: false });
zDrag(preview, e => {
  const c = e.target.closest('.mmd-canvas.zoomed'), mmd = c && c.closest('.mmd[data-zk]');
  return mmd ? { c, v: pvView(mmd) } : null;
});

/* ---------- Toolbar: insert a starter diagram ---------- */
function insertDiagram(kind) {
  if (active && effView() === 'visual') { visPart.close(true); vis.insertPart('```mermaid\n' + MM.TEMPLATES[kind] + '\n```'); return; }
  insertMermaid(MM.TEMPLATES[kind]);
}
function insertMermaid(src) { insertBlock('```mermaid\n' + src + '\n```', 11 + src.split('\n')[0].length); }
// Insert a block of lines at the caret's line (or after it), with blank lines around; the caret
// ends `caret` characters into the block. One edit(), so one undo step.
function insertBlock(block, caret) {
  if (!active) return;
  if (effView() === 'preview') setView(narrowMQ.matches ? 'edit' : 'split');
  const v = editor.value, s = editor.selectionStart;
  const ls = v.lastIndexOf('\n', s - 1) + 1;
  let le = v.indexOf('\n', s); if (le < 0) le = v.length;
  const prevBlank = ls === 0 || !v.slice(v.lastIndexOf('\n', ls - 2) + 1, ls - 1).trim();
  let from = le, to = le, text = '\n\n' + block;
  if (!v.slice(ls, le).trim()) { from = ls; to = le; text = (prevBlank ? '' : '\n') + block; }
  const at = from + text.length - block.length + caret;
  // Keep it apart from what follows, or a table, list or paragraph below would run into it.
  if (to < v.length) { const ne = v.indexOf('\n', to + 1); if (v.slice(to + 1, ne < 0 ? v.length : ne).trim()) text += '\n'; }
  edit(from, to, text, at, at);
  editor.focus();
}

/* ---------- Guides (Markdown, Mermaid): read-only pages, every example with Insert / Copy ---------- */
const REFS = { md: { title: 'Markdown guide', src: 'mdRefSrc' }, mermaid: { title: 'Mermaid guide', src: 'mmRefSrc' } };
const refDlg = $('#refDialog'), refBody = $('#refBody');
// Markdown source coloured like the editor overlay (same line states: fences, tables, setext headings).
function hlMarkdown(text) {
  const lines = text.split('\n'), out = [], fmEnd = MD.frontMatter(lines);
  let fence = null, fenceMm = false, table = false, mmCtx = 'pre';
  lines.forEach((l, i) => {
    let setext = 0;
    if (i > fmEnd && !fence && l.trim() && i + 1 < lines.length) {
      const nx = lines[i + 1];
      if (/^ {0,3}=+[ \t]*$/.test(nx)) setext = 1;
      else if (/^ {0,3}-+[ \t]*$/.test(nx) && !/^\s*([-*+>#]|\d+[.)]|`{3}|~{3})/.test(l)) setext = 2;
    }
    if (i > fmEnd && !fence && !table && l.includes('|') && i + 1 < lines.length && RE_HL_DELIM.test(lines[i + 1]) && lines[i + 1].includes('-')) table = true;
    else if (table && !l.trim()) table = false;
    const f = i > fmEnd ? l.match(/^ {0,3}(`{3,}|~{3,})(.*)$/) : null;
    const opens = !fence && !!f && !(f[1][0] === '`' && f[2].includes('`'));
    if (opens) table = false;
    if (i <= fmEnd) { out.push(hlLine(l, 'y', 0)); return; }
    if (fence && fenceMm) { out.push(hlLine(l, 'fm:' + mmCtx, 0)); mmCtx = MD.mmNext(mmCtx, l); }
    else out.push(hlLine(l, fence ? 'f' : opens ? 'o' : table ? 't' : '', setext));
    if (opens) { fence = f[1]; fenceMm = MD.fenceLang(f[2]) === 'mermaid'; mmCtx = 'pre'; }
    else if (fence && f && f[1][0] === fence[0] && f[1].length >= fence.length && !f[2].trim()) fence = null;
  });
  return out.join('\n');
}
function refExample(src, codeHtml) {
  const ex = document.createElement('div');
  ex.className = 'ref-ex';
  ex.dataset.src = src;
  ex.innerHTML = '<div class="ref-src"><div class="ref-acts">' +
    '<button class="btn" type="button" data-ref="insert" title="Insert into the document at the caret"><svg class="ic"><use href="#i-plus"/></svg>Insert</button>' +
    '<button class="btn" type="button" data-ref="copy" title="Copy the source"><svg class="ic"><use href="#i-copy"/></svg>Copy</button></div>' +
    `<div class="codeblock"><pre><code>${codeHtml}</code></pre></div></div>`;
  return ex;
}
function buildRef(kind) {
  const box = document.createElement('div');
  box.dataset.kind = kind;
  box.innerHTML = `<article class="md">${MD.parse($('#' + REFS[kind].src).textContent.trim()).html}</article>`;
  // Mermaid examples: the source beside the drawing.
  box.querySelectorAll('.mmd[data-src]').forEach(el => {
    const ex = refExample(el.dataset.src, MD.highlight(el.dataset.src, 'mermaid'));
    el.before(ex); ex.append(el);
  });
  // Markdown examples (```example): the source beside what it renders to.
  box.querySelectorAll('.codeblock code.language-example').forEach(code => {
    const cb = code.closest('.codeblock'), src = code.textContent;
    const ex = refExample(src, `<span class="hl-snip">${hlMarkdown(src)}</span>`);
    const out = document.createElement('div');
    out.className = 'ref-out md';
    out.innerHTML = MD.parse(src, mdOpts(null)).html;
    out.querySelectorAll('input[type=checkbox]').forEach(c => { c.disabled = true; });
    ex.append(out); cb.replaceWith(ex);
  });
  renderDiagrams(box, null);
  resolveImages(box, null);   // remote example pictures stay blocked
  return box;
}
function showRef(kind) {
  let box = refBody.querySelector(`:scope > [data-kind="${kind}"]`);
  if (!box) { box = buildRef(kind); refBody.append(box); }
  for (const b of refBody.children) b.hidden = b !== box;
  $('#refTitle').textContent = REFS[kind].title;
  $('#refNav').innerHTML = $$(':scope > article > h2', box).map((h, i) => `<button type="button" data-i="${i}">${esc(h.textContent)}</button>`).join('');
  $$('[data-ref="insert"]', box).forEach(b => { b.disabled = !active; });
  if (!refDlg.open) refDlg.showModal();
  refBody.scrollTop = 0;
}
const showMarkdownRef = () => showRef('md'), showMermaidRef = () => showRef('mermaid');
$('#refClose').addEventListener('click', () => refDlg.close());
refDlg.addEventListener('click', e => { if (e.target === e.currentTarget) refDlg.close(); });
$('#refNav').addEventListener('click', e => {
  const b = e.target.closest('button[data-i]');
  if (b) $$(':scope > div:not([hidden]) > article > h2', refBody)[+b.dataset.i].scrollIntoView({ block: 'start' });
});
refBody.addEventListener('click', e => {
  const mb = e.target.closest('[data-mm]');
  if (mb) { mmAction(mb.dataset.mm, mb.closest('.mmd').querySelector('svg.mm-svg')); return; }
  const a = e.target.closest('a[href^="#"], a.wikilink');
  if (a) {   // #ref-md / #ref-mermaid switch guides, #section scrolls to it; links in examples stay put
    e.preventDefault();
    const h = a.getAttribute('href') || '', k = h.match(/^#ref-(md|mermaid)$/);
    if (k) showRef(k[1]);
    else if (!a.closest('.ref-ex')) $$(':scope > div:not([hidden]) > article > [id]', refBody).find(x => x.id === 'h-' + h.slice(1))?.scrollIntoView({ block: 'start' });
    return;
  }
  const rb = e.target.closest('[data-ref]');
  if (!rb) return;
  const ex = rb.closest('.ref-ex'), src = ex.dataset.src, diagram = !!ex.querySelector(':scope > .mmd');
  if (rb.dataset.ref === 'insert') {
    if (!active) { toast('Open a document first.'); return; }
    refDlg.close();
    if (diagram) insertMermaid(src); else insertBlock(src, src.length);
    toast('Example inserted');
  } else if (!navigator.clipboard) toast('Copying needs clipboard access.');
  else navigator.clipboard.writeText(diagram ? '```mermaid\n' + src + '\n```' : src).then(() => toast('Example copied'), () => toast('Could not copy to the clipboard.'));
});

/* =====================================================================
   Preview interactions
   ===================================================================== */
preview.addEventListener('keydown', e => { const t = e.target.closest('.tag'); if (t && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); t.click(); } });
// A sequence participant with several links (link / links lines): its menu, wherever the diagram is drawn.
function mmLinksMenu(g) {
  let list = [];
  try { list = JSON.parse(g.dataset.mmLinks); } catch {}
  openMenu(g, list.map(l => ({ label: l.name, icon: 'link', action: () => window.open(MD.safeUrl(l.url), '_blank', 'noopener,noreferrer') })));
}
document.addEventListener('click', e => { const g = e.target.closest?.('[data-mm-links]'); if (g) { e.preventDefault(); mmLinksMenu(g); } });
document.addEventListener('keydown', e => { if ((e.key === 'Enter' || e.key === ' ') && e.target.matches?.('[data-mm-links]')) { e.preventDefault(); mmLinksMenu(e.target); } });
// A middle click on a [[link]] or a backlink opens that document in a background tab.
previewPane.addEventListener('mousedown', e => { if (e.button === 1 && e.target.closest('a.wikilink, .backlinks [data-open]')) e.preventDefault(); });
previewPane.addEventListener('auxclick', e => {
  if (e.button !== 1) return;
  const wl = e.target.closest('a.wikilink'), bl = e.target.closest('.backlinks [data-open]');
  if (wl && wl.dataset.wl) { e.preventDefault(); followWiki(wl.dataset.wl, wl.dataset.wh, true); }
  else if (bl) { e.preventDefault(); if (active) tabKeep(active.id); openDoc(bl.dataset.open, { tab: 'bg' }); }
});
preview.addEventListener('click', e => {
  const tag = e.target.closest('.tag[data-tag]');
  if (tag) {
    tagFilter = null; setTagFilter(tag.dataset.tag);
    if (narrowMQ.matches) openDrawer(); else if (!settings.sidebar) { settings.sidebar = true; saveSettings(); applySidebar(); }
    return;
  }
  const cb = e.target.closest('input[type=checkbox][data-line]');
  if (cb) { toggleTask(+cb.dataset.line, cb.checked); return; }
  const mb = e.target.closest('[data-mm]');
  if (mb && /^z(in|out|fit)$/.test(mb.dataset.mm)) { pvZoomButton(mb); return; }
  if (mb && mb.dataset.mm === 'curve') { mmPreviewCurve(mb.closest('.mmd')); return; }
  if (mb) { mmAction(mb.dataset.mm, mb.closest('.mmd').querySelector('svg.mm-svg'), mmOrigin(mb.closest('.mmd'))); return; }
  if (e.target.closest('.img-bg')) { e.preventDefault(); toggleImgBg(); return; }
  const fb = e.target.closest('.img-fold, .img-bar');
  if (fb) { e.preventDefault(); imgToggle(fb.closest('.img-box'), fb); return; }
  const img = e.target.closest('img');
  if (img && viewableImg(img)) { openImageViewer(img); return; }
  const copy = e.target.closest('[data-copy]');
  if (copy) { copyCode(copy.closest('.codeblock').querySelector('code').textContent, copy); return; }
  const wl = e.target.closest('a.wikilink');
  if (wl) { e.preventDefault(); followWiki(wl.dataset.wl, wl.dataset.wh, e.ctrlKey || e.metaKey); return; }
  const bl = e.target.closest('.backlinks [data-open]');
  if (bl) { if (active) tabKeep(active.id); openDoc(bl.dataset.open, { tab: e.ctrlKey || e.metaKey ? 'bg' : 'open' }); return; }
  // A relative link to another document of the repo opens it here (a folder: its README).
  const a = active && e.target.closest('a[href]');
  if (a && followLink(a, e.ctrlKey || e.metaKey)) e.preventDefault();
});
// A link in the preview or the Visual view to another document or a place in this one (the parser marks
// every link to open apart): false when it leads elsewhere, which the browser opens.
function followLink(a, bg) {
  const href = a.getAttribute('href'), to = linkTarget(active, href);
  if (to != null) {
    const d = liveDocs().find(x => x._path === to) || liveDocs().find(x => x._path && /^(readme|index)\.md$/i.test(pBase(x._path)) && pDir(x._path) === to.replace(/\/$/, ''));
    if (!d) { toast('That link points to no document in the repository.'); return true; }
    tabKeep(active.id);
    openDoc(d.id, { tab: bg ? 'bg' : 'open' });
    const frag = href.split('#')[1];
    if (frag && !bg) setTimeout(() => { const h = headingsNow().find(x => x.id === decodeURIComponent(frag)); if (h) goToHeading(h.id, h.line); }, 0);
    return true;
  }
  if (!href.startsWith('#')) return false;
  const id = decodeURIComponent(href.slice(1)), h = headingsNow().find(x => x.id === id);
  if (h) { goToHeading(h.id, h.line); return true; }
  // Footnote references and back-links scroll within the preview.
  const el = id && preview.querySelector('#' + CSS.escape(id));
  if (el) {
    const t = el.getBoundingClientRect().top - previewPane.getBoundingClientRect().top + previewPane.scrollTop - 24;
    previewPane.scrollTop = Math.max(0, t);
  }
  return true;
}
// Double-click: a zoomed diagram goes back to normal size, one at normal size opens the viewer.
preview.addEventListener('dblclick', e => {
  const c = e.target.closest('.mmd-canvas'), mmd = c && c.closest('.mmd[data-zk]');
  if (!c) return;
  if (mmd && c.classList.contains('zoomed')) zReset(c, pvView(mmd)); else mmAction('zoom', c.querySelector('svg.mm-svg'), mmOrigin(c.closest('.mmd')));
});
function toggleTask(line, checked) {
  if (!active) return;
  const lines = active.content.split('\n');
  const l = lines[line];
  if (l == null) return;
  const m = l.match(/^(\s*(?:>\s?)*\s*(?:[-*+]|\d+[.)])\s+)\[([ xX])\]/);
  if (!m || (m[2] !== ' ') === checked) return;
  // Replace just the one character inside the brackets through edit(), so the change
  // joins the editor's native undo history, then put caret, scroll and focus back.
  const vl = toView(line, true);      // opens a fold holding the line first
  const pos = lineStart(editor.value, vl) + m[1].length + 1;
  const s = editor.selectionStart, e = editor.selectionEnd, top = edScroll.scrollTop, pvTop = previewPane.scrollTop;
  const hadFocus = document.activeElement;
  edit(pos, pos + 1, checked ? 'x' : ' ', s, e);
  expectEd = top; edScroll.scrollTop = top;
  renderPreview();
  expectPv = pvTop; previewPane.scrollTop = pvTop;
  if (hadFocus !== editor) {
    const cb = preview.querySelector(`input[type=checkbox][data-line="${line}"]`);
    if (cb) cb.focus({ preventScroll: true }); else editor.blur();
  }
}

/* =====================================================================
   View mode, theme, sidebar
   ===================================================================== */
let focusChanges = false, focusComments = false, backToChanges = false, backToComments = false;   // open before focus mode, and before Ctrl+Alt+P
let changesOn = false, hasGit = false, ownBranch = false;   // the Changes pane (changes.js), and whether there is something to compare with
let commentsOn = false;                          // the Comments pane (commentpane.js), in the same place
const sideOn = () => changesOn || commentsOn;
const sideOff = () => { if (changesOn) setChanges(false); else if (commentsOn) setComments(false); };
let focusOn = false, focusFrom = 'edit', focusView = 'edit';     // focus mode shows the editor, or the preview when started from Preview
// In somebody's draft, for who never chose a view: as the page looks, not split.
const chosenView = () => (bridge.guest && !settings.chose && settings.view === 'split' ? 'visual' : settings.view || 'split');
const narrowView = () => (settings.mobileView === 'split' ? 'edit' : settings.mobileView) || (chosenView() === 'visual' ? 'visual' : 'edit');
// Changes stands beside the text: from Preview that is the view written in last, and Preview comes back after it.
let textView = null;
const besideView = () => (/^(?:visual|edit|split)$/.test(textView || settings.lastView) ? textView || settings.lastView : 'split');
const wideView = () => (sideOn() && settings.view === 'preview' ? besideView() : chosenView());
const effView = () => (focusOn ? focusView : narrowMQ.matches ? narrowView() : wideView());
// A window made narrow or wide (a phone that is turned) stays in the Visual view, or out of it.
function keepVisual() {
  const was = app.dataset.view, key = narrowMQ.matches ? 'mobileView' : 'view', to = narrowMQ.matches ? narrowView() : chosenView();
  if (focusOn || !active || was === 'preview' || (was === 'visual') === (to === 'visual')) return;
  settings[key] = was === 'visual' ? was : narrowMQ.matches ? 'edit' : 'split';
  saveSettings();
}
function applyView() {
  const v = effView(), was = app.dataset.view;
  if (was === 'visual' && v !== 'visual') { visPart.close(); vis.leave(); edOwn = vis.text(); if (active && visDoc === active.id) foldsDue = { id: active.id, text: active.content, lines: visFoldLines() }; visualEl.blur(); $('#visualLink').hidden = $('#visualTable').hidden = true; visTools.hide(); }
  app.dataset.view = v;
  if (v !== 'preview' && !focusOn && !narrowMQ.matches) textView = v;
  app.classList.toggle('beside', sideOn()); app.classList.toggle('changes', changesOn); app.classList.toggle('comments', commentsOn);
  if (v !== 'edit' && v !== 'visual' && previewStale && !sideOn()) renderPreview();
  if (v === 'visual') { if (!visFollow() && was !== v) visFolds(); } else if (v !== 'preview') { visToEditor(); edFolds(); }
  vis.mark(v === 'visual' && focusOn);
  if (find.open) findPlace();
  if (was !== v) { if (find.open && v === 'preview') closeFind(false); findPlace(); find.pos = v === 'visual' ? null : editor.selectionStart; find.text = null; if (find.open && v !== 'visual') renderEditorHL(); visFind(true); }
  if (was !== v) visToolbar();
  // With the changes beside it, Split is the Markdown text; in a narrow window the changes are alone.
  const pressed = !sideOn() ? v : narrowMQ.matches ? '' : v === 'split' ? 'edit' : v;
  $$('.seg [data-view]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.view === pressed)));
  $('#changesBtn').setAttribute('aria-pressed', String(changesOn));
  $('#commentsBtn').setAttribute('aria-pressed', String(commentsOn));
  changes.set(changesOn, ownBranch);
  comments.set(commentsOn); comments.repaint();
  requestAnimationFrame(() => { computeAnchors(); queueSync('ed'); });
}
function setView(v) {
  comments.keep();
  const from = effView(), at = active && from !== v ? viewPlace(from) : null;
  if (narrowMQ.matches || v === 'split' || v === 'preview') { changesOn = commentsOn = false; if (!narrowMQ.matches) settings.changes = false; }   // the preview has their place
  rememberView();
  if (narrowMQ.matches) settings.mobileView = v; else settings.view = v;
  settings.chose = true;
  saveSettings();
  if (v === 'preview') renderPreview();
  applyView();
  if (at && (from === 'visual' || v === 'visual')) goToPlace(at, v);
  mfUpdate();
}
/* The Changes pane stands beside the text in the preview's place, or alone in a narrow window. */
const changes = createChanges($('#changesPane'), {
  path: () => (active && !active.deleted ? active._path || '' : null),
  text: () => active.content,
  plain: () => effView() === 'visual',
  caret: () => (effView() === 'visual' ? vis.has(document.activeElement) : document.activeElement === editor) && !narrowMQ.matches ? presentLine() : null,
  go: (line, caret) => {
    if (narrowMQ.matches) { if (!caret) return; setChanges(false); }
    const pos = lineStart(active.content, line);
    if (effView() === 'visual') { visPart.close(); if (caret) { vis.focus(); vis.goTo(pos); vis.reveal(); } else visShowLine(line); return; }
    toView(line, true);   // opens a fold that hides it
    const p = edPos(pos);
    editor.setSelectionRange(p, p);
    if (caret) editor.focus({ preventScroll: true });
    updateCurLine(); revealCaret();
  },
  all: path => allChanges(path),
  close: () => setChanges(false),
});
function setChanges(on) {
  if (on && (!hasGit || !active)) return;
  if (on && focusOn) setFocus(false);
  rememberView();
  const from = effView(), at = active ? viewPlace(from) : null;
  changesOn = on; if (on) commentsOn = false;
  if (!narrowMQ.matches) { settings.changes = on; saveSettings(); }   // a narrow window always begins with the text
  applyView();
  if (at && effView() !== from) goToPlace(at, effView());
  mfUpdate();
}
$('#changesBtn').addEventListener('click', () => setChanges(!changesOn));
/* ---------- Comments (commentpane.js, and comments.js: how they are kept in the page) ---------- */
const C_MARKS = ['c-open', 'c-now'];
let cmLive = null, cmSaid = 0, cmOpen = 0;                   // the page as it is shown in this view, read: {root, doc, text, p}
// The page the reader sees: read once for each text. Null where it is only Markdown.
function cmPage() {
  const v = effView(), root = v === 'visual' ? visualEl : v === 'preview' || (v === 'split' && !sideOn()) ? preview : null;
  if (!root || !active) return null;
  if (!cmLive || cmLive.root !== root || cmLive.doc !== active.id || cmLive.text !== active.content || !cmLive.p.shown()) cmLive = { root, doc: active.id, text: active.content, p: readPage(root) };
  return cmLive.p;
}
// A place of one reading of the page in another one of it, which hardly ever differs.
function cmIn(to, from, at) {
  if (at.thing) return { thing: to.things[from.things.indexOf(at.thing)] };
  return to === from || to.t === from.t || !at.e ? at : locatePlace(to, nameOf(from, at));
}
function cmPaint(list, p) {
  if (!BR_OK) return;
  const out = { 'c-open': [], 'c-now': [] }, v = effView(), live = list.length && !(narrowMQ.matches && sideOn()) ? cmPage() : null;
  for (const x of list) {
    let r = null;
    if (live) { const at = x.at.thing ? null : cmIn(live, p, x.at); r = at && at.e ? live.range(at.s, at.e) : null; if (r) out[x.now ? 'c-now' : 'c-open'].push(new StaticRange(r)); }
    if (v === 'edit' || v === 'split') for (const q of cmLines(sourceOf(p, active.content, x.at))) out[x.now ? 'c-now' : 'c-open'].push(q);
  }
  for (const k of C_MARKS) if (out[k].length) { const g = new Highlight(...out[k]); g.priority = k === 'c-now' ? 1 : 0; CSS.highlights.set(k, g); } else CSS.highlights.delete(k);
}
// A piece of the text in the coloured lines behind the textarea, line by line; what is folded has none.
function cmLines({ a, b }) {
  const text = active.content, out = [];
  if (!hlEls.length) return out;
  let L = rowOf(text, a), p = startsOf(text)[L];
  for (; p < b; L++) {
    const z = text.indexOf('\n', p), end = z < 0 ? text.length : z, k = toView(L), row = viewStarts().starts[k] === L ? hlEls[k] : null;
    if (row && !isFoldTok(srcLines(editor.value)[k] || '')) { const s = hlPoint(row, Math.max(a, p) - p), e = hlPoint(row, Math.min(b, end) - p); if (s && e) out.push(new StaticRange({ startContainer: s[0], startOffset: s[1], endContainer: e[0], endOffset: e[1] })); }
    if (z < 0) break;
    p = z + 1;
  }
  return out;
}
function hlPoint(row, k) {
  const w = document.createTreeWalker(row, 4);
  let last = null;
  while (w.nextNode()) { const n = w.currentNode; last = n; if (k <= n.data.length) return [n, k]; k -= n.data.length; }
  return last && [last, last.data.length];
}
// Who writes here, where nobody logs in.
async function askName() {
  const v = await promptDialog('Your name, as it stands with your comments', 'Name', settings.commentName ? 'Change' : 'Continue', [], settings.commentName || '');
  if (!v || !v.trim()) return null;
  settings.commentName = v.trim().slice(0, 80); saveSettings();
  return settings.commentName;
}
const K_WORDS = 'md-editor:comment-words';     // of the page typed in last: {page, x}
const pageOf = id => { const d = docs.find(x => x.id === id); return (d && d._path) || id; };
const comments = createComments($('#commentsPane'), {
  path: () => (active && !active.deleted ? active.id : null),
  there: id => docs.some(d => d.id === id && !d.deleted),
  text: () => active.content,
  note(id, x) {
    const some = Object.keys(x).length > 0;
    if (some || readJSON(K_WORDS, {}).page === pageOf(id)) writeJSON(K_WORDS, some ? { page: pageOf(id), x } : {});
  },
  noted(id) { const had = readJSON(K_WORDS, {}); return (had.page === pageOf(id) && had.x) || {}; },
  parsed() { const root = document.implementation.createHTMLDocument('').createElement('article'); root.innerHTML = MD.parse(active.content, mdOpts(active)).html; return root; },
  ready: () => { if (active && effView() === 'visual') { visPart.flush(); vis.flush(); } },
  write: cmWrite,
  async me() { return standalone ? settings.commentName || askName() : session.user.name || session.user.login; },
  rename: standalone ? askName : null,
  known: () => (standalone ? settings.commentName : session.user && (session.user.name || session.user.login)) || null,
  paint: cmPaint,
  show: cmShow,
  back: () => { if (narrowMQ.matches) setComments(false); focusDoc(); },
  start: commentHere,
  menu: openMenu, toast,
  counted(n) {
    // (in a narrow window the button is in the ⋯ menu, and that says so)
    cmOpen = n;
    for (const c of [$('#commentsBtn b'), $('#moreBtn b')]) { c.textContent = n || ''; c.hidden = !n; }
    if (n) $('#moreBtn b').insertAdjacentHTML('beforeend', `<span class="only-said"> open ${n === 1 ? 'comment' : 'comments'}</span>`);
    $('#commentsBtn').setAttribute('aria-label', n ? `Comments, ${n} open` : 'Comments');
  },
  open: () => setComments(true),
  close: () => { setComments(false); if (!narrowMQ.matches) focusDoc(); },
});
function setComments(on) {
  if (on && !active) return;
  if (on && focusOn) setFocus(false);
  rememberView();
  const from = effView(), at = active ? viewPlace(from) : null;
  commentsOn = on;
  if (on) { changesOn = false; if (!narrowMQ.matches) { settings.changes = false; saveSettings(); } }
  applyView();
  if (at && effView() !== from) goToPlace(at, effView());
  mfUpdate();
}
$('#commentsBtn').addEventListener('click', () => setComments(!commentsOn));
$('#commentBtn').addEventListener('mousedown', e => e.preventDefault());
$('#commentBtn').addEventListener('click', commentHere);
// The text with other comments in it: one step for Undo, and the caret, the keyboard and what is in sight stay.
function cmWrite(next) {
  const was = active.content;
  if (next === was) return;
  const held = document.activeElement;
  if (effView() === 'visual') { visPart.flush(); if (active.content !== was) return; const top = visualPane.scrollTop; vis.newStep(); vis.setSource(next); visualPane.scrollTop = top; }
  else {
    let a = 0, z = 0;
    while (a < was.length && a < next.length && was[a] === next[a]) a++;
    while (z < was.length - a && z < next.length - a && was[was.length - 1 - z] === next[next.length - 1 - z]) z++;
    const put = next.slice(a, next.length - z), A = edPos(a), B = Math.max(A, edPos(was.length - z)), s = editor.selectionStart, e = editor.selectionEnd, top = edScroll.scrollTop, d = put.length - (B - A);
    const map = x => (x <= A ? x : x >= B ? x + d : Math.min(x, A + put.length));
    visReplay = true;
    try { edit(A, B, put, map(s), map(e)); } finally { visReplay = false; }
    onContentChanged(null);
    edScroll.scrollTop = top;
  }
  if (held && held !== document.activeElement && held.isConnected) held.focus({ preventScroll: true }); else if (!held || held === document.body) document.activeElement?.blur();
}
// That place in sight, in the view there is.
function cmShow(at, p) {
  if (narrowMQ.matches) setComments(false);
  const v = effView(), src = sourceOf(p, active.content, at);
  if (v === 'visual' || v === 'preview') {
    const live = cmPage(), q = cmIn(live, p, at), pane = v === 'visual' ? visualPane : previewPane, first = q.thing ? q.thing.el : q.e ? live.range(q.s, q.e) : null;
    const el = first && (first.startContainer ? first.startContainer.parentElement : first);
    if (!el) { if (v === 'visual') visShowLine(rowOf(active.content, src.a)); return; }
    if (v === 'visual') vis.show(el);
    for (let d = el; d && d !== pane; d = d.parentElement) if (d.tagName === 'DETAILS') d.open = true;
    const r = first.getBoundingClientRect(), b = pane.getBoundingClientRect();
    if (r.top < b.top + 8 || r.bottom > b.bottom - 24) pane.scrollTop += r.top - b.top - b.height / 3;
    return;
  }
  toView(rowOf(active.content, src.a), true);
  const a = edPos(src.a), held = document.activeElement;
  editor.setSelectionRange(a, a);
  updateCurLine(); revealCaret();
  if (held !== document.activeElement) held.focus({ preventScroll: true });
}
// A comment on what is selected, or else on the line the caret is in.
function commentHere() {
  if (!active) return;
  closeMenu();
  const where = cmSelected(), id = active.id;
  if (!commentsOn) setComments(true);
  if (active && active.id === id) comments.start(where);
}
function cmSelected() {
  const v = effView(), p = comments.page();
  if (v === 'visual' || v === 'preview') {
    visPart.close();
    const live = cmPage(), sel = getSelection(), s = v === 'visual' ? vis.state() : {}, el = s.part || s.image;
    const thing = el && live.things.find(x => x.el === el || el.contains(x.el));
    if (thing) return cmIn(p, live, { thing });
    let r = v === 'visual' ? vis.selected() : sel.rangeCount && !sel.isCollapsed && preview.contains(sel.anchorNode) ? sel.getRangeAt(0) : null;
    if (!r) {                                    // the line the caret is in, without what is under it
      const c = v === 'visual' && vis.caretRange(), n = c && (c.startContainer.nodeType === 1 ? c.startContainer.childNodes[c.startOffset] || c.startContainer : c.startContainer), e = n && (n.nodeType === 1 ? n : n.parentElement).closest('p,li,td,th,h1,h2,h3,h4,h5,h6,pre,dt,dd,.callout-title');
      if (!e || !live || !visualEl.contains(e)) return { page: true };
      const sub = e.matches('li') && e.querySelector('ul,ol');
      r = document.createRange(); r.selectNodeContents(e); if (sub) r.setEndBefore(sub);
    }
    const at = trimmed(live, live.pos(r.startContainer, r.startOffset), live.pos(r.endContainer, r.endOffset));
    return at ? cmIn(p, live, at) : { page: true };
  }
  const text = active.content, full = x => unfoldText(editor.value.slice(0, x)).length;
  let a = full(editor.selectionStart), b = full(editor.selectionEnd);
  if (a === b) { a = text.lastIndexOf('\n', a - 1) + 1; b = text.indexOf('\n', a); if (b < 0) b = text.length; }
  return text.slice(a, b).trim() ? placeOf(p, text, a, b) : { page: true };
}
// The comment the caret is on, in the pane.
function cmCaret() {
  clearTimeout(cmSaid);
  if (commentsOn && !narrowMQ.matches) cmSaid = setTimeout(() => {
    if (!commentsOn || !active) return;
    if (effView() === 'visual') { const c = vis.has(document.activeElement) && vis.caretRange(), live = c && cmPage(); if (live && live.t === comments.page().t) comments.caret(live.pos(c.startContainer, c.startOffset)); return; }
    if (document.activeElement !== editor) return;
    const a = unfoldText(editor.value.slice(0, editor.selectionStart)).length, hit = comments.near((p, at) => { const s = sourceOf(p, active.content, at); return s.a <= a && a <= s.b; });
    if (hit) comments.caret(hit.s);
  }, 120);
}
// Safari and Chromium have one history for all fields of a page: Undo in the text first takes back, one by one, what was
// typed in the comments since. So it goes on until the text is another one, and what is written there stays.
editor.addEventListener('keydown', e => {
  const k = e.key.toLowerCase();
  if (!(isMac ? e.metaKey : e.ctrlKey) || e.altKey || e.isComposing || (k !== 'z' && !(k === 'y' && !isMac && !e.shiftKey))) return;
  e.preventDefault();
  const was = editor.value, boxes = $$('#commentsPane textarea, #find input').map(b => [b, b.value]);
  for (let n = 0; n < 5000 && editor.value === was && document.execCommand(k === 'y' || e.shiftKey ? 'redo' : 'undo');) n++;
  for (const [b, v] of boxes) if (b.value !== v) b.value = v;
  if (document.activeElement !== editor) editor.focus({ preventScroll: true });
});
editor.addEventListener('keyup', cmCaret); editor.addEventListener('mouseup', cmCaret);
function applyTheme() {
  const t = settings.theme;
  if (gDlg.open) requestAnimationFrame(() => { renderGraphLegend(); graphDraw(); });
  if (t === 'auto') delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = t;
  const dark = t === 'dark' || (t === 'auto' && darkMQ.matches);
  $('#themeColorMeta').setAttribute('content', dark ? '#161618' : '#fcfcfb');
  if (window.MDAndroid) MDAndroid.setTheme(dark ? '#161618' : '#fcfcfb', dark);   // the Android app's system bars
  const btn = $('#themeBtn');
  btn.innerHTML = icon(t === 'auto' ? 'auto' : t === 'dark' ? 'moon' : 'sun');
  const label = `Theme: ${t === 'auto' ? 'System' : t === 'dark' ? 'Dark' : 'Light'}`;
  btn.title = label; btn.setAttribute('aria-label', label + ' (click to change)');
  applyImgBg();
}
function setTheme(t) { settings.theme = t; saveSettings(); applyTheme(); }
function cycleTheme() {
  setTheme({ auto: 'light', light: 'dark', dark: 'auto' }[settings.theme] || 'auto');
  toast(settings.theme === 'auto' ? 'Theme follows the system' : `${settings.theme[0].toUpperCase() + settings.theme.slice(1)} theme`);
}
function applySidebar() { app.classList.toggle('sb-collapsed', !settings.sidebar); }
function openDrawer() { app.classList.add('sb-open'); }
function closeDrawer() { app.classList.remove('sb-open'); }
function toggleSidebar() {
  if (narrowMQ.matches) { app.classList.toggle('sb-open'); return; }
  settings.sidebar = !settings.sidebar; saveSettings(); applySidebar();
}

/* =====================================================================
   Focus mode (session only): hides the chrome, dims all but the current
   paragraph (in the editor; the preview is not dimmed), and goes fullscreen
   where the browser allows it. Started from Preview it stays in Preview;
   Ctrl+Alt+P switches between the focused editor and preview.
   ===================================================================== */
function setFocus(on) {
  if (on === focusOn || (on && !active)) return;
  rememberView();
  if (on) { focusChanges = changesOn; focusComments = commentsOn; focusView = /^(?:preview|visual)$/.test(effView()) ? effView() : 'edit'; }
  focusOn = on;
  commentsOn = !on && focusComments && !narrowMQ.matches;
  changesOn = !on && focusChanges && !narrowMQ.matches;   // (there is only the text there; they come back after it)
  closeMenu(); closeDrawer();
  app.classList.toggle('focus', on);
  applyView();
  const fs = document.fullscreenElement;
  if (on && !fs && document.documentElement.requestFullscreen) document.documentElement.requestFullscreen().catch(() => {});
  if (!on && fs && document.exitFullscreen) document.exitFullscreen().catch(() => {});
  focusEnter();
}
// After entering focus mode or switching its view: focus the editor (caret in view) or the preview.
function focusEnter() {
  requestAnimationFrame(() => {
    hlGeometry(); updateCurLine();
    if (!focusOn) return;
    if (focusView === 'visual') vis.focus();
    else if (focusView === 'preview') { previewPane.tabIndex = -1; previewPane.focus({ preventScroll: true }); }
    else { editor.focus({ preventScroll: true }); revealCaret(); }
  });
}
// Toggle preview (Ctrl+Alt+P) inside focus mode switches between the focused editor and preview.
function focusToggleView() {
  rememberView();
  if (focusView === 'preview') focusView = focusFrom; else { focusFrom = focusView; focusView = 'preview'; }
  applyView(); mfUpdate();
  focusEnter();
}
function revealCaret() {
  const y = offsetY(editor.value, editor.selectionStart);
  if (y < edScroll.scrollTop || y > edScroll.scrollTop + edScroll.clientHeight - 60) edScroll.scrollTop = Math.max(0, y - edScroll.clientHeight / 3);
}
// Page Up / Down. The textarea never scrolls itself (the shared scroller does), so the
// browser would scroll the page but leave the caret behind: move both by a page here.
function pageMove(dir, extend) {
  const v = editor.value, back = editor.selectionDirection === 'backward';
  const focusPos = back ? editor.selectionStart : editor.selectionEnd, anchor = back ? editor.selectionEnd : editor.selectionStart;
  const lh = parseFloat(getComputedStyle(editor).lineHeight) || 25;
  const page = Math.max(lh, edScroll.clientHeight - 2 * lh);
  const fromY = offsetY(v, focusPos), target = fromY + dir * page;
  const starts = [0];
  for (let p = v.indexOf('\n'); p !== -1; p = v.indexOf('\n', p + 1)) starts.push(p + 1);
  const ys = measureLines(v, starts.map((_, i) => i));
  let ln = 0;                               // last source line starting at or above the target
  while (ln < ys.length - 1 && ys[ln + 1] <= target) ln++;
  const ls = starts[ln], le = ln < starts.length - 1 ? starts[ln + 1] - 1 : v.length;
  let pos;
  if (target < 0) pos = 0;
  else if (ln === ys.length - 1 && target >= offsetY(v, v.length)) pos = v.length;
  else if (ln < ys.length - 1 && ys[ln + 1] - ys[ln] > lh * 1.5) {
    // A soft-wrapped line: find the last position on it whose visual row is at or above the target.
    let a = ls, b = le;
    while (a < b) { const m = (a + b + 1) >> 1; if (offsetY(v, m) <= target) a = m; else b = m - 1; }
    pos = a;
  } else {
    pos = Math.min(le, ls + focusPos - (v.lastIndexOf('\n', focusPos - 1) + 1));   // keep the column
  }
  if (extend) editor.setSelectionRange(Math.min(anchor, pos), Math.max(anchor, pos), pos < anchor ? 'backward' : 'forward');
  else editor.setSelectionRange(pos, pos);
  edScroll.scrollTop += offsetY(v, pos) - fromY;     // the caret keeps its place on screen
  updateCurLine();
}
editor.addEventListener('keydown', e => {
  if ((e.key !== 'PageDown' && e.key !== 'PageUp') || e.metaKey || e.ctrlKey || e.altKey || e.isComposing) return;
  e.preventDefault();
  pageMove(e.key === 'PageDown' ? 1 : -1, e.shiftKey);
});
// Leaving fullscreen with the browser's own Esc also leaves focus mode.
document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement && focusOn) setFocus(false); });
$('#focusBtn').addEventListener('click', () => setFocus(true));
$('#focusPvBtn').addEventListener('click', () => setFocus(true));
$('#focusPvBtn').title = `Focus mode (${combo('mod', 'shift', 'F')})`;
$('#focusExit').addEventListener('click', () => setFocus(false));

/* =====================================================================
   The Visual view (visual.js): the rendered page, typed in.
   The textarea always holds the same text, so everything else works as in the other views. What was
   changed there becomes one step of the textarea's own undo when the Markdown is shown again.
   ===================================================================== */
const visualEl = $('#visual'), visualPane = $('#visualPane'), visualLink = $('#visualLink'), visualTable = $('#visualTable'), visualText = $('#visualText'), visualImage = $('#visualImage');
let visBase = null;          // the text from before the changes the textarea's undo doesn't know yet
let visReplay = false, visDoc = null;
let edOwn = null;            // the text, as long as only the person changed it since the Visual view was left
// While the page is typed in, its text is put into the textarea only now and then: on a long page that takes longer
// than all the rest of a key. Whoever asks the textarea gets the text as it is, and it is put in before a place in it is used.
let edNext = null, edNextAt = 0;
const edValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value');
Object.defineProperty(editor, 'value', { configurable: true, get: () => edNext ?? edValue.get.call(editor), set: v => { edNext = null; clearTimeout(edNextAt); edValue.set.call(editor, v); } });
const edPut = () => { if (edNext !== null) editor.value = edNext; };
for (const k of ['setSelectionRange', 'setRangeText', 'focus']) editor[k] = (...a) => { edPut(); return HTMLTextAreaElement.prototype[k].apply(editor, a); };
function edLater(v) { edNext = v; clearTimeout(edNextAt); edNextAt = setTimeout(edPut, 600); }
const VISUAL_CMDS = new Set(['heading', 'bold', 'italic', 'strike', 'quote', 'ul', 'ol', 'task', 'indent', 'outdent', 'code', 'codeblock', 'link', 'image', 'hr', 'table', 'diagram', 'callout']);
// The buttons that can do nothing where the caret is.
const VIS_IDLE = {
  table: ['heading', 'ul', 'ol', 'task', 'codeblock', 'table', 'diagram'],
  codeblock: ['heading', 'bold', 'italic', 'strike', 'code', 'link', 'ul', 'ol', 'task', 'image', 'diagram'],
  title: ['heading', 'ul', 'ol', 'task', 'indent', 'outdent', 'codeblock', 'image', 'diagram'],
  part: ['heading', 'bold', 'italic', 'strike', 'code', 'link', 'quote', 'callout', 'ul', 'ol', 'task', 'indent', 'outdent', 'codeblock'],
};
function copyCode(code, btn) {
  const done = () => { btn.textContent = 'Copied'; setTimeout(() => (btn.textContent = 'Copy'), 1400); };
  if (navigator.clipboard) navigator.clipboard.writeText(code).then(done, () => toast('Could not copy to the clipboard.'));
}
const vis = createVisual({
  root: visualEl, pane: visualPane, mac: isMac,
  opts: () => mdOpts(active),
  text: () => active.content,
  change(before, r, after) {
    // Changed elsewhere while this was typed (a word being composed, a box that waits): both are kept. Where both
    // changed the same lines, these here win, and the others are in Version history.
    if (active.content !== before) {
      const lines = s => s.match(/[^\n]*\n|[^\n]+$/g) || [], parts = diff3(lines(before), lines(after), lines(active.content));
      if (parts.some(p => p.conflict)) {
        snapshot(active.id, active.content, 'disk');
        toast('The same text was changed elsewhere. Yours is kept; the other is in Version history.');
      }
      after = parts.map(p => (p.ok || p.conflict.ours).join('')).join('');
      visBase = null; editor.value = after;
      onContentChanged(null);
      return;
    }
    visBase ??= before;
    edLater(after);
    onContentChanged(null);
  },
  decorate(el) {
    resolveImages(el);
    for (const x of [el, ...el.querySelectorAll('.mmd')]) if (x.dataset.ln && x.matches('.mmd')) x.dataset.ln = 0;       // (a mistake is in line n of the diagram)
    if (el.matches('.mmd[data-src]')) { const box = document.createElement('div'); el.replaceWith(box); box.append(el); renderDiagrams(box); box.replaceWith(el); }
    else renderDiagrams(el);
  },
  state: visState,
  follow: (a, bg) => {
    if (a.matches('a.wikilink')) followWiki(a.dataset.wl, a.dataset.wh, bg);
    else if (!followLink(a, bg)) window.open(a.href, '_blank', 'noopener,noreferrer');
  },
  calloutMenu: (at, type, set) => openMenu(at, calloutItems(type, set), () => vis.focus()),
  newDiagram: () => insertDiagram('flowchart'),
  openPart: el => { visPart.open(el); if (focusOn) vis.mark(true); },
  askLink: linkDialog,
  // (text copied from a Markdown file is pasted as what it means)
  pictures: pastedPictures,
  toMd: (html, plain) => (html && pastedMd(html, plain)) || (looksMd(plain) ? plain : null),
  copy: copyCode,
  bar: () => $('button', [visualText, visualImage, visualTable, visualLink].find(x => !x.hidden) || document.createElement('i')),
  refused: why => toast(why || 'Markdown can’t hold that change, so it was undone.'),
});
// The source of a diagram in its box: the suggestions and closing pairs of the Markdown editor.
const partField = { el: null, host: null, diagram: true, pairs: [], edit: (...a) => editIn(partField.el, ...a), on: () => visPart.isOpen(),
  enter() {                                      // (a new line begins like the one before)
    const { value: v, selectionStart: s, selectionEnd: e } = this.el, ind = /^[ \t]*/.exec(v.slice(v.lastIndexOf('\n', s - 1) + 1, s))[0];
    if (ind) this.edit(s, e, '\n' + ind);
    return !!ind;
  },
  // Under that character, or above it (and over the diagram) where there is hardly room, in the part of the page that is in sight.
  // moved: something moved since it was put there, so it goes along, or closes where its line is out of sight.
  place(start, moved) {
    const { el, host } = this, cs = getComputedStyle(el), lh = parseFloat(cs.lineHeight), v = el.value, ls = v.lastIndexOf('\n', start - 1) + 1;
    const ruler = document.createElement('span');
    ruler.style.cssText = 'position:absolute;visibility:hidden;white-space:pre';
    ruler.style.font = cs.font; ruler.style.tabSize = cs.tabSize;
    ruler.textContent = v.slice(ls, start);
    host.append(ruler);
    const left = el.offsetLeft + el.clientLeft, x = left + Math.max(0, Math.min(parseFloat(cs.paddingLeft) + ruler.getBoundingClientRect().width - el.scrollLeft, el.clientWidth));
    ruler.remove();
    let line = parseFloat(cs.paddingTop) + (v.slice(0, ls).split('\n').length - 1) * lh - el.scrollTop;
    const off = line < 0 ? line : Math.max(0, line + lh - el.clientHeight);
    if (Math.abs(off) > lh / 2) {
      if (moved) { mcClose(); return; }
      el.scrollTop += off; line -= off;         // (Safari scrolls to what is typed only after this)
    }
    const y = el.offsetTop + el.clientTop + line, b = host.getBoundingClientRect(), pane = visualPane.getBoundingClientRect(), vv = window.visualViewport;
    const above = b.top + y - Math.max(pane.top, vv ? vv.offsetTop : 0) - 12, below = Math.min(pane.bottom, vv ? vv.offsetTop + vv.height : pane.bottom) - b.top - y - lh - 12;
    if (moved && (above < -lh || below < -lh)) { mcClose(); return; }
    mcPop.style.maxHeight = '';
    let h = mcPop.offsetHeight;
    const up = h > below && below < 180 && above > below, room = Math.max(72, up ? above : below);
    if (h > room) { mcPop.style.maxHeight = room + 'px'; h = mcPop.offsetHeight; }
    mcPop.style.left = Math.max(pane.left - b.left + 8, Math.min(x, pane.left + visualPane.clientWidth - b.left - mcPop.offsetWidth - 8)) + 'px';
    mcPop.style.top = (up ? y - h - 4 : y + lh + 4) + 'px';
  } };
const partTyping = {
  start(area, box) {
    if (!partField.el) {
      partField.el = area; partField.host = box;
      area.addEventListener('blur', () => setTimeout(() => { if (mcF === partField && document.activeElement !== area) mcClose(); }, 0));
      area.addEventListener('pointerdown', () => { partField.pairs = []; if (mcF === partField) mcClose(); });
      for (const [on, what] of [[area, 'scroll'], [visualPane, 'scroll'], [window, 'resize'], [window.visualViewport, 'resize']]) on?.addEventListener(what, partTyping.moved, { passive: true });
    }
    partField.pairs = [];
    mcUse(partField); mcClose();
  },
  input(e) { mcUse(partField); mcOnInput(e); },
  // Whether the key is dealt with.
  key(e) {
    mcUse(partField);
    if (mcKey(e) || (e.altKey && e.key === 'Escape')) return true;      // (Alt+Esc asks for suggestions, also where there are none)
    if (/^(Enter|ArrowUp|ArrowDown|Home|End|PageUp|PageDown)$/.test(e.key)) partField.pairs = [];
    if (e.ctrlKey || e.metaKey || e.altKey) return false;
    return e.key === 'Backspace' ? !e.shiftKey && autoPairBackspace(partField) : e.key.length === 1 && handleWrapKey(e.key, partField);
  },
  // The box, its text or the window moved or got another size.
  moved() {
    if (!mc || mcF !== partField || partTyping.soon) return;
    partTyping.soon = requestAnimationFrame(() => { partTyping.soon = 0; if (mc && mcF === partField) partField.place(mc.start, true); });
  },
  stop() { if (mcF === partField) mcClose(); },
};
const visPart = createPart({
  typing: partTyping,
  root: visualEl, pane: visualPane, mac: isMac, vis: () => vis, toast, guide: showMermaidRef,
  drawDiagram(el, src, whole, first) { if (first) mmLast.delete('visual'); mmFill(el, src, whole ? null : 'visual', 0, whole); },
  pages: typed => { const f = wlFind(typed), hash = typed.includes('#') ? typed.slice(0, typed.indexOf('#') + 1) : ''; return f ? f.items.filter(x => !x.isNew).map(x => (x.head ? hash : '') + x.t) : []; },
  openPage: to => { const [, t, head] = /^([^#]*)#?(.*)$/.exec(to.trim()); followWiki(t.trim(), head.trim() || undefined); },
});
const visDetails = createDetails({ box: $('#visualDetails'), vis: () => vis, focus: () => vis.focus(), scroll: () => { visualPane.scrollTop = 0; } });
// The buttons above a diagram.
visualEl.addEventListener('click', e => {
  const b = e.target.closest('[data-mm]');
  if (b) mmAction(b.dataset.mm, b.closest('.mmd').querySelector('svg.mm-svg'), null);
});
// The same sections folded as in the view before, or when the document was last open.
function visFolds() {
  const lines = foldsOf(foldsDue) || edFoldLines();
  foldsDue = foldsElse = null;
  if (!active) return;
  vis.setFolds(lines);
  const own = new Set(vis.foldLines()), rest = lines.filter(L => !own.has(L));
  if (rest.length) foldsElse = { id: active.id, text: active.content, lines: rest };
}
function edFolds() {
  const lines = foldsOf(foldsDue), v = lines && edFolded(lines), focus = document.activeElement;
  foldsDue = null;
  if (v == null) return;
  visReplay = true;
  try { foldAllApply(v, editor.value); } finally { visReplay = false; }
  if (focus !== editor) editor.blur();
  renderEditorHL();
}
// Show the open document as it is now, if the view is on. Whether it was another one before.
function visFollow() {
  if (!active || effView() !== 'visual') return;
  const own = edOwn === active.content;
  edOwn = null;
  // (changed in another view: one step for Undo here)
  if (own && visDoc === active.id && vis.text() !== active.content) { vis.enter(); vis.update(active.content, true); visDetails.update(active.content, true); visState(); return; }
  if (visDoc !== active.id || (app.dataset.view !== 'visual' && vis.text() !== active.content)) { visPart.close(); visDoc = active.id; vis.open(active.content); visFolds(); visDetails.update(active.content, true); visState(); return true; }
  vis.enter();
  if (vis.text() !== active.content) {           // changed elsewhere: not for Undo here
    visPart.flush();
    if (visBase !== null) visBase = active.content;
    vis.update(active.content); visPart.again();
  }
  visDetails.update(vis.text());
}
// The Markdown is shown again: put what changed into the textarea's undo.
function visToEditor() {
  edPut();
  if (visBase === null) return;
  const now = editor.value, was = visBase, top = edScroll.scrollTop;
  visBase = null;
  hlGeometry(); renderEditorHL();
  if (now === was) return;
  let a = 0, z = 0;
  while (a < was.length && a < now.length && was[a] === now[a]) a++;
  while (z < was.length - a && z < now.length - a && was[was.length - 1 - z] === now[now.length - 1 - z]) z++;
  const put = now.slice(a, now.length - z);
  if ((put.match(/\n/g) || []).length * srcLines(was).length > EDIT_BUDGET) return;
  const focus = document.activeElement;
  visReplay = true;
  try { editor.value = was; edit(a, was.length - z, put); } finally { visReplay = false; }
  if (editor.value !== now) editor.value = now;
  if (focus !== editor) editor.blur();
  renderEditorHL(); edScroll.scrollTop = top;
}
// Where the reader or the caret is, to carry over to another view: a place in the text, and whether to put the caret there.
function viewPlace(view) {
  if (view === 'visual') { vis.flush(); return { pos: vis.sourcePos(), line: vis.lineAt(visualPane.getBoundingClientRect().top + 8), caret: vis.has(document.activeElement) }; }
  const pos = unfoldText(editor.value.slice(0, editor.selectionStart)).length;
  return { pos, line: view === 'preview' ? presentLine() : null, caret: document.activeElement === editor };
}
function goToPlace(at, view) {
  requestAnimationFrame(() => {
    if (view === 'visual') {
      if (at.line != null) visShowLine(at.line);
      if (at.caret || (at.line == null && !narrowMQ.matches)) { vis.focus(); vis.goTo(at.pos); vis.reveal(); }
      if (find.open) { find.pos = find.from = vis.caretRange(); visFind(true); }
      return;
    }
    if (view === 'preview') { const b = [...preview.children].filter(x => x.dataset.line !== undefined && +x.dataset.line <= at.line).pop(); if (b) previewPane.scrollTop += b.getBoundingClientRect().top - previewPane.getBoundingClientRect().top - 16; return; }
    const p = edPos(at.pos);
    editor.setSelectionRange(p, p);
    if (at.caret) editor.focus({ preventScroll: true });
    updateCurLine(); revealCaret();
  });
}
function visShowLine(line) {
  const el = vis.elementAt(line);
  visualPane.scrollTop = el && line ? visualPane.scrollTop + el.getBoundingClientRect().top - visualPane.getBoundingClientRect().top - 16 : 0;
}
// Give the document the keyboard, in whichever view it is written.
function focusDoc() {
  const v = app.dataset.view;
  if (v === 'visual') vis.focus(); else if (v !== 'preview') editor.focus({ preventScroll: true });
}
const hasDoc = el => el === editor || visualPane.contains(el);
function visToolbar() {
  const visual = effView() === 'visual';
  for (const b of $$('#toolbar [data-cmd]')) {
    const off = visual && !VISUAL_CMDS.has(b.dataset.cmd);
    b.disabled = off; b.title = (TB_TITLES[b.dataset.cmd] || '') + (off ? ' — not in the Visual view' : '');
    b.removeAttribute('aria-pressed');
  }
  if (visual) visState();
}
function visState() {
  if (effView() !== 'visual') return;
  visDetails.update(vis.text());
  if (focusOn) vis.mark(true);
  const s = vis.state();
  cmCaret();
  visSay(s.part);
  for (const k of ['bold', 'italic', 'strike', 'code', 'link']) $(`#toolbar [data-cmd="${k}"]`).setAttribute('aria-pressed', String(k === 'link' ? !!s.linked : s.marks.includes(k)));
  $('#toolbar [data-cmd="heading"]').setAttribute('aria-pressed', String(/^h/.test(s.block || '')));
  for (const k of ['ul', 'ol', 'task']) $(`#toolbar [data-cmd="${k}"]`).setAttribute('aria-pressed', String(s.list === k));
  $('#toolbar [data-cmd="quote"]').setAttribute('aria-pressed', String(s.quote));
  $('#toolbar [data-cmd="callout"]').setAttribute('aria-pressed', String(!!s.callout));
  $('#toolbar [data-cmd="codeblock"]').setAttribute('aria-pressed', String(s.block === 'codeblock'));
  const idle = s.part ? VIS_IDLE.part : s.wide && !s.table ? [] : [...(VIS_IDLE[s.block] || []), ...(s.block && !s.list && s.block !== 'codeblock' ? ['indent', 'outdent'] : [])];
  for (const k of VISUAL_CMDS) $(`#toolbar [data-cmd="${k}"]`).disabled = idle.includes(k);
  visTableFor(s.table);
  visAskFor(s.ask);
  visTools.update(s);
  const a = s.link;
  visualLink.hidden = !a;
  if (!a) return;
  const open = $('[data-link="open"]', visualLink), to = a.dataset.wl != null ? wikiName(a) : a.dataset.dropped || a.getAttribute('href') || '';
  open.textContent = to; open.title = `Open ${to} (${combo('mod')}-click)`;
  const b = a.getClientRects()[0] || a.getBoundingClientRect(), p = visualPane.getBoundingClientRect(), w = visualLink.offsetWidth;
  visualLink.style.left = Math.max(8, Math.min(b.left - p.left, p.width - w - 8)) + 'px';
  visualLink.style.top = b.bottom - p.top + visualPane.scrollTop + 6 + 'px';
}
// Said by a screen reader when a part that isn't typed in is selected.
const visSaid = $('#visualSaid');
let visSays = null;
function visTell(s) { visSays = null; visSaid.textContent = s; }
function visSay(el) {
  if (el === visSays) return;
  visSays = el;
  const [what, opens] = !el ? [] : el.matches('hr') ? ['Divider'] : el.matches('.mmd') ? ['Diagram', 1] : el.matches('.embed') ? ['Embedded page', 1] : el.matches('dl') ? ['Definition list', 1] : el.matches('.table-wrap') ? ['Table'] : el.matches('.toc') ? ['Table of contents'] : ['Part of the page', 1];
  visSaid.textContent = what ? `${what} selected.${opens ? ` ${combo('mod', 'Enter')} opens its source.` : ''} Delete removes it.` : '';
}
// Its bars, from the keyboard: Esc, then Tab goes to the one that is shown; Esc goes back to the text.
for (const x of [visualTable, visualLink]) x.addEventListener('keydown', e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); vis.focus(); } });
/* ---------- The bar above the table the caret is in ---------- */
let visTable = null;                             // vis.state().table: {el, r, R, c, C, rows, cols, align}
function visTableFor(t) {
  visTable = t;
  visualTable.hidden = !t;
  if (!t) return;
  // Beside its first row if there is room, else above its right end; at the top of what is shown while that is further up.
  const b = t.el.getBoundingClientRect(), p = visualPane.getBoundingClientRect(), h = visualTable.offsetHeight, w = visualTable.offsetWidth;
  const right = Math.min(b.right, ($('table', t.el) || t.el).getBoundingClientRect().right), beside = right + 24 + w <= p.left + visualPane.clientWidth - 8;
  visualTable.style.left = (beside ? right - p.left + 24 : Math.max(8, right - p.left - w)) + 'px';
  visualTable.style.top = Math.max(8, Math.min(beside ? b.top - p.top + 2 : b.top - p.top - h - 17, b.bottom - p.top)) + visualPane.scrollTop + 'px';
}
visualPane.addEventListener('scroll', () => { if (visTable) { if (visTable.el.isConnected) visTableFor(visTable); else visState(); } }, { passive: true });
visualTable.addEventListener('mousedown', e => e.preventDefault());       // the caret stays in the table
const visTableCmds = t => {
  const n = t.R > t.r ? `${t.R - t.r + 1} rows` : 'row', m = t.C > t.c ? `${t.C - t.c + 1} columns` : 'column', al = x => (t.align === x ? 'check' : 'none');
  return {
    row: [['rowAbove', 'Insert row above', 'up'], ['rowBelow', 'Insert row below', 'down'], null, t.r > 0 && ['rowUp', `Move ${n} up`, 'up'], t.R < t.rows - 1 && ['rowDown', `Move ${n} down`, 'down'], null, ['rowDelete', `Delete ${n}`, 'trash']],
    col: [['colBefore', 'Insert column left', 'plus'], ['colAfter', 'Insert column right', 'plus'], null, t.c > 0 && ['colLeft', `Move ${m} left`, 'outdent'], t.C < t.cols - 1 && ['colRight', `Move ${m} right`, 'indent'], null,
      ['alignLeft', 'Align left', al('left')], ['alignCenter', 'Align center', al('center')], ['alignRight', 'Align right', al('right')], null, t.rows > 2 && ['sortUp', 'Sort A to Z', 'down'], t.rows > 2 && ['sortDown', 'Sort Z to A', 'up'], null, ['colDelete', `Delete ${m}`, 'trash']],
    table: [['tableDelete', 'Delete table', 'trash']],
  };
};
visualTable.addEventListener('click', e => {
  const b = e.target.closest('[data-table]');
  if (!b || !visTable) return;
  if (b.dataset.table === 'delete') { vis.focus(); vis.cmd('tableDelete'); return; }
  openMenu(b, visTableItems(visTable)[b.dataset.table]);
});
const visTableItems = t => Object.fromEntries(Object.entries(visTableCmds(t)).map(([k, list]) => [k, list.filter(x => x !== false && x !== undefined)
  .filter((x, i, a) => x || a[i - 1])               // (one line between groups, however many are left out)
  .map(x => (x ? { name: x[0], label: x[1], icon: x[2], danger: x[2] === 'trash', action: () => { vis.focus(); vis.cmd(x[0]); } } : '-'))]));
/* ---------- The tools beside the page (vtools.js) ---------- */
// What the lines of the selection can be.
function visBlockItems() {
  const s = vis.state(), go = name => () => { vis.focus(); vis.cmd('turn', name); };
  const is = s.list || (s.quote && s.block === 'p' ? 'quote' : s.block);
  return [
    ...[0, 1, 2, 3, 4, 5, 6].map(n => ({ name: n ? 'h' + n : 'p', label: n ? `Heading ${n}` : 'Text', checked: is === (n ? 'h' + n : 'p'), action: go(n ? 'h' + n : 'p') })), '-',
    ...[['ul', 'Bulleted list'], ['ol', 'Numbered list'], ['task', 'Task list']].map(([k, label]) => ({ name: k, label, icon: k, checked: is === k, action: go(k) })), '-',
    { name: 'quote', label: 'Quote', icon: 'quote', checked: is === 'quote', action: go('quote') },
  ];
}
let visSwap = null;                              // the picture that the next one chosen takes the place of
const visTools = createTools({
  root: visualEl, pane: visualPane, vis: () => vis, text: visualText, picture: visualImage, menu: openMenu, icon, combo, mac: isMac, toast, foldKeys: FOLD_KEYS,
  comment: commentHere,
  follow: a => { if (a.matches('a.wikilink')) followWiki(a.dataset.wl, a.dataset.wh); else if (!followLink(a, false)) window.open(a.href, '_blank', 'noopener,noreferrer'); },
  tableCmds: visTableItems, blockItems: visBlockItems, calloutItems,
  openPart: el => { visPart.open(el); if (focusOn) vis.mark(true); },
  copyCode: box => copyCode(box.querySelector('code').textContent, box.querySelector('[data-copy]')),
  images: files => insertImages(files), busy: () => !!visAsking || !vis.has(getSelection()?.anchorNode),
  say: visTell,
  async describe(im) {
    const v = await promptDialog('What the picture shows. It is read to people who can’t see it, and shown when it can’t be loaded.', 'Description', 'Save', [], vis.altOf(im));
    vis.focus();
    if (v != null) vis.setPicture(im, { alt: v });
  },
  replace(im, at) {
    openMenu(at, [
      { name: 'upload', label: 'Upload picture…', icon: 'upload', action: () => askPictures(im) },
      { name: 'url', label: 'Picture at an address…', icon: 'link', action: async () => { const v = await promptDialog('Address of the picture', 'https://… or assets/picture.png', 'Replace', [], vis.srcOf(im)); vis.focus(); if (v) vis.setPicture(im, { src: v }); } },
    ], () => vis.focus());
  },
});
/* ---------- Choosing while typing in the Visual view: `/` commands, [[ links ---------- */
const visAsk = $('#visualAsk');
let visAsking = null, visAskNo = null;          // {items, sel, key}; what was closed with Esc, until something else is asked
const VIS_RUN = {
  'Bullet list': ['ul'], 'Numbered list': ['ol'], 'Task list': ['task'], Quote: ['quote'], 'Horizontal rule': ['hr'], 'Code block': ['codeblock'], Table: ['table'],
  Bold: ['bold'], Italic: ['italic'], Strikethrough: ['strike'], 'Inline code': ['code'], Highlight: ['highlight'],
};
// What a command of the Markdown view's list does here; null: not in this view (yet).
function visRun(c) {
  const n = /^Heading (\d)$/.exec(c.name), co = /^Callout: (\w+)$/.exec(c.name);
  if (n) return { name: 'h' + n[1] };
  if (co) return { name: 'callout', arg: co[1].toLowerCase() };
  if (VIS_RUN[c.name]) return { name: VIS_RUN[c.name][0] };
  if (c.name === 'Link') return { then: () => vis.cmd('link') };
  if (c.name === 'Image') return { then: () => askPictures() };
  if (c.name === 'Table of contents' || c.name === 'Foldable callout') return { md: c.ins };
  if (c.name.startsWith('Diagram: ') || c.name === 'Definition list') return { then: () => vis.insertPart(c.ins) };
  if (c.name === 'Footnote') return { then: () => vis.cmd('footnote') };
  if (c.name === 'Page details') return { then: () => visDetails.show() };
  if (c.name === 'Embed document') return { put: '![[' };
  if (c.name === 'Today' || c.name === 'Now') return { put: c.ins() };
  if (c.name === 'Link to document') return { put: '[[' };
  return null;
}
function visAskItems(a) {
  if (a.kind === 'diagram') return { html: sel => MD_MERMAID.map(([, n], i) => `<button type="button" class="wl-item mc-item" role="option" data-i="${i}" aria-selected="${i === sel}" tabindex="-1"><span>${esc(n)}</span></button>`).join(''), n: MD_MERMAID.length, take: i => { vis.answer({}); insertDiagram(MD_MERMAID[i][0]); } };
  if (a.kind === 'wiki') { const f = wlFind(a.q); return f && { html: sel => wlHtml(f.items, sel, f.hl), n: f.items.length, take: i => { const it = f.items[i], hash = it.head ? a.q.slice(0, a.q.indexOf('#') + 1) : ''; vis.answer({ md: a.embed ? `![[${hash}${it.t}]]` : wlLink(it) || `[[${hash}${it.t}]]` }); } }; }
  const more = VIS_MORE.filter(x => x[2] === 'any' || a.start).map(([t, keys]) => ({ t, ...cmdMatch(t, keys, a.q) })).filter(x => 'rank' in x);
  const items = [...mdCommands(a.start ? '' : 'x ', 1, [''], a.q), ...more].sort((x, y) => x.rank - y.rank).map(x => ({ ...x, run: visRun({ name: x.t, ins: x.ins }) })).filter(x => x.run);
  if (a.cell && visTable) items.unshift(...Object.values(visTableCmds(visTable)).flat().filter(Boolean).map(([name, t]) => ({ t, run: { name }, ...cmdMatch(t, 'table', a.q) })).filter(x => 'rank' in x).sort((x, y) => x.rank - y.rank));
  const mark = x => (x.m ? esc(x.t.slice(0, x.m[0])) + `<mark>${esc(x.t.slice(...x.m))}</mark>` + esc(x.t.slice(x.m[1])) : esc(x.t));
  return items.length ? { html: sel => items.map((x, i) => `<button type="button" class="wl-item mc-item" role="option" data-i="${i}" aria-selected="${i === sel}" tabindex="-1"><span>${mark(x)}</span></button>`).join(''), n: items.length, take: i => { const w = items[i].run; vis.answer(w); if (w.then) w.then(); } } : null;
}
function visAskClose() { visAsking = null; visAsk.hidden = true; listGone(visualEl, visAsk); }
function visAskFor(a) {
  const key = a && a.kind + ':' + a.q;
  if (!a || !vis.has(document.activeElement)) { visAskNo = null; visAskClose(); return; }
  if (visAskNo && a.kind === visAskNo) { visAskClose(); return; }
  if (visAsking && visAsking.key === key) return;
  const list = visAskItems(a);
  if (!list) { visAskClose(); return; }
  visAsking = { ...list, sel: 0, key, kind: a.kind };
  visAsk.className = 'v-ask' + (a.kind === 'wiki' ? '' : ' v-cmds');
  visAskDraw();
  visAsk.hidden = false; visAsk.scrollTop = 0;
  const r = getSelection().getRangeAt(0), b = r.getClientRects()[0] || r.startContainer.parentElement.getBoundingClientRect(), p = visualPane.getBoundingClientRect(), v = window.visualViewport;
  const floor = Math.min(p.bottom, v ? v.offsetTop + v.height : p.bottom), up = b.bottom + 6 + visAsk.offsetHeight > floor - 8 && b.top - p.top > floor - b.bottom;
  visAsk.style.left = Math.max(8, Math.min(b.left - p.left, p.width - visAsk.offsetWidth - 8)) + 'px';
  visAsk.style.top = (up ? Math.max(p.top + 8, b.top - 6 - visAsk.offsetHeight) : b.bottom + 6) - p.top + visualPane.scrollTop + 'px';
}
function visAskDraw() {
  visAsk.innerHTML = visAsking.html(visAsking.sel);
  listShown(visualEl, visAsk);
  const b = $('[aria-selected="true"]', visAsk); if (b) b.scrollIntoView({ block: 'nearest' });
}
function visAskTake(i) { const a = visAsking; visAskClose(); a.take(i); }
visualPane.addEventListener('keydown', e => {    // before the view itself sees the key
  if (!visAsking || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
  const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (step) { visAsking.sel = (visAsking.sel + step + visAsking.n) % visAsking.n; visAskDraw(); }
  else if ((e.key === 'Enter' || e.key === 'Tab') && !e.shiftKey) visAskTake(visAsking.sel);
  else if (e.key === 'Escape') { visAskNo = visAsking.kind; visAskClose(); }
  else return;
  e.preventDefault(); e.stopPropagation();
}, true);
// (a phone's keyboard may send no key, only the new line)
visualPane.addEventListener('beforeinput', e => {
  if (!visAsking || e.inputType !== 'insertParagraph') return;
  e.preventDefault(); e.stopPropagation(); visAskTake(visAsking.sel);
}, true);
visAsk.addEventListener('mousedown', e => e.preventDefault());
visAsk.addEventListener('click', e => { const b = e.target.closest('[data-i]'); if (b && visAsking) visAskTake(+b.dataset.i); });
visualEl.addEventListener('blur', () => { visAskNo = null; visAskClose(); });
$('#visualLangs').innerHTML = MD_LANGS.map(([l, n]) => `<option value="${esc(l)}">${esc(n)}</option>`).join('');
// What only this view's list has: [name, words that find it, where it fits (as in MD_CMDS)].
const VIS_MORE = [['Embed document', 'transclude include page', 'line'], ['Footnote', 'note reference citation', 'any'], ['Page details', 'front matter properties metadata title tags owner description review order', 'any']];
const wikiName = a => a.dataset.wl + (a.dataset.wh ? (a.dataset.wl ? ' › ' : '') + a.dataset.wh : '');
visualLink.addEventListener('mousedown', e => e.preventDefault());        // the caret stays in the link
visualLink.addEventListener('click', e => {
  const what = e.target.closest('[data-link]')?.dataset.link, a = vis.state().link;
  if (what === 'open' && a) { if (a.matches('a.wikilink')) followWiki(a.dataset.wl, a.dataset.wh); else if (!followLink(a, false)) window.open(a.href, '_blank', 'noopener,noreferrer'); }
  else if (what === 'edit') vis.cmd('link');
  else if (what === 'remove') vis.cmd('unlink');
});
// Pages, and headings of this one, that what is typed as an address may mean. (`Page#` lists that page's headings.)
let linkList = null;                             // {items, sel}
function linkFind(typed) {
  const s = typed.trim();
  if (/^(?:[a-z][\w+.-]*:|\/\/|[./\[]|www\.)/i.test(s) || /@/.test(s)) return null;
  const site = /^[^\s#]+\.[a-z]{2,}(?:[/?#:]|$)/i.test(s);          // example.com, or a page called Node.js: nothing is chosen yet
  const f = wlFind(typed), items = f ? f.items.filter(x => !x.isNew) : [], hq = s.toLowerCase();
  if (hq && !s.includes('#')) items.push(...headsOf(active).filter(x => x.text.toLowerCase().includes(hq)).slice(0, 5).map(x => ({ t: x.text, head: true, level: x.level, id: x.id, d: active })));
  return items.length ? { items, hl: f ? f.hl : hq, sel: hq && !site ? 0 : -1 } : null;
}
// Where it leads, as it is written: the file, seen from this page; without a folder, [[Page#Heading]].
const linkTo = it => (it.d === active ? '#' + it.id : FS && it.d._path ? relLink(docDir(active), it.d._path) + (it.head ? '#' + it.id : '') : `[[${titleFull(it.d)}${it.head ? '#' + it.t : ''}]]`);
function linkShow(list = linkFind($('#linkHref').value)) {
  const box = $('#linkFind'), u = $('#linkHref');
  linkList = list; box.hidden = !list; u.setAttribute('aria-expanded', String(!!list));
  box.innerHTML = list ? wlHtml(list.items, list.sel, list.hl) : '';
  $$('[role=option]', box).forEach((b, i) => { b.id = 'linkFind' + i; });
  if (list && list.sel >= 0) { u.setAttribute('aria-activedescendant', 'linkFind' + list.sel); $('#linkFind' + list.sel).scrollIntoView({ block: 'nearest' }); } else u.removeAttribute('aria-activedescendant');
}
function linkTake(i) {
  const it = linkList && linkList.items[i], t = $('#linkText'), u = $('#linkHref');
  if (!it) return;
  u.value = linkTo(it);
  if (!t.value.trim() && !$('#linkTextField').hidden) t.value = it.head ? it.t : titleFull(it.d);
  linkShow(null); u.focus();
}
$('#linkHref').addEventListener('input', () => linkShow());
$('#linkFind').addEventListener('mousedown', e => e.preventDefault());
$('#linkFind').addEventListener('click', e => { const b = e.target.closest('[data-i]'); if (b) linkTake(+b.dataset.i); });
$('#linkHref').addEventListener('keydown', e => {
  if (!linkList || e.isComposing) return;
  const step = { ArrowDown: 1, ArrowUp: -1 }[e.key], n = linkList.items.length;
  if (step) { linkList.sel = linkList.sel < 0 ? (step > 0 ? 0 : n - 1) : (linkList.sel + step + n) % n; linkShow(linkList); }
  else if (e.key === 'Enter' && linkList.sel >= 0) linkTake(linkList.sel);
  else if (e.key === 'Escape') linkShow(null);
  else return;
  e.preventDefault(); e.stopPropagation();
});
function linkDialog({ text, href, has, image }) {
  const dlg = $('#linkDialog'), t = $('#linkText'), u = $('#linkHref');
  $('#linkTextField').hidden = !!image;                 // (a picture keeps its place)
  $('#linkTitle').textContent = has ? 'Edit link' : 'Link';
  t.value = text; u.value = href;
  dlg.returnValue = '';
  dlg.showModal();
  (text || image ? u : t).focus(); if (href) u.select();
  linkShow(href ? null : undefined);
  return new Promise(res => dlg.addEventListener('close', () => res(dlg.returnValue === 'ok' && u.value.trim() ? { text: image ? text : t.value, href: u.value } : null), { once: true }));
}
$('#linkDialog').addEventListener('click', e => { if (e.target === e.currentTarget) e.currentTarget.close('cancel'); });
$('#linkDialog').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.isComposing && e.target.tagName === 'INPUT') { e.preventDefault(); $('#linkDialog').close('ok'); } });

/* =====================================================================
   Resizable split (fraction of the panes' width given to the editor)
   ===================================================================== */
const splitter = $('#splitter'), panesEl = $('#panes');
const clampSplit = f => Math.min(0.8, Math.max(0.2, Number.isFinite(f) ? f : 0.5));
function applySplit() {
  const f = clampSplit(settings.split);
  panesEl.style.setProperty('--split', (f * 100).toFixed(2) + '%');
  splitter.setAttribute('aria-valuenow', String(Math.round(f * 100)));
}
function setSplit(f, save) { settings.split = clampSplit(f); applySplit(); if (save) saveSettings(); }
splitter.addEventListener('pointerdown', e => {
  if (e.button !== 0) return;
  e.preventDefault();
  splitter.setPointerCapture(e.pointerId);
  app.classList.add('resizing');
  const r = panesEl.getBoundingClientRect();
  let raf = 0, x = e.clientX;
  const move = ev => { x = ev.clientX; if (!raf) raf = requestAnimationFrame(() => { raf = 0; setSplit((x - r.left) / r.width); }); };
  const up = () => {
    cancelAnimationFrame(raf); raf = 0;
    splitter.removeEventListener('pointermove', move);
    splitter.removeEventListener('pointerup', up);
    splitter.removeEventListener('pointercancel', up);
    app.classList.remove('resizing');
    saveSettings();
  };
  splitter.addEventListener('pointermove', move);
  splitter.addEventListener('pointerup', up);
  splitter.addEventListener('pointercancel', up);
});
splitter.addEventListener('dblclick', () => setSplit(0.5, true));
splitter.addEventListener('keydown', e => {
  const step = e.shiftKey ? 0.1 : 0.02, f = clampSplit(settings.split);
  const next = { ArrowLeft: f - step, ArrowRight: f + step, Home: 0.2, End: 0.8, Enter: 0.5 }[e.key];
  if (next === undefined) return;
  e.preventDefault(); setSplit(next, true);
});

/* Sidebar width in px (settings.sbWidth, null = the default --sbw). Capped at half the window, so the
   panes keep room; a narrow window that cannot fit it gets the drawer layout anyway. */
const sbResizer = $('#sbResizer'), SB_DEFAULT = 272;
const clampSb = w => Math.round(Math.min(560, window.innerWidth * 0.5, Math.max(200, Number.isFinite(w) ? w : SB_DEFAULT)));
function applySbWidth() {
  const w = settings.sbWidth == null ? SB_DEFAULT : clampSb(settings.sbWidth);
  if (settings.sbWidth == null) app.style.removeProperty('--sbw'); else app.style.setProperty('--sbw', w + 'px');
  sbResizer.setAttribute('aria-valuenow', String(w));
}
function setSbWidth(w, save) { settings.sbWidth = w == null ? null : clampSb(w); applySbWidth(); if (save) saveSettings(); }
sbResizer.addEventListener('pointerdown', e => {
  if (e.button !== 0) return;
  e.preventDefault();
  sbResizer.setPointerCapture(e.pointerId);
  app.classList.add('sb-resizing');
  const left = $('#sidebar').getBoundingClientRect().left;
  let raf = 0, x = e.clientX;
  const move = ev => { x = ev.clientX; if (!raf) raf = requestAnimationFrame(() => { raf = 0; setSbWidth(x - left); }); };
  const up = () => {
    cancelAnimationFrame(raf); raf = 0;
    sbResizer.removeEventListener('pointermove', move);
    sbResizer.removeEventListener('pointerup', up);
    sbResizer.removeEventListener('pointercancel', up);
    app.classList.remove('sb-resizing');
    saveSettings();
  };
  sbResizer.addEventListener('pointermove', move);
  sbResizer.addEventListener('pointerup', up);
  sbResizer.addEventListener('pointercancel', up);
});
sbResizer.addEventListener('dblclick', () => setSbWidth(null, true));
sbResizer.addEventListener('keydown', e => {
  const w = settings.sbWidth == null ? SB_DEFAULT : clampSb(settings.sbWidth), step = e.shiftKey ? 48 : 12;
  if (e.key === 'Enter') { e.preventDefault(); setSbWidth(null, true); return; }
  const next = { ArrowLeft: w - step, ArrowRight: w + step, Home: 200, End: 560 }[e.key];
  if (next === undefined) return;
  e.preventDefault(); setSbWidth(next, true);
});
window.addEventListener('resize', () => { if (settings.sbWidth != null) applySbWidth(); });

/* =====================================================================
   Menus, toast, dialog
   ===================================================================== */
let menuEl = null;
function closeMenu() {
  if (!menuEl) return;
  menuEl._anchor.setAttribute('aria-expanded', 'false');
  menuEl.remove(); menuEl = null;
  document.removeEventListener('pointerdown', onOutside, true);
}
function onOutside(e) { if (menuEl && !menuEl.contains(e.target) && !menuEl._anchor.contains(e.target)) closeMenu(); }
// `back`: where Escape goes, instead of to the button.
function openMenu(anchor, items, back) {
  if (menuEl && menuEl._anchor === anchor) { closeMenu(); return; }
  closeMenu();
  const m = document.createElement('div');
  m.className = 'menu'; m.setAttribute('role', 'menu');
  for (const it of items.filter(Boolean)) {
    if (it.note) { const s = document.createElement('div'); s.className = 'menu-note'; s.textContent = it.note; m.append(s); continue; }
    if (it === '-') { const s = document.createElement('div'); s.className = 'menu-sep'; m.append(s); continue; }
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'menu-item' + (it.danger ? ' danger' : ''); b.setAttribute('role', it.checked === undefined ? 'menuitem' : 'menuitemradio');
    if (it.checked !== undefined) b.setAttribute('aria-checked', String(it.checked));
    b.innerHTML = `${it.svg || icon(it.icon || (it.checked ? 'check' : 'none'))}<span>${esc(it.label)}</span>${it.checked && (it.svg || it.icon) ? icon('check') : ''}${it.hint ? `<kbd>${esc(it.hint)}</kbd>` : ''}`;
    if (it.name) b.dataset.name = it.name;
    b.addEventListener('click', () => { closeMenu(); it.action(); });
    m.append(b);
  }
  (anchor.closest('dialog[open]') || document.body).append(m);    // a modal dialog is above everything else in the page
  const r = anchor.getBoundingClientRect(), mw = m.offsetWidth, mh = m.offsetHeight;
  let left = r.right - mw;
  if (left < 8 || anchor.closest('#toolbar,.callout,.v-at')) left = Math.min(r.left, innerWidth - mw - 8);
  let top = r.bottom + 6;
  if (top + mh > innerHeight - 8) top = Math.max(8, r.top - mh - 6);
  m.style.left = left + 'px'; m.style.top = top + 'px';
  m._anchor = anchor; menuEl = m;
  anchor.setAttribute('aria-expanded', 'true');
  setTimeout(() => document.addEventListener('pointerdown', onOutside, true));
  m.addEventListener('keydown', e => {
    const its = $$('.menu-item', m), i = its.indexOf(document.activeElement);
    if (e.key === 'ArrowDown') { e.preventDefault(); its[(i + 1) % its.length].focus(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); its[(i - 1 + its.length) % its.length].focus(); }
    else if (e.key === 'Escape') { e.preventDefault(); closeMenu(); if (back) back(); else anchor.focus(); }
    else if (e.key === 'Tab') closeMenu();
  });
  m.querySelector('.menu-item').focus({ preventScroll: true });
}
window.addEventListener('resize', closeMenu);
window.addEventListener('blur', closeMenu);
$('#sbBody').addEventListener('scroll', closeMenu, { passive: true });

let toastTimer = 0;
const toastEl = $('#toast');
function hideToast() { toastEl.classList.remove('show'); }
function toast(msg, action) {
  toastEl.innerHTML = `<span>${esc(msg)}</span>` + (action ? `<button type="button">${esc(action.label)}</button>` : '');
  if (action) toastEl.querySelector('button').onclick = () => { hideToast(); action.fn(); };
  toastEl.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(hideToast, Math.max(action ? 6500 : 2800, String(msg).length * 60));   // (time to read it)
}

const SHORTCUTS = [
  ['Bold', combo('mod', 'B')], ['Italic', combo('mod', 'I')], ['Strikethrough', combo('mod', 'shift', 'X')], ['Highlight', combo('mod', 'shift', 'H')],
  ['Inline code', combo('mod', 'E')], ['Link', combo('mod', 'K')], ['Heading 1 / 2 / 3', combo('mod', 'alt', '1') + ' – 3'],
  ['Numbered list', combo('mod', 'shift', '7')], ['Bulleted list', combo('mod', 'shift', '8')], ['Task list', combo('mod', 'shift', '9')],
  ['Quote', combo('mod', 'shift', '.')], ['Code block', combo('mod', 'alt', 'C')],
  ['Comment on what is selected, or on the line at the cursor', combo('mod', 'alt', 'M')],
  ['Indent / outdent lines (a list item by one level)', combo('mod', ']') + ' / ' + combo('mod', '[')], ['Indent / outdent (list items, selections)', 'Tab / ' + combo('shift', 'Tab')],
  ['Next / previous table cell', 'Tab / ' + combo('shift', 'Tab')], ['Format table', combo('mod', 'alt', 'T')], ['Format document', combo('shift', 'alt', 'F')],
  ['Present from the slide at the cursor', combo('shift', 'F5')], ['Fold / unfold the section at the cursor', FOLD_KEYS[0] + ' / ' + FOLD_KEYS[1]], ['Paste without formatting', isMac ? combo('mod', 'alt', 'shift', 'V') : combo('mod', 'shift', 'V')],
  ['Toggle task done', combo('mod', 'Enter')], ['Move line up / down', combo('alt', '↑') + ' / ' + combo('alt', '↓')],
  ['Duplicate line', combo('shift', 'alt', '↓')], ['Wrap a selection in * _ ` ~ = " [ ( {', 'type the character'],
  ['Copy as rich text (the selection, else the document)', combo('mod', 'shift', 'C')],
  ['Leave the editor with Tab', 'Esc, then Tab'],
  ['Visual view: open the source of the selected diagram or embedded page, or of the footnote at the cursor', combo('mod', 'Enter')],
  ['Visual view: go on below a table or code block', combo('mod', 'Enter')],
  ['Visual view: to the buttons of the selected text, or of the table, link or picture at the cursor', 'Esc, then Tab'],
  ['Visual view: to the buttons of the picture beside the cursor', combo('mod', 'Enter')], ['Visual view: menu for this spot', combo('shift', 'F10')],
  ['Image viewer (click an image in the preview): zoom, fit, previous / next', '+ / − / 0, ← / →'],
  ['Find', combo('mod', 'F')], ['Replace', isMac ? combo('mod', 'alt', 'F') : combo('mod', 'H')], ['Next / previous match', 'Enter / ' + combo('shift', 'Enter')],
  ['Replace all (in replace field)', combo('mod', 'alt', 'Enter')],
  ['Link to a document (then type a title)', '[['],
  ['Insert commands (at a line start or after a space)', '/'],
  ['Suggestions (Markdown, or in a mermaid block)', (isMac ? combo('alt', 'Space') + ' / ' + combo('ctrl', 'Space') : combo('ctrl', 'Space')) + ' / ' + combo('alt', 'Esc')], ['Accept a suggestion', 'Tab / Enter (' + combo('shift', 'Enter') + ': new line)'],
  ['Focus mode (Esc to leave)', combo('mod', 'shift', 'F')], ['Link graph', combo('mod', 'alt', 'G')],
  ['Select documents (in the sidebar)', combo('mod') + '-click / ' + combo('shift') + '-click'],
  ['Go to a document or folder', combo('mod', 'P')], ['Commands', combo('mod', 'shift', 'P')],
  ['Close tab', isMac ? combo('ctrl', 'W') : combo('alt', 'W')], ['Reopen closed tab', isMac ? combo('ctrl', 'shift', 'T') : combo('alt', 'shift', 'T')],
  ['Next / previous tab', combo('ctrl', 'alt', '→') + ' / ' + combo('ctrl', 'alt', '←')],
  ['Open a link or document in a background tab', combo('mod') + '-click (links) / middle click'],
  ['Rename document (or the folder selected in the sidebar)', 'F2'],
  ['New document', combo('mod', 'alt', 'N')], ["Today's note", combo('mod', 'alt', 'D')], ['Toggle preview', combo('mod', 'alt', 'P')], ['Search documents', '/'], ['Save now', combo('mod', 'S')],
];
function showShortcuts() {
  const keys = b => (b === 'type the character' ? esc(b) : b.split(/( \/ | – | then |, )/).map(p => /^( \/ | – | then |, )$/.test(p) ? esc(p) : `<kbd>${esc(p)}</kbd>`).join(''));
  $('#keysTable').innerHTML = SHORTCUTS.map(([a, b]) => `<tr><td>${esc(a)}</td><td>${keys(b)}</td></tr>`).join('');
  $('#keysDialog').showModal();
}
$('#keysClose').addEventListener('click', () => $('#keysDialog').close());
$('#keysDialog').addEventListener('click', e => { if (e.target === e.currentTarget) e.currentTarget.close(); });

/* =====================================================================
   Wiring
   ===================================================================== */
const TB_TITLES = {
  heading: 'Heading', bold: `Bold (${combo('mod', 'B')})`, italic: `Italic (${combo('mod', 'I')})`,
  strike: `Strikethrough (${combo('mod', 'shift', 'X')})`, quote: `Quote (${combo('mod', 'shift', '.')})`,
  callout: 'Note (a tip, a warning …)', ul: `Bulleted list (${combo('mod', 'shift', '8')})`, ol: `Numbered list (${combo('mod', 'shift', '7')})`,
  task: `Task list (${combo('mod', 'shift', '9')})`, indent: `Indent (${combo('mod', ']')})`, outdent: `Outdent (${combo('mod', '[')})`, code: `Inline code (${combo('mod', 'E')})`,
  codeblock: `Code block (${combo('mod', 'alt', 'C')})`, link: `Link (${combo('mod', 'K')})`, comment: `Comment (${combo('mod', 'alt', 'M')})`, image: 'Image (upload, paste or drop one too)', table: 'Table', diagram: 'Diagram (Mermaid flowchart, sequence, state, class, ER or pie)', hr: 'Divider',
  formatDoc: `Format document: align tables, tidy spacing and diagrams (${combo('shift', 'alt', 'F')})`,
};
for (const b of visualText.querySelectorAll('[data-pick]')) b.title = { ...TB_TITLES, highlight: `Highlight (${combo('mod', 'shift', 'H')})`, type: b.title }[b.dataset.pick];
$$('#toolbar [data-cmd]').forEach(b => { b.title = TB_TITLES[b.dataset.cmd] || ''; });
$('#commentBtn').title = `Comment on what is selected (${combo('mod', 'alt', 'M')})`;
$('#focusBtn').title = `Focus mode (${combo('mod', 'shift', 'F')})`;
$('#presentBtn').title = 'Present as slides';
$('#presentBtn').addEventListener('click', present);
$('#presentHereBtn').title = `Present from this slide (${combo('shift', 'F5')})`;
// mousedown keeps the editor's focus and caret, which say where to start.
$('#presentHereBtn').addEventListener('mousedown', e => e.preventDefault());
$('#presentHereBtn').addEventListener('click', () => presentHere());
$('#focusExit').title = 'Leave focus mode (Esc)';
$('#toolbar').addEventListener('mousedown', e => { if (e.target.closest('[data-cmd]')) e.preventDefault(); });
$('#toolbar').addEventListener('click', e => {
  const b = e.target.closest('[data-cmd]');
  if (!b) return;
  if (b.dataset.cmd === 'heading') { if (active && app.dataset.view !== 'preview') headingMenu(b); return; }
  if (b.dataset.cmd === 'callout') { if (active && app.dataset.view !== 'preview') noteMenu(b); return; }
  if (b.dataset.cmd === 'image' && active && app.dataset.view === 'visual') { askPictures(); return; }
  if (b.dataset.cmd === 'image' && active && app.dataset.view !== 'preview') {
    openMenu(b, [
      { label: 'Upload image…', icon: 'upload', action: () => askPictures() },
      { label: 'Image from a URL', icon: 'link', action: () => runCmd('image') },
    ]);
    return;
  }
  if (b.dataset.cmd === 'diagram' && active && app.dataset.view !== 'preview') {
    openMenu(b, [
      ...MD_MERMAID.map(([k, label]) => ({ label, icon: 'diagram', action: () => insertDiagram(k) })),
      '-',
      { label: 'Mermaid guide', icon: 'search', action: showMermaidRef },
    ]);
    return;
  }
  runCmd(b.dataset.cmd);
});

$('#newBtn').title = `New document (${combo('mod', 'alt', 'N')})`;
$('#newBtn').addEventListener('click', () => newDoc());
$('#goalBtn').addEventListener('click', setGoal);
$('#newFolderBtn').addEventListener('click', () => newFolder(null));
$('#collapseBtn').addEventListener('click', () => collapseAllFolders(true));
$('#tagBar').addEventListener('click', e => { const b = e.target.closest('.tag-chip'); if (b) setTagFilter(b.dataset.tag); });

/* ---------- Drag and drop documents and folders between folders ---------- */
let dragItem = null;
const sbBodyEl = $('#sbBody');   // the whole sidebar body is a drop zone (empty space = the root)
function setDropHighlight(target) {
  docList.classList.toggle('drop-root', target === null);
  for (const el of docList.querySelectorAll('.drop-target')) el.classList.remove('drop-target');
  if (target) for (const el of docList.querySelectorAll(`.folder[data-fid="${CSS.escape(target)}"]`)) el.classList.add('drop-target');
}
// Reordering in the Pinned section: a pinned row dragged over another one goes before or after it.
function pinDropOf(e) {
  if (!dragItem || !dragItem.pin) return null;
  const li = e.target.closest('li[data-pinrow]');
  if (!li) return null;
  const type = li.dataset.fid ? 'folder' : 'doc', id = li.dataset.fid || li.dataset.id;
  if (type === dragItem.type && id === dragItem.id) return null;
  const r = li.getBoundingClientRect();
  return { li, type, id, after: e.clientY > r.top + r.height / 2 };
}
function setPinMark(t) {
  for (const el of docList.querySelectorAll('.pin-before,.pin-after')) el.classList.remove('pin-before', 'pin-after');
  if (t) t.li.classList.add(t.after ? 'pin-after' : 'pin-before');
}
function clearDrag() {
  dragItem = null; setDropHighlight(undefined); setPinMark(null);
  for (const el of docList.querySelectorAll('.dragging')) el.classList.remove('dragging');
}
const dropTargetOf = e => { const li = e.target.closest('.folder'); return li ? li.dataset.fid : null; };   // null = the root
function canDrop(target) {
  if (!dragItem || trashView) return false;
  if (dragItem.type === 'doc') { const d = docs.find(x => x.id === dragItem.id); return !!d && folderOf(d) !== target; }
  const f = folderById(dragItem.id);
  return !!f && parentOf(f) !== target && !(target && subtreeFolders(f.id).includes(target));
}
docList.addEventListener('dragstart', e => {
  const li = e.target.closest('li[draggable="true"]');
  if (!li || trashView) { e.preventDefault(); return; }
  dragItem = li.dataset.fid ? { type: 'folder', id: li.dataset.fid } : { type: 'doc', id: li.dataset.id };
  dragItem.pin = !!li.dataset.pinrow;
  e.dataTransfer.effectAllowed = 'move';
  e.dataTransfer.setData('text/plain', li.dataset.fid ? folderById(li.dataset.fid).name : titleOf(docs.find(d => d.id === li.dataset.id)));
  closeMenu();
  requestAnimationFrame(() => li.classList.add('dragging'));
});
sbBodyEl.addEventListener('dragover', e => {
  if (!dragItem) return;
  const pt = pinDropOf(e);
  setPinMark(pt);
  if (pt) { e.preventDefault(); e.dataTransfer.dropEffect = 'move'; setDropHighlight(undefined); return; }
  const t = dropTargetOf(e);
  if (!canDrop(t)) { setDropHighlight(undefined); return; }
  e.preventDefault(); e.dataTransfer.dropEffect = 'move';
  setDropHighlight(t);
});
sbBodyEl.addEventListener('dragleave', e => { if (dragItem && !sbBodyEl.contains(e.relatedTarget)) setDropHighlight(undefined); });
sbBodyEl.addEventListener('drop', e => {
  if (!dragItem) return;
  e.preventDefault();
  const pt = pinDropOf(e);
  if (pt) {
    const item = dragItem, items = pinnedItems();
    clearDrag();
    const from = items.findIndex(it => it.type === item.type && it.x.id === item.id);
    if (from < 0) return;
    const [moved] = items.splice(from, 1);
    const to = items.findIndex(it => it.type === pt.type && it.x.id === pt.id);
    if (to < 0) return;
    items.splice(to + (pt.after ? 1 : 0), 0, moved);
    reorderPins(items);
    return;
  }
  const t = dropTargetOf(e), item = dragItem;
  clearDrag();
  if (canDropFor(item, t)) moveItem(item, t);
});
docList.addEventListener('dragend', clearDrag);
function canDropFor(item, t) { const prev = dragItem; dragItem = item; const ok = canDrop(t); dragItem = prev; return ok; }
$('#emptyNew').addEventListener('click', () => newDoc());
$('#sidebarBtn').addEventListener('click', toggleSidebar);
$('#scrim').addEventListener('click', closeDrawer);
$('#themeBtn').addEventListener('click', cycleTheme);
$('#trashBtn').addEventListener('click', () => setTrashView(!trashView));
$('#exportBtn').addEventListener('click', e => openMenu(e.currentTarget, [
  { label: 'JSON backup (everything, re-importable)', icon: 'download', action: exportBackup },
  { label: 'Markdown files (.zip)', icon: 'file', action: exportAllZip },
]));
const fileInput = $('#fileInput');
const pickFiles = () => { fileInput.value = ''; fileInput.click(); };
$('#importBtn').addEventListener('click', pickFiles);
$('#emptyImport').addEventListener('click', pickFiles);
$('#remoteLoad').addEventListener('click', () => setRemote(active, true));
fileInput.addEventListener('change', () => importFiles(Array.from(fileInput.files)));
$$('.seg [data-view]').forEach(b => b.addEventListener('click', () => setView(b.dataset.view)));
$$('.sb-tabs [role=tab]').forEach(b => b.addEventListener('click', () => { if (b.dataset.tab === 'docs' && trashView) setTrashView(false); setSideTab(b.dataset.tab); }));
$('.sb-tabs').addEventListener('keydown', e => {
  if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
  const next = settings.sideTab === 'docs' ? 'outline' : 'docs';
  setSideTab(next); $(`.sb-tabs [data-tab="${next}"]`).focus();
});
// The editor marks the search terms too. With a long document that redraws every line, so it waits
// for a pause in typing; the list itself updates at once.
let hlTermsTimer = 0;
search.addEventListener('input', () => {
  if (settings.sideTab !== 'docs') setSideTab('docs');
  renderList();
  clearTimeout(hlTermsTimer); hlTermsTimer = setTimeout(setHlTerms, active && active.content.length > 20000 ? 250 : 0);
});
search.addEventListener('keydown', e => {
  if (e.key === 'Escape') { if (search.value) { search.value = ''; renderList(); setHlTerms(); } else search.blur(); }
  if (e.key === 'Enter') { const first = docList.querySelector('.doc:not(.trashed)'); if (first) openDoc(first.dataset.id, { focus: true, tab: 'preview' }); }
});

docList.addEventListener('click', e => {
  const act0 = e.target.closest('[data-act]');
  if (act0 && act0.dataset.act === 'back') { setTrashView(false); return; }
  if (act0 && act0.dataset.act === 'empty') { emptyTrash(); return; }
  const fli = e.target.closest('.folder');
  if (fli && act0) {
    const fid = fli.dataset.fid, f = folderById(fid);
    if (!f) return;
    if (act0.dataset.act === 'toggle') {
      const ck = fli.dataset.ck || fid;
      if (collapsed.has(ck)) collapsed.delete(ck); else collapsed.add(ck);
      saveCollapsed(); renderList();
      docList.querySelector(fli.dataset.ck ? `.folder[data-ck="${CSS.escape(ck)}"] .folder-main` : `.folder[data-fid="${CSS.escape(fid)}"]:not([data-ck]) .folder-main`)?.focus();
    }
    else if (act0.dataset.act === 'fmenu') openMenu(act0, [
      { label: 'New document here', icon: 'plus', action: () => newDoc('', fid) },
      { label: 'New from template here…', icon: 'copy', action: () => pickTemplate(fid) },
      { label: 'New folder inside', icon: 'folder-plus', action: () => newFolder(fid) },
      { label: 'Rename', icon: 'file', action: () => renameFolder(fid) },
      { label: f.pinned ? 'Unpin' : 'Pin to top', icon: 'pin', action: () => toggleFolderPin(fid) },
      ...(f.pinned ? pinMoveItems('folder', fid) : []),
      { label: 'Move to…', icon: 'folder', action: () => openMoveDialog({ type: 'folder', id: fid }) },
      { label: 'Export folder (.zip)', icon: 'download', action: () => exportFolderZip(fid) },
      '-',
      { label: 'Move to trash', icon: 'trash', danger: true, action: () => trashFolder(fid) },
    ]);
    return;
  }
  const li = e.target.closest('.doc');
  if (!li) return;
  if (li.classList.contains('trashed') && li.dataset.fid) {
    const fid = li.dataset.fid, act = act0 && act0.dataset.act;
    if (act === 'restore') restoreFolder(fid);
    else if (act === 'trashmenu') openMenu(act0, [
      { label: 'Restore folder', icon: 'restore', action: () => restoreFolder(fid) },
      '-',
      { label: 'Delete permanently', icon: 'trash', danger: true, action: () => deleteFolderForever(fid) },
    ]);
    return;
  }
  if (li.classList.contains('trashed')) {
    const id = li.dataset.id, act = act0 && act0.dataset.act;
    if (act === 'restore') restoreDoc(id, false);
    else if (act === 'trashmenu') openMenu(act0, [
      { label: 'Restore', icon: 'restore', action: () => restoreDoc(id, false) },
      { label: 'Restore and open', icon: 'file', action: () => { restoreDoc(id, true); setTrashView(false); } },
      '-',
      { label: 'Delete permanently', icon: 'trash', danger: true, action: () => deleteForever(id) },
    ]);
    return;
  }
  const id = li.dataset.id, act = e.target.closest('[data-act]');
  if (!act) return;
  if (act.dataset.act === 'open') {
    // Selecting: in Select mode, or Ctrl/Cmd-click / Shift-click on desktop.
    if (selecting || e.ctrlKey || e.metaKey || (e.shiftKey && selAnchor)) {
      if (!selecting) { selecting = true; if (active && !e.shiftKey && active.id !== id) { selected.add(active.id); selAnchor = active.id; } }
      toggleSelect(id, e.shiftKey);
      return;
    }
    if (!active || active.id !== id) openDoc(id, { tab: 'preview' }); else if (narrowMQ.matches) closeDrawer();
    return;
  }
  const d = docs.find(x => x.id === id);
  if (!d) { renderList(); return; }
  openMenu(act, [
    !tabs.includes(id) && { label: 'Open in new tab', icon: 'file', action: () => openDoc(id, { tab: 'bg' }) },
    { label: 'Rename…', icon: 'file', hint: 'F2', action: () => renameDoc(id) },
    { label: d.pinned ? 'Unpin' : 'Pin to top', icon: 'pin', action: () => togglePin(id) },
    ...(d.pinned ? pinMoveItems('doc', id) : []),
    { label: 'Duplicate', icon: 'copy', action: () => duplicateDoc(id) },
    !isTemplate(d) && { label: 'Save as template', icon: 'copy', action: () => saveAsTemplate(d) },
    { label: 'Move to…', icon: 'folder', action: () => openMoveDialog({ type: 'doc', id }) },
    { label: 'Download .md', icon: 'download', action: () => download(fileNameOf(d, '.md'), d.content, 'text/markdown') },
    { label: 'Export as HTML', icon: 'file', action: () => exportHtml(d) },
    '-',
    isChanged(d._path) && !helping() && { label: 'Discard changes', icon: 'restore', action: () => discardPage(d._path, titleOf(d)) },
    { label: 'Move to trash', icon: 'trash', danger: true, action: () => deleteDoc(id) },
  ]);
});
// Tabs from the sidebar: a click opens a preview tab, a double-click keeps it open, a middle click opens a
// tab in the background.
const rowDoc = e => { const b = !selecting && e.target.closest('.doc:not(.trashed) > [data-act="open"]'); return b && b.parentElement.dataset.id; };
docList.addEventListener('dblclick', e => { const id = rowDoc(e); if (id && tabs.includes(id)) tabKeep(id); });
docList.addEventListener('mousedown', e => { if (e.button === 1 && rowDoc(e)) e.preventDefault(); });
docList.addEventListener('auxclick', e => { const id = e.button === 1 && rowDoc(e); if (id) { e.preventDefault(); openDoc(id, { tab: 'bg' }); } });
// Right-click (or long-press menu) on a row opens the same menu as its ⋯ button.
docList.addEventListener('contextmenu', e => {
  if (selecting) return;
  const li = e.target.closest('.doc, .folder');
  const b = li && li.querySelector(':scope > [data-act="menu"], :scope > [data-act="fmenu"], :scope > [data-act="trashmenu"]');
  if (!b || e.target.closest('input')) return;
  e.preventDefault();
  b.click();
});
outlineEl.addEventListener('click', e => { const b = e.target.closest('.ol-item'); if (b) goToHeading(b.dataset.id, +b.dataset.line); });
// Right-click (or a long press) on a heading: go there, or present from it.
outlineEl.addEventListener('contextmenu', e => {
  const b = e.target.closest('.ol-item');
  if (!b) return;
  e.preventDefault();
  openMenu(b, [
    { label: 'Go to heading', icon: 'file', action: () => goToHeading(b.dataset.id, +b.dataset.line) },
    { label: 'Present from here', icon: 'present-here', action: () => presentHere(+b.dataset.line) },
  ]);
});

window.addEventListener('appinstalled', () => toast('Docs Editor installed'));
const isStandalone = () => matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
async function installStatus() {
  const rows = [];
  const add = (label, value, ok) => rows.push({ label, value, ok });
  add('Secure page (HTTPS)', window.isSecureContext ? 'yes' : 'no', window.isSecureContext);
  add('Running as installed app', isStandalone() ? 'yes' : 'no', null);
  // Manifest and icons, fetched the way the browser does.
  let man = null;
  try {
    const r = await fetch($('link[rel=manifest]').href, { cache: 'no-store' });
    man = r.ok ? await r.json() : null;
    add('Manifest', man ? `loaded (${r.headers.get('content-type') || 'no type'})` : `HTTP ${r.status}`, !!man);
  } catch (e) { add('Manifest', 'failed: ' + e.message, false); }
  if (man) {
    add('Display mode', man.display || 'missing', man.display === 'standalone');
    for (const ic of man.icons || []) {
      let ok = false, info = '';
      try { const r = await fetch(new URL(ic.src, $('link[rel=manifest]').href), { cache: 'no-store' }); ok = r.ok; info = r.ok ? (r.headers.get('content-type') || '') : 'HTTP ' + r.status; } catch (e) { info = e.message; }
      add(`Icon ${ic.sizes}${ic.purpose && ic.purpose !== 'any' ? ' ' + ic.purpose : ''}`, ok ? 'ok ' + info : 'failed ' + info, ok);
    }
  }
  // Service worker
  add('Service worker registration', mdBoot.sw, mdBoot.sw === 'registered');
  try {
    const reg = 'serviceWorker' in navigator ? await navigator.serviceWorker.getRegistration() : null;
    add('Service worker state', reg ? (reg.active ? 'active' : reg.installing ? 'installing' : reg.waiting ? 'waiting' : 'none') + ' · scope ' + new URL(reg.scope).pathname : 'none', !!(reg && reg.active));
    add('Controls this page', navigator.serviceWorker && navigator.serviceWorker.controller ? 'yes' : 'no (reload once)', !!(navigator.serviceWorker && navigator.serviceWorker.controller));
  } catch (e) { add('Service worker state', 'failed: ' + e.message, false); }
  add('Browser offered install', mdBoot.promptSeen ? 'yes' : isStandalone() ? 'n/a (installed)' : 'not yet', mdBoot.promptSeen || null);
  add('Start-up errors', mdBoot.errors.length ? mdBoot.errors.join(' | ') : 'none', !mdBoot.errors.length);
  add('Browser', navigator.userAgent, null);
  return rows;
}
async function showInstallStatus() {
  closeMenu();
  const dlg = $('#statusDialog'), tbl = $('#statusTable');
  tbl.innerHTML = '<tr><td>Checking…</td><td></td></tr>';
  if (!dlg.open) dlg.showModal();
  const rows = await installStatus();
  tbl.innerHTML = rows.map(r => `<tr><td>${esc(r.label)}</td><td class="${r.ok === true ? 'st-ok' : r.ok === false ? 'st-bad' : ''}">${esc(r.value)}</td></tr>`).join('');
  $('#statusCopy').onclick = () => {
    const text = rows.map(r => `${r.label}: ${r.value}`).join('\n');
    if (navigator.clipboard) navigator.clipboard.writeText(text).then(() => toast('Install status copied'), () => toast('Could not copy to the clipboard.'));
  };
  $('#statusInstall').hidden = !mdBoot.installPrompt;
}
$('#statusClose').addEventListener('click', () => $('#statusDialog').close());
$('#statusDialog').addEventListener('click', e => { if (e.target === e.currentTarget) e.currentTarget.close(); });
$('#statusInstall').addEventListener('click', async () => {
  const p = mdBoot.installPrompt; if (!p) return;
  mdBoot.installPrompt = null; $('#statusDialog').close();
  p.prompt(); try { await p.userChoice; } catch {}
});
// Folded callouts print open, also when printing with the browser's own command.
addEventListener('beforeprint', () => { for (const d of document.querySelectorAll('.md details:not([open])')) { d.open = true; d.dataset.printOpen = ''; } });
addEventListener('afterprint', () => { for (const d of document.querySelectorAll('.md details[data-print-open]')) { d.open = false; delete d.dataset.printOpen; } });
/* =====================================================================
   Presentation mode (present(): ⋯ menu, palette, the toolbar's screen button; presentHere(): Shift+F5,
   ⋯ menu, palette and outline headings, starts at the slide holding the caret). The document is cut
   into slides by presSlides(): at "---" lines (with a blank line or the start above, outside code and
   front matter) when it has any, else before every # and ## heading. Each slide is parsed on its
   own with mdOpts() and drawn into a 1280 × 720 box (.pr-slide), or on an upright screen (a phone) one
   720 wide and as tall as the screen's shape makes it, whose font shrinks until the content fits, then the box is scaled to the window, so pictures and diagrams stay inside it too. The overlay
   asks for full screen (leaving full screen ends the show), keeps the theme, and takes every key
   while it shows: → ↓ Space PageDown Enter next, ← ↑ PageUp Backspace back, Home / End, Esc ends.
   A click goes on (on the left fifth: back); links still work, a [[link]] does nothing.
   A slide that would need a font below PRES_MIN to fit and holds a table or fenced code block of
   several rows is split by presSplit() instead: its rows go over as many slides as needed, each
   repeating the table's header (or the code's fences) and the slide's last heading above. Before
   that it is cut at its sub-headings (### … ######), so a section of many #### parts with
   diagrams becomes a slide per part, or per group that fits. Diagrams shrink in presFit() only
   when the text is down to PRES_MIN.
   ===================================================================== */
const PRES_MIN = 22;
// A slide's source as units: {text: lines} (code fences that are not split, diagrams, kept as they
// are, with code: true) and splittable {head, rows, tail}: an unindented fenced code block or table.
function presUnits(src) {
  const lines = src.split('\n'), fs = MD.fences(lines), units = [];
  let text = [];
  const flush = () => { if (text.length) units.push({ text }); text = []; };
  for (let i = 0; i < lines.length; i++) {
    const f = fs.find(x => x.a === i);
    if (f) {
      flush();
      if (!f.open && /^[`~]/.test(lines[i]) && MD.fenceLang(f.info) !== 'mermaid' && f.b - f.a > 2) units.push({ head: [lines[i]], rows: lines.slice(i + 1, f.b), tail: [lines[f.b]] });
      else units.push({ text: lines.slice(i, f.b + 1), code: true });
      i = f.b; continue;
    }
    const l = lines[i], nx = lines[i + 1];
    if (/^\S/.test(l) && l.includes('|') && nx !== undefined && /^\S/.test(nx) && /^ *\|? *:?-+:? *(?:\| *:?-+:? *)*\|? *$/.test(nx) && nx.includes('-') && (i === 0 || !lines[i - 1].trim() || /^ {0,3}#/.test(lines[i - 1]))) {
      let j = i + 2;
      while (j < lines.length && lines[j].trim() && lines[j].includes('|') && !/^ {0,3}(`{3,}|~{3,}|>)/.test(lines[j])) j++;
      flush();
      units.push({ head: [l, nx], rows: lines.slice(i + 2, j), tail: [] });
      i = j - 1; continue;
    }
    text.push(l);
  }
  flush();
  return units;
}
// One slide's source, or several when it holds long tables or code and does not fit at PRES_MIN.
// fits(src) renders a slide off screen and says whether it fits at that size.
// A slide that does not fit at PRES_MIN is cut at its sub-headings first: at the highest level found
// below its first line (### under a ## slide, else ####, …). Sections are packed back together while
// they fit, so small ones share a slide; a section that still does not fit is cut at its own sub-headings,
// then by rows. ctx (the slide's first heading) goes on top of every later slide.
const RE_PRES_H = /^ {0,3}(#{1,6})(?:[ \t]|$)/;
function presSplit(src, fits, ctx = '') {
  const withCtx = t => (ctx && !t.trimStart().startsWith(ctx.trim()) ? ctx + '\n\n' + t.replace(/^\n+/, '') : t);
  if (fits(withCtx(src))) return [withCtx(src)];
  const lines = src.split('\n'), code = MD.codeLines(lines);
  const first = lines.findIndex(l => l.trim());
  const heads = [];
  for (let i = first + 1; i > 0 && i < lines.length; i++) { const m = !code[i] && RE_PRES_H.exec(lines[i]); if (m) heads.push([i, m[1].length]); }
  if (heads.length) {
    const lvl = Math.min(...heads.map(h => h[1]));
    const cuts = heads.filter(h => h[1] === lvl).map(h => h[0]), secs = [];
    let from = 0;
    for (const c of [...cuts, lines.length]) { const t = lines.slice(from, c).join('\n'); if (t.trim()) secs.push(t); from = c; }
    if (secs.length > 1) {
      const top = ctx || (RE_PRES_H.test(lines[first]) ? lines[first] : '');
      const out = [];
      let cur = secs[0];
      for (const sec of secs.slice(1)) {
        const both = cur + '\n' + sec;
        if (fits(both.trimStart().startsWith(top.trim()) || !top ? both : top + '\n\n' + both)) { cur = both; continue; }
        out.push(...presSplit(cur, fits, cur === secs[0] ? ctx : top));
        cur = sec;
      }
      out.push(...presSplit(cur, fits, cur === secs[0] ? ctx : top));
      return out;
    }
  }
  return presRows(src, t => fits(withCtx(t))).map(withCtx);
}
// A slide's long tables and code blocks over several slides, row by row.
function presRows(src, fits) {
  const units = presUnits(src);
  if (!units.some(u => u.rows && u.rows.length > 1) || fits(src)) return [src];
  const items = [];
  for (const u of units) if (u.rows) u.rows.forEach((r, k) => items.push({ u, k })); else items.push(u);
  const headingBefore = i => {
    for (let j = i - 1; j >= 0; j--) if (items[j].text && !items[j].code) {
      const h = items[j].text.filter(l => /^ {0,3}#{1,6}(?:[ \t]|$)/.test(l)).pop();
      if (h) return h;
    }
    return '';
  };
  const compose = (i, j) => {
    const out = [];
    if (i > 0 && items[i].u) { const h = headingBefore(i); if (h) out.push(h, ''); }
    for (let k = i; k < j; k++) {
      const it = items[k];
      if (!it.u) { out.push(...it.text); continue; }
      let e = k;
      while (e + 1 < j && items[e + 1].u === it.u) e++;
      out.push(...it.u.head, ...items.slice(k, e + 1).map(x => x.u.rows[x.k]), ...it.u.tail);
      k = e;
    }
    return out.join('\n');
  };
  const out = [];
  for (let i = 0; i < items.length;) {
    let lo = i + 1, hi = items.length;
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (fits(compose(i, mid))) lo = mid; else hi = mid - 1; }
    // Never leave a table or code block's last row alone: take one row less here.
    if (lo < items.length && lo - i > 2 && items[lo].u && items[lo - 1].u === items[lo].u && (lo + 1 === items.length || items[lo + 1].u !== items[lo].u)) lo--;
    const t = compose(i, lo);
    if (t.trim()) out.push(t);
    i = lo;
  }
  return out;
}
function presSlides(text) {
  const lines = text.split('\n');
  for (const c of MD.commentBlocks(lines)) lines.fill('', c.a, c.b + 1);
  const fm = MD.frontMatter(lines), code = MD.codeLines(lines);
  const ok = i => i > fm && !code[i];
  const rule = i => ok(i) && /^ {0,3}-{3,}[ \t]*$/.test(lines[i]) && (i === fm + 1 || !lines[i - 1].trim());
  const cuts = [];
  for (let i = 0; i < lines.length; i++) if (rule(i)) cuts.push(i);
  const out = [];
  if (cuts.length) {
    let from = fm + 1;
    for (const c of [...cuts, lines.length]) { out.push({ a: from, ls: lines.slice(from, c) }); from = c + 1; }
  } else {
    let cur = { a: fm + 1, ls: [] };
    for (let i = fm + 1; i < lines.length; i++) {
      if (ok(i) && /^ {0,3}#{1,2}(?:[ \t]|$)/.test(lines[i]) && cur.ls.some(l => l.trim())) { out.push(cur); cur = { a: i, ls: [] }; }
      cur.ls.push(lines[i]);
    }
    out.push(cur);
  }
  return out.map(x => ({ a: x.a, text: x.ls.join('\n') })).filter(x => x.text.trim());
}
// Which of a source slide's split slides holds its line rel: the one with the nearest heading above
// it (outside code), then, from there, the first that holds the line itself (a table row, a code line).
function presPick(outs, text, rel) {
  if (outs.length < 2) return 0;
  const lines = text.split('\n'), code = MD.codeLines(lines), has = (o, t) => o.split('\n').includes(t);
  const first = lines.findIndex(l => l.trim());
  let h = -1;
  for (let i = Math.min(rel, lines.length - 1); i > first; i--) if (!code[i] && RE_PRES_H.test(lines[i])) { h = i; break; }
  let k = 0;
  if (h > 0) { const at = outs.findIndex(o => has(o, lines[h])); if (at >= 0) k = at; }
  const t = lines[rel];
  if (t && t.trim() && rel !== h) for (let j = k; j < outs.length; j++) if (has(outs[j], t)) { k = j; break; }
  return k;
}
// The document line to present from: the caret's in the editor (Edit and Split views), else the
// first preview block in view.
function presentLine() {
  if (effView() === 'visual') return visPart.line() ?? vis.line();
  if (effView() !== 'preview') {
    const k = lineOf(editor.value, editor.selectionStart);
    return hasFolds(editor.value) ? viewStarts().starts[k] : k;
  }
  const top = previewPane.getBoundingClientRect().top + 4;
  const b = [...preview.children].find(el => el.dataset.line !== undefined && el.getBoundingClientRect().bottom > top);
  return b ? +b.dataset.line : 0;
}
// Present from the slide holding the caret (or a given document line, e.g. an outline heading).
function presentHere(line) { present(typeof line === 'number' ? line : presentLine()); }
let pres = null;     // {el, stage, sources, slides: [{text, of: its source}], i, doc, w, h, tall}
function present(fromLine) {
  if (!active || pres) return;
  flushSave(); closeMenu();
  const slides = presSlides(active.content);
  if (!slides.length) { toast('This document is empty.'); return; }
  const el = document.createElement('div');
  el.className = 'present'; el.tabIndex = -1;
  el.setAttribute('role', 'dialog'); el.setAttribute('aria-label', 'Presentation: ' + titleOf(active));
  el.innerHTML = `<div class="pr-stage"></div><div class="pr-progress"></div><span class="pr-count" aria-live="polite"></span>
    <div class="pr-btns"><button type="button" class="icon-btn" data-pr="prev" aria-label="Previous slide">${icon('chev')}</button>`
    + `<button type="button" class="icon-btn" data-pr="next" aria-label="Next slide">${icon('chev')}</button>`
    + `<button type="button" class="icon-btn" data-pr="end" aria-label="End the presentation (Esc)">${icon('x')}</button></div>`;
  document.body.append(el);
  pres = { el, stage: el.querySelector('.pr-stage'), sources: slides, slides: [], i: 0, doc: active, idle: 0 };
  presShape();
  const start = presCut(fromLine);
  el.addEventListener('click', presClick);
  el.addEventListener('mousemove', presWake);
  document.addEventListener('keydown', presKey, true);
  addEventListener('resize', presResize);
  document.addEventListener('fullscreenchange', presFsChange);
  el.focus();
  if (el.requestFullscreen) el.requestFullscreen().catch(() => {});
  presShow(start);
  presWake();
}
// The slides, for a screen of this shape. Returns the one that holds a line of the document.
function presCut(fromLine) {
  const p = pres;
  // Long tables and code go over several slides: measured off screen at PRES_MIN.
  const fits = src => {
    const box = presBuild(src);
    box.style.cssText = `position:absolute;visibility:hidden;font-size:${PRES_MIN}px`;
    pres.stage.append(box);
    const ok = box.scrollHeight <= box.clientHeight + 1;
    box.remove();
    return ok;
  };
  p.slides = [];
  let start = 0;
  for (const sl of p.sources) {
    const outs = presSplit(sl.text, fits);
    if (typeof fromLine === 'number' && sl.a <= fromLine) start = p.slides.length + presPick(outs, sl.text, fromLine - sl.a);
    p.slides.push(...outs.map(text => ({ text, of: sl })));
  }
  return start;
}
// The screen's shape: whether a slide is to have another one, and then which.
function presShape() {
  const p = pres, w = p.stage.clientWidth, h = p.stage.clientHeight, tall = h > w, height = tall ? Math.round(720 * h / w) : 720;
  // (an upright one that only gets a little lower or higher, as when a phone's address bar goes, keeps its slides)
  if (p.h && p.tall === tall && Math.abs(height - p.h) < p.h * 0.15) return false;
  p.tall = tall; p.w = tall ? 720 : 1280; p.h = height;
  p.el.classList.toggle('pr-tall', tall);
  p.el.style.setProperty('--pr-w', p.w + 'px'); p.el.style.setProperty('--pr-h', p.h + 'px');
  return true;
}
// The screen was turned or the window got another size: on with what is being shown, on slides of the new shape.
function presResize() {
  if (!pres) return;
  const p = pres, was = p.slides[p.i], before = p.slides[p.i - 1];
  if (!presShape()) { presFit(); return; }
  const seen = new Set(before && before.of === was.of ? before.text.split('\n') : []);
  const line = was.text.split('\n').find(l => l.trim() && !seen.has(l));
  presCut();
  const own = p.slides.filter(s => s.of === was.of);
  presShow(p.slides.indexOf(own.find(s => s.text.split('\n').includes(line)) || own[0]));
}
function presEnd() {
  if (!pres) return;
  const { el } = pres;
  pres = null;
  document.removeEventListener('keydown', presKey, true);
  removeEventListener('resize', presResize);
  document.removeEventListener('fullscreenchange', presFsChange);
  if (document.fullscreenElement === el) document.exitFullscreen().catch(() => {});
  el.remove();
  focusDoc();
}
function presFsChange() { if (pres && !document.fullscreenElement) presEnd(); else presResize(); }
// A slide's box, not yet in the stage: parsed, diagrams drawn and sized up, pictures resolved.
function presBuild(src) {
  const p = pres;
  const box = document.createElement('div');
  box.className = 'md pr-slide';
  box.innerHTML = MD.parse(src, mdOpts(p.doc)).html;
  const kids = [...box.children];
  if (kids.length && kids.length <= 2 && /^H[12]$/.test(kids[0].tagName) && kids.slice(1).every(k => k.tagName === 'P')) box.classList.add('pr-title');
  renderDiagrams(box, null);
  resolveImages(box, p.doc);
  box.querySelectorAll('.mmd-bar,.cb-copy').forEach(b => b.remove());
  // Diagrams grow to fill the slide (up to 1.8 times their size); presFit() shrinks text, not them.
  for (const svg of box.querySelectorAll('.mmd-canvas svg')) {
    const w = +svg.getAttribute('width'), h = +svg.getAttribute('height');
    if (w && h) { const k = Math.min(1.8, (p.w - (p.tall ? 80 : 192)) / w, (p.h - 280) / h); svg.style.width = Math.round(w * k) + 'px'; svg.style.height = Math.round(h * k) + 'px'; }
  }
  box.querySelectorAll('input[type=checkbox]').forEach(cb => { cb.disabled = true; });
  box.querySelectorAll('img').forEach(im => { im.loading = 'eager'; });
  return box;
}
function presShow(i) {
  const p = pres;
  p.i = Math.max(0, Math.min(p.slides.length - 1, i));
  const box = presBuild(p.slides[p.i].text);
  p.stage.replaceChildren(box);
  box.querySelectorAll('img').forEach(im => im.addEventListener('load', presFit));
  p.el.querySelector('.pr-count').textContent = `${p.i + 1} / ${p.slides.length}`;
  p.el.querySelector('.pr-progress').style.width = `${((p.i + 1) / p.slides.length) * 100}%`;
  presFit();
}
// The largest font (30 px down to 12 px) at which the slide's content fits its box, then the box scaled to the window.
function presFit() {
  if (!pres) return;
  const box = pres.stage.firstElementChild;
  if (!box) return;
  let f = 30;
  box.style.fontSize = f + 'px';
  const wide = () => [...box.querySelectorAll('pre,.table-wrap')].some(e => e.scrollWidth > e.clientWidth + 1);
  const over = () => box.scrollHeight > box.clientHeight + 1 || box.scrollWidth > box.clientWidth + 1;
  const svgs = [...box.querySelectorAll('.mmd-canvas svg')];
  for (const svg of svgs) { svg.dataset.w ||= parseFloat(svg.style.width) || 0; svg.dataset.h ||= parseFloat(svg.style.height) || 0; svg.style.width = svg.dataset.w + 'px'; svg.style.height = svg.dataset.h + 'px'; }
  // Text shrinks to PRES_MIN first, then diagrams (to 30 %), then text further.
  const sizeSvgs = k => { for (const svg of svgs) if (+svg.dataset.w) { svg.style.width = Math.round(svg.dataset.w * k) + 'px'; svg.style.height = Math.round(svg.dataset.h * k) + 'px'; } };
  while (f > PRES_MIN && (over() || wide())) { f -= 2; box.style.fontSize = f + 'px'; }
  for (let k = 0.9; svgs.length && k > 0.25 && over(); k -= 0.1) sizeSvgs(k);
  while (f > 12 && (over() || wide())) { f -= 2; box.style.fontSize = f + 'px'; }
  const k = Math.min(pres.stage.clientWidth / pres.w, pres.stage.clientHeight / pres.h);
  box.style.transform = `translate(-50%, -50%) scale(${k})`;
}
function presKey(e) {
  if (!pres) return;
  e.stopPropagation();
  const k = e.key, mod = e.ctrlKey || e.metaKey || e.altKey;
  if (mod) return;
  const go = d => { e.preventDefault(); presShow(pres.i + d); };
  if (/^(ArrowRight|ArrowDown|PageDown|Enter| )$/.test(k)) go(1);
  else if (/^(ArrowLeft|ArrowUp|PageUp|Backspace)$/.test(k)) go(-1);
  else if (k === 'Home') { e.preventDefault(); presShow(0); }
  else if (k === 'End') { e.preventDefault(); presShow(pres.slides.length - 1); }
  else if (k === 'Escape') { e.preventDefault(); presEnd(); }
}
function presClick(e) {
  const b = e.target.closest('[data-pr]');
  if (b) { const a = b.dataset.pr; if (a === 'end') presEnd(); else presShow(pres.i + (a === 'next' ? 1 : -1)); return; }
  const a = e.target.closest('a');
  if (a) { if (a.classList.contains('wikilink') || (a.getAttribute('href') || '').startsWith('#')) e.preventDefault(); return; }
  if (e.target.closest('summary')) return;        // a folded callout opens instead
  presShow(pres.i + (e.clientX < innerWidth / 5 ? -1 : 1));
}
// The buttons show while the mouse moves, and the pointer hides after 2 s still.
function presWake() {
  if (!pres) return;
  pres.el.classList.add('pr-ui');
  clearTimeout(pres.idle);
  const p = pres;
  p.idle = setTimeout(() => p.el.classList.remove('pr-ui'), 2000);
}

let printNoted = false;                          // with the page's comments under it
addEventListener('afterprint', () => { if (printNoted) { printNoted = false; renderPreview(); } });
function printDoc(noted) {
  printNoted = noted === true;
  flushSave(); renderPreview();
  for (const im of preview.querySelectorAll('img[loading="lazy"]')) im.loading = 'eager';   // collapsed images too: print shows them all
  // The Android app prints through the system print dialog; its native side sends afterprint when done.
  if (window.MDAndroid) setTimeout(() => { dispatchEvent(new Event('beforeprint')); MDAndroid.print(titleOf(active) || 'MD Editor'); }, 30);
  else setTimeout(() => window.print(), 30);
}
$('#moreBtn').addEventListener('click', e => {
  if (!active) return;
  const id = active.id;
  openMenu(e.currentTarget, [
    { label: 'Download .md', icon: 'download', action: () => download(fileNameOf(active, '.md'), active.content, 'text/markdown') },
    { label: 'Export as HTML', icon: 'file', action: () => exportHtml(active) },
    hasComments(active) && { label: 'Export as HTML, with the comments', icon: 'comment', action: () => exportHtml(active, true) },
    { label: 'Print / save as PDF', icon: 'print', action: () => printDoc() },
    hasComments(active) && { label: 'Print with the comments', icon: 'comment', action: () => printDoc(true) },
    { label: 'Copy as rich text', icon: 'copy', hint: combo('mod', 'shift', 'C'), action: copyRich },
    { label: 'Present', icon: 'present', action: present },
    { label: 'Present from this slide', icon: 'present-here', hint: combo('shift', 'F5'), action: presentHere },
    { label: 'Focus mode', icon: 'focus', hint: combo('mod', 'shift', 'F'), action: () => setFocus(true) },
    { label: 'Version history', icon: 'history', action: openHistory },
    hasGit && { label: changesOn ? 'Hide changes' : 'Changes in this page', icon: 'diff', action: () => setChanges(!changesOn) },
    { label: commentsOn ? 'Hide comments' : cmOpen ? `Comments (${cmOpen} open)` : 'Comments', icon: 'comment', action: () => setComments(!commentsOn) },
    hasGit && !ownBranch && !helping() && { label: 'All changed pages', icon: 'diff', action: () => allChanges(active._path) },
    canAsk() && { label: 'Ask for a review', icon: 'review', action: () => publish(true) },
    { label: 'Link graph', icon: 'graph', hint: combo('mod', 'alt', 'G'), action: openGraph },
    hasRemote(active) && { label: remoteOk(active) ? 'Block remote images' : 'Load remote images', icon: 'image', action: () => setRemote(active, !remoteOk(active)) },
    hasImages(active) && { label: 'Collapse all images', icon: 'image', action: () => imgcAll(true) },
    hasImages(active) && { label: 'Expand all images', icon: 'image', action: () => imgcAll(false) },
    hasImages(active) && { label: settings.imgBg ? 'Image backgrounds: follow theme' : `Image backgrounds: ${themeDark() ? 'white' : 'black'}`, icon: 'contrast', action: toggleImgBg },
    hasDiagrams(active) && { label: mmCurveLabel(), icon: 'diagram', action: toggleMmCurve },
    { label: active.goal ? 'Change word goal…' : 'Set word goal…', icon: 'target', action: setGoal },
    { label: apOn() ? 'Auto-close brackets: on' : 'Auto-close brackets: off', icon: apOn() ? 'check' : 'code', action: toggleAutoPair },
    effView() !== 'preview' && { label: 'Find and replace', icon: 'replace', hint: isMac ? combo('mod', 'alt', 'F') : combo('mod', 'H'), action: () => openFind(true) },
    { label: 'Rename…', icon: 'file', hint: 'F2', action: () => renameDoc(id) },
    { label: active.pinned ? 'Unpin' : 'Pin to top', icon: 'pin', action: () => togglePin(id) },
    { label: 'Duplicate', icon: 'copy', action: () => duplicateDoc(id) },
    !isTemplate(active) && { label: 'Save as template', icon: 'copy', action: () => saveAsTemplate(active) },
    { label: 'New from template…', icon: 'copy', action: () => pickTemplate(newDocFolder()) },
    { label: "Today's note", icon: 'file', hint: combo('mod', 'alt', 'D'), action: openToday },
    { label: 'Move to…', icon: 'folder', action: () => openMoveDialog({ type: 'doc', id }) },
    '-',
    { label: 'Go to… / commands', icon: 'search', hint: combo('mod', 'P'), action: () => openSwitcher('') },
    { label: 'Keyboard shortcuts', icon: 'keyboard', action: showShortcuts },
    { label: 'Markdown guide', icon: 'file', action: showMarkdownRef },
    { label: 'Mermaid guide', icon: 'diagram', action: showMermaidRef },
    mdBoot.installPrompt && { label: 'Install app', icon: 'install', action: async () => { const p = mdBoot.installPrompt; mdBoot.installPrompt = null; p.prompt(); try { await p.userChoice; } catch {} } },
    standalone && { label: 'Install status', icon: 'install', action: showInstallStatus },
    '-',
    isChanged(active._path) && !helping() && { label: 'Discard changes', icon: 'restore', action: () => discardPage(active._path, titleOf(active)) },
    { label: 'Move to trash', icon: 'trash', danger: true, action: () => deleteDoc(id) },
  ]);
});

const isTyping = el => el && (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT' || el.isContentEditable);
// The Android app's back button (android/): closes what is on top, as Escape would; false when
// nothing was open, and the app then goes to the background.
window.mdBack = () => {
  if (pres) { presEnd(); return true; }
  if (menuEl) { closeMenu(); return true; }
  if (wlState) { wlClose(); return true; }
  if (mc) { mcClose(); return true; }
  const dlgs = document.querySelectorAll('dialog[open]');
  if (dlgs.length) {
    const d = dlgs[dlgs.length - 1], ev = new Event('cancel', { cancelable: true });
    d.dispatchEvent(ev);
    if (!ev.defaultPrevented && d.open) d.close();
    return true;
  }
  if (visPart.isOpen()) { visPart.close(true); return true; }
  if (find.open) { closeFind(); return true; }
  if (app.classList.contains('sb-open')) { closeDrawer(); return true; }
  if (focusOn) { setFocus(false); return true; }
  if (selecting) { setSelecting(false); return true; }
  return false;
};
document.addEventListener('keydown', e => {
  // Shift+Alt+F in the editor is handled there; elsewhere (preview, sidebar) it formats without switching view.
  if (!e.ctrlKey && !e.metaKey && e.altKey && e.shiftKey && e.code === 'KeyF' && !e.defaultPrevented && !isTyping(e.target) && !document.querySelector('dialog[open]')) {
    e.preventDefault(); closeMenu(); formatAnywhere(); return;
  }
  if (e.key === 'F5' && e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey && active && !pres && !document.querySelector('dialog[open]') && !(isTyping(e.target) && !hasDoc(e.target))) {
    e.preventDefault(); closeMenu(); presentHere(); return;
  }
  if (e.key === 'F2' && !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey && !document.querySelector('dialog[open]') && !(isTyping(e.target) && !hasDoc(e.target))) {
    const row = document.activeElement && docList.contains(document.activeElement) && document.activeElement.closest('.doc:not(.trashed), .folder');
    if (row && row.dataset.fid) { e.preventDefault(); renameFolder(row.dataset.fid); return; }
    const id = row ? row.dataset.id : active && active.id;
    if (id) { e.preventDefault(); closeMenu(); renameDoc(id); return; }
  }
  // Tabs: close Alt+W (⌃W), reopen Alt+Shift+T (⌃⇧T), next / previous Ctrl+Alt+→ / ← (⌃⌥→ / ←).
  // (The browser keeps Ctrl+W, Ctrl+T and Ctrl+Tab.)
  const tabMod = isMac ? e.ctrlKey && !e.metaKey && !e.altKey : e.altKey && !e.ctrlKey && !e.metaKey;
  if (tabMod && !pres && !document.querySelector('dialog[open]')) {
    if (!e.shiftKey && e.code === 'KeyW') { e.preventDefault(); closeMenu(); if (active) closeTab(active.id); return; }
    if (e.shiftKey && e.code === 'KeyT') { e.preventDefault(); closeMenu(); reopenTab(); return; }
  }
  if (e.ctrlKey && e.altKey && !e.metaKey && !e.shiftKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight') && !pres && !document.querySelector('dialog[open]')) {
    e.preventDefault(); closeMenu(); stepTab(e.key === 'ArrowLeft' ? -1 : 1); return;
  }
  const mod = (e.metaKey || e.ctrlKey) && !altGr(e, isMac);
  if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 's') { e.preventDefault(); if (active) { leave(); saveDocsNow(); toast('Saved'); } return; }
  // Quick switcher replaces the browser's Print (still in the ⋯ menu); with Shift it opens on commands.
  if (mod && !e.altKey && e.code === 'KeyP') { e.preventDefault(); if (qsDlg.open) qsDlg.close(); else openSwitcher(e.shiftKey ? '>' : ''); return; }
  if (mod && e.altKey && !e.shiftKey && keyOf(e) === 'n') { e.preventDefault(); newDoc(); return; }
  if (mod && e.altKey && !e.shiftKey && keyOf(e) === 'm') { e.preventDefault(); if (!document.querySelector('dialog[open]') && !pres) commentHere(); return; }
  if (mod && e.altKey && !e.shiftKey && keyOf(e) === 'g') { e.preventDefault(); if (!document.querySelector('dialog[open]')) openGraph(); return; }
  if (mod && e.altKey && !e.shiftKey && keyOf(e) === 'd') { e.preventDefault(); if (!document.querySelector('dialog[open]')) openToday(); return; }
  // Find: mod+F; replace: mod+H (Windows/Linux) or mod+Alt+F (everywhere; Cmd+H hides apps on macOS).
  if (mod && !e.shiftKey && ((!e.altKey && e.key.toLowerCase() === 'f') || (e.altKey && keyOf(e) === 'f') || (!isMac && !e.altKey && e.key.toLowerCase() === 'h'))) {
    if (openFind(e.altKey || e.key.toLowerCase() === 'h')) e.preventDefault();
    return;
  }
  if (find.open && (e.key === 'F3' || (mod && !e.altKey && e.key.toLowerCase() === 'g'))) { e.preventDefault(); stepFind(e.shiftKey ? -1 : 1); return; }
  if (mod && e.altKey && !e.shiftKey && keyOf(e) === 'p') {
    e.preventDefault();
    if (!active) return;
    if (focusOn) { focusToggleView(); return; }
    if (effView() === 'preview') {
      setView(narrowMQ.matches ? settings.lastMobileView || 'edit' : (settings.lastView || 'split'));
      if (backToChanges && !narrowMQ.matches) setChanges(true);
      if (backToComments && !narrowMQ.matches) setComments(true);
      backToChanges = backToComments = false;
    } else {
      backToChanges = changesOn; backToComments = commentsOn;
      if (narrowMQ.matches) settings.lastMobileView = effView(); else settings.lastView = effView();
      setView('preview');
    }
    return;
  }
  if (e.key === '/' && !mod && !e.altKey && !isTyping(e.target) && !document.querySelector('dialog[open]')) {
    e.preventDefault();
    if (narrowMQ.matches) openDrawer(); else if (!settings.sidebar) { settings.sidebar = true; saveSettings(); applySidebar(); }
    search.focus(); search.select();
    return;
  }
  if (mod && e.shiftKey && !e.altKey && e.code === 'KeyF') { e.preventDefault(); setFocus(!focusOn); return; }
  if (mod && e.shiftKey && !e.altKey && e.code === 'KeyC' && active && !document.querySelector('dialog[open]')) { e.preventDefault(); copyRich(); return; }
  if (e.key === 'Escape' && focusOn && !e.defaultPrevented && !menuEl && !find.open && !document.querySelector('dialog[open]')) { setFocus(false); return; }
  if (e.key === 'Escape' && selecting && !menuEl && !document.querySelector('dialog[open]') && !isTyping(e.target)) { setSelecting(false); return; }
  if (e.key === 'Escape' && app.classList.contains('sb-open') && !menuEl) closeDrawer();
});

// Drag & drop files to import
let dragDepth = 0;
const dropzone = $('#dropzone');
const hasFiles = e => Array.from((e.dataTransfer && e.dataTransfer.types) || []).includes('Files');
window.addEventListener('dragenter', e => { if (!hasFiles(e)) return; e.preventDefault(); dragDepth++; dropzone.classList.add('show'); });
window.addEventListener('dragover', e => { if (hasFiles(e)) e.preventDefault(); });
window.addEventListener('dragleave', e => { if (!hasFiles(e)) return; dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) dropzone.classList.remove('show'); });
window.addEventListener('drop', e => {
  if (!hasFiles(e)) return;
  e.preventDefault(); dragDepth = 0; dropzone.classList.remove('show');
  const files = Array.from(e.dataTransfer.files);
  const imgs = active ? files.filter(f => /^image\//.test(f.type)) : [];
  if (imgs.length) insertImages(imgs);
  const rest = files.filter(f => !imgs.includes(f));
  if (rest.length) importFiles(rest);
});

// Keep data safe when leaving, and pick up edits made in another tab.
const leave = () => { flushSave(); comments.keep(); flushSave(); };      // (comments say which words they are about by now)
window.addEventListener('beforeunload', e => { leave(); if (comments.unsent()) e.preventDefault(); });   // the earlier it is on its way, the better
window.addEventListener('pagehide', () => { leave(); histFlush(); });
window.addEventListener('docs-editor:over', () => { flushSave(); histFlush(); });   // logged out: kept in this browser at once
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') { leave(); histFlush(); } });
window.addEventListener('beforeprint', () => { if (active) renderPreview(); });
window.addEventListener('storage', e => {
  if (FS) return;                     // a folder workspace follows the disk instead
  if (e.key === K_FOLDERS) {
    const remote = (readJSON(K_FOLDERS, []) || []).map(normFolder).filter(Boolean);
    const local = new Map(folders.map(f => [f.id, f])), remoteIds = new Set(remote.map(f => f.id));
    let keepLocal = false;
    folders = remote.map(r => { const l = local.get(r.id); if (l && folderStamp(l) > folderStamp(r)) { keepLocal = true; return l; } return r; });
    for (const l of local.values()) if (!remoteIds.has(l.id) && !storedFolderIds.has(l.id)) { folders.push(l); keepLocal = true; }
    storedFolderIds = remoteIds;
    if (keepLocal) saveFolders();
    renderList(); renderHeader();
    return;
  }
  if (e.key !== K_DOCS) return;
  // Merge per document instead of letting either tab overwrite the other's whole list:
  // the newer copy of each doc wins, docs created here since the last save are kept,
  // and docs that disappeared from storage were deleted in the other tab.
  const remote = (readJSON(K_DOCS, []) || []).map(normDoc).filter(Boolean);
  const local = new Map(docs.map(d => [d.id, d])), remoteIds = new Set(remote.map(d => d.id));
  let keepLocal = false;
  docs = remote.map(r => { const l = local.get(r.id); if (l && stampOf(l) > stampOf(r)) { keepLocal = true; return l; } return r; });
  for (const l of local.values()) if (!remoteIds.has(l.id) && !storedIds.has(l.id)) { docs.push(l); keepLocal = true; }
  storedIds = remoteIds;
  if (keepLocal) scheduleSave();
  const same = active && docs.find(d => d.id === active.id && !d.deleted);
  if (same) {
    const changed = same.content !== unfoldText(editor.value);
    active = same;
    if (changed) { const s = editor.selectionStart; editor.value = same.content; editor.setSelectionRange(s, s); titleBase = titleFull(same); renderEditorHL(); renderPreview(); }
    renderList(); renderHeader();
  } else if (active) tabGone();
  else renderList();
});

narrowMQ.addEventListener('change', () => { closeDrawer(); keepVisual(); applyView(); mfUpdate(); });
darkMQ.addEventListener('change', applyTheme);
setInterval(() => { if (document.visibilityState === 'visible') { purgeExpired(); renderHeader(); if (settings.sideTab === 'docs' && !search.value) renderList(); } }, 60000);

/* =====================================================================
   Folder workspaces (File System Access API: Chromium on desktop).
   Besides browser storage, documents can live in a folder on disk: every .md file is a
   document and every subfolder a folder. The in-memory model (docs, folders) is the same
   in both; in a folder, saveDocsNow() / saveFolders() hand over to fsSync(), which brings
   the disk in line with the model (create, move, write, delete), and fsScan() brings the
   model in line with the disk (on open, on focus and every FS_POLL ms), so changes made by
   other programs show up. Items carry _path (their place relative to the folder), _disk
   (the text last read or written) and _mtime. A document's file is named from its title
   when it is first written and keeps that name (d.file) until the document is renamed
   (applyRename(), which names it after the new title).
   Trash: .trash/ inside the folder. Pasted images: assets/ (relative links). Ids, pins,
   goals and trash dates are kept per workspace in localStorage (md-editor:ws:<id>), by path.
   ===================================================================== */
// Switching storage: only the standalone app (no server) has it, between browser storage (a folder
// kept in IndexedDB: backend.js's root) and folders on disk, where the browser can open them.
// A File from a folder on disk is a Blob; the server's (and browser storage's) files load on blob().
const fileBlob = f => (typeof f.blob === 'function' ? f.blob() : f);
const FS_OK = standalone && typeof window.showDirectoryPicker === 'function';
// The workspace that is always there: the user's working copy on the server, or browser storage.
const HOME_WS = { id: standalone ? 'browser' : 'repo', name: root.name, root };
const K_WS = 'md-editor:workspaces', FS_TRASH = '.trash', FS_ASSETS = 'assets', FS_POLL = 3000;
const wsMetaKey = id => 'md-editor:ws:' + id;
const wsSaved = () => { const v = readJSON(K_WS, null); return Array.isArray(v && v.list) ? v.list.filter(w => w && typeof w.id === 'string' && w.id) : []; };
const wsSetSaved = list => writeJSON(K_WS, { list });
const pDir = p => p.slice(0, Math.max(0, p.lastIndexOf('/')));
const pBase = p => p.slice(p.lastIndexOf('/') + 1);
const pJoin = (d, b) => (d ? d + '/' + b : b);
const pSplit = (b, isDir) => (isDir ? [b, ''] : /^(.*?)((?:\.[^.]*)?)$/.exec(b).slice(1));
// A name that works on every desktop file system (and in a Markdown link).
const fsSafe = (name, fallback) => String(name).replace(/[\\/:*?"<>|#\u0000-\u001f]+/g, ' ').replace(/\s+/g, ' ').trim()
  .replace(/^\.+/, '').slice(0, 80).replace(/[. ]+$/, '') || fallback;
const fsSlug = t => String(t).normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
  .replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-+|-+$/g, '').slice(0, 80).replace(/-+$/, '') || 'untitled';
const fsDocName = d => fsSlug(titleFull(d)) + '.md';
const isDocItem = x => 'content' in x;
const idFree = id => typeof id === 'string' && id && !docs.some(d => d.id === id) && !folders.some(f => f.id === id);

async function fsDir(path, create = false) {
  let h = FS.root;
  for (const part of path ? path.split('/') : []) h = await h.getDirectoryHandle(part, { create });
  return h;
}
const fsFile = async (path, create = false) => (await fsDir(pDir(path), create)).getFileHandle(pBase(path), { create });
async function fsExists(path) {
  let d;
  try { d = await fsDir(pDir(path)); } catch { return false; }
  try { await d.getFileHandle(pBase(path)); return true; } catch (e) { if (e.name === 'TypeMismatchError') return true; }
  try { await d.getDirectoryHandle(pBase(path)); return true; } catch { return false; }
}
// The first free spot for `base` in `dir`: "name.md", then "name 2.md", … (`own` may be kept).
async function fsFree(dir, base, own, isDir) {
  const [stem, ext] = pSplit(base, isDir);
  const taken = new Set([...folders, ...docs].filter(x => x._path).map(x => x._path.toLowerCase()));
  for (let n = 1; n < 1000; n++) {
    const p = pJoin(dir, n === 1 ? base : `${stem}-${n}${ext}`), low = p.toLowerCase();   // clashes: setup-2.md
    if (own && low === own.toLowerCase()) return p;
    if (!taken.has(low) && !(await fsExists(p))) return p;
  }
  throw new Error(`No free name for “${base}”`);
}
// Whether an item at `cur` is where it should be: in `dir`, named `base` or "base-N".
function fsFits(cur, dir, base, isDir) {
  if (!cur || pDir(cur) !== dir) return false;
  const b = pBase(cur);
  if (b === base) return true;
  const [stem, ext] = pSplit(base, isDir);
  return b.startsWith(stem + '-') && b.endsWith(ext) && /^-\d+$/.test(b.slice(stem.length, b.length - ext.length));
}
async function fsWrite(path, data) {
  const fh = await fsFile(path, true), w = await fh.createWritable();
  await w.write(data);
  await w.close();
  return (await fh.getFile()).lastModified;
}
async function fsCopy(src, destDir, name) {
  if (src.kind === 'file') {
    const w = await (await destDir.getFileHandle(name, { create: true })).createWritable();
    await w.write(await src.getFile()); await w.close();
    return;
  }
  const d = await destDir.getDirectoryHandle(name, { create: true });
  for await (const [n, c] of src.entries()) await fsCopy(c, d, n);
}
async function fsMove(from, to, isDir) {
  const src = isDir ? await fsDir(from) : await fsFile(from), dest = await fsDir(pDir(to), true);
  if (typeof src.move === 'function') {
    try { await src.move(dest, pBase(to)); return; } catch (e) { if (e.name === 'NotFoundError') throw e; }
  }
  await fsCopy(src, dest, pBase(to));                       // no native move here: copy, then remove
  await (await fsDir(pDir(from))).removeEntry(pBase(from), { recursive: true });
}
async function fsRemove(path) {
  try { await (await fsDir(pDir(path))).removeEntry(pBase(path), { recursive: true }); }
  catch (e) { if (e.name !== 'NotFoundError') throw e; }
}
// A page is as it was read in one branch (`_work`), and another may be open by now (enterWork() in fsScan()). Until it is read
// again, what is typed in it is for the one it was read in: it is kept for that one (backend.js), and never written here.
const elsewhere = d => d._work !== undefined && !!FS && FS.id === HOME_WS.id && d._work !== workNow();
const fsOut = d => (d._crlf ? d.content.replace(/\n/g, '\r\n') : d.content);
function fsKeep(d) {
  if (d === active && effView() === 'visual' && !edComposing) { visPart.flush(); vis.flush(); }
  if (d.content === d._disk) return null;
  d._disk = d.content;                                                   // (the page shows it until it is read again)
  return keep(d._path, fsOut(d), d._work);
}
// The same for a page that was begun a moment ago: under the name it would have been saved with.
function fsPlace(d) {
  const dirOf = id => { const f = id && folderById(id); return f ? f._path || pJoin(dirOf(parentOf(f)), fsSafe(f.name, 'Folder')) : ''; };
  const dir = dirOf(folderOf(d)), [stem, ext] = pSplit(d.file || fsDocName(d), false), taken = new Set(docs.filter(x => x._path).map(x => x._path.toLowerCase()));
  let n = 1, p;
  do p = pJoin(dir, n === 1 ? stem + ext : `${stem}-${n}${ext}`); while (taken.has(p.toLowerCase()) && n++ < 1000);
  d._path = p; d.file = pBase(p); d._work = workNow();
}
// Everything below a folder that moved moves with it.
function fsRebase(from, to) {
  const pre = from + '/';
  for (const x of [...folders, ...docs]) if (x._path && x._path.startsWith(pre)) x._path = to + '/' + x._path.slice(pre.length);
}

/* ---------- Model -> disk ---------- */
let fsNow = false;   // the next time also a new page that is still being typed
let fsQueue = Promise.resolve(), fsQueued = false, fsRetry = 0, fsErrShown = false;
// Nothing is written before the editor has started, which waits as long as another branch is open to read.
const written = () => (document.documentElement.dataset.ready ? fsQueue : null);
function fsRun(fn) { const p = fsQueue.then(fn).catch(fsFail); fsQueue = p; return p; }
function fsFail(e) {
  setSaveState('error');
  if (fsErrShown || !FS) return;
  fsErrShown = true;
  if (e && e.name === 'NotAllowedError') toast(`No permission to save in “${FS.name}”.`, { label: 'Allow', fn: fsReconnect });
  else toast(`Could not save to the folder: ${(e && e.message) || e}`);
}
function fsSchedule() {
  if (!FS || !FS.ready) return;
  setSaveState('pending');
  if (fsQueued) return;
  fsQueued = true;
  fsRun(async () => { fsQueued = false; await fsSync(); });
}
async function fsSync() {
  const ws = FS, now = fsNow;
  if (!ws || !ws.ready) return;
  fsNow = false;
  // Folders, parents first. A trashed folder goes to .trash/, the folders trashed with it stay inside it.
  const done = new Set();
  const placeFolder = async (f, seen) => {
    if (done.has(f.id) || seen.has(f.id)) return;
    seen.add(f.id);
    let dir = '';
    if (f.deleted && !f.trashedWith) dir = FS_TRASH;
    else {
      const p = f.deleted ? folderById(f.parent) : folderById(parentOf(f));
      if (p && (!f.deleted || p.deleted)) { await placeFolder(p, seen); dir = p._path || (f.deleted ? FS_TRASH : ''); }
      else if (f.deleted) dir = FS_TRASH;
    }
    const base = fsSafe(f.name, 'Folder');
    if (!fsFits(f._path, dir, base, true)) {
      const to = await fsFree(dir, base, f._path, true);
      if (f._path) { await fsMove(f._path, to, true); fsRebase(f._path, to); }
      else await fsDir(to, true);
      f._path = to;
    }
    done.add(f.id);
  };
  for (const f of [...folders]) { if (ws !== FS) return; await placeFolder(f, new Set()); }
  // Documents. A new one is written once it has text, and named from its title once that is typed.
  let wait = false;
  for (const d of [...docs]) {
    if (ws !== FS) return;
    if (elsewhere(d)) { await fsKeep(d); continue; }
    let dir = '';
    if (d.deleted && !d.trashedWith) dir = FS_TRASH;
    else {
      const f = d.deleted ? folderById(d.folder) : folderById(folderOf(d));
      dir = f && f._path && (!d.deleted || f.deleted) ? f._path : d.deleted ? FS_TRASH : '';
    }
    if (!d._path) {
      if (!d.content.trim()) continue;
      if (d === active && !now && Date.now() - d.updated < 3000) { wait = true; continue; }
      if (!d.file) d.file = fsDocName(d);
    }
    const base = d.file || pBase(d._path);
    if (!fsFits(d._path, dir, base, false)) {
      const to = await fsFree(dir, base, d._path, false);
      if (d._path) await fsMove(d._path, to, false);
      d._path = to; d.file = pBase(to);
    }
    if (d.content === d._disk) continue;
    const text = d.content;
    try { d._mtime = await fsWrite(d._path, fsOut(d)); d._disk = text; d._work = workNow(); }
    catch (e) {
      if (typeof e.theirs !== 'string') throw e;
      await fsTyped(d);
      if (typeof e.base === 'string') d._disk = lf(e.base);
      fsTogether(d, lf(e.theirs));                                       // it changed there meanwhile: both, in the next round
      fsSchedule();
    }
  }
  // Items deleted for good: remove what they left on disk (unless something else lives there now).
  const live = new Map([...folders, ...docs].filter(x => x._path).map(x => [x.id, x._path]));
  const used = new Set();                                   // every live path and the folders above it
  for (const q of live.values()) for (let k = q; k && !used.has(k); k = pDir(k)) used.add(k);
  for (const [id, p] of ws.onDisk) {
    if (live.has(id) || used.has(p)) continue;
    await fsRemove(p);
  }
  ws.onDisk = live;
  fsSaveMeta();
  fsErrShown = false;
  clearTimeout(fsRetry);
  if (wait) fsRetry = setTimeout(fsSchedule, 1500);
  setSaveState(wait ? 'pending' : 'saved');
  if (active) renderHeader();
}
function fsSaveMeta() {
  if (!FS) return;
  const items = {};
  for (const f of folders) if (f._path) items[f._path] = { id: f.id, created: f.created, deletedAt: f.deleted ? f.deletedAt : undefined, parent: f.deleted && !f.trashedWith ? f.parent : undefined,
    pinned: f.pinned || undefined, pinnedAt: f.pinnedAt || undefined, pinRank: f.pinRank || undefined };
  for (const d of docs) if (d._path) items[d._path] = { id: d.id, created: d.created, pinned: d.pinned || undefined, pinnedAt: d.pinnedAt || undefined, pinRank: d.pinRank || undefined,
    goal: d.goal || undefined, goalAt: d.goalAt || undefined, deletedAt: d.deleted ? d.deletedAt : undefined, folder: d.deleted && !d.trashedWith ? d.folder : undefined };
  // Pages that are only in the branch that isn't open now keep their id, pin and word goal until it is again: `at` says
  // which one that is, `left` since when. (Another's draft is forgotten after a while, your own work never.)
  const was = readJSON(wsMetaKey(FS.id), {}) || {}, here = histWork(), now = Date.now();
  let away = false;
  for (const [p, it] of Object.entries(was.items || {})) {
    const at = it.at ?? was.work ?? '', left = it.left || now;
    if (items[p] || at === here || (at && now - left > 30 * 864e5)) continue;
    items[p] = { ...it, at, left }; away = true;
  }
  // Images in browser storage that these files use, so imageGC() keeps them.
  const imgs = [...new Set([...docs.flatMap(imageIdsOf), ...(away && Array.isArray(was.imgs) ? was.imgs : [])])];
  writeJSON(wsMetaKey(FS.id), { items, imgs, ...(here ? { work: here } : {}) });
}

/* ---------- Disk -> model ---------- */
// Runs fn over items with at most `n` at a time: each file access is a round trip to the browser,
// so a folder of hundreds of files is read far faster in parallel than one file after another.
async function fsLimit(items, n, fn) {
  const out = new Array(items.length);
  let next = 0;
  const run = async () => { while (next < items.length) { const i = next++; out[i] = await fn(items[i], i); } };
  await Promise.all(Array.from({ length: Math.min(n, items.length) }, run));
  return out;
}
const FS_PAR = 32;
// Whether a path is one the workspace reads: not hidden (except .trash/), not node_modules or the top-level assets/.
const fsSkipDir = (name, p) => name === 'node_modules' || (name[0] === '.' && p !== FS_TRASH) || p === FS_ASSETS;
const fsIsDoc = name => /\.md$/i.test(name) && name[0] !== '.';
async function fsWalk(root) {
  const out = new Map(), files = [];
  const walk = async (h, path, depth) => {
    const dirs = [];
    for await (const [name, c] of h.entries()) {
      const p = pJoin(path, name);
      if (c.kind === 'directory') {
        if (fsSkipDir(name, p) || depth > 24) continue;
        out.set(p, { dir: true });
        dirs.push([c, p]);
      } else if (fsIsDoc(name)) { out.set(p, null); files.push([c, p]); }
    }
    await Promise.all(dirs.map(([c, p]) => walk(c, p, depth + 1)));
  };
  await walk(root, '', 0);
  await fsLimit(files, FS_PAR, async ([c, p]) => { const file = await c.getFile(); out.set(p, { dir: false, file, mtime: file.lastModified }); });
  return out;
}
// A page's text as the editor has it, with \n only; `crlf`: every line of the file ends as Windows
// does, and it is written that way again, so that a small edit stays a small change.
const lf = t => t.replace(/\r\n?/g, '\n');
const fsText = async file => { const t = await file.text(); return { text: t.replace(/\r\n?/g, '\n'), crlf: t.includes('\r\n') && !/(?:^|[^\r])\n|\r(?!\n)/.test(t) }; };
async function fsScan(initial) {
  const ws = FS;
  if (!ws || !ws.ready) return;
  const disk = await fsWalk(ws.root);
  if (ws !== FS) return;
  // Another branch is open now: what was typed and not saved yet is kept for the one it was typed in, a page begun a moment
  // ago too. All of this at once: what is typed from here on belongs to the page as it was read (elsewhere()).
  let keeps = [], went = false, back = null;
  if (workChanges()) {
    if (active) await fsTyped(active);
    if (ws !== FS) return;
    went = true;
    histFlush();
    for (const d of docs) {
      if (!d._path) { if (!d.content.trim() || d.deleted) continue; fsPlace(d); }
      if (d._work === undefined) d._work = workNow();
      keeps.push(fsKeep(d));
    }
    if (!workNow()) tabsLeave();
    // Those with something kept, for the one or for the other, are read again whatever their time is.
    const held = () => { for (const d of docs) if (d._path && waiting(d._path)) d._mtime = undefined; };
    held(); enterWork(); held();
    for (const d of docs) { const e = disk.get(d._path); if (e && !e.dir && e.mtime === d._mtime) d._work = workNow(); }      // (the same in both)
    await Promise.all(keeps);
    keeps = [];
    if (ws !== FS) return;
    back = tabsBack();
  } else enterWork();
  const meta = (readJSON(wsMetaKey(ws.id), {}) || {}).items || {};
  const byPath = new Map([...folders, ...docs].filter(x => x._path).map(x => [x._path, x]));
  let changed = false, activeGone = false;
  // Gone: known items whose path is not there any more (deleted, or moved by another program).
  const goneDocs = [];
  for (const [p, x] of byPath) {
    const e = disk.get(p);
    if (e && e.dir === !isDocItem(x)) continue;
    byPath.delete(p); ws.onDisk.delete(x.id); if (!isDocItem(x) || !elsewhere(x)) x._path = undefined; changed = true;
    if (isDocItem(x)) goneDocs.push(x); else folders = folders.filter(f => f !== x);
  }
  // New: folders (parents first), then files. A file whose text matches a vanished one is that
  // document, moved or renamed elsewhere: it keeps its id (and so its history and pin).
  const fresh = [...disk.keys()].filter(p => !byPath.has(p) && p !== FS_TRASH).sort((a, b) => a.split('/').length - b.split('/').length || (a < b ? -1 : a > b ? 1 : 0));
  const trashTop = p => { const s = p.split('/'); return s[0] === FS_TRASH && s.length > 2 ? byPath.get(s[0] + '/' + s[1]) : null; };
  const now = Date.now();
  for (const p of fresh) {
    if (!disk.get(p).dir) continue;
    const m = meta[p] || {}, inTrash = p.startsWith(FS_TRASH + '/'), top = trashTop(p);
    const parent = inTrash && !top ? (typeof m.parent === 'string' ? m.parent : null) : (byPath.get(pDir(p)) || {}).id || null;
    const created = m.created || now;
    const f = { id: idFree(m.id) ? m.id : uid(), name: pBase(p), parent, created, updated: created, deleted: inTrash,
      deletedAt: inTrash ? m.deletedAt || now : 0, trashedWith: top ? top.id : null, pinned: !!m.pinned, pinnedAt: m.pinnedAt || 0, pinRank: m.pinRank || 0, _path: p };
    folders.push(f); byPath.set(p, f); changed = true;
  }
  const freshFiles = fresh.filter(p => !disk.get(p).dir);
  const texts = await fsLimit(freshFiles, FS_PAR, p => fsText(disk.get(p).file));
  if (ws !== FS) return;
  const ids = new Set([...docs, ...folders].map(x => x.id));   // idFree() per file is a scan of every document
  // A path that a document took while the texts were read is that document's: never add a second one.
  const claimed = new Set(docs.filter(d => d._path && !goneDocs.includes(d)).map(d => d._path));
  for (const [k, p] of freshFiles.entries()) {
    if (claimed.has(p)) continue;
    const e = disk.get(p), { text, crlf } = texts[k];
    const m = meta[p] || {}, inTrash = p.startsWith(FS_TRASH + '/'), top = trashTop(p);
    let d = goneDocs.find(g => g._disk === text && !elsewhere(g));
    if (d) goneDocs.splice(goneDocs.indexOf(d), 1);
    else {
      d = makeDoc(text, null);
      if (typeof m.id === 'string' && m.id && !ids.has(m.id)) d.id = m.id;
      ids.add(d.id);
      d.created = m.created || e.mtime; d.updated = e.mtime;
      d.pinned = !!m.pinned; d.pinnedAt = m.pinnedAt || 0; d.pinRank = m.pinRank || 0; d.goal = m.goal || 0; d.goalAt = m.goalAt || 0;
      docs.push(d);
    }
    d.deleted = inTrash; d.deletedAt = inTrash ? m.deletedAt || now : 0; d.trashedWith = top ? top.id : null;
    d.folder = inTrash && !top ? (typeof m.folder === 'string' ? m.folder : null) : (byPath.get(pDir(p)) || {}).id || null;
    d.file = pBase(p); d._path = p; d._disk = text; d._crlf = crlf; d._mtime = e.mtime; d._work = workNow();
    byPath.set(p, d); ws.onDisk.set(d.id, p); changed = true;
  }
  for (const f of folders) if (f._path) ws.onDisk.set(f.id, f._path);
  // Changed by another program: take the new text, unless this copy has edits not yet written.
  const edited = [];
  for (const [p, x] of byPath) {
    const e = disk.get(p);
    if (e && !e.dir && isDocItem(x) && e.mtime !== x._mtime) edited.push({ x, file: e.file, mtime: e.mtime });
  }
  if (await fsTakeChanges(ws, edited)) changed = true;
  if (ws !== FS) return;
  // (From here on at once: what is typed in a page that goes must not end up nowhere.)
  for (const g of goneDocs) {
    if (elsewhere(g)) { keeps.push(fsKeep(g)); g._path = undefined; }
    else if (g.content !== g._disk) { g._disk = undefined; continue; }  // unsaved edits: it is written again
    docs = docs.filter(x => x !== g);
    if (g === active) activeGone = true;
  }
  if (back) {
    tabs = [...new Set([...back.ids, ...tabs])].filter(tabDoc);
    if (tabDoc(back.preview)) tabPreview = back.preview;
  }
  if (initial || !(changed || back)) return;
  if (activeGone) {
    // (the page that comes up instead isn't the one that is being typed in)
    if (went && document.activeElement && document.activeElement.closest('.main')) document.activeElement.blur();
    if (back && tabDoc(back.active)) openDoc(back.active, { tab: 'keep' });
    else { tabGone(); const some = went && !active && sortedDocs()[0]; if (some) openDoc(some.id); }
  } else { if (back) tabsSave(); renderList(); renderHeader(); }
  await Promise.all(keeps);
}
// Takes over files another program changed ({x: document, file, mtime}); true if a document changed.
async function fsTakeChanges(ws, list) {
  const texts = await fsLimit(list, FS_PAR, c => fsText(c.file));
  if (ws !== FS) return false;
  let changed = false;
  for (const [k, { x, mtime }] of list.entries()) {
    const { text, crlf } = texts[k];
    if (text !== x._disk) await fsTyped(x);
    if (ws !== FS) return changed;
    if (elsewhere(x)) { const kept = fsKeep(x); x._work = workNow(); if (kept) await kept; if (ws !== FS) return changed; }
    x._mtime = mtime; x._crlf = crlf;
    if (text === x._disk || !docs.includes(x)) continue;
    if (x.content === x._disk) {
      x._disk = x.content = text; x.updated = mtime; changed = true;
      if (x === active) fsReloadEditor();
    } else { fsTogether(x, text); changed = true; fsSchedule(); }
  }
  return changed;
}
// A page that changed elsewhere (another window, somebody in the same draft, another program) while it was written here:
// with both, and with what was written here where that is the same part. Version history has the other one then.
// (fsTyped: first, with what is just being typed in it, and not in the middle of a word that is being composed)
let edComposing = null, edComposed = () => {};
editor.addEventListener('compositionstart', () => { edComposing ||= new Promise(r => { edComposed = r; }); });
editor.addEventListener('compositionend', () => { const done = edComposed; edComposing = null; setTimeout(done); });
async function fsTyped(x) {
  if (x !== active) return;
  if (edComposing) await Promise.race([edComposing, new Promise(r => setTimeout(r, 5000))]);
  if (x === active && effView() === 'visual') { visPart.flush(); vis.flush(); }
}
function fsTogether(x, theirs) {
  const { text, clash } = mergePage(x._disk ?? '', x.content, theirs);
  x._disk = theirs;
  if (clash) {
    snapshot(x.id, theirs, 'disk');
    toast(`“${titleOf(x)}” was changed elsewhere too, in the same place. Yours is kept; the other is in Version history.`, { label: 'Use the other', fn: () => fsUseText(x, theirs) });
  }
  if (text === x.content) return;
  x.content = text; x.updated = Date.now();
  if (x === active) fsReloadEditor();
}
function fsReloadEditor() {
  const at = follower(editor.value, active.content), s = at(editor.selectionStart), e = at(editor.selectionEnd);      // (the caret stays at the text it is in)
  editor.value = active.content;
  editor.setSelectionRange(s, e);
  titleBase = titleFull(active);
  renderEditorHL(); renderPreview();
}
function fsUseText(d, text) {
  if (!docs.includes(d)) return;
  if (d === active && effView() !== 'preview') { edit(0, editor.value.length, text, 0, 0); return; }
  d.content = text; d.updated = Date.now();
  if (d === active) fsReloadEditor();
  saveDocsNow(); renderList();
}
/* Noticing changes made by other programs. Where the browser has FileSystemObserver, the folder is
   watched: a changed document is read again by itself (fsCheckFiles()), and anything else (files or
   folders added, removed or moved) runs one full scan. The full scan then only runs every
   FS_POLL_WATCHED ms as a safety net. Without an observer the folder is scanned every FS_POLL ms, or
   less often when a scan is slow (FS_POLL_SLOW times its duration), so a big folder on a slow disk
   never keeps the queue busy and saves waiting. Our own writes come back as records too: a document
   whose file still has the mtime we wrote is skipped without reading it. */
const FS_POLL_WATCHED = 30000, FS_POLL_KNOWN = 600000, FS_POLL_SLOW = 5;
let fsScanFrom = 0, fsScanAt = 0, fsScanMs = 0, fsScanning = false;
async function fsScanTimed(initial) {
  if (fsScanning) return;
  fsScanning = true;
  const t = performance.now(), from = filesMark();
  try { await fsScan(initial); fsScanFrom = from; }
  finally { fsScanning = false; fsScanMs = performance.now() - t; fsScanAt = Date.now(); }
  if (!initial && FS && FS.ready) fsImgRefresh(!FS.observer);     // pictures are not watched without an observer
}
function fsScanDue() {
  if (!FS || !FS.ready || fsScanning) return false;
  if (docs.some(elsewhere)) return Date.now() - fsScanAt >= FS_POLL;     // (going over to another branch was interrupted)
  // On the server, its event stream says when the files change (another page, an update): while it is
  // heard, and nothing changed since the last scan began, there is next to nothing to look for. The
  // full scan is the safety net, as with an observer.
  const every = filesKnown(fsScanFrom) ? FS_POLL_KNOWN : FS.observer || !standalone ? FS_POLL_WATCHED : Math.max(FS_POLL, fsScanMs * FS_POLL_SLOW);
  return Date.now() - fsScanAt >= every;
}
setInterval(() => { if (document.visibilityState === 'visible' && !fsQueued && fsScanDue()) fsRun(() => fsScanTimed(false)); }, 1000);
window.addEventListener('focus', () => { if (FS && FS.ready && !FS.observer && !fsScanning && Date.now() - fsScanAt >= FS_POLL) fsRun(() => fsScanTimed(false)); });

let fsWatchFull = false, fsWatchPaths = new Set(), fsWatchTimer = 0;
function fsUnwatch() {
  clearTimeout(fsWatchTimer); fsWatchFull = false; fsWatchPaths.clear();
  if (FS && FS.observer) { try { FS.observer.disconnect(); } catch {} FS.observer = null; }
}
function fsWatch() {
  if (!FS || !FS.ready || typeof window.FileSystemObserver !== 'function') return;
  const ws = FS;
  let o;
  try { o = new FileSystemObserver(records => fsOnRecords(ws, records)); } catch { return; }
  o.observe(ws.root, { recursive: true }).then(() => { if (FS === ws && ws.ready) ws.observer = o; else o.disconnect(); }, () => {});
}
function fsOnRecords(ws, records) {
  if (ws !== FS || !ws.ready) return;
  const known = p => [...docs, ...folders].some(x => x._path === p);
  for (const r of records) {
    const parts = r.relativePathComponents || [], p = parts.join('/');
    if (r.type === 'errored' || r.type === 'unknown') { fsWatchFull = true; continue; }
    if (MD.isImgName(parts[parts.length - 1] || '') && !parts.some(n => n[0] === '.' || n === 'node_modules')) { fsImgIdx = null; fsImgRefresh(true); continue; }   // a picture: the preview's copy
    // Paths the workspace never reads (hidden folders, assets/, images, the browser's .crswap files).
    if (parts.some((n, i) => fsSkipDir(n, parts.slice(0, i + 1).join('/')) && i < parts.length - 1)) continue;
    const name = parts[parts.length - 1] || '', isDir = r.changedHandle ? r.changedHandle.kind === 'directory' : !fsIsDoc(name) && known(p);
    if (!isDir && !fsIsDoc(name)) continue;
    if (isDir && fsSkipDir(name, p)) continue;
    if (r.type === 'modified' && !isDir) fsWatchPaths.add(p); else fsWatchFull = true;
  }
  if (!fsWatchFull && !fsWatchPaths.size) return;
  clearTimeout(fsWatchTimer);
  fsWatchTimer = setTimeout(() => {
    const full = fsWatchFull, paths = [...fsWatchPaths];
    fsWatchFull = false; fsWatchPaths.clear();
    if (ws !== FS) return;
    fsRun(() => (full ? fsScanTimed(false) : fsCheckFiles(ws, paths)));
  }, 250);
}
// Reads the given documents again if their files changed (a watcher's "modified" records).
async function fsCheckFiles(ws, paths) {
  if (ws !== FS || !ws.ready) return;
  const byPath = new Map(docs.filter(d => d._path).map(d => [d._path, d]));
  if (paths.some(p => !byPath.has(p))) return fsScanTimed(false);        // not one of ours (yet): look at everything
  const got = await fsLimit(paths, FS_PAR, async p => { try { const file = await (await fsFile(p)).getFile(); return { x: byPath.get(p), file, mtime: file.lastModified }; } catch { return null; } });
  if (ws !== FS) return;
  if (got.includes(null) || workChanges()) return fsScanTimed(false);    // gone again, or another branch: a full scan sorts it out
  if (await fsTakeChanges(ws, got.filter(c => c.mtime !== c.x._mtime))) { renderList(); renderHeader(); }
}

/* ---------- Pictures in the folder ----------
   A picture link is looked for, in order: relative to the document ("/…" from the folder's top), from
   the folder's top, in assets/, then among the folder's pictures in any letter case and, for a link
   that names a file that is not there (![[x.png]], a document moved away from its pictures), by the
   end of its path, the one nearest to the document first. A miss is never remembered: the preview
   tries again when a picture changes, after scans and when the window gets focus. */
const fsImgUrls = new Map();     // resolved link -> {url, path, mod, size}, for this workspace
function fsResolvePath(rel, doc, top = false) {
  let r = rel.split(/[?#]/)[0];
  try { r = decodeURIComponent(r); } catch {}
  const f = doc && !doc._path && folderOf(doc) && folderById(folderOf(doc));
  const parts = [];
  const from = top || r.startsWith('/') ? '' : doc && doc._path ? pDir(doc._path) : f && f._path ? f._path : '';
  for (const s of pJoin(from, r).split('/')) {
    if (!s || s === '.') continue;
    if (s === '..') { if (!parts.length) return null; parts.pop(); } else parts.push(s);
  }
  return parts.join('/') || null;
}
const fsDocDir = doc => {
  const f = doc && !doc._path && folderOf(doc) && folderById(folderOf(doc));
  return doc && doc._path ? pDir(doc._path) : f && f._path ? f._path : '';
};
// Every picture file in the folder (not hidden folders or node_modules), by lower-case path; rebuilt when older than 3 s and asked for fresh.
let fsImgIdx = null;
function fsImgIndex(fresh) {
  const ws = FS;
  if (fsImgIdx && (fsImgIdx.ws !== ws || (fresh && fsImgIdx.done && Date.now() - fsImgIdx.at > 3000))) fsImgIdx = null;
  if (!fsImgIdx) {
    const idx = fsImgIdx = { ws, at: Date.now(), done: false, paths: new Map() };
    idx.ready = (async () => {
      const walk = async (h, path, depth) => {
        const dirs = [];
        for await (const [name, c] of h.entries()) {
          const p = pJoin(path, name);
          if (c.kind === 'directory') { if (name !== 'node_modules' && name[0] !== '.' && depth < 24) dirs.push(walk(c, p, depth + 1)); }
          else if (MD.isImgName(name)) idx.paths.set(p.toLowerCase(), p);
        }
        await Promise.all(dirs);
      };
      try { await walk(ws.root, '', 0); } catch {}
      idx.done = true; idx.at = Date.now();
      return idx;
    })();
  }
  return fsImgIdx.ready;
}
async function fsImgFile(rel, doc) {
  if (!FS || !FS.ready) return null;
  let r = rel.split(/[?#]/)[0];
  try { r = decodeURIComponent(r); } catch {}
  const name = pBase(r);
  const tries = [...new Set([fsResolvePath(rel, doc), fsResolvePath(rel, doc, true), name && pJoin(FS_ASSETS, name)].filter(Boolean))];
  const get = async q => { try { return { path: q, file: await (await fsFile(q)).getFile() }; } catch { return null; } };
  for (const q of tries) { const x = await get(q); if (x) return x; }
  if (!name) return null;
  const ws = FS, idx = await fsImgIndex(true);
  if (ws !== FS) return null;
  for (const q of tries) { const p = idx.paths.get(q.toLowerCase()); if (p) { const x = await get(p); if (x) return x; } }
  const tail = r.split('/').filter(s => s && s !== '.' && s !== '..').join('/').toLowerCase();
  const dir = fsDocDir(doc).split('/').filter(Boolean);
  const near = p => { const d = p.split('/'); let k = 0; while (k < dir.length && k < d.length - 1 && d[k] === dir[k]) k++; return k; };
  const found = [...idx.paths].filter(([k]) => k === tail || k.endsWith('/' + tail)).map(([, p]) => p)
    .sort((a, b) => near(b) - near(a) || a.split('/').length - b.split('/').length || (a < b ? -1 : 1));
  for (const p of found) { const x = await get(p); if (x) return x; }
  return null;
}
// An object URL for a picture link, kept while the file is unchanged.
async function fsImgUrl(rel, doc) {
  const r = await fsImgFile(rel, doc);
  if (!r) return null;
  const k = (fsResolvePath(rel, doc) || rel) + '\n' + r.path, c = fsImgUrls.get(k);
  if (c && c.mod === r.file.lastModified && c.size === r.file.size) return c.url;
  const url = URL.createObjectURL(await fileBlob(r.file));
  fsImgUrls.set(k, { url, mod: r.file.lastModified, size: r.file.size });
  return url;
}
// Shows pictures that were missing, and changed ones when `all` (a watcher saw a picture change).
let fsImgTimer = 0, fsImgAll = false;
function fsImgRefresh(all) {
  fsImgAll = fsImgAll || !!all;
  clearTimeout(fsImgTimer);
  fsImgTimer = setTimeout(() => {
    const sel = fsImgAll ? 'img[data-rel]' : 'img.missing-img[data-rel]';
    fsImgAll = false;
    if (!FS || !FS.ready || !active || !preview.querySelector(sel)) return;
    resolveImages(preview, active, sel);
  }, 300);
}
window.addEventListener('focus', () => fsImgRefresh(true));
async function fsStoreImage(file, doc) {
  if (!FS || !FS.ready) throw new Error('The folder is not open');
  const { blob } = await prepareImage(file);
  const ext = IMG_EXT[blob.type] || (/\.(\w{1,5})$/.exec(file.name || '') || [])[1] || 'png';
  let stem = fsSafe((file.name || '').replace(/\.[^.]+$/, ''), '').replace(/\s+/g, '-');
  if (!stem || /^image$/i.test(stem)) stem = 'image-' + new Date().toISOString().slice(0, 19).replace(/\D/g, '').replace(/^(\d{8})/, '$1-');
  // Beside the document: <its folder>/assets/<name>, linked as assets/<name>.
  const path = await fsFree(pJoin(docDir(doc), FS_ASSETS), `${stem}.${ext}`, null, false);
  await fsWrite(path, blob);
  return FS_ASSETS + '/' + linkPath(pBase(path));
}
// The repo folder a document is in (or will be written to).
function docDir(doc) {
  if (doc._path) return pDir(doc._path);
  const f = folderOf(doc) && folderById(folderOf(doc));
  return f && f._path ? f._path : '';
}
// A path for a Markdown link: segments escaped, so spaces and brackets don't end the link.
const linkPath = p => p.split('/').map(x => encodeURIComponent(x).replace(/[()]/g, c => '%' + c.charCodeAt(0).toString(16).toUpperCase())).join('/');
// The relative link from a folder to a repo path: guide/a.md from ops -> ../guide/a.md.
function relLink(fromDir, to) {
  const a = fromDir ? fromDir.split('/') : [], b = to.split('/');
  let i = 0;
  while (i < a.length && i < b.length - 1 && a[i] === b[i]) i++;
  return linkPath('../'.repeat(a.length - i) + b.slice(i).join('/'));
}
// The repo path a relative link in `doc` points to, or null (another site, or outside the repo).
function linkTarget(doc, href) {
  if (!href || /^[a-z][\w+.-]*:|^\/\//i.test(href) || href.startsWith('#')) return null;
  let t = href.split('#')[0].split('?')[0];
  try { t = decodeURIComponent(t); } catch { /* as written */ }
  const parts = [];
  for (const x of ((t.startsWith('/') ? '' : docDir(doc)) + '/' + t).split('/')) {
    if (!x || x === '.') continue;
    if (x === '..') { if (!parts.length) return null; parts.pop(); } else parts.push(x);
  }
  return parts.join('/');
}

/* ---------- Switching ---------- */
async function fsPermit(h, ask) {
  const o = { mode: 'readwrite' };
  try {
    if (!h.queryPermission || (await h.queryPermission(o)) === 'granted') return true;
    return !!ask && (await h.requestPermission(o)) === 'granted';
  } catch { return false; }
}
const wsKey = () => (FS ? FS.id : 'local');
function wsStash() {
  if (!settings.wsState || typeof settings.wsState !== 'object') settings.wsState = {};
  settings.wsState[wsKey()] = { activeId: active ? active.id : settings.activeId, collapsed: [...collapsed], recent: settings.recent || [], tabs: { ids: tabs.slice(), preview: tabPreview } };
}
function wsUnstash() {
  const s = (settings.wsState || {})[wsKey()] || {};
  settings.activeId = s.activeId || null;
  settings.recent = Array.isArray(s.recent) ? s.recent : [];
  settings.tabs = s.tabs || null;
  collapsed.clear();
  for (const id of Array.isArray(s.collapsed) ? s.collapsed : []) collapsed.add(id);
  settings.collapsed = [...collapsed];
}
// Load a workspace (null = browser storage) and open its last document.
// A later call (another folder, or the same one again: two Allow clicks) takes over while this one
// waits for its scan; this one then stops, or it would save the half-read folder's metadata (empty,
// losing ids and pins) and open a document in the other workspace.
let wsEntering = 0;
async function wsEnter(ws, restore) {
  const turn = ++wsEntering;
  fsUnwatch();
  active = null;
  tabs = []; tabPreview = null; tabHtml = null;      // tabsStart() opens this workspace's tabs (settings.tabs)
  fsImgUrls.forEach(c => URL.revokeObjectURL(c.url)); fsImgUrls.clear(); fsImgIdx = null;
  clearTimeout(fsRetry);
  if (ws) {
    FS = { id: ws.id, name: ws.name, root: ws.root, ready: true, onDisk: new Map() };
    docs = []; folders = [];
    // Never skipped, unlike the timed scans; but queued and marked as scanning like them, so the poll
    // timer (or a watcher) cannot start a second scan meanwhile that adds every file again.
    const scan = fsQueue.then(async () => {
      fsScanning = true;
      try { await fsScan(true); } finally { fsScanning = false; fsScanAt = Date.now(); }
    });
    fsQueue = scan.catch(() => {});
    try { await scan; }
    catch (e) {
      if (turn === wsEntering) { toast(`Could not read “${ws.name}”: ${e.message || e}`); showGate('loading'); $('#emptyTitle').textContent = 'Could not open the documents'; $('#emptyText').textContent = 'Reload the page to try again.'; }
      return;
    }
    if (turn !== wsEntering) return;
    if (ws) { fsSaveMeta(); fsWatch(); plainWarm(); }
  }
  if (!ws) {
    FS = null;
    docs = (readJSON(K_DOCS, []) || []).map(normDoc).filter(Boolean); storedIds = new Set(docs.map(d => d.id));
    folders = (readJSON(K_FOLDERS, []) || []).map(normFolder).filter(Boolean); storedFolderIds = new Set(folders.map(f => f.id));
  }
  settings.workspace = FS ? FS.id : null;
  if (restore) wsUnstash();
  saveSettings();
  if (selecting) setSelecting(false);
  trashView = false; tagFilter = null;
  if (search.value) { search.value = ''; setHlTerms(); }
  renderWsBtn();
  setSaveState('saved');
  purgeExpired();
  tabsStart();
}
async function switchWorkspace(id) {
  if ((FS ? FS.id : null) === id && (!FS || FS.ready)) return;
  flushSave(); histFlush(); checkRename();
  await fsQueue;
  let ws = HOME_WS;
  if (id !== HOME_WS.id) {
    let rec = null;
    try { rec = await IDB.get('fs', id); } catch {}
    if (!rec || !rec.handle) { toast('That folder is not available any more.'); wsSetSaved(wsSaved().filter(w => w.id !== id)); return; }
    if (!(await fsPermit(rec.handle, true))) { toast(`No access to “${rec.handle.name}”.`); return; }
    ws = { id, name: rec.handle.name, root: rec.handle };
  }
  if (!FS || FS.ready) wsStash();
  await wsEnter(ws, true);
  toast(FS.id !== HOME_WS.id ? `Working in the folder “${FS.name}”` : 'Working in browser storage');
}
async function openFolder() {
  if (!FS_OK) return;
  let h;
  try { h = await window.showDirectoryPicker({ id: 'md-editor', mode: 'readwrite' }); }
  catch (e) { if (e.name !== 'AbortError') toast('Could not open that folder.'); return; }
  const list = wsSaved();
  for (const w of list) {
    try {
      const r = await IDB.get('fs', w.id);
      if (r && r.handle && await r.handle.isSameEntry(h)) { await IDB.put('fs', { id: w.id, handle: h }); return switchWorkspace(w.id); }
    } catch {}
  }
  const id = 'w' + uid();
  try { await IDB.put('fs', { id, handle: h }); }
  catch { toast('Folders need IndexedDB, which this browser does not allow here.'); return; }
  list.push({ id, name: h.name }); wsSetSaved(list);
  await switchWorkspace(id);
}
async function forgetFolder(id) {
  const w = wsSaved().find(x => x.id === id);
  if (FS && FS.id === id) await switchWorkspace(HOME_WS.id);
  wsSetSaved(wsSaved().filter(x => x.id !== id));
  try { await IDB.del('fs', id); } catch {}
  store.removeItem(wsMetaKey(id));
  if (settings.wsState) { delete settings.wsState[id]; saveSettings(); }
  toast(`Removed “${w ? w.name : 'folder'}” from the list. Its files are untouched.`);
}
// Asked again for access to the folder last used (the browser forgets it between visits).
async function fsReconnect() {
  if (!FS) return;
  if (FS.ready) { if (await fsPermit(FS.root, true)) { fsErrShown = false; fsSchedule(); } return; }
  if (!FS.root || !(await fsPermit(FS.root, true))) { toast(`No access to “${FS.name}”.`); return; }
  await wsEnter({ id: FS.id, name: FS.root.name, root: FS.root }, false);
}
async function fsBoot() {
  showGate('loading');
  let rec = null;
  try { rec = await IDB.get('fs', FS.id); } catch {}
  if (!rec || !rec.handle) { await wsEnter(HOME_WS, true); toast('The folder used last is not available any more.'); return; }
  FS.root = rec.handle; FS.name = rec.handle.name; renderWsBtn();
  if (await fsPermit(rec.handle, false)) await wsEnter({ id: FS.id, name: FS.name, root: rec.handle }, false);
  else showGate('permission');
}
// The empty area doubles as the gate while a folder opens or needs permission again.
function showGate(kind) {
  showEmpty(true);
  const t = { loading: ['Opening the folder…', ''],
    permission: [`Open “${FS ? FS.name : ''}”`, 'The browser asks for permission again to read and save the files in this folder.'] }[kind];
  $('#emptyTitle').textContent = t[0]; $('#emptyText').textContent = t[1];
  $('#emptyNew').hidden = $('#emptyImport').hidden = true;
  $('#emptyAllow').hidden = $('#emptyLocal').hidden = kind !== 'permission';
}
function renderWsBtn() {
  const b = $('#wsBtn'), home = standalone && (!FS || FS.id === HOME_WS.id), menu = standalone && FS_OK;
  $('#wsName').textContent = config.title || (FS && !home ? FS.name : 'Docs Editor');
  b.title = !standalone ? config.title || (FS ? FS.name : '')
    : !FS_OK ? 'Browser storage' : home ? 'Browser storage · switch storage' : `Folder “${FS.name}” · switch storage`;
  b.disabled = !menu;
  $('#wsChev').toggleAttribute('hidden', !menu);   // an SVG element has no .hidden property
  $('#wsLogo').hidden = !home; $('#wsFolderIc').hidden = home || !!config.logo;
  if (config.logo && !b.querySelector('.site-own')) {
    const own = Object.assign(new Image(), { src: config.logo, alt: '', className: 'site-own', hidden: true });
    own.onload = () => { own.hidden = own.naturalWidth > own.naturalHeight * 1.5; };   // a wide one leaves no room for the name
    b.prepend(own);
  }
}
$('#wsBtn').addEventListener('click', e => {
  if (!FS_OK) return;
  const cur = FS ? FS.id : HOME_WS.id;
  openMenu(e.currentTarget, [
    { label: 'Browser storage', icon: cur === HOME_WS.id ? 'check' : 'file', action: () => switchWorkspace(HOME_WS.id) },
    ...wsSaved().map(w => ({ label: w.name, icon: w.id === cur ? 'check' : 'folder', action: () => switchWorkspace(w.id) })),
    '-',
    { label: 'Open folder…', icon: 'folder-plus', action: openFolder },
    cur !== HOME_WS.id && { label: `Remove “${FS.name}” from this list`, icon: 'x', action: () => forgetFolder(FS.id) },
  ]);
});
if (!standalone) sessions.save = async () => { leave(); histFlush(); await written(); await settle(); };
bridge.theme = { get: () => settings.theme, set: setTheme };
if (!standalone) {
  for (const b of $$('.acc-btn.in-editor')) {
    b.hidden = false;
    accountMenu(b, { theme: bridge.theme, logout });
  }
}
$('#emptyAllow').addEventListener('click', fsReconnect);
$('#emptyLocal').addEventListener('click', () => { wsEnter(HOME_WS, true); });

/* =====================================================================
   Installability: runtime favicon + service worker
   ===================================================================== */
function drawIcon(size) {
  const c = document.createElement('canvas');
  c.width = c.height = size;
  const g = c.getContext('2d'), s = size;
  g.fillStyle = '#5b5bd6';
  g.beginPath();
  if (g.roundRect) g.roundRect(0, 0, s, s, s * 0.22); else g.rect(0, 0, s, s);
  g.fill();
  g.strokeStyle = '#fff'; g.lineWidth = s * 0.08; g.lineCap = 'round'; g.lineJoin = 'round';
  g.beginPath();
  g.moveTo(s * 0.2, s * 0.69); g.lineTo(s * 0.2, s * 0.31); g.lineTo(s * 0.37, s * 0.52); g.lineTo(s * 0.54, s * 0.31); g.lineTo(s * 0.54, s * 0.69);
  g.moveTo(s * 0.76, s * 0.31); g.lineTo(s * 0.76, s * 0.68);
  g.moveTo(s * 0.65, s * 0.57); g.lineTo(s * 0.76, s * 0.68); g.lineTo(s * 0.87, s * 0.57);
  g.stroke();
  return c.toDataURL('image/png');
}
try {
  // Crisp tab favicon; the home-screen icons are the real PNG files linked in <head>.
  for (const [rel, size] of [['icon', 64]]) {
    const l = document.createElement('link'); l.rel = rel; l.href = drawIcon(size); document.head.append(l);
  }
} catch {}

/* =====================================================================
   Boot
   ===================================================================== */
// The folder used last opens again (after permission, if the browser asks); else browser storage.
FS = { id: HOME_WS.id, name: root.name, root, ready: false, onDisk: new Map() }; docs = []; folders = [];
applyTheme();
applySidebar();
applySbWidth();
applySplit();
applyView();
hlGeometry();
setSideTab(settings.sideTab === 'outline' ? 'outline' : 'docs');
renderWsBtn();
setTimeout(imageGC, 15000);
// With a server, its working copy is the only workspace (FS is always set). The standalone app
// opens the folder used last (after permission, if the browser asks), else browser storage.
// Not `restore`: like md-editor reopening the same folder, the open tabs, active page and collapsed
// folders come straight from the settings (the per-workspace stash is only for switching).
const booted = () => { document.documentElement.dataset.ready = '1'; bridge.markReady(); };
const bootWs = FS_OK && settings.workspace ? wsSaved().find(w => w.id === settings.workspace) : null;
if (bootWs) {
  FS = { id: bootWs.id, name: bootWs.name, root: null, ready: false, onDisk: new Map() };
  renderWsBtn();
  fsBoot().then(booted);
} else {
  showGate('loading');
  (async () => {
    // The first visit to browser storage starts with a page about this app, written straight away
    // (a new page's file waits for a pause in typing, which a quick reload would cut short).
    let welcome = null;
    if (standalone && !settings.seeded) {
      settings.seeded = true; saveSettings();
      try {
        let empty = true;
        for await (const _ of root.entries()) { empty = false; break; }
        if (empty) {
          const w = await (await root.getFileHandle('welcome-to-docs-editor.md', { create: true })).createWritable();
          await w.write(WELCOME); await w.close();
          welcome = 'welcome-to-docs-editor.md';
        }
      } catch (e) { console.warn('Could not write the welcome page:', e); }
    }
    await wsEnter(HOME_WS, false);
    const d = welcome && docs.find(x => x._path === welcome);
    if (d && FS && FS.id === HOME_WS.id) openDoc(d.id);
    booted();
  })();
}
if (standalone) $('#doneBtn').hidden = true;   // no read-mode site to go back to
// The read-mode site (site/site.js) opens documents here and comes back with "Back to reading".
// Everything typed is saved after this, a page begun a moment ago too: it goes along with a publish.
const saveAll = async () => {
  leave(); histFlush();
  if (FS && active && !active._path && !active.deleted && active.content.trim()) { fsNow = true; fsSchedule(); }
  await written();
};
bridge.flush = saveAll;
// Another branch is about to be opened from here: nothing is typed until it is there.
const held = e => {
  const t = e.target instanceof Element ? e.target : null;
  if (!t || !t.closest('.main') || t.closest('#guestBar') || (e.type === 'keydown' && (e.ctrlKey || e.metaKey || e.key === 'F5') && /^(r|F5)$/i.test(e.key))) return;
  e.preventDefault(); e.stopImmediatePropagation();
};
bridge.hold = on => {
  document.body.classList.toggle('is-held', on);
  for (const k of ['keydown', 'beforeinput', 'paste', 'cut', 'drop', 'pointerdown', 'click']) (on ? addEventListener : removeEventListener)(k, held, true);
};
bridge.taken = () => { forgetListing(); return fsRun(() => fsScanTimed(false)); };
// A comment that is written and not sent: it is shown, where that is, and what to say about it.
bridge.unsent = () => {
  const id = comments.unsent();
  if (!id) return '';
  if (!active || active.id !== id) openDoc(id);
  setComments(true);
  return 'You wrote a comment that is not sent yet. Send it or throw it away first.';
};
// How many changes are only in this browser still, after trying to send them.
bridge.unsaved = async () => { await sendKept().catch(() => {}); return unsaved(); };
bridge.openPath = path => {
  const d = docs.find(x => x._path === path && !x.deleted);
  if (d) openDoc(d.id);
  return !!d;
};
bridge.publish = publish;
bridge.view = () => { if (active) applyView(); };
bridge.activePath = () => (active && !active.deleted && active._path) || null;
$('#doneBtn').addEventListener('click', async () => {
  await saveAll();
  if (bridge.showSite) bridge.showSite(bridge.activePath());
});
// Version control (git.js): it saves what is typed before committing or merging, and looks at the
// files again after a merge or a change made by another page.
// Who else has which page open (presence.js), and saving without a connection (offline.js).
startPresence({ onChange: () => { renderList(); renderHeader(); } });
addEventListener('docs-editor:work', () => { forgetListing(); if (FS && FS.ready && !fsScanning) fsRun(() => fsScanTimed(false)); });
startOffline({ toast, rescan: () => { forgetListing(); if (FS && FS.ready && !fsScanning) fsRun(() => fsScanTimed(false)); } });
startGit({
  flush: saveAll,
  openComments: paths => docs.reduce((n, d) => n + (!d.deleted && paths.includes(d._path) ? readComments(d.content).filter(t => !t.done).length : 0), 0),
  activePath: bridge.activePath,
  rescan: () => { forgetListing(); if (FS && FS.ready && !fsScanning) fsRun(() => fsScanTimed(false)); },
  look: () => { forgetListing(); return fsRun(() => fsScanTimed(false)); },
  toast,
  marks: () => { renderList(); changes.update(); },   // other pages are changed now, or have another name
  based: own => { ownBranch = own; if (!hasGit) { hasGit = true; $('#changesBtn').hidden = false; if (settings.changes && !narrowMQ.matches && !focusOn) { changesOn = true; applyView(); } } changes.set(changesOn, own); changes.again(); },   // compared with another version now
  changes: () => { if (!changesOn) setChanges(true); },
  talk: () => { if (!commentsOn) setComments(true); },
});
