/* Where on a page a comment belongs: the words it quotes, found in the page as it is shown.

   readPage() gives the page's words as one string, white space as single spaces, and from each character the way
   back to the page. The Visual view, the preview and a page that was only parsed give the same string, so a place
   found in one is the same place in the others.

   Anchors follows the places while the text changes: of a change only its beginning and end are known, which is
   enough to move the places behind it and to let one grow or shrink around it. What was changed elsewhere is
   looked for: the words under their heading, then anywhere, then words much like them. */

import { HOLDER } from './mdwrite.js';

// What is on the page but not its text, or another page's.
const SKIP = '.mmd,.embed,.toc,.fnref,.fn-back,.cb-bar,.mmd-err,.img-fold,.img-bar,.img-bg,.backlinks,.empty-doc,.site-h1,button,svg,style,script,input,.v-sel';
const BLOCK = /^(?:P|LI|UL|OL|H[1-6]|DIV|SECTION|BLOCKQUOTE|PRE|TABLE|THEAD|TBODY|TR|TD|TH|DL|DT|DD|DETAILS|SUMMARY|BR|HR|FIGURE)$/;
const MAX_QUOTE = 500;
export const flat = s => s.replaceAll(HOLDER, '').replace(/\s+/g, ' ').trim();

/* {t: its words, heads: [{s, title, level, name: what a comment calls it}], the first one before any heading; things: [{kind: 'diagram' or 'picture', el, s}],
   lines: [{s, line}] of its blocks, when they say so; place(c, after), pos(node, offset)} */
export function readPage(root) {
  const runs = [], heads = [{ s: 0, title: null, level: 0 }], things = [], lines = [];
  let t = '', len = 0;
  const bits = [], gap = () => { if (len && !last) { bits.push(' '); len++; last = true; } };
  let last = true;                                // whether the last character is a space
  (function walk(e) {
    for (const n of e.childNodes) {
      if (n.nodeType === 3) {
        const at = [];
        let s = '';
        const d = n.data;
        for (let k = 0; k < d.length; k++) {
          const c = d[k];
          if (c === HOLDER) continue;
          const space = /\s/.test(c);
          if (space && (last || !len)) continue;
          s += space ? ' ' : c; at.push(k); last = space;
        }
        if (s) { runs.push({ n, s: len, at }); bits.push(s); len += s.length; }
        continue;
      }
      if (n.nodeType !== 1) continue;
      if (e === root && n.dataset.line !== undefined) lines.push({ s: len, line: +n.dataset.line });
      if (n.matches('.mmd')) { gap(); things.push({ kind: 'diagram', el: n, s: len }); continue; }
      if ((n.tagName === 'IMG' && !n.closest('.embed')) || n.matches('.site-remote')) {   // (a picture on another site is a link to it while reading)
        things.push({ kind: 'picture', el: n, s: len }); continue; }
      if (n.matches(SKIP)) { if (BLOCK.test(n.tagName)) gap(); continue; }
      const block = BLOCK.test(n.tagName), h = /^H[1-6]$/.test(n.tagName);
      if (block) gap();
      const s = len, from = bits.length;
      if (h) heads.push({ s, title: '', level: +n.tagName[1] });
      walk(n);
      if (h) heads[heads.length - 1].title = bits.slice(from).join('').trim();
      if (block) gap();
    }
  })(root);
  t = bits.join('');
  named(heads);
  const runAt = c => { let a = 0, z = runs.length - 1; while (a < z) { const m = (a + z + 1) >> 1; if (runs[m].s <= c) a = m; else z = m - 1; } return runs[a]; };
  const place = (c, after) => { const r = runAt(c), k = Math.min(c - r.s, r.at.length - 1); return [r.n, r.at[k] + (after ? 1 : 0)]; };
  return {
    t, heads, things, lines,
    // Whether it is still what is shown: a part can be drawn again with the same words.
    shown: () => runs.every(r => r.n.isConnected),
    range(s, e) { const r = root.ownerDocument.createRange(); r.setStart(...place(s)); r.setEnd(...place(e - 1, true)); return r; },
    // The first character at or behind a place in the page.
    pos(node, offset) {
      const r = root.ownerDocument.createRange();
      let a = 0, z = runs.length;
      r.setStart(node, offset); r.collapse(true);
      while (a < z) { const m = (a + z) >> 1; if (r.comparePoint(runs[m].n, runs[m].n.data.length) <= 0) a = m + 1; else z = m; }
      if (a === runs.length) return len;
      const x = runs[a];
      if (x.n !== node) return x.s;
      const k = x.at.findIndex(y => y >= offset);
      return x.s + (k < 0 ? x.at.length : k);
    },
  };
}

