/* The read-mode site: the repository as documentation.

   Routes (G10): /docs/<path> (a page; a folder ends in "/"), /search?q=…, /tags/ and /tags/<tag>,
   /changes (what's new, news.js), /health (what needs attention, health.js) and /reviews (drafts in
   review, reviews.js; /reviews/<branch> is one of them).
   An address where nothing is any more goes on to where its page moved to.
   Pages are rendered here with the editor's own Markdown parser and Mermaid renderer. Data comes
   from /api/site/*: viewers read main, editors their own working copy (drafts marked).

   Every name, title and snippet from the server reaches the page as text (textContent) or through
   MD.parse, which escapes raw HTML. Links are rewritten to site addresses, pictures to
   /api/site/raw (served inline only for the safe picture types), and remote pictures stay blocked. */

import { MD } from '../editor/md.js';
import { diagrams, renderMarkdown } from '../editor/render.js';
import { diffLines } from '../editor/diff.js';
import { withoutComments } from '../editor/comments.js';
import { byWhom, comparison, plural, unseen } from '../editor/compare.js';
import { accountMenu, readOnlyNote } from '../editor/account.js';
import { api, config, logoutNow, session } from '../editor/api.js';
import { answered, newAnswers, openAnswer, verdict } from '../editor/answer.js';
import { reviewPath } from '../editor/askreview.js';
import { bridge } from '../editor/bridge.js';
import { versionText } from '../editor/merge.js';
import { waitingCount } from '../editor/queuedb.js';
import { setupNews } from './news.js';
import { dateOf, healthPage, overdue } from './health.js';
import { branchBar, homeOf, nameOf, openBranches, shortOf } from './branches.js';
import { mark, places } from './marks.js';
import { reviewsPage } from './reviews.js';
import { overText, stuckText, whoseDraft } from '../editor/guest.js';
import { hostName } from '../hosts.js';

const root = document.getElementById('site');
const hasEditor = !!document.getElementById('app');   // the editor's page; viewers get the site alone
const isEditor = session.user.role === 'editor' && hasEditor;
const repoName = config.title || (config.upstream || '').split('/').filter(Boolean).pop() || config.name || 'Documents';
const canEdit = () => isEditor && !(opened && opened.readonly);   // another branch may be open, to read
let opened = null, going = false;   // what is open; whether this page is going somewhere else itself
let nav = null, byUrl = new Map(), order = [], current = null, navOpen = new Set();

/* ---------- small DOM helpers ---------- */
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'text') e.textContent = v;
    else if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? '' : String(v));
  }
  e.append(...kids.flat().filter(k => k != null && k !== false));
  return e;
}
const icon = (name, cls = 'ic') => {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  s.setAttribute('class', cls); s.setAttribute('aria-hidden', 'true');
  const u = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  u.setAttribute('href', '#i-' + name);
  s.append(u);
  return s;
};

// replaceChildren, minus the null and false that conditional parts leave (they would show as text).
const fill = (node, ...kids) => node.replaceChildren(...kids.flat().filter(k => k != null && k !== false));
/* ---------- paths and addresses ---------- */
const dirOf = p => p.slice(0, Math.max(0, p.lastIndexOf('/')));
const baseOf = p => p.slice(p.lastIndexOf('/') + 1);
const isLanding = p => /^(readme|index)\.md$/i.test(baseOf(p));
const enc = p => p.split('/').map(encodeURIComponent).join('/');
// Addresses compare decoded, one segment at a time (browsers and the server escape differently).
const norm = u => u.split('/').map(x => { try { return decodeURIComponent(x); } catch { return x; } }).join('/');
function urlOf(path) {
  const page = nav && nav.pages[path];
  return page ? page.url : urlAt(path);
}
function urlAt(path) {
  const d = dirOf(path);
  return isLanding(path) ? folderUrl(d) : '/docs/' + enc(path.replace(/\.md$/i, ''));
}
const folderUrl = dir => '/docs/' + (dir ? enc(dir) + '/' : '');
function resolvePath(fromDoc, target) {
  let t = target.split('#')[0].split('?')[0];
  try { t = decodeURIComponent(t); } catch { /* keep it */ }
  const parts = [];
  for (const s of ((t.startsWith('/') ? '' : dirOf(fromDoc)) + '/' + t).split('/')) {
    if (!s || s === '.') continue;
    if (s === '..') { if (!parts.length) return null; parts.pop(); } else parts.push(s);
  }
  return parts.join('/');
}
const rawUrl = p => '/api/site/raw?path=' + encodeURIComponent(p);
const isFolderPath = p => nav.folders.has(p);

/* ---------- loading ---------- */
async function loadNav() {
  nav = await api('GET', '/api/site/nav');
  nav.at = Date.now();
  byUrl = new Map(Object.entries(nav.pages).map(([p, x]) => [norm(x.url), p]));
  nav.folders = new Set();   // folders with pages in the nav
  for (const [p, x] of Object.entries(nav.pages)) if (x.nav) for (let d = dirOf(p); d; d = dirOf(d)) nav.folders.add(d);
  order = [];
  const walk = items => { for (const it of items) { if (it.path) order.push(it.path); walk(it.children || []); } };
  walk(nav.tree);
  const home = Object.keys(nav.pages).find(p => /^(readme|index)\.md$/i.test(p));
  if (home && !order.includes(home)) order.unshift(home);
  if (pubBtn) {
    const asked = !!(nav.on && nav.on.review);
    pubBtn.hidden = !(nav.mine || asked) || !!(nav.on && nav.on.away);   // (somebody else's draft is theirs to publish)
    pubBtn.title = asked ? 'Your changes are in review: see how it stands, or publish them' : 'You have changes that only you see';
    standing = asked ? standing : [];
    showStanding(asked);
    askBtn.hidden = pubBtn.hidden || asked || config.mode === 'local';
  }
  if (isEditor && nav.on) showOpened(nav.on);
  news.refresh();
  countReviews();
}

