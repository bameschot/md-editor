/* Talking to the docs-editor server, for every page (the editor and the site): the session, and
   API calls with the request marker and CSRF headers. When the session is over, the login comes up over the
   page (relogin.js) and the request goes on after it. */

const BASE_HEADERS = { 'X-Docs-Editor': '1' }, LOGOUT = '/api/logout';

/* ---------- When the session is over ---------- */

// The page goes away: to the login, at this address or at `to`. What is typed is kept in this browser first.
let going = false;
export function leavePage(to) {
  going = true;
  dispatchEvent(new Event('docs-editor:over'));
  setTimeout(() => { if (to) location.replace(to); else location.reload(); }, 600);
}

// Logins and logouts of this browser, told to its other tabs; and when its session was last used
// (`used`), which keeps it from ending. `save`: the editor's, has everything typed on its way.
export const sessions = {
  save: null,
  ch: new BroadcastChannel('docs-editor:session'),
  used: Date.now(),
  tell(what) { this.ch.postMessage(what); },
  onLogin(fn) {
    const on = ev => { if (ev.data === 'in') fn(); };
    this.ch.addEventListener('message', on);
    return () => this.ch.removeEventListener('message', on);
  },
};
sessions.ch.addEventListener('message', async ev => {
  if (ev.data === 'out') location.replace('/');   // somebody logged out on purpose: nothing stays on the screen
  else if (ev.data === 'used') sessions.used = Date.now();
  else if (ev.data === 'leaving' && sessions.save) {
    sessions.tell('saving');
    try { await sessions.save(); } finally { sessions.tell('saved'); }
  }
});

// Before logging out: what is typed here and in this browser's other tabs is saved, while it still can be.
// The others come last: when two have a change to one page, what stays waiting is theirs, and is asked about.
export async function saveAll() {
  if (sessions.save) await sessions.save();
  await new Promise(done => {
    let busy = 0;
    const end = () => { clearTimeout(first); clearTimeout(last); sessions.ch.removeEventListener('message', on); done(); };
    const on = ev => {
      if (ev.data === 'saving') { busy++; clearTimeout(first); }
      else if (ev.data === 'saved' && !--busy) first = setTimeout(end, 150);   // another may be about to say so
    };
    let first = setTimeout(end, 250);
    const last = setTimeout(end, 5000);   // nobody has anything; one doesn't answer
    sessions.ch.addEventListener('message', on);
    sessions.tell('leaving');
  });
}
// Whether somebody is at this page: they opened it, typed, clicked or scrolled a short while ago. What a page does by
// itself (presence, looking at changes) isn't use of the session, and is marked for the server.
const THERE = 600000;
const opened = Date.now();
let touched = 0;
for (const kind of ['pointerdown', 'keydown', 'input', 'wheel', 'touchmove']) addEventListener(kind, ev => { if (ev.isTrusted) touched = Date.now(); }, { capture: true, passive: true });
export const lastTouched = () => touched;
const attended = () => Date.now() - Math.max(touched, opened) < THERE;
const baseHeaders = () => (attended() ? BASE_HEADERS : { ...BASE_HEADERS, 'X-Background': '1' });
let told = 0;
function used() {
  const now = sessions.used = Date.now();
  if (now - told > 60000) { told = now; sessions.tell('used'); }
}

// Asks for a login over the page, once for everyone who waits for it, and ends when there is one.
// The page is told: to keep what is typed ("docs-editor:over"), and to connect again and send it ("docs-editor:back").
let asking = null;
export const loggedOut = () => !!asking || going;
// The answer can be about the session from before, when somebody is just logging in again in this browser.
let looked = 0;
async function newAlready() {
  if (Date.now() - looked < 5000) return false;
  looked = Date.now();
  return sameAgain().catch(() => false);
}
// Why a session ended that had time left, as far as a page can tell.
const endedEarly = () => (config.mode === 'local' || session.at + session.left * 1000 <= Date.now() || sessions.used + session.idle * 1000 <= Date.now() + 120000 ? ''   // (the server's count is up to a minute behind)
 
  : `This login was ended: on another of your devices, by an administrator${config.kind === 'hosted' ? '' : ', or because the host no longer accepts it'}`);
export function comeBack(why = endedEarly()) {
  if (going) return new Promise(() => {});
  if (!asking) setTimeout(() => dispatchEvent(new Event('docs-editor:over')));
  asking ||= newAlready().then(yes => yes || import('./relogin.js').then(m => m.askToGoOn(why))).then(() => {
    asking = null;
    dispatchEvent(new Event('docs-editor:back'));
  }, () => { leavePage(); return new Promise(() => {}); });   // it can't be loaded: the login page, then
  return asking;
}

