/* Browser storage for the standalone app: a folder of files kept in this browser's IndexedDB.

   It gives the editor a directory handle with the part of the File System Access API its folder
   workspace uses (entries, getDirectoryHandle, getFileHandle, getFile, createWritable, move,
   removeEntry, resolve), like the server's working copy in ../web/editor/backend.js. The editor's
   folder code (fsSync, fsScan, …) runs on it unchanged, so browser storage holds the same thing as
   a folder on disk or the git repository: .md files, folders and pictures in assets/.

   Two object stores: `meta` (path -> {p, d (a folder), s (size), m (modified)}) is read whole for a
   listing, and `data` (path -> {p, bytes}) only when a file is read, so a scan never loads every
   picture. A listing is reused for a second, then read again, so another tab's changes show up at
   the editor's next scan. */

const DB_NAME = 'docs-editor:standalone:files';

let dbp = null;
function db() {
  if (!dbp) dbp = new Promise((res, rej) => {
    if (!window.indexedDB) { rej(new DOMException('This browser does not allow IndexedDB here', 'NotSupportedError')); return; }
    const r = indexedDB.open(DB_NAME, 1);
    r.onupgradeneeded = () => {
      const d = r.result;
      if (!d.objectStoreNames.contains('meta')) d.createObjectStore('meta', { keyPath: 'p' });
      if (!d.objectStoreNames.contains('data')) d.createObjectStore('data', { keyPath: 'p' });
    };
    r.onsuccess = () => { r.result.onversionchange = () => { r.result.close(); dbp = null; }; res(r.result); };
    r.onerror = () => { dbp = null; rej(r.error); };
    r.onblocked = () => { dbp = null; rej(new DOMException('IndexedDB is blocked by another tab', 'InvalidStateError')); };
  });
  return dbp;
}
// One transaction over both stores; fn gets them and may return a request whose result is wanted.
async function tx(mode, fn) {
  const t = (await db()).transaction(['meta', 'data'], mode);
  const out = fn(t.objectStore('meta'), t.objectStore('data'));
  await new Promise((res, rej) => {
    t.oncomplete = res;
    t.onerror = () => rej(t.error);
    t.onabort = () => rej(t.error || new DOMException('Not saved', 'AbortError'));
  });
  return out instanceof IDBRequest ? out.result : out;
}

