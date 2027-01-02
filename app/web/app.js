// The login page: logging in at the git host, with a token, a key or a secret, and registering.
// All text from the server reaches the page through textContent only.

import { askForAccess, copyText, hostLogo, hostName, loginLabel, loginLogo, loginName, repository, repoPath } from './hosts.js';

const TOKEN_HELP = {
  github: (repo) => `Choose this repository (${repo}) under “Only select repositories”, and give Contents and Pull requests read and write access.`,
  gitlab: () => 'It needs the scopes api and write_repository, and an expiry date.',
  gitea: () => 'It needs read and write access to repositories, read access to your user, and an expiry date.',
  azure: () => 'It needs Code: Read & write, for this organisation only, and an expiry date. With Project and Team: Read as well, you can ask anybody in the project for a review.',
};

const root = document.getElementById('root');
let csrf = '';
let cfg = {};   // what the server says about itself (/api/config)
const SESSION = 'docs-editor:session';   // the channel the pages talk on (editor/api.js)
let waiting = false;   // the login page is showing, and nobody has begun to type

async function api(method, path, body) {
  const opt = { method, headers: { 'X-Docs-Editor': '1' }, credentials: 'same-origin' };
  if (body !== undefined) {
    opt.headers['Content-Type'] = 'application/json';
    opt.body = JSON.stringify(body);
  }
  if (csrf) opt.headers['X-CSRF-Token'] = csrf;
  const r = await fetch(path, opt).catch(() => { throw new Error('the server can’t be reached: check your connection, and try again'); });
  let data = {};
  try { data = await r.json(); } catch { /* empty body */ }
  if (!r.ok) {
    const e = new Error(data.error || `request failed (${r.status})`);
    e.status = r.status;
    e.data = data;
    throw e;
  }
  return data;
}

// Element builder: attributes are set as properties or attributes, text only via textContent.
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'text') el.textContent = v;
    else if (k === 'class') el.className = v;
    else el.setAttribute(k, v === true ? '' : String(v));
  }
  for (const kid of kids.flat()) if (kid != null) el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return el;
}

const ended = (s) => { const t = String(s).trim(); return t + (/[.!?]$/.test(t) ? '' : '.'); };
const sentence = (s) => { const t = ended(s); return t.charAt(0).toUpperCase() + t.slice(1); };

// Something kept in this tab for the login page, once.
function take(key) {
  try { const v = sessionStorage.getItem(key) || ''; sessionStorage.removeItem(key); return v; } catch { return ''; /* no storage */ }
}
function keep(key, value) {
  try { sessionStorage.setItem(key, value); } catch { /* no storage */ }
}

/* ---------- The page ---------- */

// `title` and what stands under it, the card, and what stands below the card.
function show({ title, sub, card, below }) {
  const first = !root.querySelector('h1');
  const head = h('h1', { text: title, tabindex: '-1' });
  const help = /^(https:|mailto:)/.test(cfg.help || '') ? h('a', { href: cfg.help, target: '_blank', rel: 'noreferrer', text: 'Help with logging in' }) : null;
  const under = [...(below || []), ...(below && help ? [' · '] : []), ...(help ? [help] : [])];
  root.replaceChildren(h('header', { class: 'head' }, mark(), head,
    sub ? h('p', { class: 'sub' }, sub) : null), h('div', { class: 'card' }, card), ...(under.length ? [h('p', { class: 'below' }, under)] : []));
  root.classList.toggle('step', !first);
  document.title = `${title} · ${cfg.title && cfg.title !== title ? cfg.title : 'Docs editor'}`;
  const input = root.querySelector('input:not([type=radio])');
  if (input) input.focus();
  else if (!first) head.focus();   // another step: say so to somebody who can't see it
}

