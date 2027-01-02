/* Version control in the editor: the Publish button, what its window (publish.js) does, the banner
   for upstream changes and token trouble, and the server's event stream (/api/events) for this user.

   Everything from the server reaches the page as text (textContent), never as HTML. */

import { api, forgetListing, ownChange, sameAgain, streamDown, streamHeard } from './backend.js';
import { comeBack, config, leavePage, loggedOut, session } from './api.js';
import { hostName } from '../hosts.js';
import { openMerge } from './merge.js';
import { bridge } from './bridge.js';
import { allStale, countOf, mainName, openAll } from './allchanges.js';
import { el, plural } from './compare.js';
import { versionText } from './merge.js';
import { closeGuest, openGuest, overText, refreshGuest, stuckText, whoseDraft } from './guest.js';
import { answered, newAnswers, openAnswer, stands, verdict } from './answer.js';
import { called, ended } from './offline.js';
import { closePublish, openDone, openPublish, publishAgain, publishAsk, publishError, publishOpen, publishStale, refreshDetails } from './publish.js';
import { loginAgain, withLogin } from './relogin.js';

const $ = s => document.querySelector(s);
let deps = null, status = null, upstream = null, busy = '';
const btn = $('#gitBtn'), label = $('#gitLabel'), bar = $('#gitBar');

/* ---------- What is changed ---------- */
// The pages that differ from main, for the button and for the marks in the page list.
let marked = new Set();
export const isChanged = path => marked.has(path);
/* Somebody else's draft that is open to help with (status.on), or null. */
const guestOf = s => (s && s.on && s.on.away && !s.on.readonly ? s.on : null);
export const helping = () => guestOf(status);
export const canAsk = () => !!status && !helping() && !status.own && !status.pr && !status.asked && !!status.changed && config.mode !== 'local';
const draftName = () => (helping() ? whoseDraft(helping()) : 'your draft');
/* What a page is compared with: {path, from, since, text}, text null for a new page. `had`: an earlier
   answer, which comes back when it still holds. */
export async function published(path, had) {
  const { since, from } = await api('GET', '/api/git/published?path=' + encodeURIComponent(path));
  if (had && had.path === path && had.since === since && had.from === from) return had;
  return { path, from, since, text: from ? (await versionText(since, from)).replace(/\r\n?/g, '\n') : null };
}
let staleTimer = 0;
let compared = '';   // what the draft is compared with: another one after an update, a publish or a discard
let away = false;
function setStatus(s) {
  status = s;
  if (bridge.reviews && s.reviews != null) bridge.reviews(s.reviews);
  if (bridge.opened && s.on) bridge.opened(s.on, s.head);
  // Another branch is open, to read: what is here stays as it is until you are back.
  const was = away;
  if (guestOf(s)) called(s.on.branch, whoseDraft(s.on));
  if (s.over) ended(s.over);
  if (!guestOf(s)) closeGuest();
  away = !!(s.on && s.on.readonly);
  if (!away && !guestOf(s)) heard(s);
  if (away) { hideBar(); render(); return; }
  if (was) { dispatchEvent(new Event('docs-editor:home')); deps.rescan(); }
  const now = new Set(s.paths || []);
  const same = now.size === marked.size && [...now].every(p => marked.has(p));
  marked = now;
  if (!same) deps.marks();
  const key = `${s.branch} ${s.head} ${s.ahead} ${s.behind}`;
  if (key !== compared) {
    compared = key; deps.based(!!s.own);
    // A window with the changes in it that did not do this itself: it has asked again by then if it did.
    clearTimeout(staleTimer); staleTimer = setTimeout(() => { if (!running && !allStale(status.head)) publishStale(status.head); }, 500);
  }
  // Somebody who works on this draft changed the same lines: nothing of theirs comes in, and nothing of yours goes there, until that is settled.
  const who = s.clash && (s.clash.authors.join(' and ') || 'Somebody');
  if (who && clashed !== who && !conflicts) showBar(`${who} changed ${draftName()} in the same places as you did. Nothing was changed here yet.`, [['Resolve', update, true]], true);
  else if (!who && clashed && !conflicts) hideBar();
  clashed = who || '';
  // The same in a draft that was left: said once, where nothing else is to be said.
  const d = (s.stuck || [])[0], what = d ? `${d.branch} ${d.why}` : '';
  if (d && what !== stuck && bar.hidden) { showBar(stuckSaid = stuckText(d, hostName(config)), [d.why === 'login' && !guestOf(s) ? ['Log in again', () => renewLogin(), true] : ['Open it', () => run('One moment…', () => bridge.openWork(d.branch)), true]], true); stuck = what; }
  else if (!d && stuck) { if ($('#gitBarMsg').textContent === stuckSaid) hideBar(); stuck = ''; }
  render();
}
let clashed = '', stuck = '', stuckSaid = '';