/* ---------- layout ---------- */
const navEl = el('nav', { class: 'site-tree', 'aria-label': 'Pages' });
const crumbs = el('ol', { class: 'site-crumbs', 'aria-label': 'Location in the repository' });
const docEl = el('div', { class: 'md site-doc' });
const metaEl = el('p', { class: 'site-meta', role: 'note' });
const noteEl = el('div', { class: 'site-notes' });   // it moved here; it is due for a review
const footEl = el('footer', { class: 'site-foot' });
const changesEl = el('div', { class: 'rv-tabs', role: 'region', 'aria-label': 'Changes on this page', hidden: true });   // in somebody's draft
const tocEl = el('nav', { class: 'site-toc', 'aria-label': 'On this page' });
const articleEl = el('article', { class: 'site-article', id: 'siteArticle', tabindex: '-1' }, changesEl, noteEl, metaEl, docEl, footEl);
const search = el('input', { type: 'search', class: 'site-search', placeholder: 'Search the docs', 'aria-label': 'Search the docs', enterkeyhint: 'search' });
const navToggle = el('button', { type: 'button', class: 'site-navbtn', 'aria-label': 'Show pages', 'aria-expanded': 'false', onclick: () => toggleNav() }, icon('sidebar'));
const editBtn = isEditor ? el('button', { type: 'button', class: 'btn primary site-edit', title: 'Edit this page (E)', onclick: () => edit() }, icon('file'), 'Edit') : null;
const pubBtn = isEditor ? el('button', { type: 'button', class: 'btn site-pub', hidden: true, title: 'You have changes that only you see', onclick: () => publishHere() }, icon('upload'), el('span', { text: 'Publish' })) : null;
const askBtn = isEditor ? el('button', { type: 'button', class: 'btn site-ask', hidden: true, title: 'Let others look at your changes before everyone sees them', onclick: () => publishHere(true), text: 'Ask for a review' }) : null;
const branchBtn = isEditor ? el('button', { type: 'button', class: 'br-btn', 'aria-haspopup': 'dialog', hidden: true }, icon('branch'), el('span')) : null;
const guestBar = document.getElementById('guestBar') || el('div');
guestBar.addEventListener('click', e => { const a = e.target.closest('a[href^="/"]'); if (a && !e.ctrlKey && !e.metaKey && !e.shiftKey) { e.preventDefault(); bridge.go(a.getAttribute('href')); } });
const branchBtns = isEditor ? [branchBtn, document.getElementById('branchBtn')].filter(Boolean) : [];
for (const b of branchBtns) b.addEventListener('click', () => openBranches({ ago, go: goTo }));
// The drafts that wait for your review: in the list of pages, and in the top bars.
const hasReviews = isEditor && config.mode !== 'local';
const reviewCount = el('span', { class: 'site-news-count', hidden: true });
const reviewBtn = hasReviews ? el('button', { type: 'button', class: 'rv-btn', hidden: true }) : null;
const reviewBtns = hasReviews ? [reviewBtn, document.getElementById('reviewsBtn')].filter(Boolean) : [];
for (const b of reviewBtns) b.addEventListener('click', () => showReviews());
bridge.reviews = n => {
  if (!hasReviews) return;
  const some = n > 99 ? '99+' : String(n), what = `${n} ${n === 1 ? 'draft waits' : 'drafts wait'} for your review`;
  reviewCount.hidden = !n; reviewCount.textContent = some; reviewCount.title = what;
  for (const b of reviewBtns) { b.hidden = !n; b.title = what; b.setAttribute('aria-label', `Reviews: ${what}`); fill(b, icon('review'), el('span', { text: 'Reviews · ' }), some); }
};
// (The host may have to be asked, which the page doesn't wait for.)
function countReviews() { if (hasReviews) api('GET', '/api/git/reviews?count=1').then(d => {
  bridge.reviews(d.waiting);
  const mine = !!opened && opened.review && !opened.away;
  standing = d.answers; showStanding(mine); showStuck(d.stuck);
  // (while writing, the editor says it)
  const text = mine && document.body.classList.contains('mode-site') && !document.querySelector('dialog[open]') && newAnswers(opened.branch, standing, session.user.account);
  if (text) toast(text, { label: 'Show', fn: () => publishHere() });
}, () => {}); }
if (hasReviews) setInterval(() => { if (document.visibilityState === 'visible' && document.body.classList.contains('mode-site') && nav) countReviews(); }, 90000);
// What was said about your own draft, on the button that leads to its window.
let standing = [];
function showStanding(asked) {
  const how = asked ? verdict(standing) : '';
  fill(pubBtn, icon(how === 'good' ? 'check' : how ? 'comment' : asked ? 'review' : 'upload'), el('span', { text: how === 'good' ? 'Looks good' : how ? 'Changes asked' : asked ? 'In review' : 'Publish' }));
  pubBtn.setAttribute('aria-label', pubBtn.textContent);
  pubBtn.classList.toggle('is-good', how === 'good'); pubBtn.classList.toggle('is-changes', how === 'changes');
}
/* ---------- what you think of a draft in review ---------- */
async function finish(r) {
  const branch = r ? r.branch : opened.branch;
  try {
    if (bridge.flush) await bridge.flush();
    const half = document.body.classList.contains('mode-edit') && bridge.unsent && bridge.unsent();
    if (half) { toast(half); return; }
    if (talk) await talk.flush(!document.body.classList.contains('mode-edit'));
    if (isEditor && await waitingCount()) { await loadEditor(); await bridge.ready; }   // (only it can send them)
    if (bridge.unsaved && await bridge.unsaved()) { toast('Something you wrote is not saved yet. Check your connection, and try again.'); return; }
    r = (await api('GET', '/api/git/reviews?' + new URLSearchParams({ branch }))).reviews[0];
    if (!r) { toast('This draft is not in review any more'); return; }
  } catch (e) { toast(e.message || String(e)); return; }
  const inside = !!opened && opened.away && opened.branch === branch;
  openAnswer({ branch, title: r.title, person: r.person, seen: r.tip, had: r.answers.find(a => a.account === session.user.account) }, {
    flush: bridge.flush,
    done: async (a, who) => {
      try { if (inside) await goTo(''); else if (document.body.classList.contains('mode-site')) { nav = null; await route(false); } } catch { /* they can go there themselves */ }
      toast(answered(a, who));
    } });
}
/* ---------- comments on a draft while reading it (talk.js) ---------- */
const talkBtn = hasReviews ? el('button', { type: 'button', class: 'btn site-talkbtn', hidden: true }, icon('comment'), el('span', { text: 'Comments' }), el('b', { hidden: true })) : null;
let talk = null, loading = null, talkOf = null;
// `page`: what /api/site/page said of the one on the screen; null where there is none that can be commented on.
async function talkAbout(page) {
  talkOf = page && hasReviews && canEdit() && (opened.away || page.draft) ? page : null;
  if (!talk && !talkOf) return;
  try { await (loading ||= import('./talk.js').then(m => { talk = m.setupTalk({ body: root.querySelector('.site-body'), docEl, scroller: root.querySelector('.site-main'), btn: talkBtn, opts: parseOpts, toast, refresh: () => bridge.refresh(), keep: keepPage }); })); } catch (e) { loading = null; console.warn('Comments could not be loaded:', e.message || e); return; }
  const on = opened && opened.away ? opened : null;
  talk.page(talkOf, on ? on.branch : '', !!on);
}
// It waits in this browser with what was typed in the editor, which sends it.
async function keepPage(path, text, of, from) {
  const { called, enqueue } = await import('../editor/offline.js');
  if (of && opened && opened.branch === of) called(of, whoseDraft(opened));
  await enqueue(path, new Blob([text], { type: 'text/markdown' }), of, from);
  loadEditor().catch(() => {});
}
// That page to read, with its comments.
bridge.talk = async path => { nav = null; history.pushState(null, '', urlOf(path)); await route(); if (talk) talk.open(); };
const toastEl = document.getElementById('toast');
let toastTimer = 0;
function toast(msg, action) {
  if (!toastEl) return;
  fill(toastEl, el('span', { text: msg }), action ? el('button', { type: 'button', text: action.label, onclick: () => { toastEl.classList.remove('show'); action.fn(); } }) : null);
  toastEl.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toastEl.classList.remove('show'), Math.max(action ? 6500 : 2800, msg.length * 60));
}
async function showReviews() {
  if (document.body.classList.contains('mode-edit')) { if (bridge.flush) await bridge.flush(); nav = null; }   // as Back to reading
  go('/reviews');
}
const stuckEl = el('div', { class: 'br-bars' });   // something for somebody's draft didn't get there
const barEl = el('div', { class: 'br-bars' });   // another branch is open, or was until now
const followBtn = el('button', { type: 'button', class: 'btn site-follow', hidden: true, onclick: () => { news.toggle(followable()); showFollow(); } }, icon('bell'), el('span'));
const newsCount = el('span', { class: 'site-news-count', hidden: true });
const sideLinks = [el('a', { class: 'site-who site-side-link', href: '/changes' }, icon('history'), el('span', { text: 'What’s new' }), newsCount),
  hasReviews ? el('a', { class: 'site-who site-side-link', href: '/reviews' }, icon('review'), el('span', { text: 'Reviews' }), reviewCount) : null,
  isEditor ? el('a', { class: 'site-who site-side-link', href: '/health' }, icon('check'), el('span', { text: 'Documentation health' })) : null];
const synced = el('p', { class: 'site-synced', hidden: true });
const exportState = el('p', { class: 'site-export-state', role: 'status', hidden: true });
const exportBtn = el('button', { type: 'button', class: 'site-who site-export', title: 'Every page as HTML files with search, in a .zip', onclick: () => exportNow() },
  icon('download'), el('span', { text: 'Download as HTML' }));
const accBtn = el('button', { type: 'button', class: 'acc-btn' });
accountMenu(accBtn, { theme: { get: () => (bridge.theme || reading).get(), set: t => (bridge.theme || reading).set(t) }, logout });
const roBtn = session.user.role === 'viewer' ? el('button', { type: 'button', class: 'site-ro', title: 'Why there is no Edit button' }, 'Read only') : null;
if (roBtn) readOnlyNote(roBtn);

// Just registered: what there is to know before the first change. Shown until it is closed.
function welcome() {
  const KEY = 'docs-editor:welcome';
  let on = false;
  try { on = isEditor && !!sessionStorage.getItem(KEY); } catch { /* no storage */ }
  if (!on) return null;
  const gone = () => { card.remove(); try { sessionStorage.removeItem(KEY); } catch { /* no storage */ } };
  const step = (title, text) => el('li', {}, el('b', { text: title }), el('span', { text }));
  const card = el('section', { class: 'site-welcome', 'aria-labelledby': 'welcomeTitle' },
    el('h2', { id: 'welcomeTitle', text: `Welcome, ${session.user.name || session.user.login}` }),
    el('ol', {}, step('Press Edit', 'on any page, or the E key. You write in the finished page, or in Markdown.'),
      step('It stays a draft', 'and is saved as you type. Readers still see the page as it was.'),
      step('Publish', 'with the button at the top, when it is ready. Then everybody sees it.')),
    el('div', { class: 'site-welcome-act' }, el('button', { type: 'button', class: 'btn primary', text: 'Edit this page', onclick: () => { gone(); edit(); } }),
      el('button', { type: 'button', class: 'btn', text: 'Look around first', onclick: gone })));
  return card;
}

