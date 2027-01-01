/* The publish window: the pages you changed (click one to see what changed, or discard it), a
   summary, and Publish now or Ask for review. The same window says so when everything is published,
   when a review is open, and afterwards that everyone can see it, with the way there. Branch,
   commits and backups are under Details.

   The server says what would be published (/api/git/publish/preview); `h` (git.js) does the work:

     send(form)         publish; the server's answer, or null when something else has to come first
     preview()          ask again what would be published
     discard(path)      that page as it is on main again -> what undo() takes
     undo(what)
     act.{check, update, commit}    the buttons under Details
     status(), upstream()           what git.js knows now
     view(path)         read that page
     active()           the page that is open
     reading()          whether the page behind it is the site, not the editor
     toast(text)        for when the window was closed meanwhile
     closed()

   Everything from the server reaches the page through textContent; the pull request link is one
   the server checked to be on the upstream's own host. */

import { config } from './api.js';
import { hostName } from '../hosts.js';
import { diffLines } from './diff.js';
import { versionText, versionUrl } from './merge.js';

export function el(tag, attrs = {}, ...kids) {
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
export const plural = (n, one, many = one + 's') => `${n} ${n === 1 ? one : many}`;
export function ago(t) {
  if (!t) return '';
  const s = Math.max(0, Date.now() / 1000 - t);
  if (s < 45) return 'just now';
  if (s < 90) return 'a minute ago';
  if (s < 3600) return `${Math.round(s / 60)} minutes ago`;
  if (s < 5400) return 'an hour ago';
  if (s < 86400) return `${Math.round(s / 3600)} hours ago`;
  return new Date(t * 1000).toLocaleString();
}
function icon(name) {
  const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), use = document.createElementNS(NS, 'use');
  svg.setAttribute('class', 'ic');
  svg.setAttribute('aria-hidden', 'true');
  use.setAttribute('href', '#i-' + name);
  svg.append(use);
  return svg;
}
const isPage = p => /\.md$/i.test(p);
const isPicture = p => /\.(png|jpe?g|gif|webp|avif)$/i.test(p);   // what the server shows; an .svg is compared as the text it is
/* "2 pages", or "3 files" when there is more than pages among them. */
export const countOf = (n, paths) => plural(n, paths.every(isPage) ? 'page' : 'file');

const STATUS = { added: 'New', edited: 'Edited', deleted: 'Deleted', moved: 'Moved', copied: 'Copied' };
const FIRST = 8;      // pages listed before "Show all"
const MAX_ROWS = 1500;   // lines of a comparison

export function prLink(pr, text) {
  return pr && pr.url && pr.url.startsWith('https://')
    ? el('a', { href: pr.url, target: '_blank', rel: 'noopener noreferrer', text: text || `Open pull request #${pr.number}` })
    : null;
}

