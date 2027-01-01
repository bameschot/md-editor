/* Version control in the editor: the branch button and its panel, the banner for upstream changes
   and token trouble, and the server's event stream (/api/events) for this user.

   Everything from the server reaches the page as text (textContent), never as HTML. */

import { api, forgetListing, ownChange, sameAgain, streamDown, streamHeard } from './backend.js';
import { comeBack, leavePage, loggedOut, session } from './api.js';
import { openMerge } from './merge.js';
import { openPublish, prLink } from './publish.js';
import { loginAgain, withLogin } from './relogin.js';

const $ = s => document.querySelector(s);
let deps = null, status = null, upstream = null, busy = '';
const btn = $('#gitBtn'), label = $('#gitLabel'), pop = $('#gitPop'), bar = $('#gitBar');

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

const plural = (n, one, many = one + 's') => `${n} ${n === 1 ? one : many}`;
function ago(t) {
  if (!t) return '';
  const s = Math.max(0, Date.now() / 1000 - t);
  if (s < 45) return 'just now';
  if (s < 90) return 'a minute ago';
  if (s < 3600) return `${Math.round(s / 60)} minutes ago`;
  if (s < 5400) return 'an hour ago';
  if (s < 86400) return `${Math.round(s / 3600)} hours ago`;
  return new Date(t * 1000).toLocaleString();
}

/* ---------- The button ---------- */
function render() {
  if (!status) return;
  btn.hidden = false;
  const s = status, behind = (upstream && upstream.behind) || s.behind;
  const err = s.token === 'rejected' || !!s.fetch_error || (s.backup && s.backup.ok === false);
  label.textContent = busy ? busy
    : s.pr ? `In review · #${s.pr.number}`
    : s.bundle ? (s.ahead ? `Draft · ${plural(s.ahead, 'commit')}` : 'Draft')
    : s.branch || 'No branch';
  btn.className = 'git-btn' + (busy ? ' is-busy' : err ? ' is-error' : behind ? ' is-behind' : s.bundle || s.pending ? ' is-draft' : '');
  const parts = [s.branch ? `On ${s.branch}` : 'Not on a branch'];
  if (s.pending) parts.push(`${plural(s.pending, 'change')} not committed yet`);
  if (s.pr) parts.push(`pull request #${s.pr.number} open for review`);
  if (behind) parts.push(`${s.base} has ${plural(behind, 'new commit')}`);
  btn.title = parts.join(' · ');
  btn.setAttribute('aria-label', 'Version control: ' + parts.join(', '));
  if (!pop.hidden) fillPop();
}

