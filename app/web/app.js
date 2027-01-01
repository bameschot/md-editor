// The login page: logging in at the git host, with a token, a key or a secret, and registering.
// All text from the server reaches the page through textContent only.

const HOST_NAMES = { github: 'GitHub', gitlab: 'GitLab', gitea: 'Gitea / Forgejo', azure: 'Azure DevOps', hosted: 'this server', local: 'this computer' };
const LOGIN_NAMES = { ...HOST_NAMES, azure: 'Microsoft' };   // where "Log in with …" leads
const TOKEN_HELP = {
  github: 'Use a fine-grained personal access token limited to this repository, with Contents and Pull requests set to read and write, and an expiry date.',
  gitlab: 'Use a personal or project access token with the api and write_repository scopes, and an expiry date.',
  gitea: 'Use an access token with repository read and write, and an expiry date.',
  azure: 'Use a personal access token with Code (read & write) for this organisation only, and an expiry date.',
};

const root = document.getElementById('root');
let csrf = '';

async function api(method, path, body) {
  const opt = { method, headers: { 'X-Docs-Editor': '1' }, credentials: 'same-origin' };
  if (body !== undefined) {
    opt.headers['Content-Type'] = 'application/json';
    opt.body = JSON.stringify(body);
  }
  if (csrf) opt.headers['X-CSRF-Token'] = csrf;
  const r = await fetch(path, opt);
  let data = {};
  try { data = await r.json(); } catch { /* empty body */ }
  if (!r.ok) {
    const e = new Error(data.error || `request failed (${r.status})`);
    e.status = r.status;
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

function show(...nodes) {
  root.replaceChildren(...nodes);
  const first = root.querySelector('input,button');
  if (first) first.focus();
}

function field(label, attrs) {
  const id = 'f-' + Math.random().toString(36).slice(2);
  return [h('label', { for: id, text: label }), h('input', { id, ...attrs })];
}

// A form whose submit runs `fn(values)` with a busy state and an error line.
function form(title, intro, fields, submitLabel, fn, extra = []) {
  const err = h('div', { class: 'error', role: 'alert' });
  const btn = h('button', { class: 'primary', type: 'submit', text: submitLabel });
  const f = h('form', { novalidate: true }, ...fields, ...extra, h('div', { class: 'row' }, btn), err);
  f.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    err.textContent = '';
    btn.disabled = true;
    try {
      await fn(Object.fromEntries(new FormData(f)));
    } catch (e) {
      err.textContent = e.message;
    } finally {
      btn.disabled = false;
    }
  });
  return h('div', { class: 'card' }, h('h1', { text: title }), intro ? h('p', { class: 'muted small', text: intro }) : null, f);
}

function warnings(list) {
  return (list || []).map((w) => h('div', { class: 'warn', text: w }));
}

async function boot() {
  let cfg;
  try {
    cfg = await api('GET', '/api/config');
  } catch (e) {
    show(h('div', { class: 'card' }, h('h1', { text: 'Docs editor' }), h('p', { class: 'error', text: e.message })));
    return;
  }
  let back = null;
  if (location.pathname === '/login/done') {   // from the host: how it went
    back = await api('POST', '/api/login/oauth/result', {}).catch((e) => ({ error: e.message }));
    history.replaceState(null, '', '/');
    if (back.again) { again(back); return; }
    if (back.register) { register(cfg, back.register); return; }
  }
  try {
    const s = await api('GET', '/api/session');
    csrf = s.csrf;
    home(s.user, cfg);
  } catch (e) {
    if (e.status !== 401) throw e;
    login(cfg, back);
  }
}

// This window was opened by the editor for a new login before publishing (editor/relogin.js).
function again(back) {
  const ok = !!back.ok;
  const ch = new BroadcastChannel('docs-editor:login');
  ch.postMessage({ ok, error: ok ? '' : back.error || 'That account is not registered here: log in with the one you had.' });
  ch.close();
  show(h('div', { class: 'card' }, h('h1', { text: ok ? 'You are logged in' : 'That did not work' }),
    h('p', { class: 'muted', text: 'You can close this window and go on in the editor.' })));
  window.close();
}

async function atHost(extra = {}) {
  location.assign((await api('POST', '/api/login/oauth', extra)).url);
  await new Promise((r) => setTimeout(r, 10000));   // the button stays as it is while the browser leaves
}