// A comment names the heading it is under: by its title, and where others have the same one with the heading above it,
// `Windows › Steps`, or else with a number.
const UP = ' › ';
function named(heads) {
  const count = new Map(), had = new Set(), above = [];
  for (const h of heads) count.set(h.title, (count.get(h.title) || 0) + 1);
  for (const h of heads) {
    while (above.length && above[above.length - 1].level >= h.level) above.pop();
    h.up = (above.length && above[above.length - 1].title) || null;
    const own = h.title && h.up && count.get(h.title) > 1 ? h.up + UP + h.title : h.title || null;
    let name = own;
    for (let n = 2; name !== null && (had.has(name) || (name !== h.title && count.has(name))); n++) name = `${own} (${n})`;
    h.name = name; had.add(name); above.push(h);
  }
}
// The headings a comment can mean by a name. It may be from when there were more, or fewer, with that title.
function headsOf(p, name) {
  const all = fn => p.heads.map((h, k) => k).filter(k => fn(p.heads[k])), bare = s => s.replace(/ \(\d+\)$/, '');
  if (!name) return all(h => !h.name);
  for (const fn of [h => h.name === name, h => h.title === name, h => h.name === bare(name), h => h.title === bare(name), h => h.up + UP + h.title === bare(name)]) { const x = all(fn); if (x.length) return x; }
  return [];
}

const headAt = (p, c) => { let k = 0; while (k + 1 < p.heads.length && p.heads[k + 1].s <= c) k++; return k; };
const endOf = (p, k) => (k + 1 < p.heads.length ? p.heads[k + 1].s : p.t.length);
// Words s to e, without the spaces around them and no more than a comment quotes.
export function trimmed(p, s, e) {
  while (s < e && p.t[s] === ' ') s++;
  while (e > s && p.t[e - 1] === ' ') e--;
  if (e - s > MAX_QUOTE) { const cut = p.t.lastIndexOf(' ', s + MAX_QUOTE); e = cut > s ? cut : s + MAX_QUOTE; }
  return e > s ? { s, e } : null;
}
/* How a comment says where it is: {kind, quote, n, in}, of a place {s, e}, {thing} or {page}. */
export function nameOf(p, at) {
  if (at.page) return { kind: 'page', quote: '', n: 1, in: null };
  const s = at.thing ? at.thing.s : at.s, k = at.thing ? headAt(p, Math.max(0, s - 1)) : headAt(p, s), from = p.heads[k].s, title = p.heads[k].name;
  if (at.thing) return { kind: at.thing.kind, quote: '', n: thingsUnder(p, k, at.thing.kind).indexOf(at.thing) + 1, in: title };
  const quote = p.t.slice(s, at.e);
  let n = 1;
  for (let i = p.t.indexOf(quote, from); i >= 0 && i < s; i = p.t.indexOf(quote, i + 1)) n++;
  return { kind: 'text', quote, n, in: title };
}
const thingsUnder = (p, k, kind) => p.things.filter(x => x.kind === kind && headAt(p, Math.max(0, x.s - 1)) === k);
// (they begin between a and z: a selection can go on under the next heading)
function nth(p, q, a, z, n) {
  let found = -1;
  for (let i = p.t.indexOf(q, a); i >= 0 && i < z; i = p.t.indexOf(q, i + 1)) { found = i; if (--n <= 0) break; }
  return found < 0 ? null : { s: found, e: found + q.length };
}
// Words much like these, beginning between a and z: the run with most of them, if that is enough.
function alike(p, quote, a, z) {
  const cut = (s, from) => [...s.matchAll(/[\p{L}\p{N}_]+/gu)].map(m => ({ w: m[0].toLowerCase(), s: from + m.index, e: from + m.index + m[0].length }));
  const want = cut(quote, 0), has = cut(p.t.slice(a, z + quote.length), a), W = want.length, left = new Map();
  if (W < 3 || !has.length) return null;
  for (const x of want) left.set(x.w, (left.get(x.w) || 0) + 1);
  let hit = 0, best = 0, at = 0;
  for (let i = 0; i < has.length; i++) {
    const add = left.get(has[i].w);
    if (add !== undefined) { if (add > 0) hit++; left.set(has[i].w, add - 1); }
    if (i >= W) { const w = has[i - W].w, n = left.get(w); if (n !== undefined) { if (n >= 0) hit--; left.set(w, n + 1); } }
    if (hit > best && has[Math.max(0, i - W + 1)].s < z) { best = hit; at = Math.max(0, i - W + 1); }
  }
  if (best < Math.max(2, W * 0.6)) return null;
  const own = new Set(want.map(x => x.w)), run = has.slice(at, at + W), f = run.findIndex(x => own.has(x.w));
  let l = run.length - 1;
  while (!own.has(run[l].w)) l--;
  return { s: run[f].s, e: run[l].e };
}
/* Where thread `c` belongs on the page: {s, e}, {thing} or {page}; with `changed` when its words are others now, `moved`
   when they aren't under their heading, which is still there, but somewhere else; `near`
   (a character of its heading) when they are gone. */
