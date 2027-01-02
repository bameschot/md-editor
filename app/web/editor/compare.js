/* Two versions of a text shown as one: what went, what came, and by the word where a line changed.
   For the pane beside the text (changes.js), the publish window (publish.js) and the large view
   (allchanges.js). Everything reaches the page through textContent. */

import { diffLines } from './diff.js';

export function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'text') e.textContent = v;
    else if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? '' : String(v));
  }
  e.append(...kids.flat().filter(k => k != null && k !== false));
  return e;
}
/* Who made a change: {name, helped: the names of who wrote it with them}. */
export const byWhom = c => c.name + (c.helped && c.helped.length ? ` with ${c.helped.length > 1 ? `${c.helped.slice(0, -1).join(', ')} and ` : ''}${c.helped.at(-1)}` : '');
export const plural = (n, one, many = one + 's') => `${n.toLocaleString('en')} ${n === 1 ? one : many}`;
export function icon(name) {
  const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), use = document.createElementNS(NS, 'use');
  svg.setAttribute('class', 'ic');
  svg.setAttribute('aria-hidden', 'true');
  use.setAttribute('href', '#i-' + name);
  svg.append(use);
  return svg;
}

const MAX_PAIRS = 3000;   // changed lines in one place that are compared by the word
const MAX_LIKE = 20000;   // lines held against each other in one comparison, to find which became which
const NEAR = 2;           // unchanged lines shown around a change
export const MAX_ROWS = 1500;    // lines shown at first; the button under them shows the rest

// The words of a line that changed, marked in both versions of it.
function words(was, now) {
  const cut = s => s.match(/[\p{L}\p{N}_]+|\s+|[^\p{L}\p{N}_\s]/gu) || [];
  const d = diffLines(cut(was), cut(now));
  const same = d.reduce((n, [op, t]) => n + (op === '=' ? t.trim().length : 0), 0);
  if (same * 3 < Math.max(was.trim().length, now.trim().length)) return null;   // another line altogether
  // Changed words with only a space between them are one change.
  const side = not => {
    const runs = [];
    for (const [op, t] of d) {
      if (op === not) continue;
      const last = runs[runs.length - 1], same = op === '=';
      if (last && last.same === same) last.text += t; else runs.push({ same, text: t });
    }
    for (let i = runs.length - 2; i > 0; i--) if (runs[i].same && !runs[i].text.trim()) runs.splice(i - 1, 3, { same: false, text: runs[i - 1].text + runs[i].text + runs[i + 1].text });
    return runs.map(r => (r.same ? r.text : el('mark', { text: r.text })));
  };
  return [side('+'), side('-')];
}

const plain = t => t.replace(/\r\n?/g, '\n');
const lines = t => (t ? t.replace(/\n$/, '').split('\n') : []);
/* Two texts that differ in nothing you can read: why git says the page changed. Else ''. */
export function unseen(was, now) {
  if (was === now || lines(plain(was)).join('\n') !== lines(plain(now)).join('\n')) return '';
  return plain(was) === plain(now) ? 'Only the way its lines end is different, which you can’t see.' : 'Only the line end at the very bottom is different.';
}

// Which of the lines that went became which of those that came: [[i, k]], in order, by the words
// they have in common. Past `room` comparisons only as many lines as there were are put together.
function partners(out, put, room) {
  if (!out.length || !put.length) return [];
  if (out.length * put.length > room.left) return out.length === put.length && out.length <= MAX_PAIRS ? out.map((_, k) => [k, k]) : [];
  if (out.length === 1 && put.length === 1) return [[0, 0]];
  room.left -= out.length * put.length;
  const bag = t => { const m = new Map(); let n = 0; for (const w of t.match(/[\p{L}\p{N}_]+/gu) || []) { m.set(w, (m.get(w) || 0) + 1); n++; } return { m, n }; };
  const A = out.map(bag), B = put.map(bag);
  const like = (a, b) => { if (!a.n || !b.n) return 0; let c = 0; for (const [w, n] of a.m) c += Math.min(n, b.m.get(w) || 0); const s = 2 * c / (a.n + b.n); return s >= 0.4 ? s : 0; };
  const best = Array.from({ length: out.length + 1 }, () => new Float64Array(put.length + 1)), sim = [];
  for (let i = out.length - 1; i >= 0; i--) {
    sim[i] = B.map(b => like(A[i], b));
    for (let k = put.length - 1; k >= 0; k--) best[i][k] = Math.max(best[i + 1][k], best[i][k + 1], sim[i][k] ? sim[i][k] + best[i + 1][k + 1] : 0);
  }
  const found = [];
  for (let i = 0, k = 0; i < out.length && k < put.length;) {
    if (sim[i][k] && best[i][k] === sim[i][k] + best[i + 1][k + 1]) found.push([i++, k++]);
    else if (best[i][k] === best[i + 1][k]) i++; else k++;
  }
  return found;
}

