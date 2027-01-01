/* Writing Markdown from the rendered page, for the Visual view: the way back from MD.parse().

   MD.parse(text, {edit: true}) gives the top-level blocks with their source lines and, as attributes,
   the little their HTML would otherwise lose. This module turns such a block, as the user left it, into
   Markdown again:

   - write(els): Markdown for some block elements, in one plain style.
   - shape(els): what the elements show, as a string. Two blocks with the same shape look the same,
     whatever their Markdown (`*a*` or `_a_`, wrapped or not) or the nesting of their tags.
   - editable(els): whether the block survives being written and read again. One that doesn't
     must not be edited in place, only as source.
   - rewrite(source, was, now): the source with the change from `was` to `now` made in it and the rest
     left as it was written; null when no Markdown shows `now`.
   - replaceBlocks(text, doc, i, n, now): the same in a whole document, as one range to replace.

   Nothing here is trusted to be right: every text is parsed again and must have the shape that was
   asked for, or it isn't used. */
import { MD } from './md.js';
import { diff3 } from './diff.js';

/* ---------- Reading the elements ---------- */
const INLINE = { STRONG: 'strong', B: 'strong', EM: 'em', I: 'em', DEL: 'del', S: 'del', STRIKE: 'del', MARK: 'mark' };
const BLOCKS = new Set(['P', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'UL', 'OL', 'LI', 'BLOCKQUOTE', 'HR', 'DIV', 'PRE', 'TABLE', 'DETAILS', 'DL', 'NAV', 'SECTION']);
const has = (el, c) => el.classList.contains(c);
const attr = (el, k) => el.getAttribute(k);
const isText = n => n.nodeType === 3;
const isEl = n => n.nodeType === 1;
const blank = s => !/[^ \t\n]/.test(s);       // (a no-break space is text)

// What kind of block an element is, with the parts that matter. null: just a wrapper around blocks.
function kindOf(el) {
  const t = el.tagName;
  if (attr(el, 'data-md') != null) return { kind: 'raw', md: attr(el, 'data-md') };
  if (/^H[1-6]$/.test(t)) return { kind: 'heading', level: +t[1] };
  if (t === 'P') return { kind: 'p' };
  if (t === 'HR') return { kind: 'hr' };
  if (t === 'UL' || t === 'OL') return { kind: 'list', ordered: t === 'OL', start: +(attr(el, 'start') || 1), loose: has(el, 'loose'), items: [...el.children].filter(x => x.tagName === 'LI') };
  if (t === 'DL') return { kind: 'dl', items: [...el.children].filter(x => x.tagName === 'DT' || x.tagName === 'DD') };
  if (t === 'NAV' && has(el, 'toc')) return { kind: 'toc' };
  if (t === 'SECTION') return { kind: 'notes' };
  if (has(el, 'callout')) {
    const type = (/(?:^|\s)callout-(note|tip|important|warning|caution)(?:\s|$)/.exec(el.className) || [])[1] || 'note';
    const title = [...el.children].find(x => has(x, 'callout-title')), body = [...el.children].find(x => has(x, 'callout-body'));
    const fold = attr(el, 'data-fold') || (t === 'DETAILS' ? (el.open ? '+' : '-') : '');      // (the Visual view shows it open, as a <div>)
    return { kind: 'callout', type, fold, title: title && ([...title.children].find(x => x.tagName === 'SPAN') || title), body };
  }
  if (t === 'BLOCKQUOTE') return { kind: 'quote' };
  if (t === 'PRE' || has(el, 'codeblock')) {
    const code = el.querySelector('code') || el, lang = (/(?:^|\s)language-(\S+)/.exec(code.className) || [])[1] || '';
    return { kind: 'code', info: attr(el, 'data-info') ?? lang, indented: attr(el, 'data-indented') != null, code: code.textContent };
  }
  if (t === 'TABLE' || has(el, 'table-wrap')) {
    const rows = [...el.querySelectorAll('tr')].map(r => [...r.children].filter(c => c.tagName === 'TH' || c.tagName === 'TD'));
    return { kind: 'table', rows, align: (rows[0] || []).map(c => c.style.textAlign || '') };
  }
  return null;
}
// The blocks in a container. Text and inline elements standing among them make a paragraph.
function kids(el) {
  const out = [];
  let run = null;
  for (const n of el.childNodes) {
    if (isEl(n) && BLOCKS.has(n.tagName)) {
      run = null;
      const k = kindOf(n);
      if (k) out.push({ ...k, el: n }); else out.push(...kids(n));
    } else if (isText(n) ? (run || !blank(n.data)) : isEl(n) && n.tagName !== 'INPUT') {
      if (!run) out.push(run = { kind: 'p', nodes: [] });
      run.nodes.push(n);
    }
  }
  return out;
}
const kidsOf = els => kids({ childNodes: els });
const inlineOf = b => (b.nodes ? b.nodes : [...b.el.childNodes]);

