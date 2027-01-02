/* The branch menu: which one is open, above the pages and in the editor; the list to choose another
   from; and the bar that says so while that isn't your own work.

   The server says what there is to choose (server/branches.py): somebody's draft that was not sent for
   review is not in it. Everything from there reaches the page as text. */

import { api, config } from '../editor/api.js';
import { reviewPath } from '../editor/askreview.js';
import { el, icon, plural } from '../editor/compare.js';
import { hostName } from '../hosts.js';

const whose = name => `${name}’s`;
const local = config.mode === 'local';   // your own checkout, where branches go by their names
/* What is open, in words: {kind, title, person, branch}. */
export function nameOf(on) {
  if (on.kind === 'review') return `${on.person ? whose(on.person) + ' draft' : 'A draft'}: ${on.title}`;
  const draft = on.readonly ? 'An earlier draft of yours' : 'Your draft';
  return on.kind === 'main' ? `${local ? on.branch : 'The published pages'}, as everybody reads ${local ? 'it' : 'them'}` : on.kind === 'draft' ? (local ? `${on.title || 'Your draft'} (${on.branch})` : on.title || draft) : `The branch ${on.branch}`;
}
/* The same short, for the button. */
export const shortOf = on => (on.kind === 'review' ? `${on.person ? whose(on.person) + ' draft' : on.title}` : on.kind === 'draft' ? (on.readonly ? 'Earlier draft' : 'Your draft') : on.kind === 'main' && !local ? 'Published' : on.branch || 'No branch');
export const homeOf = on => (on.draft ? 'your draft' : 'your pages');

const FILTERS = [['all', 'All', () => true], ['waiting', 'Waiting for me', b => b.waiting], ['mine', 'Mine', b => b.mine || b.id === '']];
let open = null;