export function locate(p, c) {
  if (c.kind === 'page') return { page: true };
  const under = headsOf(p, c.in);
  if (c.kind !== 'text') {
    for (const k of under) { const x = thingsUnder(p, k, c.kind); if (x[c.n - 1]) return { thing: x[c.n - 1] }; }
    return under.length ? { gone: true, near: p.heads[under[0]].s } : { gone: true };
  }
  const q = flat(c.quote);
  for (const k of under) { const f = q && nth(p, q, p.heads[k].s, endOf(p, k), c.n); if (f) return f; }
  const f = q && nth(p, q, 0, p.t.length, 1);
  if (f) return under.length ? { ...f, moved: true } : f;
  for (const k of under) { const f = alike(p, q, p.heads[k].s, endOf(p, k)); if (f) return { ...f, changed: true }; }
  const g = !under.length && alike(p, q, 0, p.t.length);
  if (g) return { ...g, changed: true };
  return under.length ? { gone: true, near: p.heads[under[0]].s } : { gone: true };
}

// Where a place is after `was` became `now`; null: nowhere any more. `inside`: the change is all within it. What is
// typed right before or behind it is not part of it.
function moved(was, now, at, line) {
  let a = 0, z = 0;
  const most = Math.min(was.length, now.length);
  while (a < most && was[a] === now[a]) a++;
  while (z < most - a && was[was.length - 1 - z] === now[now.length - 1 - z]) z++;
  // Something added may be read in more than one way (a line that begins like the one behind it): then as a whole line.
  if (a + z === was.length && now.length > was.length) for (let k = a, m = now.length - was.length; k > 0 && a - k <= m; k--) {
    if (line(k)) { z += a - k; a = k; break; }
    if (now[k - 1] !== now[k - 1 + m]) break;
  }
  const old = was.length - z, d = now.length - was.length;
  if (at.e <= a) return at;
  if (at.s >= old) return { s: at.s + d, e: at.e + d };
  const s = at.s <= a ? at.s : now.length - z, e = at.e >= old ? at.e + d : a;
  return e > s ? { s, e, inside: at.s <= a && at.e >= old } : null;
}

