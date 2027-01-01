/* Talking to the docs-editor server, for every page (the editor and the site): the session, and
   API calls with the request marker and CSRF headers. No session → the page is loaded again: the server
   answers with the login page, and after the login with the same page. */

const BASE_HEADERS = { 'X-Docs-Editor': '1' };

export async function call(method, path, opts = {}, again = false) {
  let { json, body, type, keepalive } = opts;
  const headers = { ...BASE_HEADERS };
  if (method !== 'GET' && session) headers['X-CSRF-Token'] = session.csrf;
  if (json !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(json); }
  else if (body !== undefined) headers['Content-Type'] = type || 'application/octet-stream';
  const r = await fetch(path, { method, headers, body, credentials: 'same-origin', cache: 'no-store', keepalive });
  // Someone else logged in, in this browser, since this page opened: start over as them (this
  // page's unsent changes stay queued under its own account, for when it logs in again).
  const who = r.headers.get('X-Account');
  if (session && who && who !== session.user.account) { location.reload(); throw domError('NotAllowedError', 'Another account logged in in this browser'); }
  if (r.status === 401) { location.reload(); throw domError('NotAllowedError', 'You were logged out'); }
  // The same account logged in again elsewhere in this browser (a new session, a new CSRF token):
  // take the new token and try once more.
  if (r.status === 403 && method !== 'GET' && session && !again) {
    const d = await r.clone().json().catch(() => ({}));
    if (/CSRF/.test(d.error || '')) {
      if (await sameAgain()) return call(method, path, opts, true);
    }
  }
  return r;
}

// Whether this browser is (still, or again) logged in as the person this page is for; if so, the page
// goes on with that session. Otherwise it leaves.
export async function sameAgain() {
  const s = await fetch('/api/session', { headers: BASE_HEADERS, credentials: 'same-origin', cache: 'no-store' });
  if (s.status === 401) { location.reload(); throw domError('NotAllowedError', 'You were logged out'); }
  const now = s.ok ? await s.json() : null;
  if (!now) return false;
  if (now.user.account !== session.user.account) { location.reload(); throw domError('NotAllowedError', 'Another account logged in in this browser'); }
  session.csrf = now.csrf;
  return true;
}

async function callJSON(method, path, opts) {
  const r = await call(method, path, opts);
  let data = {};
  try { data = await r.json(); } catch { /* empty */ }
  if (!r.ok) {
    const e = httpError(r.status, data.error);
    e.status = r.status; e.data = data;
    throw e;
  }
  return data;
}

// JSON API calls for the other modules: api('POST', '/api/git/update', { json: {} }).
export const api = callJSON;

export const domError = (name, msg) => new DOMException(msg || name, name);
export function httpError(status, msg) {
  const name = status === 404 ? 'NotFoundError' : status === 409 ? 'InvalidModificationError'
    : status === 401 || status === 403 ? 'NotAllowedError' : status === 413 || status === 507 ? 'QuotaExceededError' : 'InvalidStateError';
  return domError(name, msg || `The server refused (${status})`);
}

/* ---------- Session ---------- */
export let session = null;
{
  const r = await fetch('/api/session', { headers: BASE_HEADERS, credentials: 'same-origin', cache: 'no-store' });
  if (!r.ok) { location.reload(); await new Promise(() => {}); }   // never start without a session
  session = await r.json();
}
export const config = await (await fetch('/api/config', { headers: BASE_HEADERS, credentials: 'same-origin' })).json();

// `everywhere`: on all devices. When the server deleted its copy of the token, the login page says
// that the token itself still works on the host.
export async function logoutNow(everywhere = false) {
  try {
    const r = await callJSON('POST', '/api/logout', { json: { everywhere } });
    if (r.at_host) sessionStorage.setItem('docs-editor:token-deleted', 'host');
    else if (r.token_deleted) sessionStorage.setItem('docs-editor:token-deleted', '1');
  } catch { /* gone already */ }
  location.replace('/');
}