/* ---------- What changed in a page ---------- */
// The words of a line that changed, marked in both versions of it.
function words(was, now) {
  const cut = s => s.match(/[\p{L}\p{N}_]+|\s+|[^\p{L}\p{N}_\s]/gu) || [];
  const d = diffLines(cut(was), cut(now));
  const same = d.reduce((n, [op, t]) => n + (op === '=' ? t.trim().length : 0), 0);
  if (same * 3 < Math.max(was.trim().length, now.trim().length)) return null;   // another line altogether
  const side = not => d.filter(([op]) => op !== not).map(([op, t]) => (op === '=' ? t : el('mark', { text: t })));
  return [side('+'), side('-')];
}
function comparison(was, now) {
  const lines = t => (t ? t.replace(/\n$/, '').split('\n') : []);
  const d = diffLines(lines(was), lines(now)), box = el('div', { class: 'diff' }), near = new Uint8Array(d.length);
  d.forEach((x, i) => { if (x[0] !== '=') for (let k = Math.max(0, i - 2); k <= Math.min(d.length - 1, i + 2); k++) near[k] = 1; });
  let gap = 0, rows = 0;
  const skipped = () => { if (gap) box.append(el('div', { class: 'gap', text: `⋯ ${plural(gap, 'unchanged line')}` })); gap = 0; };
  const row = (cls, kids) => { rows++; box.append(el('div', { class: cls }, kids)); };
  for (let i = 0; i < d.length && rows < MAX_ROWS;) {
    if (!near[i]) { gap++; i++; continue; }
    skipped();
    if (d[i][0] === '=') { row(null, d[i][1] || ' '); i++; continue; }
    const out = [], put = [];
    while (i < d.length && d[i][0] !== '=') { (d[i][0] === '-' ? out : put).push(d[i][1]); i++; }
    const pairs = out.length === put.length && out.length < 200 ? out.map((t, k) => words(t, put[k])) : [];
    out.forEach((t, k) => row('del', (pairs[k] && pairs[k][0]) || t || ' '));
    put.forEach((t, k) => row('add', (pairs[k] && pairs[k][1]) || t || ' '));
  }
  skipped();
  if (rows >= MAX_ROWS) box.append(el('div', { class: 'gap', text: 'There is more; the rest is not shown here.' }));
  return box;
}
async function changesIn(f, p) {
  const before = f.status === 'added' || f.status === 'copied' || !p.since ? null : f.from || f.path, after = f.status === 'deleted' ? null : f.path;
  if (isPicture(f.path)) {
    const pic = (path, commit, label) => path && el('figure', {}, el('img', { src: versionUrl(commit, path), alt: '' }), el('figcaption', { text: label }));
    return el('div', { class: 'pub-pics' }, pic(before, p.since, before === after || !after ? 'Before' : 'Before the move'), pic(after, p.head, 'Now'));
  }
  if (!isPage(f.path) && !/\.(svg|txt|csv|tsv|json|ya?ml|toml|xml|html?|css|js|mmd)$/i.test(f.path)) return el('p', { class: 'pub-none', text: 'Changes in this kind of file are not shown.' });
  const [was, now] = await Promise.all([before ? versionText(p.since, before) : '', after ? versionText(p.head, after) : '']);
  if (was === now) return el('p', { class: 'pub-none', text: f.from ? 'Only its place changed.' : 'The text is the same.' });
  return comparison(was, now);
}

/* ---------- The window ---------- */
let dlg = null, win = null;

/* Opens it, or shows `p` in the one that is open. `p`: the server's preview; null on a branch of your own. */
export function openPublish(p, h) {
  if (!dlg) build(h);
  win.show(p);
  return dlg;
}
/* After publishing: `r` is the server's answer, `files` what the preview listed. */
export function openDone(r, files, h) {
  if (!dlg) build(h);
  win.done(r, files);
  return dlg;
}
export const publishOpen = () => !!dlg;
export function publishError(msg) { win.fail(msg); }
export function refreshDetails() { if (dlg) win.details(); }   // the status changed
export function closePublish() { dlg?.close(); }
/* Something was published or closed elsewhere: look again, unless it just said so itself. */
export function publishAgain() { if (dlg && !win.isDone()) win.again(); }

