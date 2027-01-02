/* Comments while reading: the same pane as in the editor (commentpane.js) beside the page of a draft, and a
   button at words that are selected. A comment is saved in the page's file at once, onto the version that is
   shown; had that changed meanwhile, the server puts the two together.

   `s`: { body: what the page and the pane stand in, docEl, scroller, btn: the button in the bar, opts(path): how MD
          parses a page here, toast(text, action), refresh(): show the page as it is there now } */

import { createComments } from '../editor/commentpane.js';
import { locate, nameOf, readPage, trimmed } from '../editor/anchors.js';
import { withoutComments } from '../editor/comments.js';
import { api, session } from '../editor/api.js';
import { el, icon } from '../editor/compare.js';
import { MD } from '../editor/md.js';

const CAN_MARK = !!(window.CSS && CSS.highlights && typeof Highlight === 'function');
const narrow = matchMedia('(max-width:1180px)');
const mac = /Mac|iP(hone|ad|od)/.test(navigator.platform);

export function setupTalk(s) {
  const { docEl, scroller, btn } = s;
  let cur = null, on = false, shut = false, live = null, n = 0;   // cur: {id, path, work, blob, text, crlf}
  const pane = el('section', { class: 'site-talk pane-comments', 'aria-label': 'Comments', hidden: true });
  s.body.append(pane);
  const name = session.user.name || session.user.login;

  /* ---------- the page as it is on the screen ---------- */
  const shown = () => (live && live.p.shown() && live.first === docEl.firstChild ? live.p : (live = { first: docEl.firstChild, p: readPage(docEl) }).p);
  const into = (to, from, at) => (at.thing ? { thing: to.things[from.things.indexOf(at.thing)] } : to.t === from.t || !at.e ? at : locate(to, nameOf(from, at)));
  function paint(list, p) {
    if (!CAN_MARK) return;
    for (const [key, now] of [['s-open', false], ['s-now', true]]) {
      const some = cur && list.length ? list.filter(x => !!x.now === now && !x.at.thing).map(x => into(shown(), p, x.at)).filter(f => f && f.e).map(f => shown().range(f.s, f.e)) : [];
      if (some.length) CSS.highlights.set(key, new Highlight(...some)); else CSS.highlights.delete(key);
    }
  }
  function show(at, p) {
    if (narrow.matches) set(false);
    const q = into(shown(), p, at), what = q.thing ? q.thing.el : q.e ? shown().range(q.s, q.e) : null;
    const box = what && (what.startContainer ? what.startContainer.parentElement : what);
    if (!box) return;
    for (let d = box; d && d !== docEl; d = d.parentElement) if (d.tagName === 'DETAILS') d.open = true;
    const r = what.getBoundingClientRect(), b = scroller.getBoundingClientRect();
    if (r.top < b.top + 60 || r.bottom > b.bottom - 24) scroller.scrollTop += r.top - b.top - b.height / 3;
  }

  /* ---------- saving ---------- */
  // One after the other, each onto what the one before it left there. What could not be saved stays, and goes with the next one.
  let queue = Promise.resolve(), unsaved = 0, failed = false;
  function write(next) {
    cur.text = next;
    unsaved++;
    send(cur);
  }
  const send = at => (queue = queue.then(async () => {
    const text = at.text;
    if (text === at.sent) { unsaved = 0; return; }
    const count = unsaved;
    try {
      const d = await api('PUT', '/api/fs/file?' + new URLSearchParams({ path: at.path, base: at.blob, merge: '1' }), { body: at.crlf ? text.replace(/\n/g, '\r\n') : text, type: 'application/octet-stream', work: at.work });
      failed = false; unsaved -= count;
      dispatchEvent(new Event('docs-editor:work'));   // (the editor, where it was open, reads the page again)
      if (d.merged && at.text !== text) return;   // (the next one is on its way, and made from what this one was: it is put together the same way)
      at.blob = d.blob; at.sent = text;
      if (!d.merged) return;
      const got = d.text.replace(/\r\n/g, '\n');
      at.text = at.sent = got;
      if (at !== cur) return;
      if (withoutComments(got) !== withoutComments(text)) await s.refresh(); else comments.update();
    } catch (e) {
      failed = true;
      s.toast(`Your comment is not saved: ${e.status === 409 ? 'this page is not there any more, or another draft is open' : e.message || e}`, { label: 'Try again', fn: () => send(at) });
    }
  }));
  addEventListener('online', () => { if (failed && cur) send(cur); });
  addEventListener('beforeunload', e => { if (unsaved || comments.unsent()) e.preventDefault(); });

  /* ---------- the pane ---------- */
  const comments = createComments(pane, {
    path: () => (cur ? cur.id : null),
    there: () => true,
    text: () => (cur ? cur.text : ''),
    note() {}, noted: () => ({}),
    parsed() { const root = document.implementation.createHTMLDocument('').createElement('article'); root.innerHTML = MD.parse(cur.text, s.opts()).html; return root; },
    ready() {},
    write,
    me: async () => name, known: () => name, rename: null,
    paint, show,
    back: () => { if (narrow.matches) set(false); docEl.closest('article').focus({ preventScroll: true }); },
    start: () => here(),
    menu, toast: s.toast,
    counted(k) { n = k; label(); },
    open: () => set(true),
    close: () => { shut = true; set(false); btn.focus({ preventScroll: true }); },
  });
  function label() {
    btn.hidden = !cur;
    const what = n ? `Comments, ${n} open` : 'Comments';
    btn.setAttribute('aria-label', what); btn.title = cur ? `${what}. Select words to comment on them (${mac ? '⌥⌘M' : 'Ctrl+Alt+M'})` : what;
    btn.lastElementChild.textContent = n || ''; btn.lastElementChild.hidden = !n;
    btn.setAttribute('aria-pressed', String(on));
  }
  function set(yes) {
    yes = yes && !!cur;
    hideAt();
    if (on === yes) return;
    on = yes;
    pane.hidden = !on;
    s.body.classList.toggle('talking', on);
    label();
    comments.set(on);
  }
  btn.addEventListener('click', () => { shut = on; set(!on); });
  for (const [k, h] of [['mousedown', e => { if (e.target.closest('button')) e.preventDefault(); }], ['keydown', e => e.stopPropagation()]]) pane.addEventListener(k, h);   // (the selection stays; the editor behind the page has keys of its own)

  /* ---------- a comment on what is selected ---------- */
  const at = el('button', { type: 'button', class: 'btn site-talk-at', hidden: true, onclick: () => here() }, icon('comment'), 'Comment');
  at.addEventListener('mousedown', e => e.preventDefault());
  document.body.append(at);
  const hideAt = () => { at.hidden = true; };
  function selected() {
    const sel = getSelection();
    if (!cur || !sel.rangeCount || sel.isCollapsed) return null;
    const r = sel.getRangeAt(0);
    if (!docEl.contains(r.startContainer) && !docEl.contains(r.endContainer)) return null;
    const p = shown(), all = document.createRange();
    all.selectNodeContents(docEl);                // (a selection can go on below the page)
    if (r.compareBoundaryPoints(Range.START_TO_START, all) < 0) r.setStart(all.startContainer, all.startOffset);
    if (r.compareBoundaryPoints(Range.END_TO_END, all) > 0) r.setEnd(all.endContainer, all.endOffset);
    const f = trimmed(p, p.pos(r.startContainer, r.startOffset), p.pos(r.endContainer, r.endOffset));
    return f && { f, r };
  }
  let soon = 0;
  const offer = () => {
    clearTimeout(soon);
    if (!cur) return;
    soon = setTimeout(() => {
      const x = document.body.classList.contains('mode-site') ? selected() : null;
      if (!x) { hideAt(); return; }
      const rects = x.r.getClientRects(), first = rects[0], last = rects[rects.length - 1], b = scroller.getBoundingClientRect();
      if (!last) { hideAt(); return; }
      at.hidden = false;
      // Under the last line of it: above it a phone has its own menu.
      at.style.left = Math.max(b.left + 8, Math.min(last.right - at.offsetWidth / 2, b.right - at.offsetWidth - 8)) + 'px';
      const h = at.offsetHeight;
      at.style.top = (last.bottom + 16 + h <= b.bottom ? Math.max(b.top + 60, last.bottom + 8) : Math.max(b.top + 60, first.top - h - 8)) + 'px';
    }, 180);
  };
  document.addEventListener('selectionchange', offer);
  scroller.addEventListener('scroll', hideAt, { passive: true });
  function here() {
    if (!cur) return;
    const x = selected(), f = x ? x.f : null;
    set(true);
    const q = f && into(comments.page(), shown(), f);
    getSelection().removeAllRanges();
    comments.start(q && q.e ? { s: q.s, e: q.e } : { page: true });
  }
  // A click on commented words leads to what was said about them.
  docEl.addEventListener('click', e => {
    if (!cur || e.target.closest('a,button,summary,input') || !getSelection().isCollapsed) return;
    const c = document.caretPositionFromPoint ? document.caretPositionFromPoint(e.clientX, e.clientY) : null, r = !c && document.caretRangeFromPoint ? document.caretRangeFromPoint(e.clientX, e.clientY) : null;
    const node = c ? c.offsetNode : r && r.startContainer;
    if (!node || !docEl.contains(node)) return;
    const p = shown(), i = p.pos(node, c ? c.offset : r.startOffset);
    const hit = comments.near((q, f) => { const g = into(p, q, f); return !!g && g.s <= i && i <= g.e; });
    if (hit) { set(true); comments.caret(hit.s); }
  });

  /* ---------- the menu of a comment ---------- */
  function menu(anchor, items) {
    const m = el('div', { class: 'menu site-menu', role: 'menu' }), shutIt = back => { m.remove(); anchor.setAttribute('aria-expanded', 'false'); removeEventListener('pointerdown', off, true); scroller.removeEventListener('scroll', gone); if (back) anchor.focus(); };
    const off = e => { if (!m.contains(e.target)) shutIt(); }, gone = () => shutIt();
    m.append(...items.filter(Boolean).map(it => el('button', { type: 'button', role: 'menuitem', class: 'menu-item' + (it.danger ? ' danger' : ''), onclick: () => { shutIt(); it.action(); } }, icon(it.icon), el('span', { text: it.label }))));
    m.addEventListener('keydown', e => {
      const all = [...m.children], k = all.indexOf(document.activeElement);
      e.stopPropagation();
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); all[(k + (e.key === 'ArrowDown' ? 1 : all.length - 1)) % all.length].focus(); }
      else if (e.key === 'Escape') { e.preventDefault(); shutIt(true); } else if (e.key === 'Tab') shutIt();
    });
    document.body.append(m);
    const r = anchor.getBoundingClientRect();
    m.style.left = Math.max(8, r.right - m.offsetWidth) + 'px';
    m.style.top = (r.bottom + 6 + m.offsetHeight > innerHeight - 8 ? Math.max(8, r.top - m.offsetHeight - 6) : r.bottom + 6) + 'px';
    anchor.setAttribute('aria-expanded', 'true');
    setTimeout(() => { addEventListener('pointerdown', off, true); scroller.addEventListener('scroll', gone, { passive: true }); });
    m.firstElementChild.focus({ preventScroll: true });
  }

  return {
    /* The page on the screen, {path, text, blob} of it, and whose work that is; null where there is none to comment on.
       `helping`: it is somebody else's: what was said there is beside it at once. */
    page(page, work, helping) {
      hideAt();
      const id = page && page.blob ? work + '\0' + page.path : null;
      if (!id) cur = null;
      else if (!cur || cur.id !== id || !(unsaved || failed)) {       // (else it is older than what is written here)
        const text = page.text.replace(/\r\n/g, '\n');
        cur = { id, path: page.path, work, blob: page.blob, text, sent: text, crlf: /\r\n/.test(page.text) };
      }
      if (!cur) set(false);
      live = null;
      label();
      comments.update(); comments.repaint();
      offer();                                    // (words that were selected before it could be done)
      if (cur && helping && n && !on && !shut && !narrow.matches) set(true);
    },
    open() { shut = false; set(true); },
    start: here,
    can: () => !!cur,
    inside: t => !!t.closest && !!t.closest('.site-talk,.site-menu'),
    /* Everything that was sent is saved; an error says what isn't. */
    async flush() {
      if (failed && cur) send(cur);
      await queue;
      if (failed) throw new Error('A comment is not saved yet. Check your connection, and try again.');
      if (comments.unsent()) { set(true); throw new Error('You wrote a comment that is not sent yet. Send it or throw it away first.'); }
    },
  };
}
