/* The offline queue (Q15): saving goes on without a connection.

   A write that cannot reach the server (or any write to a page that already has one waiting) is
   kept in this browser's IndexedDB, one entry per file with its latest content and the version it
   was made from (`base`: the blob id the server gave when the page was last read or saved, with
   that text). The editor carries on as if it was saved. When the connection is back, each entry is
   sent with `base`: the server writes it only onto that version. If the page changed meanwhile
   (another window, an update), the server answers with the page as it is now, and the two are
   merged here (together.js); when both changed the same part, the resolution view (merge.js) asks
   which to keep. Each also belongs to what was open when it was written: your own draft, or a
   branch. It is only sent while that is open.

   The queue is per account (the database name holds it) and is cleared on logout, after a warning
   when anything is still waiting. Its text is stored unencrypted in this browser (S12).
   Everything shown reaches the page through textContent. */

import { call, config, httpError, work } from './api.js';
import { withoutComments } from './comments.js';
import { openMerge } from './merge.js';
import { db, STORE } from './queuedb.js';
import { mergePage, withTheirComments } from './together.js';

const isMd = p => /\.md$/i.test(p);
const enc = p => '/api/fs/file?path=' + encodeURIComponent(p);

// By path, and for another branch than your own draft by branch and path: { path, work, of: that in words, data: Blob, base:
// blob id | 'none' | null, baseText, at, win: the window it is in, conflict }. Only those of the branch that is open are sent; the others wait until theirs is.
const queue = new Map();
const keyOf = (path, at = work.now || '') => (at ? at + '\0' + path : path);
const here = it => it.work === (work.now || '');
const ready = () => [...queue.values()].filter(here);
let known = new Map(), past = null;   // path -> { blob, text }: what the server last said the file is; past: { work, known } of the branch before
const knownIn = at => (at === (work.now || '') ? known : past && past.work === at ? past.known : null);
let deps = { toast: () => {}, rescan: () => {} };
let offline = !navigator.onLine, syncing = null, retryTimer = 0, retryDelay = 5000, failed = false, lastError = '';

/* ---------- IndexedDB ---------- */
async function tx(mode, fn) {
  const d = await db();
  return new Promise((res, rej) => {
    const t = d.transaction(STORE, mode), out = fn(t.objectStore(STORE));
    t.oncomplete = () => res(out && 'result' in out ? out.result : undefined);
    t.onerror = t.onabort = () => rej(t.error || new Error('this browser refused it'));
  });
}
// (The store's key is called `path`, from when there was only that.)
const WIN = Math.random().toString(36).slice(2) + Date.now().toString(36);
const put = (it, data) => tx('readwrite', s => s.put({ ...it, win: WIN, data, path: keyOf(it.path, it.work), name: it.path }));
// (Safari keeps no Blob in a private window: the bytes, then, unless it was typed into or sent meanwhile.)
const save = it => put(it, it.data).catch(async e => {
  const was = it.data, bytes = await was.arrayBuffer();
  if (it.data !== was || queue.get(keyOf(it.path, it.work)) !== it) return;
  await put(it, bytes).catch(() => { throw e; });
});
const drop = it => tx('readwrite', s => s.delete(keyOf(it.path, it.work)));
async function stored() {
  const out = [];
  for (const it of (await tx('readonly', s => s.getAll())) || []) {
    if (it && it.data instanceof ArrayBuffer) it.data = new Blob([it.data]);
    if (!it || typeof it.path !== 'string' || !(it.data instanceof Blob)) continue;
    const { name, ...rest } = it;
    out.push([it.path, { ...rest, path: typeof name === 'string' ? name : it.path, work: typeof it.work === 'string' ? it.work : '' }]);
  }
  return out;
}
async function load() { for (const [key, it] of await stored()) queue.set(key, it); }
/* What a window kept that was closed since: this one sends it, now or when its branch is open again. While a window is
   there it holds a lock, and looks after its own. (One that was typed into here meanwhile goes first.) */