// The administrator's logo (site.logo), or the editor's.
const mark = () => (cfg.logo ? h('img', { class: 'mark own', src: cfg.logo, alt: '' }) : h('img', { class: 'mark', src: '/static/icon.png', alt: '', width: 44, height: 44 }));
const notice = (text, attrs = {}) => h('div', { class: 'notice', role: 'status', text, ...attrs });
const warnings = (list) => (list || []).map((w) => h('div', { class: 'notice warn', text: w }));
const link = (text, onclick) => h('button', { type: 'button', class: 'link', text, onclick });

function field(label, attrs, hint) {
  const id = 'f-' + attrs.name, input = h('input', { id, 'aria-describedby': hint ? id + '-hint' : null, spellcheck: 'false', autocapitalize: 'none', ...attrs });
  let box = input;
  if (attrs.type === 'password') {
    const eye = h('button', { type: 'button', class: 'reveal', text: 'Show', 'aria-controls': id, onclick: () => {
      const on = input.type === 'password';
      input.type = on ? 'text' : 'password';
      eye.textContent = on ? 'Hide' : 'Show';
      input.focus();
    } });
    box = h('div', { class: 'secret' }, input, eye);
  }
  return h('div', { class: 'field' }, h('label', { for: id, text: label }), box, hint ? h('div', { class: 'hint', id: id + '-hint' }, hint) : null);
}

// Runs `fn` for a button, which says `doing` meanwhile; an error shows in `err`.
async function busy(btn, err, doing, fn) {
  const label = [...btn.childNodes];
  err.replaceChildren();
  btn.disabled = true;
  btn.setAttribute('aria-busy', 'true');
  btn.replaceChildren(h('span', { class: 'spin', 'aria-hidden': 'true' }), doing);
  try { await fn(); } catch (e) { err.textContent = sentence(e.message); } finally {
    btn.disabled = false;
    btn.removeAttribute('aria-busy');
    btn.replaceChildren(...label);
  }
}

const errorLine = () => h('div', { class: 'error', role: 'alert' });

// A form whose submit runs `fn(values)`.
function form(fields, submitLabel, doing, fn, err = errorLine()) {
  const btn = h('button', { class: 'primary wide', type: 'submit', text: submitLabel });
  const f = h('form', { novalidate: true }, err, ...fields, btn);
  f.addEventListener('submit', (ev) => {
    ev.preventDefault();
    const empty = [...f.elements].find((i) => i.required && !i.value.trim() && !i.closest('[hidden]'));   // the rest is the server's to judge
    if (empty) {
      err.textContent = `Fill in: ${empty.labels[0].textContent}.`;
      empty.focus();
      return;
    }
    busy(btn, err, doing, () => fn(Object.fromEntries(new FormData(f))));
  });
  return f;
}

// Somebody wants to log in as another account than before: kept until they are logged in.
const SWITCH = 'docs-editor:switch';
const switching = () => { try { return !!sessionStorage.getItem(SWITCH); } catch { return false; } };

const leaving = () => new Promise((r) => setTimeout(r, 10000));   // the button stays as it is while the browser leaves

// Logged in: the same address again, which now answers with the page that was asked for.
function enter() {
  waiting = false;
  take(SWITCH);
  tell();
  location.reload();
  return leaving();
}
// This browser's other tabs: somebody is logged in.
function tell() {
  const ch = new BroadcastChannel(SESSION);
  ch.postMessage('in');
  ch.close();
}

/* ---------- Where somebody wanted to go ---------- */

const PLACE = 'docs-editor:place';

// From before the host: an address on this server, or the start page.
function placeBefore() {
  const at = take(PLACE);
  try {
    const u = new URL(at, location.origin);
    if (at.startsWith('/') && u.origin === location.origin && !/^\/(login|api|static|launch|admin)\b/.test(u.pathname)) return u.pathname + u.search + u.hash;
  } catch { /* not an address */ }
  return '/';
}

// From a page that was open when somebody lost their access (editor/relogin.js): {login, link, token}.
function noAccessBefore() {
  try { const d = JSON.parse(take('docs-editor:no-access')); return d && typeof d.login === 'string' ? d : null; } catch { return null; }
}

