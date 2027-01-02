/* Every page you changed, nearly as large as the window: the pages on the left, what changed on the
   right, and Next change goes on from one page to the next. Opened from the publish window, the
   Changes pane and the menu; `p` is the server's preview (/api/git/publish/preview) and `h` what
   git.js does (see publish.js), with here

     edit(path)        that page in the editor, with its changes beside it
     publish()         the publish window; null when that is what this opened from
     changed(p)        something was discarded, and this is the preview since */

import { withoutComments } from './comments.js';
import { config } from './api.js';
import { comparison, el, icon, plural, unseen } from './compare.js';
import { versionText, versionUrl } from './merge.js';

export const isPage = p => /\.md$/i.test(p);
const isPicture = p => /\.(png|jpe?g|gif|webp|avif)$/i.test(p);   // what the server shows; an .svg is compared as the text it is
const isText = p => isPage(p) || /\.(svg|txt|csv|tsv|json|ya?ml|toml|xml|html?|css|js|mmd)$/i.test(p);
/* "2 pages", or "3 files" when there is more than pages among them. */
export const countOf = (n, paths) => plural(n, paths.every(isPage) ? 'page' : 'file');
export const STATUS = { added: 'New', edited: 'Edited', deleted: 'Deleted', moved: 'Moved', copied: 'Copied' };
export const whereOf = f => (f.from && f.from !== f.path ? `${f.from} → ${f.path}` : f.path);

/* What changed in `f`, one of the files of the preview `p` -> {box, cmp}; cmp (compare.js) for a text. */
export async function changesIn(f, p) {
  const only = text => ({ box: el('p', { class: 'pub-none', text }), cmp: null });
  const before = f.status === 'added' || f.status === 'copied' || !p.since ? null : f.from || f.path, after = f.status === 'deleted' ? null : f.path;
  if (isPicture(f.path)) {
    const pic = (path, commit, label) => path && el('figure', {}, el('img', { src: versionUrl(commit, path), alt: '' }), el('figcaption', { text: label }));
    return { box: el('div', { class: 'pub-pics' }, pic(before, p.since, before === after || !after ? 'Before' : 'Before the move'), pic(after, p.head, 'Now')), cmp: null };
  }
  if (!isText(f.path)) return only('Changes in this kind of file are not shown.');
  const all = await Promise.all([before ? versionText(p.since, before) : '', after ? versionText(p.head, after) : '']), [was, now] = isPage(f.path) ? all.map(withoutComments) : all;
  if (was === now && all[0] !== all[1] && before && after && (was !== all[0] || now !== all[1])) return only('Only comments changed.');
  if (!was && !now) return only(!before ? 'A new page, still empty.' : !after ? 'The page was empty.' : 'The page is empty.');
  if (was === now) return only(f.from ? 'Only its place changed.' : 'The text is the same.');
  if (unseen(was, now)) return only(unseen(was, now));
  const cmp = comparison(was, now, { plain: isPage(f.path) });
  return { box: cmp.box, cmp };
}

/* What everyone sees, in the words of who never heard of a branch; in your own checkout it has its name. */
const local = () => config.mode === 'local';
export const mainName = base => (local() ? base : 'the published version');
const asThere = base => (local() ? `as it is on ${base}` : 'as everyone sees it');

/* What was done and how to take it back: the line under the pages, here and in the publish window. */
export function discarded(f, name, base) {
  return f.status === 'added' ? `${name} is removed.` : f.status === 'deleted' ? `${name} is back.` : `${name} is ${asThere(base)} again.`;
}
export const discardTitle = (f, base) => (f.status === 'added' ? 'Remove this new page' : f.status === 'deleted' ? 'Bring this page back' : `Make this page ${asThere(base)} again`);

