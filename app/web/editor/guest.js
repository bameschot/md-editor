/* Helping with somebody's draft that is in review (server: UserRepo.guest): what the button in the
   editor opens there in place of the Publish window, and what is said when that draft is over. */

import { copyLink, reviewPath } from './askreview.js';
import { el, icon } from './compare.js';

export const whoseDraft = on => (on.person ? `${on.person}’s draft` : 'this draft');
const some = (list, n) => list.slice(0, 3).join(', ') + (n > 3 ? ` and ${n - 3} more` : '');
/* `d`: {person, title, how, moved: pages, more, check: pages} */
export function overText(d) {
  const n = d.moved.length + (d.more || 0);
  return [`${d.person ? `${d.person}’s draft` : 'The draft'}${d.title ? ` “${d.title}”` : ''} was ${d.how === 'published' ? 'published' : 'taken back from review'}, and your own pages are open again.`,
    n ? `What you wrote there last was not in it yet. It is in your own draft now: ${some(d.moved, n)}.` : '',
    d.check.length ? `Look over ${some(d.check, d.check.length)}: your own draft said something else in the same places.` : ''].filter(Boolean).join(' ');
}

/* `d`: {branch, person, title, why, who, error}: what was written there isn't there (server: UserRepo.stuck) */
export function stuckText(d, host) {
  const there = whoseDraft(d);
  return d.why === 'clash' ? `${d.who.join(' and ') || 'Somebody'} changed ${d.title ? `“${d.title}”` : 'a draft you helped with'} in the same places as you did. What you wrote there isn’t in it yet: open it and choose what it should say.`
    : d.why === 'login' ? `What you wrote in ${there} is kept here, and isn’t sent yet: that takes a login at ${host}.`
      : `What you wrote in ${there} could not be sent${d.error ? `: ${d.error}` : ''}. It is kept here, and tried again.`;
}

let dlg = null;
/* `h`: { status(), send(): sends what was written now, back(): to your own pages, finish(): say what you think of it, review(path) } */
export function openGuest(h) {
  if (dlg) return;
  const on = h.status().on, mine = dlg = el('dialog', { class: 'pub-dlg', id: 'guestDlg', 'aria-labelledby': 'guestHead' });
  const err = el('p', { class: 'pub-error', role: 'alert', hidden: true }), state = el('p', { class: 'pub-note', role: 'status' });
  const btn = (text, fn, attrs = {}) => {
    const b = el('button', { type: 'button', class: 'btn' + (attrs.primary ? ' primary' : ''), text, id: attrs.id, onclick: async () => {
      b.disabled = true; err.hidden = true;
      try { await fn(); } catch (e) { err.textContent = e.message || String(e); err.hidden = false; } finally { b.disabled = false; if (dlg === mine) show(); }
    } });
    return b;
  };
  const send = btn('Send it now', h.send, { id: 'guestSend' });
  function show() {
    const s = h.status(), b = s.backup, who = on.person || 'the author';
    state.textContent = s.clash ? `${s.clash.authors.join(' and ') || 'Somebody'} changed the same places. What you wrote is sent once you have chosen what they should say.`
      : !s.unsent ? (s.wrote ? `Everything you wrote here was sent to ${who}.` : 'You have not written anything here yet.')
        : b && b.ok === false ? `It could not be sent: ${b.error || 'unknown error'}. It is kept here, and tried again.` : `What you wrote last is sent to ${who} within two minutes.`;
    send.hidden = !s.unsent || !!s.clash;
  }
  mine.append(
    el('div', { class: 'dlg-head' }, el('h2', { id: 'guestHead', text: `You are in ${whoseDraft(on)}` }), el('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Close', onclick: () => mine.close() }, icon('x'))),
    el('div', { class: 'dlg-body' },
      el('p', { class: 'pub-sub', text: `What you write here, comments too, becomes part of “${on.title}” under your own name. ${on.person || 'The author'} publishes it, and you are named as an author then.` }), state,
      el('p', { class: 'pub-hint' }, el('button', { type: 'button', class: 'pub-large', text: 'About this review', onclick: () => { mine.close(); h.review(reviewPath(on.branch)); } }), copyLink(on.branch, { class: 'pub-large' })), err),
    el('div', { class: 'dlg-actions' }, send, btn(on.draft ? 'Back to your draft' : 'Back to your pages', async () => { await h.back(); mine.close(); }, { id: 'guestBack' }), btn('Finish review…', () => { mine.close(); h.finish(); }, { id: 'guestFinish', primary: true })));
  mine.addEventListener('click', e => { if (e.target === mine) mine.close(); });
  mine.addEventListener('close', () => { mine.remove(); if (dlg === mine) dlg = null; });
  mine.show_ = show;
  document.body.append(mine);
  show();
  mine.showModal();
  mine.querySelector('.primary').focus();
}
export const refreshGuest = () => { if (dlg) dlg.show_(); };   // the status changed
export const closeGuest = () => { if (dlg) dlg.close(); };