/* ---------- The panel ---------- */
function fillPop() {
  const s = status, behind = (upstream && upstream.behind) || s.behind, items = [];
  const li = (text, cls) => items.push(el('li', { class: cls, text }));
  if (s.pending) li(`${plural(s.pending, 'change')} saved, and committed automatically later`, 'is-on');
  else li('Every change is committed', '');
  if (s.ahead) li(`${plural(s.ahead, 'commit')} not yet published to ${s.base}`, 'is-on');
  if (s.pr) items.push(el('li', { class: 'is-on' }, `Pull request #${s.pr.number} is waiting for review. `, prLink(s.pr, 'Open it')));
  if (s.bundle) {
    const b = s.backup;
    if (!s.remote) li('No upstream to back up to', '');
    else if (b && b.ok === false) li(`Backup failed: ${b.error || 'unknown error'}`, 'is-error');
    else if (b && b.at) li(`Backed up to the host ${ago(b.at)}${b.pushed && b.pushed !== s.head ? ', newer commits follow within a minute' : ''}`, '');
    else li('Not backed up yet: it is pushed within a minute of a commit', '');
  }
  if (behind) li(`${s.base} has ${plural(behind, 'new commit')}${upstream && upstream.authors && upstream.authors.length ? ` by ${upstream.authors.join(', ')}` : ''}`, 'is-on');
  else if (s.remote) li(`Up to date with ${s.base}`, '');
  if (s.fetch_error) li(`Checking for updates failed: ${s.fetch_error}`, 'is-error');
  if (s.token === 'rejected') li('The host no longer accepts your token: checks and backups are paused', 'is-error');
  if (s.fetched_at) li(`Last checked ${ago(s.fetched_at)}`, '');

  const act = (text, fn, primary, disabled) => el('button', { type: 'button', class: 'btn' + (primary ? ' primary' : ''), text, disabled: disabled || !!busy, onclick: fn });
  pop.replaceChildren(...[
    el('h2', { text: s.bundle ? 'Your draft branch' : s.branch ? 'Working on ' + s.branch : 'Version control' }),
    el('code', { class: 'git-branch', text: s.branch || '' }),
    el('ul', {}, items),
    s.bundle && s.remote ? el('p', { class: 'git-note', text: 'Backups of this branch are visible to everyone with access to the repository.' }) : null,
    el('div', { class: 'git-actions' },
      s.bundle ? act('Publish…', publish, true) : null,
      behind ? act('Update now', update, !s.bundle) : null,
      s.remote ? act('Check for updates', check, !behind && !s.bundle) : null,
      s.pending ? act('Commit now', commitNow, false) : null),
  ].filter(Boolean));
}
function openPop() {
  fillPop();
  pop.hidden = false;
  btn.setAttribute('aria-expanded', 'true');
  const r = btn.getBoundingClientRect(), w = pop.offsetWidth;
  pop.style.top = `${r.bottom + 6}px`;
  pop.style.left = `${Math.max(12, Math.min(r.right - w, innerWidth - w - 12))}px`;
  const first = pop.querySelector('button');
  if (first) first.focus();
}
function closePop(focusBtn) {
  if (pop.hidden) return;
  pop.hidden = true;
  btn.setAttribute('aria-expanded', 'false');
  if (focusBtn) btn.focus();
}
btn.addEventListener('click', () => (pop.hidden ? openPop() : closePop()));
document.addEventListener('pointerdown', e => { if (!pop.hidden && !pop.contains(e.target) && !btn.contains(e.target)) closePop(); }, true);
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !pop.hidden) { e.stopPropagation(); closePop(true); } }, true);

/* ---------- The banner ---------- */
function showBar(msg, actions, error) {
  $('#gitBarMsg').textContent = msg;
  $('#gitBarActions').replaceChildren(...actions.map(([text, fn, primary]) => el('button', { type: 'button', class: 'btn' + (primary ? ' primary' : ''), text, onclick: fn })));
  bar.classList.toggle('is-error', !!error);
  bar.hidden = false;
}
const hideBar = () => { bar.hidden = true; };
$('#gitBarClose').addEventListener('click', hideBar);

function showUpstream(info) {
  upstream = info;
  if (!info || !info.behind) { if (!bar.classList.contains('is-error')) hideBar(); render(); return; }
  const files = info.files.length + (info.more_files || 0);
  const who = info.authors && info.authors.length ? ` by ${info.authors.join(', ')}` : '';
  const open = deps.activePath && deps.activePath();
  const mine = open && info.files.includes(open) ? ' The page you have open is one of them.' : '';
  showBar(`${info.branch} changed upstream: ${plural(files, 'file')}${who}.${mine}`, [['Update now', update, true]]);
  render();
}

/* ---------- Actions ---------- */
// One action at a time. Another one waits for it (the banner can offer "Update now" while a check
// is still on its way back); the same one again is ignored.
let running = null;
async function run(text, fn) {
  if (busy === text) return;
  while (running) await running;
  busy = text; render();
  const job = (async () => {
    try { return await fn(); }
    catch (e) { deps.toast(e.message || String(e)); }
    finally { busy = ''; running = null; render(); }
  })();
  running = job.then(() => {}, () => {});
  return job;
}
function check() {
  return run('Checking…', async () => {
    const r = await api('POST', '/api/git/fetch', { json: {} });
    status = r.status;
    showUpstream(r.upstream);
    if (r.upstream && r.upstream.behind) closePop();   // the banner below the top bar has the action now
    else deps.toast(r.status.fetch_error ? 'Could not check for updates' : `Up to date with ${r.status.base}`);
  });
}
function commitNow() {
  return run('Committing…', async () => {
    await deps.flush();
    const r = await api('POST', '/api/git/commit', { json: {} });
    status = r.status;
    deps.toast(r.commit ? `Committed: ${r.commit.message}` : 'Nothing to commit');
  });
}
function update() {
  return run('Updating…', async () => {
    await deps.flush();
    try {
      const r = await api('POST', '/api/git/update', { json: {} });
      status = r.status;
      upstream = null;
      hideBar();
      deps.rescan();
      deps.toast(r.merged ? `Updated from ${r.status.base}` : r.reason === 'already up to date' ? 'Already up to date' : r.reason);
    } catch (e) {
      if (e.data && e.data.conflicts && e.data.conflicts.length) {
        closePop();
        conflicts = e.data;
        resolve();
      } else throw e;
    }
  });
}

