/* Presence (Q14): who else has a page open in the editor, on its tab, in the sidebar and under its
   title. This page tells the server its active page (only while editing, not while reading the
   site) when it changes and every HEARTBEAT ms; the server sends the others' pages back once, with
   the list's number, and later only what changed, numbered too, over the event stream. After a gap
   in the numbers the whole list is asked for again. Names reach the page through textContent or the editor's esc(). */

import { api, config } from './api.js';
import { onServerEvent } from './git.js';

const HEARTBEAT = 30000;
const pid = Array.from(crypto.getRandomValues(new Uint8Array(12)), b => b.toString(16).padStart(2, '0')).join('');
const on = config.mode !== 'local';   // alone in local mode
let people = [], at = null, early = [], asking = 0, current = null, sent, deps = { onChange: () => {} };

const editing = () => document.body.classList.contains('mode-edit');
function report(force) {
  if (!on) return;
  const path = editing() ? current : null;
  if (!force && path === sent) return;
  sent = path;
  const have = at;
  api('POST', '/api/presence', { json: { pid, path, have } }).then(r => {
    // Lower than what was asked with: the server started over. Lower than now: events have come further since.
    const use = r.people && (at === null || r.n >= at || r.n < have);
    if (use) { people = listed(r.people); at = r.n; }
    const later = early;
    early = [];
    if (later.map(apply).includes(true) || use) deps.onChange();
  }, () => { /* offline: next time */ });
}
const listed = list => (Array.isArray(list) ? list.filter(p => p && typeof p.name === 'string' && typeof p.path === 'string') : []);
// What changed since number n - 1. Whether it changed anything.
function apply(d) {
  if (at !== null && d.n <= at) return false;
  if (at === null || d.n !== at + 1) {   // something in between is missing
    early.push(d);
    if (early.length > 100) early.shift();
    // Not all at once, when everyone missed it.
    if (!asking) asking = setTimeout(() => { asking = 0; if (early.length) report(true); }, 200 + Math.random() * 2000);
    return false;
  }
  at = d.n;
  const add = listed(d.add), gone = listed(d.gone);
  for (const g of gone) {
    const i = people.findIndex(p => p.path === g.path && p.name === g.name);
    if (i >= 0) people.splice(i, 1);
  }
  people.push(...add);
  return add.length + gone.length > 0;
}
onServerEvent('presence', d => { if (apply(d)) deps.onChange(); });

// The editor's active page, whenever it may have changed (cheap when it didn't).
export function setActive(path) {
  current = path || null;
  report(false);
}
// Display names of the others on a page.
export function othersOn(path) {
  if (!path) return [];
  return [...new Set(people.filter(p => p.path === path).map(p => p.name))];
}

export function startPresence(d) {
  deps = d;
  if (!on) return;
  new MutationObserver(() => report(false)).observe(document.body, { attributes: true, attributeFilter: ['class'] });
  setInterval(() => { if (document.visibilityState === 'visible' || sent) report(true); }, HEARTBEAT);
  addEventListener('pagehide', () => {
    api('POST', '/api/presence', { json: { pid, path: null, gone: true }, keepalive: true }).catch(() => {});
  });
  report(true);
}

/* ---------- Showing it ---------- */
const hue = name => { let h = 0; for (const c of name) h = (h * 31 + c.codePointAt(0)) % 360; return h; };
const initials = name => (name.trim().split(/\s+/).map(w => [...w][0] || '').join('').slice(0, 2) || '?').toUpperCase();
export const whoText = names => names.length === 1 ? `${names[0]} has this page open too`
  : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]} have this page open too`;

// Small avatars as HTML, for the editor's string-built rows (esc: the editor's escaper).
export function avatarsHtml(path, esc) {
  const names = othersOn(path);
  if (!names.length) return '';
  const shown = names.slice(0, 2).map(n => `<span class="pres-a" style="--pres-h:${hue(n)}">${esc(initials(n))}</span>`).join('');
  const more = names.length > 2 ? `<span class="pres-a pres-more">+${names.length - 2}</span>` : '';
  return `<span class="pres" title="${esc(whoText(names))}" role="img" aria-label="${esc(whoText(names))}">${shown}${more}</span>`;
}