/* The list. `h`: { ago, go(id): opens one (it may throw what went wrong) }. */
export function openBranches(h) {
  if (open) return;
  let data = null, filter = 'all', at = -1, shown = [], busy = false, fresh = false, asked = '', timer = 0, seq = 0;
  const say = el('p', { class: 'br-say', role: 'status' }), err = el('p', { class: 'br-err', role: 'alert', hidden: true });
  const list = el('ul', { class: 'br-list', id: 'brList', role: 'listbox', 'aria-label': local ? 'Branches' : 'Drafts' });
  const field = el('input', { type: 'search', class: 'br-search', placeholder: local ? 'Person, title, branch or page' : 'Person, title or page', role: 'combobox', 'aria-label': local ? 'Search the branches' : 'Search the drafts',
    'aria-controls': 'brList', 'aria-expanded': 'true', 'aria-autocomplete': 'list', autocomplete: 'off', spellcheck: 'false', enterkeyhint: 'go' });
  const chips = el('div', { class: 'seg br-filters', role: 'group', 'aria-label': 'Show' }, FILTERS.map(([id, text]) => el('button', { type: 'button', 'data-f': id, text, onclick: () => { filter = id; at = -1; render(); } })));
  const dlg = open = el('dialog', { class: 'br-dlg', 'aria-labelledby': 'brHead' },
    el('div', { class: 'dlg-head' }, el('h2', { id: 'brHead', text: local ? 'Open a branch' : 'Open a draft' }), el('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Close', onclick: () => dlg.close() }, icon('x'))),
    el('div', { class: 'br-top' }, field, chips), err, list, say);

  const words = () => field.value.toLowerCase().split(/\s+/).filter(Boolean);
  const textOf = b => `${b.branch} ${b.title} ${b.person} ${b.id === '' ? 'your draft' : ''}`.toLowerCase();
  const title = b => (b.id === '' && b.kind === 'draft' ? b.title || 'Your draft' : b.kind === 'main' ? (local ? b.branch : 'Published pages') : b.title || b.branch);
  // Which pages it is about; with a search, one that was looked for comes first.
  function pages(b, ws) {
    if (b.kind === 'main') return b.id === '' ? 'Your own pages: you have no draft' : 'As everybody reads it';
    if (!b.count) return 'No changes';
    const hit = b.pages.filter(p => ws.some(w => p.toLowerCase().includes(w))), first = [...hit, ...b.pages.filter(p => !hit.includes(p))].slice(0, 2);
    return first.join(', ') + (b.count > first.length ? ` and ${b.count - first.length} more` : '');
  }
  function row(b, i, ws) {
    const here = b.id === data.now, badge = (text, cls = '') => el('span', { class: 'br-badge ' + cls, text });
    const sub = [b.id === '' && b.kind === 'draft' ? null : b.person, local && title(b) !== b.branch ? b.branch : null, b.at && b.kind !== 'main' ? h.ago(b.at) : null].filter(Boolean);
    return el('li', { id: 'br-' + i, role: 'option', class: 'br-row' + (here ? ' is-here' : ''), 'aria-selected': String(i === at), onclick: () => choose(i), onpointermove: () => { if (at !== i) mark(i, false); } },
      el('span', { class: 'br-ic' }, icon(here ? 'check' : b.kind === 'main' ? 'read' : b.kind === 'branch' ? 'branch' : 'file')),
      el('span', { class: 'br-main' }, el('span', { class: 'br-title', text: title(b) }),
        sub.length ? el('span', { class: 'br-sub', text: sub.join(' · ') }) : null, el('span', { class: 'br-sub br-pages', text: pages(b, ws) })),
      el('span', { class: 'br-badges' }, here ? badge('Open now', 'is-here') : null, b.waiting ? badge('Waiting for you', 'is-waiting') : b.review ? badge('In review', 'is-review') : null,
        b.readonly && b.kind !== 'main' ? badge('Read only') : null));
  }
  function render() {
    for (const b of chips.children) {
      const [, text, is] = FILTERS.find(f => f[0] === b.dataset.f), n = data && b.dataset.f === 'waiting' ? data.branches.filter(is).length : 0;
      b.setAttribute('aria-pressed', String(b.dataset.f === filter));
      b.textContent = n ? `${text} · ${n}` : text;
    }
    if (!data) { list.replaceChildren(); say.textContent = 'Looking…'; return; }
    const ws = words(), is = FILTERS.find(f => f[0] === filter)[2], was = shown[at] && shown[at].id;
    shown = data.branches.filter(b => is(b) && ws.every(w => textOf(b).includes(w) || b.pages.some(p => p.toLowerCase().includes(w))));
    at = shown.findIndex(b => b.id === was);
    if (at < 0) at = shown.length ? Math.max(0, ws.length ? 0 : shown.findIndex(b => b.id !== data.now)) : -1;
    list.replaceChildren(...shown.map((b, i) => row(b, i, ws)));
    mark(at);
    const none = filter === 'waiting' ? 'Nothing waits for your review.' : local ? 'No branch has that in its name, title, person or pages.' : 'No draft has that in its title, person or pages.';
    say.textContent = [shown.length ? '' : none, data.error ? 'The host could not say just now which drafts are in review.' : '', data.more ? `${plural(data.more, 'older one')} not shown: search for it.` : '',
      fresh ? '' : 'Looking for new ones…'].filter(Boolean).join(' ');
  }
  function mark(i, scroll = true) {
    at = i;
    [...list.children].forEach((li, k) => li.setAttribute('aria-selected', String(k === i)));
    if (i >= 0) field.setAttribute('aria-activedescendant', 'br-' + i); else field.removeAttribute('aria-activedescendant');
    if (i >= 0 && scroll) list.children[i].scrollIntoView({ block: 'nearest' });
  }
  async function choose(i) {
    const b = shown[i];
    if (!b || busy) return;
    if (b.id === data.now) { dlg.close(); return; }
    busy = true; err.hidden = true; dlg.setAttribute('aria-busy', 'true');
    try { await h.go(b.id); dlg.close(); } catch (e) { err.textContent = e.message || String(e); err.hidden = false; } finally { busy = false; dlg.removeAttribute('aria-busy'); }
  }
  async function load(look) {
    const mine = ++seq, q = asked;
    try {
      const d = await api('GET', '/api/git/branches?' + new URLSearchParams({ ...(q ? { q } : {}), ...(look ? { fresh: 1 } : {}) }));
      if (mine !== seq && data) return;
      data = d; fresh = fresh || look;
      render();
    } catch (e) { if (look || !data) { fresh = true; if (data) render(); else say.textContent = ''; err.textContent = e.message || String(e); err.hidden = false; } }
  }
  field.addEventListener('input', () => {
    at = -1; render();
    // More than the list has: the server looks through them all.
    clearTimeout(timer);
    if (data && (data.more || asked)) timer = setTimeout(() => { asked = field.value.trim().slice(0, 200); load(false); }, 250);
  });
  field.addEventListener('keydown', e => {
    if (e.isComposing) return;
    const step = { ArrowDown: 1, ArrowUp: -1, PageDown: 8, PageUp: -8 }[e.key];
    if (step && shown.length) { e.preventDefault(); mark(Math.abs(step) === 1 ? (at + step + shown.length) % shown.length : Math.min(shown.length - 1, Math.max(0, at + step))); }
    else if (e.key === 'Enter') { e.preventDefault(); choose(at); }
    else if (e.key === 'Escape' && field.value) { e.preventDefault(); e.stopPropagation(); field.value = ''; field.dispatchEvent(new Event('input')); }
  });
  dlg.addEventListener('click', e => { if (e.target === dlg) dlg.close(); });
  dlg.addEventListener('close', () => { clearTimeout(timer); dlg.remove(); open = null; });
  document.body.append(dlg);
  render();
  dlg.showModal();
  field.focus();
  load(false).then(() => { if (open === dlg) load(true); });
}

