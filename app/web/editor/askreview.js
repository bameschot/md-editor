/* Asking for a review, in the publish window (publish.js): the people to choose from and the note, and
   the same as they stand once it is asked. Who can be asked is the server's to say (server/asks.py). */

import { el, icon, plural } from './compare.js';
import { copyText } from '../hosts.js';
import { hue, initials } from './people.js';

const SHOWN = 50, MOST = 15;   // names listed at once; people asked at once
const face = name => { const a = el('span', { class: 'ask-face', 'aria-hidden': 'true', text: initials(name) }); a.style.setProperty('--hue', hue(name)); return a; };
const and = names => (names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`);

/* The form. `have`: { people: [{account}], note } to begin with. `load()`: -> {people, error}.
   Returns { box, value() -> {people: accounts, note} to send, state() -> as `have`, focus(),
   typed() -> a name that was typed, and nobody chosen for it }. */
export function askForm(have, load) {
  const chosen = new Map(), before = new Map(((have && have.people) || []).map(p => [p.account, p]));
  let all = null;
  const find = el('input', { class: 'pub-field', id: 'askFind', type: 'search', placeholder: 'Find somebody by name', autocomplete: 'off', spellcheck: 'false', 'aria-controls': 'askList', 'aria-describedby': 'askSay' });
  const chips = el('ul', { class: 'ask-chips', 'aria-label': 'Chosen' }), list = el('ul', { class: 'ask-list', id: 'askList', 'aria-label': 'People' });
  const say = el('p', { class: 'ask-say', id: 'askSay', role: 'status' });
  const note = el('textarea', { class: 'pub-field pub-desc', id: 'askNote', rows: 3, maxlength: 4000, placeholder: 'What should they look at?' });
  note.value = (have && have.note) || '';

  const found = () => { const ws = find.value.toLowerCase().split(/\s+/).filter(Boolean); return all.filter(p => ws.every(w => `${p.name} ${p.login}`.toLowerCase().includes(w))); };
  function pick(p, on) {
    if (on) chosen.set(p.account, p); else chosen.delete(p.account);
    render();
  }
  function render() {
    chips.replaceChildren(...[...chosen.values()].map(p => el('li', {}, el('button', { type: 'button', class: 'ask-chip', title: 'Don’t ask them', 'aria-label': `Don’t ask ${p.name}`,
      onclick: () => { pick(p, false); find.focus(); } }, face(p.name), el('span', { text: p.name }), icon('x')))));
    chips.hidden = !chosen.size;
    if (!all) { say.textContent = 'Looking who can be asked…'; return; }
    const some = found(), full = chosen.size >= MOST, at = list.contains(document.activeElement) ? document.activeElement.value : '';
    list.replaceChildren(...some.slice(0, SHOWN).map(p => {
      const is = chosen.has(p.account);
      return el('li', {}, el('label', { class: 'ask-row' }, el('input', { type: 'checkbox', value: p.account, checked: is, disabled: full && !is, onchange: e => pick(p, e.target.checked) }),
        face(p.name), el('span', { class: 'ask-name', text: p.name }), p.login && p.login.toLowerCase() !== p.name.toLowerCase() ? el('span', { class: 'ask-login', text: p.login }) : null));
    }));
    if (at) [...list.querySelectorAll('input')].find(x => x.value === at)?.focus();
    list.hidden = !some.length;
    say.textContent = !all.length ? 'There is nobody else to choose yet. You can still ask for a review: whoever opens it can look.'
      : !some.length ? 'Nobody of that name can be asked.'
        : full ? `${MOST} people at most.`
          : some.length > SHOWN ? `and ${plural(some.length - SHOWN, 'other')}: find them by name` : '';
  }
  find.addEventListener('input', render);
  find.addEventListener('keydown', e => {
    if (e.key !== 'Enter' || e.isComposing) return;
    e.preventDefault(); e.stopPropagation();
    const first = all && find.value.trim() && found().find(p => !chosen.has(p.account));
    if (first && chosen.size < MOST) { find.value = ''; pick(first, true); }
  });
  (async () => {
    let problem = '';
    try { const d = await load(); all = d.people; problem = d.error; } catch (e) { all = []; problem = e.message || String(e); }
    // Who was asked before and is not in the list can stay.
    for (const p of before.values()) if (!all.some(x => x.account === p.account)) all.push({ account: p.account, name: p.name, login: p.login || '' });
    for (const p of all) if (before.has(p.account)) chosen.set(p.account, p);
    render();
    if (problem) say.textContent = [say.textContent, all.length ? 'The host could not say who else can be asked.' : 'The host could not say who can be asked.'].filter(Boolean).join(' ');
  })();
  render();
  const box = el('div', { class: 'ask' },
    el('label', { class: 'pub-label', for: 'askFind' }, 'Who should look at it? ', el('span', { class: 'pub-opt', text: '(optional)' })), chips, find, list, say,
    el('label', { class: 'pub-label', for: 'askNote' }, 'A note for them ', el('span', { class: 'pub-opt', text: '(optional)' })), note);
  return { box, value: () => ({ people: [...chosen.keys()], note: note.value }), state: () => ({ people: all ? [...chosen.values()] : [...before.values()], note: note.value }), focus: () => find.focus(), typed: () => find.value.trim() };
}

/* Who was asked, and the note. `host`: its name. */
export function askedList(asked, host) {
  if (!asked) return null;
  const not = asked.people.filter(p => p.refused);
  return el('div', { class: 'ask-asked' },
    asked.people.length ? el('div', { class: 'ask-who' }, el('span', { text: 'Asked:' }), el('ul', { class: 'ask-chips' }, asked.people.map(p => el('li', { class: 'ask-chip' }, face(p.name), el('span', { text: p.name })))))
      : el('p', { class: 'ask-none', text: 'Nobody was asked by name: everyone who writes can look at it.' }),
    asked.note ? el('blockquote', { class: 'ask-note', text: asked.note }) : null,
    not.length ? el('p', { class: 'ask-not', text: refused(not, host) }) : null);
}
/* Whom the host didn't ask, and why. */
export function refused(people, host) {
  const why = [...new Set(people.map(p => p.refused))].join('; ').replace(/\.$/, '');
  return `${host} didn’t ask ${and(people.map(p => p.name))} (${why}): only Reviews here says so.`;
}
/* The address of a draft in review (site/reviews.js), and a button that copies it. */
export const reviewPath = branch => '/reviews/' + branch.split('/').map(encodeURIComponent).join('/');
export function copyLink(branch, attrs = {}) {
  const url = location.origin + reviewPath(branch), text = 'Copy link';
  const label = el('span', { 'aria-live': 'polite', text }), btn = el('button', { type: 'button', class: 'btn', title: 'For those who should look at it: it has the note and the pages', ...attrs }, icon('link'), label);
  btn.addEventListener('click', async () => {
    if (await copyText(url)) { label.textContent = 'Copied'; setTimeout(() => { label.textContent = text; }, 1500); } else {   // (a page without https: to copy by hand)
      const field = el('input', { class: 'pub-field', readonly: true, value: url, 'aria-label': 'Link to this review' });
      btn.replaceWith(field); field.focus(); field.select();
    }
  });
  return btn;
}
export const askedNames = people => and(people.map(p => p.name));
