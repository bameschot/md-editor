/* The structure of the page in the Visual view (visual.js): lines, and the boxes they stand in.

   A line is an element that holds text one types in: a paragraph or heading (in the page, a list item, a
   quote or a callout), a callout's title, the text of a code block, a table's cell. An island is a block that
   can't be typed in (a diagram, a picture of a page …). Both together, in order, are the units of the page.

   Everything here only moves elements about. The Markdown follows by itself (visual.js, sync()). */
import { MD } from './md.js';
import { elements, HOLDER } from './mdwrite.js';

export const TEXT = /^(?:P|H[1-6])$/;
// A character typed with AltGr, which Windows reports as Ctrl+Alt: no shortcut. (On a Mac, Option isn't that.)
export const altGr = (e, mac) => !mac && !!e.getModifierState && e.getModifierState('AltGraph') && (e.key.length === 1 || e.key === 'Dead');
export const isEl = n => !!n && n.nodeType === 1;
export const isText = n => !!n && n.nodeType === 3;
export const isFixed = el => el.contentEditable === 'false';
const LINES = 'p,h1,h2,h3,h4,h5,h6,.callout-title > span,.codeblock code,td,th';
// (Marked by prepare() here. What else isn't typed in, such as a task's box, only belongs to a line.)
const ISLANDS = '[contenteditable="false"]:not(input,sup,svg,.cb-bar)';
const BOX = '.callout,.codeblock,.table-wrap,ul,ol,blockquote';
export const isBox = el => isEl(el) && el.matches(BOX);
const isList = el => isEl(el) && /^[UO]L$/.test(el.tagName);

