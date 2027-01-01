/* The offline queue (Q15): saving goes on without a connection.

   A write that cannot reach the server (or any write to a page that already has one waiting) is
   kept in this browser's IndexedDB, one entry per file with its latest content and the version it
   was made from (`base`: the blob id the server gave when the page was last read or saved, with
   that text). The editor carries on as if it was saved. When the connection is back, each entry is
   sent with `base`: the server writes it only onto that version. If the page changed meanwhile
   (another window, an update), the server answers with the page as it is now, and the two are
   merged here by Markdown block (diff.js); when both changed the same part, the resolution view
   (merge.js) asks which to keep.

   The queue is per account (the database name holds it) and is cleared on logout, after a warning
   when anything is still waiting. Its text is stored unencrypted in this browser (S12).
   Everything shown reaches the page through textContent. */

import { call, httpError } from './api.js';
import { mergeBlocks } from './diff.js';
import { openMerge } from './merge.js';
import { db, STORE } from './queuedb.js';

const isMd = p => /\.md$/i.test(p);
const enc = p => '/api/fs/file?path=' + encodeURIComponent(p);

const queue = new Map();   // path -> { path, data: Blob, base: blob id | 'none' | null, baseText, at, conflict }
const known = new Map();   // path -> { blob, text }: what the server last said the file is
let deps = { toast: () => {}, rescan: () => {} };
let offline = !navigator.onLine, syncing = null, retryTimer = 0, retryDelay = 5000, failed = false, lastError = '';

/* ---------- IndexedDB ---------- */
async function tx(mode, fn) {
  const d = await db();
  return new Promise((res, rej) => {
    const t = d.transaction(STORE, mode), out = fn(t.objectStore(STORE));
    t.oncomplete = () => res(out && 'result' in out ? out.result : undefined);
    t.onerror = () => rej(t.error);
  });
}
const save = it => tx('readwrite', s => s.put(it));
const drop = path => tx('readwrite', s => s.delete(path));
try {
  for (const it of (await tx('readonly', s => s.getAll())) || []) if (it && typeof it.path === 'string' && it.data instanceof Blob) queue.set(it.path, it);
} catch (e) { console.warn('The offline queue is not available:', e.message); }

/* ---------- What the editor's file layer (backend.js) calls ---------- */
// No connection, or the server not answering properly (a proxy's 502/503/504, a restart): try again later.
// No connection, or a proxy or the server restarting: worth waiting for. Any other answer (a full
// quota's 507, a refusal, a server error) is shown, not queued.
export const isNetError = e => e instanceof TypeError || !!(e && [502, 503, 504].includes(e.status));
export const waiting = path => queue.has(path);
export const count = () => queue.size;
export const queued = path => (queue.has(path) ? queue.get(path).data : null);
export const isOffline = () => offline;

// The server's version of a file, after reading or saving it.
export function noteKnown(path, blob, text) {
  if (blob) known.set(path, { blob, text: isMd(path) ? text : null });
}
// A file or folder renamed on the server: its files are still the versions the server knows.
export function moveKnown(from, to) {
  for (const [p, k] of [...known]) {
    if (p !== from && !p.startsWith(from + '/')) continue;
    known.delete(p);
    const q = to + p.slice(from.length);
    known.set(q, { blob: k.blob, text: isMd(q) ? k.text : null });
  }
}
export async function enqueue(path, data) {
  let it = queue.get(path);
  if (!it) {
    const k = known.get(path);
    // Pictures go over whatever is there; pages only onto the version they were made from.
    it = { path, base: isMd(path) ? (k ? k.blob : 'none') : null, baseText: k && k.text != null ? k.text : '', at: Date.now(), conflict: null };
  }
  it.data = data;
  queue.set(path, it);
  await save(it).catch(e => console.warn('Could not keep the change in this browser:', e.message));
  render();
  later();
}
// A file deleted, or a folder of them: nothing waiting for it is sent any more.
export function forget(path) {
  for (const p of [...queue.keys()]) if (p === path || p.startsWith(path + '/')) { queue.delete(p); drop(p).catch(() => {}); }
  known.delete(path);
  render();
}