// What a diagram or a picture is, to know it again after a change.
const same = x => x.kind + ':' + (x.el.dataset.src ?? x.el.dataset.remote ?? x.el.getAttribute('src') ?? '');

const keyOf = c => [c.kind, c.quote, c.n, c.in || ''].join('\n');
// Thread `c`, called `name` since: what is kept of that until it is written in the page, and where it is by it.
export const noteOf = (c, name) => ({ was: keyOf(c), name });
function byNote(p, c, note) {
  const f = note && note.was === keyOf(c) && locate(p, { ...c, ...note.name });
  return f && !f.gone && !f.changed && !f.moved ? { ...f, held: true } : null;
}
/* The places of all threads of the page that is open. */
export function createAnchors() {
  let was = null, things = [], at = new Map();    // the page's words, its diagrams and pictures, and by thread {key, s, e} or {key, i: which of those}
  function follow(p, c, old) {
    if (!old || old.key !== keyOf(c)) return null;
    if (old.i !== undefined) {
      const x = things[old.i], like = p.things.filter(y => same(y) === same(x));
      if (like.length) { const k = things.filter(y => same(y) === same(x)).indexOf(x); return { thing: like[Math.min(k, like.length - 1)], held: true }; }
      return p.things.length === things.length && p.things[old.i].kind === x.kind ? { thing: p.things[old.i], held: true } : null;
    }
    if (old.s === undefined) return null;
    const m = was === p.t ? old : moved(was, p.t, old, k => p.lines.some(x => x.s === k)), r = m && trimmed(p, m.s, m.e);
    if (!r) return null;
    const unchanged = p.t.slice(r.s, r.e) === was.slice(old.s, old.e);
    // (not a whole page that came in between)
    return unchanged || (m.inside && r.e - r.s < 3 * (old.e - old.s) + 60) || (r.e - r.s) * 2 > old.e - old.s ? { ...r, changed: old.changed, moved: old.moved, held: true } : null;
  }
  return {
    forget() { was = null; things = []; at = new Map(); },
    /* Map: id -> what locate() gives; `held`: it was followed here through what was typed. `notes`: by id, of when the
       page was open before. */
    update(p, threads, notes) {
      const out = new Map(), next = new Map();
      for (const c of threads) {
        const f = (was !== null ? follow(p, c, at.get(c.id)) : notes && byNote(p, c, notes[c.id])) || locate(p, c);
        out.set(c.id, f);
        next.set(c.id, { key: keyOf(c), s: f.s, e: f.e, changed: f.changed, moved: f.moved, ...(f.thing ? { i: p.things.indexOf(f.thing) } : {}) });
      }
      was = p.t; things = p.things; at = next;
      return out;
    },
    // A comment has other words for its place now: it stays where it is.
    renamed(id, c) { const x = at.get(id); if (x) { x.key = keyOf(c); x.changed = x.moved = false; } },
  };
}