/* ---------- Start ---------- */

async function boot() {
  let back = null;
  try {
    cfg = await api('GET', '/api/config');
    if (location.pathname === '/login/done') {   // from the host: how it went
      root.querySelector('[role=status]')?.replaceChildren('Logging you in…');
      back = await api('POST', '/api/login/oauth/result', {}).catch((e) => ({ error: e.message }));
      if (back.again) { again(back); return; }
      history.replaceState(null, '', placeBefore());
      if (back.register) { register(cfg, back.register); return; }
    }
    const s = await api('GET', '/api/session').catch((e) => { if (e.status === 401) return null; throw e; });
    if (!s) {
      const none = noAccessBefore();
      login(cfg, back || (none && { no_access: none }));
      return;
    }
    csrf = s.csrf;
    home(s.user, cfg);
  } catch (e) {
    show({ title: 'Docs editor', card: [h('div', { class: 'error', role: 'alert', text: sentence(e.message) }),
      h('button', { class: 'primary wide', type: 'button', text: 'Try again', onclick: () => location.reload() })] });
  }
}

// Back from the host with the browser's Back button: the page as it was left, its button still waiting.
window.addEventListener('pageshow', (ev) => { if (ev.persisted) location.reload(); });

// Logged in meanwhile, in another tab: this one goes on too.
document.addEventListener('input', () => { waiting = false; });
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') goOn(); });
new BroadcastChannel(SESSION).addEventListener('message', (ev) => { if (ev.data === 'in') goOn(); });
async function goOn() {
  if (!waiting) return;
  const r = await fetch('/api/session', { headers: { 'X-Docs-Editor': '1' }, credentials: 'same-origin', cache: 'no-store' }).catch(() => null);
  if (r && r.ok && waiting) location.reload();
}

// This window was opened by a page that waits for a new login (editor/relogin.js).
function again(back) {
  const ok = !!back.ok;
  const ch = new BroadcastChannel('docs-editor:login');
  ch.postMessage({ ok, register: !!back.register, error: back.error || '', other: back.other || '', no_access: back.no_access || null });
  ch.close();
  if (ok) tell();
  show({ title: ok ? 'You are logged in' : 'That did not work', card: [h('p', { class: 'center', text: ok ? 'You can close this window and go on where you were.' : 'Close this window: the page you came from says what to do.' })] });
  window.close();
}

/* ---------- Logging in ---------- */

const repoName = (cfg) => repository(cfg).split('/').filter(Boolean).pop() || '';
const heading = (cfg) => ({ title: cfg.title || (cfg.upstream ? `Log in to ${repoName(cfg)}` : 'Log in'),
  sub: cfg.text ? [h('span', { text: cfg.text })] : cfg.upstream ? [hostLogo(cfg), h('span', { text: repository(cfg) })] : null });

// What to say above the login: how the one before ended, or why this one didn't work.
function words(cfg, back) {
  const out = [], err = errorLine(), why = take('docs-editor:logout-reason'), left = take('docs-editor:token-deleted');
  if (left === 'host') out.push(notice(`You are logged out here. In this browser you are still signed in to ${loginName(cfg)}: on a shared computer, sign out there too.`, { id: 'tokenNote' }));
  else if (left) out.push(notice(`You are logged out, and this server no longer has your token. The token itself still works on ${hostName(cfg)}: delete it there if you no longer need it.`, { id: 'tokenNote' }));
  if (why) err.textContent = `You were logged out: ${ended(why)}`;
  if (back && back.error) err.textContent = sentence(back.error) + ' ';
  return { out, err };
}

// To the host and back.
async function toHost(ask = switching() ? 'account' : '') {
  const { url } = await api('POST', '/api/login/oauth', ask ? { ask } : {});
  keep(PLACE, location.pathname + location.search + location.hash);
  location.assign(url);
  await leaving();
}