// Publishing (publish.js): what goes to main, then one commit there. When main has to be merged in
// first and the same lines changed, the resolution view comes first and publishing goes on after it.
function publish() {
  return run('Preparing…', async () => {
    await deps.flush();
    const p = await withLogin(() => api('POST', '/api/git/publish/preview', { json: {} }));
    status = p.status;
    closePop();
    openPublish(p, { send: sendPublish });
  });
}
async function sendPublish(form) {
  await deps.flush();
  let r;
  try {
    r = await withLogin(() => api('POST', '/api/git/publish', { json: form }));
  } catch (e) {
    if (e.status === 409 && e.data && e.data.conflicts && e.data.conflicts.length) {
      conflicts = e.data;
      resumeWith = form;
      resolve();
      return true;
    }
    throw e;
  }
  status = r.status; upstream = null;
  if (!bar.classList.contains('is-error')) hideBar();
  render();
  deps.rescan();
  if (r.published) deps.toast(`Published to ${r.status.base}${r.kept_draft ? '. What you typed meanwhile stays in your draft.' : ''}`);
  else if (r.review) deps.toast(r.reason ? `Pull request #${r.pr.number} needs a review first: ${r.reason}` : `Pull request #${r.pr.number} opened for review`);
  else deps.toast(r.reason || 'Nothing to publish');
  return true;
}

// Conflicts: the resolution view (merge.js). Closing it leaves a banner to come back to it.
let conflicts = null, resumeWith = null;
async function resolve() {
  const data = conflicts;
  const n = data.conflicts.length;
  showBar(`${n === 1 ? '1 file' : n + ' files'} changed both in your draft and on ${data.upstream}. Nothing was changed yet.`, [['Resolve', resolve, true]], true);
  try {
    const dlg = await openMerge(data, {
      toast: deps.toast,
      onDone: r => {
        conflicts = null;
        status = r.status; upstream = null;
        hideBar(); render();
        deps.rescan();
        const form = resumeWith;
        resumeWith = null;
        if (!form) { deps.toast(`Updated from ${data.upstream}`); return; }
        deps.toast(`Updated from ${data.upstream}. Publishing…`);
        run('Publishing…', () => sendPublish(form));
      },
    });
    dlg.addEventListener('close', () => { if (conflicts) render(); });
  } catch (e) { deps.toast(e.message || String(e)); }
}