const LOCK = 'docs-editor:window:';
if (navigator.locks) navigator.locks.request(LOCK + WIN, () => new Promise(() => {})).catch(() => {});
let adopting = null;
const adopt = () => (adopting ||= takeOver().catch(() => {}).finally(() => { adopting = null; }));
async function takeOver() {
  if (!navigator.locks || offline) return;
  const all = (await stored()).filter(([key, it]) => it.win && it.win !== WIN && !queue.has(key));
  if (!all.length) return;
  const there = new Set((await navigator.locks.query()).held.map(l => l.name));
  for (const [key, it] of all) {
    if (there.has(LOCK + it.win)) continue;
    const now = await tx('readonly', s => s.get(key));
    if (!now || now.win !== it.win || now.at !== it.at || queue.has(key)) continue;   // (sent by now, or looked after by another window)
    if (here(it)) { if (await push(it) === 'conflict' && !queue.has(key)) queue.set(key, it); else deps.rescan(); }   // (not into the queue first: the page here doesn't have it, and typing in it would be all there is)
    else { queue.set(key, it); await save(it); }
  }
  render();
  if (ready().some(it => it.conflict) && !document.querySelector('.merge-dlg')) resolve();
}
try {
  await load();
} catch (e) { console.warn('The offline queue is not available:', e.message); }

/* ---------- What the editor's file layer (backend.js) calls ---------- */
// No connection, or the server not answering properly (a proxy's 502/503/504, a restart): try again later.
// No connection, or a proxy or the server restarting: worth waiting for. Any other answer (a full
// quota's 507, a refusal, a server error) is shown, not queued.
export const isNetError = e => e instanceof TypeError || !!(e && [502, 503, 504].includes(e.status));
export const waiting = path => queue.has(keyOf(path));
export const count = () => ready().length;
export const queued = path => (waiting(path) ? queue.get(keyOf(path)).data : null);
export const isOffline = () => offline;

// The server's version of a file, after reading or saving it (no `blob`: it has none any more).
export function noteKnown(path, blob, text) {
  if (blob) known.set(path, { blob, text: isMd(path) ? text : null }); else known.delete(path);
}
export const baseOf = path => (isMd(path) && known.get(path)?.blob) || null;
// A file or folder renamed on the server: its files are still the versions the server knows.
export function moveKnown(from, to) {
  for (const [p, k] of [...known]) {
    if (p !== from && !p.startsWith(from + '/')) continue;
    known.delete(p);
    const q = to + p.slice(from.length);
    known.set(q, { blob: k.blob, text: isMd(q) ? k.text : null });
  }
}
/* `of`: for whose work, when that isn't what is open now. `from`: the version it was made from, where this module doesn't know it. */
export async function enqueue(path, data, of = work.now || '', from = null) {
  const key = keyOf(path, of), away = of !== (work.now || '');
  let it = queue.get(key);
  if (!it) {
    const k = from || knownIn(of)?.get(path);
    // Pictures go over whatever is there; pages only onto the version they were made from.
    it = { path, work: of, of: names.get(of) || '', base: isMd(path) ? (k ? k.blob : 'none') : null, baseText: k && k.text != null ? k.text : '', at: Date.now(), conflict: null };
  }
  it.data = data;
  queue.set(key, it);
  if (away) bringHome();
  await save(it).catch(e => console.warn('Could not keep the change in this browser:', e.message));
  render();
  if (!away) later(); else lookOver();
}
// What a branch is in words ("Bo’s draft"), for what is said about what waits for it.
const names = new Map();
export const called = (branch, name) => names.set(branch, name);
// Another branch is open: what waits for that one can go. `was`: the one before.
export function workChanged(was) {
  if (was !== null) past = { work: was, known: new Map(known) };
  over.delete(work.now); published.delete(work.now);   // (in review again)
  bringHome(); render();
  if (ready().length) sync();
  adopt(); lookOver();
}
/* Drafts of others that this person helped with, and that are over: those that were published while they were there (server:
   status.over), and those that the server says are not in review any more, because they were taken back or ended later. What
   was typed there and did not get to the server any more goes into their own draft, as a change made offline does. */