/* Somebody the host knows, and doesn't show the repository to: what they can do. `who`: {login, link}, the
   link being where their organisation has them sign in. `token`: they came with one. */
function noAccess(cfg, who, token) {
  waiting = false;
  const host = hostName(cfg), docs = cfg.title || repoName(cfg), err = errorLine(), steps = [];
  const step = (title, text, ...act) => steps.push(h('li', {}, h('b', { text: title }), h('p', { class: 'hint', text }), ...act));
  const out = (href, text) => h('a', { class: 'button', href, target: '_blank', rel: 'noreferrer', text });
  const again = h('button', { type: 'button', text: 'Switch account' });
  again.addEventListener('click', () => busy(again, err, `Taking you to ${loginName(cfg)}…`, () => toHost('account')));
  if (token) step('Is it the right token?', `It must be made for this repository, by an account that may open it.`, h('button', { type: 'button', text: 'Use another token', onclick: () => tokenLogin(cfg, (cfg.login || []).includes('oauth')) }));
  else if (cfg.sign_out_at) step('Do you have another account?', `Sign out at ${host} first, and then log in here again.`, out(cfg.sign_out_at, `Open ${host}`), h('button', { type: 'button', text: 'Log in again', onclick: () => login(cfg) }));
  else step('Do you have another account?', cfg.kind === 'azure' ? 'For example your work account, rather than a private one.' : 'For example the one you use at work.', again);
  if (/^https:\/\//.test(who.link || '')) {
    const org = (cfg.upstream || '').split('/')[1];
    step('Does your organisation use single sign-on?', `Then ${host} shows its repositories only after you have signed in there.${token ? ` A classic token also has to be allowed for the organisation: “Configure SSO”, beside the token at ${host}.` : ''}`, out(who.link, `Sign in to ${org}`),
      h('button', { type: 'button', text: 'Try again', onclick: (ev) => (token ? tokenLogin(cfg, (cfg.login || []).includes('oauth')) : busy(ev.currentTarget, err, 'Trying…', () => toHost())) }));
  }
  const text = askForAccess(cfg, who.login, 'read'), words = h('textarea', { readonly: true, rows: 7, 'aria-label': 'Request', hidden: true });
  words.value = text;
  const copy = h('button', { type: 'button', text: 'Copy a request', onclick: async () => {
    if (await copyText(text)) { copy.textContent = 'Copied'; return; }
    words.hidden = false;   // no clipboard here: to copy by hand
    words.select();
  } });
  step('Ask for access', `Whoever manages ${repoPath(cfg)} at ${host} can give it. The request says all they need to know.${cfg.kind === 'github' && !token ? ' When nobody can open it, the login app may not be installed on the repository yet.' : ''}`, copy, words);
  show({ title: `You can’t open ${docs} yet`, sub: [h('span', { class: 'pill' }, hostLogo(cfg), h('span', {}, token ? 'A token of ' : `Logged in at ${loginName(cfg)} as `, h('b', { text: who.login })))],
    card: [err, h('ol', { class: 'steps' }, steps)], below: [link('Back to the login', () => login(cfg))] });
}

function login(cfg, back) {
  if (back && back.no_access) { noAccess(cfg, back.no_access, !!back.no_access.token); return; }
  waiting = true;
  if (cfg.mode === 'local') {
    show({ title: 'Docs editor', card: [h('p', { text: 'Open the link printed in the terminal where the editor was started. It works once, for one minute; restart the editor for a new one.' })] });
    return;
  }
  if (cfg.kind === 'hosted') { keyLogin(cfg, 'key'); return; }
  const ways = cfg.login || [], said = words(cfg, back);
  if (!ways.includes('oauth')) { tokenLogin(cfg, false, said); return; }
  if (switching() && cfg.sign_out_at) said.out.push(h('div', { class: 'notice', role: 'status' }, `To log in as someone else, sign out at ${hostName(cfg)} first. `,
    h('a', { href: cfg.sign_out_at, target: '_blank', rel: 'noreferrer', text: `Open ${hostName(cfg)}` })));
  const btn = h('button', { type: 'button', class: 'host wide' }, loginLogo(cfg), loginLabel(cfg));
  btn.addEventListener('click', () => busy(btn, said.err, `Taking you to ${loginName(cfg)}…`, () => toHost()));
  show({ ...heading(cfg), card: [...said.out, said.err, btn,
    h('p', { class: 'hint center', text: `${cfg.kind === 'azure' ? 'Use your work or school account. ' : ''}Your access on ${hostName(cfg)} decides what you can do here.` })],
  below: ways.includes('token') ? [link('Use a token instead', () => tokenLogin(cfg, true))] : null });
}

