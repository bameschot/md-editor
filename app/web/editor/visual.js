/* The Visual view: the rendered page itself is edited, and the Markdown follows.

   The Markdown text stays the document. The page shown here is MD.parse() of it, one element per
   top-level block, in a contenteditable element. Text, paragraphs and headings are edited in place;
   every other block (lists, tables, code, diagrams …) is shown as in the preview and not editable
   yet: it can be selected and deleted whole.

   - The browser types, corrects and composes inside one block by itself: phones' keyboards and input
     methods only work that way. Whatever crosses blocks or changes their structure (Enter, joining,
     formatting, pasting, deleting several blocks) is done here, in `beforeinput`.
   - After every change sync() looks at which blocks the page's elements changed in (a MutationObserver
     says so), has mdwrite.js write those into the source, and hands the changed range on. It doesn't
     matter who changed the page, so a browser that does something unexpected is still followed.
   - What can't be written is taken back: page and source never disagree.
   - A change from elsewhere (undo, a command, another tab) comes in with update(): only blocks that
     differ are drawn again.

   Empty paragraphs aren't in the Markdown: they stay on the page until something is typed or the
   document is drawn again. */
import { MD } from './md.js';
import { elements, editable, replaceBlocks, shape, HOLDER } from './mdwrite.js';

const TEXT = /^(?:P|H[1-6])$/;
const MARKS = { bold: ['STRONG', 'B'], italic: ['EM', 'I'], strike: ['DEL', 'S', 'STRIKE'], highlight: ['MARK'], code: ['CODE'] };
const FORMATS = { formatBold: 'bold', formatItalic: 'italic', formatStrikeThrough: 'strike' };
const keyOf = html => html.replace(/ data-(?:line|ln)="\d+"/g, '');
const isEl = n => !!n && n.nodeType === 1;
const isText = n => !!n && n.nodeType === 3;
const TOGETHER = 1000;                          // ms between two keys that Undo takes back together
const UNDOS = 500;

/* h, what the page around it does:
   root: the contenteditable element; pane: what scrolls. opts(): the options pages are parsed with.
   change(before, {start, end, text}, after): the text changed here. decorate(el): draw the pictures and
   diagrams in an element. state(): the caret moved, or what it stands in changed. follow(a, newTab): open a
   link. askLink({text, href, has}): resolves to {text, href}, {remove: true} or null. refused(): a change
   that Markdown can't hold was taken back. mac: ⌘ instead of Ctrl. */