const over = new Set(), published = new Set();
let late = false, lookedAt = 0;   // (late: some of it waits, and your draft may not have that page as it was published)
export function ended(branches) {
  for (const b of branches) { over.add(b); published.add(b); }
  if (bringHome()) { render(); if (ready().length) sync(); }
  lookOver();
}
async function lookOver() {
  const ask = [...new Set([...queue.values()].filter(it => it.work && !here(it) && !over.has(it.work)).map(it => it.work))];
  if (!ask.length || config.mode === 'local' || offline || Date.now() - lookedAt < 20000) return;
  lookedAt = Date.now();
  for (const b of ask) {
    try {
      const r = await call('GET', '/api/git/reviews?branch=' + encodeURIComponent(b), { now: true }), d = r.ok ? await r.json() : null;
      if (d && !d.error && !d.reviews.length) { over.add(b); if (!d.over || d.over.how === 'published') published.add(b); }
    } catch { return; }
  }
  if (bringHome()) { render(); if (ready().length) sync(); }
}
function bringHome() {
  const came = [], from = new Set();
  for (const [key, it] of [...queue]) {
    const to = keyOf(it.path, '');
    if (!it.work || here(it) || !over.has(it.work) || queue.has(to)) continue;
    queue.delete(key); tx('readwrite', s => s.delete(key)).catch(() => {});
    if (published.has(it.work)) late = true;
    from.add(nameOf(it)); came.push(it.path);
    it.work = ''; it.came = true;
    queue.set(to, it); save(it).catch(() => {});
  }
  if (!came.length) return 0;
  deps.toast(`What you wrote in ${listed([...from])} last, and wasn’t saved there, goes into your own draft: ${listed(came)}.`);
  return came.length;
}
const listed = all => all.slice(0, 3).join(', ') + (all.length > 3 ? ` and ${all.length - 3} more` : '');
// A file deleted, or a folder of them: nothing waiting for it is sent any more.
export function forget(path) {
  for (const it of ready()) if (it.path === path || it.path.startsWith(path + '/')) { queue.delete(keyOf(it.path)); drop(it).catch(() => {}); }
  known.delete(path);
  render();
}

/* ---------- Sending what waits ---------- */
function later() {
  clearTimeout(retryTimer);
  if (!ready().length) return;
  retryTimer = setTimeout(() => sync(), offline ? retryDelay : 300);
}
export function sync() {
  if (!syncing) syncing = run().finally(() => { syncing = null; render(); });
  return syncing;
}
async function run() {
  if (!ready().length) return;
  render(true);
  let conflicts = 0, saved = 0;
  try {
    if (late) {   // written on what is on main now: that comes first, unless your draft says something else in the same places
      await call('POST', '/api/git/update', { json: {} });   // (whatever it answers: what waits is never written over anything)
      late = false;
    }
    for (const it of ready().sort((a, b) => a.at - b.at)) {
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
  const gone = async () => { const key = keyOf(it.path, it.work), now = queue.get(key); if (now && now !== it) return; queue.delete(key); await drop(it); };
  for (let tries = 0; tries < 3; tries++) {
    const data = it.data;
    const r = await call('PUT', enc(it.path) + (it.base ? '&base=' + encodeURIComponent(it.base) : ''), { body: data, type: 'application/octet-stream', work: it.work });
    let d = {};
    try { d = await r.json(); } catch { /* empty */ }
    if (r.status >= 500) { const e = httpError(r.status, d.error); e.status = r.status; throw e; }
    if (r.ok) {
      noteKnown(it.path, d.blob, isMd(it.path) ? await data.text() : null);
      if (it.data === data) await gone();   // unless typed into meanwhile
      else { it.base = d.blob; it.baseText = known.get(it.path)?.text ?? ''; await save(it); }
      return 'ok';
    }
    if (r.status === 409 && typeof d.work === 'string') { dispatchEvent(new Event('docs-editor:work')); return 'kept'; }   // another branch is open there: it waits for its own
    if (r.status === 409 && isMd(it.path) && 'blob' in d) {
      if (it.came && d.blob === 'none') { it.base = 'none'; it.came = false; await save(it); continue; }   // (a page that your draft doesn't have: all of it)
      const ours = await data.text(), theirs = d.text ?? '';
      if (theirs === ours) { noteKnown(it.path, d.blob, theirs); await gone(); return 'ok'; }
      const both = mergePage(it.baseText || '', ours, theirs);
      if (both.clash) {
        it.conflict = { blob: d.blob, text: theirs };
        await save(it);
        return 'conflict';
      }
      // Both changed different parts: send the merge, onto the version just seen.
      if (it.data === data) it.data = new Blob([both.text], { type: 'text/markdown' });
      it.base = d.blob; it.baseText = theirs;
      await save(it);
      continue;
    }
    // Logged out, or the session changed: kept for when this account is back.
    if (r.status === 401 || (r.status === 403 && /CSRF/.test(d.error || ''))) { const e = httpError(r.status, d.error); e.status = r.status; throw e; }
    // Refused for good (too large, not a page…): the editor would have been told the same online.
    await gone();
    deps.toast(`Could not save ${it.path}: ${d.error || `the server refused (${r.status})`}`);
    return 'dropped';
  }
  return 'retry';
}

/* ---------- Conflicts: the resolution view ---------- */
async function resolve() {
  const items = ready().filter(it => it.conflict);
  if (!items.length) return;
  const texts = {}, whole = {};   // (the comments are put together without asking)
  for (const it of items) {
    whole[it.path] = { base: it.baseText || '', ours: await it.data.text(), theirs: it.conflict.text };
    texts[it.path] = Object.fromEntries(Object.entries(whole[it.path]).map(([k, t]) => [k, withoutComments(t)]));
  }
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
        const { base, ours, theirs } = whole[it.path];
        it.data = new Blob([withTheirComments(c.content, base, ours, theirs)], { type: 'text/markdown' });
        it.base = it.conflict.blob; it.baseText = it.conflict.text; it.conflict = null;
        await save(it);
      }
      await sync();
      if (ready().some(it => it.conflict)) throw new Error('The page changed again: look at it once more');
      return {};
    },
  }, { onDone: () => deps.toast('Saved'), toast: deps.toast });
}

