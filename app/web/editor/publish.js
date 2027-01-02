/* The publish window: the pages you changed (click one to see what changed, or discard it), a
   summary, and Publish now or Ask for review, which then asks whom (askreview.js). The same window says so when everything is published,
   when a review is open, and afterwards that everyone can see it, with the way there. Branch,
   commits and backups are under Details.

   The server says what would be published (/api/git/publish/preview); `h` (git.js) does the work:

     send(form)         publish; the server's answer, or null when something else has to come first
     withdraw()         take the draft back from review
     people()           who can be asked for one
     preview()          ask again what would be published
     discard(path)      that page as it is on main again -> what undo() takes
     undo(what)
     act.{check, update, commit}    the buttons under Details
     status(), upstream()           what git.js knows now
     view(path)         read that page
     edit(path)         write in it, with its changes beside it
     active()           the page that is open
     comments(files)    how many comments are open on them
     talk(path)         that page with its comments beside it
     reading()          whether the page behind it is the site, not the editor
     toast(text)        for when the window was closed meanwhile
     closed()

   Everything from the server reaches the page through textContent; the pull request link is one
   the server checked to be on the upstream's own host. */

import { config } from './api.js';
import { hostName } from '../hosts.js';
import { changesIn, countOf, discarded, discardTitle, isPage, mainName, openAll, STATUS, whereOf } from './allchanges.js';
import { answerList, verdict } from './answer.js';
import { askedList, askedNames, askForm, copyLink, refused } from './askreview.js';
import { el, icon, plural } from './compare.js';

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
const FIRST = 8;      // pages listed before "Show all"
// What was filled in and not sent yet, of the draft it is about: a window that was closed by mistake has it again.
const KEPT = 'docs-editor:publish';
const keptOf = branch => { try { const k = JSON.parse(sessionStorage.getItem(KEPT)); return k && k.branch === branch ? k : null; } catch { return null; } };
const keep = k => { try { if (k) sessionStorage.setItem(KEPT, JSON.stringify(k)); else sessionStorage.removeItem(KEPT); } catch { /* no storage */ } };