const domError = (name, msg) => new DOMException(msg || name, name);
const dirOf = p => p.slice(0, Math.max(0, p.lastIndexOf('/')));
const join = (d, n) => (d ? d + '/' + n : n);
const under = (k, p) => k === p || k.startsWith(p + '/');
function checkName(name) {
  if (typeof name !== 'string' || !name || name === '.' || name === '..' || /[/\\\0]/.test(name)) throw new TypeError('Name is not allowed.');
  return name;
}
const TYPES = { md: 'text/markdown', png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', gif: 'image/gif', webp: 'image/webp', avif: 'image/avif', svg: 'image/svg+xml' };
const typeOf = name => TYPES[(/\.([^.]+)$/.exec(name) || [])[1]?.toLowerCase()] || '';

/* ---------- The listing ---------- */
const LIST_TTL = 1000;
let list = null, listAt = 0, listing = null, kids = null;
async function tree() {
  if (list && Date.now() - listAt < LIST_TTL) return list;
  if (!listing) {
    listing = tx('readonly', m => m.getAll()).then(rows => {
      list = new Map(rows.map(r => [r.p, r]));
      listAt = Date.now(); kids = null;
      return list;
    }).finally(() => { listing = null; });
  }
  return listing;
}
function childrenOf(dir) {
  if (!kids) {
    kids = new Map();
    for (const [p, e] of list) {
      const parent = dirOf(p);
      if (!kids.has(parent)) kids.set(parent, []);
      kids.get(parent).push([p.slice(p.lastIndexOf('/') + 1), e]);
    }
  }
  return kids.get(dir) || [];
}
const forget = () => { listAt = 0; kids = null; };   // the next call reads the stores again

// Folders above a path that are not there yet (an entry is written only into an existing folder,
// as on disk; this keeps the store whole if that is ever skipped).
function missingParents(p, now) {
  const out = [];
  for (let d = dirOf(p); d && !(list && list.has(d)); d = dirOf(d)) out.push({ p: d, d: true, s: 0, m: now });
  return out;
}

/* ---------- Files ---------- */
// A file whose bytes are read only when asked for: a scan looks at every file's mtime and size.
class StoredFile {
  constructor(path, name, e) { this.path = path; this.name = name; this.size = e.s; this.lastModified = e.m; this.type = typeOf(name); }
  async blob() {
    const r = await tx('readonly', (m, d) => d.get(this.path));
    if (!r) throw domError('NotFoundError', `“${this.path}” is not there`);
    return new Blob([r.bytes], { type: this.type || 'application/octet-stream' });
  }
  async arrayBuffer() { return (await this.blob()).arrayBuffer(); }
  async text() { return (await this.blob()).text(); }
  stream() { throw domError('NotSupportedError', 'Read it with text(), arrayBuffer() or blob()'); }
}

class Writable {
  constructor(h) { this.h = h; this.parts = []; }
  async write(data) {
    if (data instanceof StoredFile) data = await data.blob();
    else if (data && typeof data === 'object' && 'type' in data && data.type === 'write') data = data.data;
    this.parts.push(data);
  }
  async close() {
    const p = this.h.path, bytes = await new Blob(this.parts).arrayBuffer(), now = Date.now();
    await tree();
    const e = list.get(p);
    if (e && e.d) throw domError('TypeMismatchError', `“${p}” is a folder`);
    const parents = missingParents(p, now), rec = { p, d: false, s: bytes.byteLength, m: now };
    await tx('readwrite', (m, d) => { for (const f of parents) m.put(f); m.put(rec); d.put({ p, bytes }); });
    for (const f of parents) list.set(f.p, f);
    list.set(p, rec); kids = null;
  }
  async abort() { this.parts = []; }
}

class Handle {
  constructor(kind, path, name) { this.kind = kind; this.path = path; this.name = name; }
  async isSameEntry(o) { return !!o && o instanceof Handle && o.kind === this.kind && o.path === this.path; }
  async queryPermission() { return 'granted'; }
  async requestPermission() { return 'granted'; }
  async move(a, b) {
    const dest = typeof a === 'string' ? null : a, name = checkName(typeof a === 'string' ? a : b ?? this.name);
    const from = this.path, to = join(dest ? dest.path : dirOf(from), name);
    if (to === from) return;
    if (under(to, from)) throw domError('InvalidModificationError', 'A folder cannot go inside itself');
    await tree();
    if (!list.has(from)) throw domError('NotFoundError', `“${from}” is not there`);
    if (dirOf(to) && !(list.get(dirOf(to)) || {}).d) throw domError('NotFoundError', `“${dirOf(to)}” is not there`);
    const target = list.get(to);
    if (target && (target.d || this.kind === 'directory')) throw domError('InvalidModificationError', `“${to}” is already there`);
    const moved = [...list.values()].filter(e => under(e.p, from));
    await tx('readwrite', (m, d) => {
      for (const e of moved) {
        const np = to + e.p.slice(from.length);
        m.delete(e.p); m.put({ ...e, p: np });
        if (!e.d) {
          // Move the bytes in the same transaction: read, then write under the new path.
          const r = d.get(e.p);
          r.onsuccess = () => { if (r.result) { d.delete(e.p); d.put({ p: np, bytes: r.result.bytes }); } };
        }
      }
    });
    for (const e of moved) list.delete(e.p);
    for (const e of moved) list.set(to + e.p.slice(from.length), { ...e, p: to + e.p.slice(from.length) });
    kids = null;
    this.path = to; this.name = name;
  }
}

class FileHandle extends Handle {
  constructor(path, name) { super('file', path, name); }
  async getFile() {
    const e = (await tree()).get(this.path);
    if (!e || e.d) throw domError('NotFoundError', `“${this.path}” is not there`);
    return new StoredFile(this.path, this.name, e);
  }
  async createWritable() { return new Writable(this); }
}

class DirHandle extends Handle {
  constructor(path, name) { super('directory', path, name); }
  async *entries() {
    await tree();
    if (this.path && !list.has(this.path)) throw domError('NotFoundError', `“${this.path}” is not there`);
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
      const now = Date.now(), rows = [...missingParents(p, now), { p, d: true, s: 0, m: now }];
      await tx('readwrite', m => { for (const r of rows) m.put(r); });
      for (const r of rows) list.set(r.p, r);
      kids = null;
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
    await tree();
    const e = list.get(p);
    if (!e) throw domError('NotFoundError', `“${p}” is not there`);
    const gone = [...list.keys()].filter(k => under(k, p));
    if (e.d && gone.length > 1 && !recursive) throw domError('InvalidModificationError', `“${p}” is not empty`);
    await tx('readwrite', (m, d) => { for (const k of gone) { m.delete(k); d.delete(k); } });
    for (const k of gone) list.delete(k);
    kids = null;
  }
  async resolve(h) {
    if (!h) return null;
    if (!this.path) return h.path.split('/');
    return h.path.startsWith(this.path + '/') ? h.path.slice(this.path.length + 1).split('/') : h.path === this.path ? [] : null;
  }
}

// Fails early (and clearly) when IndexedDB cannot be used, e.g. in some private windows.
export async function openBrowserFolder(name) {
  await tree();
  forget();
  return new DirHandle('', name);
}
