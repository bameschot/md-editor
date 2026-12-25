/* Documentation health (/health): pages due for a review, broken links, missing pictures, pages
   nothing links to. The lists come from /api/site/health, for what the reader sees: an editor's
   own drafts count, so what they repair is gone from their list at once. */
import { api } from '../editor/api.js';

const SOON = 60;   // days ahead that a review is announced

const pad = n => String(n).padStart(2, '0');
const isoOf = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
// A review date holds through that day, where the reader is.
export const overdue = date => !!date && date < isoOf(new Date());
export function dateOf(iso) {
  const [y, m, d] = iso.split('-').map(Number), t = new Date(2000, m - 1, d);
  t.setFullYear(y);
  return t.toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' });
}

export async function healthPage({ el, fill, docEl, urlOf, owner, go }) {
  const h = await api('GET', '/api/site/health');
  const soon = new Date(); soon.setDate(soon.getDate() + SOON);
  const parts = [
    { rows: h.review.filter(x => overdue(x.review)), title: 'Due for a review', count: ['page is due for a review', 'pages are due for a review'],
      say: ['Check that the page is still right, then set a new ', el('code', { text: 'review:' }), ' date at the top of it.'], more: x => `since ${dateOf(x.review)}` },
    { rows: h.links, title: 'Broken links', count: ['page has broken links', 'pages have broken links'],
      say: 'There is no page or file where these links point to.', missing: true },
    { rows: h.pictures, title: 'Missing pictures', count: ['page misses a picture', 'pages miss pictures'],
      say: 'The picture files are not in the repository.', missing: true },
    { rows: h.dates, title: 'Dates that can’t be read', count: ['page has a date that can’t be read', 'pages have a date that can’t be read'],
      say: ['Write a date as ', el('code', { text: '2027-06-30' }), ', or ', el('code', { text: '2027-06' }), ' for the end of that month.'], missing: true },
    { rows: h.alone, title: 'Pages nothing links to', count: ['page has no link to it', 'pages have no link to them'],
      say: 'They are in the navigation and in search, but no other page leads to them. That can be fine.' },
    { rows: h.review.filter(x => !overdue(x.review) && x.review <= isoOf(soon)), title: 'Reviews coming up',
      say: `In the next ${SOON} days.`, more: x => `by ${dateOf(x.review)}` },
  ];
  const owners = new Map();   // by lower case: "Ann" and "ann" are one person
  for (const p of parts) for (const x of p.rows) for (const o of x.owners) if (!owners.has(o.toLowerCase())) owners.set(o.toLowerCase(), o);
  const low = owner.toLowerCase();
  if (owner && !owners.has(low)) owners.set(low, owner);
  for (const p of parts) if (owner) p.rows = p.rows.filter(x => x.owners.some(o => o.toLowerCase() === low));

  const row = (p, x) => el('li', {},
    el('a', { href: urlOf(x.path), text: x.title }), x.draft ? el('span', { class: 'draft-dot', title: 'Draft: your version, not published yet' }) : null,
    p.more ? el('span', { class: 'site-h-more', text: ' ' + p.more(x) }) : null,
    x.owners.length ? el('span', { class: 'site-h-owner', text: ` · ${x.owners.join(', ')}` }) : null,
    p.missing ? el('ul', { class: 'site-h-missing' }, x.missing.map(m => el('li', {}, el('code', { text: m })))) : null);
  const counts = parts.filter(p => p.count && p.rows.length).map(p => `${p.rows.length} ${p.count[p.rows.length === 1 ? 0 : 1]}`);
  const pick = owners.size ? el('label', { class: 'site-h-pick' }, 'Looked after by ',
    el('select', { onchange: e => go('/health' + (e.target.value ? '?owner=' + encodeURIComponent(e.target.value) : '')) },
      el('option', { value: '', text: 'everyone' }),
      [...owners].sort((a, b) => a[0].localeCompare(b[0])).map(([k, o]) => el('option', { value: o, selected: k === low, text: o })))) : null;
  fill(docEl, el('h1', { text: 'Documentation health' }),
    el('p', { class: 'site-empty site-h-sum', text: (owner ? '' : `${h.pages} ${h.pages === 1 ? 'page' : 'pages'}. `) + (counts.length ? counts.join(', ').replace(/^./, c => c.toUpperCase()) + '.' : 'Nothing needs attention.') }),
    pick,
    parts.filter(p => p.rows.length).map(p => el('section', { class: 'site-h' },
      el('h2', {}, p.title, ' ', el('span', { class: 'site-count', text: String(p.rows.length) })),
      el('p', { class: 'site-empty' }, p.say),
      el('ul', { class: 'site-index' }, p.rows.map(x => row(p, x))))));
}