/* The bar above the pages while something else than your own work is open. `pages`: [{title, url}] that
   differ there from what is published. `back`: to your own work. `writing`: in the editor, without the note and the pages. */
/* `finish`: says what you think of a draft in review. */
export function branchBar(on, { pages = [], back, writing, finish }) {
  const done = finish && on.kind === 'review' && !on.readonly;
  const btn = el('button', { type: 'button', class: 'btn' + (done ? '' : ' primary'), 'aria-label': `Back to ${homeOf(on)}` }, 'Back', el('span', { class: 'br-long', text: ` to ${homeOf(on)}` })), err = el('span', { class: 'br-bar-err', role: 'alert' });
  btn.addEventListener('click', async () => {
    btn.disabled = true; err.textContent = '';
    try { await back(); } catch (e) { err.textContent = e.message || String(e); btn.disabled = false; }
  });
  return el('div', { class: 'br-bar' + (writing ? ' is-writing' : ''), role: 'region', 'aria-label': 'Open draft' }, icon(on.kind === 'review' ? 'review' : 'branch'),
    el('p', { class: 'br-bar-text' }, el('strong', { text: nameOf(on) }), el('span', { text: on.kind === 'main' ? 'Without your changes.' : on.readonly ? 'To read only.' : `${writing ? 'What you write here, comments too,' : 'Select words to comment on them. What you write here'} goes to ${on.person || 'its author'}.` }),
      on.kind === 'review' ? el('a', { href: reviewPath(on.branch), text: 'About this review' }) : null,
      on.pr && /^https:\/\//.test(on.pr.url) ? el('a', { href: on.pr.url, target: '_blank', rel: 'noopener noreferrer', text: `Open on ${hostName(config)}` }) : null, err),
    pages.length ? el('details', { class: 'br-changed' }, el('summary', { text: `${plural(pages.length, 'page')} changed` }), el('ul', { onclick: e => { if (e.target.closest('a')) e.currentTarget.parentElement.open = false; } }, pages.map(p => el('li', {}, el('a', { href: p.url, text: p.title }))))) : null,
    btn, done ? el('button', { type: 'button', class: 'btn primary br-finish', 'aria-label': 'Finish review', onclick: () => finish() }, 'Finish', el('span', { class: 'br-long', text: ' review' }), '…') : null, on.note && !writing ? el('blockquote', { class: 'br-note', 'aria-label': 'Note with the request', text: on.note }) : null);
}