/* ---------- The badge ---------- */
const badge = document.getElementById('netBadge');
const nameOf = it => (it.work ? it.of || names.get(it.work) || it.work : 'your own draft');
function render(busy = false) {
  if (!badge) return;
  const n = count(), open = ready().filter(it => it.conflict).length, others = [...queue.values()].filter(it => !here(it));
  const changes = `${n} ${n === 1 ? 'change' : 'changes'}`;
  let text = '', title = '', kind = '';
  if (open && !busy) { text = open === 1 ? '1 change needs a decision' : `${open} changes need a decision`; title = 'Changed here offline and on the server meanwhile: choose what to keep.'; kind = 'is-conflict'; }
  else if (busy) { text = `Saving ${changes}…`; kind = 'is-busy'; }
  else if (offline) { text = n ? `Offline · ${changes} waiting` : 'Offline'; title = 'Edits are kept in this browser and saved to the server when the connection is back.'; kind = 'is-offline'; }
  else if (n) { text = `${changes} waiting`; title = 'Not saved to the server yet. Click to try now.'; kind = 'is-offline'; }
  else if (others.length) {
    text = `${others.length === 1 ? '1 change' : `${others.length} changes`} kept for ${others.every(it => it.work === others[0].work) ? nameOf(others[0]) : 'other branches'}`;
    title = 'Written there, and not saved when another branch was opened. Saved as soon as that one is open again. Click to see what it is.'; kind = 'is-offline';
  }
  badge.hidden = !text;
  badge.textContent = text;
  badge.title = title;
  badge.className = 'net-badge ' + kind;
}
badge?.addEventListener('click', () => { if (ready().some(it => it.conflict)) resolve(); else if (count() || offline) sync(); else tellKept(); });
// What is kept for a branch that isn't open, which may never be again.
function tellKept() {
  const its = [...queue.values()].filter(it => !here(it));
  if (!its.length) return;
  const pages = listed(its.map(it => it.path));
  deps.toast(`Kept in this browser until ${[...new Set(its.map(nameOf))].join(', ')} is open again: ${pages}`, { label: 'Throw away…', fn: async () => {
    if (!confirm(`Throw away what was written in ${pages}? This can't be undone.`)) return;
    for (const it of its) { queue.delete(keyOf(it.path, it.work)); await drop(it).catch(() => {}); }
    render();
  } });
}

addEventListener('offline', () => { offline = true; render(); });
addEventListener('online', () => { offline = false; render(); sync(); });
addEventListener('focus', () => { if (count() && failed) sync(); adopt(); });
setInterval(() => { if (document.visibilityState === 'visible') { adopt(); lookOver(); } }, 20000);

export function startOffline(d) {
  deps = d;
  render();
  if (count()) sync();
  lookOver();
  addEventListener('docs-editor:back', () => sync());   // logged in again: what was kept meanwhile goes now
  addEventListener('docs-editor:home', () => { if (count()) sync(); });   // back in your own work, the same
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
  try { await load(); } catch { /* no queue: see above */ }
  if (queue.size) await sync().catch(() => {});
  return !queue.size || confirm(`${queue.size === 1 ? '1 change has' : `${queue.size} changes have`} not reached the server yet. Logging out deletes ${queue.size === 1 ? 'it' : 'them'} from this browser. Log out anyway?`);
}
// Logged out: nothing of this account's stays.
export async function forgetAll() {
  queue.clear();
  await tx('readwrite', s => s.clear()).catch(() => {});
}
