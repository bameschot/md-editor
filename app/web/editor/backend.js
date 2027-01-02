/* The editor's connection to the docs-editor server.

   - session: who is logged in (loaded before the editor starts; no session → back to the login).
   - store: a localStorage look-alike for the editor's settings and per-workspace metadata, kept per
     user on the server (localStorage is shared by everyone using this browser, so it is never used).
   - root: a directory handle with the part of the File System Access API the editor's folder
     workspace uses, backed by the server's file API on this user's own working copy. The editor's
     disk code (fsSync, fsScan, …) runs on it unchanged.

   Writes that can't reach the server wait in the offline queue (offline.js) and are sent later; the
   files they are for read as the queued content meanwhile. So do writes after the session has ended,
   until somebody is logged in again.

   Nothing here builds HTML: names from the server only reach the page through the editor's esc(). */

import { api, call, config, domError, httpError, loggedOut, logoutNow, sameAgain, session, work } from './api.js';
import * as offline from './offline.js';

export { api, config, sameAgain, session };
export const standalone = false;   // the app without a server (app/standalone/) says true
const callJSON = api;
if (session.user.role !== 'editor') { location.replace('/'); await new Promise(() => {}); }   // the editor is for editors

export async function logout(everywhere = false) {
  if (!(await offline.beforeLogout())) return;
  await flushStore();
  await logoutNow(everywhere, offline.forgetAll);
}

/* ---------- Per-user state (instead of localStorage) ---------- */
const items = new Map(Object.entries((await callJSON('GET', '/api/state')).items || {}));
// What a page sends as it closes can arrive after the next one has asked: a reload would forget the view
// chosen just before it. So it is left for that page as well, in the tab, for the same account.
const LEFT = 'docs-editor:left-settings';
const pending = new Map();   // key -> value, or null to delete
let saveTimer = 0, saving = null;

function scheduleStore() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(flushStore, 400);
}
export async function flushStore(keepalive = false) {
  clearTimeout(saveTimer);
  if (saving) await saving;
  if (!pending.size) return;
  const set = {}, del = [];
  for (const [k, v] of pending) { if (v === null) del.push(k); else set[k] = v; }
  const sent = onWay = new Map(pending);
  pending.clear();
  saving = callJSON('PUT', '/api/state', { json: { set, del }, keepalive }).catch(e => {
    for (const [k, v] of sent) if (!pending.has(k)) pending.set(k, v);   // try again later
    if (!offline.isNetError(e)) console.warn('Could not save editor settings:', e.message);   // offline: just later
    saveTimer = setTimeout(flushStore, 5000);
  }).finally(() => { saving = null; onWay = new Map(); });
  await saving;
}

export const store = {
  getItem: k => (items.has(k) ? items.get(k) : null),
  setItem(k, v) {
    v = String(v);
    if (items.get(k) === v) return;
    items.set(k, v); pending.set(k, v); scheduleStore();
  },
  removeItem(k) {
    if (!items.has(k)) return;
    items.delete(k); pending.set(k, null); scheduleStore();
  },
};
let onWay = new Map();   // sent, and no answer yet
addEventListener('pagehide', () => {
  const left = [...onWay, ...pending];
  try { if (left.length && !loggedOut()) sessionStorage.setItem(LEFT, JSON.stringify({ account: session.user.account, at: Date.now(), left })); } catch { /* no storage, or no room */ }
  flushStore(true);
});
try {
  const d = JSON.parse(sessionStorage.getItem(LEFT) || 'null');
  sessionStorage.removeItem(LEFT);
  // (Later than that it has long arrived, and another device may have changed it since.)
  if (d && d.account === session.user.account && Math.abs(Date.now() - d.at) < 10000) for (const [k, v] of d.left) { if (v === null) store.removeItem(k); else store.setItem(k, v); }
} catch { /* no storage */ }

