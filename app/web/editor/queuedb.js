/* Where the offline queue (offline.js) is kept: an IndexedDB database per account. On its own, so
   that the site can see whether something waits without loading the editor. */

import { session } from './api.js';

const DB = 'docs-editor-queue:' + session.user.account;
export const STORE = 'writes';
let dbp = null;
export function db() {
  if (!dbp) dbp = new Promise((res, rej) => {
    if (!window.indexedDB) { rej(new Error('IndexedDB unavailable')); return; }
    const r = indexedDB.open(DB, 1);
    r.onupgradeneeded = () => r.result.createObjectStore(STORE, { keyPath: 'path' });
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
  return dbp;
}
// How many changes made offline still wait to be sent (0 when that can't be told).
export async function waitingCount() {
  try {
    const d = await db();
    return await new Promise((res, rej) => {
      const r = d.transaction(STORE, 'readonly').objectStore(STORE).count();
      r.onsuccess = () => res(r.result);
      r.onerror = () => rej(r.error);
    });
  } catch { return 0; }
}