function tokenLogin(cfg, other, said = words(cfg)) {
  const name = hostName(cfg), rules = [];
  if (cfg.token_max_days || !cfg.classic_tokens) rules.push(h('p', { id: 'tokenRules', text: 'This server only takes '
    + (cfg.classic_tokens ? 'tokens' : 'fine-grained tokens') + (cfg.token_max_days ? ` that expire within ${cfg.token_max_days} days.` : ', no classic ones.') }));
  const f = form([field(`${name} token`, { name: 'token', type: 'password', autocomplete: 'off', required: true }, [
    h('p', {}, 'No token yet? ', cfg.token_page ? h('a', { href: cfg.token_page, target: '_blank', rel: 'noreferrer', text: `Make one on ${name}` }) : `Make one on ${name}`, '. ',
      TOKEN_HELP[cfg.kind] ? TOKEN_HELP[cfg.kind](repoName(cfg)) : ''), ...rules])],
  'Log in', 'Logging in…', async (v) => {
    const r = await api('POST', '/api/login/token', { token: v.token }).catch((e) => {
      if (!e.data || !e.data.no_access) throw e;
      return e.data;
    });
    if (r.no_access) { noAccess(cfg, r.no_access, true); return; }
    if (r.register) register(cfg, r);
    else await done(r, cfg);
  }, said.err);
  show({ ...heading(cfg), card: [...said.out, f], below: other ? [link(`${loginLabel(cfg)} instead`, () => login(cfg))] : null });
}

function register(cfg, r) {
  waiting = false;
  show({ title: `Welcome, ${r.name || r.login}`, sub: 'One thing before you start', card: [...warnings(r.warnings),
    h('p', { text: 'What you write is saved in the repository under this name and email address. Others who can read it will see them.' }),
    form([field('Display name', { name: 'name', type: 'text', value: r.name, required: true, autocomplete: 'name' }),
      field('Commit email', { name: 'email', type: 'email', value: r.email, required: true, autocomplete: 'email' })],
    'Register', 'Registering…', async (v) => done(await api('POST', '/api/register/token', { ticket: r.ticket, name: v.name, email: v.email }), cfg, true))],
  below: [`Not ${r.login}? `, link('Log in with another account', () => { keep(SWITCH, '1'); login(cfg); })] });
}

// A repository the server keeps itself: an access key, or a name and a secret.
function keyLogin(cfg, way) {
  const f = way === 'key'
    ? form([field('Access key', { name: 'key', type: 'password', autocomplete: 'current-password', required: true })], 'Log in', 'Logging in…',
      async (v) => done(await api('POST', '/api/login/key', { key: v.key }), cfg))
    : form([field('Account name', { name: 'login', type: 'text', autocomplete: 'username', required: true }),
      field('Secret', { name: 'secret', type: 'password', autocomplete: 'current-password', required: true })], 'Log in', 'Logging in…',
    async (v) => done(await api('POST', '/api/login/secret', { login: v.login, secret: v.secret }), cfg));
  const why = take('docs-editor:logout-reason');
  if (why) f.querySelector('.error').textContent = `You were logged out: ${ended(why)}`;
  show({ ...heading(cfg), card: [f, h('p', { class: 'center' }, way === 'key'
    ? link('Use a name and secret instead', () => keyLogin(cfg, 'secret')) : link('Use an access key instead', () => keyLogin(cfg, 'key')))],
  below: ['New here? ', link('Register', () => newAccount(cfg))] });
}