fill(root, 
  el('aside', { class: 'site-side', id: 'siteSide' },
    el('a', { class: 'site-home', href: '/docs/' }, config.logo ? el('img', { class: 'site-own', src: config.logo, alt: '' }) : icon('logo', 'ic site-logo'), el('span', { text: repoName })),
    el('form', { role: 'search', class: 'site-searchform', onsubmit: e => { e.preventDefault(); go('/search?q=' + encodeURIComponent(search.value.trim())); } }, icon('search'), search),
    navEl,
    el('div', { class: 'site-side-foot' }, synced, sideLinks, exportState, exportBtn)),
  el('div', { class: 'site-scrim', onclick: () => toggleNav(false) }),
  el('main', { class: 'site-main' },
    el('header', { class: 'site-bar' }, navToggle, crumbs, el('span', { class: 'site-spacer' }), branchBtn, reviewBtn, followBtn, askBtn, talkBtn, pubBtn, editBtn, roBtn, accBtn),
    barEl, stuckEl,
    welcome(),
    el('div', { class: 'site-body' },
      articleEl,
      tocEl)));

function toggleNav(force) {
  const open = force ?? !root.classList.contains('nav-open');
  root.classList.toggle('nav-open', open);
  navToggle.setAttribute('aria-expanded', String(open));
}

/* ---------- another branch ---------- */
// The mark of a page that differs from main.
const own = () => canEdit() && !(opened && opened.away);   // what is open is your own work
const dot = () => el('span', { class: 'draft-dot', title: own() ? 'Draft: your version, not published yet' : 'Changed in this draft' });
const same = (a, b) => !!a && a.branch === b.branch && a.away === b.away && a.readonly === b.readonly;
function showOpened(on) {
  const was = opened, what = config.mode === 'local' ? 'branch' : 'draft', guest = !!on.away && !on.readonly;
  opened = on;
  if (bridge.guest !== guest) { bridge.guest = guest; if (bridge.view) bridge.view(); }
  fill(guestBar, guest ? branchBar(on, { back: () => goTo(''), writing: true, finish }) : null);
  for (const b of branchBtns) {
    b.hidden = false;
    b.lastElementChild.textContent = shortOf(on);
    b.title = `${nameOf(on)}. Open another ${what}`;
    b.setAttribute('aria-label', `${nameOf(on)}. Open another ${what}`);
    b.classList.toggle('is-away', !!on.away);
  }
  showEdit();
  editBtn.title = on.away ? `Edit this page in ${whoseDraft(on)} (E)` : 'Edit this page (E)';
  const over = (...text) => fill(barEl, el('div', { class: 'br-bar is-over', role: 'status' }, icon('branch'), el('p', { class: 'br-bar-text' }, text),
    el('button', { type: 'button', class: 'btn', text: 'Close', onclick: () => { if (on.ended) sawEnd(on.ended); fill(barEl); } })));
  // (It was published, or is no longer for others to read.)
  if (!on.away && on.ended && !sawEnd.has(on.ended)) over(el('span', { text: overText(on.ended) }));
  else if (was && was.away && !on.away && !going) over(el('strong', { text: nameOf(was) }), el('span', { text: 'is not open any more: it was published, taken back, or you left it in another window. These are your own pages again.' }));
  else if (on.away) fill(barEl, branchBar(on, { pages: order.filter(p => nav.pages[p].draft).map(p => ({ title: nav.pages[p].title, url: urlOf(p) })), back: () => goTo(''), finish }));
  else if (!same(was, on)) fill(barEl);
}
// (About a draft there is nothing to write on the page that is about it: its pages are written in when it is open.)
const aboutReview = () => /^\/reviews(\/|$)/.test(location.pathname);
function showEdit() { if (editBtn) editBtn.hidden = !canEdit() || aboutReview(); }
// What was said about the end of a draft you helped with is said once in this browser.
const SAW = 'docs-editor:ended:' + (session.user ? session.user.account : '');
const sawEnd = d => { try { localStorage.setItem(SAW, String(d.at)); } catch { /* said again, then */ } };
sawEnd.has = d => { if (Date.now() / 1000 - d.at > 7 * 86400) return true; try { return localStorage.getItem(SAW) === String(d.at); } catch { return false; } };
const mac = /Mac|iP(hone|ad|od)/.test(navigator.platform);
const others = 'BroadcastChannel' in window && isEditor ? new BroadcastChannel('docs-editor:' + session.user.account) : null;
if (others) others.onmessage = () => follow();
// Another window went somewhere else, or the server did: all of them have the same one open.
async function follow() {
  if (going || !document.body.classList.contains('mode-site')) { if (!going) await leaveEditor(); return; }
  await stay();
}
// The same address there, if there is something at it; else the start page.
async function stay() {
  nav = null;
  await loadNav();
  const p = norm(location.pathname);
  if (p.startsWith('/docs/') && p !== '/docs/' && !pathForUrl(p) && !isFolderPath(p.slice(6).replace(/\/$/, ''))) history.replaceState(null, '', '/docs/');
  await route(false);
}
// From writing to reading, where that page is not there to write in any more.
async function leaveEditor() {
  const on = await api('GET', '/api/git/status').then(s => s.on, () => null);
  if (on && on.away && document.body.classList.contains('mode-edit')) await bridge.showSite(bridge.activePath ? bridge.activePath() : null);
  else if (on) { nav = null; await loadNav(); }
}
// What the server says while the editor is there to hear it.
let openedAt = null;
bridge.opened = (on, head) => {
  const was = openedAt;
  openedAt = on.away ? head : null;
  if (going || !opened) return;
  if (same(opened, on)) { if (on.away && was && was !== head && document.body.classList.contains('mode-site')) follow().catch(() => {}); }   // somebody added to it
  else if (opened.away || on.away || config.mode === 'local') follow().catch(() => {});
  else showOpened(on);   // your own work has a draft now, or none any more
};
// `path`: the page to go to there, else the one that is on the screen.
async function goTo(id, path = null, stayAt = null) {
  const editing = document.body.classList.contains('mode-edit');
  // A comment that was begun would be left behind.
  const half = editing && bridge.unsent && bridge.unsent();
  if (half) throw new Error(half);
  going = true;
  const slow = setTimeout(() => toast(id ? 'Opening it…' : 'Opening your own pages…'), 700);
  try {
    if (bridge.hold) bridge.hold(true);       // what is typed from here on would be in neither
    if (bridge.flush) await bridge.flush();   // what is typed goes with your own work
    if (talk) await talk.flush(!editing);
    const { status } = await api('POST', '/api/git/open', { json: { branch: id } });
    if (others) others.postMessage(0);
    if (editing && bridge.activePath) path = bridge.activePath();
    if (stayAt) { nav = null; await route(); }
    else if (!editing) { if (path) history.pushState(null, '', urlAt(path)); await stay(); }
    else if (status.on.away) { history.pushState(null, '', path ? urlAt(path) : '/docs/'); await stay(); }
    else { nav = null; if (bridge.taken) await bridge.taken(); await loadNav(); }
  } finally { going = false; clearTimeout(slow); if (bridge.hold) bridge.hold(false); }
}
bridge.openWork = async id => {
  const r = (await api('GET', '/api/git/reviews?' + new URLSearchParams({ branch: id }))).reviews[0];
  await goTo(id, r && r.pages.length ? (r.pages.find(p => p.status !== 'deleted') || r.pages[0]).path : null);
  await edit();
};
/* Something written in a draft of somebody else that was left, and isn't there: said until it is, or closed. */
let stuckShut = '';
function showStuck(list) {
  const d = (list || [])[0], key = d ? `${d.branch} ${d.why}` : '';
  if (!d || key === stuckShut) { if (!d) stuckShut = ''; fill(stuckEl); return; }
  if (stuckEl.dataset.key === key && stuckEl.firstChild) return;
  stuckEl.dataset.key = key;
  const err = el('span', { class: 'br-bar-err', role: 'alert' });
  fill(stuckEl, el('div', { class: 'br-bar is-over', role: 'status' }, icon('upload'), el('p', { class: 'br-bar-text' }, el('span', { text: stuckText(d, hostName(config)) }), err),
    el('button', { type: 'button', class: 'btn', text: 'Open it', onclick: async e => { const b = e.currentTarget; b.disabled = true; try { await bridge.openWork(d.branch); fill(stuckEl); } catch (x) { err.textContent = x.message || String(x); } finally { b.disabled = false; } } }),
    el('button', { type: 'button', class: 'btn', text: 'Close', onclick: () => { stuckShut = key; fill(stuckEl); } })));
}

