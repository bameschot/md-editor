/* Who is logged in: one menu, the same on the site and in the editor. It says who you are here, what
   you may do and until when you are logged in, lists your devices, and holds the appearance and the
   way out. A word comes up before the session ends, with a way to go on.

   Everything shown reaches the page through textContent. */

import { api, comeBack, config, loggedOut, sameAgain, saveAll, session, sessions, startOver, stillIn } from './api.js';
import { hue, initials } from './people.js';
import { askForAccess, copyText, hostLogo, hostName, repoPath } from '../hosts.js';

let shut = null;   // closes the menu that is open
// First of all listeners: while reading, the site lets no key through to the page below (site.js).
addEventListener('keydown', ev => { if (ev.key === 'Escape' && shut) { ev.preventDefault(); ev.stopImmediatePropagation(); shut(); } }, true);

const SOON = 600;   // seconds before the end to say so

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
const who = () => session.user.name || session.user.login;
function avatar(cls) {
  const a = el('span', { class: 'acc-a ' + cls, 'aria-hidden': 'true', text: initials(who()) });
  a.style.setProperty('--hue', hue(who()));
  return a;
}
const plural = (n, one) => `${n} ${n === 1 ? one : one + 's'}`;
function ago(t) {
  const s = Date.now() / 1000 - t;
  if (s < 300) return 'in use now';
  if (s < 3600) return `used ${plural(Math.round(s / 60), 'minute')} ago`;
  if (s < 86400) return `used ${plural(Math.round(s / 3600), 'hour')} ago`;
  return `used ${plural(Math.round(s / 86400), 'day')} ago`;
}
function when(at) {
  const d = new Date(at), today = new Date().toDateString(), time = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  if (d.toDateString() === today) return `today ${time}`;
  return `${d.toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long' })}, ${time}`;
}

/* `button`: what opens the menu (an empty button). `theme`: { get, set } of 'auto', 'light' or 'dark'.
   `logout(everywhere)`: what the page does to log out. */
export function accountMenu(button, { theme, logout }) {
  let panel = null;
  button.replaceChildren(avatar(''));
  button.title = `${who()}: your account`;
  button.setAttribute('aria-label', 'Your account');
  button.setAttribute('aria-haspopup', 'dialog');
  button.setAttribute('aria-expanded', 'false');
  button.addEventListener('click', () => (panel ? close() : open()));

  const outside = ev => { if (!panel.contains(ev.target) && !button.contains(ev.target)) close(false); };
  function close(back = true) {
    if (!panel) return;
    panel.remove(); panel = shut = null;
    button.setAttribute('aria-expanded', 'false');
    removeEventListener('pointerdown', outside, true);
    removeEventListener('resize', close);
    if (back) button.focus();
  }

  function open() {
    const u = session.user, local = config.mode === 'local';
    const devices = el('div', { class: 'acc-devices' }), err = el('p', { class: 'lg-error', role: 'alert', hidden: true });
    const leave = async everywhere => {
      const all = panel.querySelectorAll('.acc-out button');
      for (const b of all) b.disabled = true;
      err.hidden = true;
      try { await saveAll(); await logout(everywhere); } catch (x) { err.textContent = x.message; err.hidden = false; }
      for (const b of all) b.disabled = false;
    };
    panel = el('div', { class: 'acc-menu', role: 'dialog', 'aria-label': 'Your account', tabindex: '-1' },
      el('div', { class: 'acc-who' }, avatar('big'), el('div', {},
        el('b', { text: who() }),
        el('span', { class: 'acc-at' }, config.kind in { github: 1, gitlab: 1, gitea: 1, azure: 1 } ? hostLogo(config) : null,
          el('span', { text: `${local ? 'on this computer' : u.login} · ${u.role === 'editor' ? 'can edit' : 'read only'}` })))),
      local ? null : el('div', { class: 'acc-part' },
        el('p', { class: 'acc-until', text: `Logged in until ${when(session.at + session.left * 1000)}, or until ${plural(Math.round(session.idle / 3600), 'hour')} go by unused.` }),
        devices),
      el('div', { class: 'acc-part' }, appearance(theme)),
      el('div', { class: 'acc-part acc-out' },
        el('button', { type: 'button', text: 'Log out', onclick: () => leave(false) }),
        local ? null : el('button', { type: 'button', text: 'Log out on all devices', onclick: () => {
          if (confirm('Log out here and everywhere else you are logged in?')) leave(true);
        } }), err));
    document.body.append(panel);
    const r = button.getBoundingClientRect();
    panel.style.top = `${Math.round(r.bottom + 6)}px`;
    panel.style.left = `${Math.max(8, Math.min(Math.round(r.right), innerWidth - 8) - panel.offsetWidth)}px`;
    button.setAttribute('aria-expanded', 'true');
    shut = close;
    addEventListener('pointerdown', outside, true);
    addEventListener('resize', close);
    panel.focus();
    if (!local) listDevices(devices);
  }
}

function appearance(theme) {
  const now = theme.get() || 'auto';
  const row = el('div', { class: 'seg acc-seg', role: 'group', 'aria-label': 'Appearance' },
    [['auto', 'System'], ['light', 'Light'], ['dark', 'Dark']].map(([id, text]) => el('button', { type: 'button', 'aria-pressed': String(id === now), text, onclick: ev => {
      for (const b of row.children) b.setAttribute('aria-pressed', String(b === ev.target));
      theme.set(id);
    } })));
  return [el('span', { class: 'acc-label', text: 'Appearance' }), row];
}