function newAccount(cfg) {
  const own = h('div', { hidden: true }, field('Your secret', { name: 'secret', type: 'password', autocomplete: 'new-password', minlength: 16, required: true }, 'At least 16 characters.'));
  const pick = (ev) => { own.hidden = ev.target.value !== 'secret'; };
  const method = h('fieldset', { class: 'choice' }, h('legend', { text: 'How you log in' }),
    h('label', {}, h('input', { type: 'radio', name: 'method', value: 'key', checked: true, onchange: pick }), 'Give me an access key, to keep in a password manager'),
    h('label', {}, h('input', { type: 'radio', name: 'method', value: 'secret', onchange: pick }), 'I choose my own secret'));
  show({ title: 'Register', sub: cfg.open_registration ? null : 'With an invite code from your administrator', card: [
    form([...(cfg.open_registration ? [] : [field('Invite code', { name: 'invite', type: 'text', autocomplete: 'off', required: true })]),
      field('Account name', { name: 'login', type: 'text', autocomplete: 'username', required: true }),
      field('Display name', { name: 'name', type: 'text', autocomplete: 'name' }, 'Others see this name beside what you write. Leave it empty to use the account name.'),
      field('Commit email', { name: 'email', type: 'email', required: true, autocomplete: 'email' }, 'Saved with every change you publish.'),
      method, own],
    'Register', 'Registering…', async (v) => done(await api('POST', '/api/register', { invite: v.invite || null, login: v.login, name: v.name, email: v.email, method: v.method, secret: v.method === 'secret' ? v.secret : null }), cfg, true))],
  below: ['Registered already? ', link('Log in', () => login(cfg))] });
  waiting = false;
}

/* ---------- Logged in ---------- */

// `first`: just registered; the site has a word of welcome then (site.js).
async function done(r, cfg, first) {
  if (first) keep('docs-editor:welcome', '1');
  const s = await api('GET', '/api/session');
  csrf = s.csrf;
  if (!r.access_key) { await home(s.user, cfg, first ? [] : r.warnings); return; }   // registering has shown them
  const key = h('div', { class: 'key', text: r.access_key });
  const copy = h('button', { type: 'button', text: 'Copy', onclick: async () => {
    try { await navigator.clipboard.writeText(r.access_key); copy.textContent = 'Copied'; } catch {
      getSelection().selectAllChildren(key);   // no clipboard here (http): at least it is selected
    }
  } });
  waiting = false;
  show({ title: 'Your access key', sub: 'This is your login from now on', card: [
    h('p', { text: 'It is shown only now, and the server keeps no readable copy: store it in your password manager. Whoever has it can log in as you.' }),
    key, h('div', { class: 'row' }, copy, h('button', { class: 'primary', type: 'button', text: 'I have stored it', onclick: () => home(s.user, cfg) }))] });
}

function home(user, cfg, warn) {
  if (!(warn && warn.length)) return enter();   // the server serves editors the editor, viewers the site
  waiting = false;
  const err = errorLine();
  const logout = (ev) => busy(ev.currentTarget, err, 'Logging out…', async () => {
    const r = await api('POST', '/api/logout', {});
    if (r.at_host || r.token_deleted) keep('docs-editor:token-deleted', r.at_host ? 'host' : '1');
    csrf = '';
    login(cfg);
  });
  show({ title: 'You are logged in', sub: `${user.name || user.login} · ${user.role === 'editor' ? 'can edit' : 'read only'}`, card: [err, ...warnings(warn),
    h('div', { class: 'row' }, h('button', { type: 'button', text: 'Log out', onclick: logout }), h('button', { class: 'primary', type: 'button', text: 'Continue', onclick: enter }))] });
  return undefined;
}

boot();