let dlg = null, win = null;
/* The draft is at another commit now, `head`: published, or changed from another window. True when this view is open. */
export function allStale(head) { if (dlg) win.stale(head); return !!dlg; }
export function openAll(p, h, path) {
  dlg?.close();
  const base = () => mainName((h.status() || {}).base || 'main');
  let sel = null, cmp = null, at = -1, busy = false, seq = 0;
  let ready = true, todo = 0;   // N and P pressed while a page is still being compared: done after it
  const btn = (text, onclick, attrs = {}) => el('button', { type: 'button', class: 'btn' + (attrs.primary ? ' primary' : ''), text, onclick, ...(attrs.id ? { id: attrs.id } : {}), ...(attrs.title ? { title: attrs.title } : {}) });
  const head = el('h2', { id: 'allHead' }), sub = el('p', { class: 'mg-sub' });
  const find = el('input', { type: 'search', class: 'all-find', placeholder: 'Find a page', 'aria-label': 'Find a page', autocomplete: 'off', oninput: () => { list(); heads(); (find.hidden ? pane : find).focus(); } });
  const files = el('ul', { class: 'mg-files', 'aria-label': 'Changed pages' });
  const pane = el('section', { class: 'mg-pane', tabindex: 0, 'aria-label': 'What changed' });
  const where = el('span', { class: 'all-at', role: 'status' });
  const said = el('p', { class: 'pub-said', role: 'status', hidden: true }), err = el('p', { class: 'pub-error', role: 'alert', hidden: true });
  const body = el('div', { class: 'mg-body' });
  const shown = () => { const q = find.value.trim().toLowerCase(); return q ? p.files.filter(f => `${f.title || ''} ${whereOf(f)}`.toLowerCase().includes(q)) : p.files; };

  function list() {
    const some = shown();
    files.replaceChildren(...some.map(f => el('li', {}, el('button', { type: 'button', class: 'mg-file' + (f === sel ? ' is-sel' : ''), 'data-path': f.path, 'aria-current': f === sel ? 'true' : null, onclick: () => { todo = 0; show(f); body.classList.add('is-page'); pane.focus({ preventScroll: true }); } },
      el('span', { class: 'mg-file-name', text: f.title || f.path }), el('span', { class: 'mg-file-dir', text: whereOf(f) }), el('span', { class: `mg-file-state pub-st is-${f.status}`, text: STATUS[f.status] || 'Edited' })))),
      some.length ? '' : el('li', { class: 'pub-none', text: 'No changed page has that in its name.' }),
      p.more_files && !find.value.trim() ? el('li', { class: 'pub-none', text: `and ${p.more_files.toLocaleString('en')} more, too many to list` }) : '');
  }
  function heads() {
    const n = p.files.length + (p.more_files || 0);
    head.textContent = n ? `${countOf(n, p.files.map(f => f.path))} changed` : p.pr || p.asked ? 'Nothing is left to review' : 'Everything is published';
    sub.textContent = !n ? `Nothing you wrote differs from ${base()}.`
      : p.behind ? `Compared with ${base()} as your draft knows it. Others published ${plural(p.behind, 'change')} since, which you don’t see here.`
        : `Compared with ${base()}, which is what everyone sees.`;
    find.hidden = n < 10 && !find.value;
    body.classList.toggle('is-none', !n);
    for (const b of [prev, next]) b.disabled = !n;
    if (go) go.hidden = !n;
  }

  /* ---- one page ---- */
  async function show(f, from = 1) {
    const mine = ++seq;
    sel = f; cmp = null; at = -1; ready = false; where.textContent = '';
    for (const b of files.querySelectorAll('.mg-file')) {
      const on = b.dataset.path === f.path;
      b.classList.toggle('is-sel', on);
      if (on) { b.setAttribute('aria-current', 'true'); b.scrollIntoView({ block: 'nearest' }); } else b.removeAttribute('aria-current');
    }
    const name = f.title || f.path, out = el('div', { class: 'all-diff pub-diff' }, el('p', { class: 'pub-none', text: 'Comparing…' }));
    const drop = btn('Discard', () => work(async () => {
      const what = await h.discard(f.path);
      await again();
      say(discarded(f, name, base()), b => work(async () => { await h.undo(what); await again(f.path); }, b));
    }, drop), { title: discardTitle(f, base()) });
    drop.setAttribute('aria-label', `Discard the changes in ${name}`);
    pane.replaceChildren(el('div', { class: 'mg-file-head' },
      el('button', { type: 'button', class: 'icon-btn all-back', 'aria-label': 'All changed pages', onclick: () => { body.classList.remove('is-page'); files.querySelector('.is-sel')?.focus(); } }, icon('chev')),
      el('div', { class: 'all-name' }, el('h3', { text: name }), el('code', { text: whereOf(f) })), where,
      h.edit && isPage(f.path) && f.status !== 'deleted' ? btn('Edit this page', () => { close(); h.edit(f.path); }, { title: 'In the editor, with its changes beside it' }) : null, drop), out);
    pane.scrollTop = 0;
    if (!mineHasFocus()) pane.focus({ preventScroll: true });   // it was on something that is gone
    try {
      const r = await changesIn(f, p);
      if (mine !== seq) return;
      out.replaceChildren(r.box);
      cmp = r.cmp;
      if (cmp) {
        at = from > 0 ? 0 : cmp.changes - 1;
        mark(from < 0);
      }
    } catch (x) { if (mine === seq) out.replaceChildren(el('p', { class: 'pub-none', text: x.message || String(x) })); }
    if (mine !== seq) return;
    ready = true;
    while (todo && ready) { const by = Math.sign(todo); todo -= by; walk(by); }
  }
  function mark(scroll) {
    for (const x of pane.querySelectorAll('.is-at')) x.classList.remove('is-at');
    const row = cmp.at(at);
    for (const x of pane.querySelectorAll(`[data-change="${at}"]`)) x.classList.add('is-at');
    where.textContent = cmp.changes === 1 ? '1 change' : `Change ${(at + 1).toLocaleString('en')} of ${cmp.changes.toLocaleString('en')}`;
    if (scroll) pane.scrollTop += row.getBoundingClientRect().top - pane.getBoundingClientRect().top - pane.clientHeight / 4;
  }
  // The next change in this page, or the first one of the next page.
  function walk(by) {
    if (!p.files.length || busy) return;
    if (!ready) { todo += by; return; }
    if (cmp && at + by >= 0 && at + by < cmp.changes) { at += by; mark(true); return; }
    const some = shown().length ? shown() : p.files, i = some.indexOf(sel);
    show(some[i < 0 ? (by > 0 ? 0 : some.length - 1) : (i + by + some.length) % some.length], by);
    body.classList.add('is-page');
  }

  /* ---- what can be done ---- */
  async function work(fn, b) {
    if (busy) return;
    busy = true; err.hidden = true;
    if (b) b.disabled = true;
    try { await fn(); } catch (x) { if (mine.open) { err.textContent = (x && x.message) || String(x); err.hidden = false; } else h.toast((x && x.message) || String(x)); }
    finally { busy = false; if (b) b.disabled = false; }
  }
  async function again(want) {
    const i = Math.max(0, p.files.indexOf(sel));
    p = await h.preview();
    if (h.changed) h.changed(p);
    said.hidden = true;
    heads();
    const f = p.files.find(x => x.path === want) || p.files[Math.min(i, p.files.length - 1)];
    if (find.value && !shown().includes(f)) { find.value = ''; heads(); }   // the search has nothing left, or not this one
    sel = f || null; todo = 0;
    list();
    if (f) await show(f); else { seq++; pane.replaceChildren(); }
  }
  function say(text, undo) {
    said.replaceChildren(el('span', { text }), el('button', { type: 'button', class: 'pub-undo', text: 'Undo', onclick: e => undo(e.currentTarget) }));
    said.hidden = false;
    said.querySelector('button').focus();
  }

  const close = () => mine.close();
  const mineHasFocus = () => mine.contains(document.activeElement) && document.activeElement !== mine;
  const prev = el('button', { type: 'button', class: 'icon-btn', id: 'allPrev', 'aria-label': 'Previous change', title: 'Previous change (P)', onclick: () => walk(-1) }, icon('up'));
  const next = el('button', { type: 'button', class: 'icon-btn', id: 'allNext', 'aria-label': 'Next change', title: 'Next change (N)', onclick: () => walk(1) }, icon('down'));
  const go = h.publish ? btn(p.pr || p.asked ? 'In review' : 'Publish', () => { close(); h.publish(); }, { primary: true, id: 'allPublish' }) : null;
  body.append(el('nav', { class: 'mg-side', 'aria-label': 'Changed pages' }, find, files), pane);
  const mine = dlg = el('dialog', { class: 'merge-dlg all-dlg', 'aria-labelledby': 'allHead' },
    el('header', { class: 'mg-head' }, el('div', {}, head, sub), el('div', { class: 'mg-actions' }, prev, next, go, btn('Close', close, { id: 'allClose' })), said, err), body);
  mine.addEventListener('keydown', e => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.target.closest('input')) return;
    const by = { n: 1, p: -1 }[e.key.toLowerCase()];
    if (by) { e.preventDefault(); walk(by); }
  });
  mine.addEventListener('close', () => { seq++; mine.remove(); if (dlg === mine) dlg = null; });
  document.body.append(mine);
  win = { stale: head => { if (!busy && p.head !== head) work(() => again(sel && sel.path)); } };
  heads(); list();
  mine.showModal();
  const first = p.files.find(f => f.path === path);
  if (first) body.classList.add('is-page');
  if (p.files.length) show(first || p.files[0]);
  pane.focus({ preventScroll: true });
  return mine;
}