export function createVisual(h) {
  const { root, pane } = h, D = root.ownerDocument;
  let text = '', doc = { blocks: [] }, o = {}, tail = null, tailKey = '';
  let items = [];                               // {el, key, line, fixed} for each of doc.blocks, in order
  let undos = [], redos = [], last = null;      // {at, del, ins, before, after}; `last`: the entry still being added to
  let pre = null;                               // the caret before the change being made
  let composing = false, waiting = null;        // an outside change that came while composing
  let turn = 0;                                 // counts syncs, but a word being composed is one: Undo takes back whole turns
  let on = false;

  /* ---------- Which blocks changed ---------- */
  const dirty = new Set();
  let moved = false;                            // blocks were added or removed
  const seen = new MutationObserver(note);
  seen.observe(root, { childList: true, characterData: true, subtree: true });
  function note(list) {
    for (const r of list) {
      if (r.target === root) { moved = true; continue; }
      const b = blockOf(r.target);
      if (b && !isFixed(b)) dirty.add(b);
    }
  }
  // A change of the page that is not a change of the document.
  function quiet(fn) { note(seen.takeRecords()); try { return fn(); } finally { seen.takeRecords(); } }

  // The child of the root that holds a node.
  function blockOf(n) { while (n && n.parentNode !== root) n = n.parentNode; return isEl(n) ? n : null; }
  const isFixed = el => el.contentEditable === 'false';
  const canType = el => !!el && !isFixed(el) && TEXT.test(el.tagName);
  const isBlank = el => canType(el) && !el.querySelector('img,sup') && !el.textContent.replaceAll(HOLDER, '').trim();
  const at = el => items.findIndex(x => x.el === el);
  const kids = () => [...root.children].filter(x => x !== tail);
  const make = (tag = 'p') => { const p = D.createElement(tag); p.append(D.createElement('br')); return p; };

  /* ---------- Drawing ---------- */
  function draw(b) {
    const made = elements(b.html);
    let el = made[0];
    if (made.length !== 1) { el = D.createElement('div'); el.append(...made); }
    const free = made.length === 1 && TEXT.test(el.tagName) && !b.hidden && editable([el], { ...o, defs: doc.defs });
    el = D.importNode(el, true);
    for (const x of [el, ...el.querySelectorAll('[id]')]) x.removeAttribute('id');     // (the preview has them)
    if (!free) el.contentEditable = 'false';
    else {
      for (const x of el.querySelectorAll('sup')) x.contentEditable = 'false';
      if (!el.childNodes.length) el.append(D.createElement('br'));
    }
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
    const all = doc.blocks.map(b => b.html).join('').length, notes = doc.html && doc.html.length > all ? doc.html.slice(all) : '';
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
    if (!canType(k[k.length - 1])) root.insertBefore(make(), tail);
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
    items = [...old.slice(0, a), ...doc.blocks.slice(a, n - z).map(draw), ...old.slice(m - z)];
    const own = new Set(old.map(x => x.el));
    const now = kids().filter(el => own.has(el) || (isBlank(el) && !dirty.has(el)));     // empty paragraphs beside unchanged blocks stay
    const from = a ? now.indexOf(old[a - 1].el) + 1 : 0, to = z ? now.indexOf(old[m - z].el) : now.length;
    arrange([...now.slice(0, from), ...items.slice(a, n - z).map(x => x.el), ...now.slice(to), ...(tail ? [tail] : [])]);
    ends();
    dirty.clear(); moved = false;
  }

  /* ---------- The caret ---------- */
  // Places in a block are counted: a character, a line break, a picture and a footnote's number are one each.
  const single = n => n.tagName === 'BR' || n.tagName === 'IMG' || n.contentEditable === 'false';
  const len = n => (isText(n) ? n.data.replaceAll(HOLDER, '').length : single(n) ? 1 : [...n.childNodes].reduce((s, c) => s + len(c), 0));
  function measure(el, node, off) {
    let n = isText(node) ? node.data.slice(0, off).replaceAll(HOLDER, '').length : [...node.childNodes].slice(0, off).reduce((s, c) => s + len(c), 0);
    for (; node !== el; node = node.parentNode) for (let p = node.previousSibling; p; p = p.previousSibling) n += len(p);
    return n;
  }
  function locate(el, n) {
    let left = n, spot = null;
    (function walk(e) {
      for (const c of e.childNodes) {
        if (isText(c)) {
          const l = len(c);
          if (left <= l) {
            let k = 0;
            for (let s = left; k < c.data.length && (s > 0 || c.data[k] === HOLDER); k++) if (c.data[k] !== HOLDER) s--;
            spot = [c, k]; return true;
          }
          left -= l;
        } else if (single(c)) {
          if (!left) { spot = [e, [...e.childNodes].indexOf(c)]; return true; }
          left--;
        } else if (walk(c)) return true;
      }
      return false;
    })(el);
    if (spot) return spot;
    const z = el.lastChild;                     // the end, before a <br> that only holds an empty line open
    return [el, el.childNodes.length - (z && z.nodeName === 'BR' && (!z.previousSibling || z.previousSibling.nodeName === 'BR') ? 1 : 0)];
  }
  function range() {
    const s = D.getSelection();
    if (!s || !s.rangeCount) return null;
    const r = s.getRangeAt(0);
    return root.contains(r.startContainer) && root.contains(r.endContainer) ? r : null;
  }
  // {k, n}: n places into block k of the source. In an empty paragraph, which has none, {k, empty: true}: after block k.
  function pointOf(node, off) {
    let el = blockOf(node);
    if (node === root) { el = root.childNodes[off] || root.lastElementChild; node = el; off = 0; }
    if (!el) return null;
    let k = at(el);
    if (k >= 0) return { k, n: isFixed(el) ? 0 : measure(el, node, off) };
    for (let p = el; p && k < 0; p = p.previousElementSibling) k = at(p);
    return { k, empty: true };
  }
  // {a, z}: the ends of the selection; {pick}: a block selected whole.
  const caret = () => { const el = picked(), r = range(); return el ? { a: { k: at(el), n: 0 }, pick: true } : r && { a: pointOf(r.startContainer, r.startOffset), z: pointOf(r.endContainer, r.endOffset) }; };
  function placeOf(p) {
    if (!p) return null;
    const x = items[Math.max(0, Math.min(p.k, items.length - 1))], el = x ? x.el : root.firstElementChild;
    if (!el) return null;
    if (p.empty) {
      const next = p.k < 0 ? root.firstElementChild : el.nextElementSibling;
      if (next && at(next) < 0 && canType(next)) return [next, 0];
      return canType(el) ? locate(el, p.k < 0 ? 0 : Infinity) : null;
    }
    if (!canType(el)) return [root, [...root.childNodes].indexOf(el)];
    return locate(el, p.k >= items.length ? Infinity : p.n);
  }
  function putCaret(c) {
    const x = c && c.pick && items[c.a.k];
    if (x && x.fixed) { selectWhole(x.el); return; }
    const a = c && placeOf(c.a), z = c && placeOf(c.z || c.a);
    if (a && z) select(a, z);
  }
  function select(a, z = a) {
    const s = D.getSelection();
    if (s) s.setBaseAndExtent(a[0], a[1], z[0], z[1]);
  }
  const caretAt = (el, n) => select(locate(el, n));
  function selectWhole(el) { const k = [...root.childNodes].indexOf(el); select([root, k], [root, k + 1]); }
  // The block selected whole, if one that can't be typed in is.
  function picked() {
    const r = range();
    if (!r || r.startContainer !== root || r.endContainer !== root || r.endOffset !== r.startOffset + 1) return null;
    const el = root.childNodes[r.startOffset];
    return isEl(el) && el !== tail && isFixed(el) ? el : null;
  }
  // Some browsers put the caret beside the blocks, in the root itself: then into the block there.
  function inside() {
    const r = range();
    if (!r || !r.collapsed || r.startContainer !== root) return;
    const k = [...root.childNodes], at0 = Math.min(r.startOffset, k.length - 1);
    const el = canType(k[at0]) ? k[at0] : canType(k[at0 - 1]) ? k[at0 - 1] : null;
    if (el) select(el === k[at0] && r.startOffset <= at0 ? locate(el, 0) : locate(el, Infinity));
  }
  function reveal() {
    const r = range();
    if (!r) return;
    let b = r.getBoundingClientRect();
    if (!b.height && !b.top) { const el = isEl(r.startContainer) && r.startContainer !== root ? r.startContainer : blockOf(r.startContainer); if (el) b = el.getBoundingClientRect(); }
    const p = pane.getBoundingClientRect();
    if (b.top < p.top + 8) pane.scrollTop -= p.top + 48 - b.top; else if (b.bottom > p.bottom - 24) pane.scrollTop += b.bottom - p.bottom + 72;
  }

  /* ---------- From the page to the Markdown ---------- */
  // What browsers leave behind when they change several blocks or styles themselves, put right.
  function clean() {
    const odd = [...root.childNodes].some(n => !isEl(n) || (!isFixed(n) && !canType(n)));
    const styled = [...dirty].filter(b => b.parentNode === root && b.querySelector('span[style],font,p,div,h1,h2,h3,h4,h5,h6'));
    if (!odd && !styled.length) return;
    const c = caret();
    let run = null;
    if (odd) for (const n of [...root.childNodes]) {
      if (isEl(n) && (isFixed(n) || canType(n))) { run = null; continue; }
      if (isText(n) && !n.data.trim()) { n.remove(); continue; }
      if (isEl(n) && n.tagName === 'DIV') { const p = D.createElement('p'); p.append(...n.childNodes); n.replaceWith(p); dirty.add(p); run = null; continue; }
      if (!run) { run = D.createElement('p'); n.before(run); }
      run.append(n);
    }
    for (const b of styled) for (const x of b.querySelectorAll('span[style],font,p,div,h1,h2,h3,h4,h5,h6')) if (x.isContentEditable && !x.className) x.replaceWith(...x.childNodes);
    putCaret(c);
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
    if (!composing && !composed) turn++;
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
    quiet(ends);
    h.state();
  }
  // Browsers type a no-break space where a plain one wouldn't show. Unless the block had some of its own, they are spaces.
  const NBSP = /\u00a0/g;
  function plain(els, i, n) {
    if (!els.some(e => e.textContent.includes('\u00a0')) || doc.blocks.slice(i, i + n).some(b => b.html.includes('\u00a0'))) return els;
    return els.map(e => {
      const c = e.cloneNode(true), w = D.createTreeWalker(c, 4);
      while (w.nextNode()) w.currentNode.data = w.currentNode.data.replace(NBSP, ' ');
      return c;
    });
  }
  function write({ i, n, els }, kind) {
    let full = els.filter(e => !isBlank(e) && shape([e]) !== '[]');            // (empty ones aren't written)
    let r = replaceBlocks(text, doc, i, n, plain(full, i, n), o), drawn = false;
    // Two lists that meet, now that what stood between them is gone, become one.
    const a = items[i - 1], z = items[i + n];
    if (!r && !full.length && a && z && /^[UO]L$/.test(a.el.tagName) && a.el.tagName === z.el.tagName) {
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
    text = next; doc = r.doc;
    const made = drawn ? doc.blocks.slice(i, i + r.count).map(draw) : null;
    if (drawn) quiet(() => {
      const before = els.length ? els[els.length - 1].nextSibling : was[i + n] ? was[i + n].el : tail;
      for (const x of made) root.insertBefore(x.el, before);
      for (const e of els) e.remove();
    });
    items = doc.blocks.map((b, k) => {
      if (k >= i && k < i + r.count) return made ? made[k - i] : { el: full[k - i], key: keyOf(b.html), line: b.a, fixed: isFixed(full[k - i]) };
      return was[k < i ? k : k - r.count + n];
    });
    for (const e of els) dirty.delete(e);
    if (drawn) quiet(() => { ends(); putCaret(c); });
    // Others that show something else now: contents, footnote numbers.
    doc.blocks.forEach((b, k) => {
      if ((k >= i && k < i + r.count) || dirty.has(items[k].el) || items[k].key === keyOf(b.html)) return;
      const x = draw(b);
      quiet(() => items[k].el.replaceWith(x.el));
      items[k] = x;
    });
    return true;
  }

  /* ---------- Undo ---------- */
  function smallest(a, b) {
    let s = 0, e = 0;
    const m = Math.min(a.length, b.length);
    while (s < m && a[s] === b[s]) s++;
    while (e < m - s && a[a.length - 1 - e] === b[b.length - 1 - e]) e++;
    return { at: s, del: a.slice(s, a.length - e), ins: b.slice(s, b.length - e) };
  }
  function record(r, next, kind) {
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
    queueMicrotask(() => { l.after = l.entry.after = caret(); });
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
    reveal(); h.state();
  }
  const undo = () => step(undos, redos, true), redo = () => step(redos, undos, false);

  /* ---------- Changing the page ---------- */
  // One change made here: the caret before it is kept for Undo.
  function act(fn) { inside(); note(seen.takeRecords()); sync(); pre = caret(); fn(); sync(); reveal(); }
  // A block's leftovers after a part was taken out: no empty marks, and a <br> to hold an empty line open.
  function tidy(el) {
    for (const x of [...el.querySelectorAll('strong,b,em,i,del,s,strike,mark,code,a,span')].reverse()) if (!x.childNodes.length || (!x.textContent && !x.querySelector('img,br'))) x.remove();
    el.normalize();
    if (!el.childNodes.length || (el.childNodes.length === 1 && isText(el.firstChild) && !el.firstChild.data)) el.replaceChildren(D.createElement('br'));
    return el;
  }
  const span = (a, b) => { const r = D.createRange(); r.setStart(...a); r.setEnd(...b); return r; };
  const endOf = el => locate(el, Infinity);
  // The blocks a range reaches: the first and last child of the root, and whether each is in it whole.
  function reach(r) {
    const all = [...root.childNodes], side = (n, off, end) => {
      if (n === root) return { i: end ? off - 1 : off, whole: true };
      const el = blockOf(n), i = all.indexOf(el);
      if (canType(el)) return { i, whole: false };
      const w = D.createRange(); w.selectNodeContents(el);
      return { i, whole: end ? r.compareBoundaryPoints(Range.END_TO_END, w) >= 0 : r.compareBoundaryPoints(Range.START_TO_START, w) <= 0, part: true };
    };
    return { all, a: side(r.startContainer, r.startOffset, false), z: side(r.endContainer, r.endOffset, true) };
  }
  const crosses = r => { const a = blockOf(r.startContainer); return !canType(a) || a !== blockOf(r.endContainer); };
  // Take out what a range holds. Text left on both sides is joined; the caret stays there. A block that can't
  // be typed in goes only when all of it is selected. Whether there is a paragraph to type in then.
  function remove(r) {
    // (three clicks select a paragraph up to the start of the next one, which is not meant)
    const past = blockOf(r.endContainer);
    if (canType(past) && past !== blockOf(r.startContainer) && !measure(past, r.endContainer, r.endOffset)) r.setEnd(root, [...root.childNodes].indexOf(past));
    if (r.collapsed) return true;
    const { all, a, z } = reach(r);
    if (a.i === z.i && !crosses(r)) {
      const el = all[a.i], n = measure(el, r.startContainer, r.startOffset);
      r.deleteContents(); caretAt(tidy(el), n);
      return true;
    }
    if (a.i === z.i && a.part && !(a.whole && z.whole)) return false;       // inside a table, say
    const first = all[a.i], end = all[z.i], S = canType(first) ? first : null;
    let E = canType(end) && end !== S ? end : null;
    let n = S && !a.whole ? measure(S, r.startContainer, r.startOffset) : 0;
    const from = !a.whole && S ? [r.startContainer, r.startOffset] : null, to = !z.whole && E ? [r.endContainer, r.endOffset] : null;
    if (to) { span([E, 0], to).deleteContents(); tidy(E); }
    if (from) { span(from, [S, S.childNodes.length]).deleteContents(); tidy(S); }
    for (let k = a.i; k <= z.i; k++) {
      const x = all[k];
      if (x === tail || (x === first && !a.whole) || (x === end && !z.whole)) continue;
      x.remove();
    }
    if (E && !E.parentNode) E = null;
    const keep = S && S.parentNode ? S : null;
    if (keep && E) {
      if (isBlank(keep) && !isBlank(E)) { keep.remove(); caretAt(E, 0); return true; }
      join(keep, E); caretAt(keep, n); return true;
    }
    if (keep || E) { caretAt(keep || E, keep ? n : 0); return true; }
    const p = make();
    root.insertBefore(p, a.whole ? root.childNodes[a.i] || null : root.childNodes[a.i + 1] || null);
    caretAt(p, 0);
    return true;
  }
  function trimBreak(el) { const z = el.lastChild; if (z && z.nodeName === 'BR') z.remove(); }
  function oneLine(el) { for (const x of el.querySelectorAll('br')) if (x.nextSibling || x.parentNode !== el) x.replaceWith(' '); }
  // Block b's content put at the end of block a, which keeps what it is.
  function join(a, b) {
    trimBreak(a);
    if (isBlank(b)) trimBreak(b);
    a.append(...b.childNodes);
    b.remove();
    if (a.tagName !== 'P') oneLine(a);
    tidy(a);
  }
  function setTag(el, tag) {
    if (el.tagName === tag.toUpperCase()) return el;
    const x = D.createElement(tag);
    x.append(...el.childNodes);
    if (tag !== 'p') oneLine(x);
    el.replaceWith(x);
    return tidy(x);
  }
  // Backspace at the start of a block, Delete at its end.
  function joinBack(el) {
    const p = el.previousElementSibling;
    if (!p) { if (el.tagName !== 'P') caretAt(setTag(el, 'p'), 0); return; }
    if (isFixed(p)) { selectWhole(p); return; }
    if (isBlank(p)) { p.remove(); caretAt(el, 0); return; }
    if (isBlank(el)) { el.remove(); select(endOf(p)); return; }
    const n = len(p) - (p.lastChild.nodeName === 'BR' ? 1 : 0);
    join(p, el); caretAt(p, n);
  }
  function joinNext(el) {
    const x = el.nextElementSibling;
    if (!x || x === tail) return;
    if (isFixed(x)) { if (isBlank(el)) el.remove(); selectWhole(x); return; }
    if (isBlank(el)) { el.remove(); caretAt(x, 0); return; }
    if (isBlank(x)) { x.remove(); return; }
    const n = len(el) - (el.lastChild.nodeName === 'BR' ? 1 : 0);
    join(el, x); caretAt(el, n);
  }
  function addAfter(el, before) { const p = make(); if (before) el.before(p); else el.after(p); caretAt(p, 0); }
  function split() {
    const island = picked();
    if (island) { addAfter(island); return; }
    let r = range();
    if (!r || (!r.collapsed && !remove(r))) return;
    r = range();
    const el = r && blockOf(r.startContainer);
    if (!canType(el)) return;
    const n = measure(el, r.startContainer, r.startOffset);
    if (!n && !isBlank(el)) { addAfter(el, true); caretAt(el, 0); return; }
    const rest = span([r.startContainer, r.startOffset], [el, el.childNodes.length]).extractContents();
    const x = D.createElement('p');
    x.append(rest);
    tidy(el); tidy(x);
    el.after(x);
    const y = isBlank(x) ? x : setTag(x, el.tagName.toLowerCase());
    if (isBlank(y)) y.replaceChildren(D.createElement('br'));
    caretAt(y, 0);
  }
  function lineBreak() {
    let r = range();
    if (!r || picked()) return;
    const el = blockOf(r.startContainer);
    if (canType(el) && el.tagName !== 'P') { split(); return; }               // (a heading is one line)
    if (!r.collapsed && !remove(r)) return;
    r = range();
    const b = r && blockOf(r.startContainer);
    if (!canType(b)) return;
    const br = D.createElement('br');
    r.insertNode(br);
    const n = measure(b, br.parentNode, [...br.parentNode.childNodes].indexOf(br)) + 1;
    if (len(b) === n) b.append(D.createElement('br'));                        // the new line is there, though empty
    b.normalize();
    caretAt(b, n);
  }
  // Text at the caret (what was selected is gone). Blank lines start new paragraphs, line ends new lines.
  function insert(s) {
    if (picked()) addAfter(picked());
    let r = range();
    if (!r || (!r.collapsed && !remove(r))) return;
    s.replace(/\r\n?/g, '\n').replaceAll(HOLDER, '').replace(/^\n+|\n+$/g, '').split(/\n[ \t]*\n\s*/).forEach((para, k) => {
      if (k) split();
      para.split('\n').forEach((line, j) => {
        if (j) lineBreak();
        r = range();
        const el = blockOf(r.startContainer);
        if (!line || !canType(el)) return;
        if (isBlank(el)) { el.replaceChildren(D.createTextNode(line)); caretAt(el, line.length); return; }
        const n = measure(el, r.startContainer, r.startOffset);
        r.insertNode(D.createTextNode(line)); el.normalize(); caretAt(el, n + line.length);
      });
    });
  }

  /* ---------- Marks ---------- */
  const markOf = (n, tags) => { for (n = isEl(n) ? n : n.parentNode; n && n !== root; n = n.parentNode) if (tags.includes(n.tagName)) return n; return null; };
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
  // The pieces of a range that can carry a mark, by block: texts (cut at the range's ends) and pictures.
  function pieces(r) {
    const out = new Map();
    if (isText(r.endContainer) && r.endOffset < r.endContainer.length) { const n = r.endContainer, e = r.endOffset, s = [r.startContainer, r.startOffset]; n.splitText(e); r.setStart(...s); r.setEnd(n, e); }
    if (isText(r.startContainer) && r.startOffset) {
      const whole = r.endContainer === r.startContainer, n = r.startContainer.splitText(r.startOffset), z = whole ? [n, n.length] : [r.endContainer, r.endOffset];
      r.setStart(n, 0); r.setEnd(...z);
    }
    for (const el of kids()) {
      if (!canType(el) || !r.intersectsNode(el)) continue;
      const list = [], w = D.createTreeWalker(el, 5);                         // elements and texts
      while (w.nextNode()) {
        const n = w.currentNode;
        if (!(isText(n) ? n.data : n.tagName === 'IMG') || !n.parentNode.isContentEditable) continue;
        const q = D.createRange();
        if (isText(n)) q.selectNodeContents(n); else q.selectNode(n);
        if (r.compareBoundaryPoints(Range.START_TO_START, q) <= 0 && r.compareBoundaryPoints(Range.END_TO_END, q) >= 0) list.push(n);
      }
      if (list.length) out.set(el, list);
    }
    return out;
  }
  // The mark put around these pieces of block `el`, as few and as far out as they allow: `**one *two***`.
  function wrap(el, list, tag) {
    const all = new Set(list), leaves = n => (n.childNodes.length ? [...n.childNodes].flatMap(leaves) : [n]);
    const tops = [];
    for (let n of list) {
      const code = tag !== 'code' && markOf(n, MARKS.code);
      if (code && !leaves(code).every(x => all.has(x))) { isolate(code, n); n = code; }     // (a mark goes around code)
      while (n.parentNode !== el && leaves(n.parentNode).every(x => all.has(x) || (isText(x) && !x.data))) n = n.parentNode;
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
    act(() => {
      const c = caret(), by = pieces(r), all = [...by.values()].flat();
      const words = all.filter(n => isText(n) && n.data.trim()), off = words.length > 0 && words.every(n => markOf(n, tags));
      for (const [el, list] of by) {
        const put = name === 'code' ? list.filter(isText) : list;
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
    const r = range(), el = blockOf(r.startContainer);
    if (!canType(el)) return;
    quiet(() => {
      const hold = D.createTextNode(HOLDER), m = markOf(r.startContainer, tags);
      if (isBlank(el)) { const z = el.lastChild; if (z && z.nodeName === 'BR') z.remove(); }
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
    h.state();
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
        const el = blockOf(n);
        n.data = n.data.replaceAll(HOLDER, '');
        if (el && canType(el)) { for (let p = n.parentNode; p !== el && !p.textContent && !p.querySelector('br,img'); ) { const q = p.parentNode; p.remove(); p = q; } if (isBlank(el) && !el.querySelector('br')) el.append(D.createElement('br')); }
      }
      if (r && here === null) putCaret(c);
    });
  }

  /* ---------- Links ---------- */
  function linkHere() {
    const r = range();
    if (!r) return null;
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
  // An address as people type it: a site without https://, a mail address without mailto:.
  const address = s => {
    s = s.trim();
    if (/^[\w.+-]+@[\w-]+(\.[\w-]+)+$/.test(s)) return 'mailto:' + s;
    if (/^(?:www\.|(?:[a-z0-9-]+\.)+(?:com|org|net|io|dev|app|edu|gov|eu|info|nl|de|uk|fr|be)(?=[/?#]|$))/i.test(s)) return 'https://' + s;
    return s;
  };
  async function link() {
    sync();
    const r = range();
    if (!r || picked()) return;
    const a = linkHere(), el = blockOf(r.startContainer);
    if (!canType(el) || crosses(r)) { h.refused('Select text in one paragraph to make it a link.'); return; }
    const c = caret(), before = text, sel = a ? a.textContent : r.toString();
    const v = await h.askLink({ text: sel, href: a ? hrefOf(a) : /^(https?:\/\/|www\.)\S+$/.test(sel.trim()) ? sel.trim() : '', has: !!a });
    root.focus({ preventScroll: true });
    if (text !== before) return;                // changed meanwhile, elsewhere
    putCaret(c);
    if (v) act(() => setLink(v));
  }
  function setLink(v) {
    const a = linkHere();
    if (v.remove) { if (a) { const el = blockOf(a), c = caret(); unwrap(a); tidy(el); putCaret(c); } return; }
    const href = address(v.href || '');
    if (!href) return;
    const show = (v.text || '').trim() || href;
    // The caret goes behind the link, where what is typed doesn't belong to it.
    const behind = x => { const t = D.createTextNode(HOLDER); x.after(t); select([t, 1]); held = true; };
    if (a) { setHref(a, href); if (a.textContent !== show) a.replaceChildren(show); behind(a); return; }
    const r = range(), el = blockOf(r.startContainer);
    let made = null;
    if (!r.collapsed && r.toString() === v.text) {                            // the text keeps its marks
      for (const [b, list] of pieces(r)) {
        for (const x of list) { const old = markOf(x, ['A']); if (old) { isolate(old, x); unwrap(old); } }
        const box = made = D.createElement('a'); setHref(box, href);
        const whole = span([list[0], 0], [list[list.length - 1], len(list[list.length - 1])]);
        const code = markOf(whole.startContainer, MARKS.code);
        if (code && code.contains(whole.endContainer)) { isolate(code, list[0]); code.replaceWith(box); box.append(code); }
        else { box.append(whole.extractContents()); whole.insertNode(box); }
        tidy(b);
      }
    } else {
      if (!r.collapsed) r.deleteContents();
      const x = made = D.createElement('a'); setHref(x, href); x.append(show);
      if (isBlank(el)) el.replaceChildren(x); else range().insertNode(x);
      tidy(el);
    }
    if (made && made.isConnected) behind(made);
  }

  /* ---------- What the browser is about to do ---------- */
  function target(e) {
    const t = e.getTargetRanges ? e.getTargetRanges()[0] : null;
    if (!t || !root.contains(t.startContainer) || !root.contains(t.endContainer)) return range();
    const r = D.createRange();
    r.setStart(t.startContainer, t.startOffset); r.setEnd(t.endContainer, t.endOffset);
    return r;
  }
  root.addEventListener('beforeinput', e => {
    const t = e.inputType;
    const mine = fn => { e.preventDefault(); act(fn); };
    if (t === 'historyUndo') { e.preventDefault(); undo(); return; }
    if (t === 'historyRedo') { e.preventDefault(); redo(); return; }
    if (FORMATS[t]) { e.preventDefault(); toggle(FORMATS[t]); return; }
    if (t === 'insertParagraph') { mine(split); return; }
    if (t === 'insertLineBreak') { mine(lineBreak); return; }
    inside();
    const sel = range();
    if (!sel) return;
    if (/^delete/.test(t)) {
      if (t === 'deleteByDrag') { e.preventDefault(); return; }
      if (held) letGo(true);
      const now = range();
      if (!now.collapsed) { if (crosses(now)) mine(() => remove(range())); else pre = caret(); return; }
      const el = blockOf(now.startContainer);
      if (!canType(el)) { e.preventDefault(); return; }
      const n = measure(el, now.startContainer, now.startOffset), size = isBlank(el) ? 0 : len(el);
      if (/Backward$/.test(t) && !n) { mine(() => joinBack(el)); return; }
      if (/Forward$/.test(t) && n >= size) { mine(() => joinNext(el)); return; }
      pre = caret();
      return;
    }
    if (/^insert(?:Text|CompositionText|FromComposition|ReplacementText)$/.test(t)) {
      const r = target(e) || sel;
      if (!crosses(r) || !e.cancelable) { pre = pre && composing ? pre : caret(); return; }
      mine(() => insert(e.data || (e.dataTransfer && e.dataTransfer.getData('text/plain')) || ''));
      return;
    }
    e.preventDefault();                         // lists, colours, dropped text …: not here, or not yet
  });
  root.addEventListener('input', e => sync(/^insert/.test(e.inputType || '') ? 'type' : /^delete/.test(e.inputType || '') ? 'delete' : ''));
  root.addEventListener('compositionstart', () => {
    const r = range();
    if (picked()) act(() => addAfter(picked())); else if (r && !r.collapsed && crosses(r)) act(() => remove(range()));
    composing = true; turn++; pre = caret();
  });
  root.addEventListener('compositionend', () => {
    composing = false;
    setTimeout(() => {                          // (some browsers change the text once more after this)
      if (composing) return;
      if (waiting) { const w = waiting; waiting = null; update(...w); return; }
      sync('type', true); letGo();
    }, 0);
  });
  root.addEventListener('paste', e => {
    const f = e.clipboardData;
    if (!f || f.files.length) return;           // (pictures: the page around this takes them)
    e.preventDefault();
    const s = f.getData('text/plain');
    if (s) act(() => insert(s));
  });
  root.addEventListener('dragstart', e => e.preventDefault());
  root.addEventListener('drop', e => { if (!e.dataTransfer.types.includes('Files')) e.preventDefault(); });

  const KEYS = { b: 'bold', i: 'italic', e: 'code', k: 'link' };
  const SHIFT = { KeyX: 'strike', KeyH: 'highlight' };
  const ALT = { Digit0: 'p', Digit1: 'h1', Digit2: 'h2', Digit3: 'h3' };
  root.addEventListener('keydown', e => {
    if (e.isComposing || e.keyCode === 229 || e.defaultPrevented) return;
    const mod = h.mac ? e.metaKey : e.ctrlKey, k = e.key.toLowerCase();
    const run = fn => { e.preventDefault(); fn(); };
    if (mod && !e.altKey && k === 'z') { run(e.shiftKey ? redo : undo); return; }
    if (mod && !e.altKey && !e.shiftKey && !h.mac && k === 'y') { run(redo); return; }
    const c = !mod ? null : !e.altKey && !e.shiftKey ? KEYS[k] : !e.altKey ? SHIFT[e.code] : !e.shiftKey ? ALT[e.code] : null;
    if (c) { run(() => cmd(c)); return; }
    const el = picked();
    if (!el || mod) return;
    if (e.key === 'Backspace' || e.key === 'Delete') run(() => act(() => remove(range())));
    else if (e.key === 'Enter') run(() => act(() => addAfter(el, e.shiftKey)));
    else if ((e.key === 'ArrowUp' || e.key === 'ArrowLeft') && !e.shiftKey && !el.previousElementSibling) run(() => act(() => addAfter(el, true)));
  });
  root.addEventListener('mousedown', e => {
    const a = e.target.closest('a[href]');
    if (a && (h.mac ? e.metaKey : e.ctrlKey)) e.preventDefault();             // (the click opens it)
  });
  root.addEventListener('click', e => {
    const a = e.target.closest('a[href]');
    if (a) { e.preventDefault(); if ((h.mac ? e.metaKey : e.ctrlKey) || a.closest('[contenteditable=false]')) { h.follow(a, false); return; } }
    const el = blockOf(e.target);
    if (!el || el === tail || !isFixed(el)) return;
    const box = e.target.closest('input[type=checkbox][data-line]');
    if (box) { tick(el, box); return; }
    if (e.target.closest('summary,button')) return;
    const s = D.getSelection();
    if (s && !s.isCollapsed && !picked()) return;                             // text selected in it, to copy
    root.focus({ preventScroll: true });
    selectWhole(el);
  });
  // A task's box: one character of the source.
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
  D.addEventListener('selectionchange', () => {
    if (!on) return;
    const el = picked();
    for (const x of root.querySelectorAll(':scope > .v-picked')) if (x !== el) x.classList.remove('v-picked');
    if (el) el.classList.add('v-picked');
    if (range()) { letGo(); h.state(); }
  });

  /* ---------- For the page around it ---------- */
  function setBlock(tag, cycle) {
    const r = range();
    if (!r || picked()) return;
    act(() => {
      const c = caret(), els = kids().filter(el => canType(el) && r.intersectsNode(el));
      if (!els.length) return;
      const now = els[0].tagName.toLowerCase();
      const to = cycle ? { p: 'h1', h1: 'h2', h2: 'h3' }[now] || 'p' : now === tag ? 'p' : tag;
      const empty = els.length === 1 && at(els[0]) < 0, made = els.map(el => setTag(el, to));
      if (empty) { caretAt(made[0], 0); return; }
      items.forEach(x => { const i = els.indexOf(x.el); if (i >= 0) x.el = made[i]; });
      for (const x of made) dirty.add(x);
      putCaret(c);
    });
  }
  function divider() {
    act(() => {
      const r = range(), el = picked() || (r && blockOf(r.startContainer)) || root.firstElementChild, line = D.createElement('hr');
      line.contentEditable = 'false';
      el.after(line);
      const next = line.nextElementSibling;
      if (isBlank(el) && at(el) < 0) el.remove();
      if (canType(next)) caretAt(next, 0); else addAfter(line);
    });
  }
  function cmd(name) {
    if (composing) return false;
    if (name === 'undo') undo(); else if (name === 'redo') redo();
    else if (name === 'link') link();
    else if (name === 'unlink') act(() => setLink({ remove: true }));
    else if (MARKS[name]) toggle(name);
    else if (name === 'heading') setBlock('', true);
    else if (name === 'hr') divider();
    else if (/^(?:p|h[1-6])$/.test(name)) setBlock(name);
    else return false;
    return true;
  }
  function state() {
    const r = range(), out = { marks: [], block: null, link: null };
    if (!r) return out;
    const el = blockOf(r.startContainer);
    if (!canType(el)) return out;
    out.block = el.tagName.toLowerCase();
    // (a selection that starts at the very end of a text starts in what follows)
    let n = r.startContainer;
    if (!r.collapsed && isText(n) && r.startOffset === n.length) { const w = D.createTreeWalker(el, 4); w.currentNode = n; n = w.nextNode() || n; }
    for (const m in MARKS) if (markOf(n, MARKS[m])) out.marks.push(m);
    if (r.collapsed) out.link = linkHere();
    return out;
  }
  // The text as it is elsewhere. `mine`: changed by the person, so Undo here takes it back; otherwise
  // what could be undone no longer fits.
  function update(next, mine = false) {
    if (composing) { if (next !== text) waiting = [next, mine]; return; }
    sync();
    o = h.opts();
    if (next === text) return;
    const c = caret();
    if (mine) { undos.push({ ...smallest(text, next), before: c, after: c }); redos = []; } else { undos = []; redos = []; }
    last = null;
    quiet(() => { setText(next); putCaret(c); });
    h.state();
  }
  // Another document (or the same, drawn from nothing).
  function open(next) {
    composing = false; waiting = null; pre = last = null; undos = []; redos = []; held = false;
    o = h.opts(); on = true;
    quiet(() => { items = []; tail = null; tailKey = ''; dirty.clear(); root.replaceChildren(); setText(next); });
  }
  // The place in the source that matches the caret, and back: the same visible characters before it.
  const SPACE = /\s/;
  function walkSource(k, stop) {                // stop(count, place): whether to stop there
    const b = doc.blocks[k], lines = text.split('\n'), start = lines.slice(0, b.a).join('\n').length + (b.a ? 1 : 0), src = lines.slice(b.a, b.b).join('\n');
    let p = (/^ {0,3}#{1,6}[ \t]+/.exec(src) || [''])[0].length, n = 0;
    (function walk(e) {
      for (const c of e.childNodes) {
        if (isText(c)) for (const ch of c.data.split('')) {
          if (ch === HOLDER) continue;
          if (stop(n, start + p)) return true;
          let q = p;
          while (q < src.length && !(SPACE.test(ch) ? SPACE.test(src[q]) : src[q] === ch)) q++;
          if (q < src.length) p = q + 1;
          n++;
        } else if (single(c)) { if (stop(n, start + p)) return true; n++; }
        else if (walk(c)) return true;
      }
      return false;
    })(items[k].el);
    return { n, p: start + p, start, end: start + src.length };
  }
  function sourcePos(edge) {
    sync();
    const c = caret(), p = c && (edge === 'end' ? c.z : c.a);
    if (!p || !items.length || p.k < 0) return 0;
    const k = Math.min(p.k, items.length - 1);
    if (items[k].fixed || p.empty || edge === 'after') { const w = walkSource(k, () => false); return items[k].fixed && !p.empty && edge !== 'after' ? w.start : w.end; }
    let at0 = null;
    const w = walkSource(k, (n, q) => n >= p.n && ((at0 = q), true));
    return at0 ?? w.p;
  }
  function goTo(pos) {
    let k = lineBlock(text.slice(0, pos).split('\n').length - 1);
    if (k < 0) { select(locate(root.firstElementChild, 0)); return; }
    if (items[k].fixed) { selectWhole(items[k].el); return; }
    let n0 = null;
    const w = walkSource(k, (n, q) => q >= pos && ((n0 = n), true));
    caretAt(items[k].el, n0 ?? w.n);
  }
  const lineBlock = line => { let k = -1; doc.blocks.forEach((b, i) => { if (b.a <= line) k = i; }); return k; };
  return {
    open, update, cmd, state, undo, redo, sourcePos, goTo, reveal,
    flush: () => sync(),
    leave: () => { sync(); on = false; },
    enter: () => { on = true; },
    focus: () => { root.focus({ preventScroll: true }); if (!range()) select(locate(root.firstElementChild, 0)); inside(); },
    has: n => root.contains(n),
    text: () => text,
    selected: () => { const r = range(); return r && !r.collapsed ? r : null; },
    elementAt: line => { const k = lineBlock(line); return k < 0 ? null : items[k].el; },
    lineAt: y => { const k = items.findIndex(x => x.el.getBoundingClientRect().bottom > y); return k < 0 ? 0 : doc.blocks[k].a; },
    line: () => { const c = caret(); return c && c.a && c.a.k >= 0 && items.length ? doc.blocks[Math.min(c.a.k, items.length - 1)].a : 0; },
  };
}