function login(cfg, back) {
  if (cfg.mode === 'local') {
    show(h('div', { class: 'card' }, h('h1', { text: 'Docs editor' }),
      h('p', { class: 'muted', text: 'Open the link printed in the terminal where the editor was started. It works once, for one minute; restart the editor for a new one.' })));
    return;
  }
  if (cfg.kind === 'hosted') return hostedLogin(cfg, 'key');
  const name = HOST_NAMES[cfg.kind] || cfg.kind;
  let why = '';
  try { why = sessionStorage.getItem('docs-editor:logout-reason') || ''; sessionStorage.removeItem('docs-editor:logout-reason'); } catch { /* no storage */ }
  let note = '';
  try {
    const left = sessionStorage.getItem('docs-editor:token-deleted');
    if (left === 'host') note = `You are logged out here. In this browser you are still signed in to ${LOGIN_NAMES[cfg.kind]}: on a shared computer, sign out there too.`;
    else if (left) note = `You are logged out, and this server no longer has your token. The token itself still works on ${name}: delete it there if you no longer need it.`;
    sessionStorage.removeItem('docs-editor:token-deleted');
  } catch { /* no storage */ }
  const byHost = (cfg.login || []).includes('oauth'), byToken = (cfg.login || []).includes('token');
  const finish = (card) => {
    const err = card.querySelector('.error');
    if (why) err.textContent = `You were logged out: ${why}.`;
    if (back && back.error) {
      err.textContent = back.error.charAt(0).toUpperCase() + back.error.slice(1) + '. ';
      if (/^https:\/\//.test(back.link || '')) err.append(h('a', { href: back.link, target: '_blank', rel: 'noreferrer', text: 'Sign in to your organisation' }));
    }
    if (note) card.insertBefore(h('p', { class: 'muted small', role: 'status', id: 'tokenNote', text: note }), card.children[1]);
    show(card);
  };
  if (byHost) {
    const card = form('Log in', `The documentation is in ${cfg.upstream}. Your access on ${name} decides what you can do here.`, [], `Log in with ${LOGIN_NAMES[cfg.kind]}`, () => atHost());
    if (byToken) card.append(h('p', { class: 'small other-way' }, h('button', { type: 'button', class: 'link', text: 'Use a token instead', onclick: () => tokenLogin(cfg, name, finish, true) })));
    finish(card);
  } else tokenLogin(cfg, name, finish, false);
}

function tokenLogin(cfg, name, finish, other) {
  const card = form('Log in', `Log in with your ${name} token for ${cfg.upstream}. Your access on ${name} decides what you can do here.`,
    [...field(`${name} token`, { name: 'token', type: 'password', autocomplete: 'off', required: true, spellcheck: 'false' }),
      h('p', { class: 'muted small', text: TOKEN_HELP[cfg.kind] || '' }),
      cfg.token_max_days || !cfg.classic_tokens ? h('p', { class: 'muted small', id: 'tokenRules', text: 'This server only takes '
        + (cfg.classic_tokens ? 'tokens' : 'fine-grained tokens') + (cfg.token_max_days ? ` that expire within ${cfg.token_max_days} days.` : ', no classic ones.') }) : null],
    'Log in', async (v) => {
      const r = await api('POST', '/api/login/token', { token: v.token });
      if (r.register) register(cfg, r);
      else done(r, cfg);
    });
  if (other) card.append(h('p', { class: 'small other-way' }, h('button', { type: 'button', class: 'link', text: `Log in with ${LOGIN_NAMES[cfg.kind]} instead`, onclick: () => login(cfg) })));
  if (other) show(card); else finish(card);
}

function register(cfg, r) {
  show(form('Register', 'First time here: you are added to the repository\u2019s users file, committed in your own name. Check the name and the email your commits will carry.',
    [...field('Display name', { name: 'name', type: 'text', value: r.name, required: true }),
      ...field('Commit email', { name: 'email', type: 'email', value: r.email, required: true })],
    'Register', async (v) => done(await api('POST', '/api/register/token', { ticket: r.ticket, name: v.name, email: v.email }), cfg),
    warnings(r.warnings)));
}

function hostedLogin(cfg, tab) {
  const tabs = [['key', 'Access key'], ['secret', 'Name + secret'], ['register', 'Register']];
  const bar = h('div', { class: 'tabs', role: 'tablist' }, tabs.map(([k, label]) =>
    h('button', { type: 'button', role: 'tab', 'aria-selected': String(k === tab), text: label, onclick: () => hostedLogin(cfg, k) })));
  let card;
  if (tab === 'key') {
    card = form('Log in', null, field('Access key', { name: 'key', type: 'password', autocomplete: 'off', required: true }), 'Log in',
      async (v) => done(await api('POST', '/api/login/key', { key: v.key }), cfg));
  } else if (tab === 'secret') {
    card = form('Log in', null, [...field('Account name', { name: 'login', type: 'text', autocomplete: 'username', required: true }),
      ...field('Secret', { name: 'secret', type: 'password', autocomplete: 'current-password', required: true })], 'Log in',
      async (v) => done(await api('POST', '/api/login/secret', { login: v.login, secret: v.secret }), cfg));
  } else {
    const secretWrap = h('div', { hidden: true }, ...field('Your secret (at least 16 characters)', { name: 'secret', type: 'password', autocomplete: 'new-password', minlength: 16 }));
    const pick = (ev) => { secretWrap.hidden = ev.target.value !== 'secret'; };
    const method = h('div', { class: 'choice' },
      h('label', {}, h('input', { type: 'radio', name: 'method', value: 'key', checked: true, onchange: pick }), 'Give me an access key'),
      h('label', {}, h('input', { type: 'radio', name: 'method', value: 'secret', onchange: pick }), 'I choose my own secret'));
    card = form('Register', cfg.open_registration ? 'An invite code is optional on this server.' : 'You need an invite code from the administrator.',
      [...field('Invite code', { name: 'invite', type: 'text', autocomplete: 'off', required: !cfg.open_registration }),
        ...field('Account name', { name: 'login', type: 'text', autocomplete: 'username', required: true }),
        ...field('Display name', { name: 'name', type: 'text' }),
        ...field('Commit email', { name: 'email', type: 'email', required: true }),
        h('label', { text: 'How you log in' }), method, secretWrap],
      'Register', async (v) => done(await api('POST', '/api/register', { invite: v.invite || null, login: v.login, name: v.name, email: v.email, method: v.method, secret: v.secret || null }), cfg));
  }
  card.insertBefore(bar, card.children[1]);
  show(card);
}

async function done(r, cfg) {
  const s = await api('GET', '/api/session');
  csrf = s.csrf;
  if (r.access_key) {
    show(h('div', { class: 'card' }, h('h1', { text: 'Your access key' }),
      h('p', { class: 'small', text: 'This key is your login. It is shown only now and the server keeps no readable copy: store it in your password manager.' }),
      h('div', { class: 'key', text: r.access_key }),
      h('div', { class: 'row' }, h('button', { class: 'primary', type: 'button', text: 'I have stored it', onclick: () => home(s.user, cfg) }))));
    return;
  }
  home(s.user, cfg, r.warnings);
}

function home(user, cfg, warn) {
  if (!(warn && warn.length)) { location.replace('/'); return; }   // the server serves editors the editor, viewers the site
  const logout = async () => {
    const r = await api('POST', '/api/logout', {});
    try { if (r.at_host) sessionStorage.setItem('docs-editor:token-deleted', 'host'); else if (r.token_deleted) sessionStorage.setItem('docs-editor:token-deleted', '1'); } catch { /* no storage */ }
    csrf = '';
    login(cfg);
  };
  show(h('div', { class: 'card' },
    h('div', { class: 'user' },
      h('div', {}, h('h1', { text: user.name || user.login }), h('div', { class: 'muted small', text: `${user.login} \u00b7 ${HOST_NAMES[user.host] || user.host}` })),
      h('span', { class: 'badge', text: user.role })),
    h('p', { class: 'muted', text: 'You are signed in.' }),
    warnings(warn),
    h('div', { class: 'row' },
      h('button', { class: 'primary', type: 'button', text: user.role === 'editor' ? 'Open the editor' : 'Open the documentation site', onclick: () => location.replace('/') }),
      h('button', { type: 'button', text: 'Log out', onclick: logout }))));
}

boot();