/* ---------- the nav tree ---------- */
const keyOf = it => it.folder != null ? 'f:' + it.folder : it.path ? 'p:' + it.path : 't:' + it.title;
// Open the branches that lead to the page shown (once per visit, so they can still be closed).
function openTo(items) {
  const here = current && current.path, hereDir = current && current.folder;
  let hit = false;
  for (const it of items) {
    const self = (it.path && it.path === here) || (it.folder != null && it.folder === hereDir);
    const below = openTo(it.children || []);
    if (below || (self && (it.children || []).length)) navOpen.add(keyOf(it));
    if (self || below) hit = true;
  }
  return hit;
}
function renderNav(reveal = false) {
  if (reveal) openTo(nav.tree);
  const here = current && current.path, hereDir = current && current.folder;
  const list = (items, depth) => el('ul', { class: depth ? 'site-sub' : 'site-list', role: depth ? 'group' : null }, items.map(it => {
    const kids = it.children || [];
    const page = it.path ? nav.pages[it.path] : null;
    const isHere = (it.path && it.path === here) || (!it.path && it.folder != null && it.folder === hereDir);
    const label = [el('span', { class: 'site-t', text: it.title || 'Untitled' }),
      page && page.draft ? dot() : null];
    const link = it.path || it.folder != null
      ? el('a', { href: it.path ? urlOf(it.path) : folderUrl(it.folder), class: 'site-link', 'aria-current': isHere ? 'page' : null }, label)
      : el('span', { class: 'site-link site-part' }, label);
    if (!kids.length) return el('li', {}, link);
    const key = keyOf(it), open = navOpen.has(key);
    const tog = el('button', { type: 'button', class: 'site-tog', 'aria-expanded': String(open), 'aria-label': (open ? 'Collapse ' : 'Expand ') + (it.title || ''), 'data-k': key,
      onclick: () => {
        navOpen.has(key) ? navOpen.delete(key) : navOpen.add(key);
        renderNav();
        for (const b of navEl.querySelectorAll('.site-tog')) if (b.dataset.k === key) b.focus();
      } }, icon('chev', 'ic site-chev'));
    return el('li', { class: 'site-folder' + (open ? ' open' : '') }, el('div', { class: 'site-row' }, tog, link), open ? list(kids, depth + 1) : null);
  }));
  const extra = nav.downloads.length ? el('div', { class: 'site-downloads' }, el('p', { class: 'site-dl-head', text: 'Files' }),
    el('ul', { class: 'site-list' }, nav.downloads.slice(0, 200).map(p => el('li', {}, el('a', { class: 'site-link', href: rawUrl(p), download: '', title: p }, icon('download'), el('span', { class: 'site-t', text: baseOf(p) })))))) : null;
  // Viewers read main as this server last fetched it (S3); editors see their own copy.
  synced.hidden = isEditor || !nav.synced;
  if (!synced.hidden) synced.textContent = `Synced with the repository ${ago(nav.synced)}.`;
  fill(navEl, ...[nav.tree.length ? list(nav.tree, 0) : el('p', { class: 'site-empty', text: canEdit() ? 'No pages yet. Use Edit to write the first one.' : 'No pages yet.' }), extra].filter(Boolean));
}

