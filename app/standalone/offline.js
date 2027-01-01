/* The standalone app's stand-in for ../web/editor/offline.js: everything is saved locally, so there
   is no queue of writes waiting for a server. */
export const isNetError = () => false;
export const waiting = () => false;
export const count = () => 0;
export const queued = () => null;
export const isOffline = () => false;
export function noteKnown() {}
export function moveKnown() {}
export function startOffline() {}
export async function enqueue() {}
export function forget() {}
export function sync() {}
export async function beforeLogout() { return true; }
export async function settle() {}
