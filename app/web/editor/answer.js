/* What somebody says about a draft in review: Looks good, or Please change something, with a note. The
   window to say it in (openAnswer), and the same as it stands: who said what, and who didn't yet
   (answerList), for the draft's author and for the others who look at it. The server keeps it
   (UserRepo.answer): as a review on the git host, or in the repository. */

import { api } from './api.js';
import { el, icon } from './compare.js';
import { hue, initials } from './people.js';

const face = name => { const a = el('span', { class: 'ask-face', 'aria-hidden': 'true', text: initials(name) }); a.style.setProperty('--hue', hue(name)); return a; };
export const and = names => (names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`);
/* An answer that still stands: nobody asked them again, and for Looks good the draft is the one they saw. */
export const stands = a => !a.again && !(a.good && a.changed);
/* How a draft stands, of its answers: 'changes', 'good' or '' (nobody said anything that still holds). */
export const verdict = answers => { const some = (answers || []).filter(stands); return some.some(a => !a.good) ? 'changes' : some.length ? 'good' : ''; };
const answerText = a => `${a.name} ${a.good ? 'says it looks good' : 'asks you to change something'}`;

/* What to tell the author about answers that weren't told in this browser yet, or null. It counts as told. */
export function newAnswers(branch, answers, me) {
  const KEY = 'docs-editor:answers:' + me, now = answers.filter(a => !a.again).map(a => [`${branch} ${a.account} ${a.good} ${a.note}`, a]);
  let had = [];
  try { had = JSON.parse(localStorage.getItem(KEY)) || []; } catch { /* none, or no storage */ }
  const fresh = now.filter(([k]) => !had.includes(k)).map(x => x[1]);
  if (!fresh.length && now.length === had.length) return null;
  try { localStorage.setItem(KEY, JSON.stringify(now.map(x => x[0]))); } catch { /* told again, then */ }
  if (!fresh.length) return null;
  const a = fresh.find(x => !x.good) || fresh[0], more = fresh.length - 1;
  return `${answerText(a)}${more ? `, and ${more === 1 ? 'somebody else answered' : `${more} others answered`}` : ''}${a.note ? `: “${a.note.length > 90 ? a.note.slice(0, 90).trimEnd() + '…' : a.note}”` : ''}`;
}

/* Who was asked and who answered. `people`: [{account, name}] (or names alone) who were asked. `h`: { ago(t), yours: whether it
   is about your own draft, again(answer, button): asks them to look again, me: your account } */
export function answerList(people, answers, h) {
  const row = (name, mine, cls, state, more) => el('li', { class: 'ans ' + cls }, face(name), el('div', { class: 'ans-by' }, el('b', { text: mine ? `${name} (you)` : name }), el('span', { class: 'ans-state' }, cls === 'is-open' ? null : icon(cls === 'is-good' ? 'check' : 'comment'), state)), more);
  const done = new Map(answers.map(a => [a.account, a])), rows = [];
  for (const a of answers) {
    const old = a.again ? 'Asked again since' : a.changed ? (h.yours ? 'You changed things since' : 'The draft changed since') : '';
    rows.push(row(a.name, a.account === h.me, a.again ? 'is-open' : a.good ? 'is-good' : 'is-changes', `${a.good ? 'Looks good' : 'Asks for changes'}${a.at ? `, ${h.ago(a.at)}` : ''}`, [
      a.note ? el('blockquote', { class: 'ask-note ans-note', text: a.note }) : null,
      old || h.again ? el('p', { class: 'ans-old' }, old ? el('span', { text: old + (h.again && !a.again ? '.' : '') }) : null,
        h.again && !a.again && (a.changed || !a.good) ? el('button', { type: 'button', class: 'pub-large', text: 'Ask to look again', 'aria-label': `Ask ${a.name} to look again`, onclick: e => h.again(a, e.currentTarget) }) : null) : null]));
  }
  for (const p of people) {
    const name = p.name || p;
    if (p.account ? done.has(p.account) : answers.some(a => a.name === name)) continue;
    rows.push(row(name, !!p.account && p.account === h.me, 'is-open', 'No answer yet'));
  }
  return rows.length ? el('ul', { class: 'ans-list', 'aria-label': 'Who looks at it' }, rows) : null;
}

let dlg = null;
/* `d`: { branch, title, person, seen: the commit that was read, had: your last answer or null }
   `h`: { flush(): what you typed is saved first, done(answer, person): it was sent } */
export function openAnswer(d, h) {
  if (dlg) return;
  const who = d.person || 'the author', mine = dlg = el('dialog', { class: 'pub-dlg ans-dlg', id: 'answerDlg', 'aria-labelledby': 'ansHead' });
  const err = el('p', { class: 'pub-error', role: 'alert', hidden: true });
  const note = el('textarea', { class: 'pub-field pub-desc', id: 'ansNote', rows: 3, maxlength: 4000 }), noteLabel = el('label', { class: 'pub-label', for: 'ansNote' });
  const choice = (good, text, sub) => el('label', { class: 'ans-pick' }, el('input', { type: 'radio', name: 'answer', value: good ? 'good' : 'changes', onchange: words }), el('span', {}, el('b', { text }), el('small', { text: sub })));
  const picked = () => mine.querySelector('input[name=answer]:checked');
  function words() {
    const p = picked(), change = !!p && p.value === 'changes';
    err.hidden = true;
    noteLabel.replaceChildren(change ? 'What should change? ' : `Something to say to ${who}? `, el('span', { class: 'pub-opt', text: '(optional)' }));
    note.placeholder = change ? 'In a few words. What you commented in the pages they see too.' : '';
  }
  const send = el('button', { type: 'button', class: 'btn primary', id: 'ansSend', text: `Send to ${who}`, onclick: async () => {
    const p = picked();
    if (!p) { err.textContent = 'Choose one of the two.'; err.hidden = false; mine.querySelector('input').focus(); return; }
    const was = send.textContent;
    send.disabled = true; send.textContent = 'Sending…'; err.hidden = true;
    try {
      if (h.flush) await h.flush();
      const r = await api('POST', '/api/git/answer', { json: { branch: d.branch, good: p.value === 'good', note: note.value, seen: d.seen || null } });
      mine.close();
      h.done({ good: p.value === 'good', status: r.status }, who);
    } catch (e) { err.textContent = e.message || String(e); err.hidden = false; } finally { send.disabled = false; send.textContent = was; }
  } });
  mine.append(
    el('div', { class: 'dlg-head' }, el('h2', { id: 'ansHead', text: 'Finish your review' }), el('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Close', onclick: () => mine.close() }, icon('x'))),
    el('div', { class: 'dlg-body' }, el('p', { class: 'pub-sub', text: `What do you say to ${who} about “${d.title}”?` }),
      el('div', { class: 'ans-picks', role: 'radiogroup', 'aria-labelledby': 'ansHead' }, choice(true, 'Looks good', 'It can be published as it is.'), choice(false, 'Please change something', 'It isn’t ready yet. You can look again later.')),
      noteLabel, note, err),
    el('div', { class: 'dlg-actions' }, el('button', { type: 'button', class: 'btn', text: 'Cancel', onclick: () => mine.close() }), send));
  mine.addEventListener('close', () => { mine.remove(); if (dlg === mine) dlg = null; });
  if (d.had && !d.had.again) { mine.querySelector(`input[value=${d.had.good ? 'good' : 'changes'}]`).checked = true; note.value = d.had.note; }
  words();
  document.body.append(mine);
  mine.showModal();
  (picked() || mine.querySelector('input')).focus();
}
export const answered = (a, who) => (a.good ? `${who} sees that it looks good to you` : `${who} sees that you ask for a change`);
