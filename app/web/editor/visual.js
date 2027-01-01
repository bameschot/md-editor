/* The Visual view: the rendered page itself is edited, and the Markdown follows.

   The Markdown text stays the document. The page shown here is MD.parse() of it, one element per
   top-level block, in a contenteditable element. One types in lines (vstruct.js): paragraphs and headings,
   also in lists, quotes and callouts, a callout's title, the text of code and a table's cells (vtable.js).
   The blocks that can't be typed in (diagrams …) are shown as in the preview: they can be selected and deleted
   whole, and their source is edited in a box of its own (vpanels.js), which gets and puts it by partAt(), setPart().

   - The browser types, corrects and composes inside one line by itself: phones' keyboards and input
     methods only work that way. Whatever crosses lines or changes the structure (Enter, joining, lists,
     formatting, pasting, deleting several blocks) is done here, in `beforeinput`.
   - After every change sync() looks at which top-level blocks the page's elements changed in (a
     MutationObserver says so), has mdwrite.js write those into the source, and hands the changed range on. It
     doesn't matter who changed the page, so a browser that does something unexpected is still followed.
   - What can't be written is taken back: page and source never disagree.
   - Markdown that is typed (vtype.js) becomes what it means, as a step of its own for Undo.
   - A change from elsewhere (undo, a command, another tab) comes in with update(): only blocks that
     differ are drawn again.

   Empty paragraphs aren't in the Markdown: they stay on the page until something is typed or the
   block is drawn again. */
import { MD } from './md.js';
import { elements, elementsOf, editable, endOfPage, replaceBlocks, replaceEach, shape, write as markdown, styleOf, HOLDER } from './mdwrite.js';
import { structure, isBox, isEl, isText, isFixed, TEXT, altGr } from './vstruct.js';
import { tables } from './vtable.js';
import { finder } from './vfind.js';
import { putBoard, boardMd } from './vcopy.js';
import { startRule, lineRule, inlineRule, SITE } from './vtype.js';

const MARKS = { bold: ['STRONG', 'B'], italic: ['EM', 'I'], strike: ['DEL', 'S', 'STRIKE'], highlight: ['MARK'], code: ['CODE'] };
const FORMATS = { formatBold: 'bold', formatItalic: 'italic', formatStrikeThrough: 'strike' };
const keyOf = html => html.replace(/ data-(?:line|ln)="\d+"/g, '');
const TOGETHER = 1000;                          // ms between two keys that Undo takes back together
const UNDOS = 500;
const BIG_CODE = 20000;                         // characters of a code block that are not coloured again while typing
// What browsers leave in a line when they style or join by themselves.
const ODD = 'span[style],font,p,div,h1,h2,h3,h4,h5,h6';

/* h, what the page around it does:
   root: the contenteditable element; pane: what scrolls. opts(): the options pages are parsed with.
   change(before, {start, end, text}, after): the text changed here. decorate(el): draw the pictures and
   diagrams in an element. state(): the caret moved, or what it stands in changed. follow(a, newTab): open a
   link. openPart(el): show the source of a block that
   can't be typed in, or of a footnote (its number, or its text below). askLink({text, href, has}): resolves to {text, href}, {remove: true} or null. refused(): a change
   that Markdown can't hold was taken back. toMd(html, text): pasted text as Markdown, or null: as it is.
   pictures(html, rtf, text): saves those that come with it, then calls pasteIn(); false: nothing to wait for.
   copy(text, button). bar(): the first button of the bar shown for where the caret is, if any. text(): the document as it is
   by now, if it changed elsewhere meanwhile. mac: ⌘ instead of Ctrl. */
