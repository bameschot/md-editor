/* What changed in a page of somebody's draft, marked in the page as it reads: a line beside what is new
   or changed, and a dash where something went. By the words it is under What changed (compare.js). */

import { diffLines } from '../editor/diff.js';

const lines = t => t.replace(/\r\n?/g, '\n').split('\n');

/* The places of `now`, a text, that differ from `was`: {from, to, kind}, lines from..to-1 of it. Kind
   'new', 'changed', or 'gone' (from === to: what went stood before that line). Empty lines say nothing. */
export function places(was, now) {
  const out = [], d = diffLines(lines(was), lines(now));
  let line = 0;
  for (let i = 0; i < d.length;) {
    if (d[i][0] === '=') { line++; i++; continue; }
    const start = line, came = [];
    let gone = false;
    for (; i < d.length && d[i][0] !== '='; i++) {
      if (d[i][0] === '-') gone ||= !!d[i][1].trim();
      else { if (d[i][1].trim()) came.push(line); line++; }
    }
    if (came.length) out.push({ from: came[0], to: came.at(-1) + 1, kind: gone ? 'changed' : 'new' });
    else if (gone) out.push({ from: start, to: start, kind: 'gone' });
  }
  return out;
}

// The mark stands beside a block: one that cuts off what is beside it (a table, code), or has something
// of its own in that place, gets an element around it.
function room(x) {
  if (getComputedStyle(x).overflow === 'visible' && ['none', 'normal'].includes(getComputedStyle(x, '::before').content)) return x;
  const box = document.createElement('div');
  x.replaceWith(box);
  box.append(x);
  return box;
}

/* Marks them in `doc`, the page rendered from `now` -> for each change that is somewhere on the page its
   elements, from the top. */
export function mark(doc, was, now) {
  const blocks = [...doc.children].filter(x => x.hasAttribute('data-line')).map(x => ({ el: x, line: +x.dataset.line }));
  if (!blocks.length) return [];
  const text = lines(now), kinds = new Map();
  blocks.forEach((b, i) => {   // up to its last line with something on it
    b.end = i + 1 < blocks.length ? blocks[i + 1].line : text.length;
    while (b.end > b.line + 1 && !(text[b.end - 1] || '').trim()) b.end--;
  });
  const stops = [], put = (b, kind) => kinds.set(b.el, !kinds.has(b.el) || kinds.get(b.el) === kind ? kind : 'changed');
  for (const p of places(was, now)) {
    const own = [];
    stops.push(own);
    if (p.kind !== 'gone') {
      // A block that only partly is new is a changed one.
      for (const b of blocks) if (b.line < p.to && p.from < b.end) { put(b, p.kind === 'new' && p.from <= b.line && p.to >= b.end ? 'new' : 'changed'); own.push(b); }
      continue;
    }
    const inside = blocks.find(b => b.line < p.from && p.from < b.end), after = blocks.find(b => b.line >= p.from);
    own.push(inside || after || blocks.at(-1));
    if (inside) put(inside, 'changed');
    else if (after) { if (!kinds.has(after.el)) kinds.set(after.el, 'gone'); }
    else if (!kinds.has(blocks.at(-1).el)) kinds.set(blocks.at(-1).el, 'gone-after');
  }
  for (const b of blocks) if (kinds.has(b.el)) { b.box = room(b.el); b.box.classList.add('is-marked', 'is-' + kinds.get(b.el)); }
  return stops.filter(own => own.length).map(own => own.map(b => b.box));
}