// The inline content as tokens: {t: 'text', v}, {t: 'br'}, {t: 'open' | 'close', m, k} (k pairs them),
// and what is written in one piece: code, link (with its own tokens in `in`), img, wiki, fn, tag.
let pair = 0;
// Where the Visual view keeps the caret in an empty mark (bold turned on, nothing typed yet): no text.
export const HOLDER = '\ufeff';
const HOLD = /\ufeff/g;
const TAG = /^#[\p{L}\p{N}_](?:[\p{L}\p{N}_/-]*[\p{L}\p{N}_])?/u;
function tokensOf(nodes, on = new Set()) {
  const out = [];
  for (const n of nodes) {
    if (isText(n)) { const v = n.data.replace(HOLD, ''); if (v) out.push({ t: 'text', v }); continue; }
    if (!isEl(n)) continue;
    const tag = n.tagName, m = INLINE[tag];
    if (tag === 'INPUT' || tag === 'BUTTON' || tag === 'svg') continue;
    if (tag === 'BR') out.push({ t: 'br' });
    else if (m) {
      const inner = tokensOf(n.childNodes, new Set(on).add(m));
      if (on.has(m)) out.push(...inner); else { const k = ++pair; out.push({ t: 'open', m, k }, ...inner, { t: 'close', m, k }); }
    }
    else if (tag === 'CODE') { const v = n.textContent.replace(HOLD, ''); if (v) out.push({ t: 'code', v }); }
    else if (tag === 'IMG') {
      const id = attr(n, 'data-img');
      out.push({
        t: 'img', src: attr(n, 'data-dropped') ?? (id != null ? 'img:' + id : attr(n, 'data-rel') ?? attr(n, 'data-remote') ?? attr(n, 'src') ?? ''),
        alt: attr(n, 'data-alt') ?? attr(n, 'alt') ?? '', title: attr(n, 'title') || '', w: attr(n, 'width') || '', h: attr(n, 'height') || '',
      });
    }
    else if (tag === 'SUP' && attr(n, 'data-fn') != null) out.push({ t: 'fn', v: attr(n, 'data-fn') });
    else if (tag === 'A' && attr(n, 'data-wl') != null) out.push({ t: 'wiki', title: attr(n, 'data-wl'), head: attr(n, 'data-wh') || '', show: n.textContent.replaceAll(HOLDER, '') });
    else if (tag === 'A') out.push({ t: 'link', href: attr(n, 'data-dropped') ?? attr(n, 'href') ?? '', title: attr(n, 'title') || '', in: tokensOf(n.childNodes, on) });
    else if (tag === 'SPAN' && has(n, 'tag')) {                          // (typed in, it may be a tag and more text)
      const v = n.textContent.replace(HOLD, ''), m = TAG.exec(v);
      if (m) out.push({ t: 'tag', v: m[0] });
      if (!m || m[0] !== v) out.push({ t: 'text', v: m ? v.slice(m[0].length) : v });
    }
    else out.push(...tokensOf(n.childNodes, on));
  }
  return tidy(out);
}
// Spaces moved out of the marks around them (`**bold **` is not bold), marks that hold nothing dropped,
// no spaces around line breaks, the same mark closed and opened again joined, neighbouring texts (and code spans) joined.
function tidy(ts) {
  for (let again = true; again;) {
    again = false;
    const out = [];
    for (const t of ts) {
      const p = out[out.length - 1];
      if (t.t === 'text' && !t.v) continue;
      if (p && p.t === t.t && (t.t === 'text' || t.t === 'code')) { out[out.length - 1] = { t: t.t, v: p.v + t.v }; continue; }
      if (p && p.t === 'open' && t.t === 'close') { out.pop(); again = true; continue; }
      if (p && p.t === 'close' && t.t === 'open' && p.m === t.m) {
        out.pop();
        const end = ts.find(x => x.t === 'close' && x.k === t.k);
        ts = ts.map(x => (x === end ? { ...x, k: p.k } : x));
        out.push(...ts.slice(ts.indexOf(t) + 1));
        again = true;
        break;
      }
      if (p && p.t === 'open' && t.t === 'text' && /^\s/.test(t.v)) {
        const sp = /^\s+/.exec(t.v)[0];
        out.splice(-1, 1, { t: 'text', v: sp }, p); again = true;
        if (t.v.length > sp.length) out.push({ t: 'text', v: t.v.slice(sp.length) });
        continue;
      }
      if (p && p.t === 'text' && t.t === 'close' && /\s$/.test(p.v)) {
        const sp = /\s+$/.exec(p.v)[0], rest = p.v.slice(0, -sp.length);
        out.pop(); again = true;
        if (rest) out.push({ t: 'text', v: rest });
        out.push(t, { t: 'text', v: sp });
        continue;
      }
      if (p && t.t === 'text' && p.t === 'br' && /^[ \t\n]/.test(t.v)) { again = true; out.push({ t: 'text', v: t.v.replace(/^[ \t\n]+/, '') }); continue; }
      if (p && t.t === 'br' && p.t === 'text' && /[ \t\n]$/.test(p.v)) { again = true; out[out.length - 1] = { t: 'text', v: p.v.replace(/[ \t\n]+$/, '') }; out.push(t); continue; }
      if (p && t.t === 'br' && p.t === 'open') { out.splice(-1, 0, t); again = true; continue; }
      if (p && t.t === 'close' && p.t === 'br') { out.pop(); out.push(t, p); again = true; continue; }
      out.push(t);
    }
    // A tag is one only at the start or after a space, and takes in the letters that follow it.
    ts = out.map((t, i) => {
      const p = out[i - 1] && out[i - 1].t === 'text' && !out[i - 1].v ? out[i - 2] : out[i - 1], n = out[i + 1];
      if (t.t !== 'tag') return t;
      if (p && p.t !== 'br' && !(p.t === 'text' && /[\s(]$/.test(p.v))) { again = true; return { t: 'text', v: t.v }; }
      if (!n || n.t !== 'text') return t;
      const v = TAG.exec(t.v + n.v)[0];
      if (v === t.v) return t;
      again = true; out[i + 1] = { t: 'text', v: n.v.slice(v.length - t.v.length) };
      return { t: 'tag', v };
    });
  }
  return ts;
}
// Without the line breaks and spaces at the ends, which a block doesn't show (a browser leaves a <br> or
// a no-break space at the end of what is typed in).
function trimEnds(ts) {
  ts = ts.slice();
  const gone = t => t && (t.t === 'br' || (t.t === 'text' && !t.v.trim()));
  while (gone(ts[0])) ts.shift();
  while (gone(ts[ts.length - 1])) ts.pop();
  if (ts.length && ts[0].t === 'text') ts[0] = { t: 'text', v: ts[0].v.trimStart() };
  const z = ts.length - 1;
  if (z >= 0 && ts[z].t === 'text') ts[z] = { t: 'text', v: ts[z].v.trimEnd() };
  return ts;
}
const wikiShown = t => (t.head ? (t.title ? `${t.title} › ${t.head}` : t.head) : t.title);

/* ---------- What it looks like ---------- */
// The inline content as runs of text with the marks on them. Spaces carry no marks, and any run of
// spaces and line ends is one space, as on screen. `cell`: a line break is a space there; `heading`: tags are text.
function shapeInline(ts, cell, heading) {
  const runs = [];
  let gap = false;
  const put = (marks, kind, v) => {
    if (gap && runs.length && runs[runs.length - 1][1] !== 'br' && kind !== 'br') runs.push(['', 'sp', ' ']);
    gap = false;
    const p = runs[runs.length - 1];
    if (p && (kind === 'text' || kind === 'code') && p[1] === kind && p[0] === marks) p[2] += v; else runs.push([marks, kind, v]);
  };
  const walk = (list, on) => {
    for (const t of list) {
      const marks = [...on].sort().join(' ');
      if (t.t === 'open') on = new Set(on).add(t.m);
      else if (t.t === 'close') { on = new Set(on); on.delete(t.m); }
      else if (t.t === 'text') for (const w of t.v.split(/([ \t\n]+)/)) { if (!w) continue; if (blank(w)) gap = true; else put(marks, 'text', w); }
      else if (t.t === 'br') { if (cell) gap = true; else put('', 'br', ''); }
      else if (t.t === 'link') walk(t.in, new Set(on).add(`link ${JSON.stringify([t.href, t.title])}`));
      else if (t.t === 'code') put(marks, 'code', t.v.replace(/\n/g, ' '));
      else if (t.t === 'img') put(marks, 'img', [t.src, t.alt.replace(/\s+/g, ' '), t.title, t.w, t.h]);
      else if (t.t === 'wiki') put(marks, 'wiki', [t.title, t.head, t.show.trim()]);
      else put(marks, heading && t.t === 'tag' ? 'text' : t.t, t.v);
    }
  };
  walk(trimEnds(ts), new Set());
  return runs;
}
// A table is looked at whole with every key typed in it, though only one cell changes: what the others say is kept,
// by their HTML, in two halves of which the older one goes when the newer one is full.
const CELLS = 8000;
function cellMemo(make) {
  let now = new Map(), old = new Map();
  return (cell, kind = '', ...a) => {
    const one = cell.childNodes.length === 1 && isText(cell.firstChild), key = kind + (one ? 't' + cell.firstChild.data : 'h' + cell.innerHTML);
    let v = now.get(key) ?? old.get(key);
    if (v === undefined) v = make(cell, ...a);
    if (now.size >= CELLS) { old = now; now = new Map(); }
    now.set(key, v);
    return v;
  };
}
const cellShape = cellMemo(c => shapeInline(tokensOf(c.childNodes), true));
const cellText = cellMemo((c, st) => writeInline([...c.childNodes], { ...st, line: true, cell: true }));
const styleKey = st => `${st.em}${st.br}${st.all ? 1 : 0} `;
// The same for a list's items. (Whether a box is ticked isn't in their HTML: an item with boxes further in is looked at each time.)
function itemMemo(make) {
  let now = new Map(), old = new Map();
  return (li, kind = '', ...a) => {
    const html = li.innerHTML, box = html.indexOf('<input');
    if (box >= 0 && (checked(li) == null || html.includes('<input', box + 1))) return make(li, ...a);
    const key = kind + html;
    let v = now.get(key) ?? old.get(key);
    if (v === undefined) v = make(li, ...a);
    if (now.size >= CELLS) { old = now; now = new Map(); }
    now.set(key, v);
    return v;
  };
}
const itemShape = itemMemo(li => shapes(kids(li)));
const itemLines = itemMemo((li, st, ctx) => writeBlocks(kids(li), st, ctx));
function shapeOf(b) {
  const line = (nodes, cell) => shapeInline(tokensOf(nodes), cell);
  switch (b.kind) {
    case 'raw': return ['raw', b.md.trim()];
    case 'heading': return ['h' + b.level, shapeInline(tokensOf(inlineOf(b)), true, true)];
    case 'p': return ['p', line(inlineOf(b))];
    // (Not whether a list is loose: that follows from the blank lines its items need, so a change may alter it.)
    case 'list': return [b.ordered ? 'ol' : 'ul', b.ordered ? b.start : 0, b.items.map(li => [checked(li), itemShape(li)])];
    case 'dl': return ['dl', b.items.map(x => [x.tagName, line([...x.childNodes])])];
    case 'quote': return ['quote', shapes(kids(b.el))];
    case 'callout': { const own = b.title ? line([...b.title.childNodes], true) : [];       // (without one of its own it shows its type)
      return ['callout', b.type, b.fold, own.length ? own : [['', 'text', typeName(b.type)]], b.body ? shapes(kids(b.body)) : []]; }
    case 'code': return ['code', b.info, b.code.replace(/^\t+/gm, t => '    '.repeat(t.length))];   // as MD.parse() shows tabs
    case 'table': return ['table', b.align, b.rows.map(r => r.map(c => cellShape(c)))];
    default: return [b.kind];
  }
}
const typeName = t => t[0].toUpperCase() + t.slice(1);
const checked = li => { for (let c = li.firstElementChild; c; c = c.nextElementSibling) if (c.tagName === 'INPUT') return c.checked; return null; };
// Without empty paragraphs, which can't be written; definition lists in a row are one.
function shapes(list) {
  const out = [];
  for (const b of list) {
    const s = shapeOf(b), p = out[out.length - 1];
    if (s[0] === 'p' && !s[1].length) continue;
    if (p && s[0] === 'dl' && p[0] === 'dl') p[1].push(...s[1]); else out.push(s);
  }
  return out;
}
export const shape = els => JSON.stringify(shapes(kidsOf(els)));

/* ---------- Writing ---------- */
const PUNCT = /[!"#$%&'()*+,\-./:;<=>?@[\\\]^_`{|}~]/;
const WORD = /\w/;
// A text with a backslash before what would read as Markdown. `prev` and `next` are the characters
// around it ('' at the block's ends). st.all: before everything that could, needed or not.
function escText(s, prev, next, st) {
  let out = '';
  for (let i = 0; i < s.length; i++) {
    const c = s[i], p = i ? s[i - 1] : prev, n = i + 1 < s.length ? s[i + 1] : next, rest = s.slice(i);
    let e = false;
    if (c === '\\') e = !n || n === '\n' || PUNCT.test(n);
    else if (c === '`') e = true;
    else if (c === '|') e = !!st.cell;
    else if (c === '*') e = !(/\s|^$/.test(p) && /\s|^$/.test(n));
    else if (c === '_') e = !((WORD.test(p) && WORD.test(n)) || (/\s|^$/.test(p) && /\s|^$/.test(n)));
    else if (c === '~' || c === '=') e = p === c || n === c;
    else if (c === '[') e = !!st.link || n === '[' || n === '^' || /^\[[^\]]*\][([]/.test(rest + next);
    else if (c === ']') e = !!st.link;
    else if (c === '!') e = n === '[';
    else if (c === '<') e = /[A-Za-z/!?]/.test(n);                        // HTML elsewhere, an address here
    else if (c === '&') e = /^&#?\w+;/.test(rest);                        // a character reference elsewhere
    else if (c === ':') e = /(?:^|[^A-Za-z])https?$/i.test((prev + s.slice(0, i)).slice(-6)) && rest.startsWith('://');
    else if (c === '.') e = /(?:^|\W)www$/i.test((prev + s.slice(0, i)).slice(-4)) && /\S/.test(n);
    else if (c === '#') e = !st.heading && /^$|[\s(]/.test(p) && /^#[\p{N}_/-]*\p{L}/u.test(rest + next);
    if (!e && st.all) e = /[\\`*_~=[\]<>#|!&]/.test(c);
    out += e ? '\\' + c : c;
  }
  return out;
}
const LINK = '\u0002';                          // before a [ that is a link's, not text, at the start of a line
// The start of a line of a paragraph that would read as another block.
function escLine(l) {
  let m;
  if (l[0] === LINK) return l.slice(1);
  if ((m = /^\[\^[^\]]+\](?=:)/.exec(l))) return m[0] + '\\' + l.slice(m[0].length);     // a footnote's number, then a colon
  if (/^(?:#{1,6}(?:\s|$)|>|[-+*](?:\s|$)|=+\s*$|-+\s*$|([-*_])(?:[ \t]*\1){2,}[ \t]*$|~{3}|:\s|:?-[-:| ]*$|\|)/.test(l)) return '\\' + l;
  if ((m = /^(\d{1,9})([.)])(?=\s|$)/.exec(l))) return m[1] + '\\' + l.slice(m[1].length);
  if (/^\[(?:[ xX]\](?:\s|$)|!|toc\]\s*$|[^\]]+\]:)/i.test(l)) return '\\' + l;
  return l;
}
function codeSpan(v, st) {
  v = v.replace(/\n/g, ' ');
  let n = 1;
  for (const m of v.match(/`+/g) || []) if (m.length >= n) n = m.length + 1;
  const f = '`'.repeat(n), pad = /^`|`$/.test(v) || (/^ .* $/.test(v) && v.trim()) ? ' ' : '';
  v = f + pad + v + pad + f;
  return st.cell ? v.replace(/\|/g, '\\|') : v;
}
const inCell = (s, st) => (st.cell ? s.replace(/\|/g, '\\|') : s);
function dest(href, title, st) {
  let d = href.replace(/\\(?=[!-/:-@[-`{-~])/g, '\\\\');
  if (!d || /[\s<>]/.test(d) || !/^[^\s()]*(?:\([^\s()]*\)[^\s()]*)*$/.test(d)) d = `<${d.replace(/[<>\n]/g, c => encodeURIComponent(c))}>`;
  return inCell(`(${d}${title ? ` "${title.replace(/["\\]/g, '\\$&')}"` : ''})`, st);
}
function image(t, st) {
  if (t.w && /^\d+$/.test(t.w)) {                                       // a size can only be written this way
    const alt = t.alt && t.alt !== t.src.replace(/^.*\//, '') ? '|' + t.alt : '';
    return inCell(`![[${t.src}${alt}|${t.w}${/^\d+$/.test(t.h) ? 'x' + t.h : ''}]]`, st);
  }
  return inCell(`![${t.alt.replace(/\\(?=[!-/:-@[-`{-~])|[[\]`]/g, '\\$&')}]`, st) + dest(t.src, t.title, st);
}
// An address that is its own text: bare, or in <> where something follows that would be read into it.
function autolink(t, prev, next, st) {
  if (t.title || t.in.length !== 1 || t.in[0].t !== 'text') return null;
  const u = t.in[0].v;
  if (t.href !== u && t.href !== 'https://' + u && t.href !== 'mailto:' + u) return null;
  if (/^(?:https?:\/\/|www\.)[^\s<>()"'|\\]*[^\s<>()"'|\\.,:;!?\]*_~&]$/i.test(u) && t.href !== 'mailto:' + u && /^$|[\s("']/.test(prev) && /^[.,:;!?]*(?:\s|$)/.test(next) && !st.all) return u;
  if (t.href !== 'https://' + u && /^(?:(?:https?|mailto|ftp):[^\s<>|\\`]+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+)$/i.test(u)) return `<${u}>`;
  return null;
}
const DELIM = { strong: '**', del: '~~', mark: '==' };
function writeTokens(ts, st) {
  const text = t => (t ? { text: t.v, code: '`', br: ' ', link: '[', img: '!', wiki: '[', fn: '[', tag: '#', open: '*', close: '*' }[t.t] : '');
  const out = [], shut = new Map();
  let last = '';                                // the last character written (reading it off a long text that still grows is slow)
  const add = s => { if (s) { out.push(s); last = s[s.length - 1]; } };
  ts.forEach((t, i) => { if (t.t === 'close' && !shut.has(t.k)) shut.set(t.k, i); });
  // `*` beside another `*` can be read two ways, `_` there cannot; but `_` only works between non-letters.
  const em = {};
  ts.forEach((t, i) => {
    if (t.t !== 'open' || t.m !== 'em') return;
    const j = shut.get(t.k) ?? -1, strong = x => !!x && (x.t === 'open' || x.t === 'close') && x.m === 'strong';
    const whole = (strong(ts[i - 1]) && strong(ts[j + 1])) || (strong(ts[i + 1]) && strong(ts[j - 1]) && ts[i + 1].k === ts[j - 1].k);
    const crowded = !whole && [ts[i - 1], ts[i + 1], ts[j - 1], ts[j + 1]].some(x => strong(x) || (x && x.t !== 'text' && x.m === 'em'));
    const free = !WORD.test(text(ts[i - 1]).slice(-1)) && !WORD.test(text(ts[j + 1])[0] || '');
    em[t.k] = free && (crowded || st.em === '_') ? '_' : '*';
  });
  ts.forEach((t, i) => {
    if (!st.line && !st.link && (t.t === 'link' || t.t === 'wiki') && (!last || last === '\n')) add(LINK);
    const prev = last.replace(/[\n\u0002]/, ''), next = text(ts[i + 1])[0] || '';
    // (two spaces before a line's end would make it a line break)
    if (t.t === 'text') add(escText(t.v.replace(/[ \t]*\n[ \t\n]*/g, st.line ? ' ' : '\n'), prev, next, st));
    else if (t.t === 'br') add(st.line ? ' ' : st.br + '\n');
    else if (t.t === 'open' || t.t === 'close') add(t.m === 'em' ? em[t.k] : DELIM[t.m]);
    else if (t.t === 'code') add(codeSpan(t.v, st));
    else if (t.t === 'img') add(image(t, st));
    else if (t.t === 'fn') add(`[^${t.v}]`);
    else if (t.t === 'wiki') {
      const to = t.title + (t.head ? '#' + t.head : '');
      add(inCell(t.show.trim() === wikiShown(t) ? `[[${to}]]` : `[[${to}|${t.show.trim()}]]`, st));
    }
    else if (t.t === 'tag') add(/^#[\p{L}\p{N}_](?:[\p{L}\p{N}_/-]*[\p{L}\p{N}_])?$/u.test(t.v) && /^$|[\s(]/.test(prev) ? t.v : escText(t.v, prev, next, st));
    else if (t.t === 'link') add(autolink(t, prev, text(ts[i + 1]), st) ?? (t.in.length ? `[${writeTokens(t.in, { ...st, link: true })}]${dest(t.href, t.title, st)}` : ''));
  });
  return out.join('');
}
function writeInline(nodes, st) {
  const s = writeTokens(trimEnds(tokensOf(nodes)), st);
  return st.line ? s : s.split('\n').map(l => escLine(l.replace(/^[ \t]+/, ''))).join('\n');
}
const FENCES = s => Math.max(3, ...(s.match(/^ {0,3}(`{3,})/gm) || []).map(m => m.trim().length + 1));
// The blocks as lines of Markdown. `ctx`: {li: directly in a list item, tight: that list is tight}.
function writeBlocks(list, st, ctx = {}) {
  const out = [];
  let last = null;
  for (const b of list) {
    let mark = '';
    if (b.kind === 'list') {                     // a list right after another one like it needs its own marker
      mark = b.ordered ? '.' : st.bullet;
      const m = /[-*+.)]/.exec((b.items[0] && attr(b.items[0], 'data-mark')) || '');
      if (m) mark = m[0];
      if (st.flip || (last && last.kind === 'list' && last.mark === mark)) mark = { '.': ')', ')': '.', '-': '*' }[mark] || '-';
    }
    const lines = writeBlock(b, st, { ...ctx, first: !out.length, after: last && last.kind, mark });
    if (!lines) continue;
    // In a tight list blocks follow each other, but only some lists can begin right after a line of text, and
    // a paragraph right after most blocks, a table after a quote or list, and much after a table, would be read
    // into them.
    if (out.length && (!ctx.tight || (b.kind === 'list' && last.kind === 'p' && !/^(?:[-*+]|1[.)]) +\S/.test(lines[0]))
      || (b.kind === 'p' && !/^(?:heading|hr|code)$/.test(last.kind)) || (QUOTES.test(b.kind) && QUOTES.test(last.kind)) || last.kind === 'table' || (b.kind === 'table' && !/^(?:p|heading|hr|code)$/.test(last.kind)))) out.push('');
    out.push(...lines);
    last = { kind: b.kind, mark };
  }
  return out;
}
const QUOTES = /^(?:quote|callout)$/;
const indent = (lines, by) => lines.map((l, i) => (i && l ? by + l : l));
function writeBlock(b, st, ctx) {
  const line = nodes => writeInline([...nodes], { ...st, line: true });
  switch (b.kind) {
    case 'raw': return b.md.split('\n');
    case 'p': { const s = writeInline(inlineOf(b), st); return s ? s.split('\n') : null; }
    case 'heading': {
      const s = writeInline(inlineOf(b), { ...st, line: true, heading: true }).replace(/(^|\s)(#+)$/, '$1\\$2');
      return ['#'.repeat(b.level) + (s && ' ' + s)];
    }
    case 'hr': return [ctx.li === '*' ? '___' : ctx.li || st.flip ? '***' : '---'];      // (`* ***` is one divider)
    case 'toc': return ['[TOC]'];
    case 'quote': { const lines = writeBlocks(kids(b.el), st); return (lines.length ? lines : ['']).map(l => (l ? '> ' + l : '>')); }
    case 'callout': {
      const own = b.title ? line(b.title.childNodes) : '', name = typeName(b.type);
      const body = b.body ? writeBlocks(kids(b.body), st) : [];
      return [`[!${b.type.toUpperCase()}]${b.fold}${own && own !== name ? ' ' + own : ''}`, ...body].map(l => (l ? '> ' + l : '>'));
    }
    case 'code': {
      const lines = b.code.split('\n');
      if (b.indented && !b.info && !(ctx.li && ctx.first) && ctx.after !== 'list' && !ctx.tight && lines[0].trim() && lines[lines.length - 1].trim()) return lines.map(l => (l ? '    ' + l : l));
      const f = (/`/.test(b.info) ? '~' : '`').repeat(FENCES(b.code));
      return [f + b.info, ...(b.code ? lines : []), f];
    }
    case 'table': {
      const key = styleKey(st), cells = r => '| ' + b.align.map((_, k) => (r[k] ? cellText(r[k], key, st) : '')).join(' | ') + ' |';
      return b.rows.length ? [cells(b.rows[0]), '| ' + b.align.map(a => ({ left: ':--', center: ':-:', right: '--:' }[a] || '---')).join(' | ') + ' |', ...b.rows.slice(1).map(cells)] : null;
    }
    case 'dl': {
      const out = [];
      b.items.forEach((x, k) => {
        if (x.tagName === 'DT') {
          if (k && b.items[k - 1].tagName === 'DD') out.push('');
          out.push(escLine(line(x.childNodes)));
        } else out.push(...indent((': ' + writeInline([...x.childNodes], st)).split('\n'), '  '));
      });
      return out;
    }
    case 'list': {
      const marks = b.items.map(li => attr(li, 'data-mark') || '');
      const same = b.ordered && marks[0] && parseInt(marks[0], 10) === parseInt(marks.slice(1).find(Boolean), 10);      // 1. 1. 1. (a new item has no mark)
      const out = [], ctx2 = { li: ctx.mark, tight: !b.loose }, key = JSON.stringify([st, ctx2]);
      b.items.forEach((li, k) => {
        const space = (/ +$/.exec(marks[k] || marks[k - 1] || marks[0] || '') || [' '])[0];
        const m = (b.ordered ? `${same ? b.start : b.start + k}` : '') + ctx.mark + space, box = checked(li);
        const body = itemLines(li, key, st, ctx2);
        const lines = body.length ? body : [''];
        if (k && b.loose) out.push('');
        out.push(...indent([m + (box == null ? '' : box ? '[x] ' : '[ ] ') + lines[0], ...lines.slice(1)], ' '.repeat(m.length)));
      });
      return out;
    }
    default: return null;
  }
}
// The habits of a document that a new piece of it should follow.
export function styleOf(text) {
  const n = re => (text.match(re) || []).length;
  const bullets = [['-', n(/^\s*- /gm)], ['*', n(/^\s*\* /gm)], ['+', n(/^\s*\+ /gm)]].sort((a, b) => b[1] - a[1]);
  return {
    bullet: bullets[0][0],
    em: n(/(?:^|[\s(])_[^\s_][^_\n]*_(?!\w)/gm) > n(/(?:^|[\s(])\*[^\s*][^*\n]*\*(?!\*)/gm) ? '_' : '*',
    br: n(/\S {2,}\n/g) > n(/\S\\\n/g) ? '  ' : '\\',
  };
}
const PLAIN = { bullet: '-', em: '*', br: '\\' };
export function write(els, style = PLAIN) {
  const lines = writeBlocks(kidsOf(els), { ...PLAIN, ...style });
  if (MD.frontMatter(lines) >= 0) lines[0] = '***';          // a divider, not the start of front matter
  return lines.join('\n');
}

/* ---------- Keeping the source ---------- */
// The elements of some HTML, not attached to the page: nothing in them loads or runs.
export function elements(html) {
  const t = document.createElement('template');
  t.innerHTML = html;
  return [...t.content.children];
}
// opts: what the document is parsed with (wiki, embed, relImg), its `defs`, and `style` (styleOf()).
function shapeOfText(md, opts) {
  return shapeOfHtml(MD.parse(md, { ...opts, edit: true }).blocks.map(b => b.html).join(''));
}
// With every key the same few blocks are looked at again and again, as they were and as they are: the last answers.
const LAST = 12;
function remember(make) {
  const got = new Map();
  return (key, ...a) => {
    if (got.has(key)) { const v = got.get(key); got.delete(key); got.set(key, v); return v; }
    const v = make(...a);
    got.set(key, v);
    if (got.size > LAST) got.delete(got.keys().next().value);
    return v;
  };
}
// … and their elements, which nobody may change.
const seen1 = remember(html => elements(html));
export const elementsOf = html => seen1(html, html);
const shapes1 = remember(html => shape(elementsOf(html))), writes1 = remember((els, style) => write(els, style));
const shapeOfHtml = html => shapes1(html.replace(/ data-(?:line|ln)="\d+"/g, ''), html);
// Markdown for the elements that shows exactly what they show, or null.
function written(els, want, opts) {
  for (const all of [false, true]) {
    const md = write(els, { ...opts.style, all });
    if (shapeOfText(md, opts) === want) return md;
  }
  return null;
}
export const editable = (els, opts = {}) => written(els, shape(els), opts) != null;

const WORDS = /[\p{L}\p{N}]+|[ \t]+|\n|[^]/gu;
const words = s => s.match(WORDS) || [];
const MAX_WORDS = 20000;
// Both changed the same place. Where the change only adds something at one side (`more` before `**bold**`, which
// the source has as `__bold__`), the source's way stays; otherwise the change wins.
function settle({ base, ours, theirs }) {
  const b = base.join(''), t = theirs.join('');
  if (t.endsWith(b)) return t.slice(0, t.length - b.length) + ours.join('');
  return t.startsWith(b) ? ours.join('') + t.slice(b.length) : t;
}
// `base` and `next` are the block before and after the change, both written here; `source` is how the
// document has it. The change made in the source: a three-way merge by words, the change winning.
function carry(base, source, next) {
  if (base === source) return next;
  let B = base.split('\n'), S = source.split('\n'), N = next.split('\n'), head = [], tail = [];
  if (B.length === S.length) {                    // line for line: only the changed lines are looked at
    let a = 0, z = 0;
    while (a < B.length && a < N.length && B[a] === N[a]) a++;
    while (z < B.length - a && z < N.length - a && B[B.length - 1 - z] === N[N.length - 1 - z]) z++;
    head = S.slice(0, a); tail = S.slice(S.length - z);
    B = B.slice(a, B.length - z); S = S.slice(a, S.length - z); N = N.slice(a, N.length - z);
  }
  if (!B.length) return [...head, ...N, ...tail].join('\n');
  const b = words(B.join('\n')), s = words(S.join('\n')), n = words(N.join('\n'));
  if (Math.max(b.length, s.length, n.length) > MAX_WORDS) return [...head, ...N, ...tail].join('\n');
  const mid = diff3(b, s, n).map(h => (h.ok ? h.ok.join('') : settle(h.conflict))).join('');
  return [...head, ...(N.length ? [mid] : []), ...tail].join('\n');
}
// Which of the things in `a` became which in `b` (as texts): the unchanged ones, wherever they went, then the
// others in their order.
function pairs(a, b) {
  const out = Array(b.length), min = Math.min(a.length, b.length);
  let s = 0, e = 0;
  for (; s < min && a[s] === b[s]; s++) out[s] = s;
  for (; e < min - s && a[a.length - 1 - e] === b[b.length - 1 - e]; e++) out[b.length - 1 - e] = a.length - 1 - e;
  const left = a.map((_, i) => i).slice(s, a.length - e), need = b.map((_, j) => j).slice(s, b.length - e);
  for (const j of need) { const k = left.findIndex(i => a[i] === b[j]); if (k >= 0) out[j] = left.splice(k, 1)[0]; }
  need.filter(j => out[j] === undefined).forEach((j, k) => { if (k < left.length) out[j] = left[k]; });
  return out;
}
// A table changed: every cell that says the same keeps its source, with the spaces around it. In a table
// written in even columns, a changed cell fills its column as before, if it fits. `lines`: its source, without
// what stands before it in a list or a quote.
function carryTable(lines, a, b, style) {
  const st = { ...PLAIN, ...style }, key = styleKey(st), say = t => t.rows.map(r => t.align.map((_, k) => (r[k] ? cellText(r[k], key, st) : '')));
  const A = say(a), B = say(b), row = r => r.join('\u0000'), col = (t, k) => t.map(r => r[k]).join('\u0000');
  const rows = pairs(A.map(row), B.map(row)), cols = pairs(a.align.map((_, k) => col(A, k)), b.align.map((_, k) => col(B, k)));
  const src = lines.map(l => {
    const s = l.trim(), bars = MD.cellBars(s), open = bars[0] === 0, shut = bars.length > (open ? 1 : 0) && bars[bars.length - 1] === s.length - 1;
    const cuts = [...(open ? [] : [-1]), ...bars, ...(shut ? [] : [s.length])];
    return { lead: /^\s*/.exec(l)[0], open, shut, bars: bars.join(), cells: cuts.slice(1).map((z, k) => s.slice(cuts[k] + 1, z)) };
  });
  const tight = !/^\s/.test(src[1].cells[0]), even = src.every(x => x.bars === src[0].bars && x.lead === src[0].lead);
  // `t` in the place of `raw`, the source of a cell of that column.
  const fit = (t, raw, align) => {
    if (raw === undefined) return t ? ` ${t} ` : '  ';
    const room = raw.length - 2 - t.length;
    if (even && room >= 0) { const l = align === 'right' ? room : align === 'center' ? room >> 1 : 0; return ' '.repeat(l + 1) + t + ' '.repeat(room - l + 1); }
    const side = s => (even ? s.slice(0, 1) : s);
    if (raw.trim()) return side(/^\s*/.exec(raw)[0]) + t + side(/\s*$/.exec(raw)[0]);
    return !raw ? t : t ? ` ${t} ` : '  ';
  };
  // (a new column of an even table is even too)
  const wide = b.align.map((_, k) => ' '.repeat(Math.max(3, ...B.map(r => r[k].length)) + 2));
  const join = (x, cells) => {
    const open = x.open || !cells[0].trim(), shut = x.shut || !cells[cells.length - 1].trim() || (!open && cells.length === 1);
    return x.lead + (open ? '|' : '') + cells.join('|') + (shut ? '|' : '');
  };
  const out = B.map((r, j) => {
    const R = rows[j], x = src[R ? R + 1 : 0], cells = r.map((t, k) => {
      const C = cols[k], raw = C === undefined ? undefined : x.cells[C];
      if (R !== undefined && C !== undefined && A[R][C] === t) return raw ?? null;            // (null: the row ends before it)
      return fit(t, raw ?? (even && C === undefined ? wide[k] : undefined), b.align[k]);
    });
    while (cells.length > 1 && cells[cells.length - 1] === null) cells.pop();
    return join(x, cells.map(c => c ?? '  '));
  });
  out.splice(1, 0, join(src[1], b.align.map((to, k) => {
    const C = cols[k], raw = C === undefined ? undefined : src[1].cells[C];
    if (raw !== undefined && a.align[C] === to) return raw;
    const l = /^(?:left|center)$/.test(to) ? ':' : '-', z = /^(?:right|center)$/.test(to) ? ':' : '-', side = tight ? '' : ' ';
    const n = raw === undefined ? (even ? wide[k].length - 2 * side.length : 3) : Math.max(3, raw.trim().length);
    return raw === undefined ? side + l + '-'.repeat(n - 2) + z + side : fit(l + '-'.repeat(n - 2) + z, raw, '');
  })));
  return out;
}
// … where it is the only thing in the blocks that changed; `from`: the line of the document the source begins at.
const tablesIn = els => els.flatMap(e => [...(e.matches('.table-wrap') ? [e] : []), ...e.querySelectorAll('.table-wrap')]);
function carryInTable(source, was, now, opts) {
  const as = tablesIn(was), bs = tablesIn(now);
  if (!as.length || as.length !== bs.length) return null;
  const say = as.map(t => shape([t])), k = bs.findIndex((t, i) => shape([t]) !== say[i]);
  if (k < 0 || bs.some((t, i) => i > k && shape([t]) !== say[i])) return null;
  if (now.length > 1 || now[0] !== bs[k]) {      // nothing beside it
    const rest = now.map(e => e.cloneNode(true)), t = tablesIn(rest)[k], x = as[k].cloneNode(true);
    if (rest.includes(t)) rest[rest.indexOf(t)] = x; else t.replaceWith(x);
    if (shape(rest) !== shape(was)) return null;
  }
  const lines = source.split('\n'), at = attr(as[k], 'data-ln') - 1 - (opts.from ?? 0), a = kindOf(as[k]), n = a.rows.length + 1;
  if (!(at >= 0) || at + n > lines.length || !a.rows.length) return null;
  const lead = l => /^[ \t>]*/.exec(l)[0], part = lines.slice(at, at + n), next = lead(part[1]);
  const first = /^(?:[ \t]*(?:>|(?:[-*+]|\d+[.)]|\[[ xX]\])(?=[ \t])))*[ \t]*/.exec(part[0])[0];
  const out = carryTable(part.map((l, i) => l.slice(i ? lead(l).length : first.length)), a, kindOf(bs[k]), opts.style);
  return [...lines.slice(0, at), ...out.map((l, i) => (i ? next : first) + l), ...lines.slice(at + n)].join('\n');
}
// The Markdown of a block (or several) changed from the elements `was`, which `source` gave, to `now`.
// `html`: what `was` was made from, if known.
export function rewrite(source, was, now, opts = {}, html = null) {
  const want = shape(now);
  if (want === (html == null ? shape(was) : shapeOfHtml(html))) return source;
  const table = carryInTable(source, was, now, opts);
  if (table != null && shapeOfText(table, opts) === want) return table;
  const next = written(now, want, opts);
  if (next == null) return null;
  const style = { ...opts.style, flip: false }, base = html == null ? write(was, style) : writes1(JSON.stringify(style) + html, was, style);
  const kept = carry(base, source, next);
  return shapeOfText(kept, opts) === want ? kept : next;
}

// The document `text` with its blocks i … i+n-1 (of `doc`, its MD.parse(text, {edit: true})) replaced by
// the elements `now`: {start, end, text}, the range of `text` to replace and with what, `count`, how many
// blocks that makes, and `doc`, the whole text after it, parsed. n = 0 inserts
// before block i. null: it can't be written so that everything around it stays what it is; so it is when
// what stood between two lists goes, which makes them one: replace the lists too then, by the joined one.
export function replaceBlocks(text, doc, i, n, now, opts = {}) {
  const cut = endOfPage(text), r = replaceIn(cut < text.length ? text.slice(0, cut) : text, doc, i, n, now, opts);
  // (a blank line between what is now the end of the page and its comments)
  if (r && r.end === cut && cut < text.length) { const gap = (r.text || text.slice(0, r.start)).trim() ? (/^[\r\n]/.test(text.slice(cut)) ? 1 : 2) - /[\r\n]$/.test(r.text || text.slice(0, r.start)) : 0; r.text += (/\r\n/.test(text) ? '\r\n' : '\n').repeat(Math.max(0, gap)); }
  return r;
}
// Where the page ends, with the end of its last line: before the comments on it (comments.js), when those are the last
// thing in the file. What is added at the end of the page goes there, and not after them.
export function endOfPage(text) {
  if (!text.includes('<!-- comments')) return text.length;
  const ls = text.split(/\r\n?|\n/), c = MD.commentBlocks(ls).pop();
  if (!c || ls.slice(c.b + 1).some(l => l.trim())) return text.length;
  let k = c.a;
  while (k && !ls[k - 1].trim()) k--;
  return k ? startOf(text, k) : 0;
}
const startOf = (text, line) => { let k = 0; for (const m of text.matchAll(/\r\n?|\n/g)) if (++k === line) return m.index + m[0].length; return k < line ? text.length : 0; };
function replaceIn(text, doc, i, n, now, opts) {
  const { starts, eol, style } = linesOf(text, doc), o = { style, ...opts, defs: doc.defs }, bs = doc.blocks;
  const lineEnd = l => (l + 1 < starts.length ? starts[l + 1] - (text.slice(0, starts[l + 1]).endsWith('\r\n') ? 2 : 1) : text.length);
  const old = bs.slice(i, i + n);
  if (old.some(b => b.hidden)) return null;
  const from = old.length ? old[0].a : i < bs.length ? bs[i].a : -1, to = old.length ? old[old.length - 1].b : from;
  const start = from < 0 ? text.length : starts[from], end = old.length ? lineEnd(to - 1) : start;
  let src = text.slice(start, end).replace(/\r\n?/g, '\n');
  const html = old.map(b => b.html).join(''), was = elementsOf(html);
  // What stands between the blocks and isn't shown (definitions of links and notes) stays, after them.
  const ls = src.split('\n'), kept = [];
  for (let k = 1; k < old.length; k++) for (let l = old[k - 1].b - from; l < old[k].a - from; l++) if (ls[l].trim()) { kept.push(ls[l]); ls[l] = ''; }
  if (kept.length) src = ls.join('\n');
  // Beside a list, another one stays apart only with another marker; a divider at the top, before others, may
  // only be `***` (`---` would begin front matter).
  for (const flip of [false, true]) {
    const p = { ...o, from, style: { ...o.style, flip } };
    let md = old.length ? rewrite(src, was, now, p, html) : written(now, shape(now), p);
    if (md != null && kept.length) md = [md, kept.join('\n')].filter(Boolean).join('\n\n');
    const alone = md != null && n === 1 && now.length === 1 && within(text, doc, i, md, src, now, start, end, opts);
    if (alone) return alone;
    const r = md != null && place(text, doc, i, n, md, now, start, end, eol, opts);
    if (r) return r;
  }
  return null;
}
// What is known of the text a document was parsed from, kept with it: where its lines start, how they end, its habits.
const linesIn = new WeakMap();
function linesOf(text, doc) {
  let x = linesIn.get(doc);
  if (!x || x.text !== text) {
    const starts = [0];
    for (const m of text.matchAll(/\r\n?|\n/g)) starts.push(m.index + m[0].length);
    linesIn.set(doc, x = { text, starts, eol: /\r\n/.test(text) ? '\r\n' : '\n', style: styleOf(text) });
  }
  return x;
}
// Typing changes the text within a block, and nothing else on the page: then only this block is parsed again,
// however long the page is. So it is when the block has as many lines as before, each with the same marks before
// its text, and blank lines around it; and when it holds, before and after, nothing that means something
// elsewhere: a heading (contents, links to it), a footnote, a definition, or a code block that might not end.
const BEFORE = /^[ \t]*(?:(?:>|(?:[-*+]|\d+[.)]|\[[ xX]\]|#{1,6})(?=[ \t]|$))[ \t]*)*/, FENCED = /^ {0,3}(?:`{3,}|~{3,})/, ELSEWHERE = /\[\^|\[toc\]|^[ >]*\[[^\]]*\]:|`{3}|~{3}/im;
function within(text, doc, i, md, src, now, start, end, opts) {
  const b = doc.blocks[i], was = src.split('\n'), next = md.split('\n'), n = was.length, { starts, eol, style } = linesOf(text, doc);
  if (next.length !== n || b.b - b.a !== n || /<h[1-6]/.test(b.html) || !was.every((l, k) => BEFORE.exec(l)[0] === BEFORE.exec(next[k])[0])) return null;
  const line = k => text.slice(starts[k], starts[k + 1] ?? text.length).trim();
  if ((b.a && line(b.a - 1)) || (b.b < starts.length && line(b.b))) return null;
  if (/^<div class="codeblock"/.test(b.html) && FENCED.test(src)) { if (n < 3 || was[0] !== next[0] || was[n - 1] !== next[n - 1] || !FENCED.test(was[n - 1])) return null; }
  else if (ELSEWHERE.test(src) || ELSEWHERE.test(md)) return null;
  const p = MD.parse(md, { ...opts, defs: doc.defs, edit: true, at: b.a }).blocks, x = p[0], tag = /^<\w+(?: class="\w+)?/;
  if (p.length !== 1 || x.hidden || x.a !== b.a || x.b !== b.b || /<h[1-6]/.test(x.html) || tag.exec(x.html)[0] !== tag.exec(b.html)[0] || shapeOfHtml(x.html) !== shape(now)) return null;
  const put = eol === '\n' ? md : next.join(eol), blocks = doc.blocks.slice(), made = { ...doc, blocks }, more = put.length - (end - start);
  blocks[i] = x;
  const s = starts.slice(0, b.a + 1);
  for (let k = 0; k < n - 1; k++) s.push(s[b.a + k] + next[k].length + eol.length);
  for (let k = b.b; k < starts.length; k++) s.push(starts[k] + more);
  linesIn.set(made, { text: text.slice(0, start) + put + text.slice(end), starts: s, eol, style });
  return { start, end, text: put, count: 1, doc: made };
}
// Many blocks changed at once, each still one block: `now` maps their numbers to their elements. {text, doc},
// or null if one can't be written so, or the others wouldn't stay what they are.
export function replaceEach(text, doc, now, opts = {}) {
  const o = { style: { ...styleOf(text), flip: false }, ...opts, defs: doc.defs }, eol = /\r\n/.test(text) ? '\r\n' : '\n', ls = text.split(/\r\n?|\n/);
  const out = [];
  let l = 0;
  for (const [k, el] of [...now].sort((x, y) => x[0] - y[0])) {
    const b = doc.blocks[k];
    if (b.hidden) return null;
    const md = rewrite(ls.slice(b.a, b.b).join('\n'), elements(b.html), [el], { ...o, from: b.a }, b.html);
    if (!md) return null;
    out.push(...ls.slice(l, b.a), md.split('\n').join(eol)); l = b.b;
  }
  const next = [...out, ...ls.slice(l)].join(eol), parsed = MD.parse(next, { ...opts, edit: true }), ls2 = next.split(/\r\n?|\n/);
  const fits = parsed.blocks.length === doc.blocks.length && parsed.blocks.every((b, k) => (now.has(k) ? shapeOfHtml(b.html) === shape([now.get(k)])
    : ls2.slice(b.a, b.b).join('\n') === ls.slice(doc.blocks[k].a, doc.blocks[k].b).join('\n')));
  return fits ? { text: next, doc: parsed } : null;
}
// replaceBlocks() with the Markdown known: how it fits between its neighbours, or null.
function place(text, doc, i, n, md, now, start, end, eol, opts) {
  const top = !text.slice(0, start).trim(), last = !text.slice(end).trim(), ends = /[\r\n]$/.test(text);
  if (!md) {                                                                 // gone: with the blank lines after it, or before
    if (last) { while (start && /[\r\n]/.test(text[start - 1])) start--; end = text.length; }
    else while (/[\r\n]/.test(text[end])) end++;
  }
  // The other blocks must stay where they were, with the lines they had.
  const others = (parsed, src) => { const ls = src.split(/\r\n?|\n/); return parsed.blocks.map(b => ls.slice(b.a, b.b).join('\n')); };
  const want = shape(now), before = others(doc, text), count = md ? MD.parse(md, { ...opts, defs: doc.defs, edit: true }).blocks.length : 0;
  // As it stands, or else with a blank line on both sides.
  const breaks = x => (x.match(/\r\n?|\n/g) || []).length;
  const lead = top ? '' : '\n'.repeat(Math.max(0, 2 - breaks(/[\r\n]*$/.exec(text.slice(0, start))[0])));
  const trail = last ? (end === text.length && ends ? '\n' : '') : '\n'.repeat(Math.max(0, 2 - breaks(/^[\r\n]*/.exec(text.slice(end))[0])));
  for (const t of !md ? [last && ends && start ? '\n' : '', '\n'] : n ? [md, lead + md + trail] : [lead + md + trail]) {
    const put = t.replace(/\n/g, eol), after = text.slice(0, start) + put + text.slice(end);
    const p = MD.parse(after, { ...opts, edit: true }), now2 = others(p, after);
    if (now2.length !== before.length - n + count) continue;
    if (!before.slice(0, i).every((x, k) => x === now2[k]) || !before.slice(i + n).every((x, k) => x === now2[i + count + k])) continue;
    if (md && shapeOfHtml(p.blocks.slice(i, i + count).map(b => b.html).join('')) !== want) continue;
    return { start, end, text: put, count, doc: p };
  }
  return null;
}
