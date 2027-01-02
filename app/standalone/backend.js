/* The standalone app's stand-in for ../web/editor/backend.js: the editor with no server.

   - session: one local user (there is no login; the browser profile is the boundary).
   - store: the editor's settings and per-workspace metadata in localStorage, under this app's own
     keys. Every app on the same site (all of a GitHub user's Pages projects share one origin) shares
     localStorage, so md-editor's own `md-editor:*` keys are never touched: they become `docs-editor:*`.
   - root: browser storage, a folder kept in IndexedDB (idbfs.js). Folders on disk are opened by the
     editor itself (showDirectoryPicker), as in md-editor.

   tools/build_standalone.py puts this file in place of the server's backend.js. */

import { openBrowserFolder } from './idbfs.js';

export const enterWork = () => false;   // no branches
export const workChanges = () => false;
export const workNow = () => '';
export async function keep() {}
export function forgetListing() {}   // the server's file listing cache; browser storage has its own
export const filesMark = () => 0;
export const filesKnown = () => false;   // nothing announces changes made elsewhere: keep looking
export const standalone = true;
export const config = { mode: 'standalone' };
export const session = { user: { account: 'standalone', login: 'you', name: '', role: 'editor' }, csrf: '' };
export async function api() { throw new DOMException('There is no server in the standalone app', 'NotSupportedError'); }
export async function logout() {}
export async function flushStore() {}

/* ---------- Settings, in localStorage (or only in memory where it cannot be used) ---------- */
const key = k => 'docs-editor:' + String(k).replace(/^md-editor:/, '');
const memory = new Map();
let ls = null;
try { ls = window.localStorage; ls.setItem(key('probe'), '1'); ls.removeItem(key('probe')); }
catch { ls = null; }
export const store = {
  getItem(k) { if (!ls) return memory.has(k) ? memory.get(k) : null; return ls.getItem(key(k)); },
  setItem(k, v) { v = String(v); if (!ls) { memory.set(k, v); return; } ls.setItem(key(k), v); },   // a full storage throws, as localStorage does
  removeItem(k) { if (!ls) { memory.delete(k); return; } ls.removeItem(key(k)); },
};

/* ---------- Browser storage ---------- */
export let root;
try { root = await openBrowserFolder('Browser storage'); }
catch (e) {
  document.body.textContent = 'Docs Editor keeps its pages in this browser’s IndexedDB, which is not available here'
    + ' (a private window may block it). Open it in a normal window. ' + (e && e.message ? '(' + e.message + ')' : '');
  throw e;
}
// Ask the browser to keep this site's data when space runs low (granted silently to installed apps
// and often-used sites; nothing is shown either way).
if (navigator.storage && navigator.storage.persist) navigator.storage.persisted().then(p => p || navigator.storage.persist()).catch(() => {});
if (!ls) setTimeout(() => console.warn('localStorage is unavailable: settings last only until this tab closes.'), 0);