/* ---------- What was answered about your draft ---------- */
function heard(s) {
  const text = newAnswers(s.branch, s.answers || [], session.user.account);
  if (!text) return;
  if (publishOpen()) publishAgain(); else deps.toast(text, { label: 'Show', fn: () => publish() });
}

/* ---------- The button ---------- */
// It says what it does: "Publish · 2 pages", "In review" or "Published".
function render() {
  if (!status) return;
  btn.hidden = false;
  const s = status, guest = helping(), behind = !guest && ((upstream && upstream.behind) || s.behind);
  const err = s.token === 'rejected' || !!s.fetch_error || (s.backup && s.backup.ok === false);
  const how = s.pr || s.asked ? verdict(s.answers) : '';
  const what = guest ? (s.unsent ? 'goes' : s.wrote ? 'sent' : 'guest') : s.pr || s.asked ? how || 'review' : s.own ? 'own' : s.changed ? 'publish' : 'done';
  const [text, count, ic] = busy ? [busy, '', 'upload'] : {
    review: ['In review', '', 'review'],
    good: ['Looks good', '', 'check'],
    changes: ['Changes asked', '', 'comment'],
    own: [s.branch || 'No branch', '', 'branch'],
    publish: ['Publish', countOf(s.changed, s.paths), 'upload'],
    done: ['Published', '', 'check'],
    goes: [guest && guest.person ? `Goes to ${guest.person}` : 'Not sent yet', '', 'upload'],
    sent: ['All sent', '', 'check'],
    guest: ['Nothing written yet', '', 'review'],
  }[what];
  label.replaceChildren(text, ...(count ? [el('span', { class: 'git-n', text: ` · ${count}` })] : []));
  btn.querySelector('use').setAttribute('href', '#i-' + ic);
  btn.className = 'git-btn is-' + what + (busy ? ' is-busy' : err ? ' is-error' : behind ? ' is-behind' : '');
  const parts = [{ review: `Your draft waits for a review${s.asked && s.asked.people.length ? ` by ${s.asked.people.join(', ')}` : ''}`,
    good: 'Your draft was looked at, and it can be published', changes: `${(s.answers || []).filter(a => stands(a) && !a.good).map(a => a.name).join(' and ')} asked you to change something`, own: `On ${s.branch}, a branch of your own`,
    publish: `${countOf(s.changed, s.paths)} changed: only you see that until you publish`, done: 'Nothing waits to be published',
    goes: `What you write here goes to ${draftName()} by itself`, sent: `${guest && guest.person ? guest.person : 'The author'} has everything you wrote here`,
    guest: `You are in ${draftName()}: what you write here goes there` }[what]];
  if (behind) parts.push(config.mode === 'local' ? `${s.base} has ${plural(behind, 'new commit')}` : 'others published meanwhile');
  if (err) parts.push('something needs a look');
  btn.title = parts.join(' · ');
  btn.setAttribute('aria-label', `${text}${count ? ', ' + count : ''}. ${parts.join(', ')}`);
  refreshDetails(); refreshGuest();
}
btn.addEventListener('click', () => publish());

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
  if (!info || !info.behind || helping()) { if (!bar.classList.contains('is-error')) hideBar(); render(); return; }
  const files = info.files.length + (info.more_files || 0), names = (info.authors || []).join(', ');
  const open = deps.activePath && deps.activePath();
  const mine = open && info.files.includes(open) ? ' The page you have open is one of them.' : '';
  showBar((config.mode === 'local' ? `${info.branch} changed upstream: ${plural(files, 'file')}${names && ` by ${names}`}.` : `${names || 'Others'} published ${countOf(files, info.files)} meanwhile.`) + mine, [['Update now', update, true]]);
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
    catch (e) { if (publishOpen()) publishError(e); else deps.toast(e.message || String(e)); }
    finally { busy = ''; running = null; render(); }
  })();
  running = job.then(() => {}, () => {});
  return job;
}
function check() {
  return run('Checking…', async () => {
    const r = await api('POST', '/api/git/fetch', { json: {} });
    setStatus(r.status);
    showUpstream(r.upstream);
    return true;
  });
}
function commitNow() {
  return run('Committing…', async () => {
    await deps.flush();
    setStatus((await api('POST', '/api/git/commit', { json: {} })).status);
    return true;
  });
}
const updated = base => (config.mode === 'local' ? `Updated from ${base}` : 'What others published is in your draft now');
function update() {
  return run('Updating…', async () => {
    await deps.flush();
    try {
      const r = await api('POST', '/api/git/update', { json: {} });
      upstream = null;
      setStatus(r.status);
      hideBar();
      deps.rescan();
      if (!publishOpen()) deps.toast(r.merged ? (helping() ? 'What others added is here now' : updated(r.status.base)) : r.reason === 'already up to date' ? 'Already up to date' : r.reason);
      return true;
    } catch (e) {
      if (!(e.data && e.data.conflicts && e.data.conflicts.length)) throw e;
      closePublish();
      conflicts = e.data;
      resolve();
    }
  });
}