export function prLink(pr, text) {
  return pr && pr.url && pr.url.startsWith('https://')
    ? el('a', { href: pr.url, target: '_blank', rel: 'noopener noreferrer', text: text })
    : null;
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
/* Goes on to asking for a review. */
export const publishAsk = () => { if (dlg) win.ask(); };
export const publishOpen = () => !!dlg;
export function publishError(msg) { win.fail(msg); }
export function refreshDetails() { if (dlg) win.details(); }   // the status changed
export function closePublish() { dlg?.close(); }
/* The draft is at another commit now, `head`, and not by this window (which does not take away what is being filled in). */
export function publishStale(head) { if (dlg && !win.isDone()) win.stale(head); }
/* Something was published or closed elsewhere: look again, unless it just said so itself. */
export function publishAgain() { if (dlg && !win.isDone()) win.again(); }

function build(h) {
  const real = () => (h.status() || {}).base || 'main', base = () => mainName(real());
  let mine = null, p = null, working = false, finished = false, leaving = false, typed = false, all = false, step = false, kept = null, form = null, shown = new Set(), last = null;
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
      el('span', { class: 'pub-name' }, el('b', { text: name }), el('code', { text: whereOf(f) })));
    async function flip(on) {
      out.hidden = !on; open.setAttribute('aria-expanded', String(on));
      if (on) shown.add(last = key); else shown.delete(key);
      if (!on || out.firstChild) return;
      out.append(el('p', { class: 'pub-none', text: 'Comparing…' }));
      const q = p;
      try { out.replaceChildren((await changesIn(f, q)).box); } catch (x) { out.replaceChildren(el('p', { class: 'pub-none', text: x.message || String(x) })); }
    }
    if (shown.has(key)) flip(true);
    const drop = el('button', { type: 'button', class: 'btn pub-discard', 'aria-label': `Discard the changes in ${name}`, text: 'Discard',
      title: discardTitle(f, real()),
      onclick: () => work(drop, '', async () => {
        const what = await h.discard(f.path);
        await look();
        say(discarded(f, name, real()), 'Undo',
          b => work(b, '', async () => { await h.undo(what); await look(); }));
        said.querySelector('button').focus();
      }) });
    const n = inReview() && isPage(f.path) ? h.comments([f]) : 0;
    return el('li', { 'data-path': f.path }, el('div', { class: 'pub-file' }, open,
      n ? el('button', { type: 'button', class: 'pub-talk', title: 'Read and answer them', 'aria-label': `${plural(n, 'open comment')} on ${name}: read and answer`, onclick: () => { leaving = true; close(); h.talk(f.path); } }, icon('comment'), String(n)) : null, drop), out);
  }
  function say(text, label, fn) {
    said.replaceChildren(el('span', { text }), ...(label ? [el('button', { type: 'button', class: 'pub-undo', text: label, onclick: e => fn(e.currentTarget) })] : []));
    said.hidden = false;
  }
  function large() {
    if (working) return;
    openAll(p, { ...h, publish: null, edit: h.edit && (path => { leaving = true; close(); h.edit(path); }), changed: q => { if (dlg === mine) show(q); } }, last);
  }
  function list() {
    const n = p.files.length + (p.more_files || 0), few = all ? p.files : p.files.slice(0, FIRST), rest = n - few.length;
    return [el('div', { class: 'pub-top' }, el('h3', { class: 'pub-h', text: `${countOf(n, p.files.map(f => f.path))} changed` }),
      el('button', { type: 'button', class: 'pub-large', id: 'pubLarge', title: 'The pages on the left, what changed on the right', onclick: large, text: 'Open in a large view' })),
      el('ul', { class: 'pub-files', 'aria-label': 'What is published' }, few.map(row),
        rest ? el('li', { class: 'pub-rest' }, all || p.files.length <= FIRST ? `and ${p.more_files.toLocaleString('en')} more`
          : el('button', { type: 'button', text: `Show ${rest.toLocaleString('en')} more`, onclick: () => { all = true; show(p); } })) : null),
      said];
  }

  /* ---- what it shows ---- */
  function put(text, kids, acts) {
    head.textContent = text;
    err.hidden = true; said.hidden = true;
    kids = kids.flat(2).filter(Boolean);
    body.replaceChildren(...kids, ...(kids.includes(said) ? [] : [said]), err, ...(finished || step ? [] : [more]));
    foot.replaceChildren(...acts.filter(Boolean));
    if (!finished) details();
  }
  const comments = () => (p.files.length ? h.comments(p.files) : 0);
  const talkNote = () => {
    const n = comments();
    if (!n) return null;
    const first = p.files.find(f => isPage(f.path) && h.comments([f]));
    return note(`${plural(n, 'open comment')} on ${p.files.length === 1 ? 'this page' : 'these pages'}. `, first ? el('button', { type: 'button', class: 'pub-large', id: 'pubTalk', text: n === 1 ? 'Read and answer it' : 'Read and answer them', onclick: () => { leaving = true; close(); h.talk(first.path); } }) : null);
  };
  // How it stands, for the line under the heading.
  function standing() {
    const how = verdict(p.answers), said = (p.answers || []).filter(a => !a.again && a.good === (how === 'good') && !(a.good && a.changed)), names = askedNames(said);
    if (how === 'good') return `${names} ${said.length === 1 ? 'says' : 'say'} it looks good. Publish it when you are ready.`;
    if (how === 'changes') return `${names} ${said.length === 1 ? 'asks' : 'ask'} you to change something. Change it here, then ask to look again.`;
    return `Others look at your changes as “${(p.pr || p.asked).title || p.title}”. They can comment on them and change things in them, and say here whether it looks good.`;
  }
  const again = (a, b) => work(b, 'Asking…', async () => {
    const people = (p.asked && p.asked.people || []).map(x => x.account);
    await h.send({ title: '', description: '', review: { people: [...new Set([...people, a.account])], note: (p.asked && p.asked.note) || '', again: [a.account] } }, p.files);
    await look();
    say(`${a.name} is asked to look again.`);
  });
  const note = (...kids) => el('p', { class: 'pub-note' }, kids);
  const sub = text => el('p', { class: 'pub-sub', text });
  const link = (text, onclick, id) => el('button', { type: 'button', class: 'pub-large', id, text, onclick });
  // Who else wrote in it: on the host and in the history they count as its authors too.
  const helpedNote = () => (p.helped && p.helped.length ? note(`${askedNames(p.helped.map(name => ({ name })))} helped with this, and ${p.helped.length === 1 ? 'is named as an author' : 'are named as authors'} too.`) : null);

  function show(q) {
    const first = !p && !finished;
    p = q; finished = step = false; form = null;
    const had = first && p && keptOf(p.branch);
    if (had) { ({ kept, typed } = had); if (typed) title.value = had.title; desc.value = had.desc; }
    const s = h.status() || {}, b = base();
    if (!p) {
      put(`You are on ${s.branch}`, [sub('This is a branch you chose yourself. What you write here is saved and committed to it; publish it with git, as you are used to.')], [btn('Close', close, { primary: true })]);
    } else if (p.pr || p.asked) {
      const host = hostName(config);
      put('In review', [
        sub(standing()),
        askedList(p.asked, host, answerList((p.asked && p.asked.people) || [], p.answers || [], { ago, yours: true, again })),
        helpedNote(),
        el('p', { class: 'pub-acts' },
          link(p.asked && p.asked.people.length ? 'Change who looks' : 'Ask somebody', () => choose(), 'pubChange'),
          copyLink(p.branch, { id: 'pubLink', class: 'pub-large' }),
          prLink(p.pr, `Open on ${host}`),
          link('Take it back from review', takeBack, 'pubBack')),
        talkNote(),
        p.files.length ? list() : sub(`Nothing in it differs from ${b} any more.`),
        el('p', { class: 'pub-hint', text: 'You can go on writing: they see what you change.' })], [
        btn('Close', close),
        btn('Publish now', e => (comments() || verdict(p.answers) !== 'good' ? sure() : go(e.currentTarget, false)), { id: 'pubGo', primary: true })]);
    } else if (!p.files.length) {
      put('Everything is published', [sub(`Nothing you wrote differs from ${b}${b === real() ? ', which is what everyone sees' : ''}. Change a page, and it is listed here.`)], [btn('Close', close, { primary: true })]);
    } else {
      // (After a review that was taken back: as it was written for that.)
      if (!typed) { title.value = (p.was && p.was.title) || p.title || ''; if (p.was && !desc.value) desc.value = p.was.description || ''; }
      const ask = p.can_ask;
      desc.placeholder = 'Why the change';
      put('Publish your changes', [
        list(),
        h.comments(p.files) ? note(`${plural(h.comments(p.files), 'open comment')} ${h.comments(p.files) === 1 ? 'stays' : 'stay'} with the pages, for everyone who writes. Readers don’t see them.`) : null,
        helpedNote(),
        p.behind ? note(`Other people published meanwhile (${plural(p.behind, 'change')}): ${p.behind === 1 ? 'that is' : 'those are'} put together with yours first.`) : null,
        el('label', { class: 'pub-label', for: 'pubTitle', text: 'What did you change?' }), title,
        el('label', { class: 'pub-label', for: 'pubDesc' }, 'More about it ', el('span', { class: 'pub-opt', text: '(optional)' })), desc,
        ask ? el('p', { class: 'pub-hint', text: 'Publish now shows it to everyone at once. Ask for review shows it to the others who write first, and you publish it after that.' }) : null], [
        btn('Cancel', close),
        ask ? btn('Ask for review…', () => named() && choose(), { id: 'pubAsk', primary: p.review }) : null,
        btn('Publish now', e => go(e.currentTarget, false), { id: 'pubGo', primary: !(ask && p.review) })]);
    }
    if (first) setTimeout(() => dlg && !step && (p && p.files.length && !p.pr && !p.asked ? title.select() : (foot.querySelector('.primary') || foot.querySelector('button')).focus()));
  }
  const inReview = () => !!(p.pr || p.asked);
  function named() {
    if (inReview() || title.value.trim()) return true;
    title.focus(); fail('Say in a few words what you changed.');
    return false;
  }
  /* Whom to ask, and a note for them: the next step after Ask for review, and what Change shows. */
  function choose() {
    const changing = inReview();
    form = askForm(kept || p.asked || p.was, h.people);
    const n = p.files.length + (p.more_files || 0);
    const send = btn(changing ? 'Save' : 'Ask for review', e => { const left = form.typed(); if (left) { fail(`“${left}” is not chosen yet: press a name in the list, or empty that field.`); form.focus(); } else go(e.currentTarget, form.value()); }, { id: 'pubSend', primary: true });
    step = true;
    put(changing ? 'Who should look at it' : 'Ask for a review', [
      changing ? null : sub(`“${title.value.trim()}”, ${countOf(n, p.files.map(f => f.path))}`), form.box,
      el('p', { class: 'pub-hint', text: p.strategy === 'pr' ? `They are asked on ${hostName(config)} too, and see the note there.` : 'Everyone who writes can open your draft then, comment on it and change things in it, and sees the note with it.' })], [
      btn('Back', () => { kept = form.state(); form = null; back(); }), send]);
    form.focus();
  }
  // Nobody said yet that it looks good, or somebody asked something, and it isn't answered.
  function sure() {
    const n = comments(), how = verdict(p.answers), no = (p.answers || []).filter(a => !a.good && !a.again), old = (p.answers || []).some(a => a.good);
    step = true;
    put(how === 'changes' ? 'Publish without the changes?' : how ? 'Publish with open comments?' : 'Publish before the review is done?', [
      how === 'changes' ? sub(`${askedNames(no)} asked you to change something, and ${no.length === 1 ? 'hasn’t' : 'haven’t'} said since that it looks good.`)
        : how ? null : sub(old ? 'You changed things after it was said that it looks good. Nobody has looked at those.' : 'Nobody has said yet that it looks good.'),
      n ? sub(`${plural(n, 'comment')} ${n === 1 ? 'is' : 'are'} still open. ${n === 1 ? 'It stays' : 'They stay'} with the pages for everyone who writes; readers don’t see ${n === 1 ? 'it' : 'them'}.`) : null,
      sub('Publishing shows your changes to everyone as they are now.')], [
      btn('Back', back), btn('Publish anyway', e => go(e.currentTarget, false), { id: 'pubSure', primary: true })]);
    foot.querySelector('button').focus();
  }
  const back = () => work(foot, '', async () => { await look(); foot.querySelector('.primary')?.focus(); });
  function takeBack() {
    step = true;
    put('Take it back from review?', [
      sub(`Nobody else finds your draft in the editor any more${p.pr ? `, and the request on ${hostName(config)} is closed` : ''}.`),
      sub('You keep everything you wrote, and can ask again later.')], [
      btn('Back', back),
      btn('Take it back', e => work(e.currentTarget, 'Taking it back…', async () => {
        await h.withdraw();
        kept = null;
        if (dlg !== mine) return;
        await look();
        say('It is your own draft again.');
      }), { id: 'pubWithdraw', primary: true })]);
    foot.querySelector('.primary').focus();
  }
  async function go(b, review) {
    if (!named()) return;
    const changed = inReview() && !!review;
    await work(b, !review ? 'Publishing…' : changed ? 'Saving…' : 'Asking…', async () => {
      const r = await h.send(inReview() ? { title: '', description: '', review } : { title: title.value.trim(), description: desc.value, review }, p.files);
      if (!r) return;
      if (r.review) kept = null;
      form = null; typed = false; keep(null);
      if (dlg === mine) done(r, p.files, changed);
      else h.toast(r.published ? 'Published: everyone can see it now' : r.review ? 'Your changes are sent for review' : r.reason || 'Nothing to publish');
    });
  }
  title.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); desc.focus(); } });   // (never published by a key meant for the field)
  async function look() { const q = await h.preview(); if (dlg === mine) show(q); }

  function done(r, files, changed) {
    finished = true;
    step = false;
    const b = base(), pages = files.filter(f => f.status !== 'deleted' && isPage(f.path)), at = h.active();
    const first = pages.find(f => f.path === at) || pages[0];
    const see = f => { leaving = true; close(); h.view(f.path); };
    if (r.published) {
      const n = files.length;
      put('Published', [
        el('div', { class: 'pub-done' }, el('span', { class: 'pub-tick' }, icon('check')), el('h3', { text: 'Everyone can see it now' }),
          el('p', { text: `${n ? `${countOf(n, files.map(f => f.path))} ${n === 1 ? 'is' : 'are'}` : 'Your changes are'} ${b === real() ? `on ${b}` : 'published'}.${r.kept_draft ? ' What you typed meanwhile stays with you, until you publish again.' : ''}` })),
        pages.length > 1 ? el('ul', { class: 'pub-links' }, pages.slice(0, FIRST).map(f => el('li', {}, el('button', { type: 'button', text: f.title || f.path, onclick: () => see(f) })))) : null],
      [btn(h.reading() ? 'Close' : 'Go on writing', close), first ? btn('View page', () => see(first), { primary: true, id: 'pubView' }) : null]);
    } else if (r.review) {
      const host = hostName(config), who = (r.asked && r.asked.people) || [], not = who.filter(x => x.refused), link = r.reason ? prLink(r.pr, `Open on ${host}`) : null;
      put('Waiting for a review', [
        el('div', { class: 'pub-done' }, el('span', { class: 'pub-tick is-wait' }, icon('check')), el('h3', { text: r.reason ? 'It needs a review first' : changed ? 'The request is changed' : 'Your changes are sent for review' }),
          el('p', { text: r.reason ? `${host} publishes it once somebody ${who.length ? 'you asked' : 'else'} says that it looks good, and its checks have passed. Press Publish now again then. You see here when somebody answers.`
            : 'The others who write can open your draft, comment on it and change things in it, and say whether it looks good. You hear it here, and publish it then; you can go on writing meanwhile.' }),
          r.reason || !who.length ? null : el('p', { class: 'pub-why pub-asked', text: `${askedNames(who)} ${who.length === 1 ? 'is' : 'are'} asked, and ${who.length === 1 ? 'finds' : 'find'} it under Reviews.` }),
          not.length ? el('p', { class: 'pub-why', text: refused(not, host) }) : null,
          r.reason ? el('p', { class: 'pub-why', text: `${host} said: ${r.reason}` }) : null)],
      [link && Object.assign(link, { className: 'btn' }), r.reason && !who.length && p.can_ask ? btn('Ask somebody…', () => work(foot, '', async () => { finished = false; await look(); choose(); }), { id: 'pubAskNow' }) : null, h.status() && h.status().branch ? copyLink(h.status().branch, { id: 'pubLink' }) : null, btn('Close', close, { primary: true })]);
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
    const empty = p && !p.files.length && !p.pr && !p.asked && s.bundle;
    const act = (text, doing, fn) => btn(text, e => work(e.currentTarget, doing, async () => { if (await h.act[fn]() && dlg && p) await look(); else details(); }));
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
        empty ? btn('Close the draft branch', e => work(e.currentTarget, 'Closing…', async () => { if (await h.send({ title: '', description: '', review: false }, []) && dlg === mine) await look(); }),
          { title: `Back to ${s.base}; your next change starts a new one` }) : ''));
    if (at) [summary, ...more.querySelectorAll('button')].find(x => x.textContent === at)?.focus();
    if (working) for (const x of more.querySelectorAll('button')) x.disabled = true;
  }

  dlg = el('dialog', { class: 'pub-dlg', 'aria-labelledby': 'pubHead' },
    el('div', { class: 'dlg-head' }, head, el('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Close', onclick: close }, icon('x'))), body, foot);
  document.body.append(dlg);
  mine = dlg;
  const clock = setInterval(() => { if (!working) details(); }, 30000);   // keeps "… minutes ago" current
  dlg.addEventListener('close', () => {
    if (form) kept = form.state();
    if (p && !finished && (typed || desc.value.trim() || (kept && (kept.people.length || kept.note)))) keep({ branch: p.branch, title: title.value, desc: desc.value, typed, kept });
    clearInterval(clock); mine.remove(); dlg = null; win = null; if (!leaving) h.closed();
  });
  win = { show, done, fail, ask: () => { if (p && p.files.length && p.can_ask && !inReview() && named()) choose(); }, again: () => work(foot, '', look), stale: now => { if (!working && !step && p && p.head !== now) work(foot, '', look); }, details: () => { if (!working) details(); }, isDone: () => finished };
  dlg.showModal();
}
