/* The Comments pane: the page's comments beside the text, in the order in which they stand in it. Each can be
   answered, resolved and deleted, and a new one is written here too. How they are kept in the page: comments.js;
   how what they are about is found in it: anchors.js.

   `h` is the editor's side:
     path()             something that is another one for another page; null when there is none
     there(path)        whether that page is still there
     text()             the page's text now
     note(path, x), noted(path)   what this browser keeps of a page's comments, {} for nothing
     parsed()           an element with the page as it is shown, drawn for this only
     ready()            what is typed on the page is in text()
     write(next)        the text with other comments, as one step for Undo; the keyboard stays where it is
     start()            a comment on what is selected
     me()               a promise of who writes here, or of null when they don't say
     rename()           asks for another name, a promise of the same; null where the name is the account's
     known()            who that is, if it is known without asking
     paint(list)        show in the page what is commented: [{id, at, now: this one}], at: {s, e} or {thing}
     show(at, page)     that place in sight
     back()             the keyboard to the text
     menu(anchor, items), toast(text, action)
     counted(n)         so many comments are open
     open(), close() */

import { createAnchors, nameOf, noteOf, readPage, trimmed } from './anchors.js';
import { addComment, mapComments, newId, readComments, stamp } from './comments.js';
import { el, icon, plural } from './compare.js';
import { hue, initials } from './people.js';