/* ---------- The working copy, as directory handles ---------- */
// One listing of the whole tree, reused by a scan's many entries() calls and by every save; our own
// changes update it in place. Changes made elsewhere (another page, an update) are announced on the
// server's event stream, whose handlers call forgetListing() before looking again. While that stream
// is heard, a listing holds for LIST_LONG; without it, or in local mode (where any program may change
// the files), for LIST_TTL.
const LIST_TTL = 30000, LIST_LONG = 600000, HEARD_FOR = 50000;
let list = null, listAt = 0, listing = null, kids = null;   // listing: the request on its way
let mark = 0, listMark = 0, changedMark = 0;   // the order things happened in: looks at the files, and changes made elsewhere (or that may have been)
let ours = 0;   // how often this page itself changed the list
let heardAt = 0, streaming = false;
export function streamHeard() {
  heardAt = Date.now();
  if (!streaming) { streaming = true; forgetListing(); }   // what changed before it was there went unheard
}
export function streamDown() { streaming = false; }
const hearing = () => config.mode !== 'local' && streaming && Date.now() - heardAt < HEARD_FOR;
// Taken when a look at the files begins; whether that look still holds, as far as this page would have heard.
export const filesMark = () => ++mark;
export const filesKnown = m => hearing() && m > changedMark;
// The first listing brings the pages' texts too, so that opening the editor is not a request per page.
const texts = new Map();   // path -> { m, blob, text }, until the page is read

async function tree() {
  if (list && (leaving() || loggedOut())) return list;   // the page is closing, or can't ask: what is typed must be on its way now
  if (list && Date.now() - listAt < (filesKnown(listMark) ? LIST_LONG : LIST_TTL)) return list;
  if (!listing || listing.stale) {
    const old = list, me = { stale: false, p: null }, began = Date.now(), seen = filesMark(), was = ours;
    listing = me;
    me.p = callJSON('GET', '/api/fs/tree' + (old ? '' : '?texts=1'), { now: !!old }).then(d => {
      // Another branch is open, to read: this page's own work is not there to look at. It keeps what it has, or waits for it.
      if (d.away) {
        if (!old) return new Promise(r => { addEventListener('docs-editor:home', r, { once: true }); setTimeout(r, 5000); }).then(() => { if (listing === me) listing = null; return tree(); });
        listAt = began; listMark = seen;
        return list;
      }
      if (me.stale && old) return tree();   // the files changed elsewhere meanwhile: look again (the first, big one is used, and followed by another)
      if (typeof d.work === 'string') workThere = d.work;
      for (const e of d.entries) if (e.t !== undefined) { texts.set(e.p, { m: e.m, blob: e.b, text: e.t }); delete e.t; }
      list = new Map(d.entries.map(e => [e.p, { d: e.d, s: e.s, m: e.m }]));
      // Files with changes still waiting keep the entry this page gave them.
      if (old && !workChanges()) for (const [p, e] of old) if (offline.waiting(p)) list.set(p, e);
      listAt = me.stale || ours !== was ? 0 : began;   // our own change may not be in it yet
      listMark = seen;
      kids = null;
      return list;
    }).catch(e => {
      if (list && (offline.isNetError(e) || e.status === 401)) { listAt = Date.now(); changedMark = ++mark; return list; }   // offline, or logged out: the last listing
      throw e;
    }).finally(() => { if (listing === me) listing = null; });
  }
  return listing.p;
}
// Another branch was opened (in another window, or with git): the editor goes over to it as it takes in the files, and
// from then on what it writes is for that one. What was typed for the former is kept for it (`keep`). True when it did.
let workThere = null;
export function enterWork() {
  if (workThere === null || workThere === work.now) return false;
  const was = work.now;
  work.now = workThere;
  offline.workChanged(was);
  return was !== null;
}
export const workChanges = () => workThere !== null && work.now !== null && workThere !== work.now;
export const workNow = () => work.now || '';
export const keep = (path, text, of) => offline.enqueue(path, new Blob([text], { type: 'text/markdown' }), of);
export function forgetListing() {
  listAt = 0; changedMark = ++mark;
  if (listing) listing.stale = true;
}
function childrenOf(dir) {
  if (!kids) {
    kids = new Map();
    for (const [p, e] of list) {
      const i = p.lastIndexOf('/'), parent = i < 0 ? '' : p.slice(0, i);
      if (!kids.has(parent)) kids.set(parent, []);
      kids.get(parent).push([p.slice(i + 1), e]);
    }
  }
  return kids.get(dir) || [];
}
function noteEntry(p, e) {
  ours++;
  if (!list) return;
  for (let d = dirOf(p); d && !list.has(d); d = dirOf(d)) list.set(d, { d: true, s: 0, m: Date.now() });
  list.set(p, e); kids = null;
}
function dropEntry(p) {
  ours++;
  if (!list) return;
  for (const k of [...list.keys()]) if (k === p || k.startsWith(p + '/')) list.delete(k);
  kids = null;
}
function moveEntry(from, to) {
  if (!list) return;
  const moved = [...list].filter(([k]) => k === from || k.startsWith(from + '/'));
  dropEntry(from);
  for (const [k, e] of moved) noteEntry(to + k.slice(from.length), e);
}