/* A page's lines as they read, without the signs of Markdown: {text, cls}, text null for a line that
   shows nothing itself. `code`: what codeLines() says of it. */
const inline = t => t.split(/(`+[^`]+`+)/).map((s, i) => (i % 2 ? s.replace(/^`+|`+$/g, '') : s
  .replace(/!\[([^\]]*)\]\([^)]*\)/g, (_, alt) => (alt ? `Picture: ${alt}` : 'Picture')).replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/\[\[([^\]|]+)(?:\|([^\]]*))?\]\]/g, (_, a, b) => b || a)
  .replace(/(\*\*|__|~~)(?=\S)(.+?)\1/g, '$2').replace(/(^|[^\w*\\])([*_])(?=\S)([^*_]+?)\2(?!\w)/g, '$1$3').replace(/\\([!-/:-@[-`{-~])/g, '$1'))).join('');
function asRead(line, code) {
  if (code) return code === 2 ? { text: null } : { text: line, cls: 'is-code' };
  let m = /^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$/.exec(line);
  if (m) return { text: inline(m[1]), cls: 'is-head' };
  if (/^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/.test(line)) return { text: '―――' };
  if (/^\s*\|?[ \t]*:?-{2,}:?[ \t]*(?:\|[ \t]*:?-{2,}:?[ \t]*)*\|?[ \t]*$/.test(line) && line.includes('|')) return { text: null };
  m = /^((?:\s*>[ \t]?)+)(.*)$/.exec(line);
  if (m) {
    const kind = /^\[!(\w+)\][-+]?[ \t]*(.*)$/.exec(m[2]);
    return { text: kind ? kind[2] || kind[1][0].toUpperCase() + kind[1].slice(1).toLowerCase() : inline(m[2]), cls: 'is-quote' };
  }
  m = /^(\s*)(?:[-*+]|(\d+[.)]))[ \t]+(?:\[([ xX])\][ \t]+)?(.*)$/.exec(line);
  if (m) return { text: `${m[1]}${m[3] ? (m[3] === ' ' ? '☐' : '☑') : m[2] || '•'} ${inline(m[4])}` };
  if (/^\s*\|.*\|\s*$/.test(line)) return { text: inline(line.trim().slice(1, -1)).split('|').map(c => c.trim()).join('  |  ') };
  return { text: inline(line) };
}
// For every line: 0, 1 inside a block of code or the details at the top, 2 for a line that only opens or closes one.
function codeLines(all) {
  const is = new Uint8Array(all.length);
  let fence = '', i = 0;
  if (all[0] === '---') { const end = all.indexOf('---', 1); if (end > 0) { is.fill(1, 1, end); is[0] = is[end] = 2; i = end + 1; } }
  for (; i < all.length; i++) {
    const m = /^\s*(`{3,}|~{3,})(.*)$/.exec(all[i]);
    if (!fence) { if (m && !(m[1][0] === '`' && m[2].includes('`'))) { fence = m[1]; is[i] = 2; } } else if (m && m[1].startsWith(fence) && !m[2].trim()) { fence = ''; is[i] = 2; } else is[i] = 1;
  }
  return is;
}
const links = t => (t.match(/\]\([^)]*\)/g) || []).join();
/* Gives each row what it is shown as, `said` and `cls`. Where only the signs or a link's address changed, the lines stay as they are written. */
function dress(rows, was, now) {
  const a = codeLines(was), b = codeLines(now), changes = new Map();
  for (const r of rows) {
    if (r.gap) continue;
    const { text, cls } = asRead(r.text, r.op === '-' ? a[r.old] : b[r.line]);
    r.said = text; r.cls = cls;
    if (r.change !== undefined) { if (!changes.has(r.change)) changes.set(r.change, []); changes.get(r.change).push(r); }
  }
  const raw = r => { r.said = r.text; r.cls = 'is-code'; };
  for (const some of changes.values()) {
    for (const r of some) if (r.pair && (r.said === r.pair.said || links(r.text) !== links(r.pair.text))) { raw(r); raw(r.pair); }
    if (some.every(r => r.said === null)) some.forEach(raw);
  }
}

/* What to show, as rows: {op: '=', '-' or '+', text, line, change, pair} or {gap}. `line` is the line
   of the new text it stands at, `old` that of one that went, `change` the number of the change it belongs to, `pair` the row with
   the other version of the same line. */
function rowsOf(was, now) {
  const d = diffLines(lines(plain(was)), lines(plain(now))), rows = [], near = new Uint8Array(d.length);
  d.forEach((x, i) => { if (x[0] !== '=') for (let k = Math.max(0, i - NEAR); k <= Math.min(d.length - 1, i + NEAR); k++) near[k] = 1; });
  let line = 0, old = 0, changes = 0, gap = 0, hid = '', added = 0, removed = 0;
  const room = { left: MAX_LIKE };
  const skipped = () => { if (gap === 1) rows.push({ op: '=', text: hid, line: line - 1 }); else if (gap) rows.push({ gap }); gap = 0; };
  for (let i = 0; i < d.length;) {
    if (!near[i]) { gap++; hid = d[i][1]; i++; line++; old++; continue; }
    skipped();
    if (d[i][0] === '=') { rows.push({ op: '=', text: d[i][1], line: line++ }); i++; old++; continue; }
    const out = [], put = [];
    while (i < d.length && d[i][0] !== '=') { (d[i][0] === '-' ? out : put).push(d[i][1]); i++; }
    const change = changes++;
    const gone = out.map((text, k) => ({ op: '-', text, change, line, old: old + k }));
    const came = put.map((text, k) => ({ op: '+', text, change, line: line + k }));
    for (const [i, k] of partners(out, put, room)) gone[i].pair = came[k];
    // A line that went stands where its other version is, or after the one before it.
    gone.forEach((r, i) => { r.line = r.pair ? r.pair.line : i ? gone[i - 1].line : line; });
    rows.push(...gone, ...came);
    line += put.length; old += out.length; added += put.length; removed += out.length;
  }
  skipped();
  return { rows, changes, added, removed };
}

/* -> {box, changes, added, removed, at(n), near(line)}: the element to show, how many changes there
   are, the first row of change n, and the change at or next to a line of the new text, or null. Rows
   that are not there yet are made when one of them is asked for. `plain`: a page's lines as they read,
   without the signs of Markdown. */
export function comparison(was, now, { plain: read = false, limit = MAX_ROWS } = {}) {
  const { rows, changes, added, removed } = rowsOf(was, now), box = el('div', { class: 'diff' + (read ? ' is-read' : '') });
  if (read) dress(rows, lines(plain(was)), lines(plain(now)));
  const starts = [];
  rows.forEach((r, i) => { if (r.change !== undefined && starts[r.change] === undefined) starts[r.change] = i; });
  const CLS = { '-': 'del', '+': 'add' };
  const more = el('button', { type: 'button', class: 'diff-more', onclick: () => { fill(rows.length); box.tabIndex = -1; box.focus({ preventScroll: true }); } });   // (the button is gone: the keyboard stays here)
  let made = 0;
  function fill(to) {
    const some = document.createDocumentFragment();
    for (; made < to && made < rows.length; made++) {
      const r = rows[made];
      if (r.gap) { some.append(el('div', { class: 'gap', text: `⋯ ${plural(r.gap, 'unchanged line')}` })); continue; }
      const text = r.said === undefined ? r.text : r.said;
      if (r.pair && text && r.pair.said !== null) { const w = words(text, r.pair.said === undefined ? r.pair.text : r.pair.said); if (w) [r.kids, r.pair.kids] = w; }
      some.append(el('div', { class: [CLS[r.op], r.cls].filter(Boolean).join(' ') || null, hidden: text === null, 'data-line': r.line, 'data-change': r.change }, r.kids || text || ' '));
    }
    more.remove();
    box.append(some);
    if (made < rows.length) { more.textContent = `Show ${plural(rows.length - made, 'more line')}`; box.append(more); }
  }
  // A few rows more are not worth a button.
  fill(rows.length <= limit + 50 ? rows.length : limit);
  return {
    box, changes, added, removed,
    at(n) {
      if (starts[n] === undefined) return null;
      if (starts[n] >= made) fill(starts[n] + limit);
      return box.children[starts[n]] || null;
    },
    near(line) {
      for (const [n, i] of starts.entries()) {
        let last = i;
        while (rows[last + 1] && rows[last + 1].change === n) last++;
        if (line < rows[i].line - 1) return null;
        if (line <= rows[last].line + 1) return n;
      }
      return null;
    },
  };
}