/* ---------- Publishing ---------- */
// The window (publish.js) has what goes to main; it becomes one commit there. When main has to be
// merged in first and the same lines changed, the resolution view comes first and publishing goes
// on after it. Nothing has to be committed before: the server does that as it looks.
async function preview() {
  await deps.flush();
  const p = await api('POST', '/api/git/publish/preview', { json: {} });
  setStatus(p.status);
  return p;
}
export function publish(ask) {
  if (helping()) return openGuest(guestHandlers);
  return run('One moment…', async () => { openPublish(status && status.own ? null : await preview(), handlers); if (ask) publishAsk(); });
}
/* Every changed page, in the large view. */
export function allChanges(path) {
  return run('One moment…', async () => { openAll(await preview(), { ...handlers, publish }, path); });
}
/* What you think of the draft you are in, said to its author. */
export function finishReview() {
  const on = helping();
  if (on) openAnswer({ branch: on.branch, title: on.title, person: on.person, had: status.answer }, { flush: () => deps.flush(), done: async (a, who) => {
    setStatus(a.status);
    await bridge.home().catch(() => {});   // (they can go there by themselves, too)
    deps.toast(answered(a, who));
  } });
}
const guestHandlers = {
  finish: finishReview,
  status: () => status, back: () => bridge.home(), review: url => bridge.go(url),
  send: async () => {
    await deps.flush();
    const r = await api('POST', '/api/git/commit', { json: {} });
    setStatus(r.status);
    if (r.sent === false && !(r.status.backup && r.status.backup.ok === false)) throw new Error('It could not be sent just now. It is tried again in a minute.');
  },
};
const reading = () => document.body.classList.contains('mode-site');
const handlers = {
  send: sendPublish, preview, discard, undo,
  people: () => api('GET', '/api/git/people'),
  withdraw: async () => { await deps.flush(); setStatus((await api('POST', '/api/git/withdraw', { json: {} })).status); },
  act: { check, update, commit: commitNow },
  status: () => status, upstream: () => upstream,
  view: path => bridge.showSite && bridge.showSite(path),
  edit: path => run('One moment…', async () => {
    if (reading()) await bridge.edit(path); else bridge.openPath(path);
    if (deps.activePath() !== path) { await deps.look(); bridge.openPath(path); }   // not seen by the editor yet
    if (deps.activePath() === path) deps.changes(); else deps.toast(`${path} could not be opened`);
  }),
  active: () => deps.activePath(),
  comments: files => deps.openComments(files.map(f => f.path)),
  talk: path => (reading() && bridge.talk ? bridge.talk(path) : run('One moment…', async () => {
    bridge.openPath(path);
    if (deps.activePath() !== path) { await deps.look(); bridge.openPath(path); }
    if (deps.activePath() === path) deps.talk(); else deps.toast(`${path} could not be opened`);
  })),
  reading, toast: text => deps.toast(text),
  closed: () => { if (reading() && bridge.refresh) bridge.refresh(); },   // the page behind it may be no draft any more
};
async function sendPublish(form, files) {
  await deps.flush();
  let r;
  try {
    r = await withLogin(() => api('POST', '/api/git/publish', { json: form }));
  } catch (e) {
    if (e.status === 409 && e.data && e.data.conflicts && e.data.conflicts.length) {
      conflicts = e.data;
      resumeWith = [form, files];
      closePublish();
      resolve();
      return null;
    }
    throw e;
  }
  upstream = null;
  if (!bar.classList.contains('is-error')) hideBar();
  setStatus(r.status);
  deps.rescan();
  return r;
}

