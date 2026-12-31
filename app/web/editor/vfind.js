/* Find and replace in the Visual view: what is searched is the text as it is read, line by line, not its
   Markdown, so `bold words` is found in `**bold** words`. What isn't typed in the page (diagrams, embedded pages,
   definition lists, footnotes) is searched too, piece by piece as it is shown.

   A match is replaced in the page itself, in the formatting its first character has. In a part that is only
   edited as source it is replaced there, if the source holds the text as often as it is shown: then it is
   known which is which. Otherwise it stays.

   Matches are painted with the CSS Custom Highlight API: the page's elements aren't touched. */
import { HOLDER } from './mdwrite.js';
import { isEl, isText, isFixed } from './vstruct.js';

const HIGHLIGHTS = !!(window.CSS && CSS.highlights && typeof Highlight === 'function');
const NAMES = ['v-find', 'v-find-cur', 'v-terms'];
// In a part: what isn't its text, and what holds a piece of it.
const SKIP = '.mmd-bar,.cb-bar,.mmd-err,.fn-back,.img-fold,.img-bar,.img-bg,style,title,desc,defs,button';
const PIECE = 'text,foreignObject,p,li,dt,dd,td,th,h1,h2,h3,h4,h5,h6,pre,summary,figcaption,div,dl,article';

/* v, from visual.js: root, pane, S (vstruct.js); tail(): the footnotes' element or null; text(); act(fn), newStep(),
   partAt(el), setPart(p, raw); shown(el): unfold the section it is in; join(fn): what it changes belongs to the step before; each(blocks, fn): fn changes
   lines in these blocks, and all are written at once. False if they can't be: then nothing is changed. */