// Whose work this page has open: '' for your own draft (and main), else a branch; null as long as that isn't known. Every
// change says so, and the server refuses one that was made for something else than what is open there now.
export const work = { now: null };
// `work` (in opts): for a change that was made earlier. `now`: don't wait for a login when the session is over, but say so at once (an error with status 401).
export async function call(method, path, opts = {}, again = false) {
  let { json, body, type, keepalive, now } = opts;
  const there = attended(), headers = { ...baseHeaders() };
  if (method !== 'GET' && session) headers['X-CSRF-Token'] = session.csrf;
  const at = opts.work ?? work.now;
  if (method !== 'GET' && at !== null) headers['X-Work'] = encodeURIComponent(at);
  if (json !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(json); }
  else if (body !== undefined) headers['Content-Type'] = type || 'application/octet-stream';
  const r = await fetch(path, { method, headers, body, credentials: 'same-origin', cache: 'no-store', keepalive });
  // Someone else logged in, in this browser, since this page opened: start over as them (this
  // page's unsent changes stay queued under its own account, for when it logs in again).
  const who = r.headers.get('X-Account');
  if (session && who && who !== session.user.account) { leavePage(); throw over('Another account logged in in this browser'); }
  if (r.status === 401 && path === LOGOUT) throw over('You were logged out');
  if (r.status === 401) {
    const back = comeBack();
    if (now || keepalive) throw over('You were logged out');
    await back;
    return call(method, path, opts);
  }
  if (session && there) used();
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
function over(msg) { const e = domError('NotAllowedError', msg); e.status = 401; return e; }

// Whether this browser is (still, or again) logged in as the person this page is for; if so, the page
// goes on with that session. For anybody else, or when they may do something else now, it starts over.
export async function sameAgain() {
  const s = await fetch('/api/session', { headers: baseHeaders(), credentials: 'same-origin', cache: 'no-store' });
  if (s.status === 401) return false;
  if (!s.ok) throw httpError(s.status);
  const now = await s.json();
  if (now.user.account !== session.user.account || now.user.role !== session.user.role) { leavePage(); return new Promise(() => {}); }
  Object.assign(session, now, { at: Date.now() });
  sessions.used = Date.now() - (now.idle - now.idle_left) * 1000;   // maybe in another tab
  if (attended()) used();
  return true;
}

// Whether this browser is logged in, without that counting as use of the session. Throws when the server doesn't say.
export async function stillIn() {
  const r = await fetch('/api/session/check', { headers: BASE_HEADERS, credentials: 'same-origin', cache: 'no-store' });
  if (!r.ok && r.status !== 401) throw httpError(r.status);
  return r.ok;
}

async function callJSON(method, path, opts) {
  const r = await call(method, path, opts);
  let data = {};
  try { data = await r.json(); } catch { /* empty */ }
  if (!r.ok) {
    const e = httpError(r.status, data.error);
    e.status = r.status;
    Object.defineProperty(e, 'data', { value: data });   // (Firefox's errors have one of their own, that can't be assigned to)
    if (r.status === 409 && typeof data.work === 'string') dispatchEvent(new Event('docs-editor:work'));   // something else is open now: look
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
  session = { ...await r.json(), at: Date.now() };   // `left` and `idle` (seconds) count from there
}
export const config = await (await fetch('/api/config', { headers: BASE_HEADERS, credentials: 'same-origin' })).json();

// `everywhere`: on all devices. When the server deleted its copy of the token, the login page says
// that the token itself still works on the host. `forget` deletes what this browser keeps, once it is
// done. Throws, with words for a person, when they are still logged in.
export async function logoutNow(everywhere = false, forget = null) {
  try {
    const r = await callJSON('POST', LOGOUT, { json: { everywhere } });
    if (r.at_host) sessionStorage.setItem('docs-editor:token-deleted', 'host');
    else if (r.token_deleted) sessionStorage.setItem('docs-editor:token-deleted', '1');
  } catch (e) { stillHere(e); }
  if (forget) await forget();
  sessions.tell('out');
  location.replace('/');
}

// To the login page and back to this address: what somebody may do is looked up when they log in, and
// registering is done there.
export async function startOver() {
  try { await callJSON('POST', LOGOUT, { json: { everywhere: false } }); } catch (e) { stillHere(e); }
  leavePage();
}
function stillHere(e) {
  if (e.status === 401) return;   // gone already
  throw new Error(`You are still logged in: ${e.status ? `the server answered “${e.message}”` : 'the server can’t be reached'}. Try again in a moment.`);
}