/* ---------- Sending what waits ---------- */
function later() {
  clearTimeout(retryTimer);
  if (!queue.size) return;
  retryTimer = setTimeout(() => sync(), offline ? retryDelay : 300);
}
export function sync() {
  if (!syncing) syncing = run().finally(() => { syncing = null; render(); });
  return syncing;
}
async function run() {
  if (!queue.size) return;
  render(true);
  let conflicts = 0, saved = 0;
  try {
    for (const it of [...queue.values()].sort((a, b) => a.at - b.at)) {
      if (it.conflict) { conflicts++; continue; }
      const r = await push(it);
      if (r === 'conflict') conflicts++;
      else if (r === 'ok') saved++;
    }
    offline = false; failed = false; retryDelay = 5000; lastError = '';
  } catch (e) {
    if (!isNetError(e)) {
      // Kept, and tried again later (a full quota, the server failing): said once, not at every try.
      const msg = e.message || String(e);
      if (msg !== lastError) deps.toast(`Changes are waiting: ${msg}`);
      lastError = msg; failed = true;
      retryDelay = Math.min(retryDelay * 2, 60000);
      later(); return;
    }
    offline = true; failed = true;
    retryDelay = Math.min(retryDelay * 2, 60000);
    later();
  }
  if (saved) deps.rescan();
  if (conflicts && !document.querySelector('.merge-dlg')) resolve();
}
// One entry: 'ok', or 'conflict' (it stays, marked). A network error is thrown.
async function push(it) {
  for (let tries = 0; tries < 3; tries++) {
    const data = it.data;
    const r = await call('PUT', enc(it.path) + (it.base ? '&base=' + encodeURIComponent(it.base) : ''), { body: data, type: 'application/octet-stream' });
    let d = {};
    try { d = await r.json(); } catch { /* empty */ }
    if (r.status >= 500) { const e = httpError(r.status, d.error); e.status = r.status; throw e; }
    if (r.ok) {
      noteKnown(it.path, d.blob, isMd(it.path) ? await data.text() : null);
      if (it.data === data) { queue.delete(it.path); await drop(it.path); }   // unless typed into meanwhile
      else { it.base = d.blob; it.baseText = known.get(it.path)?.text ?? ''; await save(it); }
      return 'ok';
    }
    if (r.status === 409 && isMd(it.path) && 'blob' in d) {
      const ours = await data.text(), theirs = d.text ?? '';
      if (theirs === ours) { noteKnown(it.path, d.blob, theirs); queue.delete(it.path); await drop(it.path); return 'ok'; }
      const chunks = mergeBlocks(it.baseText || '', ours, theirs);
      if (chunks.some(c => c.conflict)) {
        it.conflict = { blob: d.blob, text: theirs };
        await save(it);
        return 'conflict';
      }
      // Both changed different parts: send the merge, onto the version just seen.
      if (it.data === data) it.data = new Blob([chunks.map(c => c.ok.join('')).join('')], { type: 'text/markdown' });
      it.base = d.blob; it.baseText = theirs;
      await save(it);
      continue;
    }
    // Logged out, or the session changed: kept for when this account is back.
    if (r.status === 401 || (r.status === 403 && /CSRF/.test(d.error || ''))) { const e = httpError(r.status, d.error); e.status = r.status; throw e; }
    // Refused for good (too large, not a page…): the editor would have been told the same online.
    queue.delete(it.path); await drop(it.path);
    deps.toast(`Could not save ${it.path}: ${d.error || `the server refused (${r.status})`}`);
    return 'dropped';
  }
  return 'retry';
}