const mac = /Mac|iP(hone|ad|od)/.test(navigator.platform);
const timeOf = when => new Date(when.replace(' ', 'T') + 'Z');
function ago(d) {
  const s = Math.max(0, (Date.now() - d) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${plural(Math.floor(s / 3600), 'hour')} ago`;
  return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', ...(d.getFullYear() === new Date().getFullYear() ? {} : { year: 'numeric' }) });
}
const time = when => { const d = timeOf(when); return isNaN(d) ? el('time', { text: when }) : el('time', { datetime: d.toISOString(), title: d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }), text: ago(d) }); };
const face = who => { const a = el('span', { class: 'cm-face', 'aria-hidden': 'true', text: initials(who) }); a.style.setProperty('--hue', hue(who)); return a; };

export function createComments(pane, h) {
  let on = false, text = null, path = null, threads = [], page = null, at = new Map(), now = null, all = false;
  let draft = null;                               // what is being written about: a thread without an id
  let timer = 0, since = 0, took = 0, typed = false, leaving = false, name = null, turn = Promise.resolve();
  const anchors = createAnchors();
  let cards = new Map();                          // id -> {el, ...}: kept while their thread is there, and with them what is typed in them
  const left = new Map();                         // path -> {draft, cards} of pages left with words that weren't sent
  const unsent = (list = cards) => [...list].some(([, c]) => c.box.value.trim() || c.el.querySelector('.cm-edit'));
  const open = () => threads.filter(t => !t.done);

  const count = el('span', { class: 'ch-n' }), say = el('span', { class: 'only-said', role: 'status' });
  const step = (by, ic, label) => el('button', { type: 'button', class: 'icon-btn', 'aria-label': label, title: label, onclick: () => walk(by) }, icon(ic));
  const prev = step(-1, 'up', 'Previous comment'), next = step(1, 'down', 'Next comment');
  const add = el('button', { type: 'button', class: 'ch-all', text: 'Comment', title: 'Comment on what is selected, or on the line you are in', onclick: () => h.start() });
  const body = el('div', { class: 'ch-body cm-body', tabindex: -1 }), who = el('span'), done = el('button', { type: 'button', class: 'cm-done', onclick: () => { all = !all; draw(); } });
  const you = el('p', { class: 'cm-you', hidden: true }, who, el('button', { type: 'button', text: 'Change', 'aria-label': 'Change your name', onclick: () => api.rename() }));
  const none = el('div', { class: 'cm-none' },
    el('p', { text: 'No comments on this page.' }),
    el('p', { text: `Select some words and choose Comment, or press ${mac ? '⌥⌘M' : 'Ctrl+Alt+M'}.` }),
    el('p', { text: 'Comments are kept in the page’s own file, where everyone who writes finds them. Who only reads the site doesn’t see them.' }),
    el('button', { type: 'button', class: 'btn', text: 'Comment on the whole page', onclick: () => api.start({ page: true }) }));
  pane.replaceChildren(
    el('div', { class: 'ch-head' }, el('h2', { text: 'Comments' }), count, el('span', { class: 'spacer' }), prev, next, add,
      el('button', { type: 'button', class: 'icon-btn', 'aria-label': 'Close comments', title: 'Close', onclick: () => h.close() }, icon('x'))),
    body, say);

  /* ---------- What there is, and where ---------- */
  function read() {
    clearTimeout(timer); timer = 0;
    const p = h.path(), t = p === null ? '' : h.text();
    name = h.known() || name;
    if (p !== path) {
      if (path !== null && unsent()) left.set(path, { draft, cards });
      ({ draft, cards } = left.get(p) || { draft: null, cards: new Map() }); left.delete(p);
      for (const c of cards.values()) c.sig = null;
      path = p; text = null; now = draft ? '' : null; all = false; typed = false; anchors.forget();
    }
    if (t !== text) {
      const t0 = performance.now();
      text = t; threads = p === null ? [] : readComments(t);
      if (threads.length || draft || on) {
        page = readPage(h.parsed());
        at = anchors.update(page, [...threads, ...(draft ? [draft] : [])], h.noted(p));
        if (!leaving && (typed || [...at.values()].some(f => f.held))) h.note(p, notes());
        const f = draft && at.get('');
        if (f && f.held) { Object.assign(draft, nameOf(page, f)); anchors.renamed('', draft); f.changed = f.moved = false; }     // (so that it finds its place again after another page)
      } else { page = null; at = new Map(); anchors.forget(); }
      if (now !== null && now !== '' && !threads.some(x => x.id === now)) now = null;
      took = performance.now() - t0;
      h.counted(open().length);
    }
    paint();
    if (on) draw();
  }
  function paint() { h.paint([...open(), ...(draft && on ? [draft] : [])].map(t => ({ id: t.id, at: at.get(t.id), now: t.id === now })).filter(x => x.at && (x.at.thing || x.at.e)), page); }
  // In the order of the page: the page itself first, then what has no place any more after its heading.
  const spot = t => { const f = at.get(t.id) || {}; return f.page ? -1 : f.thing ? f.thing.s : f.s ?? f.near ?? Infinity; };
  const shown = () => [...(draft ? [draft] : []), ...threads.filter(t => all || !t.done || t.id === now)].map((t, k) => [t, spot(t), k]).sort((a, b) => a[1] - b[1] || a[2] - b[2]).map(x => x[0]);

  /* ---------- Writing ---------- */
  /* One after the other: the next one waits while the first asks for a name. `fn` gives the text with the change, or null
     when there is nothing to do (any more); `then` is done when it has been written. A promise of whether it was. */
  function change(fn, told, then) {
    const where = path, mine = turn.then(async () => {
      name = h.known() || name || await h.me();
      if (!name || h.path() !== where) return false;
      h.ready(); read();
      const was = h.text(), to = fn(was);
      if (to === null) return false;
      h.write(renamed(to));
      if (h.text() === was) return false;
      if (then) then();
      read();
      if (told) say.textContent = told;
      return true;
    });
    turn = mine.catch(() => {});
    return mine;
  }
  // What a comment is about has other words by now, and it has been followed there: it says so the next time something is written.
  // (Until then the browser keeps them: a step for Undo with every pause in the typing would be in the way.)
  function newName(c) {
    const f = at.get(c.id), n = f && f.held && nameOf(page, f);
    return n && (n.quote !== c.quote || n.n !== c.n || (n.in || null) !== (c.in || null)) ? n : null;
  }
  function notes() {
    const out = {};
    for (const c of threads) { const n = newName(c); if (n) out[c.id] = noteOf(c, n); }
    return out;
  }
  const renamed = t => mapComments(t, c => { const n = newName(c); if (!n) return c; anchors.renamed(c.id, n); return { ...c, ...n }; });
  const put = (id, fn) => t => { let hit = false; const to = mapComments(t, c => { if (c.id !== id) return c; hit = true; return fn(c); }); return hit ? to : null; };
  async function post(box) {
    if (!box.value.trim()) { box.focus(); return; }
    let id = null;
    const ok = await change(t => {
      const words = box.value.trim(), place = at.get('');
      if (!draft || !words) return null;                 // (it has been sent)
      id = newId(readComments(t));
      return addComment(t, { ...draft, id, ...(place && !place.gone ? nameOf(page, place) : {}), said: [{ who: name, when: stamp(), text: words }] });
    }, 'Comment added', () => { draft = null; cards.delete(''); now = id; });
    if (ok) focus(id);
  }
  const reply = (t, box) => box.value.trim() && change(x => {
    const words = box.value.trim();
    return words ? put(t.id, c => ({ ...c, said: [...c.said, { who: name, when: stamp(), text: words }], done: null }))(x) : null;
  }, t.done ? 'Reply added, and the comment is open again' : 'Reply added', () => { box.value = ''; }).then(ok => { if (ok) { settle(t.id); focus(t.id); } });
  const resolve = (t, yes) => {
    const list = shown().filter(x => x.id !== t.id && !x.done), k = shown().findIndex(x => x.id === t.id), after = list[Math.min(Math.max(k, 0), list.length - 1)];
    change(put(t.id, c => ({ ...c, done: yes ? { who: name, when: stamp() } : null })), yes ? 'Comment resolved' : 'Comment open again').then(ok => {
      if (!ok) return;
      if (yes) { if (now === t.id) now = null; draw(); paint(); if (after) focus(after.id, false); else body.focus(); h.toast('Comment resolved. It goes when the page is published.', { label: 'Undo', fn: () => resolve(t, false) }); } else focus(t.id);
    });
  };
  const remove = t => change(put(t.id, () => null), 'Comment deleted').then(ok => {
    if (!ok) return;
    const where = path, { a, b, ...own } = t;
    body.focus();
    h.toast('Comment deleted', { label: 'Undo', fn: () => path === where && change(x => addComment(x, own), 'Comment back').then(y => y && focus(t.id)) });
  });
  const rewrite = (t, k, words) => change(put(t.id, c => (c.said[k] && c.said[k].when === t.said[k].when ? { ...c, said: c.said.flatMap((m, j) => (j !== k ? [m] : words ? [{ ...m, text: words }] : [])) } : c)), words ? 'Changed' : 'Reply deleted');

  /* ---------- The cards ---------- */
  const keys = (box, send, off) => box.addEventListener('keydown', e => {
    if (e.isComposing) return;
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); e.stopPropagation(); send(); }
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); off(); }
  });
  // (an empty one is a line high, and where the browser makes a field as high as its text there is nothing to measure)
  const grow = CSS.supports('field-sizing', 'content') ? () => {} : box => { if (!box.value) box.style.height = ''; else if (box.isConnected) { box.style.height = 'auto'; box.style.height = Math.min(box.scrollHeight + 2, 260) + 'px'; } };
  const field = (label, text = '') => { const b = el('textarea', { class: 'cm-field', rows: 1, 'aria-label': label, placeholder: label, oninput: () => grow(b) }); b.value = text; return b; };
  function about(t) {
    const f = at.get(t.id) || {};
    const what = t.kind === 'page' ? 'The whole page' : t.kind === 'text' ? t.quote : `${t.kind === 'diagram' ? 'Diagram' : 'Picture'} ${t.n}${t.in ? `, in ${t.in}` : ''}`;
    const note = f.gone ? (t.kind === 'text' ? 'These words are gone from the page' : `This ${t.kind} is gone from the page`) : f.changed ? 'These words changed since' : f.moved ? 'In another place on the page now' : '';
    return [el(t.kind === 'text' ? 'q' : 'span', { text: what }), note ? el('small', { text: note }) : null];
  }
  function card(t) {
    const c = { box: field(t.id ? 'Reply' : 'Comment'), on: el('button', { type: 'button', class: 'cm-on', title: 'Show it in the page', onclick: () => pick(t.id, true) }), said: el('ol', { class: 'cm-said' }), top: el('div', { class: 'cm-top' }), acts: el('div', { class: 'cm-acts' }) };
    const own = () => threads.find(x => x.id === t.id);
    if (t.id) {
      c.box.addEventListener('focus', () => { settle(t.id); pick(t.id, false); });
      keys(c.box, () => reply(own(), c.box), () => { if (c.box.value) { c.box.value = ''; settle(t.id); } else h.back(); });
      c.acts.append(el('button', { type: 'button', class: 'btn', text: 'Cancel', onclick: () => { c.box.value = ''; c.box.blur(); settle(t.id, true); } }), el('button', { type: 'button', class: 'btn primary', text: 'Reply', onclick: () => reply(own(), c.box) }));
    } else {
      const off = () => { if (c.box.value.trim() && !c.sure) { c.sure = true; say.textContent = 'Press Escape again to throw it away'; h.toast('Press Esc again to throw this comment away'); return; } drop(); };
      c.box.addEventListener('input', () => { c.sure = false; });
      keys(c.box, () => post(c.box), off);
      c.acts.append(el('button', { type: 'button', class: 'btn', text: 'Cancel', onclick: drop }), el('button', { type: 'button', class: 'btn primary', text: 'Comment', title: mac ? '⌘Return' : 'Ctrl+Enter', onclick: () => post(c.box) }));
    }
    c.el = el('article', { class: 'cm', 'data-id': t.id, tabindex: -1, onclick: e => { if (!e.target.closest('button,textarea,a') && getSelection().isCollapsed) pick(t.id, true); } }, c.top, c.said, c.box, c.acts);
    return c;
  }
  function drop() { draft = null; cards.delete(''); now = null; text = null; read(); h.back(); }
  // The buttons under an answer are there while one is written.
  function settle(id, closed) { const c = cards.get(id); if (c) { c.acts.hidden = !!id && (closed || (!c.box.value && document.activeElement !== c.box)); grow(c.box); } }
  function fill(c, t) {
    const f = at.get(t.id) || {}, sig = JSON.stringify([t.said, t.done, t.quote, t.n, t.in, t.kind, f.gone, f.changed, f.moved, t.said.map(m => ago(timeOf(m.when))), name]);
    if (c.sig === sig || c.el.querySelector('.cm-edit')) return;
    c.sig = sig;
    c.on.replaceChildren(...about(t).filter(Boolean));
    c.el.setAttribute('aria-label', t.id ? `Comment by ${t.said[0] ? t.said[0].who : 'somebody'}` : 'New comment');
    c.el.classList.toggle('is-done', !!t.done);
    c.top.replaceChildren(c.on, ...(t.id ? [
      el('button', { type: 'button', class: 'icon-btn cm-ok', 'aria-label': t.done ? 'Open again' : 'Resolve', title: t.done ? 'Open again' : 'Resolve', onclick: () => resolve(t, !t.done) }, icon(t.done ? 'restore' : 'check')),
      el('button', { type: 'button', class: 'icon-btn', 'aria-label': 'More', title: 'More', 'aria-haspopup': 'menu', onclick: e => h.menu(e.currentTarget, [{ label: 'Delete this comment and its replies', icon: 'trash', danger: true, action: () => remove(t) }]) }, icon('more'))] : []));
    c.said.replaceChildren(...t.said.map((m, k) => {
      const words = el('p', { text: m.text }), li = el('li', {}, face(m.who), el('div', { class: 'cm-by' }, el('b', { text: m.who }), time(m.when),
        // (who wrote it is what the file says: these are for one's own, and keep nobody from anything)
        m.who === name ? el('button', { type: 'button', class: 'icon-btn cm-own', 'aria-label': 'Change or delete what you wrote', title: 'Change or delete', 'aria-haspopup': 'menu', onclick: e => h.menu(e.currentTarget, [
          { label: 'Change', icon: 'format', action: () => edit(c, t, k, li) }, k ? { label: 'Delete', icon: 'trash', danger: true, action: () => rewrite(t, k, '').then(() => focus(t.id)) } : null]) }, icon('more')) : null), words);
      return li;
    }));
    if (t.done) c.said.append(el('li', { class: 'cm-end' }, icon('check'), el('span', {}, `Resolved by ${t.done.who}, `, time(t.done.when))));
  }
  function edit(c, t, k, li) {
    const box = field('What you wrote', t.said[k].text), was = li.querySelector('p');
    const end = () => { acts.remove(); box.replaceWith(was); c.sig = null; draw(); focus(t.id, false); };
    const save = () => { const words = box.value.trim(); if (!words) return; acts.remove(); box.replaceWith(was); c.sig = null; if (words === t.said[k].text) { draw(); focus(t.id, false); } else rewrite(t, k, words).then(() => focus(t.id, false)); };
    const acts = el('div', { class: 'cm-acts cm-edit' }, el('button', { type: 'button', class: 'btn', text: 'Cancel', onclick: end }), el('button', { type: 'button', class: 'btn primary', text: 'Save', onclick: save }));
    was.replaceWith(box); box.after(acts);
    keys(box, save, end); grow(box); box.focus();
  }
  function draw() {
    const list = shown(), held = document.activeElement, mine = pane.contains(held), top = body.scrollTop, closed = threads.length - open().length;
    for (const id of cards.keys()) if (id ? !threads.some(t => t.id === id) : !draft) cards.delete(id);
    const els = list.map(t => { let c = cards.get(t.id); if (!c) cards.set(t.id, c = card(t)); fill(c, t); c.el.classList.toggle('is-at', t.id === now); settle(t.id); return c.el; });
    done.textContent = all ? 'Hide resolved' : `Show ${plural(closed, 'resolved comment')}`; done.hidden = !closed;
    who.textContent = `You comment as ${name}`;
    you.hidden = !(h.rename && name && path !== null);
    const kids = [...(path === null ? [el('p', { class: 'ch-none', text: 'There is no page open.' })] : els.length ? els : [none]), done, you];
    if (kids.length !== body.children.length || kids.some((k, i) => k !== body.children[i])) { body.replaceChildren(...kids); body.scrollTop = top; if (mine && held !== document.activeElement && body.contains(held)) held.focus({ preventScroll: true }); }
    const n = open().length;
    count.textContent = n ? `${n} open` : '';
    prev.disabled = next.disabled = list.length < (now === null ? 1 : 2);
    add.hidden = path === null;
  }
  // One of them is the one that is looked at: in the pane, and with `go` in the page too.
  function pick(id, go) {
    if (now !== id) { now = id; for (const [k, c] of cards) c.el.classList.toggle('is-at', k === id); prev.disabled = next.disabled = shown().length < 2; paint(); }
    const f = at.get(id);
    if (go && f && !f.page && (f.thing || f.e || f.near !== undefined)) h.show(f, page);
  }
  function focus(id, inside = true) {
    const c = cards.get(id);
    if (!c) return;
    if (inside) pick(id, false);
    c.el.focus({ preventScroll: true }); near(c.el);
  }
  function near(x) { const r = x.getBoundingClientRect(), b = body.getBoundingClientRect(); if (r.top < b.top + 4 || r.bottom > b.bottom - 4) body.scrollTop += r.top - b.top - Math.max(12, Math.min((b.height - r.height) / 2, b.height / 4)); }
  function walk(by) {
    const list = shown(), k = list.findIndex(t => t.id === now), t = list[k < 0 ? (by > 0 ? 0 : list.length - 1) : (k + by + list.length) % list.length];
    if (t) { pick(t.id, true); near(cards.get(t.id).el); }
  }

  const api = {
    set(yes) {
      if (on === yes) return;
      on = yes;
      if (!on) {                                  // (what isn't sent stays until the pane is open again)
        if (draft && !unsent([...cards].filter(([id]) => !id))) { draft = null; cards.delete(''); }
        if (unsent()) h.toast('What you wrote is not sent yet. It waits in the Comments pane.', { label: 'Open', fn: h.open });
        body.replaceChildren();
      }
      now = on && draft ? '' : null; text = null; read();
    },
    /* The text changed, or another page is open. */
    update() {
      if (h.path() !== path) { read(); return; }
      if (!on && !threads.length && !h.text().includes('<!-- comments')) { clearTimeout(timer); timer = 0; text = null; return; }
      // (on a long page not before a pause in the typing, but at the latest after 3 seconds)
      const t = performance.now();
      if (timer && (took < 30 || t - since > 2600)) return;
      if (!timer) since = t;
      clearTimeout(timer); timer = setTimeout(read, took < 30 ? 120 : 400);
    },
    /* The page is drawn again, or in another view. */
    repaint() { if (!timer && page) paint(); },
    page: () => { if (!page || text !== h.text()) { text = null; page = readPage(h.parsed()); } return page; },
    /* A new comment, on {s, e}, {thing} or {page}. */
    start(where) {
      read();
      const p = api.page(), r = where.thing || where.page ? where : trimmed(p, where.s, where.e) || { page: true };
      const had = cards.get('');
      draft = { id: '', ...nameOf(p, r), said: [], done: null, more: [] }; now = '';
      if (had) had.sig = null;
      text = null; read();
      const c = cards.get('');
      if (c) { near(c.el); c.box.focus({ preventScroll: true }); }
    },
    /* The caret is there: the comment on it, if the pane is open. */
    caret(c) {
      if (!on || timer || draft) return;
      const hit = open().map(t => [t, at.get(t.id)]).filter(([, f]) => f && f.e && f.s <= c && c <= f.e).sort((a, b) => a[1].e - a[1].s - b[1].e + b[1].s)[0];
      if (hit && hit[0].id !== now) { pick(hit[0].id, false); near(cards.get(hit[0].id).el); }
    },
    typed() { typed = true; },
    /* The page is left, or published: where a comment's words were changed in this window, it has the new ones. */
    keep() {
      if (path === null || h.path() !== path || (!typed && ![...at.values()].some(f => f.held)) || (!threads.length && !draft)) return;
      read(); typed = false;
      const to = renamed(text);
      if (to !== text) { leaving = true; h.write(to); read(); leaving = false; }      // (the page may close before that is saved: what is noted stays)
    },
    /* The page with words that weren't sent, this one first; or null. */
    unsent: () => (path !== null && unsent() ? path : [...left.keys()].find(h.there) ?? null),
    rename: () => h.rename().then(n => { if (!n) return; name = n; if (on) draw(); }),
    /* Of the open comments, the place of the first one for which fn(page, place) is so. */
    near: fn => (timer || !page ? null : open().map(t => at.get(t.id)).find(f => f && f.e && fn(page, f)) || null),
  };
  setInterval(() => { if (on && !pane.contains(document.activeElement)) draw(); }, 60000);   // (how long ago)
  return api;
}
