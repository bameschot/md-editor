/* Reviews (/reviews): the drafts that were sent for one, those that wait for you first. And one of them
   (/reviews/<branch>), an address to send to somebody: who asks, the note, and the pages it changes.
   Opening it is a press of a button there: an address alone never puts your copy on another branch.

   What may be listed is the server's to say (server/branches.py). Everything from there reaches the
   page as text. */

import { api, config } from '../editor/api.js';
import { answerList } from '../editor/answer.js';
import { copyLink, reviewPath } from '../editor/askreview.js';
import { plural } from '../editor/compare.js';
import { hostName } from '../hosts.js';

const WORDS = { added: 'New', edited: 'Edited', deleted: 'Deleted', moved: 'Moved', copied: 'Copied' };
const whose = name => `${name}’s`;
const isPage = f => /\.md$/i.test(f.path);
const and = names => (names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`);
const talk = n => (n ? `${plural(n, 'open comment')}` : '');

/* `s`: { el, fill, docEl, ago, name: the branch or '', me: your account, finish(review): say what you think of it, publish(): the window of your own draft, open(review, path), read(commit, path): that page as it was, as an element } */
export async function reviewsPage(s) {
  const { name } = s, address = location.href;
  const ask = fresh => api('GET', '/api/git/reviews?' + new URLSearchParams({ ...(name ? { branch: name } : {}), ...(fresh ? { fresh: 1 } : {}) }));
  let d = await ask(false);
  const stays = () => location.href === address && !s.docEl.contains(document.activeElement);   // nothing was begun there
  // A link that was just sent can be about one that isn't known here yet.
  if (name && !d.reviews.length) d = await ask(true);
  else ask(true).then(now => { if (stays() && JSON.stringify(now) !== JSON.stringify(d)) show(s, now); }, () => {});
  if (location.href === address) show(s, d);
  return d;
}

function show(s, d) {
  const { el, fill, docEl, ago, name } = s;
  const trouble = d.error ? el('p', { class: 'site-note late', role: 'note', text: 'It could not be checked just now which drafts are in review. This is how it was before.' }) : null;
  const when = r => `changed ${ago(r.at)}`;
  const pr = r => (r.pr && /^https:\/\//.test(r.pr.url) ? el('a', { href: r.pr.url, target: '_blank', rel: 'noopener noreferrer', text: `Open on ${hostName(config)}` }) : null);
  const badge = (text, cls) => el('span', { class: 'br-badge ' + cls, text });
  const badges = r => [r.branch === d.now ? badge('Open now', 'is-here') : null, r.waiting ? badge('Waiting for you', 'is-waiting') : null];

  const said = a => badge(`${a.account === s.me ? 'You' : a.name}: ${a.good ? 'looks good' : 'change something'}${a.again || a.changed ? ', before it changed' : ''}`, a.again || a.changed ? 'is-old' : a.good ? 'is-good' : 'is-changes');
  if (name) { one(d.reviews[0]); return; }
  const item = r => el('li', { class: 'rv' },
    el('h3', {}, el('a', { href: reviewPath(r.branch), text: r.title }), r.branch === d.now ? badge('Open now', 'is-here') : null),
    el('p', { class: 'rv-sub', text: [r.mine ? (r.asked.length ? `Waits for ${and(r.asked)}` : r.answers.length ? '' : 'Nobody asked by name') : r.person, when(r), talk(r.open)].filter(Boolean).join(' · ') }),
    r.answers.length ? el('p', { class: 'rv-sub' }, r.answers.map(said)) : null,
    r.note ? el('p', { class: 'rv-note', text: r.note }) : null,
    el('p', { class: 'rv-sub', text: r.count ? r.pages.slice(0, 3).map(f => f.title).join(', ') + (r.count > 3 ? ` and ${r.count - 3} more` : '') : 'No changes' }));
  const group = (title, list, none) => (list.length || none ? el('section', {}, el('h2', {}, title, ' ', list.length ? el('span', { class: 'site-count', text: String(list.length) }) : null),
    list.length ? el('ul', { class: 'rv-list' }, list.map(item)) : el('p', { class: 'site-empty', text: none })) : null);
  const waits = d.reviews.filter(r => r.waiting), yours = d.reviews.filter(r => r.mine && !r.waiting), rest = d.reviews.filter(r => !r.waiting && !r.mine);
  fill(docEl, el('h1', { text: 'Reviews' }), trouble,
    d.reviews.length ? [group('Waiting for you', waits, 'Nothing waits for you.'), group('Others in review', rest), group('Yours', yours)]
      : trouble ? null : el('p', { class: 'site-empty', text: 'Nothing is in review. A draft is listed here once somebody presses Ask for review in its Publish window.' }),
    d.more ? el('p', { class: 'site-empty', text: `${plural(d.more, 'older one')} not shown: find them with the button that says which draft is open.` }) : null);

  function one(r) {
    if (!r && d.over) {
      const o = d.over, who = o.person || 'its author', at = o.at ? ` ${ago(o.at)}` : '';
      fill(docEl, el('h1', { text: o.title || 'This review is over' }), trouble,
        el('p', { text: o.how === 'published' ? `${o.person ? `${whose(o.person)} draft` : 'This draft'} was published${at}: everyone can read it now.` : `It was taken back from review${at}. Only ${who} can open it now.` }),
        el('p', { class: 'rv-act' }, o.how === 'published' ? el('a', { href: '/changes', text: 'What’s new' }) : null, el('a', { href: '/reviews', text: 'What is in review' })));
      return;
    }
    if (!r) {
      fill(docEl, el('h1', { text: 'This draft is not in review' }), trouble,
        el('p', { text: 'The address may not be right, or nobody has asked for a review of it yet. Ask who sent you the link.' }), el('p', {}, el('a', { href: '/reviews', text: 'What is in review' })));
      return;
    }
    const here = r.branch === d.now || (!r.id && !d.now), err = el('p', { class: 'br-err', role: 'alert', hidden: true }), first = r.pages.find(f => isPage(f) && f.status !== 'deleted');
    let busy = false;
    const go = async (path, b) => {
      if (busy) return;
      busy = true; err.hidden = true; b.setAttribute('aria-busy', 'true');
      try { await s.open(r, path, here); } catch (e) { err.textContent = e.message || String(e); err.hidden = false; } finally { busy = false; b.removeAttribute('aria-busy'); }
    };
    // A page that goes away is in no draft to open: as it is now, here.
    const gone = f => {
      const out = el('div', { hidden: true }), b = el('button', { type: 'button', class: 'rv-page', 'aria-expanded': 'false', title: 'Read what is deleted', text: f.title });
      b.addEventListener('click', async () => {
        out.hidden = !out.hidden; b.setAttribute('aria-expanded', String(!out.hidden));
        if (out.hidden || out.firstChild) return;
        out.append(el('p', { class: 'site-empty', text: 'One moment…' }));
        try { out.replaceChildren(await s.read(r.since, f.path)); } catch (e) { out.replaceChildren(); out.hidden = true; b.setAttribute('aria-expanded', 'false'); err.textContent = e.message || String(e); err.hidden = false; }
      });
      return el('li', {}, b, el('span', { class: 'br-badge is-deleted', text: WORDS.deleted }), el('code', { text: f.path }), out);
    };
    const row = f => (isPage(f) && f.status === 'deleted' && r.since ? gone(f) : file(f));
    const file = f => el('li', {}, isPage(f) && f.status !== 'deleted' ? el('button', { type: 'button', class: 'rv-page', onclick: e => go(f.path, e.currentTarget) }, f.title) : el('span', { class: 'rv-page', text: f.title }),
      el('span', { class: `br-badge is-${f.status}`, text: WORDS[f.status] || 'Edited' }), f.open ? el('span', { class: 'rv-talk', text: talk(f.open) }) : null, el('code', { text: f.from && f.from !== f.path ? `${f.from} → ${f.path}` : f.path }));
    fill(docEl, el('h1', { text: r.title }), trouble,
      el('p', { class: 'rv-sub' }, el('span', { text: [r.mine ? 'Your draft' : `${r.person || 'Somebody'} asks for a review`, when(r)].join(' · ') }), pr(r), badges(r)),
      r.note ? el('blockquote', { class: 'rv-note', text: r.note }) : null,
      answerList(r.asked, r.answers, { ago, yours: r.mine, me: s.me }),
      el('div', { class: 'rv-act' }, first || (r.id && !here) ? el('button', { type: 'button', class: 'btn primary', text: here ? 'Read it' : r.id ? 'Open this draft' : 'Back to your draft', onclick: e => go(first ? first.path : null, e.currentTarget) }) : null,
        r.mine ? (r.id ? null : el('button', { type: 'button', class: 'btn', text: 'Ask, or publish…', onclick: () => s.publish() }))
          : el('button', { type: 'button', class: 'btn', id: 'rvFinish', text: r.answers.some(a => a.account === s.me && !a.again) ? 'Change your answer…' : 'Finish review…', onclick: () => s.finish(r) }), copyLink(r.branch)),
      err, here || !r.id ? null : el('p', { class: 'site-empty', text: 'What you are writing yourself waits until you come back to it.' }),
      el('h2', {}, 'What it changes ', el('span', { class: 'site-count', text: String(r.count) })),
      r.count ? el('ul', { class: 'rv-pages' }, r.pages.map(row)) : el('p', { class: 'site-empty', text: 'Nothing any more: all of it is published.' }),
      r.count > r.pages.length ? el('p', { class: 'site-empty', text: `and ${r.count - r.pages.length} more` }) : null);
  }
}