function build(h) {
  const base = () => (h.status() || {}).base || 'main';
  let mine = null, p = null, working = false, finished = false, leaving = false, typed = false, all = false, shown = new Set();
  const head = el('h2', { id: 'pubHead' });
  const body = el('div', { class: 'dlg-body' }), foot = el('div', { class: 'dlg-actions' });
  const err = el('p', { class: 'pub-error', role: 'alert', hidden: true });
  const said = el('p', { class: 'pub-said', role: 'status', hidden: true });
  const title = el('input', { class: 'pub-field', id: 'pubTitle', type: 'text', maxlength: 120, autocomplete: 'off', oninput: () => { typed = true; } });
  const desc = el('textarea', { class: 'pub-field pub-desc', id: 'pubDesc', rows: 2, maxlength: 4000 });
  const more = el('details', { class: 'pub-more', id: 'pubDetails' }), summary = el('summary', { text: 'Details' });
  let told = false;   // that something is wrong, which opens the details once
  const btn = (text, onclick, attrs = {}) => el('button', { type: 'button', class: 'btn' + (attrs.primary ? ' primary' : ''), text, onclick, id: attrs.id, title: attrs.title });
  const close = () => dlg.close();

  function fail(x) { err.textContent = (x && x.message) || String(x); err.hidden = false; err.scrollIntoView({ block: 'nearest' }); }
  // One thing at a time: `b` says what is going on meanwhile.
  async function work(b, text, fn) {
    if (working) return;
    working = true; err.hidden = true;
    const was = b.textContent;
    if (text) b.textContent = text;
    for (const x of mine.querySelectorAll('.dlg-actions .btn, .pub-discard, .pub-details-act .btn, .pub-said button')) if (x.textContent !== 'Cancel' && x.textContent !== 'Close') x.disabled = true;
    try { return await fn(); }
    catch (x) { if (dlg === mine) fail(x); else h.toast((x && x.message) || String(x)); }
    finally {
      working = false;
      if (text) b.textContent = was;
      for (const x of mine.querySelectorAll('button:disabled')) x.disabled = false;
    }
  }

  function row(f) {
    const key = f.path, out = el('div', { class: 'pub-diff', hidden: true });
    const name = f.title || f.path;
    const open = el('button', { type: 'button', class: 'pub-row', 'aria-expanded': 'false', title: 'See what changed', onclick: () => flip(out.hidden) }, icon('chev'),
      el('span', { class: `pub-st is-${f.status}`, text: STATUS[f.status] || 'Edited' }),
      el('span', { class: 'pub-name' }, el('b', { text: name }), el('code', { text: f.from && f.from !== f.path ? `${f.from} → ${f.path}` : f.path })));
    async function flip(on) {
      out.hidden = !on; open.setAttribute('aria-expanded', String(on));
      if (on) shown.add(key); else shown.delete(key);
      if (!on || out.firstChild) return;
      out.append(el('p', { class: 'pub-none', text: 'Comparing…' }));
      const q = p;
      try { out.replaceChildren(await changesIn(f, q)); } catch (x) { out.replaceChildren(el('p', { class: 'pub-none', text: x.message || String(x) })); }
    }
    if (shown.has(key)) flip(true);
    const drop = el('button', { type: 'button', class: 'btn pub-discard', 'aria-label': `Discard the changes in ${name}`, text: 'Discard',
      title: f.status === 'added' ? 'Remove this new page' : f.status === 'deleted' ? 'Bring this page back' : `Make this page as it is on ${base()} again`,
      onclick: () => work(drop, '', async () => {
        const what = await h.discard(f.path);
        await again();
        say(f.status === 'added' ? `${name} is removed.` : f.status === 'deleted' ? `${name} is back.` : `${name} is as it is on ${base()} again.`, 'Undo',
          b => work(b, '', async () => { await h.undo(what); await again(); }));
        said.querySelector('button').focus();
      }) });
    return el('li', { 'data-path': f.path }, el('div', { class: 'pub-file' }, open, drop), out);
  }
  function say(text, label, fn) {
    said.replaceChildren(el('span', { text }), ...(label ? [el('button', { type: 'button', class: 'pub-undo', text: label, onclick: e => fn(e.currentTarget) })] : []));
    said.hidden = false;
  }
  function list() {
    const n = p.files.length + (p.more_files || 0), few = all ? p.files : p.files.slice(0, FIRST), rest = n - few.length;
    return [el('h3', { class: 'pub-h', text: `${countOf(n, p.files.map(f => f.path))} changed` }),
      el('ul', { class: 'pub-files', 'aria-label': 'What is published' }, few.map(row),
        rest ? el('li', { class: 'pub-rest' }, all || p.files.length <= FIRST ? `and ${p.more_files} more`
          : el('button', { type: 'button', text: `Show ${rest} more`, onclick: () => { all = true; show(p); } })) : null),
      said];
  }

  /* ---- what it shows ---- */
  function put(text, kids, acts) {
    head.textContent = text;
    err.hidden = true; said.hidden = true;
    kids = kids.flat(2).filter(Boolean);
    body.replaceChildren(...kids, ...(kids.includes(said) ? [] : [said]), err, ...(finished ? [] : [more]));
    foot.replaceChildren(...acts.filter(Boolean));
    if (!finished) details();
  }
  const note = (...kids) => el('p', { class: 'pub-note' }, kids);
  const sub = text => el('p', { class: 'pub-sub', text });

  function show(q) {
    const first = !p && !finished;
    p = q; finished = false;
    const s = h.status() || {}, b = base();
    if (!p) {
      put(`You are on ${s.branch}`, [sub('This is a branch you chose yourself. What you write here is saved and committed to it; publish it with git, as you are used to.')], [btn('Close', close, { primary: true })]);
    } else if (p.pr) {
      const host = hostName(config);
      put('In review', [
        el('p', { class: 'pub-sub' }, `Your changes wait for a review as pull request #${p.pr.number}${p.pr.title ? `, “${p.pr.title}”` : ''}. Once it is approved and merged on ${host}, everyone sees them.`),
        note('You can go on writing: what you change until then goes into the same pull request.'),
        p.files.length ? list() : sub(`Nothing in it differs from ${b} any more.`)], [
        btn('Close', close),
        btn('Publish now', e => go(e.currentTarget, false), { id: 'pubGo', title: 'Without waiting for the review, when the host allows it' }),
        p.pr.url && p.pr.url.startsWith('https://') ? el('a', { class: 'btn primary', href: p.pr.url, target: '_blank', rel: 'noopener noreferrer', text: `Open on ${host}` }) : null]);
    } else if (!p.files.length) {
      put('Everything is published', [sub(`Nothing you wrote differs from ${b}, which is what everyone sees. Change a page, and it is listed here.`)], [btn('Close', close, { primary: true })]);
    } else {
      if (!typed) title.value = p.title || '';
      const ask = p.strategy === 'pr';
      desc.placeholder = ask ? 'Why the change, or what a reviewer should look at' : 'Why the change';
      put('Publish your changes', [
        list(),
        p.behind ? note(`Other people published meanwhile (${plural(p.behind, 'change')}): ${p.behind === 1 ? 'that is' : 'those are'} put together with yours first.`) : null,
        el('label', { class: 'pub-label', for: 'pubTitle', text: 'What did you change?' }), title,
        el('label', { class: 'pub-label', for: 'pubDesc' }, 'More about it ', el('span', { class: 'pub-opt', text: '(optional)' })), desc,
        ask ? el('p', { class: 'pub-hint', text: 'Publish now shows it to everyone at once. Ask for review opens a pull request, and it is published when somebody approves it.' }) : null], [
        btn('Cancel', close),
        ask ? btn('Ask for review', e => go(e.currentTarget, true), { id: 'pubAsk', primary: p.review }) : null,
        btn('Publish now', e => go(e.currentTarget, false), { id: 'pubGo', primary: !(ask && p.review) })]);
    }
    if (first) setTimeout(() => dlg && (p && p.files.length && !p.pr ? title.select() : (foot.querySelector('.primary') || foot.querySelector('button')).focus()));
  }
  async function go(b, review) {
    if (!p.pr && !title.value.trim()) { title.focus(); fail('Say in a few words what you changed.'); return; }
    await work(b, review ? 'Asking…' : 'Publishing…', async () => {
      const r = await h.send(p.pr ? { title: '', description: '', review } : { title: title.value.trim(), description: desc.value, review }, p.files);
      if (!r) return;
      if (dlg === mine) done(r, p.files);
      else h.toast(r.published ? 'Published: everyone can see it now' : r.review ? `Your changes are sent for review (#${r.pr.number})` : r.reason || 'Nothing to publish');
    });
  }
  title.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); foot.querySelector('.primary')?.click(); } });
  async function again() { const q = await h.preview(); if (dlg === mine) show(q); }

  function done(r, files) {
    finished = true;
    const b = base(), pages = files.filter(f => f.status !== 'deleted' && isPage(f.path)), at = h.active();
    const first = pages.find(f => f.path === at) || pages[0];
    const see = f => { leaving = true; close(); h.view(f.path); };
    if (r.published) {
      const n = files.length;
      put('Published', [
        el('div', { class: 'pub-done' }, el('span', { class: 'pub-tick' }, icon('check')), el('h3', { text: 'Everyone can see it now' }),
          el('p', { text: `${n ? `${countOf(n, files.map(f => f.path))} ${n === 1 ? 'is' : 'are'}` : 'Your changes are'} on ${b}.${r.kept_draft ? ' What you typed meanwhile stays with you, until you publish again.' : ''}` })),
        pages.length > 1 ? el('ul', { class: 'pub-links' }, pages.slice(0, FIRST).map(f => el('li', {}, el('button', { type: 'button', text: f.title || f.path, onclick: () => see(f) })))) : null],
      [btn(h.reading() ? 'Close' : 'Go on writing', close), first ? btn('View page', () => see(first), { primary: true, id: 'pubView' }) : null]);
    } else if (r.review) {
      const host = hostName(config);
      put('Waiting for a review', [
        el('div', { class: 'pub-done' }, el('span', { class: 'pub-tick is-wait' }, icon('check')), el('h3', { text: r.reason ? 'It needs a review first' : 'Your changes are sent for review' }),
          el('p', { text: `They are in pull request #${r.pr.number}. Everyone sees them once it is approved and merged on ${host}; you can go on writing meanwhile.` }),
          r.reason ? el('p', { class: 'pub-why', text: `${host} said: ${r.reason}` }) : null)],
      [btn('Close', close), prLink(r.pr, `Open on ${host}`) && Object.assign(prLink(r.pr, `Open on ${host}`), { className: 'btn primary' })]);
    } else { finished = false; put('Nothing to publish', [sub(r.reason || `Nothing you wrote differs from ${b}.`)], [btn('Close', close, { primary: true })]); }
    setTimeout(() => foot.querySelector('.primary')?.focus());
  }

  /* ---- Details: the branch, its commits and its backup ---- */
  function details() {
    const s = h.status();
    if (!s || finished) return;
    const up = h.upstream(), behind = (up && up.behind) || s.behind, items = [], li = (text, cls) => items.push(el('li', { class: cls, text }));
    const trouble = s.token === 'rejected' || s.fetch_error || (s.backup && s.backup.ok === false && s.bundle);
    if (s.pending) li(`${plural(s.pending, 'change')} saved, and committed automatically later`, 'is-on');
    if (s.ahead) li(`${plural(s.ahead, 'commit')} not yet on ${s.base}`, 'is-on');
    if (s.bundle && s.remote) {
      const b = s.backup;
      if (b && b.ok === false) li(`Backup failed: ${b.error || 'unknown error'}`, 'is-error');
      else if (b && b.at) li(`Backed up to the host ${ago(b.at)}${b.pushed && b.pushed !== s.head ? ', newer commits follow within a minute' : ''}`);
      else li('Not backed up yet: that happens within a minute of a commit');
    } else if (s.bundle) li('No upstream to back up to');
    if (behind) li(`${s.base} has ${plural(behind, 'new commit')}${up && up.authors && up.authors.length ? ` by ${up.authors.join(', ')}` : ''}`, 'is-on');
    else if (s.remote) li(`Up to date with ${s.base}`);
    if (s.token === 'rejected') li('The host no longer accepts your login: checks and backups are paused', 'is-error');
    else if (s.fetch_error) li(`Checking for updates failed: ${s.fetch_error}`, 'is-error');
    if (s.fetched_at) li(`Last checked ${ago(s.fetched_at)}`);
    const empty = p && !p.files.length && !p.pr && s.bundle;
    const act = (text, doing, fn) => btn(text, e => work(e.currentTarget, doing, async () => { if (await h.act[fn]() && dlg && p) await again(); else details(); }));
    if (trouble && !told) more.open = told = true;
    const at = more.contains(document.activeElement) ? document.activeElement.textContent : '';   // the keyboard stays where it was
    more.replaceChildren(summary,
      el('p', { class: 'pub-branch' }, 'Branch ', el('code', { text: s.branch || 'none' })),
      el('ul', {}, items),
      s.bundle && s.remote ? el('p', { class: 'pub-visible', text: 'Backups of this branch are visible to everyone with access to the repository.' }) : '',
      el('div', { class: 'pub-details-act' },
        behind ? act('Update now', 'Updating…', 'update') : '',
        s.remote ? act('Check for updates', 'Checking…', 'check') : '',
        s.pending ? act('Commit now', 'Committing…', 'commit') : '',
        empty ? btn('Close the draft branch', e => work(e.currentTarget, 'Closing…', async () => { if (await h.send({ title: '', description: '', review: false }, []) && dlg === mine) await again(); }),
          { title: `Back to ${s.base}; your next change starts a new one` }) : ''));
    if (at) [summary, ...more.querySelectorAll('button')].find(x => x.textContent === at)?.focus();
    if (working) for (const x of more.querySelectorAll('button')) x.disabled = true;
  }

  dlg = el('dialog', { class: 'pub-dlg', 'aria-labelledby': 'pubHead' },
    el('div', { class: 'dlg-head' }, head, el('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Close', onclick: close }, icon('x'))), body, foot);
  document.body.append(dlg);
  mine = dlg;
  const clock = setInterval(() => { if (!working) details(); }, 30000);   // keeps "… minutes ago" current
  dlg.addEventListener('close', () => { clearInterval(clock); mine.remove(); dlg = null; win = null; if (!leaving) h.closed(); });
  win = { show, done, fail, again: () => work(foot, '', again), details: () => { if (!working) details(); }, isDone: () => finished };
  dlg.showModal();
}