const dirOf = p => p.slice(0, Math.max(0, p.lastIndexOf('/')));
// What this page itself changed lately: the server's "changed" event for it needs no rescan.
const mine = new Map();   // path -> when
const MINE_FOR = 10000;
const noteMine = (...paths) => { const t = Date.now(); for (const p of paths) mine.set(p, t); if (mine.size > 500) for (const [p, at] of mine) if (t - at > MINE_FOR) mine.delete(p); };
export const ownChange = paths => Array.isArray(paths) && paths.length > 0 && paths.every(p => Date.now() - (mine.get(p) || 0) < MINE_FOR);
const waitingUnder = p => offline.waiting(p) || (list ? [...list.keys()].some(k => k.startsWith(p + '/') && offline.waiting(k)) : false);
const join = (d, n) => (d ? d + '/' + n : n);
function checkName(name) {
  if (typeof name !== 'string' || !name || name === '.' || name === '..' || /[/\\\0]/.test(name)) throw new TypeError('Name is not allowed.');
  return name;
}
const enc = p => '/api/fs/file?path=' + encodeURIComponent(p);
const TYPES = { md: 'text/markdown', png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', gif: 'image/gif', webp: 'image/webp', avif: 'image/avif' };
const typeOf = name => TYPES[(/\.([^.]+)$/.exec(name) || [])[1]?.toLowerCase()] || '';

// A file whose bytes are fetched only when read: a scan looks at every file's mtime and size.
class RemoteFile {
  constructor(path, name, e) { this.path = path; this.name = name; this.size = e.s; this.lastModified = e.m; this.type = typeOf(name); }
  async blob() {
    const q = offline.queued(this.path);
    if (q) return new Blob([q], { type: this.type || 'application/octet-stream' });
    const r = await call('GET', enc(this.path));
    if (!r.ok) throw httpError(r.status);
    const buf = await r.arrayBuffer();
    offline.noteKnown(this.path, r.headers.get('X-Blob'), /\.md$/i.test(this.path) ? new TextDecoder().decode(buf) : null);
    return new Blob([buf], { type: r.headers.get('X-Type') || 'application/octet-stream' });
  }
  async arrayBuffer() { return (await this.blob()).arrayBuffer(); }
  async text() {
    const t = texts.get(this.path);
    texts.delete(this.path);
    if (t && t.m === this.lastModified && !offline.queued(this.path)) {
      offline.noteKnown(this.path, t.blob, t.text);
      return t.text;
    }
    return (await this.blob()).text();
  }
}

let closing = 0;
addEventListener('beforeunload', () => { closing = Date.now(); });   // which may still be called off
const leaving = () => document.visibilityState === 'hidden' || Date.now() - closing < 2000;

class Writable {
  constructor(h) { this.h = h; this.parts = []; }
  async write(data) {
    if (data instanceof RemoteFile) data = await data.blob();
    else if (data && typeof data === 'object' && 'type' in data && data.type === 'write') data = data.data;
    this.parts.push(data);
  }
  async close() {
    const h = this.h, body = new Blob(this.parts);
    this.of = work.now || '';
    // Behind a change that is still waiting, or with no connection: into the queue (it keeps order).
    if (offline.waiting(h.path) || offline.isOffline() || loggedOut()) return this.queue(body);
    // A page is written onto the version it was made from, as far as this page knows it. Is there another one by now, the
    // editor gets it, to put the two together; when it is closing, the server does that.
    const base = offline.baseOf(h.path), last = leaving();
    let d;
    noteMine(h.path);   // before sending: the server's event about it can arrive before its answer
    try {
      // The browser finishes a keepalive request even when the page is gone (64 KB at most, all of them together).
      d = await callJSON('PUT', enc(h.path) + (base ? `&base=${base}${last ? '&merge=1' : ''}` : ''), { body, type: 'application/octet-stream', now: true, keepalive: last && body.size < 60000 });
    } catch (e) {
      if (offline.isNetError(e) || e.status === 401) return this.queue(body);   // kept in this browser, whatever becomes of the page
      if (e.status === 409 && typeof e.data.work === 'string') return this.queue(body);   // for a branch that isn't open any more
      if (e.status !== 409 || !('blob' in e.data)) throw e;
      if (typeof e.data.text !== 'string') { offline.noteKnown(h.path, null); return this.close(); }   // deleted there: it is written again
      offline.noteKnown(h.path, e.data.blob, e.data.text);
      e.theirs = e.data.text;
      throw e;
    }
    offline.noteKnown(h.path, d.blob, /\.md$/i.test(h.path) ? d.text ?? await body.text() : null);
    noteEntry(h.path, { d: false, s: body.size, m: d.mtime });
    if (d.merged) throw Object.assign(new Error('The page changed meanwhile'), { theirs: d.text, base: await body.text() });   // it didn't close after all
  }
  async queue(body) {
    await offline.enqueue(this.h.path, body, this.of);
    noteEntry(this.h.path, { d: false, s: body.size, m: Date.now() });
  }
  async abort() { this.parts = []; }
}

class Handle {
  constructor(kind, path, name) { this.kind = kind; this.path = path; this.name = name; }
  async isSameEntry(o) { return !!o && o.kind === this.kind && o.path === this.path; }
  async queryPermission() { return 'granted'; }
  async requestPermission() { return 'granted'; }
  async move(a, b) {
    if (waitingUnder(this.path)) {
      throw domError('InvalidStateError', 'This has changes that are not saved to the server yet: try again once they are');
    }
    const dest = typeof a === 'string' ? null : a, name = checkName(typeof a === 'string' ? a : b ?? this.name);
    const to = join(dest ? dest.path : dirOf(this.path), name);
    noteMine(this.path, to);
    await callJSON('POST', '/api/fs/move', { json: { from: this.path, to } });
    moveEntry(this.path, to);
    offline.moveKnown(this.path, to);   // so an offline edit after a rename starts from the right version
    this.path = to; this.name = name;
  }
}

class FileHandle extends Handle {
  constructor(path, name) { super('file', path, name); }
  async getFile() {
    const e = (await tree()).get(this.path);
    if (!e) throw domError('NotFoundError', `“${this.path}” is not there`);
    return new RemoteFile(this.path, this.name, e);
  }
  async createWritable() { return new Writable(this); }
}

class DirHandle extends Handle {
  constructor(path, name) { super('directory', path, name); }
  async *entries() {
    await tree();
    for (const [name, e] of childrenOf(this.path)) {
      const p = join(this.path, name);
      yield [name, e.d ? new DirHandle(p, name) : new FileHandle(p, name)];
    }
  }
  async *values() { for await (const [, h] of this.entries()) yield h; }
  async *keys() { for await (const [n] of this.entries()) yield n; }
  [Symbol.asyncIterator]() { return this.entries(); }
  async getDirectoryHandle(name, { create = false } = {}) {
    const p = join(this.path, checkName(name)), e = (await tree()).get(p);
    if (e && !e.d) throw domError('TypeMismatchError', `“${p}” is a file`);
    if (!e) {
      if (!create) throw domError('NotFoundError', `“${p}” is not there`);
      noteMine(p);
      await callJSON('POST', '/api/fs/mkdir', { json: { path: p } });
      noteEntry(p, { d: true, s: 0, m: Date.now() });
    }
    return new DirHandle(p, name);
  }
  // A new file is made on its first write (the editor always writes right after creating one).
  async getFileHandle(name, { create = false } = {}) {
    const p = join(this.path, checkName(name)), e = (await tree()).get(p);
    if (e && e.d) throw domError('TypeMismatchError', `“${p}” is a folder`);
    if (!e && !create) throw domError('NotFoundError', `“${p}” is not there`);
    return new FileHandle(p, name);
  }
  async removeEntry(name, { recursive = false } = {}) {
    const p = join(this.path, checkName(name));
    noteMine(p);
    await callJSON('POST', '/api/fs/remove', { json: { path: p, recursive } });
    dropEntry(p);
    offline.forget(p);
  }
  async resolve(h) {
    if (!h) return null;
    if (!this.path) return h.path.split('/');
    return h.path.startsWith(this.path + '/') ? h.path.slice(this.path.length + 1).split('/') : h.path === this.path ? [] : null;
  }
}

const repoName = (config.upstream || '').split('/').filter(Boolean).pop() || config.name || 'Documents';
export const root = new DirHandle('', repoName);
