/* Logging in again without leaving the page: before publishing, when the last login is long ago
   (server.publish_login_hours). The new login replaces this browser's session; the page, and what
   is typed in it, stays. */

import { api, config, sameAgain, session } from './backend.js';

const HOSTS = { github: 'GitHub', gitlab: 'GitLab', gitea: 'Gitea / Forgejo', azure: 'Azure DevOps' };

function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'text') e.textContent = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? '' : String(v));
  }
  e.append(...kids.filter(Boolean));
  return e;
}

/* Do `fn`; when the server first wants a new login, ask for one and do it again. Without one, the
   server's answer is thrown on. */
export async function withLogin(fn) {
  try { return await fn(); } catch (e) {
    const kind = e.data && e.data.login;
    if (!kind || !(await ask(kind))) throw e;
    return fn();
  }
}

function ask(kind) {
  const what = kind === 'token' ? `${HOSTS[config.kind] || 'host'} token` : kind === 'secret' ? 'Secret' : 'Access key';
  const input = el('input', { class: 'pub-field', id: 'reloginField', type: 'password', required: true, spellcheck: 'false',
    autocomplete: kind === 'secret' ? 'current-password' : 'off' });
  const err = el('p', { class: 'pub-error', role: 'alert', hidden: true });
  const go = el('button', { type: 'submit', class: 'btn primary', text: 'Log in' });
  let done = false;
  const form = el('form', { method: 'dialog' },
    el('div', { class: 'dlg-head' }, el('h2', { id: 'reloginHead', text: 'Log in again to publish' })),
    el('div', { class: 'dlg-body' },
      el('p', { class: 'pub-sub', text: `Your last login as ${session.user.login} is a while ago. Nothing you typed is lost.` }),
      el('label', { class: 'pub-label', for: 'reloginField', text: what }), input, err,
      el('div', { class: 'dlg-actions' }, el('button', { type: 'button', class: 'btn', text: 'Cancel', onclick: () => dlg.close() }), go)));
  const dlg = el('dialog', { class: 'pub-dlg', id: 'reloginDlg', 'aria-labelledby': 'reloginHead' }, form);
  form.addEventListener('submit', async ev => {
    ev.preventDefault();
    if (!input.value.trim()) { input.focus(); return; }
    go.disabled = true; err.hidden = true;
    const body = kind === 'token' ? { token: input.value } : kind === 'secret' ? { login: session.user.login, secret: input.value } : { key: input.value };
    try {
      // `account`: someone else's login is refused, rather than making this their page.
      const r = await login(kind, { ...body, account: session.user.account });
      if (r.register || !(await sameAgain())) throw new Error('That did not log you in. Log out, and in again.');
      done = true;
      dlg.close();
    } catch (x) {
      err.textContent = x.message || String(x);
      err.hidden = false;
      input.select();
    } finally { go.disabled = false; }
  });
  document.body.append(dlg);
  dlg.showModal();
  input.focus();
  return new Promise(resolve => dlg.addEventListener('close', () => { input.value = ''; dlg.remove(); resolve(done); }));
}

// Not through api(): a wrong login is a 401, which elsewhere means that the page's session is over.
async function login(kind, body) {
  const r = await fetch(`/api/login/${kind}`, { method: 'POST', credentials: 'same-origin', cache: 'no-store',
    headers: { 'X-Docs-Editor': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || `The server refused (${r.status})`);
  return d;
}