/* ---------- rendering a page ---------- */
function titleToPath(t) {
  const low = t.toLowerCase();
  let best = null;
  for (const [p, x] of Object.entries(nav.pages)) if (x.title.toLowerCase() === low) best = p;
  return best;
}
const parseOpts = () => ({ relImg: true, wiki: t => !!titleToPath(t) });
function render(md, path) {
  const r = MD.parse(md, parseOpts());
  docEl.innerHTML = r.html;   // MD escapes raw HTML; links pass MD.safeUrl
  if (!docEl.querySelector('h1')) {
    const t = nav.pages[path] ? nav.pages[path].title : '';
    if (t) docEl.prepend(el('h1', { class: 'site-h1', text: t }));
  }
  // Pictures from the repository; remote ones stay blocked (they would tell another site who reads).
  for (const im of docEl.querySelectorAll('img[data-rel]')) {
    const p = resolvePath(path, im.dataset.rel);
    im.removeAttribute('data-rel');
    if (p != null) { im.src = rawUrl(p); im.loading = 'lazy'; }
  }
  for (const im of docEl.querySelectorAll('img[data-remote]')) {
    const u = im.getAttribute('data-remote');
    im.replaceWith(el('a', { class: 'site-remote', href: u, target: '_blank', rel: 'noopener noreferrer', title: 'A picture on another site, not loaded here' }, icon('image'), (im.alt || 'Picture') + ' (on another site)'));
  }
  // Links: documents become site addresses, other repo files downloads, outside links open apart.
  for (const a of docEl.querySelectorAll('a[href]')) {
    if (a.classList.contains('wikilink')) {
      const p = titleToPath(a.dataset.wl || '');
      if (p) a.href = urlOf(p) + (a.dataset.wh ? '#' + slugify(a.dataset.wh) : ''); else a.removeAttribute('href');
      continue;
    }
    const href = a.getAttribute('href');
    if (!href || href.startsWith('#')) continue;
    if (/^[a-z][\w+.-]*:|^\/\//i.test(href)) { a.target = '_blank'; a.rel = 'noopener noreferrer'; continue; }
    const p = resolvePath(path, href), frag = href.includes('#') ? '#' + href.split('#')[1] : '';
    if (p == null) continue;
    a.removeAttribute('target'); a.removeAttribute('rel');   // the parser opens every link apart; repo links stay here
    if (nav.pages[p]) a.href = urlOf(p) + frag;
    else if (p === '' || isFolderPath(p.replace(/\/$/, ''))) a.href = folderUrl(p.replace(/\/$/, '')) + frag;
    else if (/\.md$/i.test(p)) a.href = urlOf(p) + frag;   // moved or deleted: its address says which
    else { a.href = rawUrl(p); a.setAttribute('download', ''); }
  }
  for (const t of docEl.querySelectorAll('.tag[data-tag]')) {
    t.replaceWith(el('a', { class: 'tag', href: '/tags/' + encodeURIComponent(t.dataset.tag), text: t.textContent }));
  }
  for (const cb of docEl.querySelectorAll('input[type=checkbox]')) cb.disabled = true;
  for (const b of docEl.querySelectorAll('.cb-copy')) {
    b.addEventListener('click', () => {
      const code = b.closest('.codeblock')?.querySelector('code');
      if (code && navigator.clipboard) navigator.clipboard.writeText(code.textContent).then(() => { b.textContent = 'Copied'; setTimeout(() => { b.textContent = 'Copy'; }, 1500); });
    });
  }
  diagrams(docEl, true);
  return r.headings;
}
const slugify = t => t.toLowerCase().trim().replace(/[^\p{L}\p{N}\s-]/gu, '').replace(/\s+/g, '-');

function renderToc(headings) {
  const hs = headings.filter(h => h.level === 2 || h.level === 3);
  fill(tocEl, ...(hs.length > 1 ? [el('p', { class: 'site-toc-head', text: 'On this page' }),
    el('ul', {}, hs.map(h => el('li', { class: 'l' + h.level }, el('a', { href: '#' + h.id, 'data-h': h.id, text: h.text }))))] : []));
  tocEl.hidden = hs.length < 2;
}

// The TOC marks the section being read.
function spy() {
  const links = [...tocEl.querySelectorAll('a[data-h]')];
  if (!links.length) return;
  const scroller = root.querySelector('.site-main'), top = scroller.getBoundingClientRect().top + 80;
  let cur = links[0];
  for (const a of links) {
    const h = document.getElementById('h-' + a.dataset.h);
    if (h && h.getBoundingClientRect().top <= top) cur = a;
  }
  for (const a of links) a.classList.toggle('here', a === cur);
}

function ago(t) {
  const d = new Date(t * 1000), days = (Date.now() - d) / 864e5;
  const min = Math.round(days * 1440);
  if (min < 2) return 'just now';
  if (min < 60) return `${min} minutes ago`;
  if (days < 1) { const h = Math.round(days * 24); return h === 1 ? 'an hour ago' : `${h} hours ago`; }
  if (days < 2) return 'yesterday';
  if (days < 30) return `${Math.round(days)} days ago`;
  return 'on ' + d.toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' });
}

function setCrumbs(path, folderOnly) {
  const parts = path ? path.split('/') : [];
  const items = [el('li', {}, el('a', { href: '/docs/', text: repoName }))];
  parts.forEach((part, i) => {
    const last = i === parts.length - 1, sub = parts.slice(0, i + 1).join('/');
    items.push(el('li', {}, last && !folderOnly ? el('span', { 'aria-current': 'page', text: part }) : el('a', { href: folderUrl(sub), text: part })));
  });
  fill(crumbs, ...items);
}

function prevNext(path) {
  const i = order.indexOf(path);
  if (i < 0) return null;
  const link = (p, rel) => p ? el('a', { class: 'site-pn ' + rel, href: urlOf(p), rel }, el('span', { class: 'site-pn-dir', text: rel === 'prev' ? 'Previous' : 'Next' }), el('span', { text: nav.pages[p].title })) : el('span');
  return el('div', { class: 'site-pns' }, link(order[i - 1], 'prev'), link(order[i + 1], 'next'));
}

async function showPage(path, compared) {
  const page = await api('GET', '/api/site/page?path=' + encodeURIComponent(path));
  current = { path, folder: null };
  articleEl.classList.toggle('is-draft', page.draft);
  document.title = `${page.title} · ${repoName}`;
  setCrumbs(path);
  fill(metaEl, );
  if (page.draft && !own()) metaEl.append(el('span', { class: 'site-draft', text: page.was && !page.was.from ? 'New page' : 'Changed' }), el('span', { text: `${page.was && !page.was.from ? 'Not published yet.' : 'Not published like this yet.'}${page.updated ? ` Last changed by ${page.updated.name} ${ago(page.updated.at)}.` : ''}` }));
  else if (page.draft) metaEl.append(el('span', { class: 'site-draft', text: 'Draft' }), el('span', { text: `${page.updated ? 'Your version' : 'Your new page'}, ${nav.on && nav.on.review ? 'in review and ' : ''}not published yet.${page.updated ? ` What everyone sees was last changed by ${page.updated.name} ${ago(page.updated.at)}.` : ''}` }));
  else if (page.updated) metaEl.append(el('span', { text: `Last changed by ${page.updated.name} ${ago(page.updated.at)}.` }));
  if (page.updated) metaEl.append(el('a', { href: urlOf(path) + '?history', class: 'site-hist-link', text: 'History' }));
  if (page.owners.length) metaEl.append(el('span', { class: 'site-owners', text: `Looked after by ${page.owners.join(', ')}.` }));
  const late = overdue(page.review);
  if (page.reviewed) metaEl.append(el('span', { text: `Reviewed on ${dateOf(page.reviewed)}.` }));
  if (page.review && !late) metaEl.append(el('span', { text: `Next review by ${dateOf(page.review)}.` }));
  if (late) noteEl.append(el('p', { class: 'site-note late', role: 'note' }, el('strong', { text: `Due for a review since ${dateOf(page.review)}.` }),
    ' It may be out of date.', canEdit() ? [' When you have checked it, set a new ', el('code', { text: 'review:' }), ' date at the top of the page.'] : null));
  metaEl.hidden = !metaEl.childNodes.length;
  renderToc(render(page.text, path));
  const foot = [];
  if (page.was) {
    const changed = order.filter(p => nav.pages[p].draft), next = changed[changed.indexOf(path) + 1];
    if (next && changed.includes(path)) foot.push(el('p', { class: 'rv-next' }, 'Next changed page: ', el('a', { href: urlOf(next), text: nav.pages[next].title })));
    else if (opened.kind === 'review') foot.push(el('p', { class: 'rv-next' }, 'That was the last changed page. ', el('a', { href: reviewPath(opened.branch), text: 'About this review' })));
  }
  if (page.tags.length) foot.push(el('div', { class: 'site-tags' }, el('span', { class: 'site-foot-head', text: 'Tags' }), page.tags.map(t => el('a', { class: 'site-tag', href: '/tags/' + encodeURIComponent(t), text: '#' + t }))));
  if (page.backlinks.length) foot.push(el('div', { class: 'site-backlinks' }, el('span', { class: 'site-foot-head', text: 'Pages that link here' }),
    el('ul', {}, page.backlinks.map(b => el('li', {}, el('a', { href: urlOf(b.path), text: b.title }), b.draft ? dot() : null)))));
  const pn = prevNext(path);
  if (pn) foot.push(pn);
  fill(footEl, ...foot);
  if (page.was) await showChanged(page, compared);
  return compared ? null : page;    // (among marked words there is nothing to select)
}

// A page of somebody's draft: what differs from main is marked in it, or shown by the words (`compared`).
async function showChanged(page, compared) {
  const { since, from } = page.was, address = location.href;
  if (!from && !compared) return;
  const now = withoutComments(page.text), was = from ? await versionText(since, from).then(withoutComments, () => null) : '';
  if (location.href !== address) return;   // gone on meanwhile
  if (was === null) { noteEl.append(el('p', { class: 'site-note late', role: 'note', text: 'What changed on this page could not be read: nothing is marked.' })); return; }
  const url = urlOf(page.path), cmp = comparison(was, now, { plain: true }), all = places(was, now).length, found = compared ? [] : mark(docEl, was, now);
  const tab = (text, href, on) => el('a', { href, 'aria-pressed': String(on), class: 'site-v-tab', text });
  const where = el('span', { role: 'status' }), says = unseen(was, now) || (was === now ? (from === page.path ? 'Only the comments on this page changed.' : 'Only its place changed.') : '');
  articleEl.classList.toggle('is-marked-page', found.length > 0);
  let at = -1;
  const step = () => {
    for (const x of found[at] || []) x.classList.remove('is-at');
    at = (at + 1) % found.length;
    for (const x of found[at]) x.classList.add('is-at');
    found[at][0].scrollIntoView({ block: 'center' });
    where.textContent = `${at + 1} of ${found.length}`;
  };
  const more = all - found.length;
  where.textContent = says || (compared ? plural(all || cmp.changes, 'change') : found.length ? `${plural(found.length, 'change')} marked below${more > 0 ? `, and ${more} in the page’s details` : ''}` : 'Changed in the page’s details only.');
  changesEl.hidden = false;
  fill(changesEl,
    el('div', { class: 'seg', role: 'group', 'aria-label': 'Show' }, tab('The page', url, !compared), tab('What changed', url + '?changes', compared)), where,
    found.length ? el('button', { type: 'button', class: 'btn', text: 'Next change', title: 'Next change (N)', id: 'rvNext', onclick: step }) : null,
    from && from !== page.path ? el('span', {}, 'It was ', el('code', { text: from })) : null);
  if (compared) { fill(docEl, docEl.querySelector('h1'), says ? null : el('div', { class: 'site-diff' }, cmp.box)); tocEl.hidden = true; }
}

// A page's versions (git log, renames followed): each one rendered, or its changes up to now.
async function showHistory(path, commit, mode) {
  const [page, { versions }] = await Promise.all([
    api('GET', '/api/site/page?path=' + encodeURIComponent(path)),
    api('GET', '/api/site/history?path=' + encodeURIComponent(path)),
  ]);
  current = { path, folder: null };
  document.title = `History: ${page.title} · ${repoName}`;
  setCrumbs(path);
  metaEl.hidden = true; tocEl.hidden = true; fill(footEl, );
  const base = urlOf(path) + '?history';
  const v = versions.find(x => x.commit === commit) || versions[0];
  const list = el('ol', { class: 'site-versions' }, versions.map(x => el('li', {},
    el('a', { href: `${base}&v=${x.commit}`, 'aria-current': x === v ? 'true' : null },
      el('span', { class: 'site-v-msg', text: x.message }),
      el('span', { class: 'site-v-meta', text: `${byWhom(x)}, ${ago(x.at)}` + (x.path !== path ? ` (as ${x.path})` : '') })))));
  const head = [el('h1', { text: `History of ${page.title}` }),
    el('p', { class: 'site-empty' }, el('a', { href: urlOf(path), text: 'Back to the page' }))];
  if (!v) { fill(docEl, ...head, el('p', { class: 'site-empty', text: 'No versions yet: this page has not been committed.' })); return; }
  const r = await fetch(`/api/site/version?path=${encodeURIComponent(v.path)}&commit=${v.commit}`, { headers: { 'X-Docs-Editor': '1' }, credentials: 'same-origin' });
  const text = r.ok ? withoutComments(await r.text()) : '';
  const tabs = el('div', { class: 'seg site-v-tabs', role: 'group', 'aria-label': 'Show' },
    el('a', { href: `${base}&v=${v.commit}`, 'aria-pressed': String(mode !== 'changes'), class: 'site-v-tab', text: 'This version' }),
    el('a', { href: `${base}&v=${v.commit}&show=changes`, 'aria-pressed': String(mode === 'changes'), class: 'site-v-tab', text: 'Changes since' }));
  const body = el('div', { class: 'site-v-body' });
  if (mode === 'changes') body.append(changes(text.trimEnd(), withoutComments(page.text).trimEnd()));
  else {
    const md = el('div', { class: 'md site-v-doc' });
    renderMarkdown(md, text, { imageUrl: rel => { const p = resolvePath(v.path, rel); return p == null ? null : `/api/site/version?path=${encodeURIComponent(p)}&commit=${v.commit}`; } });
    for (const a of md.querySelectorAll('a[href]')) if (!/^[a-z][\w+.-]*:|^\/\//i.test(a.getAttribute('href'))) a.removeAttribute('href');
    body.append(md);
  }
  fill(docEl, ...head, el('div', { class: 'site-history' }, list,
    el('section', { class: 'site-v' }, el('div', { class: 'site-v-head' },
      el('p', {}, el('strong', { text: v.message }), el('br'), el('span', { class: 'site-v-meta', text: `${byWhom(v)}, ${new Date(v.at * 1000).toLocaleString()}` })), tabs), body)));
}
// Line changes from a version to the current text, with a little context.
function changes(oldText, newText) {
  const d = diffLines(oldText.split('\n'), newText.split('\n'));
  if (!d.some(x => x[0] !== '=')) return el('p', { class: 'site-empty', text: 'This version is the same as the page now.' });
  const show = new Uint8Array(d.length), C = 3;
  d.forEach((x, i) => { if (x[0] !== '=') for (let k = Math.max(0, i - C); k <= Math.min(d.length - 1, i + C); k++) show[k] = 1; });
  const out = el('div', { class: 'diff site-diff' });
  let gap = 0;
  const flush = () => { if (gap) out.append(el('div', { class: 'gap', text: `${gap} unchanged ${gap === 1 ? 'line' : 'lines'}` })); gap = 0; };
  d.forEach(([op, t], i) => {
    if (!show[i]) { gap++; return; }
    flush();
    out.append(el('div', { class: op === '+' ? 'add' : op === '-' ? 'del' : null, text: t || ' ' }));
  });
  flush();
  return el('div', {}, el('p', { class: 'hist-legend' }, el('span', { class: 'del', text: '− only in this version' }), ' ', el('span', { class: 'add', text: '+ added since' })), out);
}

function folderItems(dir) {
  const items = [];
  for (const [p, x] of Object.entries(nav.pages)) {
    if (x.nav && dirOf(p) === dir && !isLanding(p)) items.push({ title: x.title, url: urlOf(p), draft: x.draft });
  }
  for (const f of nav.folders) {
    if (dirOf(f) !== dir) continue;
    const land = Object.keys(nav.pages).find(p => dirOf(p) === f && isLanding(p));
    items.push({ title: land ? nav.pages[land].title : baseOf(f), url: folderUrl(f), draft: land && nav.pages[land].draft });
  }
  return items.sort((a, b) => a.title.localeCompare(b.title));
}
function showFolder(dir) {
  const title = dir ? baseOf(dir) : repoName;
  current = { path: null, folder: dir };
  document.title = `${title} · ${repoName}`;
  setCrumbs(dir, true);
  metaEl.hidden = true;
  const items = folderItems(dir);
  const files = nav.downloads.filter(p => dirOf(p) === dir);
  fill(docEl, el('h1', { text: title }),
    items.length ? el('ul', { class: 'site-index' }, items.map(x => el('li', {}, el('a', { href: x.url, text: x.title }), x.draft ? dot() : null)))
      : el('p', { class: 'site-empty', text: canEdit() ? 'This folder has no pages yet. Use Edit to write the first one.' : 'This folder has no pages yet.' }),
    files.length ? el('ul', { class: 'site-index' }, files.map(p => el('li', {}, el('a', { href: rawUrl(p), download: '', text: baseOf(p) })))) : null);
  tocEl.hidden = true;
  fill(footEl, );
}

async function showSearch(q) {
  current = { path: null, folder: null };
  search.value = q;
  document.title = `Search: ${q} · ${repoName}`;
  fill(crumbs, el('li', {}, el('a', { href: '/docs/', text: repoName })), el('li', {}, el('span', { 'aria-current': 'page', text: 'Search' })));
  metaEl.hidden = true; tocEl.hidden = true; fill(footEl, );
  if (!q) { fill(docEl, el('h1', { text: 'Search' }), el('p', { class: 'site-empty', text: 'Type words to find in titles, headings, tags and text.' })); return; }
  const { results } = await api('GET', '/api/site/search?q=' + encodeURIComponent(q));
  fill(docEl, el('h1', { text: `Results for “${q}”` }),
    results.length ? el('ol', { class: 'site-results' }, results.map(r => el('li', {},
      el('a', { href: r.url, class: 'site-result-t' }, el('span', { text: r.title }), r.draft ? dot() : null),
      el('code', { class: 'site-result-p', text: r.path }),
      el('p', { class: 'site-result-s', text: r.snippet }))))
      : el('p', { class: 'site-empty', text: `No page mentions “${q}”. Try fewer or different words.` }));
}

function showTags(tag) {
  current = { path: null, folder: null };
  const all = new Map();
  for (const [p, x] of Object.entries(nav.pages)) for (const t of x.tags) { if (!all.has(t)) all.set(t, []); all.get(t).push(p); }
  fill(crumbs, el('li', {}, el('a', { href: '/docs/', text: repoName })), el('li', {}, tag ? el('a', { href: '/tags/', text: 'Tags' }) : el('span', { 'aria-current': 'page', text: 'Tags' })),
    tag ? el('li', {}, el('span', { 'aria-current': 'page', text: '#' + tag })) : null);
  metaEl.hidden = true; tocEl.hidden = true; fill(footEl, );
  document.title = `${tag ? '#' + tag : 'Tags'} · ${repoName}`;
  if (tag) {
    const pages = all.get(tag) || [];
    fill(docEl, el('h1', { text: '#' + tag }), pages.length
      ? el('ul', { class: 'site-index' }, pages.map(p => el('li', {}, el('a', { href: urlOf(p), text: nav.pages[p].title }))))
      : el('p', { class: 'site-empty', text: 'No page has this tag.' }));
  } else {
    fill(docEl, el('h1', { text: 'Tags' }), all.size
      ? el('ul', { class: 'site-tagcloud' }, [...all].sort((a, b) => a[0].localeCompare(b[0])).map(([t, ps]) => el('li', {}, el('a', { class: 'site-tag', href: '/tags/' + encodeURIComponent(t), text: '#' + t }), el('span', { class: 'site-count', text: String(ps.length) }))))
      : el('p', { class: 'site-empty', text: 'No page has tags yet. Write #tag in a page, or tags: in its front matter.' }));
  }
}

function showMissing(gone) {
  current = { path: null, folder: null };
  document.title = `Not found · ${repoName}`;
  setCrumbs('', true);
  metaEl.hidden = true; tocEl.hidden = true; fill(footEl, );
  fill(docEl, el('h1', { text: 'No page at this address' }), el('p', {}, gone ? `It was deleted by ${gone.name} ${ago(gone.at)}. ` : opened && opened.away ? `You are reading ${whoseDraft(opened)}, and this page is not in it. It may be in ${opened.draft ? 'your own draft' : 'the published pages'}. ` : 'It may not be published yet. ',
    el('a', { href: '/docs/', text: 'Go to the start page' }), ' or search for it.'),
    opened && opened.away ? el('p', {}, el('button', { type: 'button', class: 'btn', text: `Back to ${homeOf(opened)}, and look there`, onclick: e => { const b = e.currentTarget; b.disabled = true; goTo('', null, location.pathname).catch(x => { b.disabled = false; b.after(el('span', { role: 'alert', text: ` ${x.message || x}` })); }); } })) : null);
}

/* ---------- old addresses, news and health ---------- */
// Where the page or folder at an address went: {path, url}, {gone: {name, at}} or {}.
async function movedTo(address) {
  try { return await api('GET', '/api/site/moved?address=' + encodeURIComponent(address)); } catch { return {}; }   // an address that can't be a path
}
const plainAddress = a => a.replace(/\.md$/i, '').replace(/(^|\/)(readme|index)$/i, '').replace(/\/$/, '');

// What the Follow button follows: the page shown, or everything in the folder whose page it is ("guide/", "/").
function followable() {
  if (!current) return null;
  if (current.folder != null) return current.folder + '/';
  return current.path == null ? null : isLanding(current.path) ? dirOf(current.path) + '/' : current.path;
}
function showFollow() {
  const what = followable();
  followBtn.hidden = what == null || (what !== '/' && what.endsWith('/') && !isFolderPath(what.slice(0, -1)));
  if (followBtn.hidden) return;
  const on = news.follows(what), all = what === '/' ? 'every page' : what.endsWith('/') ? 'every page in this folder' : 'this page';
  followBtn.setAttribute('aria-pressed', String(on));
  followBtn.title = on ? `Stop following ${all}` : `Follow ${all}: its changes are marked under What’s new`;
  followBtn.lastChild.textContent = on ? 'Following' : what === '/' ? 'Follow all' : what.endsWith('/') ? 'Follow folder' : 'Follow';
}
const news = setupNews({ el, fill, ago, urlOf, folderUrl, isEditor, nav: () => nav,
  onCount: n => { newsCount.hidden = !n; newsCount.textContent = n > 99 ? '99+' : String(n); newsCount.title = `${n} changed ${n === 1 ? 'page' : 'pages'} you follow`; },
  onChange: () => { if (current) showFollow(); } });

async function showListing(title, fillIn) {
  current = { path: null, folder: null };
  document.title = `${title} · ${repoName}`;
  fill(crumbs, el('li', {}, el('a', { href: '/docs/', text: repoName })), el('li', {}, el('span', { 'aria-current': 'page', text: title })));
  metaEl.hidden = true; tocEl.hidden = true; fill(footEl, );
  await fillIn();
}

// A page as it was at a commit, to read: one that somebody's draft deletes is in no branch they could open.
async function oldPage(commit, path) {
  const box = el('div', { class: 'md site-v-doc rv-old' });
  renderMarkdown(box, withoutComments(await versionText(commit, path)), { imageUrl: rel => { const p = resolvePath(path, rel); return p == null ? null : `/api/site/version?path=${encodeURIComponent(p)}&commit=${commit}`; } });
  for (const a of box.querySelectorAll('a[href]')) if (!/^[a-z][\w+.-]*:|^\/\//i.test(a.getAttribute('href'))) a.removeAttribute('href');
  return box;
}
// What is in review, or the one in the address.
async function showReview() {
  if (!hasReviews) {
    fill(docEl, el('h1', { text: 'Reviews' }), el('p', { class: 'site-empty', text: isEditor ? 'In your own checkout there is nobody else whose drafts could wait here.' : 'Drafts in review are for the people who write here. Once one is published you can read it.' }));
    return;
  }
  const name = norm(location.pathname).slice('/reviews/'.length);
  const d = await reviewsPage({ el, fill, docEl, ago, name, me: session.user.account, finish, publish: () => publishHere(), read: oldPage, open: async (r, path, here) => { if (here) go(urlAt(path)); else await goTo(r.id, path); } });
  if (name) fill(crumbs, el('li', {}, el('a', { href: '/docs/', text: repoName })), el('li', {}, el('a', { href: '/reviews', text: 'Reviews' })), el('li', {}, el('span', { 'aria-current': 'page', text: d.reviews.length ? d.reviews[0].title : (d.over && d.over.title) || 'Not in review' })));
  if (name && d.reviews.length) document.title = `${d.reviews[0].title} · Reviews · ${repoName}`;
}

/* ---------- routing ---------- */
// `routing`: ends when the page of the address is on the screen.
let routing = null;
const route = scroll => (routing = showAddress(scroll));
async function showAddress(scroll = true) {
  const u = new URL(location.href);
  if (u.searchParams.has('edit') && isEditor) {
    setMode('edit');   // at once, not the site first
    loadEditor().catch(() => {});   // edit() says so
    if (!nav) { try { await loadNav(); } catch { /* the editor opens without a page */ } }   // the URL's page is looked up in it
    if (!canEdit() || aboutReview()) { u.searchParams.delete('edit'); history.replaceState(null, '', u.pathname + u.search + u.hash); return showAddress(scroll); }
    let path = pathForUrl(u.pathname);
    if (!path && nav && norm(u.pathname).startsWith('/docs/')) path = (await movedTo(norm(u.pathname).slice(6))).path || null;
    await edit(path && nav.pages[path] ? path : null, false);
    return;
  }
  setMode('site');
  toggleNav(false);
  showEdit();
  let page = null;
  const mine = ++routed;
  articleEl.classList.remove('is-draft', 'is-marked-page');
  fill(noteEl);
  changesEl.hidden = true; fill(changesEl);
  try {
    if (!nav) await loadNav();
    let p = norm(u.pathname);
    if (p === '/' || p === '/docs') p = '/docs/';
    if (p === '/search') await showSearch(u.searchParams.get('q') || '');
    else if (p === '/tags/' || p === '/tags') showTags(null);
    else if (p.startsWith('/tags/')) showTags(p.slice(6));
    else if (p === '/changes') await showListing('What’s new', () => news.page(docEl, u.searchParams.get('show') === 'followed', scroll));
    else if (p === '/health') await showListing('Documentation health', () => healthPage({ el, fill, docEl, urlOf, owner: u.searchParams.get('owner') || '', go }));
    else if (p === '/reviews' || p.startsWith('/reviews/')) await showListing('Reviews', showReview);
    else {
      let path = pathForUrl(p), gone = null;
      if (!path && p !== '/docs/' && !(p.endsWith('/') && isFolderPath(p.slice(6, -1)))) {
        const from = p.slice(6), to = await movedTo(from);
        if (location.href !== u.href) return;   // gone on meanwhile
        gone = to.gone;
        if (to.url) {
          history.replaceState(null, '', to.url + u.search + u.hash);
          p = norm(to.url); path = pathForUrl(p);
          if (plainAddress(from) !== plainAddress(to.path)) noteEl.append(el('p', { class: 'site-note', role: 'note' }, `This ${to.path.endsWith('/') ? 'folder' : 'page'} moved here from `, el('code', { text: plainAddress(from) }), '. Links to the old address keep working.'));
        }
      }
      if (path && u.searchParams.has('history')) await showHistory(path, u.searchParams.get('v'), u.searchParams.get('show'));
      else if (path) page = await showPage(path, u.searchParams.has('changes'));
      else if (p.endsWith('/')) {
        const dir = p.slice(6, -1);
        if (!dir || isFolderPath(dir)) showFolder(dir); else showMissing(gone);
      } else showMissing(gone);
    }
  } catch (e) {
    fill(docEl, el('h1', { text: 'This page could not be loaded' }), el('p', { text: e.message || String(e) }));
  }
  if (nav) renderNav(true);
  showFollow();
  if (scroll) scrollToHash();
  spy();
  if (mine === routed) await talkAbout(page);
}
let routed = 0;
function pathForUrl(p) {
  p = norm(p);
  if (p === '/' || p === '/docs') p = '/docs/';
  return byUrl.get(p) || null;
}
function scrollToHash() {
  const h = decodeURIComponent(location.hash.slice(1));
  const target = h && (document.getElementById('h-' + h) || document.getElementById(h));
  if (target) target.scrollIntoView();
  else document.getElementById('siteArticle').closest('.site-main').scrollTo(0, 0);
}
function go(url, replace = false) {
  history[replace ? 'replaceState' : 'pushState'](null, '', url);
  route();
}
root.addEventListener('click', e => {
  const a = e.target.closest('a[href]');
  if (!a || e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || a.target || a.hasAttribute('download')) return;
  const url = new URL(a.href, location.href);
  if (url.origin !== location.origin) return;
  if (url.pathname === location.pathname && url.hash && url.search === location.search) {
    e.preventDefault();
    history.replaceState(null, '', url.hash.startsWith('#h-') ? '#' + url.hash.slice(3) : url.hash);
    scrollToHash();
    return;
  }
  if (/^\/(docs\/|tags\/?|reviews\/|(search|changes|health|reviews)$)/.test(url.pathname)) {
    e.preventDefault();
    if (url.pathname === location.pathname && url.searchParams.has('history') && location.search.includes('history')) { history.replaceState(null, '', url.pathname + url.search); route(false); return; }
    go(url.pathname + url.search + url.hash);
  }
});
addEventListener('popstate', () => route());
let spyQueued = false;
root.querySelector('.site-main').addEventListener('scroll', () => {
  if (spyQueued) return;
  spyQueued = true;
  requestAnimationFrame(() => { spyQueued = false; spy(); });
}, { passive: true });

/* ---------- the static HTML export ---------- */
// Every page as it reads here, with search, in a .zip (export.js, loaded the first time it is used).
let exporting = false;
async function exportNow() {
  if (exporting) return;
  exporting = true; exportBtn.disabled = true;
  const say = t => { exportState.hidden = !t; exportState.textContent = t || ''; };
  try {
    if (bridge.flush) await bridge.flush();   // an editor's last changes are part of it
    const { exportSite } = await import('./export.js');
    const r = await exportSite({ repoName, lang: document.documentElement.lang || 'en', onProgress: say });
    const url = URL.createObjectURL(r.blob), a = el('a', { href: url, download: r.name, hidden: true });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    say(`Downloaded ${r.pages} ${r.pages === 1 ? 'page' : 'pages'}` + (r.files ? ` and ${r.files} ${r.files === 1 ? 'file' : 'files'}` : '')
      + (r.missing ? `. ${r.missing} ${r.missing === 1 ? 'file' : 'files'} could not be read and ${r.missing === 1 ? 'is' : 'are'} left out.` : '.'));
  } catch (e) {
    say('Could not export the site: ' + (e.message || String(e)));
  } finally {
    exporting = false; exportBtn.disabled = false;
  }
}

/* ---------- appearance, and logging out ---------- */
// The theme holds for reading and editing alike. Once the editor is loaded it is the one to ask (bridge.theme).
// The server keeps an editor's settings; about viewers it keeps nothing, so theirs stays in this browser.
const SETTINGS = 'md-editor:settings', THEME = 'docs-editor:theme';
async function settingsNow() { return JSON.parse((await api('GET', '/api/state')).items?.[SETTINGS] || '{}'); }
let kept = Promise.resolve();   // the choices made here are with the server
const reading = {
  now: 'auto',
  get() { return this.now; },
  show(t) {
    this.now = t === 'dark' || t === 'light' ? t : 'auto';
    if (this.now === 'auto') delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = this.now;
  },
  set(t) {
    this.show(t);
    if (isEditor) kept = kept.then(settingsNow).then(s => api('PUT', '/api/state', { json: { set: { [SETTINGS]: JSON.stringify({ ...s, theme: t }) } } })).catch(() => {});
    else try { if (t === 'auto') localStorage.removeItem(THEME); else localStorage.setItem(THEME, t); } catch { /* until the page closes */ }
  },
};
if (!isEditor) try { reading.show(localStorage.getItem(THEME)); } catch { /* no storage */ }

// With changes that may not have reached the server yet, the editor's own way out: it sends them, or asks.
async function logout(everywhere) {
  if (editor || (isEditor && await waitingCount())) await (await import('../editor/backend.js')).logout(everywhere);
  else await logoutNow(everywhere);
}

/* ---------- reading and editing ---------- */
function setMode(mode) {
  document.body.classList.toggle('mode-edit', mode === 'edit');
  document.body.classList.toggle('mode-site', mode === 'site');
}
// The editor is loaded when it is first needed: it reads the whole working copy, which someone who
// only came to read should not have to wait for (nor everyone else on the server).
let editor = null;
// It starts with the settings the server has, so a theme chosen a moment ago goes there first.
const loadEditor = () => (editor ||= kept.then(() => import('../editor/editor.js')));
const wantsEdit = () => new URL(location.href).searchParams.has('edit');
let opening = false;
async function edit(path, push = true) {
  if (!isEditor || opening || (path === undefined && aboutReview())) return;
  if (!canEdit()) { const b = barEl.querySelector('button'); if (b) b.focus(); return; }   // the bar says why, and this is the way back
  opening = true;
  let pushed = false;
  editBtn.disabled = true; editBtn.setAttribute('aria-busy', 'true');
  try {
    if (path === undefined) {   // the page on the screen: pressed before it was there, the one that is coming
      await routing;
      path = current && current.path;
    }
    if (push) { history.pushState(null, '', (path ? urlOf(path) : location.pathname) + '?edit'); pushed = true; }
    await loadEditor();
    if (push) await bridge.ready;   // the page stays readable until then
    if (!wantsEdit()) return;       // gone back meanwhile
    setMode('edit');
    await bridge.ready;
    if (path && wantsEdit()) bridge.openPath(path);
  } catch (e) {
    // No connection, or the server is restarting. A module that failed is not asked for again by the
    // browser: only loading the page again helps.
    console.warn('The editor could not be loaded:', e.message || e);
    setMode('site');
    if (pushed) history.back();
    metaEl.hidden = false;
    fill(metaEl, el('span', { role: 'alert', text: 'The editor could not be loaded. Check your connection, then ' }), el('button', { type: 'button', class: 'btn', text: 'reload this page', onclick: () => location.reload() }));
  } finally {
    opening = false;
    editBtn.disabled = false; editBtn.removeAttribute('aria-busy');
  }
}
bridge.showSite = async path => {
  if (bridge.flush) await bridge.flush();
  nav = null;   // drafts and titles may have changed
  history.pushState(null, '', path ? urlOf(path) : '/docs/');
  await route();
};

bridge.edit = edit;
bridge.home = () => goTo('');
bridge.go = async url => { if (bridge.flush) await bridge.flush(); nav = null; go(url); };
bridge.refresh = async () => { nav = null; await route(false); };
// Publishing without going back to the editor first: its window, over the page.
async function publishHere(ask) {
  askBtn.disabled = pubBtn.disabled = true; pubBtn.setAttribute('aria-busy', 'true');
  try {
    await loadEditor();
    await bridge.ready;
    await bridge.publish(ask);
  } catch (e) {
    console.warn('The editor could not be loaded:', e.message || e);
    metaEl.hidden = false;
    fill(metaEl, el('span', { role: 'alert', text: 'Publishing did not start. Check your connection, and reload this page.' }));
  } finally { askBtn.disabled = pubBtn.disabled = false; pubBtn.removeAttribute('aria-busy'); }
}

// Keys while reading: the hidden editor never sees them (it is on the same page).
addEventListener('keydown', e => {
  if (!document.body.classList.contains('mode-site')) return;
  if (talk && talk.inside(e.target) && /^(Enter|Escape|Tab|Arrow\w+)$/.test(e.key)) return;   // (the comments have keys of their own)
  if (talk && talk.can() && (mac ? e.metaKey : e.ctrlKey) && e.altKey && e.code === 'KeyM') { e.preventDefault(); talk.start(); }
  if (e.target.closest && e.target.closest('dialog') && !e.metaKey && !e.ctrlKey) return;   // the publish window
  const inField = e.target.closest && e.target.closest('input, textarea, select, [contenteditable]');
  if (!inField && !e.metaKey && !e.ctrlKey && !e.altKey) {
    if (e.key === 'e' && isEditor) { e.preventDefault(); edit(); }
    else if (e.key === 'n' && document.getElementById('rvNext')) { e.preventDefault(); document.getElementById('rvNext').click(); }
    else if (e.key === '/') { e.preventDefault(); search.focus(); search.select(); }
  }
  if (e.key === 'Escape' && root.classList.contains('nav-open')) toggleNav(false);
  e.stopImmediatePropagation();
}, true);
// What a window that was closed had kept is sent by another one: that is the editor's job, here too.
const sendKept = () => { if (isEditor && !editor) waitingCount().then(n => { if (n) loadEditor().catch(() => {}); }); };
addEventListener('focus', sendKept);
addEventListener('focus', () => {   // pick up what changed while away (other people's work, own drafts)
  if (!document.body.classList.contains('mode-site') || !nav || Date.now() - (nav.at || 0) < 60000) return;
  nav = null;
  route(false);
});

if (isEditor) {
  settingsNow().then(s => { if (!editor) reading.show(s.theme); }).catch(() => {});
  // Changes made offline before are sent now, whether or not the editor is opened: that is its job.
  sendKept();
}
route();
