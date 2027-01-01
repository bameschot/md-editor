/* Logging in without leaving the page, which keeps what is typed in it:

   - when the session is over (api.js asks for it, for whichever request found out);
   - before publishing, when the last login is long ago (server.publish_login_hours);
   - when somebody asks for it: their login ends soon, or their access on the host has changed.

   The new login replaces this browser's session. It has to be the same person's: the server refuses
   anybody else's. */

import { config, leavePage, sameAgain, session, sessions, startOver } from './api.js';
import { hostName, loginLabel, loginLogo, loginName, repoPath } from '../hosts.js';

function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'text') e.textContent = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? '' : String(v));
  }
  e.append(...kids.flat().filter(Boolean));
  return e;
}
const sentence = s => { const t = String(s).trim(); return t.charAt(0).toUpperCase() + t.slice(1) + (/[.!?]$/.test(t) ? '' : '.'); };

/* Do `fn`; when the server first wants a new login, ask for one and do it again. Without one, the
   server's answer is thrown on. */
export async function withLogin(fn) {
  try { return await fn(); } catch (e) {
    const kind = e.data && e.data.login;
    if (!kind || !(await open({ kind, fresh: true, title: 'Log in again to publish',
      text: `Your last login as ${session.user.login} is a while ago. Nothing you typed is lost.` }))) throw e;
    return fn();
  }
}

// The session is over. Ends when somebody is logged in again; the page can't be used until then.
export const askToGoOn = why => open({ kind: session.login, must: true, title: 'Log in to go on',
  text: `${why ? sentence(why) : 'Your session has ended.'} Your page is still here, and anything not saved yet is sent once you are back.` });

// Somebody wants to log in anew. Whether they did.
export const loginAgain = (title, text) => open({ kind: session.login, title, text });

// A word for the login page.
function keep(key, value) { try { sessionStorage.setItem(key, value); } catch { /* no storage */ } }