export function structure(root) {
  const D = root.ownerDocument;

  /* ---------- Finding ---------- */
  // The child of the root that holds a node.
  const blockOf = n => { while (n && n.parentNode !== root) n = n.parentNode; return isEl(n) ? n : null; };
  function locked(n) { for (let e = isEl(n) ? n : n.parentNode; e && e !== root; e = e.parentNode) if (isFixed(e)) return e; return null; }
  function lineOf(n) {
    const e = isEl(n) ? n : n && n.parentNode, l = e && e !== root && root.contains(e) ? e.closest(LINES) : null;
    return l && l !== root && root.contains(l) && !locked(l) ? l : null;
  }
  const islandOf = n => { for (let e = isEl(n) ? n : n.parentNode; e && e !== root; e = e.parentNode) if (e.matches(ISLANDS)) { let up = e; for (let x = e.parentNode; x && x !== root; x = x.parentNode) if (x.matches && x.matches(ISLANDS)) up = x; return up; } return null; };
  const isIsland = el => isEl(el) && islandOf(el) === el;
  const kind = line => (line.tagName === 'CODE' ? 'code' : line.tagName === 'SPAN' ? 'title' : /^T[DH]$/.test(line.tagName) ? 'cell' : 'text');
  const bare = el => el.textContent.replaceAll(HOLDER, '');
  const blank = line => (kind(line) === 'code' ? !bare(line) : !line.querySelector('img,sup') && !bare(line).trim());
  // The units in one child of the root.
  function unitsIn(el) {
    if (isFixed(el) || TEXT.test(el.tagName)) return [el];
    return [...el.querySelectorAll(`${LINES},${ISLANDS}`)].filter(x => (x.matches(ISLANDS) ? isIsland(x) && !lineOf(x.parentNode) : x.matches(LINES) && !locked(x)));
  }
  function beside(u, dir) {
    const el = blockOf(u), all = unitsIn(el), k = all.indexOf(u) + dir;
    if (all[k]) return all[k];
    for (let x = dir < 0 ? el.previousElementSibling : el.nextElementSibling; x && !x.classList.contains('v-notes'); x = dir < 0 ? x.previousElementSibling : x.nextElementSibling) {
      const us = unitsIn(x);
      if (us.length) return us[dir < 0 ? us.length - 1 : 0];
    }
    return null;
  }
  const itemOf = n => { const e = (isEl(n) ? n : n.parentNode).closest('li'); return e && root.contains(e) ? e : null; };
  const firstIn = box => unitsIn(blockOf(box)).find(u => box.contains(u)) || null;
  const boxOf = line => (kind(line) === 'code' ? line.closest('.codeblock') : kind(line) === 'cell' ? line.closest('.table-wrap') : line);          // the element that goes with a line

  /* ---------- Making ---------- */
  const make = (tag = 'p') => { const p = D.createElement(tag); p.append(D.createElement('br')); return p; };
  // A block as MD.parse() gives it, made ready to be typed in: something to type in everywhere, and what can't be, marked.
  function prepare(el) {
    for (const d of [el, ...el.querySelectorAll('details')]) {             // (a folded callout: a press of Space or a click would fold it)
      if (d.tagName !== 'DETAILS') continue;
      const c = D.createElement('div'), sum = d.querySelector(':scope > summary'), t = D.createElement('div');
      c.className = d.className; c.dataset.fold = d.dataset.fold || '-';
      t.className = 'callout-title'; t.append(...sum.childNodes); sum.replaceWith(t);
      c.append(...d.childNodes); d.replaceWith(c);
      if (d === el) el = c;
    }
    const all = q => [...(el.matches(q) ? [el] : []), ...el.querySelectorAll(q)];
    for (const x of all('.mmd,.embed,.toc,hr,dl,[data-md]')) x.contentEditable = 'false';
    for (const x of all('input,sup,.cb-bar,.callout-title > svg')) x.setAttribute('contenteditable', 'false');
    for (const x of all('li,blockquote,.callout-body')) if (![...x.children].some(c => c.tagName !== 'INPUT')) x.append(make());
    for (const x of all('p,h1,h2,h3,h4,h5,h6,.callout-title > span,td,th')) if (!x.childNodes.length) x.append(D.createElement('br'));
    for (const c of all('.callout')) titleOf(c).dataset.name = name(typeOf(c));
    for (const x of all('.codeblock')) {
      const code = codeEnd(x.querySelector('code')), bar = x.querySelector('.cb-bar'), old = bar.querySelector('.cb-lang'), i = D.createElement('input');
      code.spellcheck = false;
      if (old) old.remove();
      i.className = 'cb-lang'; i.value = x.dataset.info || ''; i.placeholder = 'language'; i.spellcheck = false; i.autocapitalize = 'off';
      i.setAttribute('aria-label', 'Language'); i.setAttribute('list', 'visualLangs'); i.contentEditable = 'false';
      bar.prepend(i);
    }
    return el;
  }
  const name = t => t[0].toUpperCase() + t.slice(1);
  // A block's leftovers after a part was taken out: no empty marks, and a <br> to hold an empty line open.
  function tidy(el) {
    if (kind(el) === 'code') return codeEnd(el);
    for (const x of [...el.querySelectorAll('strong,b,em,i,del,s,strike,mark,code,a,span')].reverse()) if (!x.childNodes.length || (!x.textContent && !x.querySelector('img,br'))) x.remove();
    el.normalize();
    if (!el.childNodes.length || (el.childNodes.length === 1 && isText(el.firstChild) && !el.firstChild.data)) el.replaceChildren(D.createElement('br'));
    return el;
  }
  // Code: its text, and a <br> that shows a last, empty line but is not part of it.
  function codeEnd(code) {
    for (const b of code.querySelectorAll('br')) if (b.nextSibling || b.parentNode !== code) b.replaceWith(b.nextSibling ? '\n' : '');
    code.normalize();
    const z = code.lastChild, has = z && z.nodeName === 'BR', needs = !code.textContent || code.textContent.endsWith('\n');
    if (needs && !has) code.append(D.createElement('br')); else if (!needs && has) z.remove();
    return code;
  }
  const trimBreak = el => { const z = el.lastChild; if (z && z.nodeName === 'BR') z.remove(); };
  const oneLine = el => { for (const x of el.querySelectorAll('br')) if (x.nextSibling || x.parentNode !== el) x.replaceWith(' '); };
  function setTag(el, tag) {
    if (el.tagName === tag.toUpperCase()) return el;
    const x = D.createElement(tag);
    x.append(...el.childNodes);
    if (tag !== 'p') oneLine(x);
    el.replaceWith(x);
    return tidy(x);
  }
  // A list like this one, empty.
  function shell(list) { const x = list.cloneNode(false); x.removeAttribute('start'); x.removeAttribute('data-line'); return x; }
  function setTask(li, on, checked = false) {
    const box = [...li.children].find(x => x.tagName === 'INPUT');
    if (on && !box) {
      const b = D.createElement('input');
      b.type = 'checkbox'; b.checked = checked; b.contentEditable = 'false'; b.setAttribute('aria-label', 'Toggle task');
      li.prepend(b);
    } else if (on && checked) box.checked = true;
    else if (!on && box) box.remove();
    li.classList.toggle('task', on);
    li.classList.toggle('done', on && (box || li.firstElementChild).checked);
    if (li.parentNode) li.parentNode.classList.toggle('tasks', !!li.parentNode.querySelector(':scope > .task'));
  }
  function makeItem(...nodes) { const li = D.createElement('li'); li.append(...(nodes.length ? nodes : [make()])); return li; }
  // A list and the ones like it right before and after it made one.
  function fuse(list) {
    const p = list.previousElementSibling, n = list.nextElementSibling;
    if (isList(n) && !isFixed(n) && n.tagName === list.tagName) { list.append(...n.children); n.remove(); }
    if (isList(p) && !isFixed(p) && p.tagName === list.tagName) { p.append(...list.children); list.remove(); list = p; }
    list.classList.toggle('tasks', !!list.querySelector(':scope > .task'));
    return list;
  }

  /* ---------- Taking out and joining ---------- */
  // Boxes left empty go; a callout keeps a line to type in.
  function prune(el) {
    while (el && el !== root && el.isConnected) {
      if ([...el.children].some(x => x.tagName !== 'INPUT') || el.textContent.trim()) return;
      if (el.classList.contains('callout-body')) { el.append(make()); return; }
      const up = el.parentNode;
      el.remove(); el = up;
    }
  }
  // Take a line out (for a cell: what it says; a whole table goes when it is given itself). What else its list
  // item held goes behind the line `to`.
  function drop(line, to) {
    if (kind(line) === 'title') { unwrapCallout(line.closest('.callout'), true); return; }
    if (kind(line) === 'cell') { line.replaceChildren(D.createElement('br')); return; }
    const box = boxOf(line), up = box.parentNode, li = up.tagName === 'LI' ? up : null, rest = [];
    if (li && line.contains(firstIn(li)) && !(to && li.contains(to))) for (let x = box.nextSibling; x; x = x.nextSibling) rest.push(x);
    if (rest.length && !to) { box.replaceWith(make()); return; }
    box.remove();
    if (rest.length) {
      if (!isFixed(to) && kind(to) === 'title') to.closest('.callout').querySelector('.callout-body').prepend(...rest); else boxOf(to).after(...rest);
      for (const x of rest) if (isList(x) && x.isConnected) fuse(x);
    }
    prune(up);
  }
  // Line b's content put at the end of line a, which keeps what it is.
  function join(a, b) {
    if (kind(a) === 'code') { const t = b.textContent; trimBreak(a); a.append(t); codeEnd(a); drop(b, a); return; }
    trimBreak(a);
    if (kind(b) === 'code') a.append(b.textContent.replace(/\n/g, ' '));
    else { if (blank(b)) trimBreak(b); a.append(...b.childNodes); }
    drop(b, a);
    if (a.tagName !== 'P') oneLine(a);
    tidy(a);
  }

  /* ---------- Lists ---------- */
  function indent(li) {
    const p = li.previousElementSibling;
    if (!p) return false;
    renumber(li);
    const list = li.parentNode, z = p.lastElementChild;
    if (isList(z) && !isFixed(z) && z.tagName === list.tagName) z.append(li);
    else { const s = shell(list); s.append(li); p.append(s); }
    for (const l of [list, li.parentNode]) l.classList.toggle('tasks', !!l.querySelector(':scope > .task'));
    return true;
  }
  // The number an item had says nothing where it goes; how its list writes numbers (`1)`) does.
  function renumber(li) { if (li.dataset.mark) li.dataset.mark = li.dataset.mark.replace(/^\d+/, ''); }
  // Out of the list it is nested in, to stand after the item that held it. What comes after it in there becomes its own.
  function outdent(li) {
    const list = li.parentNode, outer = list.parentNode;
    if (outer.tagName !== 'LI') return false;
    const after = [], below = [];
    for (let x = li.nextElementSibling; x; x = x.nextElementSibling) after.push(x);
    for (let x = list.nextElementSibling; x; x = x.nextElementSibling) below.push(x);
    if (after.length) { const s = shell(list); s.append(...after); li.append(s); fuse(s); }
    li.append(...below);
    if (outer.parentNode.tagName !== list.tagName) li.removeAttribute('data-mark'); else renumber(li);
    outer.after(li);
    prune(list);
    fuse(li.parentNode);
    return true;
  }
  // An item no longer in a list: what it held stands in the page, between what is left of the list.
  function unlist(li) {
    while (outdent(li)) { /* to the outermost list */ }
    const list = li.parentNode, k = [...list.children].indexOf(li), after = [...list.children].slice(k + 1);
    const nodes = [...li.children].filter(x => x.tagName !== 'INPUT');
    if (!nodes.length) nodes.push(make());
    if (after.length) {
      const s = shell(list);
      if (list.tagName === 'OL') s.setAttribute('start', (+list.getAttribute('start') || 1) + k);
      s.append(...after); list.after(s);
      // (its own items go on with the ones after it)
      const z = nodes[nodes.length - 1];
      if (isList(z) && !isFixed(z) && z.tagName === s.tagName) { if (s.hasAttribute('start')) z.setAttribute('start', s.getAttribute('start')); z.append(...s.children); s.remove(); z.classList.toggle('tasks', !!z.querySelector(':scope > .task')); }
    }
    list.after(...nodes);
    li.remove(); prune(list);
    return nodes;
  }
  function setList(list, tag) {
    if (list.tagName === tag.toUpperCase()) return list;
    const x = D.createElement(tag);
    x.className = list.className;
    for (const li of list.children) li.removeAttribute('data-mark');
    x.append(...list.childNodes);
    list.replaceWith(x);
    return x;
  }
  // Paragraphs that stand one after another made a list.
  function toList(els, tag, task, start) {
    const list = D.createElement(tag);
    if (tag === 'ol' && start !== undefined && start !== 1) list.setAttribute('start', start);
    els[0].before(list);
    for (const el of els) { const li = makeItem(setTag(el, 'p')); list.append(li); if (task) setTask(li, true); }
    return fuse(list);
  }

  /* ---------- Quotes and callouts ---------- */
  // These children of a quote out of it; it is parted if something is left on both sides.
  function lift(box, nodes) {
    const all = [...box.children], a = all.indexOf(nodes[0]), rest = all.slice(a + nodes.length);
    if (rest.length) { const s = box.cloneNode(false); s.append(...rest); box.after(s); }
    box.after(...nodes);
    prune(box);
  }
  function quote(blocks) { const q = D.createElement('blockquote'); blocks[0].before(q); q.append(...blocks); return q; }
  const titleOf = c => [...c.children].find(x => x.classList.contains('callout-title')).querySelector('span');
  const typeOf = c => (/(?:^|\s)callout-(note|tip|important|warning|caution)(?:\s|$)/.exec(c.className) || [])[1] || 'note';
  const isOwnTitle = c => { const t = bare(titleOf(c)).trim(); return !!t && t.toLowerCase() !== typeOf(c); };
  function setType(c, t) {
    const old = titleOf(c), fresh = made(`> [!${t.toUpperCase()}]`), own = isOwnTitle(c);
    c.classList.remove('callout-' + typeOf(c)); c.classList.add('callout-' + t);
    const svg = c.querySelector('.callout-title > svg'), now = fresh.querySelector('.callout-title > svg');
    if (svg && now) svg.replaceWith(now);
    old.dataset.name = name(t);
    if (!own) old.replaceChildren(name(t));
  }
  // New blocks, as Markdown gives them.
  function made(md) { return prepare(D.importNode(elements(MD.parse(md, { edit: true }).blocks[0].html)[0], true)); }
  const makeCallout = t => made(`> [!${t.toUpperCase()}]`);
  function makeCode(info = '', text = '') { const c = made('```' + info + '\n```'); c.querySelector('code').textContent = text; codeEnd(c.querySelector('code')); return c; }
  // Only what a callout held: its title, if it has one of its own, and its text. `asQuote`: the text as a quote.
  function unwrapCallout(c, asQuote) {
    const body = [...c.querySelector('.callout-body').children], out = [];
    if (asQuote) { const q = D.createElement('blockquote'); q.append(...body); out.push(q); }
    else {
      if (isOwnTitle(c)) { const p = D.createElement('p'); p.append(...titleOf(c).childNodes); out.push(tidy(p)); }
      out.push(...body);
    }
    c.replaceWith(...out);
    return out;
  }

  return {
    blockOf, locked, lineOf, islandOf, isIsland, kind, blank, bare, unitsIn, beside, itemOf, firstIn, boxOf,
    make, prepare, makeCallout, makeCode, setType, tidy, codeEnd, trimBreak, oneLine, setTag, setTask, makeItem, fuse, prune, drop, join,
    indent, outdent, unlist, setList, toList, lift, quote, titleOf, typeOf, isOwnTitle, unwrapCallout, isList,
  };
}