/* ---------- Taking a change back ---------- */
async function discard(path) {
  await deps.flush();
  const r = await api('POST', '/api/git/discard', { json: { path } });
  setStatus(r.status);
  forgetListing(); deps.rescan();
  return r.undo;
}
async function undo(what) {
  await deps.flush();
  setStatus((await api('POST', '/api/git/discard', { json: { undo: what } })).status);
  forgetListing(); deps.rescan();
}
// The same from the page list.
export function discardPage(path, name) {
  return run('Discarding…', async () => {
    const what = await discard(path);
    deps.toast(`${name}: changes discarded`, { label: 'Undo', fn: () => run('One moment…', () => undo(what)) });
  });
}

// Conflicts: the resolution view (merge.js). Closing it leaves a banner to come back to it.
let conflicts = null, resumeWith = null;
async function resolve() {
  const data = conflicts;
  const n = data.conflicts.length;
  showBar(data.shared ? `${data.upstream} changed ${n === 1 ? 'a file' : n + ' files'} of ${draftName()} in the same places as you did. Nothing was changed yet.`
    : `${n === 1 ? '1 file' : n + ' files'} changed both in your draft and ${config.mode === 'local' ? 'on ' : 'in '}${mainName(data.upstream)}. Nothing was changed yet.`, [['Resolve', resolve, true]], true);
  try {
    const dlg = await openMerge(data, {
      toast: deps.toast,
      onDone: r => {
        conflicts = null;
        upstream = null;
        hideBar(); setStatus(r.status);
        deps.rescan();
        const again = resumeWith;
        resumeWith = null;
        if (!again) { deps.toast(data.shared ? `What ${data.upstream} changed is in ${draftName()} now` : updated(data.upstream)); return; }
        run('Publishing…', async () => { const done = await sendPublish(...again); if (done) openDone(done, again[1], handlers); });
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
  es.addEventListener('status', e => setStatus(JSON.parse(e.data)));
  es.addEventListener('upstream', e => showUpstream(JSON.parse(e.data)));
  // A change made by another page of this user (or ours): look at the files and the status again,
  // at most every 2 s. This page's own saves need no new look at the files; and for a page saved,
  // here or there, the event says what changed in the status (d.pending, d.changed).
  let others = false, ask = false;
  es.addEventListener('changed', e => {
    let d = {};
    try { d = JSON.parse(e.data); } catch { /* look anyway */ }
    if (!ownChange(d.paths)) { others = true; forgetListing(); }   // the next save or lookup lists again
    if (status && typeof d.pending === 'number') {
      const paths = [...new Set([...(status.paths || []), ...d.paths])];
      if (status.pending !== d.pending || status.changed !== d.changed) setStatus({ ...status, pending: d.pending, unsent: !!status.unsent || (!!helping() && d.pending > 0), changed: d.changed, paths: d.changed === paths.length ? paths : status.paths });
      if (d.changed !== paths.length && d.changed <= 500) ask = true;   // not the pages this one knew of
    } else ask = true;
    if (!others && !ask) return;
    clearTimeout(rescanTimer);
    rescanTimer = setTimeout(async () => {
      if (others) { others = false; deps.rescan(); }
      if (!ask) return;
      ask = false;
      try { setStatus(await api('GET', '/api/git/status')); } catch { ask = true; /* with the next event */ }
    }, 2000);
  });
  es.addEventListener('files', () => { forgetListing(); deps.rescan(); });
  // Somebody else changed this draft, on the host or with git, and it is in here now.
  es.addEventListener('draft', e => {
    const d = JSON.parse(e.data), talk = (d.talk || []).length, n = d.files.length + d.more_files, who = d.authors.join(' and ');
    const what = n === 1 ? d.title || d.files[0] : plural(n, 'page'), there = d.of ? (d.authors.length === 1 && who === d.of ? 'this draft' : `${d.of}’s draft`) : 'your draft';
    if (n) deps.toast(who ? `${who} changed ${what} in ${there}${talk ? ', and commented' : ''}` : `${d.of ? `${d.of}’s` : 'Your'} draft was updated on the host: ${what} changed`);
    else if (talk) deps.toast(`${who || 'Somebody'} commented on ${talk === 1 ? d.title || d.talk[0] : plural(talk, 'page')} in ${there}`);
  });
  // A draft that this person helped with was published or taken back: their own pages are open again.
  es.addEventListener('guest', e => deps.toast(overText(JSON.parse(e.data))));
  // A pull request left for review was merged or closed on the host.
  es.addEventListener('published', e => {
    const d = JSON.parse(e.data);
    deps.toast(d.pr.state === 'merged'
      ? `Your changes were published on ${hostName(config)}: everyone can see them now${d.kept_draft ? '. What you wrote since is still yours alone' : ''}`
      : `Your request for a review was closed on ${hostName(config)}, and nothing was published. Your changes are still here.`);
    publishAgain();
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
}