async function listDevices(box, shown = false) {
  let all;
  try { all = (await api('GET', '/api/sessions')).sessions.sort((a, b) => b.here - a.here); } catch { box.replaceChildren(); return; }
  const list = el('ul', { class: 'acc-list', hidden: !shown }, all.map(s => el('li', {},
    el('span', {}, el('b', { text: s.device || 'A device' }), el('small', { text: s.here ? 'this device' : ago(s.seen) })),
    s.here ? null : el('button', { type: 'button', text: 'Log out', 'aria-label': `Log out ${s.device || 'this device'}`, onclick: async ev => {
      ev.target.disabled = true;
      try { await api('POST', '/api/sessions/end', { json: { id: s.id } }); } catch { /* it is still in the list then */ }
      const panel = box.closest('.acc-menu');
      await listDevices(box, true);
      if (panel) panel.focus();
    } }))));
  const more = el('button', { type: 'button', class: 'acc-more', 'aria-expanded': String(shown), onclick: () => {
    list.hidden = !list.hidden;
    more.setAttribute('aria-expanded', String(!list.hidden));
  } }, el('span', { text: 'Your devices' }), el('span', { class: 'acc-n', text: `${all.length} logged in` }));
  box.replaceChildren(more, list);
}

/* ---------- Why there is no Edit button ---------- */
export function readOnlyNote(button) {
  const at = hostName(config);
  button.addEventListener('click', () => {
    const copied = el('button', { type: 'button', class: 'btn primary', text: 'Copy a request', onclick: async () => {
      copied.textContent = (await copyText(askForAccess(config, session.user.login, 'edit'))) ? 'Copied' : 'Could not copy';
    } });
    const err = el('p', { class: 'lg-error', role: 'alert', hidden: true });
    const dlg = el('dialog', { class: 'lg-dlg', 'aria-labelledby': 'roTitle' },
      el('h2', { id: 'roTitle', text: 'You can read these docs, not edit them' }),
      el('p', { class: 'lg-text', text: `Your account at ${at}, ${session.user.login}, can read ${repoPath(config)} but not change it. Ask whoever manages it for write access there; then log in again, and every page has an Edit button.` }), err,
      el('div', { class: 'dlg-actions' },
        el('button', { type: 'button', class: 'btn', text: 'Close', onclick: () => dlg.close() }),
        el('button', { type: 'button', class: 'btn', text: 'I have access now', onclick: () => startOver().catch(x => { err.textContent = x.message; err.hidden = false; }) }), copied));
    dlg.addEventListener('close', () => dlg.remove());
    document.body.append(dlg);
    dlg.showModal();
  });
}

/* ---------- Before the session ends ---------- */
// Reading counts as use, though it asks the server for nothing: it is told now and then.
let touched = 0, card = null, later = 0, checked = Date.now();
for (const kind of ['pointerdown', 'keydown', 'scroll']) addEventListener(kind, () => { touched = Date.now(); }, { capture: true, passive: true });

async function look() {
  if (loggedOut() || config.mode === 'local') return;
  const now = Date.now(), ends = session.at + session.left * 1000, idle = sessions.used + session.idle * 1000;
  const left = Math.min(ends, idle) - now;
  if (left > 0 && document.visibilityState === 'visible' && now - checked > 50000) {
    checked = now;
    if (!(await stillIn().catch(() => true))) { hide(); comeBack(); return; }
  }
  if (left <= 0) {
    hide();
    // Another tab may have gone on with it.
    if (!(await sameAgain().catch(() => true))) comeBack(idle < ends ? 'You were away for a long time, so your session ended' : 'Your session ended: a login doesn’t last for ever');
    return;
  }
  if (touched > sessions.used && now - sessions.used > 300000) { await api('GET', '/api/session').catch(() => {}); return; }
  if (left > SOON * 1000) { hide(); return; }
  if (now < later) return;
  show(Math.max(1, Math.round(left / 60000)), idle < ends);
}
function hide() { if (card) { card.remove(); card = null; } }
function show(minutes, idle) {
  const text = `You’ll be logged out in ${plural(minutes, 'minute')}`;
  if (card) { card.querySelector('b').textContent = text; return; }
  card = el('div', { class: 'acc-soon', role: 'status' },
    el('div', {}, el('b', { text }), el('span', { text: idle ? 'Nothing happened here for a long time.' : 'Log in again now, and you can go on without a break.' })),
    el('button', { type: 'button', class: 'btn primary', text: idle ? 'Stay logged in' : 'Log in again', onclick: async () => {
      hide();
      if (idle) { await api('GET', '/api/session').catch(() => {}); return; }
      const { loginAgain } = await import('./relogin.js');
      await loginAgain('Log in again', `As ${session.user.login}. The page stays as it is.`);
    } }),
    el('button', { type: 'button', class: 'acc-x', 'aria-label': 'Close', text: '×', onclick: () => { later = Date.now() + SOON * 1000; hide(); } }));
  document.body.append(card);
}
// Logged in again in another tab: this one goes on with the new session, and has nothing to warn about.
sessions.onLogin(() => { if (!loggedOut()) sameAgain().then(look).catch(() => {}); });
setInterval(look, 30000);
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') look(); });