let n = 0;
const waiting = new Set();   // the windows of this page that wait for a login: what each does to look for one
function open({ kind, title, text, must = false, fresh = false }) {
  const id = 'relogin' + ++n;
  const err = el('p', { class: 'lg-error', role: 'alert', hidden: true });
  const fail = (x, ...more) => { err.replaceChildren(sentence(x.message || x), ...more.filter(Boolean).flatMap(m => [' ', m])); err.hidden = false; };
  // The host let somebody in, and it doesn't do here: another account than this page's, or no access any more.
  function refused(d) {
    const none = d.no_access, me = session.user.login, other = d.other || (none && none.login !== me ? none.login : '');
    if (other && kind === 'oauth') {
      if (!fresh || config.kind !== 'azure') ask = 'account';   // (Microsoft's "login" asks which one as well)
      const out = config.sign_out_at;
      fail(`You came back from ${loginName(config)} as ${other}, and this page is for ${me}. ${out ? 'Sign out there first, and try again' : `Try again, and choose ${me} there`}`,
        out ? el('a', { href: out, target: '_blank', rel: 'noreferrer', text: `Open ${hostName(config)}` }) : null);
    } else if (none) {
      fail(`${hostName(config)} shows ${other || me} no access to ${repoPath(config)}${other ? '' : ' any more'}`, must ? el('button', { type: 'button', class: 'lg-link', text: 'What you can do', onclick: () => {
        keep('docs-editor:no-access', JSON.stringify({ ...none, token: kind === 'token' }));   // for the login page (app.js)
        leavePage();
      } }) : null);
    } else fail(d.error);
  }
  const body = el('div', { class: 'lg-way' });
  let done = false, closed = false, ask = fresh ? 'login' : '';
  const dlg = el('dialog', { class: 'lg-dlg' + (must ? ' lg-must' : ''), id: 'reloginDlg', 'aria-labelledby': id, tabindex: must ? '-1' : null },
    el('h2', { id, text: title }), el('p', { class: 'lg-text', text }),
    must && kind !== 'local' ? el('p', { class: 'lg-as' }, 'Logging in as ', el('b', { text: session.user.name || session.user.login })) : null, err, body);

  // Logged in here, in the window of the host, or in another tab.
  async function look(said) {
    if (closed) return;
    try {
      if (await sameAgain()) { done = true; dlg.close(); } else if (said) throw new Error('That did not log you in: try again');
    } catch (x) { if (said) fail(x); }
  }
  waiting.add(look);
  const host = new BroadcastChannel('docs-editor:login');   // the host's window tells how it went (app.js, again())
  host.onmessage = ({ data }) => (data.ok ? look(true) : data.register ? startOver().catch(fail) : refused(data));
  // A new session, in place of one that is still good, is no news here.
  const other = () => { if (must && document.visibilityState === 'visible') look(false); };
  const stop = must ? sessions.onLogin(() => look(false)) : () => {};
  document.addEventListener('visibilitychange', other);
  addEventListener('focus', other);
  const timer = kind === 'local' ? setInterval(other, 3000) : 0;

  const quit = must
    ? el('button', { type: 'button', class: 'lg-link', text: 'Log in as someone else', onclick: () => { keep('docs-editor:switch', '1'); leavePage('/'); } })
    : el('button', { type: 'button', class: 'btn', text: 'Cancel', onclick: () => dlg.close() });
  const row = go => (must ? [go, el('p', { class: 'lg-foot' }, kind === 'local' ? null : quit)] : el('div', { class: 'dlg-actions' }, quit, go));

  function atHost() {
    const go = el('button', { type: 'button', class: 'btn host' }, loginLogo(config), loginLabel(config));
    go.addEventListener('click', async () => {
      err.hidden = true;
      const win = window.open('about:blank', 'docs-editor-login', 'popup,width=560,height=720');   // now, in the click: later it would be blocked
      if (!win) { fail('The browser blocked the window: allow pop-ups for this page, and try again'); return; }
      try { win.location.replace((await login('oauth', { account: session.user.account, again: true, ask })).url); } catch (x) { win.close(); fail(x); }
    });
    body.replaceChildren(el('p', { class: 'lg-hint', text: `${loginName(config)} opens in a window of its own.` }), ...[row(go)].flat());
    return go;
  }
  function withSecret() {
    const what = kind === 'token' ? `${hostName(config)} token` : kind === 'secret' ? 'Secret' : 'Access key';
    const input = el('input', { class: 'lg-field', id: id + 'f', type: 'password', required: true, spellcheck: 'false', autocomplete: kind === 'token' ? 'off' : 'current-password' });
    const go = el('button', { type: 'submit', class: 'btn primary', text: 'Log in' });
    const form = el('form', {}, el('label', { class: 'lg-label', for: id + 'f', text: what }), input, row(go));
    form.addEventListener('submit', async ev => {
      ev.preventDefault();
      if (!input.value.trim()) { input.focus(); return; }
      go.disabled = true; err.hidden = true;
      const sent = kind === 'token' ? { token: input.value } : kind === 'secret' ? { login: session.user.login, secret: input.value } : { key: input.value };
      try {
        // `account`: someone else's login is refused, rather than making this their page.
        const r = await login(kind, { ...sent, account: session.user.account });
        if (r.register) { await startOver(); return; }   // not registered (any more, or yet: a reader who may edit now)
        sessions.tell('in');
        for (const l of waiting) await l(l === look);
      } catch (x) { if (x.data && x.data.no_access) refused(x.data); else fail(x); input.select(); } finally { go.disabled = false; }
    });
    body.replaceChildren(form);
    return input;
  }
  const first = kind === 'oauth' ? atHost() : kind === 'local' ? null : withSecret();
  if (kind === 'local') body.replaceChildren(el('p', { class: 'lg-hint', text: 'Start the editor again in its terminal, and open the link it prints. This page goes on by itself then.' }));

  if (must) dlg.addEventListener('cancel', ev => ev.preventDefault());   // Escape
  document.body.append(dlg);
  dlg.showModal();
  // It can come up while somebody is typing: what they type goes nowhere, until they have stopped.
  if (must) {
    dlg.focus();
    let quiet = 0;
    const settle = () => { clearTimeout(quiet); quiet = setTimeout(() => { if (first && !closed && document.activeElement === dlg) first.focus(); }, 800); };
    dlg.addEventListener('keydown', settle);
    settle();
  } else if (first) first.focus();
  return new Promise(resolve => dlg.addEventListener('close', () => {
    if (must && !done) { dlg.showModal(); return; }   // some browsers close it at a second Escape all the same
    closed = true;
    waiting.delete(look);
    host.close(); stop(); clearInterval(timer);
    document.removeEventListener('visibilitychange', other);
    removeEventListener('focus', other);
    for (const i of dlg.querySelectorAll('input')) i.value = '';
    dlg.remove();
    resolve(done);
  }));
}

// Not through api(): a wrong login is a 401, which elsewhere means that the page's session is over.
async function login(kind, body) {
  const r = await fetch(`/api/login/${kind}`, { method: 'POST', credentials: 'same-origin', cache: 'no-store',
    headers: { 'X-Docs-Editor': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body) }).catch(() => { throw new Error('The server can’t be reached: check your connection, and try again'); });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(d.error || `The server refused (${r.status})`), { data: d });
  return d;
}
