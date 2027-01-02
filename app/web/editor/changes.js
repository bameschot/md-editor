/* The Changes pane: what you changed in the open page, beside the text while you write. The page is
   compared with the version the draft began with, which is what everyone else sees.

   `h` is the editor's side:
     path()            the open page's path; '' for one that was just begun and is not written yet,
                       null when there is none
     text()            its text now
     caret()           the line being written, or null when nobody writes
     go(line, caret)   show that line in the editor; `caret`: and put the caret there
     all(path)         every changed page, in the large view; not there on a branch of your own
     plain()           whether the text is shown without the signs of Markdown, and the changes too
     close() */

import { comparison, el, icon, plural, unseen } from './compare.js';
import { withoutComments } from './comments.js';
import { helping, published } from './git.js';

export function createChanges(pane, h) {
  let on = false, base = null, cmp = null, at = -1, timer = 0, took = 0, asked = 0, drawn = null, alone = false;
  let loading = null, failed = null, retry = 0;   // the page being asked for, and the one that could not be, which is asked for again later
  const count = el('span', { class: 'ch-n' });
  const step = (by, name, text) => el('button', { type: 'button', class: 'icon-btn', 'aria-label': text, title: text, onclick: () => walk(by) }, icon(name));
  const prev = step(-1, 'up', 'Previous change'), next = step(1, 'down', 'Next change');
  const all = el('button', { type: 'button', class: 'ch-all', text: 'All pages', title: 'Every page you changed, in a large view', onclick: () => h.all(h.path()) });
  const body = el('div', { class: 'ch-body', tabindex: 0, role: 'region', 'aria-label': 'What changed', onclick: e => {
    const row = e.target.closest('[data-line]');
    if (!row || !getSelection().isCollapsed) return;   // (a text selected to copy it)
    if (row.dataset.change !== undefined) mark(+row.dataset.change);
    h.go(+row.dataset.line, true);
  } });
  pane.replaceChildren(
    el('div', { class: 'ch-head' }, el('h2', { text: 'Changes' }), count, el('span', { class: 'spacer' }), prev, next, all,
      el('button', { type: 'button', class: 'icon-btn', 'aria-label': 'Close changes', title: 'Close', onclick: () => h.close() }, icon('x'))),
    body);

  const note = text => { cmp = null; at = -1; drawn = null; count.textContent = count.title = ''; prev.disabled = next.disabled = true; body.replaceChildren(el('p', { class: 'ch-none', text })); };
  function mark(n) {
    at = n;
    for (const x of body.querySelectorAll('.is-at')) x.classList.remove('is-at');
    if (cmp && n >= 0) { cmp.at(n); for (const x of body.querySelectorAll(`[data-change="${n}"]`)) x.classList.add('is-at'); }
  }
  // The row in view, not moving when it is already.
  function reveal(row) {
    const r = row.getBoundingClientRect(), b = body.getBoundingClientRect();
    if (r.top < b.top + 4 || r.bottom > b.bottom - 24) body.scrollTop += r.top - b.top - b.height / 3;
  }
  function walk(by) {
    if (!cmp || !cmp.changes) return;
    const n = at < 0 ? (by > 0 ? 0 : cmp.changes - 1) : (at + by + cmp.changes) % cmp.changes;
    mark(n);
    const row = cmp.at(n);
    reveal(row);
    h.go(+row.dataset.line, false);
  }

  const unknown = () => (alone || helping() ? 'it is only on this branch' : 'nobody else sees it until you publish');

  function draw() {
    timer = 0;
    const path = h.path();
    if (!on || path === null || !base || base.path !== path) return;
    const text = h.text();
    const read = h.plain();
    if (drawn && drawn.text === text && drawn.base === base && drawn.read === read) return;
    const t0 = performance.now(), again = drawn && drawn.base === base, top = body.scrollTop;
    drawn = { text, base, read };
    const was = withoutComments(base.text || ''), words = withoutComments(text);
    cmp = comparison(was, words, { plain: read });
    prev.disabled = next.disabled = !cmp.changes;
    at = -1;
    if (!cmp.changes) {
      count.textContent = count.title = '';
      body.replaceChildren(el('p', { class: 'ch-none', text: base.text === null ? `A new page, still empty: ${unknown()}.`
        : (was !== base.text || words !== text) && base.text !== text ? 'Only comments changed in this page.'
        : unseen(base.text, text) || (base.from !== path ? `Only its place changed: it was ${base.from}.` : 'Nothing changed in this page yet. Type, and it shows here.') }));
      took = performance.now() - t0;
      return;
    }
    count.textContent = plural(cmp.changes, 'change');
    count.title = `${plural(cmp.added, 'line')} added, ${cmp.removed} removed`;
    body.replaceChildren(...[base.text === null ? el('p', { class: 'ch-new', text: `A new page: ${unknown()}.` }) : null, cmp.box].filter(Boolean));
    body.scrollTop = again ? top : 0;
    const line = h.caret();
    if (line !== null) {   // what is being written, in view
      const n = cmp.near(line);
      if (n !== null) { mark(n); reveal(body.querySelector(`.add[data-line="${line}"]`) || cmp.at(n)); }
    }
    took = performance.now() - t0;
  }
  async function load() {
    const path = h.path(), mine = ++asked;
    clearTimeout(retry); retry = 0; failed = null; loading = path;
    if (path === null) { loading = base = null; note('There is no page open.'); return; }
    if (!path) { loading = null; base = { path, from: null, since: null, text: null }; draw(); return; }
    if (!base || base.path !== path) { base = null; note('Comparing…'); }
    try {
      const b = await published(path, base);
      if (mine !== asked || h.path() !== path) return;
      if (b !== base) { base = b; drawn = null; }
      draw();
    } catch (e) {
      if (mine !== asked) return;
      if (!base) note(e.message || String(e));   // else the comparison there is stays
      failed = path;
      retry = setTimeout(() => { if (on) load(); }, 5000);
    } finally { if (mine === asked) loading = null; }
  }

  return {
    /* Shown or not, for the page that is open now. */
    set(yes, own) {
      all.hidden = alone = own;
      if (on === yes) { if (on && drawn && drawn.read !== h.plain()) draw(); return; }
      on = yes;
      if (on) load(); else { clearTimeout(timer); clearTimeout(retry); timer = retry = 0; loading = failed = null; asked++; base = null; drawn = null; cmp = null; body.replaceChildren(); }
    },
    /* The text changed, or another page is open, or the open one has another name. Long texts that take long are compared less often. */
    update() {
      if (!on) return;
      const path = h.path();
      if (!base || base.path !== path) { if (loading !== path && failed !== path || path === null) load(); return; }   // once per page, not per letter
      if (!timer) timer = setTimeout(draw, Math.min(2000, Math.max(60, took * 4)));
    },
    /* What it is compared with may be another version: published, updated or discarded. */
    again() { if (on) load(); },
  };
}