export function createVisual(h) {
  const { root, pane } = h, D = root.ownerDocument, S = structure(root), T = tables(root, S);
  const { blockOf, lineOf, islandOf, isIsland, kind, blank, unitsIn, beside, itemOf, boxOf, make, tidy, setTag } = S, { tableOf } = T;
  let text = '', doc = { blocks: [] }, o = {}, tail = null, tailKey = '';
  let items = [];                               // {el, key, line, fixed} for each of doc.blocks, in order
  let undos = [], redos = [], last = null;      // {at, del, ins, before, after}; `last`: the entry still being added to
  let pre = null;                               // the caret before the change being made
  let composing = false, waiting = null;        // {mine}: an outside change that came while composing
  let turn = 0;                                 // counts syncs, but a word being composed is one: Undo takes back whole turns
  let joined = false;                           // what is changed now belongs to the step before
  let on = false, spot = null;                  // spot: where the caret last was
  let auto = null;                              // {at, space}: typed Markdown was turned into what it means; the caret after it

  /* ---------- Which blocks changed ---------- */
  const dirty = new Set();
  let moved = false;                            // blocks were added or removed
  const seen = new MutationObserver(note);
  seen.observe(root, { childList: true, characterData: true, subtree: true });
  function note(list) {
    for (const r of list) {
      if (r.target === root) { moved = true; continue; }
      const b = blockOf(r.target);
      if (b && !S.locked(r.target)) dirty.add(b);
    }
  }
  // A change of the page that is not a change of the document.
  function quiet(fn) { note(seen.takeRecords()); try { return fn(); } finally { seen.takeRecords(); } }

  const touch = n => { const b = blockOf(n); if (b) dirty.add(b); };
  const isPara = el => !!el && !isFixed(el) && TEXT.test(el.tagName);        // a child of the root that is a line itself
  const isOpen = el => isPara(el) || (!!el && !isFixed(el) && isBox(el));     // … or that is typed in
  const isBlank = el => isPara(el) && blank(el);
  const at = el => items.findIndex(x => x.el === el);
  const kids = () => [...root.children].filter(x => x !== tail);

  /* ---------- Drawing ---------- */
  function draw(b, defs = doc.defs) {
    const made = elements(b.html);
    let el = made[0];
    if (made.length !== 1) { el = D.createElement('div'); el.append(...made); }
    const free = made.length === 1 && !b.hidden && (TEXT.test(el.tagName) || isBox(el)) && editable([el], { ...o, defs });
    el = D.importNode(el, true);
    for (const x of [el, ...el.querySelectorAll('[id]')]) x.removeAttribute('id');     // (the preview has them)
    if (free) el = S.prepare(el); else el.contentEditable = 'false';
    h.decorate(el);
    return { el, key: keyOf(b.html), line: b.a, fixed: !free };
  }
  // The root's children as given, touching only those that differ.
  function arrange(want) {
    const keep = new Set(want);
    let c = root.firstChild;
    const skip = () => { while (c && !keep.has(c)) { const n = c.nextSibling; c.remove(); c = n; } };
    for (const w of want) { skip(); if (c === w) c = c.nextSibling; else root.insertBefore(w, c); }
    skip();
  }
  // Footnotes, below everything. Always somewhere to type: a paragraph after a last block that isn't one.
  function ends() {
    const notes = doc.notes || '';
    if (notes !== tailKey) {
      if (tail) tail.remove();
      tail = null; tailKey = notes;
      if (notes.trim()) {
        tail = D.createElement('div'); tail.contentEditable = 'false'; tail.className = 'v-notes';
        tail.innerHTML = notes;
        for (const x of tail.querySelectorAll('[id]')) x.removeAttribute('id');
        h.decorate(tail);
      }
    }
    if (tail && root.lastChild !== tail) root.append(tail);
    const k = kids();
    if (!isPara(k[k.length - 1])) root.insertBefore(make(), tail);
    root.classList.toggle('v-empty', root.children.length === 1 && isBlank(root.firstElementChild) && root.firstElementChild.tagName === 'P');
  }
  function setText(next, parsed) {
    const old = items, was = doc;
    text = next; doc = parsed || MD.parse(text, { ...o, edit: true });
    const keys = doc.blocks.map(b => keyOf(b.html)), n = keys.length, m = old.length;
    const same = (k, x) => old[x].key === keys[k] && old[x].el.parentNode === root && !dirty.has(old[x].el) && !doc.blocks[k].hidden === !was.blocks[x].hidden;
    let a = 0, z = 0;
    while (a < n && a < m && same(a, a)) a++;
    while (z < n - a && z < m - a && same(n - 1 - z, m - 1 - z)) z++;
    items = [...old.slice(0, a), ...doc.blocks.slice(a, n - z).map(b => draw(b)), ...old.slice(m - z)];
    const own = new Set(old.map(x => x.el));
    const now = kids().filter(el => own.has(el) || (isBlank(el) && !dirty.has(el)));     // empty paragraphs beside unchanged blocks stay
    const from = a ? now.indexOf(old[a - 1].el) + 1 : 0, to = z ? now.indexOf(old[m - z].el) : now.length;
    arrange([...now.slice(0, from), ...items.slice(a, n - z).map(x => x.el), ...now.slice(to), ...(tail ? [tail] : [])]);
    ends();
    dirty.clear(); moved = false;
  }

  /* ---------- The caret ---------- */
  // Places in a line are counted: a character, a line break, a picture and a footnote's number are one each.
  const single = n => n.tagName === 'BR' || n.tagName === 'IMG' || n.contentEditable === 'false';
  const len = n => (isText(n) ? n.data.replaceAll(HOLDER, '').length : single(n) ? 1 : [...n.childNodes].reduce((s, c) => s + len(c), 0));
  // The last place in a line: before a <br> that only holds an empty line open.
  const holds = z => !!z && z.nodeName === 'BR' && (z.parentNode.closest('.codeblock') || !z.previousSibling || z.previousSibling.nodeName === 'BR');
  const size = el => (isFixed(el) ? 1 : kind(el) !== 'code' && blank(el) ? 0 : len(el) - (el.lastChild && el.lastChild.nodeName === 'BR' ? 1 : 0));
  function measure(el, node, off) {
    let n = isText(node) ? node.data.slice(0, off).replaceAll(HOLDER, '').length : [...node.childNodes].slice(0, off).reduce((s, c) => s + len(c), 0);
    for (; node !== el; node = node.parentNode) for (let p = node.previousSibling; p; p = p.previousSibling) n += len(p);
    return kind(el) === 'code' ? Math.min(n, size(el)) : n;
  }
  function locate(el, n) {
    if (isFixed(el)) return [el.parentNode, [...el.parentNode.childNodes].indexOf(el) + (n ? 1 : 0)];
    let left = n, found = null;
    (function walk(e) {
      for (const c of e.childNodes) {
        if (isText(c)) {
          const l = len(c);
          if (left <= l) {
            let k = 0;
            for (let s = left; k < c.data.length && (s > 0 || c.data[k] === HOLDER); k++) if (c.data[k] !== HOLDER) s--;
            found = [c, k]; return true;
          }
          left -= l;
        } else if (single(c)) {
          if (!left) { found = [e, [...e.childNodes].indexOf(c)]; return true; }
          left--;
        } else if (walk(c)) return true;
      }
      return false;
    })(el);
    return found || [el, el.childNodes.length - (holds(el.lastChild) ? 1 : 0)];
  }
  function range() {
    const s = D.getSelection();
    if (!s || !s.rangeCount) return null;
    let r = s.getRangeAt(0);
    if (s.rangeCount > 1) { const z = s.getRangeAt(s.rangeCount - 1); r = r.cloneRange(); r.setEnd(z.endContainer, z.endOffset); }     // (Firefox: one for each cell)
    return root.contains(r.startContainer) && root.contains(r.endContainer) ? r : null;
  }
  const lineNow = () => { const r = range(); return r && lineOf(r.startContainer); };
  // The unit a place belongs to, and where in it: {u, n}. A place beside units: the next one's start, or, for
  // the `end` of a selection (and at the end of a block), the end of the one before.
  function spotOf(node, off, end) {
    const l = lineOf(node), is = !l && islandOf(node);
    if (l) return { u: l, n: measure(l, node, off) };
    if (is) return { u: is, n: end ? 1 : 0 };
    let b = blockOf(node);
    if (!b) {                                   // in the root itself
      const all = kids(), c = root.childNodes[off], k = c ? all.findIndex(x => x === c || c.compareDocumentPosition(x) & 4) : -1;
      b = end ? all[k < 0 ? all.length - 1 : k - 1] : all[k] || all[all.length - 1];
      const us = b ? unitsIn(b) : [];
      if (!us.length) return null;
      return end || k < 0 ? { u: us[us.length - 1], n: size(us[us.length - 1]) } : { u: us[0], n: 0 };
    }
    const p = D.createRange(), us = unitsIn(b);
    if (!us.length) return null;
    p.setStart(node, off); p.collapse(true);
    const after = u => p.comparePoint(u.parentNode, [...u.parentNode.childNodes].indexOf(u)) >= 0;
    const k = us.findIndex(after), before = k < 0 ? us[us.length - 1] : us[k - 1];
    if (end ? !before : k >= 0) { const u = us[k] || beside(us[0], -1); return u && { u, n: 0 }; }
    return before ? { u: before, n: size(before) } : null;
  }
  // An empty paragraph beside others, in a box: not in the Markdown, so gone when the box is drawn again.
  const isGhost = u => u.tagName === 'P' && u.parentNode !== root && !isFixed(u) && kind(u) === 'text' && blank(u)
    && [...u.parentNode.children].some(x => x !== u && x.tagName !== 'INPUT' && (!(isPara(x) && blank(x)) || x.compareDocumentPosition(u) & 4));
  // {k, u, n}: n places into the u-th unit of block k of the source. In an empty paragraph, which has none,
  // {k, empty: true}: after block k; {k, u, ghost: true}: after its u-th unit.
  function pointOf(node, off, end) {
    const p = spotOf(node, off, end);
    if (!p) return null;
    const el = blockOf(p.u);
    let k = at(el);
    if (k < 0) { for (let x = el; x && k < 0; x = x.previousElementSibling) k = at(x); return { k, empty: true }; }
    const us = unitsIn(el), ghost = isGhost(p.u), u = us.slice(0, us.indexOf(p.u)).filter(x => !isGhost(x)).length;
    return ghost ? { k, u: u - 1, ghost } : { k, u, n: p.n };
  }
  // {a, z}: the ends of the selection; {pick}: a block selected whole.
  const caret = () => {
    const el = picked(), r = range();
    if (!r) return null;
    const a = pointOf(r.startContainer, r.startOffset);
    return el ? { a, pick: true } : { a, z: r.collapsed ? a : pointOf(r.endContainer, r.endOffset, true) };
  };
  function placeOf(p) {
    if (!p) return null;
    const x = items[Math.max(0, Math.min(p.k, items.length - 1))], el = x ? x.el : root.firstElementChild;
    if (!el) return null;
    if (p.empty) {
      const next = p.k < 0 ? root.firstElementChild : el.nextElementSibling;
      if (next && at(next) < 0 && isPara(next)) return [next, 0];
      const us = isOpen(el) ? unitsIn(el) : [];
      return !us.length ? null : p.k < 0 ? locate(us[0], 0) : endOf(us[us.length - 1]);
    }
    const us = unitsIn(el), real = us.filter(u => !isGhost(u));
    if (!real.length) return us.length ? locate(us[0], 0) : null;
    if (p.ghost) { const u = p.u < 0 ? us[0] : us[us.indexOf(real[p.u]) + 1]; return u && isGhost(u) ? locate(u, 0) : endOf(real[Math.max(0, Math.min(p.u, real.length - 1))]); }
    const u = real[p.u];
    return p.k >= items.length || !u ? endOf(real[real.length - 1]) : locate(u, p.n);
  }
  function unitAt(p) { const x = p && items[p.k]; return x ? unitsIn(x.el).filter(u => !isGhost(u))[p.u] || null : null; }
  function putCaret(c) {
    const x = c && c.pick && unitAt(c.a);
    if (x && (isIsland(x) || tableOf(x))) { selectWhole(isIsland(x) ? x : tableOf(x)); return; }
    const a = c && placeOf(c.a), z = c && placeOf(c.z || c.a);
    if (a && z) select(a, z);
  }
  let whole = null;                             // the block that selectWhole() selected, until something else is
  function select(a, z = a) {
    const s = D.getSelection();
    whole = null;
    if (s && a && z) s.setBaseAndExtent(a[0], a[1], z[0], z[1]);
  }
  const endOf = el => locate(el, Infinity);
  const caretAt = (el, n) => { if (isFixed(el)) selectWhole(el); else select(locate(el, n)); };
  function selectWhole(el) { const p = el.parentNode, k = [...p.childNodes].indexOf(el); select([p, k], [p, k + 1]); whole = el; }
  // Where there is no text right beside the block selected, Chromium puts the caret at the page's start (or nowhere) at
  // any key or command, and when the page gets the keyboard: then the block is selected again.
  function again() {
    if (whole && !root.contains(whole)) whole = null;
    if (!whole || !on || D.activeElement !== root) return;
    const r = range(), p = r && r.collapsed && spotOf(r.startContainer, r.startOffset);
    if (!r || (r.collapsed && r.startContainer === root)) { selectWhole(whole); return; }
    if (!p || p.n) return;
    const us = kids().flatMap(unitsIn);
    if (us.slice(0, us.indexOf(p.u)).every(isFixed)) selectWhole(whole);
  }
  root.addEventListener('keydown', again, true);
  root.addEventListener('pointerdown', () => { whole = null; }, true);
  // The block selected whole, if one that can't be typed in, or a table, is.
  function picked() {
    const r = range();
    if (!r || r.startContainer !== r.endContainer || !isEl(r.startContainer) || r.endOffset !== r.startOffset + 1) return null;
    const el = r.startContainer.childNodes[r.startOffset];
    return isEl(el) && el !== tail && (isIsland(el) || (el.matches('.table-wrap') && tableOf(el))) ? el : null;
  }
  // The cells selected, when it is more than one of a table: {t, r, R, c, C, cells}, all between the first and the last.
  function cellsNow(r = range()) {
    if (!r || r.collapsed) return null;
    const a = spotOf(r.startContainer, r.startOffset), t = a && !isFixed(a.u) && kind(a.u) === 'cell' && tableOf(a.u);
    if (!t || !t.contains(r.endContainer) || picked()) return null;
    const z = spotOf(r.endContainer, r.endOffset, true);
    // (three clicks select a cell up to the start of the next one)
    if (!z || z.u === a.u || tableOf(z.u) !== t || (!a.n && !z.n && size(a.u) && beside(a.u, 1) === z.u)) return null;
    const b = T.box(a.u, z.u);
    return { t, ...b, cells: T.inBox(t, b) };
  }
  // Some browsers put the caret beside the lines, in the root or a box: then into the line there.
  function inside() {
    const r = range();
    if (!r || !r.collapsed || lineOf(r.startContainer) || islandOf(r.startContainer)) return;
    let p = spotOf(r.startContainer, r.startOffset);
    if (p && isFixed(p.u)) { const q = spotOf(r.startContainer, r.startOffset, true); p = q && !isFixed(q.u) ? q : null; }
    if (p) select(locate(p.u, p.n));
  }
  // Firefox goes into a callout's icon, and doesn't come out of it: then into the title, where it begins.
  function outOfIcon() {
    const s = D.getSelection(), icon = n => { const e = isEl(n) ? n : n && n.parentNode, t = e && root.contains(e) && e.closest('.callout-title > svg'); return t ? locate(t.parentNode.querySelector(':scope > span'), 0) : null; };
    const a = s && icon(s.anchorNode), z = s && icon(s.focusNode);
    if (a || z) select(a || [s.anchorNode, s.anchorOffset], z || [s.focusNode, s.focusOffset]);
  }
  function reveal() {
    uncover();
    const r = range();
    if (!r) return;
    let b = r.getBoundingClientRect();
    if (!b.height && !b.top) { const el = isEl(r.startContainer) && r.startContainer !== root ? r.startContainer : lineOf(r.startContainer); if (el) b = el.getBoundingClientRect(); }
    const p = pane.getBoundingClientRect();
    const cell = r.collapsed && lineOf(r.startContainer), wide = cell && kind(cell) === 'cell' && boxOf(cell);
    if (wide && wide.scrollWidth > wide.clientWidth) {
      const w = wide.getBoundingClientRect(), c = b.width || b.left ? b : cell.getBoundingClientRect();
      if (c.left < w.left + 12) wide.scrollLeft -= w.left + 40 - c.left; else if (c.left > w.right - 12) wide.scrollLeft += c.left - w.right + 40;
    }
    if (b.top < p.top + 8) pane.scrollTop -= p.top + 48 - b.top; else if (b.bottom > p.bottom - 24) pane.scrollTop += b.bottom - p.bottom + 72;
  }

  /* ---------- From the page to the Markdown ---------- */
  // What browsers leave behind when they change several blocks or styles themselves, put right.
  function clean() {
    const odd = [...root.childNodes].some(n => !isEl(n) || (!isFixed(n) && !isOpen(n)));
    const bad = [...dirty].filter(b => b.parentNode === root && isOpen(b) && broken(b));
    if (!odd && !bad.length) return;
    const c = caret(), back = marker();
    if (odd) wrapStray(root, n => isEl(n) && (isFixed(n) || isOpen(n)));
    for (const b of bad) mend(b);
    if (!back()) putCaret(c);
  }
  const INBOX = n => isEl(n) && (n.tagName === 'INPUT' || isFixed(n) || TEXT.test(n.tagName) || isBox(n));
  const holdersOf = b => (isBox(b) ? [b, ...b.querySelectorAll('li,blockquote,.callout-body')].filter(x => x.matches('li,blockquote,.callout-body') && !S.locked(x)) : []);
  const oddIn = u => !isFixed(u) && [...u.querySelectorAll(ODD)].filter(x => x.isContentEditable && !x.className);
  function broken(b) {
    if (unitsIn(b).some(u => { const x = oddIn(u); return (x && x.length) || (kind(u) === 'code' && u.querySelector('br') && u.lastChild.nodeName !== 'BR'); })) return true;
    if (holdersOf(b).some(x => [...x.childNodes].some(n => (isText(n) ? n.data.trim() : !INBOX(n))) || ![...x.children].some(n => n.tagName !== 'INPUT'))) return true;
    return isBox(b) && [b, ...b.querySelectorAll('.codeblock,.callout-title')].some(x => (x.matches('.codeblock') && !x.querySelector('pre > code')) || (x.matches('.callout-title') && !x.querySelector(':scope > span')));
  }
  function wrapStray(box, fine) {
    let run = null;
    for (const n of [...box.childNodes]) {
      if (fine(n)) { run = null; continue; }
      if (isText(n) && !n.data.trim()) { if (box === root) n.remove(); continue; }
      if (isEl(n) && n.tagName === 'DIV') { const p = D.createElement('p'); p.append(...n.childNodes); n.replaceWith(p); touch(box === root ? p : box); run = null; continue; }
      if (!run) { run = D.createElement('p'); n.before(run); }
      run.append(n);
    }
  }
  function mend(b) {
    for (const x of holdersOf(b)) { wrapStray(x, INBOX); if (![...x.children].some(n => n.tagName !== 'INPUT')) x.append(make()); }
    if (isBox(b)) for (const x of [b, ...b.querySelectorAll('.codeblock,.callout-title')]) {
      if (x.matches('.codeblock') && !x.querySelector('pre > code')) {
        const p = x.querySelector('pre') || x.appendChild(D.createElement('pre')), c = D.createElement('code');
        c.append(...p.childNodes); p.append(c); S.codeEnd(c);
      }
      if (x.matches('.callout-title') && !x.querySelector(':scope > span')) {
        const s = D.createElement('span'); s.append(...[...x.childNodes].filter(n => n.nodeName !== 'svg')); x.append(s); s.dataset.name = ''; tidy(s);
      }
    }
    for (const u of unitsIn(b)) if (!isFixed(u)) { for (const x of oddIn(u)) x.replaceWith(...x.childNodes); if (kind(u) === 'code') S.codeEnd(u); }
  }

  // The first stretch of the page that differs from the source: blocks i … i+n-1 are now `els`.
  function stretch() {
    const idx = new Map(items.map((x, k) => [x.el, k]));
    let k = 0, els = [];
    const found = to => (to > k || els.some(e => !isBlank(e)) ? { i: k, n: to - k, els } : null);
    for (const el of kids()) {
      const j = idx.get(el);
      if (j === undefined || j < k || dirty.has(el)) { els.push(el); continue; }
      const f = found(j);
      if (f) return f;
      k = j + 1; els = [];
    }
    return found(items.length);
  }
  function sync(kind = '', composed = false) {
    note(seen.takeRecords());
    if (!dirty.size && !moved) { pre = null; return; }
    if (!composing && !composed && !joined) turn++;
    if (!composing) clean();
    for (let s, guard = 0; (s = stretch()) && guard < 1000; guard++) {
      if (!write(s, kind)) {
        if (composing) return;                  // (once the word is done)
        quiet(() => { setText(text, doc); putCaret(pre); });
        h.refused();
        break;
      }
    }
    dirty.clear(); moved = false; pre = null;
    quiet(ends); numbers();
    if (stale.size) colourSoon();
    tell();
  }
  // Lists that had to take another marker, because only an empty paragraph stands before them: the one they had.
  const other = new WeakMap();
  // Lists as the source has them now: with blank lines between the items, or not.
  function alike(el, html) {
    if (!isBox(el) || !/<[uo]l/.test(html)) return;
    const q = 'ul,ol', now = e => [...(e.matches(q) ? [e] : []), ...e.querySelectorAll(q)], a = now(el), b = now(elementsOf(html)[0]);
    if (a.length !== b.length) return;
    a.forEach((x, k) => {
      x.classList.toggle('loose', b[k].classList.contains('loose'));
      const was = x.children[0] && x.children[0].dataset.mark, is = b[k].children[0] && b[k].children[0].dataset.mark;
      if (was && is && was.replace(/\w+/, '') !== is.replace(/\w+/, '')) other.set(x, was);
      [...x.children].forEach((li, j) => { const m = b[k].children[j]; if (m) li.dataset.mark = m.dataset.mark || ''; });
    });
  }
  // Code typed in is coloured again when there is a moment.
  const stale = new Set();
  let colourAt = 0;
  function noteCode(el) { if (isOpen(el) && isBox(el)) for (const u of unitsIn(el)) if (!isFixed(u) && kind(u) === 'code') stale.add(u); }
  function colourSoon() { clearTimeout(colourAt); colourAt = setTimeout(colour, 250); }
  function colour() {
    if (composing) return;                      // (sync() comes again after it)
    for (const u of stale) {
      stale.delete(u);
      if (!u.isConnected || u.textContent.length > BIG_CODE || dirty.has(blockOf(u))) continue;
      const html = MD.highlight(u.textContent.replaceAll(HOLDER, ''), (/(?:^|\s)language-(\S+)/.exec(u.className) || [])[1] || '');
      const t = D.createElement('code'); t.innerHTML = html; S.codeEnd(t);
      if (t.innerHTML === u.innerHTML) continue;
      quiet(() => { const c = lineNow() === u ? caret() : null; u.replaceChildren(...t.childNodes); if (c) putCaret(c); });
    }
  }
  // What browsers do to the spaces beside the caret, taken back (in copies): a no-break space where a plain one
  // wouldn't show, unless the block had some of its own, and a space where the source goes on in the next line.
  const NBSP = /\u00a0/g;
  function plain(els, i, n) {
    const were = doc.blocks.slice(i, i + n), hard = els.some(e => e.textContent.includes('\u00a0')) && !were.some(b => b.html.includes('\u00a0'));
    const old = were.length === 1 && els.length === 1 && els[0].tagName !== 'DIV' ? elementsOf(were[0].html)[0].textContent : '', wraps = old.trim().includes('\n') && old.length < BIG_CODE;
    if (!hard && !wraps) return els;
    const texts = c => { const out = [], w = D.createTreeWalker(c, 4); while (w.nextNode()) out.push(w.currentNode); return out; };
    const copies = els.map(e => e.cloneNode(true));
    if (hard) for (const c of copies) for (const x of texts(c)) x.data = x.data.replace(NBSP, ' ');
    if (wraps) {
      const list = texts(copies[0]), now = list.map(x => x.data).join(''), same = (a, b) => a === b || (/\s/.test(a) && /\s/.test(b)), put = new Map();
      let a = 0, z = 0;
      const back = (k, m) => { if (now[k] === ' ' && old[m] === '\n') put.set(k, 1); };
      for (; z < now.length && z < old.length && same(now[now.length - 1 - z], old[old.length - 1 - z]); z++) back(now.length - 1 - z, old.length - 1 - z);
      for (; a < now.length - z && a < old.length - z && same(now[a], old[a]); a++) back(a, a);
      let at0 = 0;
      if (put.size) for (const x of list) { const from = at0; at0 += x.data.length; if (!x.parentNode.closest('pre')) x.data = [...x.data.split('')].map((c, k) => (put.has(from + k) ? '\n' : c)).join(''); }
    }
    return copies;
  }
  function write({ i, n, els }, kind) {
    let full = els.filter(e => !isBlank(e) && shape([e]) !== '[]');            // (empty ones aren't written)
    const after = items[i + n];
    if (full.length && after && other.has(after.el) && !after.fixed) {        // … and which something stands before again
      const mark = other.get(after.el);
      other.delete(after.el);
      for (const li of after.el.children) li.dataset.mark = (/^\d+/.exec(li.dataset.mark || '') || [''])[0] + mark.replace(/^\d+/, '');
      els = [...els, after.el]; full = [...full, after.el]; n++;
    }
    let r = replaceBlocks(text, doc, i, n, plain(full, i, n), o), drawn = false;
    // Two lists that meet, now that what stood between them is gone, become one.
    const a = items[i - 1], z = items[i + n];
    if (!r && !full.length && a && z && S.isList(a.el) && a.el.tagName === z.el.tagName) {
      const both = elements(doc.blocks[i - 1].html)[0];
      both.append(...elements(doc.blocks[i + n].html)[0].childNodes);
      els = [a.el, ...els, z.el]; i--; n += 2; drawn = true;
      r = replaceBlocks(text, doc, i, n, [both], o);
    }
    if (!r) return false;
    if (full.length !== r.count) drawn = true;
    if (drawn && composing) return false;
    const next = text.slice(0, r.start) + r.text + text.slice(r.end), was = items, c = drawn && caret();
    if (next !== text) record(r, next, kind);
    const had = doc.blocks;
    text = next; doc = r.doc;
    const made = drawn ? doc.blocks.slice(i, i + r.count).map(b => draw(b)) : null;
    if (drawn) quiet(() => {
      const before = els.length ? els[els.length - 1].nextSibling : was[i + n] ? was[i + n].el : tail;
      for (const x of made) root.insertBefore(x.el, before);
      for (const e of els) e.remove();
    });
    if (!made) quiet(() => full.forEach((e, k) => alike(e, doc.blocks[i + k].html)));
    items = doc.blocks.map((b, k) => {
      if (k >= i && k < i + r.count) return made ? made[k - i] : { el: full[k - i], key: keyOf(b.html), line: b.a, fixed: isFixed(full[k - i]) };
      return was[k < i ? k : k - r.count + n];
    });
    for (const e of els) { dirty.delete(e); if (!drawn) noteCode(e); }
    if (drawn) quiet(() => { ends(); putCaret(c); });
    // Others that show something else now: contents, footnote numbers.
    doc.blocks.forEach((b, k) => {
      if ((k >= i && k < i + r.count) || b.html === had[k < i ? k : k - r.count + n].html || dirty.has(items[k].el) || items[k].key === keyOf(b.html)) return;
      const x = draw(b);
      quiet(() => items[k].el.replaceWith(x.el));
      items[k] = x;
    });
    return true;
  }

  /* ---------- Undo ---------- */
  function smallest(a, b) {
    let s = 0, e = 0;
    const m = Math.min(a.length, b.length), N = 2048;
    while (s + N <= m && a.slice(s, s + N) === b.slice(s, s + N)) s += N;             // (much faster than letter by letter)
    while (s < m && a[s] === b[s]) s++;
    while (e + N <= m - s && a.slice(a.length - e - N, a.length - e) === b.slice(b.length - e - N, b.length - e)) e += N;
    while (s < m && a[s] === b[s]) s++;
    while (e < m - s && a[a.length - 1 - e] === b[b.length - 1 - e]) e++;
    return { at: s, del: a.slice(s, a.length - e), ins: b.slice(s, b.length - e) };
  }
  // `at`: the caret after it, if it isn't in the page then.
  function record(r, next, kind, at) {
    const now = performance.now(), after = null;
    const d = smallest(text, next);
    // Keys pressed one after another, with the caret left where it was, are taken back together.
    if (last && (last.turn === turn || (kind && last.kind === kind && now - last.time < TOGETHER && pre && JSON.stringify(last.after) === JSON.stringify(pre)))) {
      Object.assign(last.entry, smallest(last.base, next));
      last.time = now; last.turn = turn;
    } else {
      const entry = { ...d, before: pre, after };
      undos.push(entry); if (undos.length > UNDOS) undos.shift();
      last = { entry, base: text, kind, turn, time: now, after: null };
    }
    redos = [];
    const l = last;
    // (the page's blocks are only known again when this change is in)
    queueMicrotask(() => { l.after = l.entry.after = at || caret(); });
    h.change(text, { start: d.at, end: d.at + d.del.length, text: d.ins }, next);
  }
  function step(from, to, back) {
    sync();
    const e = from.pop();
    if (!e) return;
    const [gone, put] = back ? [e.ins, e.del] : [e.del, e.ins];
    const before = text, next = text.slice(0, e.at) + put + text.slice(e.at + gone.length);
    to.push(e); last = null;
    quiet(() => { setText(next); putCaret(back ? e.before : e.after); });
    h.change(before, { start: e.at, end: e.at + gone.length, text: put }, next);
    reveal(); tell();
  }
  const undo = () => step(undos, redos, true), redo = () => step(redos, undos, false);

  /* ---------- Changed as source ---------- */
  // What is changed as source between two calls of newStep() is one step for Undo.
  const newStep = () => { sync(); turn++; };
  function setSource(next, parsed, at) {
    sync();
    if (next === text) return;
    record(null, next, '', at);
    if (last.base === next) { undos.pop(); last = null; }                     // (back to what it was)
    quiet(() => setText(next, parsed)); numbers();
    tell();
  }
  // A part is a piece of the source that is shown but not typed in: a diagram, an embedded page, a definition
  // list, a footnote's text, or a whole block of the page. {kind, at: its first line, raw: its lines without
  // what stands before them in a list or a quote (`pre`), pick: the caret with it selected; k:
  // the page's block it is in; i: which of that one's parts, or n: how many blocks it has become}
  const PARTS = '.mmd,.embed,dl', kindOfPart = x => (x.matches('.mmd') ? 'diagram' : x.matches('dl') ? 'dl' : 'embed'), rawOf = x => x.dataset.md ?? x.dataset.raw;
  const partsIn = els => els.flatMap(e => [...(e.matches(PARTS) ? [e] : []), ...e.querySelectorAll(PARTS)]).filter(x => !(x.parentElement && x.parentElement.closest('.embed')));
  const linesOf = s => s.split(/\r\n?|\n/), eolOf = s => (/\r\n/.test(s) ? '\r\n' : '\n');
  const blockLines = (d, ls) => d.blocks.map(b => ls.slice(b.a, b.b).join('\n'));
  function partAt(el) {
    sync();
    const pick = caret(), ls = linesOf(text);
    if (el.matches('.fnref,.v-notes li')) {
      const id = el.dataset.fn != null ? el.dataset.fn.toLowerCase() : doc.defs.order[[...el.parentNode.children].indexOf(el)], d = doc.defs.notes[id];
      if (!d) return null;
      const first = /^ {0,3}\[\^[^\]\s]+\]:[ \t]?/.exec(ls[d.line])[0];
      return { kind: 'note', el, id, ref: el, at: d.line, raw: [...d.lines], pre: d.lines.map((_, k) => (k ? '    ' : /\s$/.test(first) ? first : first + ' ')), pick };
    }
    const b = blockOf(el), k = at(b);
    if (k < 0 || el.matches('hr,.toc')) return null;
    const { a, b: z, html } = doc.blocks[k], i = partsIn([b]).indexOf(el), x = i >= 0 && !(b === el && el.tagName === 'DL') && partsIn(elements(html))[i];
    if (x) {
      const from = x.dataset.ln - 1, raw = rawOf(x).split('\n'), fits = j => ls[from + j] !== undefined && ls[from + j].trimEnd().endsWith(raw[j].trimEnd());
      if (x.matches('.mmd') && (from + raw.length > z || !fits(raw.length - 1))) raw.pop();        // (its fence isn't closed)
      if (raw.every((_, j) => fits(j))) return { kind: kindOfPart(x), el, at: from, raw, pre: raw.map((r, j) => ls[from + j].slice(0, ls[from + j].lastIndexOf(r.trimEnd()))), pick, k, i };
    }
    return { kind: 'block', el, at: a, raw: ls.slice(a, z), pre: ls.slice(a, z).map(() => ''), pick, k, n: 1 };
  }
  // Its element on the page now.
  const refsTo = id => [...root.querySelectorAll('.fnref[data-fn]')].filter(x => x.dataset.fn.toLowerCase() === id && !x.closest('.embed'));
  const noteEl = p => (tail && tail.querySelectorAll('.footnotes > ol > li')[doc.defs.order.indexOf(p.id)]) || null;
  function partEl(p) {
    if (p.kind === 'note') return (p.ref.matches('li') ? noteEl(p) : p.ref.isConnected ? p.ref : refsTo(p.id)[0]) || noteEl(p);
    const x = items[p.k];
    return !x ? null : p.kind === 'block' ? items[p.k + p.n - 1].el : partsIn([x.el])[p.i] || null;
  }
  // Put other lines in its place. False, and nothing is changed, if it wouldn't be that part any more, or what
  // stands around it would change.
  function setPart(p, raw) {
    sync();
    const ls = linesOf(text), n = p.raw.length, m = raw.length, min = Math.min(n, m);
    let a = 0, z = 0;
    while (a < min && raw[a] === p.raw[a]) a++;
    while (z < min - Math.max(a, 1) && raw[m - 1 - z] === p.raw[n - 1 - z]) z++;
    const lead = p.pre.find((x, j) => j && p.raw[j].trim()) ?? (p.kind === 'note' ? '    ' : p.pre[0].replace(/[^>\s]/g, ' '));
    const pre = raw.map((_, j) => (j < a || !j ? p.pre[j] : j >= m - z ? p.pre[j - m + n] : lead));
    const out = raw.map((l, j) => (j < a || j >= m - z ? ls[p.at + (j < a ? j : j - m + n)] : l ? pre[j] + l : pre[j].trimEnd()));
    const next = [...ls.slice(0, p.at), ...out, ...ls.slice(p.at + n)].join(eolOf(text)), parsed = MD.parse(next, { ...o, edit: true });
    const was = blockLines(doc, ls), now = blockLines(parsed, linesOf(next)), more = now.length - was.length, whole = p.kind === 'block', held = whole ? p.n : 1;
    if (p.kind === 'note') {
      const d = parsed.defs.notes[p.id];
      if (more || !was.every((x, j) => x === now[j]) || !d || d.line !== p.at || d.lines.join('\n').trimEnd() !== raw.join('\n').trimEnd()) return false;
    } else {
      if ((whole ? held + more < 1 : more) || !was.every((x, j) => (j >= p.k && j < p.k + held) || x === now[j < p.k ? j : j + more])) return false;
      const x = !whole && partsIn(elements(parsed.blocks[p.k].html))[p.i];
      if (!whole && (!x || kindOfPart(x) !== p.kind || rawOf(x).trimEnd() !== raw.join('\n').trimEnd())) return false;
    }
    p.raw = raw; p.pre = pre; if (whole) p.n = held + more;
    setSource(next, parsed, p.pick);
    return true;
  }
  // The part gone. (With a footnote's text go its numbers.)
  function dropPart(p) {
    newStep();
    // (with the blank line that is one too many then)
    const without = (ls, a) => { const blankAt = j => ls[j] !== undefined && !ls[j].trim(); ls.splice(a, p.raw.length + (blankAt(a - 1) && blankAt(a + p.raw.length) ? 1 : 0)); return ls.join(eolOf(text)); };
    if (p.kind === 'block' && p.n > 1) { setSource(without(linesOf(text), p.at), null, p.pick); return; }
    if (p.kind !== 'note') { const el = partEl(p); if (el) act(() => { selectWhole(el); remove(range()); }); return; }
    const refs = refsTo(p.id).filter(x => lineOf(x.parentNode)), one = refs[0];
    const at0 = one && { u: lineOf(one.parentNode), n: measure(lineOf(one.parentNode), one, 0) };
    if (one) { caretAt(at0.u, at0.n); at0.c = caret(); }
    act(() => { for (const x of refs) { const u = lineOf(x.parentNode); x.remove(); tidy(u); touch(u); } if (one) caretAt(at0.u, at0.n); });
    const now = linesOf(text), k = now.findIndex((l, j) => j >= p.at - 1 && l.trim() === (p.pre[0] + p.raw[0]).trim());
    if (k >= 0) setSource(without(now, k), null, at0 && at0.c);
    if (at0) quiet(() => putCaret(at0.c));
  }
  // A new footnote at the caret: its text at the end of the page, its number here. Its number's element.
  // Definitions of footnotes at the end of the source: [{id, lines}].
  function addNotes(add, at) {
    const cut = endOfPage(text), own = text.slice(cut), kept = text.slice(0, cut).replace(/\s+$/, ''), end = linesOf(kept).length - 1, eol = eolOf(text);
    const after = Object.values(doc.defs.notes).some(d => d.line <= end && end < d.line + d.lines.length);
    setSource(kept + (kept ? eol + (after ? '' : eol) : '') + add.map(x => `[^${x.id}]: ${x.lines.map((l, k) => (k && l ? '    ' : '') + l).join(eol)}`).join(eol) + (own ? eol + eol + own.trimStart() : /\n$/.test(text) ? eol : ''), null, at);
  }
  const nextNote = () => String(Math.max(0, ...Object.keys(doc.defs.notes).map(Number).filter(x => x > 0)) + 1);
  // Markdown with the text of its footnotes: {md: without it, add: those this document hasn't yet}. One whose name has
  // another text here gets a new name.
  function takeNotes(md) {
    sync();
    const ls = linesOf(md), got = MD.parse(md, { ...o, edit: true }).defs.notes, add = [], names = new Map();
    for (const d of Object.values(got)) for (let k = 0; k < d.lines.length; k++) ls[d.line + k] = null;
    const rest = ls.filter(l => l !== null).join('\n');
    let free = +nextNote();
    for (const [id, d] of Object.entries(got)) {
      const own = doc.defs.notes[id];
      if (!rest.toLowerCase().includes(`[^${id}]`) || (own && own.lines.join('\n').trim() === d.lines.join('\n').trim())) continue;
      if (own) { while (got[free]) free++; names.set(id, String(free++)); }
      add.push({ id: names.get(id) || id, lines: d.lines });
    }
    return { md: rest.replace(/\[\^([^\]\s]+)\]/g, (m, id) => (names.has(id.toLowerCase()) ? `[^${names.get(id.toLowerCase())}]` : m)), add };
  }
  function newNote() {
    sync(); inside();
    const r = range(), line = r && lineOf(r.endContainer);
    if (!line || /^(?:code|title)$/.test(kind(line)) || markOf(r.endContainer, ['CODE', 'A'])) return null;
    const n = measure(line, r.endContainer, r.endOffset), id = nextNote();
    caretAt(line, n); newStep(); pre = caret();
    addNotes([{ id, lines: [''] }], pre);
    joined = true;
    const x = noteRef(id);
    try { act(() => putNodes(line, n, [x])); } finally { joined = false; }
    if (!refsTo(id).length) { undo(); return null; }
    return refsTo(id)[0];
  }
  function noteRef(id) {
    const x = D.createElement('sup'), a = D.createElement('a');
    x.className = 'fnref'; x.dataset.fn = id; x.contentEditable = 'false'; a.href = '#fn-' + id; a.textContent = '1'; x.append(a);
    return x;
  }
  // Footnotes are numbered as they come, whatever they are called.
  function numbers() {
    if (!doc.defs.order.length) return;
    quiet(() => { for (const x of root.querySelectorAll('.fnref[data-fn] a')) {
      const k = doc.defs.order.indexOf(x.parentNode.dataset.fn.toLowerCase()) + 1;
      if (k && x.textContent !== String(k) && !x.closest('.embed')) x.textContent = k;
    } });
  }

  /* ---------- Changing the page ---------- */
  // One change made here: the caret before it is kept for Undo. (One made within another is part of it.)
  let acting = false;
  function act(fn) {
    if (acting) { fn(); return; }
    inside(); note(seen.takeRecords()); sync();
    pre = caret(); auto = null; acting = true;
    const were = new Map([...root.children].map(x => [x, x.nextElementSibling]));
    try { fn(); } finally { acting = false; }
    // Lists that meet now that what stood between them is gone become one.
    for (const x of [...root.children]) {
      const n = x.nextElementSibling;
      if (x.isConnected && S.isList(x) && !isFixed(x) && were.has(x) && were.has(n) && were.get(x) !== n && S.isList(n) && !isFixed(n) && n.tagName === x.tagName) { const c = marker(); S.fuse(x); c(); }
    }
    sync(); reveal();
  }
  // The selection, to put back after elements were moved about.
  function marker() {
    const r = range(), s = r && [r.startContainer, r.startOffset], e = r && [r.endContainer, r.endOffset];
    return () => {
      const fits = ([n, k]) => root.contains(n) && k <= (isText(n) ? n.length : n.childNodes.length);
      if (!s || !fits(s) || !fits(e)) return false;
      select(s, e);
      return true;
    };
  }
  const span = (a, b) => { const r = D.createRange(); r.setStart(...a); r.setEnd(...b); return r; };
  const cut = (u, from, to) => { span(locate(u, from), locate(u, to)).deleteContents(); tidy(u); };
  const crosses = r => { const a = lineOf(r.startContainer); return !a || a !== lineOf(r.endContainer); };
  // The lines a range reaches. (One it only touches the start of, as three clicks do, is not meant.)
  function linesIn(r) {
    const some = cellsNow(r), out = [];
    if (some) return some.cells;
    for (const el of kids()) if (r.intersectsNode(el) && isOpen(el)) for (const u of unitsIn(el)) if (!isFixed(u) && r.intersectsNode(u)) out.push(u);
    const z = out[out.length - 1];
    if (out.length > 1 && lineOf(r.endContainer) === z && !measure(z, r.endContainer, r.endOffset)) out.pop();
    return out;
  }
  // Take out what a range holds. Text left on both sides is joined; the caret stays there. A block that can't
  // be typed in, and a table, goes only when all of it is selected; of cells goes what they say. Whether there
  // is a line to type in then.
  function remove(r) {
    if (r.collapsed) return true;
    const some = cellsNow(r), pick = picked();
    const gone = el => { const p = make(); el.replaceWith(p); caretAt(p, 0); return true; };
    if (pick && !isFixed(pick)) return gone(pick);
    if (some) {
      if (some.cells.length === T.cellsOf(some.t).length && T.empty(some.t)) return gone(some.t);
      for (const x of some.cells) S.drop(x);
      caretAt(some.cells[0], 0);
      return true;
    }
    const a = spotOf(r.startContainer, r.startOffset);
    let z = spotOf(r.endContainer, r.endOffset, true);
    if (!a || !z) return true;
    if (isFixed(a.u) && a.u === z.u && islandOf(r.startContainer) === a.u) return false;           // inside a diagram, say
    // (three clicks select a paragraph up to the start of the next one, which is not meant)
    if (a.u !== z.u && !isFixed(z.u) && !z.n) { const p = beside(z.u, -1); if (p) z = { u: p, n: size(p) }; }
    if (a.u === z.u && !isFixed(a.u)) { if (z.n > a.n) cut(a.u, a.n, z.n); caretAt(a.u, a.n); return true; }
    const all = kids().flatMap(unitsIn), i = all.indexOf(a.u), us = all.slice(i, all.indexOf(z.u) + 1), cell = u => !isFixed(u) && kind(u) === 'cell';
    const tabs = new Map();                     // the tables reached, and whether all of each is
    for (const u of us) if (cell(u) && !tabs.has(tableOf(u))) {
      const t = tableOf(u), cs = T.cellsOf(t), f = us.indexOf(cs[0]);
      tabs.set(t, f >= 0 && f + cs.length <= us.length && !(f === 0 && a.n) && !(cs[cs.length - 1] === z.u && z.n < size(z.u)));
    }
    const goes = u => isFixed(u) || (cell(u) && tabs.get(tableOf(u)));
    let A = goes(a.u) ? null : a.u, Z = goes(z.u) ? null : z.u, hold = null;
    const fromTop = !i && (!A || !a.n);
    if (A) cut(A, a.n, Infinity);
    if (Z) cut(Z, 0, z.n);
    if (!A && !Z) { hold = make(); boxOf(a.u).before(hold); }
    for (const u of new Set(us.filter(u => u !== A && u !== Z).map(u => (cell(u) && goes(u) ? tableOf(u) : u)))) if (u.isConnected) S.drop(u, A || hold);
    if (Z && !Z.isConnected) Z = null;
    if (fromTop && !root.querySelector('hr,img,[contenteditable="false"]:not(input,.cb-bar,.callout-title > svg)') && kids().every(el => unitsIn(el).every(u => kind(u) === 'title' ? !Z && !A : blank(u)))) {
      const p = make(); root.replaceChildren(p, ...(tail ? [tail] : [])); caretAt(p, 0);        // everything is gone: a plain page again
      return true;
    }
    if (A && Z) {
      const ka = kind(A), kz = kind(Z), beside1 = A.parentNode === Z.parentNode || (itemOf(A) && itemOf(Z) && itemOf(A).parentNode === itemOf(Z).parentNode);
      if (ka === 'text' && kz === 'text' && blank(A) && !blank(Z) && beside1) { S.drop(A, Z); caretAt(Z, 0); return true; }
      if (ka === 'code' ? kz === 'code' : ka !== 'cell' && kz === 'text') S.join(A, Z);
      else if (kz === 'text' && blank(Z)) S.drop(Z, A);                       // (not the empty item or quote it was in)
      caretAt(A, a.n);
      return true;
    }
    if (Z && kind(Z) === 'text' && blank(Z) && Z.parentNode !== root) { const p = make(); blockOf(Z).before(p); S.drop(Z, p); caretAt(p, 0); return true; }
    caretAt(A || Z || hold, A ? a.n : 0);
    return true;
  }
  // A line taken out of the list, quote or callout it begins. Whether there was one.
  function leaveBox(line) {
    const p = line.parentNode;
    if (p.tagName === 'LI') {
      if (S.firstIn(p) !== line) return false;
      if (!S.outdent(p)) S.unlist(p);
    } else if (p.tagName === 'BLOCKQUOTE') { if (S.firstIn(p) !== line) return false; S.lift(p, [line]); }
    else if (p.classList.contains('callout-body') && blank(line) && S.unitsIn(blockOf(p)).filter(u => p.contains(u)).length === 1) {
      const c = p.closest('.callout');
      if (S.isOwnTitle(c)) return false;
      c.replaceWith(line);
    } else return false;
    return true;
  }
  // Backspace at the start of a line, Delete at its end.
  function joinBack(line) {
    const k = kind(line);
    if (k === 'cell') { const t = tableOf(line); if (T.empty(t)) { const x = make(); t.replaceWith(x); caretAt(x, 0); } return; }
    const p = beside(line, -1);
    if (k === 'title') { const c = line.closest('.callout'), out = S.unwrapCallout(c); caretAt(S.firstIn(out[0]) || out[0], 0); return; }
    if (k === 'code') {
      if (blank(line)) { const x = make(); boxOf(line).replaceWith(x); caretAt(x, 0); }
      else if (p && !isFixed(p) && blank(p)) { S.drop(p, line); caretAt(line, 0); }
      return;
    }
    if (leaveBox(line)) { caretAt(line, 0); return; }
    if (!p) { if (line.tagName !== 'P') caretAt(setTag(line, 'p'), 0); return; }
    if (isFixed(p)) { selectWhole(p); return; }
    if (kind(p) === 'code' || (kind(p) === 'cell' && blank(line))) { if (blank(line)) S.drop(line, p); select(endOf(p)); return; }
    if (kind(p) === 'cell') { selectWhole(tableOf(p)); return; }
    if (blank(p) && p.parentNode === line.parentNode) { S.drop(p, line); caretAt(line, 0); return; }
    if (kind(p) === 'title' && !blank(line) && !S.isOwnTitle(p.closest('.callout'))) { S.unwrapCallout(p.closest('.callout')); caretAt(line, 0); return; }      // (`Tip` is no text to go on from)
    const n = size(p);
    if (blank(line) && kind(p) === 'text') S.drop(line, p); else S.join(p, line);
    caretAt(p, n);
  }
  function joinNext(line) {
    const x = beside(line, 1), li = itemOf(line);
    if (!x || kind(line) === 'cell' || (kind(line) === 'title' && !S.isOwnTitle(line.closest('.callout')) && !blank(x))) return;
    const alone = blank(line) && kind(line) === 'text' && !(li && li.contains(x));
    if (alone && (isFixed(x) || kind(x) !== 'text' || !blank(x))) { S.drop(line, x); caretAt(x, 0); return; }
    if (isFixed(x) || kind(x) === 'cell') { selectWhole(isFixed(x) ? x : tableOf(x)); return; }
    const n = size(line);
    if (kind(line) === 'code' ? blank(x) && kind(x) === 'text' : kind(x) === 'text' && blank(x)) S.drop(x, line);
    else if (kind(x) === 'text' && kind(line) !== 'code') S.join(line, x);
    else return;
    caretAt(line, n);
  }
  function addAfter(el, before) { const p = make(); if (before) el.before(p); else el.after(p); caretAt(p, 0); }
  // The line's content from place n on, in a paragraph of its own (not on the page yet).
  function tailOf(line, n) {
    const x = D.createElement('p');
    x.append(span(locate(line, n), [line, line.childNodes.length]).extractContents());
    if (kind(line) === 'code') x.textContent = x.textContent.replace(/\n/g, ' ');
    tidy(line); tidy(x);
    if (blank(x)) x.replaceChildren(D.createElement('br'));
    return x;
  }
  // The caret's line and place, with nothing selected (what was is gone).
  function here() {
    const r = range();
    if (!r || (!r.collapsed && !remove(r))) return null;
    inside();
    const q = range(), line = q && lineOf(q.startContainer);
    return line ? { line, n: measure(line, q.startContainer, q.startOffset) } : null;
  }
  function split() {
    const island = picked(), now = lineNow();
    if (island) { addAfter(island); return; }
    if (now && kind(now) === 'cell' && tableOf(now).contains(range().endContainer)) { cellEnter(now); return; }
    const p = here();
    if (!p) return;
    const { line, n } = p, k = kind(line);
    if (k === 'cell') { cellEnter(line); return; }
    if (k === 'code') { codeEnter(line, n); return; }
    if (k === 'title') {
      const x = tailOf(line, n), body = line.closest('.callout').querySelector('.callout-body'), first = body.firstElementChild;
      if (blank(x) && first && isPara(first) && blank(first)) caretAt(first, 0); else { body.prepend(x); caretAt(x, 0); }
      return;
    }
    const rule = line.tagName === 'P' && n === size(line) && lineRule(chars(line));
    // (a diagram, where the list of its types was closed or never shown)
    if (rule && rule.cmd === 'codeblock' && MD.fenceLang(rule.arg) === 'mermaid') { line.replaceChildren(D.createElement('br')); caretAt(line, 0); queueMicrotask(h.newDiagram); return; }
    if (rule && (rule.cmd !== 'callout' || line.parentNode.tagName === 'BLOCKQUOTE')) { line.replaceChildren(D.createElement('br')); caretAt(line, 0); if (rule.cmd === 'markdown') insertMd(rule.arg); else add(rule.cmd, rule.arg); return; }
    const up = line.parentNode;
    if (up.tagName === 'LI') {
      const first = S.firstIn(up) === line, only = first && ![...up.children].some(x => x !== line && x.tagName !== 'INPUT');
      if (blank(line) && only) { if (!S.outdent(up)) S.unlist(up); caretAt(line, 0); return; }      // Enter in an empty item leaves the list
      if (first || blank(line)) {
        const task = up.classList.contains('task'), rest = [];
        if (first && !n && !blank(line)) { const li = S.makeItem(); up.before(li); if (task) S.setTask(li, true); caretAt(line, 0); return; }
        const x = first ? tailOf(line, n) : make();
        for (let y = line.nextSibling; y; y = y.nextSibling) rest.push(y);
        const li = S.makeItem(x, ...rest);
        up.after(li);
        if (!first) line.remove();
        if (task) S.setTask(li, true);
        caretAt(first && !blank(x) ? setTag(x, line.tagName.toLowerCase()) : x, 0);
        return;
      }
    } else if (blank(line) && up.tagName === 'BLOCKQUOTE') { S.lift(up, [line]); caretAt(line, 0); return; }
    else if (blank(line) && up.classList.contains('callout-body') && !line.nextElementSibling) {
      const x = line.previousElementSibling ? line : make();
      up.closest('.callout').after(x); caretAt(x, 0);
      return;
    }
    if (!n && !blank(line)) { addAfter(line, true); caretAt(line, 0); return; }
    const x = tailOf(line, n);
    line.after(x);
    caretAt(blank(x) ? x : setTag(x, line.tagName.toLowerCase()), 0);
  }
  // A new line of code begins like the one before it. A third Enter at the end leaves the block.
  function codeEnter(code, n) {
    const t = code.textContent, before = t.slice(0, n);
    if (n === t.length && /\n[ \t]*\n[ \t]*$/.test(before)) { putCode(code, t.replace(/(?:\n[ \t]*){2}$/, '')); addAfter(boxOf(code)); return; }
    typeCode(code, n, '\n' + /^[ \t]*/.exec(before.slice(before.lastIndexOf('\n') + 1))[0]);
  }
  // To the cell below. In the last row: a new one, or, if nothing was written in it, out of the table.
  function cellEnter(cell) {
    const t = tableOf(cell), { r, c } = T.spotIn(cell), trs = T.rowsOf(t), end = r === trs.length - 1;
    if (!end) { caretAt(T.cellAt(t, r + 1, c), Infinity); return; }
    if (!r || ![...trs[r].children].every(blank)) { alter('rowBelow'); return; }
    if (r > 1) trs[r].remove();
    below(t);
  }
  // Into the empty paragraph after a block, or a new one.
  function below(el) { const x = el.nextElementSibling; if (isPara(x) && blank(x)) caretAt(x, 0); else addAfter(el); }
  function nextCell(back) {
    const line = lineNow(), all = T.cellsOf(tableOf(line)), x = all[all.indexOf(line) + (back ? -1 : 1)];
    if (x) { sync(); caretAt(x, Infinity); reveal(); } else if (!back) act(() => { alter('rowBelow'); caretAt(lineNow().parentNode.firstElementChild, 0); });
  }
  // A change to the table's rows or columns, those of the cells selected (vtable.js).
  // `on`: this table and these rows and columns {t, b, to}, wherever the caret is.
  function alter(what, on) {
    const line = lineNow() || lineOf((range() || {}).endContainer), t = on ? on.t : line && tableOf(line);
    if (!t) return;
    const b = on ? on.b : cellsNow() || T.box(line, line), at = T.alter(t, what, b, on && on.to);
    if (at === undefined) return;
    if (!at) { const p = make(); t.replaceWith(p); caretAt(p, 0); return; }
    touch(t);
    const n = b.R - b.r, m = b.C - b.c, a = T.cellAt(t, at.r, at.c), z = /^(?:row(?:Up|Down)|col(?:Left|Right)|align)/.test(what) && (n || m) && T.cellAt(t, at.r + n, at.c + m);
    if (z) select(locate(a, 0), endOf(z)); else caretAt(a, Infinity);
  }
  function putCode(code, t) { code.textContent = t; S.codeEnd(code); }
  function typeCode(code, n, s) {
    const [c, k] = locate(code, n);
    if (isText(c)) c.insertData(k, s); else c.insertBefore(D.createTextNode(s), c.childNodes[k] || null);
    S.codeEnd(code); caretAt(code, n + s.length);
  }
  function lineBreak() {
    if (picked()) return;
    const l = lineNow();
    if (l && kind(l) === 'cell') { h.refused('A table cell can only hold one line in Markdown.'); return; }
    if (l && kind(l) === 'text' && l.tagName !== 'P') { split(); return; }               // (a heading is one line)
    const p = here();
    if (!p) return;
    const { line, n } = p;
    if (kind(line) === 'code') { typeCode(line, n, '\n'); return; }
    if (kind(line) === 'title') { split(); return; }
    range().insertNode(D.createElement('br'));
    if (len(line) === n + 1) line.append(D.createElement('br'));                         // the new line is there, though empty
    line.normalize();
    caretAt(line, n + 1);
  }
  // Text at the caret (what was selected is gone). Blank lines start new paragraphs, line ends new lines.
  function insert(s) {
    if (picked()) addAfter(picked());
    const p = here();
    if (!p) return;
    s = s.replace(/\r\n?/g, '\n').replaceAll(HOLDER, '');
    if (kind(p.line) === 'code') { typeCode(p.line, p.n, s); return; }
    if (kind(p.line) === 'title' || kind(p.line) === 'cell') s = s.replace(/^\s*\n\s*|\s*\n\s*$/g, '').replace(/\s*\n\s*/g, ' ');
    s.replace(/^\n+|\n+$/g, '').split(/\n[ \t]*\n\s*/).forEach((para, k) => {
      if (k) split();
      para.split('\n').forEach((t, j) => { if (j) lineBreak(); if (t) put(t); });
    });
  }
  // The web addresses in a text made links: what to put on the page for it. (One alone may have brackets in it.)
  const ADDRESS = /(^|[\s(])((?:https?:\/\/|www\.)[^\s<>()"'|\\]*[^\s<>()"'|\\.,:;!?\]*_~&])(?=[.,:;!?)]*(?:\s|$))/gi;
  function linked(t) {
    const out = [], to = s => { const a = D.createElement('a'); setHref(a, /^www/i.test(s) ? 'https://' + s : s); a.append(s); return a; };
    if (/^https?:\/\/[^\s<>]+$/i.test(t)) return [to(t)];
    let k = 0;
    for (const m of t.matchAll(ADDRESS)) { if (!SITE.test(m[2])) continue; const i = m.index + m[1].length; out.push(t.slice(k, i), to(m[2])); k = i + m[2].length; }
    return [...out, t.slice(k)].filter(Boolean).map(x => (typeof x === 'string' ? D.createTextNode(x) : x));
  }
  // One line of text at the caret, in the marks it stands in.
  function put(t) {
    const r = range(), line = r && lineOf(r.startContainer);
    if (!line) return;
    const nodes = /https?:|www\./i.test(t) && kind(line) !== 'code' && !markOf(r.startContainer, ['CODE', 'A']) ? linked(t) : [];
    if (nodes.some(isEl)) {
      const n = measure(line, r.startContainer, r.startOffset), z = nodes[nodes.length - 1], f = D.createDocumentFragment();
      f.append(...nodes);
      if (blank(line) && !held) line.replaceChildren(f); else r.insertNode(f);
      if (isEl(z)) behind(z); else { line.normalize(); caretAt(line, n + t.length); }
      return;
    }
    if (kind(line) !== 'code' && blank(line) && !held) { line.replaceChildren(D.createTextNode(t)); caretAt(line, t.length); return; }
    const n = measure(line, r.startContainer, r.startOffset);
    r.insertNode(D.createTextNode(t)); line.normalize(); caretAt(line, n + t.length);
  }
  // Markdown at the caret: its blocks among the ones here, its first and last paragraph one with the text around.
  function insertMd(md) {
    md = md.replaceAll(HOLDER, '');
    if (/^ {0,3}\[\^[^\]\s]+\]:/m.test(md)) {                                       // (with the text of its footnotes)
      const { md: rest, add } = takeNotes(md);
      if (add.length) {
        newStep(); pre = caret();
        addNotes(add, pre);
        joined = true;
        try { insertMd(rest); } finally { joined = false; }
        if (!add.every(x => refsTo(x.id.toLowerCase()).length)) undo();
        return;
      }
      md = rest;
    }
    // (this page's footnotes can be pointed to)
    const has = Object.keys(doc.defs.notes).filter(id => md.toLowerCase().includes(`[^${id.toLowerCase()}]`) && !md.toLowerCase().includes(`[^${id.toLowerCase()}]:`));
    const parsed = MD.parse(has.map(id => `[^${id}]: x\n\n`).join('') + md, { ...o, edit: true }), els = parsed.blocks.filter(b => !b.hidden).map(b => draw(b, parsed.defs).el);
    if (!els.length) return;
    act(() => {
      if (picked()) addAfter(picked());
      if (!range()) { root.focus({ preventScroll: true }); if (spot) putCaret(spot); if (!range()) select(endOf(unitsIn(kids().pop()).pop())); }
      const p = here();
      if (!p) return;
      const { line, n } = p;
      if (kind(line) === 'cell') { insertInCell(line, n, els); return; }
      if (kind(line) === 'title') { insertInTitle(line, n, els); return; }
      if (kind(line) === 'code') {                                                // (pictures go below it)
        if (els.every(x => x.tagName === 'P' && !x.textContent.trim() && x.querySelector('img'))) { boxOf(line).after(...els); caretAt(els[els.length - 1], Infinity); } else insert(md);
        return;
      }
      if (els.length === 1 && isPara(els[0]) && els[0].tagName === 'P') { putIn(line, n, [...els[0].childNodes]); return; }
      const rest = n < size(line) ? tailOf(line, n) : null, li = line.parentNode.tagName === 'LI' ? line.parentNode : null;
      if (!blank(line) && isPara(els[0]) && els[0].tagName === 'P') { S.trimBreak(line); line.append(...els.shift().childNodes); if (line.tagName !== 'P') S.oneLine(line); tidy(line); }
      let end = line, shut = false;                                                // shut: nothing to type on in at its end
      if (els.length) {
        const z = els[els.length - 1], u = isFixed(z) ? z : unitsIn2(z).pop();
        shut = isFixed(u) || kind(u) === 'cell'; end = shut ? z : u;
        if (li && els.length === 1 && S.isList(z) && !isFixed(z) && z.tagName === li.parentNode.tagName) {      // items among the items
          li.after(...z.children);
          if (blank(line) && li.children.length === 1) li.remove();
          li.parentNode?.classList.toggle('tasks', !!li.parentNode.querySelector(':scope > .task'));
        } else { boxOf(line).after(...els); if (blank(line)) S.drop(line, null); }
      }
      const k = shut ? 0 : size(end);
      if (rest && !blank(rest)) {
        if (!shut && kind(end) === 'text') { S.trimBreak(end); end.append(...rest.childNodes); if (end.tagName !== 'P') S.oneLine(end); tidy(end); }
        else (shut ? end : boxOf(end)).after(rest);
      }
      if (shut) { const x = end.nextElementSibling; if (isPara(x)) caretAt(x, 0); else addAfter(end); } else caretAt(end, k);
    });
  }
  // Blocks pasted into a table: a table's cells go into the cells from here on, anything else into this one.
  function insertInCell(cell, n, els) {
    const [x] = els, t = tableOf(cell), { r, c } = T.spotIn(cell);
    if (els.length === 1 && x.matches('.table-wrap') && !isFixed(x)) {
      const at = T.fill(t, r, c, [...x.querySelectorAll('tr')].map(row => [...row.children].map(y => [...y.childNodes])));
      touch(t); caretAt(T.cellAt(t, at.r, at.c), Infinity);
      return;
    }
    const nodes = oneLine(els);
    if (!nodes.length) { h.refused('A table cell can only hold text, links and pictures.'); return; }
    putIn(cell, n, nodes);
  }
  const holdsImg = x => x.nodeName === 'IMG' || (isEl(x) && !!x.querySelector('img'));
  // … into a callout's title: its text there, and pictures below it.
  function insertInTitle(title, n, els) {
    const nodes = oneLine(els), pics = nodes.filter(holdsImg), words = nodes.filter(x => !pics.includes(x)), says = words.some(x => x.textContent.trim());
    if (!says && !pics.length) { h.refused('The title of a callout can only hold text and links.'); return; }
    if (says) putIn(title, n, words);
    if (!pics.length) return;
    const x = D.createElement('p'), body = title.closest('.callout').querySelector('.callout-body'), first = body.firstElementChild;
    x.append(...pics);
    if (first && isPara(first) && blank(first)) first.replaceWith(x); else body.prepend(x);
    if (!says) caretAt(x, Infinity);
  }
  // What blocks say, as one line.
  function oneLine(els) {
    const nodes = [];
    for (const u of els.flatMap(el => (isFixed(el) ? [] : unitsIn2(el)))) if (!isFixed(u)) { S.trimBreak(u); nodes.push(...(nodes.length ? [' '] : []), ...(kind(u) === 'code' ? [u.textContent.replace(/\s*\n\s*/g, ' ')] : u.childNodes)); }
    return nodes.map(y => (typeof y === 'string' ? D.createTextNode(y) : y));
  }
  // Inline elements at the caret (place n of its line), as the link or the code it is in can hold them: no links in
  // a link, and only text in code and in a link to a page, with pictures behind it.
  function putIn(line, n, nodes) {
    const box = markOf(range().startContainer, ['A', 'CODE']);
    if (!box) { putNodes(line, n, nodes); return; }
    if (box.tagName === 'A') {                                                    // (at its start or end: beside it)
      const from = measure(line, box, 0), side = n <= from ? 'before' : n >= from + len(box) ? 'after' : '';
      if (side) {
        while (nodes.length && nodes[nodes.length - 1].nodeName === 'BR') nodes.pop();
        const last = nodes[nodes.length - 1];
        if (!last) return;
        box[side](...nodes);
        if (isEl(last) && last.tagName !== 'IMG') { behind(last); return; }
        caretAt(line, measure(line, last, 0) + len(last)); tidy(line);
        return;
      }
    }
    if (box.tagName === 'A' && box.dataset.wl == null) {
      const plainer = x => { if (!isEl(x)) return [x]; if (x.matches('.fnref')) return []; for (const y of x.querySelectorAll('.fnref')) y.remove(); for (const a of x.querySelectorAll('a')) unwrap(a); return x.tagName === 'A' ? [...x.childNodes] : [x]; };
      putNodes(line, n, nodes.flatMap(plainer));
      return;
    }
    const pics = nodes.filter(holdsImg), t = nodes.filter(x => !pics.includes(x)).map(x => (x.nodeName === 'BR' ? ' ' : x.textContent)).join('').replace(/\n/g, ' ');
    if (t) { range().insertNode(D.createTextNode(t)); line.normalize(); caretAt(line, n + t.length); }
    if (pics.length) { box.after(...pics); tidy(line); caretAt(line, measure(line, pics[pics.length - 1], 0) + 1); }
  }
  // The lines in blocks that are not on the page yet.
  function unitsIn2(el) { root.append(el); try { return unitsIn(el); } finally { el.remove(); } }
  // Inline elements at place n of a line; the caret goes behind them.
  function putNodes(line, n, nodes) {
    while (nodes.length && nodes[nodes.length - 1].nodeName === 'BR') nodes.pop();
    if (!nodes.length) return;
    const last = nodes[nodes.length - 1], add = nodes.reduce((s, x) => s + len(x), 0);
    if (line.tagName !== 'P') for (const x of nodes) if (x.nodeName === 'BR') x.replaceWith(' ');
    if (blank(line)) line.replaceChildren(...nodes);
    else { const f = D.createDocumentFragment(); f.append(...nodes); const r = span(locate(line, n), locate(line, n)); r.insertNode(f); }
    if (isEl(last) && last.tagName !== 'IMG') { behind(last); return; }
    tidy(line); caretAt(line, n + add);
  }
  // The caret behind an element, where what is typed doesn't belong to it.
  function behind(x) { const t = D.createTextNode(HOLDER); x.after(t); select([t, 1]); held = true; }

  /* ---------- Marks ---------- */
  const markOf = (n, tags) => { for (n = isEl(n) ? n : n.parentNode; n && n !== root; n = n.parentNode) if (tags.includes(n.tagName)) return n; return null; };
  const toPage = n => { const a = markOf(n, ['A']); return !!a && a.dataset.wl != null; };
  // `box` parted so that only `node` is left in it.
  function isolate(box, node) {
    for (const back of [true, false]) {
      let n = node, extra = null;
      while (n !== box) {
        const p = n.parentNode, more = [];
        for (let x = back ? n.previousSibling : n.nextSibling; x; x = back ? x.previousSibling : x.nextSibling) more.push(x);
        if (back) more.reverse();
        if (extra || more.length) {
          const c = p.cloneNode(false);
          if (back) { c.append(...more); if (extra) c.append(extra); } else { if (extra) c.append(extra); c.append(...more); }
          extra = c;
        }
        n = p;
      }
      if (extra) { if (back) box.before(extra); else box.after(extra); }
    }
  }
  const unwrap = el => el.replaceWith(...el.childNodes);
  // Neighbours with the same mark made one.
  function merge(el) {
    for (const x of [...el.querySelectorAll('strong,b,em,i,del,s,strike,mark,code')]) {
      const p = x.previousSibling;
      if (isEl(p) && p.tagName === x.tagName) { p.append(...x.childNodes); x.remove(); }
    }
    return tidy(el);
  }
  // The pieces of a range that can carry a mark, by line: texts (cut at the range's ends) and pictures.
  function pieces(r) {
    const out = new Map(), some = cellsNow(r);
    if (!some && isText(r.endContainer) && r.endOffset < r.endContainer.length) { const n = r.endContainer, e = r.endOffset, s = [r.startContainer, r.startOffset]; n.splitText(e); r.setStart(...s); r.setEnd(n, e); }
    if (!some && isText(r.startContainer) && r.startOffset) {
      const whole = r.endContainer === r.startContainer, n = r.startContainer.splitText(r.startOffset), z = whole ? [n, n.length] : [r.endContainer, r.endOffset];
      r.setStart(n, 0); r.setEnd(...z);
    }
    for (const el of linesIn(r)) {
      if (kind(el) === 'code') continue;
      const list = [], w = D.createTreeWalker(el, 5);                         // elements and texts
      while (w.nextNode()) {
        const n = w.currentNode;
        if (!(isText(n) ? n.data : n.tagName === 'IMG') || !n.parentNode.isContentEditable) continue;
        const q = D.createRange();
        if (isText(n)) q.selectNodeContents(n); else q.selectNode(n);
        if (some || r.compareBoundaryPoints(Range.START_TO_START, q) <= 0 && r.compareBoundaryPoints(Range.END_TO_END, q) >= 0) list.push(n);
      }
      if (list.length) out.set(el, list);
    }
    return out;
  }
  // The mark put around these pieces of line `el`, as few and as far out as they allow: `**one *two***`.
  function wrap(el, list, tag) {
    const all = new Set(list), leaves = n => (n.childNodes.length ? [...n.childNodes].flatMap(leaves) : [n]);
    const tops = [];
    for (let n of list) {
      const code = tag !== 'code' && markOf(n, MARKS.code);
      if (code && !leaves(code).every(x => all.has(x))) { isolate(code, n); n = code; }     // (a mark goes around code)
      // (code stands in a link: around it, the address would be text)
      while (n.parentNode !== el && !(tag === 'code' && n.parentNode.tagName === 'A') && leaves(n.parentNode).every(x => all.has(x) || (isText(x) && !x.data))) n = n.parentNode;
      if (!tops.includes(n)) tops.push(n);
    }
    let box = null;
    for (const n of tops) {
      if (!box || box.nextSibling !== n) { box = D.createElement(tag); n.before(box); }
      box.append(n);
    }
  }
  function unmark(n, tags) { for (let m; (m = markOf(n, tags));) { isolate(m, n); unwrap(m); } }
  function toggle(name) {
    const r = range(), tags = MARKS[name], tag = tags[0].toLowerCase();
    if (!r || picked()) return;
    if (r.collapsed) { toggleHere(tags, tag); return; }
    if (kind(lineOf(r.startContainer) || root.firstElementChild) === 'code' && !crosses(r)) return;
    act(() => {
      const c = caret(), by = pieces(r), all = [...by.values()].flat();
      const codes = n => isText(n) && !toPage(n), words = all.filter(n => (name === 'code' ? codes(n) : isText(n)) && n.data.trim()), off = words.length > 0 && words.every(n => markOf(n, tags));
      if (name === 'code' && all.length && !all.some(codes)) { h.refused(all.some(isText) ? 'The text of a link to a page can’t be code.' : 'A picture can’t be code.'); return; }
      for (const [el, list] of by) {
        const put = name === 'code' ? list.filter(codes) : list;
        for (const n of put) unmark(n, name === 'code' && !off ? Object.values(MARKS).flat() : tags);
        if (!off) wrap(el, put, tag);
        merge(el);
      }
      putCaret(c);
    });
  }
  // Nothing selected: what is typed next has the mark, or no longer has it. The caret stands beside a
  // character that isn't there (HOLDER), in the mark or after it, so any keyboard types in the right place.
  function toggleHere(tags, tag) {
    const r = range(), el = lineOf(r.startContainer);
    if (!el || kind(el) === 'code') return;
    quiet(() => {
      const hold = D.createTextNode(HOLDER), m = markOf(r.startContainer, tags);
      if (blank(el)) S.trimBreak(el);
      if (!m) { const x = D.createElement(tag); x.append(hold); r.insertNode(x); }
      else {
        const rest = span([r.startContainer, r.startOffset], [m, m.childNodes.length]).extractContents();
        m.after(hold);
        if (rest.textContent.replaceAll(HOLDER, '')) { const x = m.cloneNode(false); x.append(rest); hold.after(x); }
        if (!m.textContent.replaceAll(HOLDER, '')) m.remove();
      }
      select([hold, 1]);
    });
    held = true;
    tell();
  }
  let held = false;                             // there may be HOLDERs on the page
  // The caret went elsewhere: the ones it left are taken out again.
  function letGo(all) {
    if (!held || composing) return;
    const r = range(), here = !all && r ? r.startContainer : null, w = D.createTreeWalker(root, 4), out = [];
    held = false;
    while (w.nextNode()) if (w.currentNode.data.includes(HOLDER)) { if (w.currentNode === here) held = true; else out.push(w.currentNode); }
    if (!out.length) return;
    quiet(() => {
      const c = caret();
      for (const n of out) {
        const el = lineOf(n);
        n.data = n.data.replaceAll(HOLDER, '');
        if (el && kind(el) !== 'code') { for (let p = n.parentNode; p !== el && !p.textContent && !p.querySelector('br,img'); ) { const q = p.parentNode; p.remove(); p = q; } if (blank(el) && !el.querySelector('br')) el.append(D.createElement('br')); }
      }
      if (r && here === null) putCaret(c);
    });
  }

  /* ---------- Pictures ---------- */
  // The picture that is all that is selected; `near`: or that the caret stands beside.
  function picture(near) {
    const r = range(), line = r && lineOf(r.startContainer);
    if (!line || kind(line) === 'code' || line !== lineOf(r.endContainer)) return null;
    const a = measure(line, r.startContainer, r.startOffset), z = r.collapsed ? a : measure(line, r.endContainer, r.endOffset);
    if (r.collapsed ? !near : z !== a + 1) return null;
    return [...line.querySelectorAll('img')].find(x => { const n = measure(line, x, 0); return n === a || (r.collapsed && n === a - 1); }) || null;
  }
  function pickPicture(im) { const p = im.parentNode, k = [...p.childNodes].indexOf(im); select([p, k], [p, k + 1]); }
  const srcOf = im => im.dataset.dropped ?? (im.dataset.img != null ? 'img:' + im.dataset.img : im.dataset.rel ?? im.dataset.remote ?? im.getAttribute('src') ?? '');
  const altOf = im => im.dataset.alt ?? im.alt;
  // Another description or address for a picture, or without it. Its title, size and link stay.
  function setPicture(im, v) {
    const line = root.contains(im) && lineOf(im);
    if (!line) return false;
    act(() => {
      const n = measure(line, im, 0);
      if (v.remove) { const a = markOf(im, ['A']); (a && [...a.childNodes].every(x => x === im || !(x.data ?? 'x')) ? a : im).remove(); tidy(line); caretAt(line, n); return; }
      const src = (v.src ?? srcOf(im)).trim().replace(/[<>\\]/g, '\\$&'), made = src && elements(MD.parse(`![x](<${src}>)`, { ...o, edit: true }).html)[0], x = made && made.querySelector('img');
      if (!x) { h.refused('That is no address of a picture.'); return; }
      const y = D.importNode(x, true);
      y.alt = (v.alt ?? altOf(im)).replace(/\s+/g, ' ').trim();
      // (one with a size is written ![[picture|description|size]])
      if (im.hasAttribute('width') && /[|[\]]/.test(y.alt)) { y.alt = y.alt.replace(/\|/g, '/').replace(/\[/g, '(').replace(/\]/g, ')'); h.refused('The description of a picture with a set size can’t have | or [ ] in it. They were replaced.'); }
      for (const k of ['title', 'width', 'height']) if (im.hasAttribute(k)) y.setAttribute(k, im.getAttribute(k));
      im.replaceWith(y); h.decorate(line); pickPicture(y);
    });
    return true;
  }

  /* ---------- Links ---------- */
  function linkHere() {
    const r = range();
    if (!r) return null;
    if (!r.collapsed && isText(r.startContainer) && r.startOffset === r.startContainer.length) {        // (from the very end of what stands before it)
      const line = lineOf(r.startContainer), w = D.createTreeWalker(line || root, 4); w.currentNode = r.startContainer;
      const n = w.nextNode(), a = n && markOf(n, ['A']);
      if (a && a.contains(r.endContainer)) return a;
    }
    return markOf(r.startContainer, ['A']) || (isText(r.startContainer) && r.collapsed && r.startOffset === r.startContainer.length && isEl(r.startContainer.nextSibling) && r.startContainer.nextSibling.tagName === 'A' ? r.startContainer.nextSibling : null);
  }
  const hrefOf = a => (a.dataset.wl != null ? `[[${a.dataset.wl}${a.dataset.wh ? '#' + a.dataset.wh : ''}]]` : a.dataset.dropped ?? a.getAttribute('href') ?? '');
  function setHref(a, href) {
    const w = /^\[\[([^[\]|\n]+)\]\]$/.exec(href), to = w && MD.wikiTarget(w[1], o.wiki);
    for (const k of ['data-wl', 'data-wh', 'data-dropped', 'title', 'class', 'target', 'rel']) a.removeAttribute(k);
    if (to) { a.className = 'wikilink'; a.setAttribute('href', '#'); a.dataset.wl = to.title; if (to.head) a.dataset.wh = to.head; return; }
    const safe = MD.safeUrl(href);
    a.setAttribute('href', safe);
    if (safe !== href) a.dataset.dropped = href;
  }
  // An address as people type it: a site without https://, a mail address without mailto:. (`guide.md` is a file here.)
  const FILES = /^(?:md|markdown|mdx?|txt|html?|xhtml|php|aspx?|pdf|docx?|odt|rtf|xlsx?|ods|csv|tsv|pptx?|odp|png|jpe?g|gif|svg|webp|avif|bmp|ico|tiff?|mp[34]|mov|webm|wav|ogg|zip|gz|tar|rar|jar|exe|dmg|json|xml|ya?ml|toml|ini|cfg|conf|env|log|sql|db|js|mjs|cjs|tsx?|jsx|css|scss|less|py|rb|go|rs|java|kt|c|cc|cpp|h|hpp|cs|swift|sh|bat|ps1|lua|vue|lock|tex|bib|epub|ipynb|patch|diff)$/i;
  const address = s => {
    s = s.trim();
    if (/^[\w.+-]+@[\w-]+(\.[\w-]+)+$/.test(s)) return 'mailto:' + s;
    const m = /^(?:[a-z0-9-]+\.)+([a-z]{2,})(?::\d+)?(?=[/?#]|$)/i.exec(s);
    return /^www\./i.test(s) || (m && !FILES.test(m[1])) ? 'https://' + s : s;
  };
  async function link() {                       // (the page around asks for the text and the address)
    sync(); snug();
    const r = range();
    if (!r || picked()) return;
    const a = linkHere(), el = lineOf(r.startContainer);
    if (!el || kind(el) === 'code' || crosses(r)) { h.refused('Select text in one paragraph to make it a link.'); return; }
    const c = caret(), before = text, sel = a ? a.textContent : r.toString();
    const v = await h.askLink({ text: sel, href: a ? hrefOf(a) : /^(https?:\/\/|www\.)\S+$/.test(sel.trim()) ? sel.trim() : '', has: !!a, image: !!(a || r.cloneContents()).querySelector('img') });
    root.focus({ preventScroll: true });
    if (text !== before) return;                // changed meanwhile, elsewhere
    putCaret(c);
    if (!v) return;
    const im = picture();
    act(() => { setLink(v); if (im && im.isConnected) pickPicture(im); });
  }
  // Three clicks select a paragraph up to the start of what follows it: then only the paragraph.
  function snug() {
    const r = range(), line = r && !r.collapsed && crosses(r) ? lineOf(r.startContainer) : null, z = line && spotOf(r.endContainer, r.endOffset, true);
    if (z && !cellsNow(r) && (z.u === line || (!z.n && beside(line, 1) === z.u))) select([r.startContainer, r.startOffset], endOf(line));
  }
  function linkOver(r, href) {
    let box = null;
    for (const [b, list] of pieces(r)) {
      for (const x of list) { const old = markOf(x, ['A']); if (old) { isolate(old, x); unwrap(old); } }
      box = D.createElement('a'); setHref(box, href);
      const a = list[0], z = list[list.length - 1], whole = D.createRange();                    // (texts and pictures)
      if (isText(a)) whole.setStart(a, 0); else whole.setStartBefore(a);
      if (isText(z)) whole.setEnd(z, z.length); else whole.setEndAfter(z);
      const code = markOf(whole.startContainer, MARKS.code);
      if (code && code.contains(whole.endContainer)) { isolate(code, list[0]); code.replaceWith(box); box.append(code); }
      else { box.append(whole.extractContents()); whole.insertNode(box); }
      tidy(b);
    }
    return box;
  }
  function setLink(v) {
    const a = linkHere();
    if (v.remove) { if (a) { const el = lineOf(a), c = caret(); unwrap(a); tidy(el); putCaret(c); } return; }
    const href = address(v.href || '');
    if (!href) return;
    const show = (v.text || '').trim() || href;
    if (a) {
      const title = a.dataset.wl == null && a.getAttribute('title');           // (a link to a page shows a hint of ours)
      if (href !== hrefOf(a)) { setHref(a, href); if (title && a.dataset.wl == null) a.title = title; }
      if (a.textContent !== show && !(a.querySelector('img') && !(v.text || '').trim())) a.replaceChildren(show);
      behind(a);
      return;
    }
    const r = range(), el = lineOf(r.startContainer);
    let made = null;
    if (!r.collapsed && r.toString() === v.text) {                            // the text keeps its marks
      made = linkOver(r, href);
    } else {
      if (!r.collapsed) r.deleteContents();
      const x = made = D.createElement('a'); setHref(x, href); x.append(show);
      if (blank(el)) el.replaceChildren(x); else range().insertNode(x);
      tidy(el);
    }
    if (made && made.isConnected) behind(made);
  }

  /* ---------- Lists, quotes, callouts, code ---------- */
  // The selection in these lines, to put back in the ones that took their place.
  function keepIn(r, lines) {
    const i = lines.indexOf(lineOf(r.startContainer)), j = lines.indexOf(lineOf(r.endContainer)), one = r.collapsed;
    const n = i < 0 ? 0 : measure(lines[i], r.startContainer, r.startOffset), m = j < 0 ? Infinity : measure(lines[j], r.endContainer, r.endOffset);
    return now => { const a = now[Math.max(0, i)], z = one ? a : now[j < 0 ? now.length - 1 : j]; select(locate(a, n), locate(z, one ? n : m)); };
  }
  // `adding`: what is asked for is put in (`/quote`, `> ` typed), never taken away again as the buttons do.
  let adding = false;
  function setLists(name, arg) {
    const r = range(), lines = r ? linesIn(r).filter(l => kind(l) === 'text') : [];
    if (!lines.length) return;
    const keep = keepIn(r, lines), tag = name === 'ol' ? 'ol' : 'ul', task = name === 'task', lis = [...new Set(lines.map(itemOf).filter(Boolean))];
    // (a numbered list can hold tasks too)
    const is = li => li.classList.contains('task') === task && (task || li.parentNode.tagName.toLowerCase() === tag);
    if (adding && lines.length === 1 && lis.length && S.firstIn(lis[0]) !== lines[0]) {                  // a list in the item
      lines[0] = setTag(lines[0], 'p'); S.toList(lines, tag, task, name === 'ol' ? arg : undefined);
      if (task && arg) S.setTask(itemOf(lines[0]), true, true);
    } else if (lines.every(itemOf) && lis.every(is)) { if (!adding) for (const li of lis) S.unlist(li); }
    else {
      if (!task) for (const list of new Set(lis.map(li => li.parentNode))) if (list.tagName.toLowerCase() !== tag) S.fuse(S.setList(list, tag));
      for (const li of lis) S.setTask(li, task);
      for (let i = 0; i < lines.length; i++) if (!itemOf(lines[i])) lines[i] = setTag(lines[i], 'p');
      for (let i = 0, j; i < lines.length; i = j) {
        for (j = i + 1; j < lines.length && lines[j - 1].nextElementSibling === lines[j]; j++);
        if (!itemOf(lines[i])) S.toList(lines.slice(i, j), tag, task, name === 'ol' ? arg : undefined);
      }
      if (task && arg) S.setTask(itemOf(lines[0]), true, true);
    }
    keep(lines);
  }
  // What is picked from a list of what a line can be: it is that afterwards, whatever it was. Text is in no list or quote;
  // a heading or a quote is in no list.
  function turnInto(name) {
    const lines = () => { const r = range(); return r ? linesIn(r).filter(l => kind(l) === 'text') : []; };
    let ls = lines();
    if (!ls.length) { if (name === 'p') setBlock('p', { exact: true }); return; }          // (code)
    if (/^(?:ul|ol|task)$/.test(name)) {
      const is = l => { const li = itemOf(l); return li && (li.classList.contains('task') ? 'task' : li.parentNode.tagName.toLowerCase()) === name; };
      if (!ls.every(is)) setLists(name);
      return;
    }
    const lis = new Set(ls.map(itemOf).filter(Boolean));
    if (lis.size) { const keep = keepIn(range(), ls); for (const li of lis) if (li.isConnected) S.unlist(li); keep(ls); }
    const quoteOf = l => { const q = l.closest('blockquote'); return q && root.contains(q) ? q : null; };
    if (name === 'p') while (ls.some(quoteOf)) {
      const keep = keepIn(range(), ls);
      for (const q of new Set(ls.map(quoteOf).filter(Boolean))) S.lift(q, [...q.children].filter(x => ls.some(l => x.contains(l))));
      keep(ls);
    }
    setBlock(name === 'quote' ? 'p' : name, { exact: true });
    ls = lines();
    if (name === 'quote' && !ls.every(quoteOf)) setQuote();
  }
  // The blocks the selection reaches, in the innermost box that holds all of it.
  function blocksIn(r, lines) {
    if (lines.length === 1 && kind(lines[0]) === 'text') return lines;
    let box = r.commonAncestorContainer;
    if (!isEl(box)) box = box.parentNode;
    if (box !== root) box = box.closest('li,blockquote,.callout-body') || root;
    if (!root.contains(box)) box = root;
    const child = n => { while (n.parentNode !== box) n = n.parentNode; return n; }, all = [...box.children];
    return all.slice(all.indexOf(child(lines[0])), all.indexOf(child(lines[lines.length - 1])) + 1).filter(x => x.tagName !== 'INPUT');
  }
  function setQuote() {
    const r = range(), lines = r ? linesIn(r) : [];
    if (!lines.length) return;
    const c = marker(), quoteOf = l => { const q = l.closest('blockquote'); return q && root.contains(q) ? q : null; };
    if (!adding && lines.every(quoteOf)) for (const q of new Set(lines.map(quoteOf))) S.lift(q, [...q.children].filter(x => lines.some(l => x.contains(l))));
    else S.quote(blocksIn(r, lines));
    c();
  }
  function setCallout(type) {
    const r = range(), lines = r ? linesIn(r) : [];
    if (!lines.length) return;
    const line = lines[0], old = !adding && line.closest('.callout');
    if (old && root.contains(old)) { S.setType(old, type); return; }
    const c = S.makeCallout(type), body = c.querySelector('.callout-body'), q = line.parentNode, back = marker();
    if (q.tagName === 'BLOCKQUOTE' && S.firstIn(q) === line) { body.replaceChildren(...q.childNodes); q.replaceWith(c); }
    else { const b = blocksIn(r, lines); b[0].before(c); body.replaceChildren(...b); }
    back();
  }
  // The callout the selection begins in is one no more; what it says stays.
  function noCallout() {
    const r = range(), line = r && lineOf(r.startContainer), c = line && line.closest('.callout');
    if (c && root.contains(c)) endCallout(c);
  }
  function endCallout(c) {
    const back = marker(), out = S.unwrapCallout(c);
    if (!back()) caretAt(S.firstIn(out[0]) || out[0], 0);
  }
  // What a line says, without its marks.
  // (A line break is followed by the end of its line in the source, which isn't shown.)
  const plainOf = n => (isText(n) ? (n.previousSibling && n.previousSibling.nodeName === 'BR' ? n.data.replace(/^\n/, '') : n.data).replaceAll(HOLDER, '') : n.nodeName === 'BR' ? '\n' : isFixed(n) ? '' : [...n.childNodes].map(plainOf).join(''));
  function setCode(info = '') {
    const r = range(), lines = r ? linesIn(r) : [];
    if (!lines.length) return;
    if (kind(lines[0]) === 'code') { textOfCode(lines[0]); return; }
    const from = lines.filter(l => kind(l) === 'text');
    if (!from.length) return;
    const say = l => (blank(l) ? '' : plainOf(l).replace(/\n$/, '')), at0 = r.collapsed ? plainOf(span([from[0], 0], [r.startContainer, r.startOffset]).cloneContents()).length : Infinity;
    // Lines with something else between them (a table, a diagram) make a block each: everything stays in its place.
    const runs = [];
    from.forEach((l, k) => { if (k && beside(from[k - 1], 1) === l) runs[runs.length - 1].push(l); else runs.push([l]); });
    let code = null;
    for (const ls of runs) {
      const box = S.makeCode(info, ls.map(say).join('\n'));
      code = box.querySelector('code');
      ls[0].replaceWith(box);
      for (const l of ls.slice(1)) S.drop(l, code);
      stale.add(code);
    }
    caretAt(code, Math.min(at0, size(code)));
  }
  function textOfCode(code) {
    const r = range(), t = code.textContent, n = lineOf(r.startContainer) === code ? measure(code, r.startContainer, r.startOffset) : 0, parts = [];
    let to = null, from = 0;
    for (const m of [...t.matchAll(/\n[ \t]*\n|$/g)]) {
      if (m.index < from) continue;
      const p = D.createElement('p');
      t.slice(from, m.index).split('\n').forEach((l, k) => p.append(...(k ? [D.createElement('br')] : []), l));
      parts.push(tidy(p));
      if (n >= from) to = [p, Math.min(n, m.index) - from];
      from = m.index + m[0].length;
    }
    boxOf(code).replaceWith(...parts);
    caretAt(...to);
  }
  function setInfo(box, info) {                   // where the diagram is, if it becomes one
    info = info.replace(/[`\n]/g, '').trim();
    if ((box.dataset.info || '') === info || !box.isConnected) return;
    const a = pointOf(box.querySelector('code'), 0);      // (a diagram gets the same place)
    let to = null;
    act(() => {
      const code = box.querySelector('code');
      box.dataset.info = info; if (info) box.removeAttribute('data-indented');
      const b = MD.parse(markdown([box]), { edit: true }).blocks[0], lang = MD.fenceLang(info);
      code.className = lang ? 'language-' + lang : '';
      touch(box);
      if (/class="mmd"/.test(b.html)) { const d = draw(b).el; box.replaceWith(d); if (!d.nextElementSibling) d.after(make()); to = { a, pick: true }; }
      else { stale.add(code); colourSoon(); }
    });
    return to;
  }
  // Tab in code: two spaces, or the lines selected moved by them.
  function shift(back) {
    const r = range(), code = lineNow();
    if (!code || crosses(r)) return;
    const a = measure(code, r.startContainer, r.startOffset), z = measure(code, r.endContainer, r.endOffset), t = code.textContent;
    if (a === z && !back) { typeCode(code, a, '  '); return; }
    const ls = t.lastIndexOf('\n', a - 1) + 1, some = t.slice(ls, Math.max(z, ls)), le = z + (t.slice(z).indexOf('\n') + 1 || t.length - z + 1) - 1;
    let first = 0, all = 0;
    const next = t.slice(ls, le).split('\n').map((l, k) => { const m = back ? l.replace(/^(?: {1,2}|\t)/, '') : l && '  ' + l, d = m.length - l.length; if (!k) first = d; if (ls + all <= z || some.length) all += d; return m; }).join('\n');
    putCode(code, t.slice(0, ls) + next + t.slice(le));
    select(locate(code, Math.max(ls, a + first)), locate(code, Math.max(ls, z + all)));
  }
  function move(out, byKey) {
    const r = range(), lines = r ? linesIn(r) : [];
    if (lines.length && kind(lines[0]) === 'code') { shift(out); return; }
    const all = [...new Set(lines.map(itemOf).filter(Boolean))], lis = all.filter(li => !all.some(x => x !== li && x.contains(li))), c = marker();
    for (const li of lis) if (!out) S.indent(li); else if (!S.outdent(li) && !byKey) S.unlist(li);
    c();
  }

  /* ---------- Markdown typed ---------- */
  // The line's text, one character for each place. What stands in code, a link or a tag is no Markdown.
  const chars = n => (isText(n) ? n.data.replaceAll(HOLDER, '') : n.nodeName === 'BR' ? '\n' : single(n) ? '\ufffc' : [...n.childNodes].map(c => (isEl(c) && c.matches('a,code,.tag') ? '\ufffc'.repeat(len(c)) : chars(c))).join(''));
  function typed() {
    const r = range(), line = r && r.collapsed ? lineOf(r.startContainer) : null;
    if (!line || kind(line) === 'code' || markOf(r.startContainer, ['CODE', 'A'])) return;
    const n = measure(line, r.startContainer, r.startOffset), before = chars(line).slice(0, n), li = itemOf(line);
    const s = line.tagName === 'P' && startRule(before);
    if (s) {
      if ((/^[uo]l$/.test(s.cmd) && li && S.firstIn(li) === line) || (s.cmd === 'task' && li && li.classList.contains('task')) || (s.cmd === 'callout' && line.parentNode.tagName !== 'BLOCKQUOTE')) return;
      became(() => { cut(line, 0, s.len); caretAt(line, 0); if (/^h\d$/.test(s.cmd)) caretAt(setTag(line, s.cmd), 0); else add(s.cmd, s.arg); });
      return;
    }
    const m = inlineRule(before);
    open1 = !m && ending(line, n) ? { line, src: before } : null;
    if (!m || (m.kind === 'tag' && /^H/.test(line.tagName))) return;
    const names = m.kind === 'both' ? ['bold', 'italic'] : [m.kind];
    if (m.size || m.kind === 'link') {
      if (m.size && names.some(x => markOf(locate(line, m.from + m.size)[0], MARKS[x]))) return;
      if (m.kind === 'link' && (!m.text.trim() || m.text.includes('\ufffc'))) return;
      const open = m.size || 1, close = m.size || m.href.length + 3;
      became(() => {
        cut(line, m.to - close, m.to); cut(line, m.from, m.from + open);
        const z = m.to - close - open, on = span(locate(line, m.from), locate(line, z));
        if (m.kind === 'link') { const a = linkOver(on, m.href); if (a) behind(a); return; }
        for (const [, list] of pieces(on)) { if (m.kind === 'code') for (const x of list) unmark(x, Object.values(MARKS).flat()); for (const x of names) wrap(line, m.kind === 'code' ? list.filter(n => isText(n) && !toPage(n)) : list, MARKS[x][0].toLowerCase()); }
        merge(line);
        const [end] = locate(line, z), found = names.map(x => markOf(end, MARKS[x])), mark = found.find(x => x && found.every(y => y && x.contains(y)));
        if (mark) behind(mark); else caretAt(line, z);
      });
      return;
    }
    const src = before.slice(m.from, m.to);
    if (src.includes('\ufffc')) return;
    const x = m.kind !== 'note' ? inlineOf(src) : doc.defs.notes[m.id.toLowerCase()] && kind(line) !== 'title' ? noteRef(m.id) : null;
    if (!x) return;
    became(() => {
      cut(line, m.from, m.to);
      if (/^(?:image|wiki|note|address)$/.test(m.kind)) { putNodes(line, m.from, [x]); if (m.kind === 'image') caretAt(line, m.from + 1); return; }
      if (blank(line)) line.replaceChildren(x, '\u00a0'); else span(locate(line, m.from), locate(line, m.from)).insertNode(x);
      caretAt(line, n);
    });
  }
  // An address or a #tag is only over with the space after it, or where the line is: with Enter, or when the caret goes elsewhere.
  let open1 = null;                             // {line, src}: the line that ends in one, up to the caret
  function ending(line, n) {
    if (!line || !line.isConnected || !/^(?:text|cell)$/.test(kind(line))) return null;
    const m = inlineRule(chars(line).slice(0, n) + ' ');
    return m && /^(?:url|tag)$/.test(m.kind) && !m.text.includes('\ufffc') && !(m.kind === 'tag' && /^H/.test(line.tagName)) && !markOf(locate(line, m.to)[0], ['CODE', 'A']) ? m : null;
  }
  function ended() {
    const r = range(), line = r && r.collapsed && !composing ? lineOf(r.startContainer) : null, n = line ? measure(line, r.startContainer, r.startOffset) : 0, m = ending(line, n);
    if (m) act(() => { const x = inlineOf(m.text); if (x) { cut(line, m.from, m.to); putNodes(line, m.from, [x]); if (n > m.to) caretAt(line, n); } });
  }
  function finish(now) {
    const o1 = open1, r = range(), here1 = r && o1 && lineOf(r.startContainer) === o1.line;
    if (!o1 || composing || acting || (here1 && !now)) return;
    open1 = null;
    const { line, src } = o1, m = line.isConnected && chars(line).slice(0, src.length) === src ? ending(line, src.length) : null, x = m && inlineOf(m.text);
    if (!x) return;
    sync(); turn++; pre = caret() || spot;
    const n = here1 && r.collapsed ? measure(line, r.startContainer, r.startOffset) : -1, back = here1 ? null : marker();
    if (chars(line).length === m.to - m.from) line.replaceChildren(x);
    else { cut(line, m.from, m.to); span(locate(line, m.from), locate(line, m.from)).insertNode(x); tidy(line); }
    touch(line);
    if (n === m.to) behind(x); else if (n >= 0) caretAt(line, n); else if (back) back();
    sync();
  }
  // What a piece of Markdown makes, if it is one thing in a line.
  function inlineOf(src) {
    const b = MD.parse(src, { ...o, edit: true }).blocks[0], p = b && draw(b).el;
    return p && p.tagName === 'P' && p.children.length === 1 && p.firstChild === p.lastChild ? p.firstChild : null;
  }
  // Undo, or Backspace right after it, gives back what was typed.
  function became(fn) {
    const had = undos.length, r = range(), line = lineOf(r.startContainer), space = /\s$/.test(chars(line).slice(0, measure(line, r.startContainer, r.startOffset)));
    act(fn);
    auto = undos.length > had ? { at: JSON.stringify(caret()), space } : null;
  }
  function takeBack() {
    const { space } = auto;
    auto = null; undo();
    const r = range(), line = r && lineOf(r.startContainer);
    if (!space || !line || kind(line) === 'code') return;
    // (the space at the line's end isn't in the Markdown, but it was typed)
    const n = measure(line, r.startContainer, r.startOffset);
    if (n === size(line) && !/\s$/.test(chars(line))) quiet(() => { S.trimBreak(line); line.append('\u00a0'); line.normalize(); caretAt(line, n + 1); });
  }
  // A list to choose from while typing: `/` commands and [[links]]. {kind, q, size, start, node}
  function asking() {
    const r = range(), line = r && r.collapsed && !composing ? lineOf(r.startContainer) : null;
    if (!line || !/^(?:text|cell)$/.test(kind(line)) || markOf(r.startContainer, ['CODE', 'A'])) return null;
    const n0 = measure(line, r.startContainer, r.startOffset), before = chars(line).slice(0, n0);
    let m = line.tagName === 'P' && n0 === size(line) && /^(?:`{3,}|~{3,})\s*mer(?:m(?:a(?:id?)?)?)?$/.exec(before);
    if (m) return { kind: 'diagram', q: '', size: n0 };
    m = /(?:^|[\s(])(\/([\p{L}\p{N}]*))$/u.exec(before);
    if (m) return { kind: 'slash', q: m[2].toLowerCase(), size: m[1].length, cell: kind(line) === 'cell', start: kind(line) === 'text' && !before.slice(0, -m[1].length).trim() };
    m = /\[\[([^[\]|\n\ufffc]*)$/.exec(before);
    const whole = m && kind(line) === 'text' && line.tagName === 'P' && before === '!' + m[0] && n0 === size(line);        // (alone in its paragraph: the page itself)
    return m && { kind: 'wiki', q: m[1], size: m[1].length + (whole ? 3 : 2), embed: whole };
  }
  // What was chosen: takes the place of what was typed to ask for it.
  function answer({ name, arg, md, put: t }) {
    const a = asking();
    if (!a) return;
    act(() => {
      const { line, n } = here();
      cut(line, n - a.size, n); caretAt(line, n - a.size);
      if (md) insertMd(md); else if (t) insert(t); else if (name) add(name, arg);
    });
  }

  /* ---------- What the browser is about to do ---------- */
  const elsewhere = e => isEl(e.target) && e.target !== root && !!e.target.closest('input,button');       // a code block's language, a task's box, a diagram's buttons
  function target(e) {
    const t = e.getTargetRanges ? e.getTargetRanges()[0] : null;
    if (!t || !root.contains(t.startContainer) || !root.contains(t.endContainer)) return range();
    const r = D.createRange();
    r.setStart(t.startContainer, t.startOffset); r.setEnd(t.endContainer, t.endOffset);
    return r;
  }
  root.addEventListener('beforeinput', e => {
    if (elsewhere(e)) return;
    const t = e.inputType;
    const mine = fn => { e.preventDefault(); act(fn); };
    if (/^history/.test(t)) {
      e.preventDefault();
      const f = D.activeElement;                // (a field beside the page with nothing of its own left to undo says it here)
      if (f && f !== root && f.matches('input,textarea,select')) return;
      if (t === 'historyUndo') undo(); else redo();
      return;
    }
    if (FORMATS[t]) { e.preventDefault(); toggle(FORMATS[t]); return; }
    if (t === 'insertParagraph') { e.preventDefault(); ended(); act(split); return; }
    if (t === 'insertLineBreak') { e.preventDefault(); ended(); act(lineBreak); return; }
    inside();
    const sel = range();
    if (!sel) return;
    if (/^delete/.test(t)) {
      if (t === 'deleteByDrag') { e.preventDefault(); return; }
      if (auto && t === 'deleteContentBackward' && auto.at === JSON.stringify(caret())) { e.preventDefault(); takeBack(); return; }
      if (held) letGo(true);
      const now = range();
      if (!now.collapsed) { if (crosses(now)) mine(() => remove(range())); else pre = caret(); return; }
      const line = lineOf(now.startContainer);
      if (!line) { e.preventDefault(); return; }
      const n = measure(line, now.startContainer, now.startOffset), all = size(line);
      if (/Backward$/.test(t) && !n) { mine(() => joinBack(line)); return; }
      if (/Forward$/.test(t) && n >= all) { mine(() => joinNext(line)); return; }
      // (the last character of code or a title: some browsers take the element it is in along)
      if (all === 1 && kind(line) !== 'text' && e.cancelable) { mine(() => { cut(line, 0, 1); caretAt(line, 0); }); return; }
      pre = caret();
      return;
    }
    if (/^insert(?:Text|CompositionText|FromComposition|ReplacementText)$/.test(t)) {
      const r = target(e) || sel;
      if (!crosses(r) || !e.cancelable) { pre = pre && composing ? pre : caret(); return; }
      mine(() => insert(e.data || (e.dataTransfer && e.dataTransfer.getData('text/plain')) || ''));
      return;
    }
    e.preventDefault();                         // colours, dropped text …: not here
  });
  root.addEventListener('input', e => {
    if (elsewhere(e)) return;
    const t = e.inputType || '';
    auto = null;
    sync(/^insert/.test(t) ? 'type' : /^delete/.test(t) ? 'delete' : '');
    if (t === 'insertText' && !composing) typed();
  });
  root.addEventListener('compositionstart', () => {
    const r = range();
    if (picked()) act(() => addAfter(picked())); else if (r && !r.collapsed && crosses(r)) act(() => remove(range()));
    composing = true; turn++; pre = caret();
  });
  root.addEventListener('compositionend', () => {
    composing = false;
    setTimeout(() => {                          // (some browsers change the text once more after this)
      if (composing) return;
      sync('type', true); letGo();
      if (waiting) { const { mine } = waiting; waiting = null; update(h.text(), mine); return; }     // (what was typed is in it)
      if (stale.size) colourSoon();
      typed();
      tell();
    }, 0);
  });
  function pasted(e) {
    const f = e.clipboardData;
    if (elsewhere(e) || !f) return;
    const s = f.getData('text/plain');
    if ([...f.files].some(x => /^image\//.test(x.type)) && !s.trim()) return;             // (pictures: the page around this takes them)
    e.preventDefault();
    pasteIn(s, f.getData('text/html'), f.getData('text/markdown'), f.getData('text/rtf'));
  }
  function pasteIn(s, html, own, rtf = '') {
    if (/^https?:\/\/\S+$/.test(s.trim())) snug();
    const line = lineNow(), r = range(), text1 = line && !crosses(r) && kind(line) === 'code';
    if (r && !r.collapsed && !crosses(r) && !text1 && /^https?:\/\/\S+$/.test(s.trim()) && !/^https?:\/\//.test(r.toString())) { act(() => { const a = linkOver(range(), s.trim()); if (a) behind(a); }); return; }
    const cells = !asText && line && kind(line) === 'cell' && !html && /\t/.test(s) && s.replace(/\r\n?/g, '\n').replace(/\n+$/, '').split('\n').map(l => l.split('\t'));
    if (cells) { act(() => { const q = here(); if (q) insertInCell(q.line, q.n, [gridOf(cells)]); }); return; }
    if (!asText && !text1 && html && !boardMd(s, own) && h.pictures?.(html, rtf, s)) return;      // (it comes back here when they are saved)
    const md = asText ? null : text1 ? (s.trim() ? null : h.toMd(html, s)) : boardMd(s, own) || h.toMd(html, s);
    if (md) insertMd(md); else if (s) act(() => insert(s));
  }
  function gridOf(rows) {
    const t = T.fresh(rows.length, Math.max(...rows.map(x => x.length)));
    T.rowsOf(t).forEach((x, i) => rows[i].forEach((v, j) => { if (v.trim()) x.children[j].replaceChildren(v.trim()); }));
    return t;
  }
  // The text selected, with what is folded in it.
  function shownText() {
    root.classList.toggle('v-all', folds.size > 0);
    try { return String(D.getSelection()); } finally { root.classList.remove('v-all'); }
  }
  // Copied: the text, its Markdown (for pasting here) and what that shows.
  function clip(e, away) {
    const r = range();
    if (elsewhere(e) || !r || r.collapsed || !e.clipboardData || (S.locked(r.commonAncestorContainer) && !picked())) return;
    const { s, md, one } = taken(r);
    e.preventDefault();
    putBoard(e.clipboardData, s, md, one, o);
    if (away) act(() => remove(range()));
  }
  // What a selection holds: {s: its text, md: its Markdown, one: the line it is a piece of}.
  function taken(r) {
    const one = !crosses(r) && lineOf(r.startContainer), some = cellsNow(r), box = D.createElement('div'), all = r.cloneRange();
    const rowAt = x => { const l = lineOf(x); return l && kind(l) === 'cell' ? l.parentNode : null; };
    if (!one && !some) {                                                      // (of a table reached, whole rows)
      if (rowAt(r.startContainer)) all.setStartBefore(rowAt(r.startContainer));
      if (rowAt(r.endContainer)) all.setEndAfter(rowAt(r.endContainer));
    }
    let n = all.commonAncestorContainer, part = all.cloneContents(), md = '';
    if (!isEl(n)) n = n.parentNode;
    if (some) md = markdown([T.part(some.t, some)], styleOf(text));
    else if (!one || kind(one) !== 'code') {
      for (; n !== (one || root); n = n.parentNode) { const c = n.cloneNode(false); c.append(part); part = c; }
      if (one) { const p = D.createElement('p'); p.append(part); box.append(p); } else box.append(part);
      // (a task's box stands before its text, so it isn't in what was selected)
      const from = !one && lineOf(r.startContainer), li = from && itemOf(from), tick1 = li && S.firstIn(li) === from && [...li.children].find(x => x.tagName === 'INPUT');
      if (tick1) {
        let to = null;
        for (let x = box.firstElementChild; x; x = [...x.children].find(y => y.tagName !== 'INPUT')) if (x.tagName === 'LI') to = x;
        if (to && ![...to.children].some(x => x.tagName === 'INPUT')) { const x = tick1.cloneNode(); x.checked = tick1.checked; to.prepend(x); }
      }
      md = markdown([...box.children], styleOf(text));
    }
    const row = x => [...x.children].map(c => plainOf(c).replace(/\s+/g, ' ').trim()).join('\t');
    const s = (some ? T.rowsOf(T.part(some.t, some)).map(row).join('\n') : one ? plainOf(r.cloneContents()) : shownText()).replaceAll(HOLDER, '');
    return { s, md, one };
  }
  const boards = { copy: e => clip(e, false), cut: e => clip(e, true), paste: pasted };
  for (const t in boards) {
    root.addEventListener(t, e => { again(); boards[t](e); });
    // (Chromium tells the document alone where there is no text beside the block selected)
    D.addEventListener(t, e => { if (!root.contains(e.target) && whole && on && D.activeElement === root) { again(); boards[t](e); } });
  }
  root.addEventListener('dragstart', e => e.preventDefault());
  root.addEventListener('drop', e => { if (!e.dataTransfer.types.includes('Files')) e.preventDefault(); });

  const KEYS = { b: 'bold', i: 'italic', e: 'code', k: 'link' };
  const CODES = { BracketRight: 'indent', BracketLeft: 'outdent' };
  const SHIFT = { KeyX: 'strike', KeyH: 'highlight', Digit7: 'ol', Digit8: 'ul', Digit9: 'task', Period: 'quote' };
  const ALT = { Digit0: 'p', Digit1: 'h1', Digit2: 'h2', Digit3: 'h3', KeyC: 'codeblock' };
  let asText = false, freeTab = false;          // a paste without formatting; Esc, then Tab leaves the page
  // The arrows stop at what isn't typed in (a diagram, a divider): it is selected on the way past it. Browsers skip it.
  function past(key, el, line) {
    const up = /Up|Down/.test(key), r = range(), u0 = line && !el ? line : el && (isIsland(el) ? el : null);
    if (!u0 || (!el && !r.collapsed)) return false;
    let dir = /Down|Right/.test(key) ? 1 : -1;
    if (!up && getComputedStyle(u0).direction === 'rtl') dir = -dir;
    if (!el) {
      if (up) {
        const b = r.getClientRects()[0], all = D.createRange();
        all.selectNodeContents(line);
        const rs = [...all.getClientRects()].filter(x => x.height);
        if (b && b.height && rs.length && (dir > 0 ? Math.max(...rs.map(x => x.bottom)) - b.bottom : b.top - Math.min(...rs.map(x => x.top))) > b.height * .6) return false;
        if (kind(line) === 'cell') {              // … in a table to the same column, and out of it from its first or last row
          const rows = T.rowsOf(tableOf(line)), { r: k, c } = T.spotIn(line), row = rows[k + dir], n = measure(line, r.startContainer, r.startOffset);
          if (row) { const to = row.children[Math.min(c, row.children.length - 1)]; caretAt(to, Math.min(n, size(to))); reveal(); return true; }
          const last = rows[dir > 0 ? rows.length - 1 : 0].children, to = beside(last[dir > 0 ? last.length - 1 : 0], dir);
          if (to) { caretAt(to, dir > 0 ? 0 : Infinity); reveal(); }
          return !!to;
        }
      } else if (measure(line, r.startContainer, r.startOffset) !== (dir > 0 ? size(line) : 0)) return false;
    }
    let to = beside(u0, dir);
    while (to && hidden(to)) to = beside(to, dir);
    if (!el && !(to && (isFixed(to) || !up))) return false;       // (sideways, browsers stop beside a task's box and a callout's icon)
    if (to) { caretAt(to, dir > 0 ? 0 : Infinity); reveal(); }
    return true;
  }
  // Shift+← and → from a line's edge: what is selected goes on to the next line.
  function pastTo(key) {
    const s = D.getSelection(), line = lineNow() && range() && lineOf(s.focusNode);
    if (!line) return false;
    const dir = (key === 'ArrowRight' ? 1 : -1) * (getComputedStyle(line).direction === 'rtl' ? -1 : 1);
    if (measure(line, s.focusNode, s.focusOffset) !== (dir > 0 ? size(line) : 0)) return false;
    let to = beside(line, dir);
    while (to && hidden(to)) to = beside(to, dir);
    if (!to || isFixed(to) || tableOf(to) || tableOf(line)) return false;
    select([s.anchorNode, s.anchorOffset], locate(to, dir > 0 ? 0 : Infinity)); reveal();
    return true;
  }
  root.addEventListener('keydown', e => {
    if (e.isComposing || e.keyCode === 229 || e.defaultPrevented) return;
    const mod = (h.mac ? e.metaKey : e.ctrlKey) && !altGr(e, h.mac), k = e.key.toLowerCase();
    const run = fn => { e.preventDefault(); fn(); };
    if (elsewhere(e)) {
      if (e.target.matches('.cb-lang') && (e.key === 'Enter' || e.key === 'Escape')) run(() => { const c = e.target.closest('.codeblock'), code = c.querySelector('code'); if (e.key === 'Escape') e.target.value = c.dataset.info || ''; const to = setInfo(c, e.target.value); away = false; root.focus({ preventScroll: true }); if (to) putCaret(to); else if (code.isConnected) caretAt(code, 0); });
      return;
    }
    const leaving = freeTab;
    if (!/^(Shift|Control|Alt|Meta)$/.test(e.key)) freeTab = e.key === 'Escape';
    if (mod && e.shiftKey && e.code === 'KeyV') { asText = true; setTimeout(() => (asText = false), 0); return; }
    if (mod && !e.altKey && k === 'z') { run(e.shiftKey ? redo : undo); return; }
    if (mod && !e.altKey && !e.shiftKey && !h.mac && k === 'y') { run(redo); return; }
    const c = !mod ? null : !e.altKey && !e.shiftKey ? KEYS[k] || CODES[e.code] : !e.altKey ? SHIFT[e.code] : !e.shiftKey ? ALT[e.code] : null;
    if (c) { run(() => cmd(c)); return; }
    // (some browsers select nothing where something that can't be typed in is at the page's start or end)
    if (mod && !e.altKey && !e.shiftKey && k === 'a') { run(() => { const us = kids().flatMap(unitsIn); select(locate(us[0], 0), endOf(us[us.length - 1])); }); return; }
    const el = picked(), line = lineNow();
    if (mod && e.key === 'Enter') {
      const x = el || noteHere(), li = line && kind(line) === 'text' && itemOf(line), im = !x && picture(!(li && li.classList.contains('task')));     // (a task is ticked, unless the picture is selected)
      if (x) { run(() => h.openPart(x)); return; }
      if (im) { run(() => { pickPicture(im); tell(); const b = h.bar(); if (b) b.focus(); }); return; }
    }
    if (mod && e.key === 'Enter' && line) {
      if (/^(?:code|cell)$/.test(kind(line))) run(() => act(() => below(boxOf(line))));
      else { const li = itemOf(line); run(() => { if (!li || !li.classList.contains('task')) return; const x = li.querySelector('input'); x.checked = !x.checked; ticked(li); }); }
      return;
    }
    if (e.key === 'Tab' && !mod && !e.altKey && !e.shiftKey && leaving) { const b = h.bar(); if (b) { run(() => b.focus()); return; } }
    if (e.key === 'Tab' && !mod && !e.altKey && !leaving && line && kind(line) === 'cell') { run(() => nextCell(e.shiftKey)); return; }
    if (e.key === 'Tab' && !mod && !e.altKey && !leaving && line && (kind(line) === 'code' || itemOf(line))) { run(() => act(() => move(e.shiftKey, true))); return; }
    // To the page's start or end: browsers don't get there from a block selected whole.
    // And with footnotes under the page, its end is not in them: Firefox goes to where their links are.
    const to = mod && !e.altKey && { [h.mac ? 'ArrowUp' : 'Home']: 1, [h.mac ? 'ArrowDown' : 'End']: -1 }[e.key], far = (el || (tail && to < 0)) && !e.shiftKey && to;
    if (tail && to < 0 && e.shiftKey && !el) { run(() => { const s = D.getSelection(), us = kids().flatMap(unitsIn); if (s.anchorNode) select([s.anchorNode, s.anchorOffset], endOf(us[us.length - 1])); reveal(); }); return; }
    if (far) { run(() => { const us = kids().flatMap(unitsIn), u = far > 0 ? us[0] : us[us.length - 1]; caretAt(u, far > 0 ? 0 : Infinity); reveal(); }); return; }
    if (mod) return;
    // Something to type in above a list, a quote or code that begins the page.
    if ((e.key === 'ArrowUp' || e.key === 'ArrowLeft') && !e.shiftKey && !e.altKey) {
      const b = el || (line && blockOf(line)), r = range();
      if (b && !b.previousElementSibling && b.parentNode === root && !isPara(b) && (el || (r.collapsed && (unitsIn(b)[0] === line ? !measure(line, r.startContainer, r.startOffset) : e.key === 'ArrowUp' && b === tableOf(line) && !T.spotIn(line).r)))) { run(() => act(() => addAfter(b, true))); return; }
    }
    if (/^Arrow/.test(e.key) && !e.shiftKey && !e.altKey && !e.ctrlKey && past(e.key, el, line)) { e.preventDefault(); return; }
    if (/^Arrow[LR]/.test(e.key) && e.shiftKey && !e.altKey && !e.ctrlKey && !el && pastTo(e.key)) { e.preventDefault(); return; }
    // Safari says nothing of a Backspace where the page or a cell begins, so it is taken here.
    if (e.key === 'Backspace' && !el && !e.altKey && line && !auto && !held) {
      const r = range(), b = blockOf(line);
      if (r.collapsed && (kind(line) === 'cell' || (b === root.firstElementChild && unitsIn(b)[0] === line)) && !measure(line, r.startContainer, r.startOffset)) { run(() => act(() => joinBack(line))); return; }
    }
    // A selection from something that can't be typed in: browsers do nothing with it.
    if (!el && !e.altKey && !e.isComposing) {
      const r = range(), from = r && !r.collapsed && !cellsNow(r) && spotOf(r.startContainer, r.startOffset);
      if (from && isFixed(from.u) && !islandOf(r.startContainer) && (/^(?:Backspace|Delete|Enter)$/.test(e.key) || e.key.length === 1)) run(() => act(() => { if (remove(range()) && e.key.length === 1) insert(e.key); }));
    }
    if (!el) return;
    if (e.key === 'Backspace' || e.key === 'Delete') run(() => act(() => remove(range())));
    else if (e.key === 'Enter') run(() => act(() => addAfter(el, e.shiftKey)));
    else if (/^(?:Arrow|Page|Home|End)/.test(e.key)) whole = null;                // (the browser moves the caret)
  });
  root.addEventListener('change', e => { if (e.target.matches('.cb-lang')) setInfo(e.target.closest('.codeblock'), e.target.value); });
  root.addEventListener('mousedown', e => {
    const a = e.target.closest('a[href]');
    if (a && (h.mac ? e.metaKey : e.ctrlKey)) e.preventDefault();             // (the click opens it)
    if (e.target.closest('.callout-title > svg')) e.preventDefault();
  });
  root.addEventListener('click', e => {
    if (e.target.matches('.cb-lang')) return;
    const ref = e.target.closest('.fnref');
    if (ref && !ref.closest('.embed')) { e.preventDefault(); h.openPart(ref); return; }
    const a = e.target.closest('a[href]');
    if (a && a.matches('.fn-back') && tail && tail.contains(a)) { e.preventDefault(); toNote(a.closest('li')); return; }
    if (a) { e.preventDefault(); if ((h.mac ? e.metaKey : e.ctrlKey) || S.locked(a)) { h.follow(a, false); return; } }
    const copy = e.target.closest('[data-copy]');
    if (copy) { h.copy(copy.closest('.codeblock').querySelector('code').textContent, copy); return; }
    const icon = e.target.closest('.callout-title > svg');
    if (icon && !S.locked(icon.parentNode)) { const c = icon.closest('.callout'); h.calloutMenu(icon, S.typeOf(c), t => { if (c.isConnected) act(() => (t === 'off' ? endCallout(c) : S.setType(c, t))); }); return; }
    if (e.target.tagName === 'IMG' && lineOf(e.target)) { root.focus({ preventScroll: true }); pickPicture(e.target); return; }
    const head = folds.has(e.target) && [...within(e.target).getClientRects()].pop();
    if (head && e.clientY > head.top - 4 && (getComputedStyle(e.target).direction === 'rtl' ? e.clientX < head.left : e.clientX > head.right)) { fold(e.target, false); return; }     // (its ⋯)
    const el = blockOf(e.target);
    if (el && el === tail) { const li = e.target.closest('.footnotes > ol > li'); if (li && (D.getSelection() || {}).isCollapsed !== false) h.openPart(li); return; }
    if (!el) return;
    const box = e.target.closest('input[type=checkbox]');
    if (box && !S.locked(box.parentNode)) { ticked(box.closest('li')); root.focus({ preventScroll: true }); return; }
    const island = islandOf(e.target);
    if (!island) return;
    if (box && box.dataset.line) { tick(el, box); return; }
    if (e.target.closest('summary,button')) return;
    const s = D.getSelection();
    if (s && !s.isCollapsed && !picked()) return;                             // text selected in it, to copy
    root.focus({ preventScroll: true });
    selectWhole(island);
    if (!island.matches('hr,.toc')) h.openPart(island);
  });
  // The caret behind the number of a footnote, from its text below.
  function toNote(li) {
    const x = refsTo(doc.defs.order[[...li.parentNode.children].indexOf(li)])[0], l = x && lineOf(x.parentNode);
    root.focus({ preventScroll: true });
    if (l) caretAt(l, measure(l, x, 0) + 1); else if (x) selectWhole(blockOf(x));
    reveal();
  }
  // The footnote's number beside the caret, if there is one.
  function noteHere() {
    const r = range(), line = lineNow();
    if (!r || !r.collapsed || !line) return null;
    const n = measure(line, r.startContainer, r.startOffset);
    return [...line.querySelectorAll('.fnref')].find(x => { const k = measure(line, x, 0); return n === k || n === k + 1; }) || null;
  }
  // A task's box was ticked.
  function ticked(li) {
    act(() => { li.classList.toggle('done', [...li.children].find(x => x.tagName === 'INPUT').checked); touch(li); });
  }
  // … in a list that isn't typed in: one character of the source.
  function tick(el, box) {
    sync();
    const k = at(el), line = +box.dataset.line - items[k].line + doc.blocks[k].a, lines = text.split('\n');
    const m = /^(\s*(?:>\s?)*\s*(?:[-*+]|\d+[.)])\s+)\[([ xX])\]/.exec(lines[line] || '');
    if (!m) return;
    const p = lines.slice(0, line).join('\n').length + (line ? 1 : 0) + m[1].length + 1;
    const next = text.slice(0, p) + (box.checked ? 'x' : ' ') + text.slice(p + 1);
    if (next === text) return;
    pre = caret(); turn++; record(null, next, '');
    const parsed = MD.parse(next, { ...o, edit: true });
    text = next; doc = parsed;
    items[k].key = keyOf(doc.blocks[k].html);
    const li = box.closest('li'); if (li) li.classList.toggle('done', box.checked);
    pre = null;
  }
  // Back from a dialog, or with Tab: the caret where it was. (Browsers put it at the start of the page once a field elsewhere had it.)
  let away = false, pressed = -1e4;
  D.addEventListener('focusin', e => { if (!root.contains(e.target) && e.target.matches && e.target.matches('input,textarea,select')) away = true; });
  // A field beside the page with nothing of its own left to undo: Safari would go on with what was typed in the page.
  const fields = new WeakMap(), field = e => on && e.target.matches && e.target.matches('input,textarea') && e.target;     // field -> {base: its text before it was typed in, now}
  D.addEventListener('focusin', e => { const f = field(e), x = f && fields.get(f); if (f && !(x && x.now === f.value)) fields.set(f, { base: f.value, now: f.value }); });
  D.addEventListener('input', e => { const f = field(e), x = f && fields.get(f); if (x) x.now = f.value; }, true);
  D.addEventListener('keydown', e => {
    const f = field(e), x = f && fields.get(f);
    if (x && x.base === f.value && (h.mac ? e.metaKey : e.ctrlKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'z') e.preventDefault();
  }, true);
  root.addEventListener('pointerdown', () => { pressed = performance.now(); });
  root.addEventListener('focus', () => {
    const r = range(), at = r && (r.collapsed ? spotOf(r.startContainer, r.startOffset) : { n: 1 });
    if (away && on && spot && performance.now() - pressed > 700 && !(at && (at.n || at.u !== kids().flatMap(unitsIn)[0]))) putCaret(spot);
    away = false;
  });
  D.addEventListener('selectionchange', () => {
    if (!on) return;
    again(); outOfIcon();
    if (open1) finish();
    const el = picked();
    for (const x of root.querySelectorAll('.v-picked')) if (x !== el) x.classList.remove('v-picked');
    if (el) el.classList.add('v-picked');
    const some = cellsNow(), now = new Set(some ? some.cells : []);
    for (const x of root.querySelectorAll('.v-cell')) if (!now.has(x)) x.classList.remove('v-cell');
    for (const x of now) x.classList.add('v-cell');
    root.classList.toggle('v-cells', !!some);
    if (range()) { letGo(); if (!composing) spot = caret(); tell(); }
  });

  /* ---------- For the page around it ---------- */
  // `exact`: this tag (picked from a list), also if the first line has it; otherwise that takes it away.
  function setBlock(tag, { exact } = {}) {
    const r = range(), all = r ? linesIn(r) : [];
    if (tag === 'p' && all.length && kind(all[0]) === 'code') { textOfCode(all[0]); return; }
    const els = all.filter(l => kind(l) === 'text');
    if (!els.length) return;
    const keep = keepIn(r, els), now = els[0].tagName.toLowerCase();
    const to = now === tag && !exact ? 'p' : tag;
    const made = els.map(el => setTag(el, to));
    items.forEach(x => { const i = els.indexOf(x.el); if (i >= 0) { x.el = made[i]; dirty.add(made[i]); } });
    keep(made);
  }
  function divider() {
    const r = range(), line = r && lineOf(r.startContainer), rule = D.createElement('hr');
    const el = picked() || (line && (kind(line) === 'title' ? line.closest('.callout') : boxOf(line))) || root.firstElementChild;
    rule.contentEditable = 'false';
    placeAt(line, el, rule);
    const next = rule.nextElementSibling;
    if (next && isPara(next)) caretAt(next, 0); else addAfter(rule);
  }
  // A block after the one the caret is in, or in its place if nothing is written there.
  function placeAt(line, el, x) { el.after(x); if (el === line && line.tagName === 'P' && blank(line)) line.remove(); }
  function newTable() {
    const r = range(), line = r && lineOf(r.startContainer), t = T.fresh(3, 3);
    if (line && kind(line) === 'cell') return;
    const el = picked() || (line && (kind(line) === 'title' ? line.closest('.callout') : boxOf(line))) || root.firstElementChild;
    placeAt(line, el, t);
    caretAt(T.cellsOf(t)[0], 0);
  }
  // The commands that change blocks. What is selected says which.
  const BLOCKS = {
    ul: () => setLists('ul'), ol: arg => setLists('ol', arg), task: arg => setLists('task', arg), quote: setQuote, callout: (t = 'note') => (t === 'off' ? noCallout() : setCallout(t)),
    turn: turnInto, codeblock: setCode, indent: () => move(false), outdent: () => move(true), hr: divider, table: newTable,
    ...Object.fromEntries(['rowAbove', 'rowBelow', 'rowUp', 'rowDown', 'rowDelete', 'colBefore', 'colAfter', 'colLeft', 'colRight', 'colDelete', 'alignLeft', 'alignCenter', 'alignRight', 'tableDelete', 'sortUp', 'sortDown'].map(x => [x, () => alter(x)])),
  };
  function run(name, arg) { if (BLOCKS[name]) BLOCKS[name](arg); else if (/^(?:p|h[1-6])$/.test(name)) setBlock(name, arg); else cmd(name); }
  function add(name, arg) { adding = true; try { run(name, /^h\d$/.test(name) ? { exact: true } : arg); } finally { adding = false; } }
  function cmd(name, arg) {
    if (composing) return false;
    if (name === 'undo') undo(); else if (name === 'redo') redo();
    else if (name === 'link') link();
    else if (name === 'footnote') { const x = newNote(); if (x) h.openPart(x); else h.refused('A footnote can only stand in text.'); }
    else if (name === 'unlink') act(() => setLink({ remove: true }));
    else if (MARKS[name]) toggle(name);
    else if (BLOCKS[name] || /^(?:p|h[1-6])$/.test(name)) { if (range() && (/^(?:hr|table)$/.test(name) || !picked())) act(() => run(name, arg)); }
    else return false;
    return true;
  }
  // Over more than two blocks: there is text in it, without reading it all.
  const far = r => { const a = blockOf(r.startContainer), z = blockOf(r.endContainer); return !a || !z || (a !== z && a.nextElementSibling !== z); };
  function state() {
    const r = range(), out = { marks: [], block: null, link: null, list: null, quote: false, callout: null, ask: null, table: null, part: null, wide: false, cells: false, image: null, text: false, linked: null };     // (linked: the link the selection begins in; link: the caret's)
    const line = r && lineOf(r.startContainer);
    if (!line) { out.part = r && picked(); return out; }
    out.wide = !r.collapsed && crosses(r);
    const li = itemOf(line), q = line.closest('blockquote'), c = line.closest('.callout');
    out.block = kind(line) === 'text' ? line.tagName.toLowerCase() : { code: 'codeblock', title: 'title', cell: 'table' }[kind(line)];
    if (li) out.list = li.classList.contains('task') ? 'task' : li.parentNode.tagName.toLowerCase();
    out.quote = !!q && root.contains(q);
    if (c && root.contains(c)) out.callout = S.typeOf(c);
    if (out.block === 'table') {
      const t = tableOf(line), some = cellsNow(r), b = some || T.box(line, line), trs = T.rowsOf(t);
      out.cells = !!some;
      out.table = { el: t, ...b, rows: trs.length, cols: trs[0].children.length, align: T.alignOf(t, b.c) };
    }
    out.image = picture();
    out.text = !r.collapsed && !out.image && !(kind(line) === 'code' && !out.wide) && ((out.wide && far(r)) || !!r.toString().trim());
    if (kind(line) === 'code') return out;
    // (a selection that starts at the very end of a text starts in what follows)
    let n = r.startContainer;
    if (!r.collapsed && isText(n) && r.startOffset === n.length) { const w = D.createTreeWalker(line, 4); w.currentNode = n; n = w.nextNode() || n; }
    for (const m in MARKS) if (markOf(n, MARKS[m])) out.marks.push(m);
    out.linked = out.wide ? null : linkHere();
    if (r.collapsed) { out.link = out.linked; out.ask = asking(); }
    return out;
  }
  // The text as it is elsewhere. `mine`: changed by the person, so Undo here takes it back; otherwise
  // what could be undone no longer fits. The caret, and what is seen, stay at the text they are at.
  function update(next, mine = false) {
    if (composing) { if (next !== text) waiting = { mine }; return; }
    const had = text;
    sync();
    if (text !== had) next = h.text();
    o = h.opts();
    if (next === text) return;
    const c = caret(), keep = [follow(c, next), follow(spot, next)], d = smallest(text, next), pin = pinned();
    last = null;
    quiet(() => { setText(next); numbers(); putCaret(keep[0]()); });
    if (spot) spot = keep[1]();
    if (mine) { undos.push({ ...d, before: c, after: c && caret() }); redos = []; } else { undos = []; redos = []; }
    pin();
    tell();
  }
  // A caret, to be found again in the text that comes: in the same element, or where the text around it went.
  function follow(c, next) {
    if (!c) return () => null;
    const d = smallest(text, next), was = items;
    const ends = ['a', 'z'].filter(e => c[e]).map(e => {
      const p = c[e], x = was[p.k];
      if (p.k < 0) return () => p;
      const pos = x ? placeIn({ a: p }) : 0;
      return () => {
        const k = x ? at(x.el) : -1;
        if (k >= 0) return { ...p, k };
        const to = pos <= d.at ? pos : pos >= d.at + d.del.length ? pos + d.ins.length - d.del.length : d.at + Math.min(pos - d.at, d.ins.length);
        const b = lineBlock(text.slice(0, to).split('\n').length - 1);
        return b < 0 ? { k: 0, u: 0, n: 0 } : { k: b, ...unitOf(b, to) };
      };
    });
    return () => { const [a, z] = ends.map(f => f()); return { a, z: z || a, ...(c.pick ? { pick: true } : {}) }; };
  }
  // Keeps what is on the screen where it is, whatever is drawn above it.
  function pinned() {
    const top = pane.getBoundingClientRect().top;
    if (!pane.scrollTop) return () => {};
    const seen1 = [...root.children].map(el => [el, el.getBoundingClientRect()]).filter(([, b]) => b.bottom > top).slice(0, 40).map(([el, b]) => [el, b.top]);
    return () => { const x = seen1.find(([el]) => el.parentNode === root); if (x) pane.scrollTop += x[0].getBoundingClientRect().top - x[1]; };
  }
  // Another document (or the same, drawn from nothing).
  function open(next) {
    composing = false; waiting = null; pre = last = spot = auto = open1 = null; undos = []; redos = []; held = false; stale.clear();
    o = h.opts(); on = true;
    quiet(() => { items = []; tail = null; tailKey = ''; dirty.clear(); root.replaceChildren(); setText(next); });
    folds.clear();
  }
  // The place in the source that matches the caret, and back: the same visible characters before it.
  const SPACE = /\s/;
  const LEAD = /^(?:[ \t]*(?:>|(?:[-*+]|\d+[.)]|\[[ xX]\]|#{1,6})(?=[ \t]|$)))*[ \t]*/;       // what stands before a line's text
  function walkSource(k, stop) {                // stop(unit, count, place): whether to stop there
    const b = doc.blocks[k], lines = text.split('\n'), start = lines.slice(0, b.a).join('\n').length + (b.a ? 1 : 0), src = lines.slice(b.a, b.b).join('\n');
    const nextLine = q => { const i = src.indexOf('\n', q); return i < 0 ? src.length : i + 1; };
    const rest = q => src.slice(q, src.indexOf('\n', q) < 0 ? src.length : src.indexOf('\n', q));
    let p = 0, n = 0, row = null, lim = src.length;            // row: the table's row being read, {tr, p}
    const units = unitsIn(items[k].el).filter(u => !isGhost(u));
    // The start and the end of a cell's text in its row's line.
    const cellIn = u => {
      const l = rest(row.p), lead = (row.k ? /^[ \t>]*/ : LEAD).exec(l)[0].length, s = l.slice(lead).trimEnd(), bars = MD.cellBars(s), c = [...u.parentNode.children].indexOf(u);
      if (bars[0] !== 0) bars.unshift(-1);
      const a = c < bars.length ? bars[c] + 1 : s.length, t = s.slice(a, bars[c + 1] ?? s.length);
      p = row.p + lead + a + (t.trim() ? t.length - t.trimStart().length : Math.min(1, t.length)); lim = row.p + lead + a + t.trimEnd().length;
      lim = Math.max(lim, p);
    };
    for (let i = 0; i < units.length; i++) {
      const u = units[i], type = isFixed(u) ? 'island' : kind(u);
      lim = src.length; n = 0;
      if (type === 'cell' && row && row.t === tableOf(u)) {
        if (row.tr !== u.parentNode) { row.p = nextLine(row.p); if (!row.k++) row.p = nextLine(row.p); row.tr = u.parentNode; }      // (past the line under the header)
        cellIn(u);
      } else {
        if (i) p = nextLine(p);
        for (let l; p < src.length && !(l = rest(p)).slice(LEAD.exec(l)[0].length).trim() && (type !== 'text' || !blank(u)); ) p = nextLine(p);
        if (type === 'cell') { row = { t: tableOf(u), tr: u.parentNode, p, k: 0 }; cellIn(u); } else p += LEAD.exec(rest(p))[0].length;
      }
      if (type === 'island') {
        if (stop(i, 0, start + p)) return { p: start + p, start, end: start + src.length };
        for (let c = markdown([u]).split('\n').length - 1; c > 0; c--) p = nextLine(p);
        continue;
      }
      let still = false;
      if (type === 'title') { p += (/^\[![a-z]+\][-+]?[ \t]*/i.exec(rest(p)) || [''])[0].length; still = !S.isOwnTitle(u.closest('.callout')); }
      if (type === 'code' && /^(?:`{3}|~{3})/.test(rest(p))) p = nextLine(p);
      const end = (function walk(e) {
        for (const c of e.childNodes) {
          if (isText(c)) for (const ch of c.data.split('')) {
            if (ch === HOLDER) continue;
            if (stop(i, n, start + p)) return true;
            let q = p;
            while (q < lim && !(SPACE.test(ch) ? SPACE.test(src[q]) : src[q] === ch)) q++;
            if (q < lim && !still) p = q + 1;
            n++;
          } else if (single(c)) { if (stop(i, n, start + p)) return true; n++; }
          else if (walk(c)) return true;
        }
        return false;
      })(u);
      if (end || (n <= size(u) && stop(i, size(u), start + p))) return { p: start + p, start, end: start + src.length };
      if (type === 'code' && !u.closest('[data-indented]')) p = nextLine(p);
    }
    return { p: start + p, start, end: start + src.length };
  }
  function placeIn(c, edge) {
    const p = c && (edge === 'end' ? c.z || c.a : c.a);
    if (!p || !items.length || p.k < 0) return 0;
    const k = Math.min(p.k, items.length - 1);
    if (p.empty || edge === 'after') return walkSource(k, () => false).end;
    if (p.ghost) return walkSource(k, u => u > p.u).p;
    return walkSource(k, (u, n) => u > p.u || (u === p.u && n >= p.n)).p;
  }
  function sourcePos(edge) { sync(); return placeIn(caret() || spot, edge); }
  // The unit of block k and the place in it that a place in the source is at.
  function unitOf(k, pos) {
    let to = null;
    walkSource(k, (u, n, q) => { if (q >= pos) { to = { u, n }; return true; } return false; });
    return to || { u: unitsIn(items[k].el).filter(u => !isGhost(u)).length - 1, n: Infinity };
  }
  function goTo(pos) {
    const k = lineBlock(text.slice(0, pos).split('\n').length - 1);
    if (k < 0) { select(locate(unitsIn(root.firstElementChild)[0], 0)); return; }
    let to = null, seen1 = null;
    walkSource(k, (u, n, q) => { if (q >= pos) { to = [u, n]; return true; } seen1 = [u, n]; return false; });
    const units = unitsIn(items[k].el).filter(u => !isGhost(u)), [u, n] = to || [units.length - 1, Infinity];
    // (a place in what isn't typed in: that, selected)
    const el = to && seen1 && seen1[0] !== u && isFixed(units[seen1[0]]) ? units[seen1[0]] : units[u];
    if (el) caretAt(el, n);
  }
  const lineBlock = line => { let k = -1; doc.blocks.forEach((b, i) => { if (b.a <= line) k = i; }); return k; };
  // The caret at a part whose source was edited: the block selected, or behind the footnote's number.
  function toPart(p) {
    const el = partEl(p);
    root.focus({ preventScroll: true });
    if (!el || el === tail || (tail && tail.contains(el))) { if (!range() && spot) putCaret(spot); return; }
    const line = lineOf(el.parentNode);
    if (p.kind === 'note') { if (line) caretAt(line, measure(line, el, 0) + 1); }
    else if (isFixed(el)) selectWhole(el); else { const u = unitsIn(el).pop(); if (u) caretAt(u, Infinity); }
  }
  // The part again, after the text changed elsewhere; null if it isn't as it was.
  function same(p) {
    const el = p.kind === 'note' ? noteEl(p) && (p.ref.isConnected ? p.ref : p.ref.matches('li') ? noteEl(p) : refsTo(p.id)[0] || noteEl(p)) : null, raw = p.raw.join('\n');
    const all = p.kind === 'note' ? [el] : p.kind === 'block' ? items.filter(x => x.fixed).map(x => x.el) : partsIn(items.map(x => x.el));
    const now = all.filter(Boolean).map(partAt).filter(x => x && x.kind === p.kind && x.raw.join('\n') === raw);
    return now.sort((x, y) => (y.el === p.el) - (x.el === p.el) || Math.abs(x.at - p.at) - Math.abs(y.at - p.at))[0] || null;
  }
  // A new part at the caret, with its source open.
  function insertPart(md) {
    newStep(); insertMd(md);
    const l = lineNow(), x = l && beside(l, -1);
    if (x && isFixed(x) && x.matches(PARTS)) h.openPart(x);
  }
  // Lines in these blocks changed by fn, and written at once.
  function each(blocks, fn) {
    sync();
    const now = new Map(blocks.map(b => [at(b), b]));
    quiet(fn);
    const r = now.has(-1) ? null : replaceEach(text, doc, new Map([...now].map(([k, b]) => [k, plain([b], k, 1)[0]])), o);
    if (r) { setSource(r.text, r.doc); return true; }
    for (const b of blocks) dirty.add(b);
    quiet(() => setText(text, doc)); numbers();
    return false;
  }
  function join(fn) { joined = true; try { fn(); } finally { joined = false; } }
  // The headings in order, as the outline has them.
  const headings = () => [...root.querySelectorAll('h1,h2,h3,h4,h5,h6')].filter(x => !x.closest('.embed,.v-notes'));
  /* ---------- Folded sections ----------
     Only how the page is shown: what stands under a folded heading, up to the next one of its level, is hidden.
     Whatever puts the caret in there shows it again. */
  const folds = new Set();                      // the headings
  const level = el => (isPara(el) && /^H/.test(el.tagName) ? +el.tagName[1] : 0);
  const hidden = n => folds.size > 0 && !!blockOf(n)?.classList.contains('v-hid');
  const within = el => { const r = D.createRange(); r.selectNodeContents(el); return r; };
  function under(head) {
    const out = [], n = level(head);
    for (let x = n && head.nextElementSibling; x && x !== tail && !(level(x) && level(x) <= n); x = x.nextElementSibling) out.push(x);
    while (out.length && isBlank(out[out.length - 1])) out.pop();
    return out;
  }
  function flag(el, name, on) { if (el.classList.contains(name) !== on) { el.classList.toggle(name, on); if (!el.className) el.removeAttribute('class'); } }
  // (While a line is typed in, the blocks stay as they are: nothing to do then.)
  let stirred = false;
  const stirs = new MutationObserver(() => { stirred = true; });
  stirs.observe(root, { childList: true });
  function refold(had) {
    if (stirs.takeRecords().length) stirred = true;
    if (had === undefined ? !folds.size || !stirred : !had) return;
    stirred = false;
    const hide = new Set();
    for (const x of [...folds]) { const u = x.parentNode === root ? under(x) : []; if (u.length) for (const y of u) hide.add(y); else { folds.delete(x); flag(x, 'v-fold', false); } }
    for (const x of kids()) { flag(x, 'v-hid', hide.has(x)); flag(x, 'v-fold', folds.has(x)); }
  }
  // These blocks shown, whatever they are folded into.
  function show(...els) {
    const had = folds.size;
    for (const x of [...folds]) if (under(x).some(y => els.includes(y))) folds.delete(x);
    if (folds.size !== had) refold(had);
  }
  function uncover() {
    refold();
    const r = folds.size ? range() : null, p = r && picked();
    if (!r) return;
    const a = p ? blockOf(p) : blockOf(r.startContainer), z = r.collapsed || p ? a : blockOf(r.endContainer);
    if (a && z && hidden(a) && hidden(z)) show(a, z);
  }
  function tell() { uncover(); h.state(); }
  // The heading of the section the caret is in that isn't folded yet (or, to unfold: the one it is at).
  function headNow() {
    const r = range();
    let x = r && (blockOf(picked() || r.startContainer));
    if (x && folds.has(x)) return x;
    for (let n = 7; x; x = x.previousElementSibling) if (level(x) && level(x) < n) { if (under(x).length) return x; n = level(x); }
    return null;
  }
  function fold(head = headNow(), on = !folds.has(head)) {
    if (!head || head.parentNode !== root || folds.has(head) === on || (on && !under(head).length)) return null;
    const had = folds.size, r = range(), u = on ? under(head) : [];
    if (on && r && u.some(x => r.intersectsNode(x))) caretAt(head, Infinity);
    if (on) folds.add(head); else folds.delete(head);
    refold(had || 1); h.state();
    return { on, head, n: u.length };
  }
  // All of them, but not a title that stands alone above the rest.
  function foldAll(on) {
    const had = folds.size, all = kids().filter(x => level(x) && under(x).length), top = Math.min(...all.map(level)), one = all.filter(x => level(x) === top).length === 1 && all.length > 1;
    folds.clear();
    if (on) for (const x of all) if (!one || level(x) !== top) folds.add(x);
    const r = range(), at = on && r && blockOf(picked() || r.startContainer);
    let to = at;
    for (const x of folds) if (at && under(x).includes(at)) { to = x; break; }
    if (at && to !== at) caretAt(to, Infinity);
    refold(had || folds.size); h.state();
    return all.length;
  }
  // The lines of the source that the folded headings are in, and back. (What is folded is the same in every view.)
  function foldLines() { sync(); return [...folds].map(at).filter(k => k >= 0).map(k => doc.blocks[k].a).sort((x, y) => x - y); }
  function setFolds(lines) {
    sync();
    const had = folds.size, want = new Set(lines), r = range(), here = r && blockOf(picked() || r.startContainer);
    folds.clear();
    if (want.size) doc.blocks.forEach((b, k) => { const x = want.has(b.a) && items[k] && items[k].el; if (x && under(x).length) folds.add(x); });
    const to = here && [...folds].find(x => under(x).includes(here));
    if (to) caretAt(to, Infinity);
    refold(had || folds.size);
  }
  // Deleting towards what is folded shows it first.
  root.addEventListener('beforeinput', e => {
    const r = folds.size && /^delete/.test(e.inputType) ? range() : null, line = r && r.collapsed && lineOf(r.startContainer), b = line && blockOf(line);
    if (!b) return;
    const n = measure(line, r.startContainer, r.startOffset), us = unitsIn(b), ahead = /Forward/.test(e.inputType);
    const x = ahead ? n === size(line) && line === us[us.length - 1] && b.nextElementSibling : !n && line === us[0] && b.previousElementSibling;
    if (x && x !== tail && hidden(x)) { e.preventDefault(); e.stopImmediatePropagation(); show(x); h.state(); }
  }, true);
  // The caret where the pointer is, unless that is in what is selected.
  function pointTo(x, y, target) {
    const r = range(), is = islandOf(target), on = b => x >= b.left - 1 && x <= b.right + 1 && y >= b.top && y <= b.bottom;
    if (tail && tail.contains(target)) return;
    if (r && !r.collapsed) { const some = cellsNow(r); if (some ? some.cells.some(c => c.contains(target)) : picked() ? picked().contains(target) : [...r.getClientRects()].some(on)) return; }
    root.focus({ preventScroll: true });
    if (is) { selectWhole(is); return; }
    if (target.tagName === 'IMG' && lineOf(target)) { pickPicture(target); return; }
    const q = D.caretPositionFromPoint ? D.caretPositionFromPoint(x, y) : D.caretRangeFromPoint(x, y), at = q && (q.offsetNode ? [q.offsetNode, q.offset] : [q.startContainer, q.startOffset]);
    if (at && root.contains(at[0]) && (at[0] === root || !S.locked(at[0]))) { select(at); inside(); }
  }
  // The blocks the caret or the selection is in, marked: in focus mode the others are dimmed.
  let near = [];
  function mark(show) {
    const r = show && range(), a = r && r.collapsed && blockOf(r.startContainer), p = picked(), part = show && root.querySelector('.v-open');
    if (show && !r && !part) { if (near.some(x => x.isConnected)) return; }
    const now = part ? [blockOf(part)] : !r ? [] : p ? [blockOf(p)] : a ? [a] : kids().filter(x => r.intersectsNode(x));
    for (const x of near) if (!now.includes(x)) { x.classList.remove('v-now'); if (!x.className) x.removeAttribute('class'); }
    for (const x of now) x.classList.add('v-now');
    near = now;
  }
  return {
    mark, same, headings,
    find: finder({ root, pane, S, tail: () => tail, text: () => text, act, newStep, partAt, setPart, each, join, shown: n => { const b = blockOf(n); if (b && hidden(b)) { show(b); h.state(); } } }),
    select: r => { root.focus({ preventScroll: true }); select([r.startContainer, r.startOffset], [r.endContainer, r.endOffset]); },
    removeSelected: () => { act(() => remove(range())); }, picture: near => picture(near), pickPicture, setPicture, altOf, srcOf, pointTo, pasteIn,
    // One change to a table: {t, b: {r, R, c, C}, to}. The caret goes with it.
    table: (what, on) => { root.focus({ preventScroll: true }); act(() => alter(what, on)); },
    tableOf: n => tableOf(n), rowsOf: T.rowsOf, spotIn: T.spotIn, toCell: el => { root.focus({ preventScroll: true }); caretAt(el, Infinity); },
    fold, foldAll, foldLines, setFolds, show: n => { const b = blockOf(n); if (b) show(b); }, folded: el => folds.has(el), foldable: el => el.parentNode === root && under(el).length > 0, hasFolds: () => folds.size > 0, blockOf,
    pick: el => { root.focus({ preventScroll: true }); if (el.parentNode && !(tail && tail.contains(el))) selectWhole(el); },
    goToLine: el => { const l = lineOf(el); if (l) show(blockOf(l)); if (l) { root.focus({ preventScroll: true }); caretAt(l, 0); } },
    insertPart, open, update, cmd, state, undo, redo, sourcePos, goTo, reveal, answer, insert: insertMd,
    flush: () => { sync(); finish(true); },
    partAt, partEl, noteEl, setPart, dropPart, toPart, newStep, setSource,
    lineEl: el => { const l = lineOf(el.parentNode); return l && kind(l) !== 'cell' && kind(l) !== 'title' ? boxOf(l) : l ? l.closest('.table-wrap,.callout') : islandOf(el) || el; },
    leave: () => { sync(); finish(true); on = false; },
    enter: () => { on = true; },
    // (the caret where it last was)
    focus: () => {
      const had = range(), was = spot;
      root.focus({ preventScroll: true });
      again();
      if (!had && was) putCaret(was);
      if (!range()) select(locate(unitsIn(root.firstElementChild)[0], 0));
      inside();
    },
    has: n => root.contains(n),
    text: () => text,
    caretRange: () => { const r = range(); if (r) return r.cloneRange(); const p = spot && placeOf(spot.a), x = p && D.createRange(); if (x) x.setStart(...p); return x || null; },
    selected: () => { const r = range(); return r && !r.collapsed ? r : null; }, taken,
    elementAt: line => { const k = lineBlock(line); if (k >= 0) show(items[k].el); return k < 0 ? null : items[k].el; },
    lineAt: y => { const k = items.findIndex(x => x.el.getBoundingClientRect().bottom > y); return k < 0 ? 0 : doc.blocks[k].a; },
    line: () => text.slice(0, placeIn(caret() || spot)).split('\n').length - 1,
  };
}