export function finder(v) {
  const { root, pane, S } = v, D = root.ownerDocument;

  /* ---------- The text as it is read ---------- */
  // A piece: {el: a line, or the part it is in, fixed: whether that is a part, t: its text, at: [{n, s}], the text
  // nodes, breaks and pictures and where in `t` each begins}
  const plain = (s, code) => { const x = s.replaceAll(HOLDER, '').replaceAll('\u00a0', ' '); return code ? x : x.replaceAll('\n', ' '); };
  function read(line) {
    const code = S.kind(line) === 'code', out = { el: line, fixed: false, t: '', at: [] };
    (function walk(e) {
      for (const n of e.childNodes) {
        if (!isText(n) && !isEl(n)) continue;
        const one = isEl(n) && (n.tagName === 'BR' || n.tagName === 'IMG' || isFixed(n));
        if (isEl(n) && !one) { walk(n); continue; }
        out.at.push({ n, s: out.t.length });
        out.t += one ? (n.tagName === 'BR' ? '\n' : '\ufffc') : plain(n.data, code);
      }
    })(line);
    return out;
  }
  function readPart(el, out) {
    let last = null, box = null;
    const w = D.createTreeWalker(el, 4);
    while (w.nextNode()) {
      const n = w.currentNode, up = n.parentElement;
      if (up.closest(SKIP) || (!n.data.trim() && !last)) continue;
      const b = up.closest(PIECE);
      if (b !== box || !last) { if (!n.data.trim()) continue; box = b; last = { el, fixed: true, t: '', at: [] }; out.push(last); }
      last.at.push({ n, s: last.t.length }); last.t += plain(n.data, !!up.closest('pre'));
    }
  }
  function pieces() {
    const out = [], tail = v.tail();
    for (const b of root.children) {
      if (b === tail) { for (const li of b.querySelectorAll('.footnotes > ol > li')) readPart(li, out); continue; }
      for (const u of S.unitsIn(b)) {
        if (!isFixed(u)) { if (S.kind(u) !== 'title' || S.isOwnTitle(u.closest('.callout'))) out.push(read(u)); }      // (`Tip` is no text, but what kind it is)
        else if (!u.matches('hr,.toc')) readPart(u, out);
      }
    }
    return out;
  }
  // Where in a text node its k-th character is.
  function raw(data, k) { let i = 0; for (; i < data.length && (k > 0 || data[i] === HOLDER); i++) if (data[i] !== HOLDER) k--; return i; }
  const holding = (p, c) => { let k = p.at.length - 1; while (k > 0 && p.at[k].s > c) k--; return p.at[k]; };
  const place = (p, c, after) => {                // before the c-th character, or behind it
    const { n, s } = holding(p, c);
    return isText(n) ? [n, raw(n.data, c - s) + (after ? 1 : 0)] : [n.parentNode, [...n.parentNode.childNodes].indexOf(n) + (after ? 1 : 0)];
  };
  function rangeOf(m) {
    const r = D.createRange();
    r.setStart(...place(m.p, m.s)); r.setEnd(...place(m.p, m.e - 1, true));
    return r;
  }

  /* ---------- Finding ---------- */
  // {list: [{p: piece, i: which one, s, e, m}], capped}
  function find(re, max = Infinity) {
    const list = [];
    for (const [i, p] of pieces().entries()) {
      re.lastIndex = 0;
      for (let m; (m = re.exec(p.t));) {
        if (!m[0]) { re.lastIndex++; continue; }
        if (list.length >= max) return { list, capped: true };
        list.push({ p, i, s: m.index, e: m.index + m[0].length, m });
      }
    }
    return { list, capped: false };
  }
  // The first match at or behind a place in the page, or after it only (`past`); -1: none.
  function from(list, r, past) {
    return list.findIndex(m => { const [n, k] = place(m.p, m.s), c = r.comparePoint(n, k); return c > 0 || (!past && c === 0); });
  }
  function paint(list, cur, terms) {
    if (!HIGHLIGHTS) return;
    const marks = [list.filter(m => m !== cur), cur ? [cur] : [], terms];
    marks.forEach((ms, k) => {
      if (!ms.length) { CSS.highlights.delete(NAMES[k]); return; }
      const h = new Highlight(...ms.map(m => { const a = place(m.p, m.s), z = place(m.p, m.e - 1, true); return new StaticRange({ startContainer: a[0], startOffset: a[1], endContainer: z[0], endOffset: z[1] }); }));
      h.priority = [1, 2, 0][k];
      CSS.highlights.set(NAMES[k], h);
    });
  }
  // A match in sight, below `top` pixels of the pane.
  function show(m, top) {
    v.shown(m.p.el);
    for (let d = m.p.at[0].n.parentElement; d && d !== root; d = d.parentElement) if (d.tagName === 'DETAILS') d.open = true;
    const r = rangeOf(m);
    for (let e = r.startContainer.parentElement; e && e !== root; e = e.parentElement) {
      if (e.scrollWidth <= e.clientWidth + 1 || !/auto|scroll/.test(getComputedStyle(e).overflowX)) continue;
      const a = r.getBoundingClientRect(), b = e.getBoundingClientRect();
      if (a.left < b.left + 8 || a.right > b.right - 8) e.scrollLeft += a.left - b.left - 40;
    }
    const a = r.getBoundingClientRect(), b = pane.getBoundingClientRect(), v0 = window.visualViewport, low = Math.min(b.bottom, v0 ? v0.offsetTop + v0.height : b.bottom);
    if (a.top < b.top + top || a.bottom > low - 24) pane.scrollTop += a.top - b.top - Math.max(top, (low - b.top) / 3);
  }

  /* ---------- Replacing ---------- */
  function put(m, s) {
    const { n, s: at } = holding(m.p, m.s), code = S.kind(m.p.el) === 'code', r = rangeOf(m);
    const breaks = !code && m.p.el.tagName === 'P', bits = (code || breaks ? s : s.replace(/\s*\n\s*/g, ' ')).split(breaks ? '\n' : /$^/);
    const nodes = bits.flatMap((x, k) => [...(k ? [D.createElement('br')] : []), D.createTextNode(x)]);
    if (isText(n)) { const rest = n.splitText(raw(n.data, m.s - at)); rest.before(...nodes); r.setStart(rest, 0); }
    else { n.before(...nodes); r.setStartBefore(n); }
    r.deleteContents();
  }
  // Matches in lines replaced, `rep(match)` says by what.
  function putAll(list, rep) {
    const lines = new Map();
    for (const m of list) lines.set(m.p.el, [...(lines.get(m.p.el) || []), m]);
    for (const [line, ms] of lines) { for (const m of ms.reverse()) put(m, rep(m.m, m.p.t)); S.tidy(line); }
  }
  // Matches in one part, in its source. How many were.
  function putPart(el, list, all, re, rep) {
    const p = v.partAt(el);
    if (!p || p.kind === 'embed') return 0;
    const src = p.raw.join('\n'), there = [];
    re.lastIndex = 0;
    for (let m; (m = re.exec(src));) { if (!m[0]) re.lastIndex++; else there.push(m); }
    if (there.length !== all.length) return 0;
    let out = '', k = 0;
    for (const m of list) { const x = there[all.indexOf(m)]; out += src.slice(k, x.index) + rep(x, src); k = x.index + x[0].length; }
    return v.setPart(p, (out + src.slice(k)).split('\n')) ? list.length : 0;
  }
  // One match, or all there are, replaced as one step for Undo. How many were.
  function replaceOne(m, all, re, rep) {
    v.newStep();
    if (m.p.fixed) return putPart(m.p.el, [m], all.filter(x => x.p.el === m.p.el), re, rep);
    const was = v.text(), same = rep(m.m, m.p.t) === m.m[0];
    v.act(() => putAll([m], rep));
    return same || v.text() !== was ? 1 : 0;
  }
  function replaceAll(re, rep) {
    let done = 0;
    v.newStep();
    // The parts first, the last one first: each one changed may draw others again.
    const parts = () => { const out = new Map(); for (const m of find(re).list) if (m.p.fixed) out.set(m.p.el, [...(out.get(m.p.el) || []), m]); return [...out]; };
    for (let k = parts().length - 1; k >= 0; k--) { const x = parts()[k]; if (x) done += putPart(x[0], x[1], x[1], re, rep); }
    const lines = () => find(re).list.filter(m => !m.p.fixed), now = lines(), blocks = [...new Set(now.map(m => S.blockOf(m.p.el)))], was = v.text();
    if (!now.length) return done;
    v.join(() => { if (blocks.length < 9 || !v.each(blocks, () => putAll(now, rep))) v.act(() => putAll(lines(), rep)); });
    return done + (v.text() !== was || now.every(m => rep(m.m, m.p.t) === m.m[0]) ? now.length : 0);
  }
  return { find, from, rangeOf, paint, show, replaceOne, replaceAll };
}