/* ---------- Events from the server ---------- */
// Other modules listen to the same stream (presence.js): onServerEvent('presence', data => …).
const extra = [];
export function onServerEvent(kind, fn) { extra.push([kind, fn]); }
let rescanTimer = 0, es = null;
function connect() {
  if (es) es.close();
  const mine = es = new EventSource('/api/events');
  for (const [kind, fn] of extra) es.addEventListener(kind, e => fn(JSON.parse(e.data)));
  // What the file layer trusts its listing by: the stream is there, and said something lately.
  for (const kind of ['status', 'changed', 'files', 'ping']) es.addEventListener(kind, streamHeard);
  // The browser connects again by itself when the connection is lost, but not after an answer that is no
  // stream: a proxy's 502 while the server restarts, or a 401.
  es.addEventListener('error', () => {
    streamDown();
    if (mine.readyState === EventSource.CLOSED) setTimeout(retry, 5000, mine);
  });
  es.addEventListener('status', e => { status = JSON.parse(e.data); render(); });
  es.addEventListener('upstream', e => showUpstream(JSON.parse(e.data)));
  // A change made by another page of this user (or ours): look at the files and the status again,
  // at most every 2 s. This page's own saves need no new look at the files; and for a page saved,
  // here or there, the event says the one thing in the status that changed (d.pending).
  let others = false, ask = false;
  es.addEventListener('changed', e => {
    let d = {};
    try { d = JSON.parse(e.data); } catch { /* look anyway */ }
    if (!ownChange(d.paths)) { others = true; forgetListing(); }   // the next save or lookup lists again
    if (status && typeof d.pending === 'number') {
      if (status.pending !== d.pending) { status.pending = d.pending; render(); }
    } else ask = true;
    if (!others && !ask) return;
    clearTimeout(rescanTimer);
    rescanTimer = setTimeout(async () => {
      if (others) { others = false; deps.rescan(); }
      if (!ask) return;
      ask = false;
      try { status = await api('GET', '/api/git/status'); render(); } catch { ask = true; /* with the next event */ }
    }, 2000);
  });
  es.addEventListener('files', () => { forgetListing(); deps.rescan(); });
  // A pull request left for review was merged or closed on the host.
  es.addEventListener('published', e => {
    const d = JSON.parse(e.data);
    deps.toast(d.pr.state === 'merged'
      ? `Pull request #${d.pr.number} was merged: your changes are on ${status ? status.base : 'main'}${d.kept_draft ? '. Later edits stay in your draft.' : ''}`
      : `Pull request #${d.pr.number} was closed without merging. Your draft is kept.`);
  });
  es.addEventListener('token', () => {
    showBar('The host no longer accepts your token. Your edits are still saved and committed here; checking for updates and backups are paused until you log in with a new token.',
      [['Log in again', () => renewLogin(), true]], true);
    if (status) { status.token = 'rejected'; render(); }
  });
  es.addEventListener('logout', async (ev) => {
    mine.close(); streamDown();
    let d = {};
    try { d = JSON.parse(ev.data || '{}'); } catch { /* none */ }
    // Still logged in, as the same person? This was about another of their sessions, or they logged
    // in again in this browser, which ends the session from before: go on.
    let here = null;
    while (here === null) here = await sameAgain().catch(() => new Promise(r => setTimeout(r, 5000, null)));
    if (here) { connect(); return; }
    if (!d.leave) { comeBack(d.reason); return; }   // it connects again after the login
    // Logged out on purpose, from elsewhere: the page closes, and the login page says why.
    try { if (d.reason) sessionStorage.setItem('docs-editor:logout-reason', String(d.reason)); } catch { /* no storage */ }
    leavePage('/');
  });
  // Another page of this user took this page's place (at most four per user): connect again
  // when this one is looked at.
  es.addEventListener('replaced', () => {
    mine.close(); streamDown();
    const back = () => { if (document.visibilityState === 'visible') { removeEventListener('focus', back); document.removeEventListener('visibilitychange', back); connect(); } };
    addEventListener('focus', back);
    document.addEventListener('visibilitychange', back);
  });
}

async function retry(was) {
  if (was !== es || loggedOut()) return;   // connected since, or it will be after the login
  let here = null;
  try { here = await sameAgain(); } catch { /* the server is still away */ }
  if (was !== es) return;
  if (here) connect(); else if (here === false) comeBack(); else setTimeout(retry, 10000, was);
}

// A token the host refuses, or a login that ends soon: a new one, in this page.
async function renewLogin() {
  if (!(await loginAgain('Log in again', `As ${session.user.login}, with a login that works. Nothing you typed is lost.`))) return;
  hideBar();
  connect();
}

export function startGit(d) {
  deps = d;
  connect();
  addEventListener('docs-editor:back', () => { forgetListing(); connect(); deps.rescan(); });
  setInterval(() => { if (!pop.hidden) fillPop(); }, 30000);   // keep "… minutes ago" current
}