/* ---------- Conflicts: the resolution view ---------- */
async function resolve() {
  const items = [...queue.values()].filter(it => it.conflict);
  if (!items.length) return;
  const texts = {};
  for (const it of items) texts[it.path] = { base: it.baseText || '', ours: await it.data.text(), theirs: it.conflict.text };
  const n = items.length;
  await openMerge({
    files: items.map(it => ({ path: it.path, base: !!it.baseText, ours: true, theirs: true, text: true })),
    texts, upstream: 'the server',
    title: 'Changes made while offline',
    sub: `${n === 1 ? 'A page you changed offline was' : `${n} pages you changed offline were`} also changed on the server meanwhile (in another window, or by an update). Choose what each should say.`,
    finish: 'Save',
    submit: async choices => {
      for (const it of items) {
        const c = choices[it.path];
        if (!c || typeof c.content !== 'string') continue;
        it.data = new Blob([c.content], { type: 'text/markdown' });
        it.base = it.conflict.blob; it.baseText = it.conflict.text; it.conflict = null;
        await save(it);
      }
      await sync();
      if ([...queue.values()].some(it => it.conflict)) throw new Error('The page changed again: look at it once more');
      return {};
    },
  }, { onDone: () => deps.toast('Saved'), toast: deps.toast });
}

/* ---------- The badge ---------- */
const badge = document.getElementById('netBadge');
function render(busy = false) {
  if (!badge) return;
  const n = queue.size, open = [...queue.values()].filter(it => it.conflict).length;
  const changes = `${n} ${n === 1 ? 'change' : 'changes'}`;
  let text = '', title = '', kind = '';
  if (open && !busy) { text = open === 1 ? '1 change needs a decision' : `${open} changes need a decision`; title = 'Changed here offline and on the server meanwhile: choose what to keep.'; kind = 'is-conflict'; }
  else if (busy) { text = `Saving ${changes}…`; kind = 'is-busy'; }
  else if (offline) { text = n ? `Offline · ${changes} waiting` : 'Offline'; title = 'Edits are kept in this browser and saved to the server when the connection is back.'; kind = 'is-offline'; }
  else if (n) { text = `${changes} waiting`; title = 'Not saved to the server yet. Click to try now.'; kind = 'is-offline'; }
  badge.hidden = !text;
  badge.textContent = text;
  badge.title = title;
  badge.className = 'net-badge ' + kind;
}
badge?.addEventListener('click', () => { if ([...queue.values()].some(it => it.conflict)) resolve(); else sync(); });

addEventListener('offline', () => { offline = true; render(); });
addEventListener('online', () => { offline = false; render(); sync(); });
addEventListener('focus', () => { if (queue.size && failed) sync(); });

export function startOffline(d) {
  deps = d;
  render();
  if (queue.size) sync();
  addEventListener('docs-editor:back', () => sync());   // logged in again: what was kept meanwhile goes now
}

// Somebody is about to log out, here or in another window: send what waits, and have the rest where
// that window finds it (another one that had the same change may have deleted the entry).
export async function settle() {
  await sync().catch(() => {});
  for (const it of [...queue.values()]) await save(it).catch(() => {});
}
// Before logging out: try once more; anything still waiting is lost with the session's browser
// data, so ask. Other windows keep theirs in the same place, which has the latest of each.
// Returns false to stay.
export async function beforeLogout() {
  try {
    for (const it of (await tx('readonly', s => s.getAll())) || []) if (it && typeof it.path === 'string' && it.data instanceof Blob) queue.set(it.path, it);
  } catch { /* no queue: see above */ }
  if (queue.size) await sync().catch(() => {});
  return !queue.size || confirm(`${queue.size === 1 ? '1 change has' : `${queue.size} changes have`} not reached the server yet. Logging out deletes ${queue.size === 1 ? 'it' : 'them'} from this browser. Log out anyway?`);
}
// Logged out: nothing of this account's stays.
export async function forgetAll() {
  queue.clear();
  await tx('readwrite', s => s.clear()).catch(() => {});
}