/* ---------- Between the page's words and its Markdown ---------- */
// What can stand between two words of a text in its Markdown: marks, where a link leads, a footnote's number.
// (Each character can only be one of these, so a text that doesn't match is no work.)
const LINK = '\\]\\([^)\\n]*\\)', NOTE = '\\[\\^[^\\]\\s]*\\]', BETWEEN = `(?:${LINK}|${NOTE}|(?!${LINK}|${NOTE})[^\\p{L}\\p{N}])+`;
const inWords = s => s.match(/[\p{L}\p{N}]+/gu) || [];
const lineOf = (p, c) => { let a = 0, z = p.lines.length - 1; while (a < z) { const m = (a + z + 1) >> 1; if (p.lines[m].s <= c) a = m; else z = m - 1; } return a; };
// Where each line of the text begins, kept for the text that was asked last; and the line a place of it is in.
let rows = { text: null, at: [] };
export function startsOf(text) {
  if (rows.text !== text) { const at = [0]; for (let i = text.indexOf('\n'); i >= 0; i = text.indexOf('\n', i + 1)) at.push(i + 1); rows = { text, at }; }
  return rows.at;
}
export function rowOf(text, pos) {
  const at = startsOf(text);
  let a = 0, z = at.length - 1;
  while (a < z) { const m = (a + z + 1) >> 1; if (at[m] <= pos) a = m; else z = m - 1; }
  return a;
}
function nthOf(re, s, n) { let m = null, hit = null; re.lastIndex = 0; while (n-- > 0 && (m = re.exec(s))) hit = m; return hit; }
const countOf = (re, s) => { let n = 0; re.lastIndex = 0; while (re.exec(s)) n++; return n; };
/* Where {s, e} or {thing} of the page is in its text: {a, b}. (Kept: it is asked for each comment whenever they are drawn.) */
const found = new WeakMap();
export function sourceOf(p, text, at) {
  const had = found.get(at);
  if (had && had.p === p && had.text === text) return had.r;
  const r = inSource(p, text, at);
  found.set(at, { p, text, r });
  return r;
}
function inSource(p, text, at) {
  const starts = startsOf(text), from = L => starts[L] ?? text.length, whole = L => ({ a: from(L), b: from(L) + text.slice(from(L), from(L + 1)).trimEnd().length });
  if (!p.lines.length) return whole(0);
  if (at.thing) { const own = at.thing.el.closest('[data-line]'); return whole(own ? +own.dataset.line : p.lines[lineOf(p, at.thing.s)].line); }
  const s = at.s ?? at.near ?? 0, k = lineOf(p, s), z = lineOf(p, Math.max(s, (at.e ?? s) - 1)), a = from(p.lines[k].line), b = z + 1 < p.lines.length ? from(p.lines[z + 1].line) : text.length;
  const words = at.e ? inWords(p.t.slice(s, at.e)) : [], src = text.slice(a, b);
  if (!words.length) return whole(p.lines[k].line);
  const at0 = ws => { const re = new RegExp(ws.join(BETWEEN), 'gu'); return nthOf(re, src, countOf(re, p.t.slice(p.lines[k].s, s)) + 1); };
  const m = at0(words);
  if (m) return { a: a + m.index, b: a + m.index + m[0].length };
  const head = at0(words.slice(0, 2)) || at0(words.slice(0, 1)), last = words.slice(-2).join(BETWEEN);
  if (!head) return whole(p.lines[k].line);
  const re = new RegExp(last, 'gu'); re.lastIndex = head.index + head[0].length;
  const tail = re.exec(src);
  return { a: a + head.index, b: a + (tail && tail.index - head.index < 3 * (at.e - s) + 200 ? tail.index + tail[0].length : head.index + head[0].length) };
}
/* What of the page a piece of its text is: {s, e}, {thing} or {page}. */
export function placeOf(p, text, a, b) {
  const row = rowOf(text, a);
  let k = -1;
  while (k + 1 < p.lines.length && p.lines[k + 1].line <= row) k++;
  if (k < 0) return { page: true };
  const { s, line } = p.lines[k], e = k + 1 < p.lines.length ? p.lines[k + 1].s : p.t.length, start = startsOf(text)[line] ?? text.length;
  const thing = p.things.find(x => { const own = x.el.closest('[data-line]'); return own && +own.dataset.line === line; }), piece = text.slice(a, b);
  if (thing && thing.kind === 'diagram') return { thing };
  const words = inWords(piece.replace(/\]\([^)\n]*(?:\)|$)|\[\^[^\]\s]*\]|^\s*\[[ xX]\]/gm, ' '));
  if (words.length) {
    const re = new RegExp(words.join(BETWEEN), 'gu'), rest = p.t.slice(s), m = nthOf(re, rest, countOf(re, text.slice(start, a)) + 1) || nthOf(re, rest, 1);
    if (m) return { s: s + m.index, e: s + m.index + m[0].length };
  }
  return thing ? { thing } : e > s ? { s, e } : { page: true };
}
