// Ported from md-editor/md-editor.html (the reference, never edited). See app/web/editor/README.md.
import { esc } from './util.js';
import { MD } from './md.js';

/* =====================================================================
   Mermaid diagrams (hand-written subset: flowchart, sequenceDiagram, pie)
   MM.render(src) -> { svg, w, h } or { error, line } (line: 0-based within src).
   The SVG uses '@MM@' as its id prefix: replace it with a unique one per insertion.
   ===================================================================== */
export const MM = (() => {
  class MMError extends Error { constructor(msg, line) { super(msg); this.line = line; } }
  const fail = (msg, line) => { throw new MMError(msg, line); };
  // More than this nobody can read, and laying it out would take the page's time (A & B & … --> C & D & …
  // is thousands of links in one line).
  const MAX_SOURCE = 100000, MAX_LINKS = 1500, MAX_NODES = 1500, MAX_BENDS = 30000;
  const tooLarge = (line = null) => fail('This diagram is too large to draw. Split it into smaller ones.', line);
  const P = '@MM@';
  const FS = 14, LH = 19;
  const r1 = n => Math.round(n * 10) / 10;

  /* ---------- Text ---------- */
  let cv = null, fam = '';
  // Bold and italic runs inside label text are marked with MB / MI (each toggles), set by labelLines()
  // and drawn by txt(); measure() sizes each run in its own font.
  const MB = '\u0001', MI = '\u0002', MARKS = /([\u0001\u0002])/;
  function measure(s, weight = 400, px = FS) {
    if (!cv) cv = document.createElement('canvas').getContext('2d');
    if (!s.includes(MB) && !s.includes(MI)) { cv.font = `${weight} ${px}px ${fam || 'sans-serif'}`; return cv.measureText(s).width; }
    let w = 0, b = false, it = false;
    for (const part of s.split(MARKS)) {
      if (part === MB) b = !b;
      else if (part === MI) it = !it;
      else if (part) { cv.font = `${it ? 'italic ' : ''}${b ? 700 : weight} ${px}px ${fam || 'sans-serif'}`; w += cv.measureText(part).width; }
    }
    return w;
  }
  const ENT = { quot: '"', amp: '&', lt: '<', gt: '>', nbsp: ' ', semi: ';', hash: '#', colon: ':', apos: "'" };
  const decode = s => s.replace(/#(\w+);/g, (m, k) => (/^\d+$/.test(k) ? String.fromCodePoint(+k) : ENT[k.toLowerCase()] ?? m));
  // Label text -> lines: <br> breaks lines; `markdown strings` also break at newlines and draw **bold** /
  // __bold__ and *italic* / _italic_, other labels <b>/<strong> and <i>/<em> (as Mermaid's HTML labels do);
  // other formatting tags are dropped, a newline in a plain quoted label is a space, and Font Awesome
  // codes (fa:fa-name), whose icons are not loaded, are left out as Mermaid shows nothing for them.
  function labelLines(s) {
    s = String(s ?? '').trim().replace(/[\u0001\u0002]/g, '');
    const md = /^`[\s\S]*`$/.test(s);
    if (md) s = s.slice(1, -1).replace(/\*\*(.+?)\*\*|__(.+?)__/gs, (m, a, b) => MB + (a ?? b) + MB)
      .replace(/\*(?!\s)(.+?)\*|(?<![\p{L}\p{N}])_(?!\s)(.+?)_(?![\p{L}\p{N}])/gsu, (m, a, b) => MI + (a ?? b) + MI);
    else s = s.replace(/[ \t]*\n[ \t]*/g, ' ').replace(/<\/?(?:b|strong)\b[^>]*>/gi, MB).replace(/<\/?(?:i|em)\b[^>]*>/gi, MI);
    s = s.replace(/(^|[^\w-])fa[bklrs]?:fa-[\w-]+[ \t]?/g, '$1');
    return decode(s).split(md ? /<br\s*\/?>|\n/i : /<br\s*\/?>/i)
      .map(l => l.replace(/<\/?(?:u|small|sub|sup|span|code)\b[^>]*>/gi, '').trim());
  }
  function wrap(lines, max, weight) {
    const out = [];
    for (const line of lines) {
      const words = line.split(/\s+/).filter(Boolean);
      if (!words.length) { out.push(''); continue; }
      let cur = '';
      for (const w of words) {
        const t = cur ? cur + ' ' + w : w;
        if (cur && measure(t, weight) > max) { out.push(cur); cur = w; } else cur = t;
      }
      out.push(cur);
    }
    return out;
  }
  const textW = (lines, weight, px) => Math.max(0, ...lines.map(l => measure(l, weight, px)));
  // `y` is the vertical centre of the block.
  function txt(x, y, lines, cls, anchor = 'middle', style = '', lh = LH) {
    const y0 = y - (lines.length - 1) * lh / 2;
    let b = false, it = false;    // bold / italic carry over a wrapped line
    const runs = l => {
      let out = '';
      for (const part of String(l).split(MARKS)) {
        if (part === MB) b = !b;
        else if (part === MI) it = !it;
        else if (part) out += b || it ? `<tspan${b ? ' font-weight="bold"' : ''}${it ? ' font-style="italic"' : ''}>${esc(part)}</tspan>` : esc(part);
      }
      return out;
    };
    return `<text class="${cls}" text-anchor="${anchor}"${style ? ` style="${style}"` : ''}>` +
      lines.map((l, i) => `<tspan x="${r1(x)}" y="${r1(y0 + i * lh)}" dy=".35em">${runs(l) || ' '}</tspan>`).join('') + '</text>';
  }

  /* ---------- Styles (classDef, style, linkStyle): a safe subset of CSS ---------- */
  const SHAPE_PROPS = new Set(['fill', 'stroke', 'stroke-width', 'stroke-dasharray', 'opacity', 'fill-opacity', 'stroke-opacity']);
  const TEXT_PROPS = new Set(['color', 'font-weight', 'font-style']);
  function cssOf(spec) {
    const shape = [], text = [];
    for (const part of spec.split(/[,;](?![^(]*\))/)) {
      const m = part.match(/^\s*([a-z-]+)\s*:\s*(.+?)\s*$/i);
      if (!m) continue;
      const k = m[1].toLowerCase(), v = m[2];
      if (!/^[#\w.%\s(),+-]+$/.test(v) || /url|expression|var\s*\(/i.test(v)) continue;
      if (SHAPE_PROPS.has(k)) shape.push(`${k}:${v}`);
      else if (TEXT_PROPS.has(k)) text.push(k === 'color' ? `fill:${v}` : `${k}:${v}`);
    }
    return { shape, text };
  }
  const safeColor = v => (v && typeof CSS !== 'undefined' && CSS.supports('color', v) && !/url|[;"<>{}]/i.test(v) ? v : null);

  let ACC = { title: '', descr: '' };   // the diagram's accTitle / accDescr, read by build()
  // Line style of flowchart, state, class and ER links: 'smooth' (curves) or 'step' (right angles).
  // The app's default (setCurve()) unless the diagram's config names a curve; Mermaid's step,
  // stepBefore and stepAfter draw right angles, every other curve name draws smooth lines.
  let CURVE = 'smooth', curveDefault = 'smooth';
  const curveKind = v => (/^step/i.test(String(v || '')) ? 'step' : 'smooth');
  function setCurve(c) { c = c === 'step' ? 'step' : 'smooth'; if (c !== curveDefault) { curveDefault = c; cache.clear(); } }
  // A diagram's own line style, for the app's per-diagram switch. curveScan() finds what build() reads:
  // every %%{init …}%% line naming a curve, then every curve: under config in the front matter (which
  // wins). Graph diagrams only (CURVE_KEY: the config section a new curve goes under).
  const CURVE_KEY = { flowchart: 'flowchart', graph: 'flowchart', stateDiagram: 'state', 'stateDiagram-v2': 'state', classDiagram: 'class', erDiagram: 'er' };
  const CURVE_INIT = /(["']?curve["']?\s*:\s*["']?)(\w+)/;
  function curveScan(src) {
    const lines = src.replace(/\r\n?/g, '\n').split('\n'), hits = [];
    let i = 0, fm = null, own = null;
    lines.forEach((l, k) => { const m = /^\s*%%\{/.test(l) && CURVE_INIT.exec(l); if (m) { hits.push({ k, init: true }); own = m[2]; } });
    const skip = () => { while (i < lines.length && (!lines[i].trim() || /^\s*%%/.test(lines[i]))) i++; };
    skip();
    if (i < lines.length && /^\s*---\s*$/.test(lines[i])) {
      const s = i++, base = lines[s].search(/\S/), path = [];
      let cfg = -1, inline = false;
      for (; i < lines.length && !/^\s*---\s*$/.test(lines[i]); i++) {
        const m = lines[i].match(/^(\s*)([\w-]+)\s*:\s*(.*?)\s*$/);
        if (!m) continue;
        const ind = m[1].length;
        while (path.length && path[path.length - 1][0] >= ind) path.pop();
        if (m[2] === 'config' && !path.length) { if (m[3] && !m[3].startsWith('#')) inline = true; else cfg = i; }
        if (m[2] === 'curve' && path.some(x => x[1] === 'config')) { hits.push({ k: i }); own = m[3].replace(/^(["'])(.*)\1$/, '$2'); }
        if (!m[3]) path.push([ind, m[2]]);
      }
      if (i >= lines.length) return null;              // front matter not closed: an error anyway
      fm = { s, e: i, base, cfg, inline };
      i++; skip();
    }
    const type = (lines[i] || '').trim().split(/[\s;]+/)[0];
    return { lines, fm, hits, own, key: CURVE_KEY[type] || null };
  }
  // null for diagrams without lines to style, else {own: the diagram's own curve or null, kind: what it draws}.
  function curveOf(src) {
    const c = curveScan(src);
    return c && c.key ? { own: c.own, kind: c.own ? curveKind(c.own) : curveDefault } : null;
  }
  // The source with the diagram drawing `kind` ('smooth' or 'step'). The app's default needs no
  // config: the diagram's own curve is removed (with the front-matter keys that held only it, and the
  // front matter itself if nothing else is left), an init line that says more is given the default's
  // name. Otherwise the curve is set where the diagram names it, else added to its front matter
  // (config: <type>: curve:), which is written when there is none. null when that cannot be done
  // (config: as a one-line {…} mapping).
  function withCurve(src, kind) {
    const c = curveScan(src);
    if (!c || !c.key) return null;
    const L = c.lines, del = new Set(), keep = kind !== curveDefault, val = kind === 'step' ? 'step' : 'basis';
    const indent = l => l.search(/\S/);
    if (c.hits.length) {
      for (const h of c.hits) {
        if (h.init) {
          if (!keep && /^\s*%%\{\s*(init|initialize|config)\s*:\s*\{\s*(["']?[\w-]+["']?\s*:\s*\{\s*)?["']?curve["']?\s*:\s*["']?\w+["']?\s*\}?\s*\}\s*\}%%\s*$/.test(L[h.k])) del.add(h.k);
          else L[h.k] = L[h.k].replace(CURVE_INIT, '$1' + val);
        } else if (!keep) del.add(h.k);
        else L[h.k] = L[h.k].replace(/^(\s*curve\s*:\s*).*$/, '$1' + val);
      }
      if (c.fm && !keep && c.hits.some(h => !h.init)) {
        const { s, e } = c.fm;
        // Keys left with nothing under them go too, from the inside out (only those that held something).
        const kidOf = (k, gone) => { for (let j = k + 1; j < e; j++) { if (gone.has(j) || !L[j].trim()) continue; return indent(L[j]) > indent(L[k]); } return false; };
        for (let changed = true; changed;) {
          changed = false;
          for (let k = e - 1; k > s; k--) {
            if (del.has(k) || !/^\s*[\w-]+\s*:\s*(#.*)?$/.test(L[k])) continue;
            if (kidOf(k, new Set()) && !kidOf(k, del)) { del.add(k); changed = true; }
          }
        }
        let left = false;
        for (let k = s + 1; k < e; k++) if (!del.has(k) && L[k].trim()) left = true;
        if (!left) for (let k = s; k <= e; k++) del.add(k);
      }
      return L.filter((_, k) => !del.has(k)).join('\n');
    }
    if (!keep) return src;
    const out = L.slice();
    if (c.fm) {
      const { s, e, base, cfg, inline } = c.fm;
      if (inline) return null;
      const pad = n => ' '.repeat(n);
      if (cfg < 0) { out.splice(e, 0, pad(base) + 'config:', pad(base + 2) + c.key + ':', pad(base + 4) + 'curve: ' + val); return out.join('\n'); }
      // Under config: its children's indent, and a <type>: key already there.
      const ci = indent(L[cfg]);
      let step = 2, end = cfg + 1, sec = -1;
      for (let j = cfg + 1; j < e; j++) {
        if (!L[j].trim()) continue;
        const d = indent(L[j]);
        if (d <= ci) break;
        if (end === cfg + 1) step = d - ci;
        end = j + 1;
        if (d === ci + step && new RegExp('^\\s*' + c.key + '\\s*:\\s*(#.*)?$').test(L[j])) sec = j;
      }
      if (sec >= 0) { out.splice(sec + 1, 0, pad(ci + 2 * step) + 'curve: ' + val); return out.join('\n'); }
      out.splice(cfg + 1, 0, pad(ci + step) + c.key + ':', pad(ci + 2 * step) + 'curve: ' + val);
      return out.join('\n');
    }
    const first = L.findIndex(l => l.trim()), base = first < 0 ? 0 : indent(L[first]), pad = ' '.repeat(base);
    return [pad + '---', pad + 'config:', pad + '  ' + c.key + ':', pad + '    curve: ' + val, pad + '---', ...L].join('\n');
  }
  function finish(kind, body, w, h, title, defs) {
    let W = w, dy = 0, head = '';
    if (title) {
      const tl = labelLines(title), tw = textW(tl, 600, 16);
      W = Math.max(w, tw + 24);
      head = txt(W / 2, 10 + tl.length * 22 / 2, tl, 'mm-title', 'middle', '', 22);
      dy = tl.length * 22 + 18;
    }
    W = Math.ceil(W); const H = Math.ceil(h + dy);
    const label = { flowchart: 'Flowchart', sequence: 'Sequence diagram', pie: 'Pie chart', state: 'State diagram', class: 'Class diagram', er: 'Entity relationship diagram' }[kind];
    const name = ACC.title || (title ? label + ': ' + title : label);
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" class="mm-svg mm-${kind}" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(name)}"${ACC.descr ? ` aria-description="${esc(ACC.descr)}"` : ''}>` +
      `<defs>${defs || ''}</defs>${head}<g transform="translate(${r1((W - w) / 2)},${dy})">${body}</g></svg>`;
    return { svg, w: W, h: H };
  }

  /* =====================================================================
     Flowchart
     ===================================================================== */
  // Split into statements on newlines and ';' (outside quotes, not ending an entity like #quot;).
  // A quoted string may go on over several lines (Mermaid's multi-line "`markdown strings`"): a quote
  // still open at the end of a line joins the next line with a newline, and the statement keeps its first
  // line number.
  function statements(lines, from) {
    const out = [];
    let cur = '', q = false, at = 0;
    for (let ln = from; ln < lines.length; ln++) {
      const l = q ? lines[ln] : lines[ln].trim();
      if (!q && (!l || l.startsWith('%%'))) continue;
      if (q) cur += '\n'; else at = ln;
      for (const ch of l) {
        if (ch === '"') q = !q;
        if (ch === ';' && !q && !/#\w+$/.test(cur)) { if (cur.trim()) out.push({ t: cur.trim(), ln: at }); cur = ''; at = ln; }
        else cur += ch;
      }
      if (!q) { if (cur.trim()) out.push({ t: cur.trim(), ln: at }); cur = ''; }
    }
    if (cur.trim()) out.push({ t: cur.trim(), ln: at });    // an unclosed quote: the parser reports it
    return out;
  }
  const SHAPES = [
    ['(((', ')))', 'dcircle'], ['((', '))', 'circle'], ['([', '])', 'stadium'], ['[[', ']]', 'subroutine'], ['[(', ')]', 'cyl'],
    ['{{', '}}', 'hex'], ['[/', '/]', 'lean-r'], ['[/', '\\]', 'trap-b'], ['[\\', '\\]', 'lean-l'], ['[\\', '/]', 'trap-t'],
    ['[', ']', 'rect'], ['(', ')', 'round'], ['{', '}', 'diamond'], ['>', ']', 'odd'],
  ];
  const SHAPE_ALIAS = {
    rect: 'rect', rectangle: 'rect', proc: 'rect', process: 'rect', rounded: 'round', event: 'round', round: 'round',
    stadium: 'stadium', pill: 'stadium', terminal: 'stadium', subroutine: 'subroutine', subproc: 'subroutine', 'fr-rect': 'subroutine', framed: 'subroutine',
    cyl: 'cyl', cylinder: 'cyl', db: 'cyl', database: 'cyl', circle: 'circle', circ: 'circle', 'dbl-circ': 'dcircle', 'double-circle': 'dcircle',
    diamond: 'diamond', diam: 'diamond', decision: 'diamond', question: 'diamond', hex: 'hex', hexagon: 'hex', prepare: 'hex',
    'lean-r': 'lean-r', 'lean-right': 'lean-r', 'in-out': 'lean-r', 'lean-l': 'lean-l', 'lean-left': 'lean-l', 'out-in': 'lean-l',
    'trap-b': 'trap-b', 'trapezoid-bottom': 'trap-b', priority: 'trap-b', 'trap-t': 'trap-t', 'trapezoid-top': 'trap-t', manual: 'trap-t', odd: 'odd',
  };
  const ID_RE = /[\p{L}\p{N}_](?:[\p{L}\p{N}_]|[.\-](?=[\p{L}\p{N}_]))*/uy;
  // As in Mermaid, an o or x right after a link's dashes is its end, also when a name follows at once:
  // A---oB is a circle-ended link to B (write A--- oB for a node called oB).
  const END_MARK = String.raw`(>|o|x)?`;
  const LINK_RE = new RegExp(String.raw`([<ox])?(-{2,}|={2,}|-\.+-|~{3,})` + END_MARK, 'uy');
  const LINK_TXT_RE = new RegExp(String.raw`([<ox])?(--|==|-\.)[ \t]+(.+?)[ \t]*(-{2,}|={2,}|\.+-)` + END_MARK + String.raw`(?=[\s\p{L}\p{N}_"]|$)`, 'uy');
  const PIPE_RE = /\s*\|([^|]*)\|/y;

  function linkOf(open, body, close, end, start, label) {
    const ch = body[0] === '~' ? '~' : body.includes('.') ? '.' : body[0];
    const type = ch === '~' ? 'invisible' : ch === '.' ? 'dotted' : ch === '=' ? 'thick' : 'normal';
    const n = ch === '.' ? (body.match(/\./g) || []).length : body.length;
    const extra = type === 'dotted' ? n - 1 : type === 'invisible' ? n - 3 : n - (end ? 2 : 3);
    return { type, start: start === '<' ? '>' : start || '', end: end || '', len: 1 + Math.min(50, Math.max(0, extra)), label };
  }

  function parseFlow(lines, hi) {
    const st = statements(lines, hi);
    const hd = st.shift();
    const dm = hd.t.match(/^(?:graph|flowchart(?:-elk)?)(?:\s+(TB|TD|BT|RL|LR|>|<|\^|v))?\s*$/i);
    if (!dm) fail(`Unknown direction in "${hd.t}". Use TD, TB, BT, LR or RL.`, hd.ln);
    const dir = { TD: 'TB', TB: 'TB', BT: 'BT', RL: 'RL', LR: 'LR', '>': 'LR', '<': 'RL', '^': 'BT', V: 'TB' }[(dm[1] || 'TB').toUpperCase()];
    const nodes = new Map(), edges = [], classDefs = new Map(), subs = [], stack = [], styles = [], linkStyles = [];
    let anon = 0;
    const mention = (id, ln) => {
      const top = stack.length ? stack[stack.length - 1] : null;
      let n = nodes.get(id);
      if (!n) { n = { id, label: null, shape: 'rect', classes: [], style: [], parent: top, ln }; nodes.set(id, n); }
      else if (!n.parent && top) n.parent = top;
      return n;
    };
    function readShape(s, p, ln) {
      if (s.startsWith('@{', p)) {
        const e = s.indexOf('}', p);
        if (e < 0) fail('Missing "}" after "@{"', ln);
        const kv = {};
        for (const m of s.slice(p + 2, e).matchAll(/(\w+)\s*:\s*(?:"([^"]*)"|([^,]+))/g)) kv[m[1].toLowerCase()] = (m[2] ?? m[3]).trim();
        if (kv.shape && !SHAPE_ALIAS[kv.shape.toLowerCase()]) fail(`Unknown shape "${kv.shape}"`, ln);
        return { shape: SHAPE_ALIAS[(kv.shape || 'rect').toLowerCase()], text: kv.label ?? null, end: e + 1 };
      }
      let best = null;
      for (const [o, c, shape] of SHAPES) {
        if (!s.startsWith(o, p)) continue;
        let q = p + o.length;
        const ws = s.slice(q).match(/^\s*/)[0].length;
        if (s[q + ws] === '"') {
          const e = s.indexOf('"', q + ws + 1);
          if (e < 0) fail('Missing closing quote', ln);
          const text = s.slice(q + ws + 1, e);
          q = e + 1 + s.slice(e + 1).match(/^\s*/)[0].length;
          if (!s.startsWith(c, q)) continue;
          return { shape, text, end: q + c.length };
        }
        const e = s.indexOf(c, q);
        if (e >= 0 && (!best || e < best.e)) best = { e, shape, text: s.slice(q, e).trim(), end: e + c.length };   // ties: the longer opener (listed first)
      }
      if (best) return { shape: best.shape, text: best.text, end: best.end };
      if ('[({>'.includes(s[p])) fail(`Unclosed node shape at "${s.slice(p, p + 20)}"`, ln);
      return null;
    }
    function chain(s, ln) {
      let p = 0;
      const ws = () => { while (p < s.length && /\s/.test(s[p])) p++; };
      const group = () => {
        const out = [];
        for (;;) {
          ws();
          ID_RE.lastIndex = p;
          const m = ID_RE.exec(s);
          if (!m) fail(p >= s.length ? 'A link needs a node after it' : `Expected a node id at "${s.slice(p, p + 20)}"`, ln);
          p = ID_RE.lastIndex;
          const n = mention(m[0], ln);
          const sh = readShape(s, p, ln);
          if (sh) { p = sh.end; n.shape = sh.shape; if (sh.text != null) n.label = sh.text; }
          const cm = s.slice(p).match(/^:::([\w-]+)/);
          if (cm) { n.classes.push(cm[1]); p += cm[0].length; }
          out.push(n.id);
          ws();
          if (s[p] === '&') { p++; continue; }
          return out;
        }
      };
      const link = () => {
        let m, l = null;
        LINK_TXT_RE.lastIndex = p;
        if ((m = LINK_TXT_RE.exec(s))) {
          const want = m[2] === '--' ? '-' : m[2] === '==' ? '=' : '.';
          if (m[4][0] === want) { l = linkOf(m[2], m[4], m[4], m[5], m[1], m[3].replace(/^"|"$/g, '')); p = LINK_TXT_RE.lastIndex; }
        }
        if (!l) {
          LINK_RE.lastIndex = p;
          if (!(m = LINK_RE.exec(s))) return null;
          l = linkOf(m[2], m[2], m[2], m[3], m[1], null); p = LINK_RE.lastIndex;
        }
        PIPE_RE.lastIndex = p;
        if ((m = PIPE_RE.exec(s))) { l.label = m[1].trim().replace(/^"|"$/g, ''); p = PIPE_RE.lastIndex; }
        return l;
      };
      let left = group();
      for (;;) {
        ws();
        if (p >= s.length) break;
        const l = link();
        if (!l) fail(`Unexpected "${s.slice(p, p + 20)}"`, ln);
        const right = group();
        if (edges.length + left.length * right.length > MAX_LINKS) tooLarge(ln);
        for (const a of left) for (const b of right) edges.push({ from: a, to: b, ...l, ln, style: null });
        left = right;
      }
    }
    for (const { t, ln } of st) {
      let m;
      if ((m = t.match(/^subgraph(?:\s+(.*))?$/i))) {
        const rest = (m[1] || '').trim();
        let id, title;
        if (!rest) { id = 'subgraph' + ++anon; title = ''; }
        else if ((m = rest.match(/^"([^"]*)"$/))) { id = 'subgraph' + ++anon; title = m[1]; }
        else if ((m = rest.match(/^([^\s[]+)\s*\[\s*(?:"([^"]*)"|([^\]]*))\s*\]$/))) { id = m[1]; title = m[2] ?? m[3].trim(); }
        else { id = rest; title = rest; }
        const sg = { id, title, parent: stack.length ? stack[stack.length - 1] : null, ln };
        subs.push(sg); stack.push(sg);
        continue;
      }
      if (/^end$/i.test(t)) { if (!stack.length) fail('"end" without an open subgraph', ln); stack.pop(); continue; }
      if ((m = t.match(/^direction\s+(TB|TD|BT|RL|LR)$/i))) {   // per subgraph; at the top level it is ignored
        if (stack.length) stack[stack.length - 1].dir = { TD: 'TB' }[m[1].toUpperCase()] || m[1].toUpperCase();
        continue;
      }
      if (/^direction\b/i.test(t)) fail('Write a direction as: direction TB (or TD, BT, LR, RL)', ln);
      if ((m = t.match(/^classDef\s+(\S+)\s+(.+)$/i))) { for (const c of m[1].split(',')) classDefs.set(c.trim(), cssOf(m[2])); continue; }
      if ((m = t.match(/^class\s+(\S+(?:\s*,\s*\S+)*)\s+([\w-]+)$/i))) { for (const id of m[1].split(',')) mention(id.trim(), ln).classes.push(m[2]); continue; }
      if ((m = t.match(/^style\s+(\S+)\s+(.+)$/i))) { styles.push([m[1], m[2], ln]); continue; }
      if ((m = t.match(/^linkStyle\s+(default|\d+(?:\s*,\s*\d+)*)\s+(.+)$/i))) { const ip = m[2].match(/\binterpolate\s+(\w+)/i); linkStyles.push([m[1], m[2].replace(/\binterpolate\s+\w+\s*,?\s*/i, '').trim(), ln, ip && curveKind(ip[1])]); continue; }
      if (/^linkStyle\s/i.test(t)) fail('linkStyle needs link numbers (0, 1, …) or default, then styles', ln);
      if ((m = t.match(/^click\s+(\S+)\s+(.*)$/i))) {
        const h = m[2].match(/^(?:href\s+)?"([^"]+)"(?:\s+"([^"]*)")?/);
        if (h) { const n = mention(m[1], ln); n.href = h[1]; n.tip = h[2] || ''; }
        continue;   // callbacks are never run
      }
      if (/^(accTitle|accDescr)\b/.test(t)) continue;
      chain(t, ln);
    }
    if (stack.length) fail(`Subgraph "${stack[stack.length - 1].title || stack[stack.length - 1].id}" is missing its "end"`, stack[stack.length - 1].ln);
    for (const [id, spec, ln] of styles) {
      const sg = subs.find(s => s.id === id);
      if (sg) sg.style = cssOf(spec); else mention(id, ln).style.push(spec);
    }
    for (const sg of subs) {
      const n = nodes.get(sg.id);
      if (n) { nodes.delete(sg.id); if (n.parent === sg) n.parent = sg.parent; }
    }
    // linkStyle … interpolate step|basis|… sets that link's line style (default: links without their own).
    for (const [which, spec, ln, ip] of linkStyles) {
      const css = spec ? cssOf(spec) : null;
      if (which.toLowerCase() === 'default') { for (const e of edges) { if (css && !e.style) e.style = css; if (ip && !e.curve) e.curve = ip; } continue; }
      for (const k of which.split(',')) {
        const e = edges[+k];
        if (!e) fail(`linkStyle ${k.trim()}: there is no link number ${k.trim()} (links count from 0)`, ln);
        if (css) e.style = css;
        if (ip) e.curve = ip;
      }
    }
    return { dir, nodes: [...nodes.values()], edges, subs, classDefs };
  }

  // Node size from its text box (tw × th), and the SVG for its shape.
  function nodeSize(shape, tw, th) {
    const ph = th + 18;
    switch (shape) {
      case 'circle': { const d = Math.max(Math.hypot(tw + 16, th + 8), 40); return [d, d]; }
      case 'dcircle': { const d = Math.max(Math.hypot(tw + 16, th + 8), 40) + 10; return [d, d]; }
      case 'diamond': { const a = tw + 24, b = th + 14, W = Math.max(a + b, a * 1.35 + 20); return [W, Math.max(b / (1 - a / W), b + 20)]; }
      case 'stadium': return [tw + ph + 6, ph];
      case 'subroutine': return [tw + 48, ph];
      case 'cyl': { const w = tw + 32, e = Math.max(5, Math.min(12, w * 0.08)); return [w, ph + 2 * e]; }
      case 'hex': return [tw + 32 + ph / 2, ph];
      case 'lean-r': case 'lean-l': return [tw + 32 + ph / 2, ph];
      case 'trap-b': case 'trap-t': return [tw + 32 + ph, ph];
      case 'odd': return [tw + 32 + ph / 2, ph];
      default: return [tw + 32, ph];
    }
  }
  function shapeSvg(shape, cx, cy, w, h, st) {
    const x = cx - w / 2, y = cy - h / 2, a = `class="mm-shape"${st ? ` style="${st}"` : ''}`;
    const poly = pts => `<polygon ${a} points="${pts.map(p => p.map(r1).join(',')).join(' ')}"/>`;
    switch (shape) {
      case 'round': return `<rect ${a} x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(h)}" rx="10"/>`;
      case 'stadium': return `<rect ${a} x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(h)}" rx="${r1(h / 2)}"/>`;
      case 'subroutine': return `<rect ${a} x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(h)}"/>` +
        `<path class="mm-shape-line"${st ? ` style="${st}"` : ''} d="M${r1(x + 8)},${r1(y)}v${r1(h)}M${r1(x + w - 8)},${r1(y)}v${r1(h)}"/>`;
      case 'cyl': {
        const e = Math.max(5, Math.min(12, w * 0.08)), rx = r1(w / 2);
        return `<path ${a} d="M${r1(x)},${r1(y + e)}A${rx},${r1(e)} 0 0 1 ${r1(x + w)},${r1(y + e)}V${r1(y + h - e)}A${rx},${r1(e)} 0 0 1 ${r1(x)},${r1(y + h - e)}Z"/>` +
          `<path class="mm-shape-line"${st ? ` style="${st}"` : ''} fill="none" d="M${r1(x)},${r1(y + e)}A${rx},${r1(e)} 0 0 0 ${r1(x + w)},${r1(y + e)}"/>`;
      }
      case 'circle': return `<circle ${a} cx="${r1(cx)}" cy="${r1(cy)}" r="${r1(w / 2)}"/>`;
      case 'dcircle': return `<circle ${a} cx="${r1(cx)}" cy="${r1(cy)}" r="${r1(w / 2)}"/><circle ${a} cx="${r1(cx)}" cy="${r1(cy)}" r="${r1(w / 2 - 5)}"/>`;
      case 'diamond': return poly([[cx, y], [x + w, cy], [cx, y + h], [x, cy]]);
      case 'hex': { const m = h / 4; return poly([[x + m, y], [x + w - m, y], [x + w, cy], [x + w - m, y + h], [x + m, y + h], [x, cy]]); }
      case 'lean-r': { const s = h / 2; return poly([[x + s, y], [x + w, y], [x + w - s, y + h], [x, y + h]]); }
      case 'lean-l': { const s = h / 2; return poly([[x, y], [x + w - s, y], [x + w, y + h], [x + s, y + h]]); }
      case 'trap-b': { const s = h / 2; return poly([[x + s, y], [x + w - s, y], [x + w, y + h], [x, y + h]]); }
      case 'trap-t': { const s = h / 2; return poly([[x, y], [x + w, y], [x + w - s, y + h], [x + s, y + h]]); }
      case 'odd': return poly([[x, y], [x + w, y], [x + w, y + h], [x, y + h], [x + h / 2, cy]]);
      default: return `<rect ${a} x="${r1(x)}" y="${r1(y)}" width="${r1(w)}" height="${r1(h)}" rx="4"/>`;
    }
  }

  // The non-decreasing sequence closest to t (least squares; pool adjacent violators).
  function isoFit(t) {
    const bl = [];
    for (const x of t) {
      let b = { s: x, n: 1 };
      while (bl.length && bl[bl.length - 1].s / bl[bl.length - 1].n >= b.s / b.n) { const q = bl.pop(); b = { s: q.s + b.s, n: q.n + b.n }; }
      bl.push(b);
    }
    const y = [];
    for (const b of bl) for (let k = 0; k < b.n; k++) y.push(b.s / b.n);
    return y;
  }

  /* ---------- Layered layout (Sugiyama-style) ----------
     Works in "layout space": ranks run down the y axis and the order within a rank along x;
     LR/RL/BT are a transform of that at the end. Edge minimum lengths are doubled, so every
     edge has a dummy vertex on the half rank in between (where its label sits). Subgraphs get
     left/right border vertices on every rank they span, which keeps their members together
     and gives the boxes their width. */
  function layered(N, E, C, dir, TT, RS = 50, band = 0) {
    const LR = dir === 'LR' || dir === 'RL', titleEnd = dir === 'BT';
    const NS = 36, ES = 12, PAD = 14;
    const V = [];
    const mk = o => { if (V.length >= MAX_BENDS) tooLarge(); o.ins = []; o.outs = []; o.x = 0; V.push(o); return o; };
    for (const n of N) n.v = mk({ kind: 'n', n, a: (LR ? n.h : n.w) + 2 * (n.loopA || 0), b: LR ? n.w : n.h, cl: n.cl });
    // A note (`att`) sits in its node's rank, right beside it on the order axis; a note on a
    // subgraph (`att.c`) sits in the subgraph's top rank, right beside its box.
    for (const n of N) if (n.lat) {
      if (n.lat.c) n.v.att = { c: n.lat.c, side: n.lat.side };
      else { n.v.att = { v: n.lat.n.v, side: n.lat.side }; n.lat.n.v.noted = true; }
    }
    // A note along the flow (LR/RL: its own half rank) stays level with its node or box.
    for (const n of N) if (n.lev) n.v.lev = n.lev.c ? { c: n.lev.c } : { v: n.lev.n.v };
    let LE = E.filter(e => e.u !== e.v).map(e => ({ e, s: e.u.v, t: e.v.v, minlen: e.len * 2, rev: false, ghost: !!e.ghost }));
    // Break cycles: reverse back edges found by a depth-first search in declaration order.
    const out = new Map(V.map(v => [v, []]));
    for (const le of LE) out.get(le.s).push(le);
    const seen = new Map();
    for (const r of V) {
      if (seen.get(r)) continue;
      const stk = [[r, 0]]; seen.set(r, 1);
      while (stk.length) {
        const top = stk[stk.length - 1], es = out.get(top[0]);
        if (top[1] < es.length) {
          const le = es[top[1]++], s = seen.get(le.t);
          if (s === 1) le.rev = true; else if (!s) { seen.set(le.t, 1); stk.push([le.t, 0]); }
        } else { seen.set(top[0], 2); stk.pop(); }
      }
    }
    // In a tangled graph that DFS can reverse many more edges than needed. The greedy
    // feedback-arc-set heuristic (Eades–Lin–Smyth) is used instead when it reverses fewer,
    // so simple charts keep the order they were written in.
    {
      const outs = new Map(V.map(v => [v, new Set()])), ins = new Map(V.map(v => [v, new Set()]));
      for (const le of LE) { outs.get(le.s).add(le); ins.get(le.t).add(le); }
      const left = new Set(V), s1 = [], s2 = [];
      const drop = v => { left.delete(v); for (const le of outs.get(v)) ins.get(le.t).delete(le); for (const le of ins.get(v)) outs.get(le.s).delete(le); };
      while (left.size) {
        let again = true;
        while (again) {
          again = false;
          for (const v of left) {
            if (!outs.get(v).size) { s2.push(v); drop(v); again = true; }
            else if (!ins.get(v).size) { s1.push(v); drop(v); again = true; }
          }
        }
        if (!left.size) break;
        let bv = null, bd = -Infinity;
        for (const v of left) { const d = outs.get(v).size - ins.get(v).size; if (d > bd) { bd = d; bv = v; } }
        s1.push(bv); drop(bv);
      }
      const at = new Map(s1.concat(s2.reverse()).map((v, i) => [v, i]));
      const fas = LE.filter(le => at.get(le.s) > at.get(le.t)).length;
      if (fas < LE.filter(le => le.rev).length) for (const le of LE) le.rev = at.get(le.s) > at.get(le.t);
    }
    for (const le of LE) if (le.rev) [le.s, le.t] = [le.t, le.s];
    // A note on the rank axis takes the half rank next to its node: links on that side of the
    // node get one more, so two such notes never share a half rank.
    for (const nl of LE) if (nl.e.note) {
      const after = !!nl.t.n.lev, k = after ? nl.s : nl.t;
      for (const le of LE) if (!le.e.note && (after ? le.s === k : le.t === k)) le.minlen = Math.max(le.minlen, 3);
    }
    // Ranks: longest path from the sources, then sources move down next to their successors.
    const succ = new Map(V.map(v => [v, []])), pred = new Map(V.map(v => [v, []])), indeg = new Map(V.map(v => [v, 0]));
    for (const le of LE) { succ.get(le.s).push(le); pred.get(le.t).push(le); indeg.set(le.t, indeg.get(le.t) + 1); }
    const topo = [], q = V.filter(v => !indeg.get(v));
    for (let i = 0; i < q.length; i++) {
      const v = q[i]; topo.push(v);
      for (const le of succ.get(v)) { indeg.set(le.t, indeg.get(le.t) - 1); if (!indeg.get(le.t)) q.push(le.t); }
    }
    for (const v of topo) v.rank = Math.max(0, ...pred.get(v).map(le => le.s.rank + le.minlen));
    for (let i = topo.length - 1; i >= 0; i--) {
      const v = topo[i], ss = succ.get(v);
      if (ss.length && !pred.get(v).length) v.rank = Math.min(...ss.map(le => le.t.rank - le.minlen));
    }
    // Balance: a node with more links below than above moves down as far as it can, which
    // shortens edges overall.
    for (let pass = 0; pass < 8; pass++) {
      let moved = false;
      for (let i = topo.length - 1; i >= 0; i--) {
        const v = topo[i], ps = pred.get(v), ss = succ.get(v);
        if (!ps.length || ss.length <= ps.length) continue;
        const hi = Math.min(...ss.map(le => le.t.rank - le.minlen));
        if (hi > v.rank) { v.rank = hi; moved = true; }
      }
      if (!moved) break;
    }
    for (const v of V) if (v.att) {
      if (v.att.v) { v.rank = v.att.v.rank; continue; }
      let r = Infinity;
      for (const u of V) { if (u.att) continue; for (let c = u.cl; c; c = c.parent) if (c === v.att.c) { r = Math.min(r, u.rank); break; } }
      if (r < Infinity) v.rank = r;
    }
    LE = LE.filter(le => !le.ghost);   // rank-only constraints: not drawn
    const minR = Math.min(...V.map(v => v.rank));
    for (const v of V) v.rank -= minR;
    // Subgraph rank ranges.
    const kids = new Map(C.map(c => [c, []]));
    for (const c of C) if (c.parent) kids.get(c.parent).push(c);
    for (const c of C) { c.r0 = Infinity; c.r1 = -Infinity; c.box = null; }
    for (const v of V) for (let c = v.cl; c; c = c.parent) { c.r0 = Math.min(c.r0, v.rank); c.r1 = Math.max(c.r1, v.rank); }
    const lca = (a, b) => { const s = new Set(); for (let c = a; c; c = c.parent) s.add(c); for (let c = b; c; c = c.parent) if (s.has(c)) return c; return null; };
    // Dummy chains for every edge; the label sits on the middle one.
    const link = (a, b, w, le) => { a.outs.push({ v: b, w, le }); b.ins.push({ v: a, w, le }); };
    for (const le of LE) {
      const span = le.t.rank - le.s.rank, cl = lca(le.s.cl, le.t.cl), lr = le.s.rank + Math.floor(span / 2), path = [le.s];
      for (let r = le.s.rank + 1; r < le.t.rank; r++) {
        const lab = !!le.e.lw && r === lr;
        path.push(mk({ kind: lab ? 'l' : 'd', a: lab ? (LR ? le.e.lh : le.e.lw) : 0, b: lab ? (LR ? le.e.lw : le.e.lh) : 0, cl, rank: r, back: le.rev }));
      }
      path.push(le.t);
      for (let i = 0; i + 1 < path.length; i++) {
        const d = (path[i].kind !== 'n') + (path[i + 1].kind !== 'n');
        link(path[i], path[i + 1], (d === 2 ? 8 : d === 1 ? 2 : 1) * (le.rev ? 0.25 : 1) * (le.e.note ? 0.05 : 1), le);   // back edges must not bend the main flow
      }
      le.path = path;
    }
    // Main path: a node lines up with its main link below (the one leading furthest on, else the
    // first written) and above (the one coming from furthest back). Brandes–Köpf aligns along them.
    {
      const fw = le => !le.rev && !le.e.note, byRank = V.filter(v => v.kind === 'n').sort((a, b) => a.rank - b.rank);
      const down = new Map(), up = new Map(), outsOf = new Map(), insOf = new Map();
      for (const le of LE) if (fw(le)) { (outsOf.get(le.s) || outsOf.set(le.s, []).get(le.s)).push(le); (insOf.get(le.t) || insOf.set(le.t, []).get(le.t)).push(le); }
      for (let i = byRank.length - 1; i >= 0; i--) { const v = byRank[i]; down.set(v, Math.max(0, ...(outsOf.get(v) || []).map(le => 1 + (down.get(le.t) || 0)))); }
      for (const v of byRank) up.set(v, Math.max(0, ...(insOf.get(v) || []).map(le => 1 + (up.get(le.s) || 0))));
      const best = (les, f) => les && les.reduce((m, le) => (!m || f(le) > f(m) ? le : m), null);
      for (const v of byRank) { v.pOut = best(outsOf.get(v), le => down.get(le.t) || 0); v.pIn = best(insOf.get(v), le => up.get(le.s) || 0); }
    }
    for (const c of C) {
      c.bl = []; c.br = [];
      for (let r = c.r0; r <= c.r1; r++) { c.bl[r] = mk({ kind: 'bl', a: 0, b: 0, cl: c, rank: r }); c.br[r] = mk({ kind: 'br', a: 0, b: 0, cl: c, rank: r }); }
    }
    // Initial order: depth-first from the nodes in declaration order.
    const R = Math.max(0, ...V.map(v => v.rank)) + 1;
    let L = Array.from({ length: R }, () => []);
    const placed = new Set();
    for (const s of V) {
      if (placed.has(s)) continue;
      const stk = [s];
      while (stk.length) {
        const v = stk.pop();
        if (placed.has(v)) continue;
        placed.add(v); L[v.rank].push(v);
        for (let k = v.outs.length - 1; k >= 0; k--) stk.push(v.outs[k].v);
      }
    }
    const setOrder = () => L.forEach(lay => lay.forEach((v, i) => (v.order = i)));
    setOrder();
    // Sort one rank by barycentre, keeping every subgraph contiguous (borders first and last).
    // Sibling subgraphs must come in the same order on every rank, or their boxes overlap:
    // `ckey` ranks them once per sweep, and arrange() puts them in that order in the slots
    // the rank's own sort gave to subgraphs.
    let ckey = new Map();
    const clusterKeys = () => {
      const s = new Map(), n = new Map();
      for (const lay of L) for (const v of lay) {
        if (v.kind === 'bl' || v.kind === 'br') continue;
        const ns = v.ins.concat(v.outs);
        let k = 0;
        if (ns.length) { for (const o of ns) k += o.v.order / Math.max(1, L[o.v.rank].length - 1); k /= ns.length; }
        else k = v.order / Math.max(1, lay.length - 1);
        for (let c = v.cl; c; c = c.parent) { s.set(c, (s.get(c) || 0) + k); n.set(c, (n.get(c) || 0) + 1); }
      }
      ckey = new Map([...s].map(([c, x]) => [c, x / n.get(c)]));
    };
    function arrange(lay, bary) {
      const root = { kids: [] }, gm = new Map([[null, root]]);
      const grp = c => { let g = gm.get(c); if (!g) { g = { c, kids: [], grp: true }; gm.set(c, g); grp(c.parent).kids.push(g); } return g; };
      for (const v of lay) { if (v.kind === 'bl' || v.kind === 'br') grp(v.cl)[v.kind] = v; else grp(v.cl).kids.push(v); }
      const solve = g => {
        let S = 0, Nn = 0, Pp = 0, M = 0;
        if (g.bl) { Pp += g.bl.order + g.br.order; M += 2; }
        for (const k of g.kids) {
          if (k.grp) { solve(k); S += k.S; Nn += k.N; Pp += k.P; M += k.M; }
          else { const b = bary.get(k); if (b != null) { S += b; Nn++; } Pp += k.order; M++; k.key = b ?? k.order; k.pos = k.order; }
        }
        for (const k of g.kids) if (k.grp) { k.pos = k.M ? k.P / k.M : 0; k.key = k.N ? k.S / k.N : k.pos; }
        for (const k of g.kids) if (k.att && k.att.v && k.att.v.key != null && g.kids.includes(k.att.v)) k.key = k.att.v.key + k.att.side * 1e-6;
        g.S = S; g.N = Nn; g.P = Pp; g.M = M;
        g.kids.sort((x, y) => x.key - y.key || x.pos - y.pos);
        const slots = [], subs = [];
        g.kids.forEach((k, i) => { if (k.grp) { slots.push(i); subs.push(k); } });
        if (subs.length > 1) {
          subs.sort((x, y) => (ckey.get(x.c) ?? x.key) - (ckey.get(y.c) ?? y.key));
          slots.forEach((i, j) => (g.kids[i] = subs[j]));
        }
        for (const k of g.kids.filter(k => k.att && k.att.c)) {   // a note on a subgraph: right next to its box
          if (!g.kids.some(x => x.grp && x.c === k.att.c)) continue;
          g.kids.splice(g.kids.indexOf(k), 1);
          const j = g.kids.findIndex(x => x.grp && x.c === k.att.c);
          g.kids.splice(k.att.side > 0 ? j + 1 : j, 0, k);
        }
      };
      solve(root);
      const res = [];
      const flat = g => { if (g.bl) res.push(g.bl); for (const k of g.kids) { if (k.grp) flat(k); else res.push(k); } if (g.br) res.push(g.br); };
      flat(root);
      return res;
    }
    L = L.map(lay => arrange(lay, new Map()));
    setOrder();
    const crossings = () => {
      let c = 0;
      for (let r = 0; r + 1 < R; r++) {
        const es = [];
        for (const v of L[r]) for (const o of v.outs) es.push([v.order, o.v.order, o.w]);
        for (let i = 0; i < es.length; i++) for (let j = i + 1; j < es.length; j++) {
          if ((es[i][0] - es[j][0]) * (es[i][1] - es[j][1]) < 0) c += es[i][2] * es[j][2];
        }
      }
      return c;
    };
    // Transpose: swap neighbours in a rank (same subgraph, not borders) while that removes
    // crossings with the ranks above and below.
    const pairX = (u, v, ns) => {
      let c = 0;
      for (const a of ns(u)) for (const b of ns(v)) if (a.v.order > b.v.order) c += a.w * b.w;
      return c;
    };
    const both = (u, v) => pairX(u, v, x => x.ins) + pairX(u, v, x => x.outs);
    const transpose = () => {
      for (let pass = 0, again = true; again && pass < 8; pass++) {
        again = false;
        for (const lay of L) for (let i = 0; i + 1 < lay.length; i++) {
          const u = lay[i], v = lay[i + 1];
          if (u.cl !== v.cl || u.kind === 'bl' || u.kind === 'br' || v.kind === 'bl' || v.kind === 'br' || u.att || v.att || u.noted || v.noted) continue;
          if (both(v, u) < both(u, v)) { lay[i] = v; lay[i + 1] = u; u.order = i + 1; v.order = i; again = true; }
        }
      }
    };
    transpose();
    let best = L.map(l => l.slice()), bestC = crossings();
    for (let it = 0; it < 24 && bestC > 0; it++) {
      const up = it % 2 === 1;
      if (C.length) clusterKeys();
      for (let k = 1; k < R; k++) {
        const r = up ? R - 1 - k : k, lay = L[r], bary = new Map();
        for (const v of lay) {
          // A waypoint just outside the subgraph its edge comes from (or goes to) looks both
          // ways, so the edge leaves the box on the side it is heading to.
          const edgeOf = o => o.v.cl !== v.cl && (o.v.kind === 'n' || o.v.kind === 'd' || o.v.kind === 'l');
          const ns = (v.kind === 'd' || v.kind === 'l') && (up ? v.outs : v.ins).some(edgeOf) ? v.ins.concat(v.outs) : up ? v.outs : v.ins;
          if (!ns.length) continue;
          let s = 0, w = 0;
          for (const o of ns) { s += o.v.order * o.w; w += o.w; }
          bary.set(v, s / w);
        }
        L[r] = arrange(lay, bary);
        L[r].forEach((v, i) => (v.order = i));
      }
      transpose();
      const c = crossings();
      if (c < bestC) { bestC = c; best = L.map(l => l.slice()); }
    }
    L = best; setOrder();
    // Positions within a rank: Brandes–Köpf below, then the settling pass.
    const isD = v => v.kind === 'd';
    const gapOf = (p, q) => {
      let g;
      if (p.kind === 'bl') g = PAD + (LR ? TT : 0);
      else if (q.kind === 'br') g = PAD;
      else if (isD(p) && isD(q)) g = ES;
      else if (isD(p) || isD(q)) g = (NS + ES) / 2;
      else g = NS;
      return p.a / 2 + q.a / 2 + g;
    };
    // Edges through a half rank that holds a note on the rank axis bend round it: they follow
    // their nodes there but must not pull them (the note, kept level with its node, would push
    // them again, and the whole chain would drift).
    for (const lay of L) if (lay.some(v => v.lev)) for (const v of lay) if (v.kind === 'd' || v.kind === 'l') v.bump = true;
    const weight = v => (v.pin != null ? 1e6 : v.lev ? 1e3 : v.back ? 0.5 : v.kind === 'd' ? 4 : v.kind === 'bl' || v.kind === 'br' ? 8 : v.kind === 'l' ? 2 : 1);
    for (const lay of L) { let x = 0; lay.forEach((v, i) => { if (i) x += gapOf(lay[i - 1], v); v.x = x; }); }
    // Brandes–Köpf: four alignments (up/down × left/right) that each line vertices up with a
    // median neighbour, long-edge dummy chains and subgraph borders first (so long edges run
    // straight and boxes have straight sides); blocks are then packed as tightly as the
    // separations allow and the four results are balanced. The PAV result above stays if a
    // block graph turns out cyclic (it should not).
    // Its subgraph borders are then pinned. A node lines up with its main links (`pIn` / `pOut`):
    // a main path is one straight block in all four alignments, so it stays straight after the
    // balancing, and the other links branch off it.
    const bk = (() => {
      V.forEach((v, i) => (v.i = i));
      const isB = v => v.kind === 'bl' || v.kind === 'br';
      for (const c of C) for (let r = c.r0; r < c.r1; r++) { c.bl[r].bd = c.bl[r + 1]; c.bl[r + 1].bu = c.bl[r]; c.br[r].bd = c.br[r + 1]; c.br[r + 1].bu = c.br[r]; }
      for (const v of V) { v.puE = v.bu ? [{ v: v.bu }] : v.ins.filter(o => o.w > 0.1); v.pdE = v.bd ? [{ v: v.bd }] : v.outs.filter(o => o.w > 0.1); v.pu = v.puE.map(o => o.v); v.pd = v.pdE.map(o => o.v); }   // not note links
      const ck = (a, b) => (a.i < b.i ? a.i * 1e6 + b.i : b.i * 1e6 + a.i);
      const conflicts = new Set();
      for (let r = 1; r < R; r++) {
        const segs = [];
        for (const v of L[r]) for (const u of v.pu) segs.push([u, v]);
        const inner = ([u, v]) => u.kind !== 'n' && v.kind !== 'n';
        const borders = segs.filter(([u, v]) => isB(u) && isB(v)), innerS = segs.filter(s => inner(s) && !isB(s[0]));
        for (const s of segs) {
          // Any segment crossing a border; an outer segment crossing an inner one (type 1).
          for (const b of borders) if (s !== b && (s[0].order - b[0].order) * (s[1].order - b[1].order) < 0) conflicts.add(ck(s[0], s[1]));
          if (!inner(s)) for (const b of innerS) if ((s[0].order - b[0].order) * (s[1].order - b[1].order) < 0) conflicts.add(ck(s[0], s[1]));
        }
      }
      const res = [];
      for (const down of [false, true]) for (const right of [false, true]) {
        let lays = down ? L.slice().reverse() : L;
        if (right) lays = lays.map(l => l.slice().reverse());
        const pos = new Map();
        lays.forEach(l => l.forEach((v, i) => pos.set(v, i)));
        const root = new Map(V.map(v => [v, v])), align = new Map(V.map(v => [v, v]));
        for (const lay of lays) {
          let prev = -1;
          for (const v of lay) {
            // A node lines up with its main link; a node on the other side only with a link that
            // is its main one, so a parent sits over its main child and a child under its main parent.
            const cand = down ? v.pdE : v.puE, main = v.kind === 'n' && (down ? v.pOut : v.pIn);
            const mo = main && cand.find(o => o.le === main);
            const ws = (mo ? [mo] : cand.filter(o => { const m = o.v.kind === 'n' && o.le && (down ? o.v.pIn : o.v.pOut); return !m || m === o.le; }))
              .map(o => o.v).sort((a, b) => pos.get(a) - pos.get(b));
            if (!ws.length) continue;
            const mp = (ws.length - 1) / 2;
            for (let k = Math.floor(mp); k <= Math.ceil(mp); k++) {
              const w = ws[k];
              if (align.get(v) === v && prev < pos.get(w) && !conflicts.has(ck(v, w))) {
                align.set(w, v); root.set(v, root.get(w)); align.set(v, root.get(v)); prev = pos.get(w);
              }
            }
          }
        }
        // Block graph: left block → right block with the separation they need.
        const cons = new Map(), add = (a, b, s) => {
          const ra = root.get(a), rb = root.get(b);
          if (ra === rb) return;
          const key = ra.i * 1e6 + rb.i, o = cons.get(key);
          if (!o) cons.set(key, { a: ra, b: rb, s }); else if (s > o.s) o.s = s;
        };
        for (const lay of lays) for (let k = 1; k < lay.length; k++) {
          const a = lay[k - 1], b = lay[k];
          add(a, b, right ? gapOf(b, a) : gapOf(a, b));
        }
        if (!LR) for (const c of C) { const need = c.tw + 2 * PAD; right ? add(c.br[c.r0], c.bl[c.r0], need) : add(c.bl[c.r0], c.br[c.r0], need); }
        const roots = V.filter(v => root.get(v) === v), out = new Map(roots.map(v => [v, []])), inn = new Map(roots.map(v => [v, []])), deg = new Map(roots.map(v => [v, 0]));
        for (const o of cons.values()) { out.get(o.a).push(o); inn.get(o.b).push(o); deg.set(o.b, deg.get(o.b) + 1); }
        const topo = roots.filter(v => !deg.get(v));
        for (let k = 0; k < topo.length; k++) for (const o of out.get(topo[k])) { deg.set(o.b, deg.get(o.b) - 1); if (!deg.get(o.b)) topo.push(o.b); }
        if (topo.length !== roots.length) return null;
        const xs = new Map();
        for (const v of topo) xs.set(v, Math.max(0, ...inn.get(v).map(o => xs.get(o.a) + o.s)));
        for (let k = topo.length - 1; k >= 0; k--) {   // then pull blocks right as far as their right neighbours allow
          const v = topo[k], os = out.get(v);
          if (os.length && !inn.get(v).length) xs.set(v, Math.max(xs.get(v), Math.min(...os.map(o => xs.get(o.b) - o.s))));
        }
        const x = new Map(V.map(v => [v, (right ? -1 : 1) * xs.get(root.get(v))]));
        res.push(x);
      }
      // Align the four to the narrowest, then take the mean of the middle two per vertex.
      const ext = x => { let lo = Infinity, hi = -Infinity; for (const v of V) { lo = Math.min(lo, x.get(v) - v.a / 2); hi = Math.max(hi, x.get(v) + v.a / 2); } return [lo, hi]; };
      const ex = res.map(ext), nar = ex.reduce((m, e, k) => (e[1] - e[0] < ex[m][1] - ex[m][0] ? k : m), 0);
      res.forEach((x, k) => { const d = k % 2 ? ex[nar][1] - ex[k][1] : ex[nar][0] - ex[k][0]; for (const v of V) x.set(v, x.get(v) + d); });
      return v => { const s = res.map(x => x.get(v)).sort((a, b) => a - b); return (s[1] + s[2]) / 2; };
    })();
    if (bk) for (const v of V) { v.x = bk(v); if (v.kind === 'bl' || v.kind === 'br') v.pin = v.x; }
    // Settling: notes go beside their node or box (`att`) or level with it (`lev`), subgraph
    // borders stay pinned, everything else keeps its aligned place and gives way only where a
    // note needs the room. Each rank is fitted to its separations by isotonic regression with
    // absolute distances (pool adjacent violators; a pooled block goes to the weighted median of
    // what pulls it, and within a tie keeps its place). Smoothing everything towards its
    // neighbours as well was tried: it made links bend and cross more, for a slightly smaller
    // drawing. Only if Brandes–Köpf failed are vertices pulled towards their neighbours.
    const med = (pts, c) => {
      pts.sort((a, b) => a[0] - b[0]);
      let W = 0, acc = 0;
      for (const q of pts) W += q[1];
      for (let k = 0; k < pts.length; k++) {
        acc += pts[k][1];
        if (acc >= W / 2 - 1e-9) return Math.abs(acc - W / 2) < 1e-9 && k + 1 < pts.length ? Math.min(pts[k + 1][0], Math.max(pts[k][0], c)) : pts[k][0];
      }
      return c;
    };
    const pavL1 = (P, cur) => {
      const bl = [];
      for (let i = 0; i < P.length; i++) {
        let b = { pts: P[i], c: cur[i], n: 1 };
        b.y = med(b.pts, b.c);
        while (bl.length && bl[bl.length - 1].y > b.y + 1e-9) {
          const q = bl.pop();
          b = { pts: q.pts.concat(b.pts), c: (q.c * q.n + b.c * b.n) / (q.n + b.n), n: q.n + b.n };
          b.y = med(b.pts, b.c);
        }
        bl.push(b);
      }
      const y = [];
      for (const b of bl) for (let k = 0; k < b.n; k++) y.push(b.y);
      return y;
    };
    for (let it = 0; it < (bk ? 4 : 30); it++) {
      for (const c of C) {
        let lo = Infinity, hi = -Infinity;
        for (let r = c.r0; r <= c.r1; r++) { lo = Math.min(lo, c.bl[r].x); hi = Math.max(hi, c.br[r].x); }
        const need = (LR ? 0 : c.tw + 2 * PAD) - (hi - lo);
        if (need > 0) { lo -= need / 2; hi += need / 2; }
        c.lo = lo; c.hi = hi;
      }
      const up = it % 2 === 1, both = it >= 8;
      for (let k = 0; k < R; k++) {
        const lay = L[up ? R - 1 - k : k], P = [], cur = [];
        let g = 0;
        lay.forEach((v, i) => {
          let d, pts = null;
          if (i) g += gapOf(lay[i - 1], v);
          if (v.att) d = v.att.v ? v.att.v.x + v.att.side * (v.att.v.a / 2 + v.a / 2 + 24) : v.att.side > 0 ? v.att.c.hi + v.a / 2 + 24 : v.att.c.lo - v.a / 2 - 24;
          else if (v.lev) d = v.lev.v ? v.lev.v.x : (v.lev.c.lo + v.lev.c.hi) / 2;
          else if (v.pin != null) d = v.pin;
          else if (v.kind === 'bl') d = v.cl.lo;
          else if (v.kind === 'br') d = v.cl.hi;
          else if (!bk) {
            const ns = both ? v.ins.concat(v.outs) : up ? v.outs : v.ins, wv = weight(v);
            pts = [];
            for (const o of ns) if (!o.v.bump) pts.push([o.v.x - g, o.w * wv]);
            if (!pts.length) pts = null;
          }
          v.g = g; P.push(pts || [[(d ?? v.x) - g, weight(v)]]); cur.push(v.x - g);
        });
        const y = pavL1(P, cur);
        lay.forEach((v, i) => (v.x = y[i] + v.g));
      }
    }
    // Rank positions, with room above and below for subgraph padding and titles.
    const Hr = new Array(R).fill(0), top = new Array(R).fill(0), bot = new Array(R).fill(0);
    for (const v of V) Hr[v.rank] = Math.max(Hr[v.rank], v.b);
    const tsz = PAD + (!LR && !titleEnd ? TT : 0), bsz = PAD + (!LR && titleEnd ? TT : 0);
    const dTop = c => 1 + Math.max(0, ...kids.get(c).filter(k => k.r0 === c.r0).map(dTop));
    const dBot = c => 1 + Math.max(0, ...kids.get(c).filter(k => k.r1 === c.r1).map(dBot));
    for (const c of C) { top[c.r0] = Math.max(top[c.r0], dTop(c) * tsz); bot[c.r1] = Math.max(bot[c.r1], dBot(c) * bsz); }
    const Y = [];
    let y = 0;
    // Ranks whose edges travel far sideways get more room, so those edges are not near flat.
    const side = new Array(R).fill(0);
    for (const v of V) for (const o of v.outs) side[v.rank] = Math.max(side[v.rank], Math.abs(o.v.x - v.x) - (v.a + o.v.a) / 4);
    // band: the least room between ranks (right-angle lines run across it, clear of the end markers)
    for (let r = 0; r < R; r++) { if (r) y += Hr[r - 1] / 2 + bot[r - 1] + Math.max(RS / 2, band) + Math.min(RS * 1.5, side[r - 1] * 0.1); y += top[r] + Hr[r] / 2; Y[r] = y; }
    for (const v of V) v.y = Y[v.rank];
    const boxOf = c => {
      if (c.box) return c.box;
      let x0 = Infinity, x1 = -Infinity, y0 = Y[c.r0] - Hr[c.r0] / 2, y1 = Y[c.r1] + Hr[c.r1] / 2;
      for (let r = c.r0; r <= c.r1; r++) { x0 = Math.min(x0, c.bl[r].x); x1 = Math.max(x1, c.br[r].x); }
      for (const k of kids.get(c)) { const b = boxOf(k); y0 = Math.min(y0, b.y0); y1 = Math.max(y1, b.y1); }
      y0 -= tsz; y1 += bsz;
      return (c.box = { x0, x1, y0, y1 });
    };
    C.forEach(boxOf);
    return { LE, L, Y, Hr, top, bot };
  }

  // Catmull-Rom through the points, with tangents along the rank axis at both ends.
  // A smooth line through points going down (layout space): a cubic per stretch, leaving and
  // entering nodes straight down, with monotone tangents (Fritsch–Carlson, as d3's curveMonotone)
  // in between, so it never swings sideways past a point: a point where the line turns gets a
  // vertical tangent. Catmull-Rom tangents overshot when a line turned sharply after a point.
  function curve(pts) {
    const n = pts.length, s = [], m = [];
    if (pts.some((q, i) => i && q[1] - pts[i - 1][1] < 0.01)) return pts.slice(1).map((b, i) => { const a = pts[i]; return [a, [a[0], (a[1] + b[1]) / 2], [b[0], (a[1] + b[1]) / 2], b]; });
    for (let i = 0; i + 1 < n; i++) m.push((pts[i + 1][0] - pts[i][0]) / (pts[i + 1][1] - pts[i][1]));
    for (let i = 0; i < n; i++) {
      if (i === 0 || i === n - 1) { s.push(0); continue; }
      const h0 = pts[i][1] - pts[i - 1][1], h1 = pts[i + 1][1] - pts[i][1], m0 = m[i - 1], m1 = m[i];
      s.push(m0 * m1 <= 0 ? 0 : 3 * (h0 + h1) / ((2 * h1 + h0) / m0 + (h1 + 2 * h0) / m1));
    }
    const segs = [];
    for (let i = 0; i + 1 < n; i++) {
      const a = pts[i], b = pts[i + 1], h = b[1] - a[1];
      const ha = i === 0 ? h / 2 : h / 3, hb = i + 1 === n - 1 ? h / 2 : h / 3;   // straighter out of and into nodes
      segs.push([a, [a[0] + s[i] * ha, a[1] + ha], [b[0] - s[i + 1] * hb, b[1] - hb], b]);
    }
    return segs;
  }
  const inside = (p, b) => p[0] > b.x0 + 0.5 && p[0] < b.x1 - 0.5 && p[1] > b.y0 + 0.5 && p[1] < b.y1 - 0.5;
  function hit(a, c, b) {
    let lo = 0, hi = 1;
    for (let i = 0; i < 28; i++) { const m = (lo + hi) / 2; if (inside([a[0] + (c[0] - a[0]) * m, a[1] + (c[1] - a[1]) * m], b)) hi = m; else lo = m; }
    return [a[0] + (c[0] - a[0]) * hi, a[1] + (c[1] - a[1]) * hi];
  }
  function clipEnd(pts, b) {
    let k = pts.length - 1;
    while (k > 0 && inside(pts[k], b)) k--;
    if (k === pts.length - 1 || inside(pts[k], b)) return pts;
    return pts.slice(0, k + 1).concat([hit(pts[k], pts[k + 1], b)]);
  }
  const clipStart = (pts, b) => clipEnd(pts.slice().reverse(), b).reverse();

  const FLOW_MARKERS = {
    fa: { cut: 4, def: `<marker id="${P}-fa" viewBox="0 0 10 10" refX="5.6" refY="5" markerWidth="10" markerHeight="10" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path class="mm-head" d="M0,0.5L10,5L0,9.5z"/></marker>` },
    fo: { cut: 4, def: `<marker id="${P}-fo" viewBox="0 0 10 10" refX="4.5" refY="5" markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><circle class="mm-head-open" cx="5" cy="5" r="3.8"/></marker>` },
    fx: { cut: 4, def: `<marker id="${P}-fx" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="10" markerHeight="10" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path class="mm-cross" d="M1.5,1.5L8.5,8.5M8.5,1.5L1.5,8.5"/></marker>` },
  };
  function flowchart(lines, hi, title) {
    const F = parseFlow(lines, hi);
    if (!F.nodes.length && !F.subs.length) fail('Add a node or a link, e.g. A --> B', hi);
    const defStyle = F.classDefs.get('default');
    const nodes = F.nodes.map(n => {
      const lines2 = wrap(labelLines(n.label ?? n.id), 200);
      const tw = textW(lines2), th = lines2.length * LH, sh = n.shape;
      const [w, h] = nodeSize(sh, tw, th);
      const css = { shape: [], text: [] };
      for (const d of [defStyle, ...n.classes.map(k => F.classDefs.get(k))]) if (d) { css.shape.push(...d.shape); css.text.push(...d.text); }
      for (const st of n.style) { const d = cssOf(st); css.shape.push(...d.shape); css.text.push(...d.text); }
      const draw = (x, y) => {
        const ty = sh === 'cyl' ? y + Math.max(5, Math.min(12, w * 0.08)) / 2 : y, tx = sh === 'odd' ? x + h / 8 : x;
        return shapeSvg(sh, x, y, w, h, css.shape.join(';')) + txt(tx, ty, lines2, 'mm-label', 'middle', css.text.join(';'));
      };
      return { id: n.id, w, h, shape: sh, parent: n.parent, href: n.href, tip: n.tip, draw };
    });
    const mark = { '>': 'fa', o: 'fo', x: 'fx' };
    const edges = F.edges.map(e => ({ ...e, start: mark[e.start] || '', end: mark[e.end] || '' }));
    return graph({ kind: 'flowchart', title, dir: F.dir, nodes, edges, subs: F.subs, markers: FLOW_MARKERS });
  }

  /* ---------- Graph diagrams (flowchart, state, class, ER) ----------
     G = { kind, title, dir, nodes, edges, subs, markers }.
     node: { id, w, h, shape (for where edges meet its border), draw(cx, cy) → SVG, parent (a sub),
             href, tip, cls, attach: { to: node id, side: -1 | 1 } (a note beside that node) }
     sub: { id, title, parent, dir, style, cls (box class; null = no box), region (a concurrent
            region: drawn as dashed separators between its siblings) }
     edge: { from, to (node or sub ids), len, label, type (line class), start, end (marker keys),
             style, sl, el (labels at the start and end, e.g. multiplicities) }
     markers: { key: { def: <marker id="${P}-key">, cut: px to pull the line back } } */
  function graph(G) {
    if (G.edges.length > MAX_LINKS || G.nodes.length + G.subs.length > MAX_NODES) tooLarge();
    const PAD = 14, blank = () => ({ shape: [], text: [] });
    G.curve = CURVE;     // the diagram's line style (see build()); a link's own e.curve wins
    // Subgraphs: title size, and which ones lay out in their own direction. As in Mermaid, a
    // subgraph's `direction` counts only when none of the links crosses its border (links to
    // the subgraph itself are fine); such a subgraph ("own") is laid out by itself and then
    // placed in its parent as one box, through a stand-in node (`sn`).
    const C = G.subs.map(s => ({ s, up: null, parent: null, title: wrap(labelLines(s.title), 260, 600) }));
    const cOf = new Map(C.map(c => [c.s, c])), cById = new Map(C.map(c => [c.s.id, c])), nById = new Map(G.nodes.map(n => [n.id, n]));
    for (const c of C) { c.up = c.s.parent ? cOf.get(c.s.parent) : null; c.tw = c.title.some(Boolean) ? textW(c.title, 600) : 0; c.th = c.tw ? c.title.length * LH + 8 : 0; }
    const within = (c, k) => { for (; c; c = c.up) if (c === k) return true; return false; };
    const clOf = n => (n && n.parent ? cOf.get(n.parent) : null);
    const startOf = id => { const j = cById.get(id); return j ? j.up : clOf(nById.get(id)); };   // the subgraph a link end sits in
    for (const c of C) {   // parents come before their children
      const inherit = c.up ? c.up.dir : G.dir;
      c.own = !!c.s.dir && c.s.dir !== inherit && G.edges.every(e => within(startOf(e.from), c) === within(startOf(e.to), c));
      c.dir = c.own ? c.s.dir : inherit;
    }
    const scopeOf = c => { while (c && !c.own) c = c.up; return c; };
    for (const c of C) c.parent = c.up && !c.up.own ? c.up : null;   // the parent within its layout
    const N = [];
    for (const n of G.nodes) {
      const k = clOf(n);
      N.push({ id: n.id, src: n, w: n.w, h: n.h, up: k, cl: k && !k.own ? k : null, sc: scopeOf(k), loopA: 0 });
    }
    for (const c of C) if (c.own) N.push(c.sn = { id: '\u0001' + c.s.id, src: null, lines: [], w: 0, h: 0, up: c.up, cl: c.parent, sc: scopeOf(c.up), css: blank(), hidden: true, loopA: 0 });
    for (const c of C) {   // a placeholder gives an empty subgraph its size
      if (!c.own && !N.some(n => within(n.up, c))) N.push({ id: '\u0000' + c.s.id, src: null, lines: [], w: Math.max(c.tw + 28, 60), h: 16, up: c, cl: c, sc: scopeOf(c), css: blank(), hidden: true, loopA: 0 });
    }
    const byId = new Map(N.map(n => [n.id, n]));
    // Notes. Across the flow (TB/BT) a note is kept beside its node or subgraph box by
    // layered() (`lat`); along it (LR/RL) "left of"/"right of" is the rank axis, so the note
    // is linked to its target by an invisible half-rank link instead. `attach` is for drawing
    // the dashed line between the two.
    const noteLinks = [];
    for (const n of N) if (n.src && n.src.attach) {
      const to = n.src.attach.to, side = n.src.attach.side, j = cById.get(to);
      const t = j ? (j.own ? j.sn : null) : byId.get(to), c = j && !j.own ? j : null;
      if ((t ? t.sc : scopeOf(c)) !== n.sc || (c && c.parent !== n.cl)) continue;
      n.attach = { n: t, c, side };
      const d = n.sc ? n.sc.dir : G.dir;
      if (d === 'LR' || d === 'RL') n.lev = { n: t, c }, noteLinks.push((d === 'LR') === side > 0 ? { from: to, to: n.id, len: 0.5, type: 'invisible', note: true } : { from: n.id, to, len: 0.5, type: 'invisible', note: true });
      else n.lat = { n: t, c, side };
    }
    // Edges are laid out in the innermost own subgraph holding both ends. An end inside a
    // nested own subgraph becomes its stand-in; an end that is a subgraph is laid out against
    // its first node and clipped at its box.
    const owns = id => { const s = []; for (let x = startOf(id); x; x = x.up) if (x.own) s.push(x); return s; };
    // A link into a subgraph is laid out against a node in it with no links coming in from
    // inside it (the first such), a link out of it against one with no links going out (the
    // last such), so whatever it links to lands before or after the whole box.
    const anchor = (j, S, out) => {
      const inside = N.filter(n => n.sc === S && within(n.up, j) && !n.attach);
      const ids = new Set(inside.map(n => n.id)), free = inside.filter(n => !G.edges.some(e => (out ? e.from : e.to) === n.id && ids.has(out ? e.to : e.from)));
      const pool = free.length ? free : inside;
      return out ? pool[pool.length - 1] : pool[0];
    };
    const rep = (id, S, out) => {
      const j = cById.get(id);
      let top = null;
      for (let x = j || clOf(nById.get(id)); x && x !== S; x = x.up) if (x.own) top = x;
      if (top) return [top.sn, null];
      return j ? [anchor(j, S, out), j] : [byId.get(id), null];
    };
    const E = G.edges.concat(noteLinks).map(e => {
      const B = new Set(owns(e.to)), S = owns(e.from).find(x => B.has(x)) || null;
      const [u, uc] = rep(e.from, S, true), [v, vc] = rep(e.to, S, false);
      const ll = e.label != null && String(e.label).trim() ? wrap(labelLines(e.label), 160) : null;
      const lw = ll ? textW(ll) + 12 : 0, lh = ll ? ll.length * LH + 6 : 0;
      return { ...e, u, v, uc, vc, S, ll, lw, lh };
    });
    const depth = c => (c.up ? depth(c.up) + 1 : 0);
    // Lays out one scope (the whole chart, or one own subgraph) in its local coordinates:
    // sets node centres (cx, cy), subgraph boxes (fb), edge curves and label spots, and
    // returns the bounding box.
    function place(S) {
      const dir = S ? S.dir : G.dir, LRd = dir === 'LR' || dir === 'RL';
      const Ns = N.filter(n => n.sc === S), Es = E.filter(e => e.S === S), Cs = C.filter(c => !c.own && scopeOf(c) === S);
      if (!Ns.length) return null;
      for (const e of Es) if (e.u === e.v && !e.uc && !e.vc) e.u.loopA = Math.max(e.u.loopA, 40 + (LRd ? e.lh : e.lw));
      const TT = Math.max(0, ...Cs.map(c => c.th));
      // A link into a subgraph keeps all its entry nodes below the link's source (and a link
      // out, all its exit nodes above the target): rank-only "ghost" links.
      const ghosts = [];
      for (const e of Es) {
        for (const [c, out] of [[e.vc, false], [e.uc, true]]) {
          if (!c) continue;
          const inside = Ns.filter(n => within(n.up, c) && !n.attach), ids = new Set(inside.map(n => n.id));
          for (const f of inside) {
            if (f === (out ? e.u : e.v) || G.edges.some(x => (out ? x.from : x.to) === f.id && ids.has(out ? x.to : x.from))) continue;
            if (!out && f !== e.u) ghosts.push({ u: e.u, v: f, len: 1, ghost: true });
            if (out && f !== e.v) ghosts.push({ u: f, v: e.v, len: 1, ghost: true });
          }
        }
      }
      const lay = layered(Ns, Es.filter(e => !(e.u === e.v && (e.uc || e.vc))).concat(ghosts), Cs, dir, TT, G.rankSep, Es.some(e => !e.note && (e.curve || G.curve) === 'step') ? 40 : 0);
      // Transform layout space to the drawing.
      const T = dir === 'LR' ? p => [p[1], p[0]] : dir === 'RL' ? p => [-p[1], p[0]] : dir === 'BT' ? p => [p[0], -p[1]] : p => [p[0], p[1]];
      const tbox = b => { const a = T([b.x0, b.y0]), c = T([b.x1, b.y1]); return { x0: Math.min(a[0], c[0]), x1: Math.max(a[0], c[0]), y0: Math.min(a[1], c[1]), y1: Math.max(a[1], c[1]) }; };
      let X0 = Infinity, Y0 = Infinity, X1 = -Infinity, Y1 = -Infinity;
      const grow = (x0, y0, x1, y1) => { X0 = Math.min(X0, x0); Y0 = Math.min(Y0, y0); X1 = Math.max(X1, x1); Y1 = Math.max(Y1, y1); };
      for (const n of Ns) { const [cx, cy] = T([n.v.x, n.v.y]); n.cx = cx; n.cy = cy; if (!n.hidden || n.sg) grow(cx - n.w / 2, cy - n.h / 2, cx + n.w / 2, cy + n.h / 2); }
      for (const c of Cs) {
        const b = tbox(c.box);
        const need = c.tw + 28 - (b.x1 - b.x0);
        if (need > 0) { b.x0 -= need / 2; b.x1 += need / 2; }
        c.fb = b; grow(b.x0, b.y0, b.x1, b.y1);
      }
      // Several edges on one side of a node leave or arrive side by side, in the order of where
      // they go, instead of all at its centre. `reach` is how far the border is from the centre
      // along the rank axis at offset d across it.
      const ports = new Map();
      const portOf = v => { let o = ports.get(v); if (!o) ports.set(v, (o = { bot: [], top: [] })); return o; };
      for (const le of lay.LE) {
        if (le.e.note) continue;
        const p = le.path;
        portOf(p[0]).bot.push({ le, x: p[1].x, s: true });
        portOf(p[p.length - 1]).top.push({ le, x: p[p.length - 2].x, s: false });
      }
      // Each end goes as close as it can to where its link heads (so a link to a node straight
      // below leaves straight), keeping the ends' order and spacing and staying on the side.
      for (const [v, pp] of ports) for (const list of [pp.bot, pp.top]) {
        list.sort((a, b) => a.x - b.x);
        const k = list.length, n = v.n, A = (LRd ? n.h : n.w) / 2, sh = n.src ? n.src.shape : 'rect';
        const sp = k > 1 ? Math.min(G.portGap || 18, 2 * A * 0.85 / (k - 1)) : 0;
        const hw = sh === 'diamond' ? A * 0.3 : sh === 'circle' || sh === 'dcircle' ? A * 0.5 : Math.max(0, A - 10), lim = Math.max(hw, (k - 1) * sp / 2);
        const d = isoFit(list.map((o, i) => Math.max(-hw, Math.min(hw, o.x - v.x)) - i * sp)).map((y, i) => y + i * sp);
        const sh0 = d[0] < -lim ? -lim - d[0] : d[k - 1] > lim ? lim - d[k - 1] : 0;
        list.forEach((o, i) => { o.le[o.s ? 'sOff' : 'tOff'] = d[i] + sh0; });
      }
      const reach = (n, d) => {
        const A = (LRd ? n.h : n.w) / 2, B = (LRd ? n.w : n.h) / 2, t = Math.min(1, Math.abs(d) / A), sh = n.src ? n.src.shape : 'rect';
        if (sh === 'diamond') return B * (1 - t);
        if (sh === 'circle' || sh === 'dcircle') return Math.sqrt(Math.max(0, B * B - d * d));
        if (LRd && sh === 'hex') return B - (n.h / 4) * t;
        if (LRd && sh === 'stadium') return B - n.h / 2 + Math.sqrt(Math.max(0, n.h * n.h / 4 - d * d));
        return B;
      };
      // Edge paths: a smooth curve through the path's points, or (curve "step") right-angle lines.
      // Those run straight along the path and turn only in the free band between two ranks (past
      // the rows' nodes and any subgraph padding), where every line turning there gets its own
      // track, ordered so the lines cross as little as possible.
      const geo = lay.LE.map(le => {
        const p = le.path, ps = p[0], pt = p[p.length - 1], so = le.sOff || 0, to = le.tOff || 0;
        return { le, e: le.e, p, a: [ps.x + so, ps.y + reach(ps.n, so)], z: [pt.x + to, pt.y - reach(pt.n, to)], step: !le.e.note && !le.ghost && (le.e.curve || G.curve) === 'step' };
      });
      // Right-angle links bend only where they must. Each point of a path may sit anywhere in a range:
      // an end anywhere along its node's side (between the links next to it there, in their order),
      // a bend point or label anywhere in its free slot in the rank (between its neighbours as they
      // end up, clear of nodes, box borders and other lines). A link runs straight for as long as
      // those ranges overlap, so it turns as few times as possible; the straight runs are taken from
      // the end with the arrow, so a turn lands at the plain end. Short links go first: they most
      // often fit straight, and long ones then find their way round them.
      const sx = new Map(), X = v => sx.get(v) ?? v.x;
      const where = new Map();
      lay.L.forEach(row => row.forEach((v, j) => where.set(v, [row, j])));
      const room = o => (o.kind === 'd' || o.kind === 'l' ? 6 : 10) + o.a / 2;   // clear of lines and labels, more of nodes
      const slot = v => {
        const [row, j] = where.get(v) || [[], -1], x = X(v);
        if (j < 0) return [x, x];
        const u = row[j - 1], w = row[j + 1], h = v.kind === 'l' ? v.a / 2 : 0;
        const lo = u ? X(u) + room(u) + h : -Infinity, hi = w ? X(w) - room(w) - h : Infinity;
        return lo <= hi ? [Math.min(lo, x), Math.max(hi, x)] : [x, x];
      };
      for (const [v, pp] of ports) for (const list of [pp.bot, pp.top]) {
        list.sort((a, b) => a.x - b.x);
        for (const o of list) o.cx = v.x + ((o.s ? o.le.sOff : o.le.tOff) || 0);
      }
      const portIv = (v, list, o, mk) => {
        const n = v.n, A = (LRd ? n.h : n.w) / 2, sh = n.src ? n.src.shape : 'rect';
        const hw = sh === 'diamond' ? A * 0.3 : sh === 'circle' || sh === 'dcircle' ? A * 0.5 : Math.max(0, A - (mk ? 12 : 6));   // a marker stays out of the corner
        const real = list.filter(q => q === o || !q.le.ghost), k = real.indexOf(o);
        let lo = v.x - hw, hi = v.x + hw;
        if (real[k - 1]) lo = Math.max(lo, real[k - 1].cx + 8);
        if (real[k + 1]) hi = Math.min(hi, real[k + 1].cx - 8);
        return lo <= hi ? [lo, hi] : [o.cx, o.cx];
      };
      for (const g of geo.filter(g => g.step).sort((g, h) => g.p.length - h.p.length)) {
        const p = g.p, n = p.length, ps = p[0], pt = p[n - 1];
        const so = ports.get(ps).bot.find(o => o.le === g.le), to = ports.get(pt).top.find(o => o.le === g.le);
        const top = g.le.rev ? g.e.end : g.e.start, bot = g.le.rev ? g.e.start : g.e.end, up = !!(bot && !top);
        const iv = p.map((v, i) => (i === 0 ? portIv(v, ports.get(v).bot, so, top) : i === n - 1 ? portIv(v, ports.get(v).top, to, bot) : slot(v)));
        const idx = [...p.keys()];
        if (up) idx.reverse();
        const runs = [];
        let run = null;
        for (const i of idx) {
          const [lo, hi] = iv[i];
          if (run && Math.max(run.lo, lo) <= Math.min(run.hi, hi)) { run.lo = Math.max(run.lo, lo); run.hi = Math.min(run.hi, hi); run.is.push(i); }
          else runs.push((run = { lo, hi, is: [i] }));
        }
        // Where a run goes: on the arrow's end as placed, else on an end, a label, or its points' middle.
        const mark = bot ? n - 1 : top ? 0 : -1, cur = i => (i === 0 ? so.cx : i === n - 1 ? to.cx : X(p[i]));
        for (const r of runs) {
          const k = r.is.includes(mark) ? mark : r.is.find(i => i === 0 || i === n - 1) ?? r.is.find(i => p[i].kind === 'l');
          const want = k != null ? cur(k) : r.is.reduce((t, i) => t + cur(i), 0) / r.is.length;
          const x = Math.min(r.hi, Math.max(r.lo, want));
          for (const i of r.is) { if (i === 0) so.cx = x; else if (i === n - 1) to.cx = x; else sx.set(p[i], x); }
        }
        g.a = [so.cx, ps.y + reach(ps.n, so.cx - ps.x)];
        g.z = [to.cx, pt.y - reach(pt.n, to.cx - pt.x)];
      }
      const chans = new Map();
      for (const g of geo) if (g.step) {
        g.xs = [g.a[0], ...g.p.slice(1, -1).map(X), g.z[0]]; g.hs = [];
        for (let i = 0; i + 1 < g.xs.length; i++) if (Math.abs(g.xs[i] - g.xs[i + 1]) > 0.5) {
          const r = g.p[i].rank, h = { a: g.xs[i], b: g.xs[i + 1], y: 0 };
          if (!chans.has(r)) chans.set(r, []);
          chans.get(r).push(h); g.hs[i] = h;
        }
      }
      const within2 = (x, h) => x > Math.min(h.a, h.b) + 0.5 && x < Math.max(h.a, h.b) - 0.5;
      // Crossings when h runs above k: h crosses k's line coming down into the band, k crosses h's going on below.
      const above = (h, k) => within2(k.a, h) + within2(h.b, k);
      for (const [r, hs] of chans) {
        let y0 = lay.Y[r] + lay.Hr[r] / 2 + lay.bot[r], y1 = lay.Y[r + 1] - lay.Hr[r + 1] / 2 - lay.top[r + 1];
        if (y1 - y0 < 6) y0 = y1 = (lay.Y[r] + lay.Hr[r] / 2 + lay.Y[r + 1] - lay.Hr[r + 1] / 2) / 2;
        hs.sort((h, k) => above(h, k) - above(k, h) || Math.min(h.a, h.b) - Math.min(k.a, k.b));
        // Only overlapping lines need different tracks: each takes the first one below every
        // earlier line it overlaps.
        const over = (h, k) => Math.min(h.a, h.b) - 6 < Math.max(k.a, k.b) && Math.min(k.a, k.b) - 6 < Math.max(h.a, h.b);
        let L = 1;
        hs.forEach((h, i) => { h.t = 0; for (let j = 0; j < i; j++) if (over(h, hs[j])) h.t = Math.max(h.t, hs[j].t + 1); L = Math.max(L, h.t + 1); });
        const sp = L > 1 ? Math.min(10, (y1 - y0) / (L - 1)) : 0;
        for (const h of hs) h.y = (y0 + y1) / 2 + (h.t - (L - 1) / 2) * sp;
      }
      const straight = pts => pts.slice(1).map((b, i) => { const a = pts[i]; return [a, [a[0] + (b[0] - a[0]) / 3, a[1] + (b[1] - a[1]) / 3], [a[0] + (b[0] - a[0]) * 2 / 3, a[1] + (b[1] - a[1]) * 2 / 3], b]; });
      for (const g of geo) {
        const { le, e, p } = g;
        let pts;
        if (g.step) {
          pts = [g.a];
          g.hs.forEach((h, i) => { if (h) pts.push([g.xs[i], h.y], [g.xs[i + 1], h.y]); });
          pts.push(g.z);
          pts = pts.filter((q, i) => !i || Math.hypot(q[0] - pts[i - 1][0], q[1] - pts[i - 1][1]) > 0.01);
        } else {
          pts = [g.a];
          for (let i = 1; i < p.length - 1; i++) pts.push([p[i].x, p[i].y]);
          pts.push(g.z);
        }
        if (le.rev) pts.reverse();
        if (e.vc) pts = clipEnd(pts, e.vc.box);
        if (e.uc) pts = clipStart(pts, e.uc.box);
        const lab = p.find(v => v.kind === 'l');
        e.segs = (g.step ? straight(pts) : curve(pts)).map(s => s.map(T));
        if (lab) { const [lx, ly] = T([X(lab), lab.y]); e.lx = lx; e.ly = ly; }
      }
      // Self loops, on the far side of the node along the order axis.
      const loops = new Map();
      for (const e of Es) {
        if (e.u !== e.v || e.uc || e.vc) continue;
        const n = e.u, k = loops.get(n) || 0; loops.set(n, k + 1);
        const a0 = (LRd ? n.h : n.w) / 2, b = (LRd ? n.w : n.h), x = n.v.x, y = n.v.y, r = 30 + 8 * k;
        if ((e.curve || G.curve) === 'step') {
          const q = [[x + a0, y - b / 4], [x + a0 + r, y - b / 4], [x + a0 + r, y + b / 4], [x + a0, y + b / 4]].map(T);
          e.segs = q.slice(1).map((c, i) => [q[i], q[i], c, c]);
        } else {
          const pts = [[x + a0, y - b / 4], [x + a0 + r, y - b / 2 - 6], [x + a0 + r, y + b / 2 + 6], [x + a0, y + b / 4]];
          e.segs = [pts.map(T)];
        }
        if (e.ll) { const [lx, ly] = T([x + a0 + r + (LRd ? e.lh : e.lw) / 2 + 4, y]); e.lx = lx; e.ly = ly; }
      }
      for (const e of Es) {
        if (!e.segs) continue;
        for (const s of e.segs) for (const q of s) grow(q[0], q[1], q[0], q[1]);
        if (e.lx != null) grow(e.lx - e.lw / 2, e.ly - e.lh / 2, e.lx + e.lw / 2, e.ly + e.lh / 2);
      }
      return { X0, Y0, X1, Y1 };
    }
    // Own subgraphs first, innermost first, so each stand-in knows its size.
    const owned = C.filter(c => c.own).sort((a, b) => depth(b) - depth(a));
    for (const c of owned) {
      const b = c.ib = place(c);
      c.sn.sg = c;
      c.sn.w = Math.max(b ? b.X1 - b.X0 + 2 * PAD : 0, c.tw + 28, 60);
      c.sn.h = (b ? b.Y1 - b.Y0 + 2 * PAD : 16 + PAD) + c.th;
    }
    place(null);
    // Move each own subgraph's drawing into its stand-in's box, outermost first (which also
    // moves the stand-ins of the subgraphs nested in it).
    const shift = (S, dx, dy) => {
      const mv = q => [q[0] + dx, q[1] + dy];
      for (const n of N) if (n.sc === S) { n.cx += dx; n.cy += dy; }
      for (const c of C) if (!c.own && scopeOf(c) === S) c.fb = { x0: c.fb.x0 + dx, x1: c.fb.x1 + dx, y0: c.fb.y0 + dy, y1: c.fb.y1 + dy };
      for (const e of E) if (e.S === S) { if (e.segs) e.segs = e.segs.map(s => s.map(mv)); if (e.lx != null) { e.lx += dx; e.ly += dy; } }
    };
    for (const c of owned.slice().reverse()) {
      const sn = c.sn, x0 = sn.cx - sn.w / 2, y0 = sn.cy - sn.h / 2;
      c.fb = { x0, y0, x1: x0 + sn.w, y1: y0 + sn.h };
      if (c.ib) shift(c, x0 + (sn.w - (c.ib.X1 - c.ib.X0)) / 2 - c.ib.X0, y0 + c.th + PAD - c.ib.Y0);
    }
    let X0 = Infinity, Y0 = Infinity, X1 = -Infinity, Y1 = -Infinity;
    const grow = (x0, y0, x1, y1) => { X0 = Math.min(X0, x0); Y0 = Math.min(Y0, y0); X1 = Math.max(X1, x1); Y1 = Math.max(Y1, y1); };
    for (const n of N) if (!n.hidden) grow(n.cx - n.w / 2, n.cy - n.h / 2, n.cx + n.w / 2, n.cy + n.h / 2);
    for (const c of C) grow(c.fb.x0, c.fb.y0, c.fb.x1, c.fb.y1);
    for (const e of E) {
      if (!e.segs) continue;
      for (const s of e.segs) for (const q of s) grow(q[0], q[1], q[0], q[1]);
      if (e.lx != null) grow(e.lx - e.lw / 2, e.ly - e.lh / 2, e.lx + e.lw / 2, e.ly + e.lh / 2);
      // Labels at the ends (multiplicities): a little along the line, off to its side.
      e.ends = [];
      for (const [t, atEnd] of [[e.sl, false], [e.el, true]]) {
        if (t == null || !String(t).trim()) continue;
        const sg = atEnd ? e.segs[e.segs.length - 1] : e.segs[0], o = atEnd ? sg[3] : sg[0];
        let q = atEnd ? sg[2] : sg[1];
        if (Math.hypot(q[0] - o[0], q[1] - o[1]) < 1) q = atEnd ? sg[0] : sg[3];
        const l = Math.hypot(q[0] - o[0], q[1] - o[1]) || 1, ux = (q[0] - o[0]) / l, uy = (q[1] - o[1]) / l;
        const lines2 = labelLines(t), w = textW(lines2) + 4, h = lines2.length * LH;
        const flat = Math.abs(ux) > Math.abs(uy), along = 8 + (flat ? w / 2 : h / 2), side = flat ? h / 2 + 3 : w / 2 + 5;
        const x = o[0] + ux * along - uy * side, y = o[1] + uy * along + ux * side;
        e.ends.push({ x, y, lines: lines2 });
        grow(x - w / 2, y - h / 2, x + w / 2, y + h / 2);
      }
    }
    const M = 8, dx = M - X0, dy = M - Y0;
    const mv = q => [q[0] + dx, q[1] + dy];
    // Clusters, outermost first.
    let svg = '';
    for (const c of C.slice().sort((a, b) => depth(a) - depth(b))) {
      const b = c.fb, st = c.s.style ? c.s.style.shape.join(';') : '', cls = c.s.cls === undefined ? 'mm-cluster-box' : c.s.cls;
      svg += '<g class="mm-cluster">';
      if (cls) svg += `<rect class="${cls}" x="${r1(b.x0 + dx)}" y="${r1(b.y0 + dy)}" width="${r1(b.x1 - b.x0)}" height="${r1(b.y1 - b.y0)}" rx="${c.s.rx ?? 6}"${st ? ` style="${st}"` : ''}/>`;
      if (c.tw) svg += txt((b.x0 + b.x1) / 2 + dx, b.y0 + dy + 6 + c.title.length * LH / 2, c.title, 'mm-cluster-title', 'middle', c.s.style ? c.s.style.text.join(';') : '');
      svg += '</g>';
      // Concurrent regions: dashed lines between neighbouring regions.
      const rs = C.filter(k => k.up === c && k.s.region);
      if (rs.length > 1) {
        const across = rs.every((r, i) => !i || r.fb.y0 >= rs[i - 1].fb.y1 - 1 || r.fb.y1 <= rs[i - 1].fb.y0 + 1) && !rs.every((r, i) => !i || r.fb.x0 >= rs[i - 1].fb.x1 - 1 || r.fb.x1 <= rs[i - 1].fb.x0 + 1);
        const ax = across ? 1 : 0, sorted = rs.slice().sort((p, q) => (ax ? p.fb.y0 - q.fb.y0 : p.fb.x0 - q.fb.x0));
        for (let i = 1; i < sorted.length; i++) {
          const m = ax ? (sorted[i - 1].fb.y1 + sorted[i].fb.y0) / 2 : (sorted[i - 1].fb.x1 + sorted[i].fb.x0) / 2;
          svg += ax ? `<path class="mm-region-sep" d="M${r1(b.x0 + dx)},${r1(m + dy)}H${r1(b.x1 + dx)}"/>` : `<path class="mm-region-sep" d="M${r1(m + dx)},${r1(b.y0 + dy + c.th)}V${r1(b.y1 + dy)}"/>`;
        }
      }
    }
    // Notes beside a node: a dashed line between the two.
    for (const n of N) {
      if (!n.attach) continue;
      const box = (q, m) => ({ x0: q.cx + dx - q.w / 2 - m, x1: q.cx + dx + q.w / 2 + m, y0: q.cy + dy - q.h / 2 - m, y1: q.cy + dy + q.h / 2 + m });
      const f = n.attach.c && n.attach.c.fb, tb = f ? { x0: f.x0 + dx - 0.6, x1: f.x1 + dx + 0.6, y0: f.y0 + dy - 0.6, y1: f.y1 + dy + 0.6 } : box(n.attach.n, 0.6);
      const a = [n.cx + dx, n.cy + dy];
      // Towards the box's centre, but level with the note where they overlap across that axis.
      const z = [a[0] > tb.x0 && a[0] < tb.x1 ? a[0] : (tb.x0 + tb.x1) / 2, a[1] > tb.y0 && a[1] < tb.y1 ? a[1] : (tb.y0 + tb.y1) / 2];
      const p0 = hit(z, a, box(n, 0.6)), p1 = hit(a, z, tb);   // where the centre line leaves each box
      svg += `<path class="mm-note-link" d="M${r1(p0[0])},${r1(p0[1])}L${r1(p1[0])},${r1(p1[1])}"/>`;
    }
    // Edges.
    for (const e of E) {
      if (!e.segs || e.type === 'invisible') continue;
      const segs = e.segs.map(s => s.map(mv));
      const shorten = (pt, toward, k) => { const vx = pt[0] - toward[0], vy = pt[1] - toward[1], l = Math.hypot(vx, vy) || 1; return [pt[0] - vx / l * k, pt[1] - vy / l * k]; };
      const last = segs[segs.length - 1], cutE = e.end ? G.markers[e.end].cut : 0, cutS = e.start ? G.markers[e.start].cut : 0;
      if (cutE) last[3] = shorten(last[3], Math.hypot(last[3][0] - last[2][0], last[3][1] - last[2][1]) > 1 ? last[2] : last[0], cutE);
      if (cutS) segs[0][0] = shorten(segs[0][0], Math.hypot(segs[0][0][0] - segs[0][1][0], segs[0][0][1] - segs[0][1][1]) > 1 ? segs[0][1] : segs[0][3], cutS);
      const d = 'M' + segs[0][0].map(r1).join(',') + segs.map(s => 'C' + s.slice(1).map(q => q.map(r1).join(',')).join(' ')).join('');
      const st = e.style ? e.style.shape.join(';') : '';
      svg += `<path class="mm-edge mm-${e.type}" d="${d}"${e.end ? ` marker-end="url(#${P}-${e.end})"` : ''}${e.start ? ` marker-start="url(#${P}-${e.start})"` : ''}${st ? ` style="${st}"` : ''}/>`;
    }
    for (const e of E) {
      if (e.lx == null || e.type === 'invisible') continue;
      const x = e.lx + dx, y = e.ly + dy;
      svg += `<g class="mm-elabel"><rect x="${r1(x - e.lw / 2)}" y="${r1(y - e.lh / 2)}" width="${r1(e.lw)}" height="${r1(e.lh)}" rx="3"/>${txt(x, y, e.ll, 'mm-elabel-text', 'middle', e.style ? e.style.text.join(';') : '')}</g>`;
    }
    for (const e of E) for (const q of e.ends || []) svg += txt(q.x + dx, q.y + dy, q.lines, 'mm-end-text');
    // Nodes.
    for (const n of N) {
      if (n.hidden) continue;
      let g = `<g class="${n.src.cls || 'mm-node'}">${n.src.tip ? `<title>${esc(n.src.tip)}</title>` : ''}${n.src.draw(n.cx + dx, n.cy + dy)}</g>`;
      if (n.src.href) { const u = MD.safeUrl(n.src.href); if (u !== '#') g = `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${g}</a>`; }
      svg += g;
    }
    const used = new Set(E.flatMap(e => [e.start, e.end]).filter(Boolean));
    const defs = Object.entries(G.markers).filter(([k]) => used.has(k)).map(([, m]) => m.def).join('');
    return finish(G.kind, svg, X1 - X0 + 2 * M, Y1 - Y0 + 2 * M, G.title, defs);
  }

  /* =====================================================================
     State diagram
     ===================================================================== */
  const SID = String.raw`[\p{L}\p{N}_.]+(?:-(?!-)[\p{L}\p{N}_.]+)*`;
  const S_END = String.raw`(?:\[\*\]|${SID})(?::::[\w-]+)?`;
  const S_TRANS = new RegExp(String.raw`^(${S_END})\s*-->\s*(${S_END})\s*(?::\s*(.*))?$`, 'u');
  const DIRS = { TD: 'TB', TB: 'TB', BT: 'BT', RL: 'RL', LR: 'LR' };
  function stateDiagram(lines, hi, title) {
    const head = lines[hi].trim().match(/^stateDiagram(?:-v2)?\s*(.*)$/i);
    if (head && head[1].trim()) fail(`Unexpected "${head[1].trim()}" after stateDiagram`, hi);
    let dir = 'TB';
    const states = new Map(), subs = new Map(), edges = [], notes = [], classDefs = new Map(), styles = [], stack = [];
    const top = () => (stack.length ? stack[stack.length - 1] : null);
    // A state: kind is state, start, end, fork, join or choice.
    const state = (id, ln) => {
      if (subs.has(id)) return null;
      let s = states.get(id);
      if (!s) { s = { id, label: id, desc: [], kind: 'state', classes: [], style: [], parent: top(), ln }; states.set(id, s); }
      return s;
    };
    const endpoint = (raw, ln, isStart) => {
      const m = raw.match(/^(.*?)(?::::([\w-]+))?$/), name = m[1];
      if (name === '[*]') {   // one start and one end per composite (or region)
        const c = top(), id = `[*]${isStart ? 'start' : 'end'}${c ? '@' + c.id : ''}`;
        const s = state(id, ln); s.kind = isStart ? 'start' : 'end'; s.label = '';
        return id;
      }
      const s = state(name, ln);
      if (s && m[2]) s.classes.push(m[2]);
      return name;
    };
    const opened = (id, label, ln) => {
      if (subs.has(id)) fail(`"${id}" is already a composite state`, ln);
      const sg = { id, title: label ?? id, parent: top(), dir: null, style: null, cls: 'mm-cluster-box mm-state-box', rx: 10, ln, kids: 0 };
      const old = states.get(id);
      if (old) { states.delete(id); sg.title = old.label !== id ? old.label : old.desc.length ? old.desc.join('<br>') : sg.title; }
      subs.set(id, sg); stack.push(sg);
    };
    for (let ln = hi + 1; ln < lines.length; ln++) {
      const t = lines[ln].trim();
      if (!t || t.startsWith('%%')) continue;
      let m;
      if (/^accDescr\s*\{/.test(t)) { while (ln < lines.length && !lines[ln].includes('}')) ln++; continue; }
      if (/^(accTitle|accDescr)\b/.test(t) || /^hide\s+empty\s+description$/i.test(t) || /^scale\s/i.test(t)) continue;
      if ((m = t.match(/^direction\s+(\S+)$/i))) {
        const d = DIRS[m[1].toUpperCase()];
        if (!d) fail(`Unknown direction "${m[1]}". Use TB, BT, LR or RL.`, ln);
        const c = top(); if (!c) dir = d; else (c.region ? c.parent : c).dir = d;
        continue;
      }
      if (t === '}') {
        if (!stack.length) fail('"}" without an open composite state', ln);
        if (top().region) stack.pop();
        stack.pop();
        continue;
      }
      if (t === '--') {
        const c = top();
        if (!c) fail('"--" (concurrent regions) only works inside a composite state', ln);
        let comp = c;
        if (c.region) { stack.pop(); comp = c.parent; }
        else {   // the first region takes everything declared so far
          const r1 = { id: `${c.id}#r1`, title: '', parent: c, region: true, cls: null, style: null, ln };
          for (const s of states.values()) if (s.parent === c) s.parent = r1;
          for (const sg of subs.values()) if (sg.parent === c) sg.parent = r1;
          for (const n of notes) if (n.parent === c) n.parent = r1;
          subs.set(r1.id, r1); comp.nr = 1;
        }
        const r = { id: `${comp.id}#r${++comp.nr}`, title: '', parent: comp, region: true, cls: null, style: null, ln };
        subs.set(r.id, r); stack.push(r);
        continue;
      }
      if ((m = t.match(new RegExp(String.raw`^state\s+(?:"([^"]*)"\s+as\s+(${SID})|(${SID}))\s*(?:<<(fork|join|choice)>>|\[\[(fork|join|choice)\]\])?\s*(\{)?\s*(\})?$`, 'iu')))) {
        const id = m[2] || m[3], kind = (m[4] || m[5] || '').toLowerCase();
        if (m[6]) {
          if (kind) fail(`A ${kind} cannot hold other states`, ln);
          opened(id, m[1], ln);
          if (m[7]) stack.pop();
          continue;
        }
        const s = state(id, ln);
        if (!s) continue;
        if (m[1] != null) s.label = m[1];
        if (kind) { s.kind = kind; s.label = ''; }
        continue;
      }
      if (/^state\b/i.test(t) && !/^state\s*-->/i.test(t) && !/^state\s*:/i.test(t)) fail('Write a state as: state Name, state "Text" as Name, state Name { … } or state Name <<fork>>', ln);
      if ((m = t.match(new RegExp(String.raw`^note\s+(left|right)\s+of\s+(${SID})\s*(?::\s*(.*))?$`, 'iu')))) {
        let text = m[3];
        if (text == null) {   // multi-line, up to "end note"
          const body = [];
          for (ln++; ln < lines.length && !/^\s*end\s+note\s*$/i.test(lines[ln]); ln++) body.push(lines[ln].trim());
          if (ln >= lines.length) fail('The note is missing its "end note"', ln - body.length - 1);
          text = body.join('<br>');
        }
        notes.push({ to: m[2], side: m[1].toLowerCase() === 'left' ? -1 : 1, text, parent: top(), ln });
        continue;
      }
      if ((m = t.match(/^note\s+"([^"]*)"\s+as\s+(\S+)$/i))) { notes.push({ to: null, text: m[1], parent: top(), ln, id: m[2] }); continue; }
      if (/^note\b/i.test(t)) fail('Write a note as: note right of State : text (or left of; or several lines ending with "end note")', ln);
      if ((m = t.match(/^classDef\s+(\S+)\s+(.+)$/i))) { for (const c of m[1].split(',')) classDefs.set(c.trim(), cssOf(m[2])); continue; }
      if ((m = t.match(/^class\s+(\S+(?:\s*,\s*\S+)*)\s+([\w-]+)$/i))) { for (const id of m[1].split(',')) { const s = state(id.trim(), ln); if (s) s.classes.push(m[2]); else styles.push([id.trim(), null, ln, m[2]]); } continue; }
      if ((m = t.match(/^style\s+(\S+)\s+(.+)$/i))) { styles.push([m[1], m[2], ln]); continue; }
      if ((m = t.match(S_TRANS))) {
        const a = endpoint(m[1], ln, true), b = endpoint(m[2], ln, false);
        edges.push({ from: a, to: b, len: 1, label: m[3] ?? null, type: 'normal', start: '', end: 'fa', style: null, ln });
        continue;
      }
      if ((m = t.match(new RegExp(String.raw`^(${SID})\s*:\s*(.*)$`, 'u')))) { const s = state(m[1], ln); if (s) s.desc.push(m[2]); else subs.get(m[1]).title = m[2]; continue; }
      if ((m = t.match(new RegExp(String.raw`^(${SID})(?::::([\w-]+))?$`, 'u')))) { const s = state(m[1], ln); if (s && m[2]) s.classes.push(m[2]); continue; }
      fail(`Cannot read "${t.length > 40 ? t.slice(0, 40) + '…' : t}"`, ln);
    }
    if (stack.length) { const c = stack.find(x => !x.region); fail(`Composite state "${c.id}" is missing its "}"`, c.ln); }
    if (!states.size && !subs.size) fail('Add a state or a transition, e.g. [*] --> Still', hi);
    for (const [id, spec, ln, cls] of styles) {
      const sg = subs.get(id);
      if (sg) { if (spec) sg.style = cssOf(spec); else if (classDefs.get(cls)) sg.style = classDefs.get(cls); continue; }
      const s = state(id, ln);
      if (s) s.style.push(spec);
    }
    for (const e of edges) for (const id of [e.from, e.to]) if (!states.has(id) && !subs.has(id)) fail(`Unknown state "${id}"`, e.ln);
    // Nodes.
    const dirOf = sg => { for (let c = sg; c; c = c.parent) if (c.dir) return c.dir; return dir; };
    const defStyle = classDefs.get('default');
    const nodes = [];
    for (const s of states.values()) {
      if (s.label === s.id && s.desc.length) s.label = s.desc.shift();   // "A : text" names the state; more of them describe it
      const css = { shape: [], text: [] };
      for (const d of [s.kind === 'state' ? defStyle : null, ...s.classes.map(k => classDefs.get(k))]) if (d) { css.shape.push(...d.shape); css.text.push(...d.text); }
      for (const st of s.style) { const d = cssOf(st); css.shape.push(...d.shape); css.text.push(...d.text); }
      const sst = css.shape.join(';'), tst = css.text.join(';'), sa = sst ? ` style="${sst}"` : '';
      const n = { id: s.id, parent: s.parent, shape: 'rect', cls: 'mm-node mm-state' };
      if (s.kind === 'start') Object.assign(n, { w: 16, h: 16, shape: 'circle', draw: (x, y) => `<circle class="mm-st-dot"${sa} cx="${r1(x)}" cy="${r1(y)}" r="7"/>` });
      else if (s.kind === 'end') Object.assign(n, { w: 18, h: 18, shape: 'circle', draw: (x, y) => `<circle class="mm-st-ring"${sa} cx="${r1(x)}" cy="${r1(y)}" r="8"/><circle class="mm-st-dot"${sa} cx="${r1(x)}" cy="${r1(y)}" r="4.5"/>` });
      else if (s.kind === 'fork' || s.kind === 'join') {
        const lr = /LR|RL/.test(dirOf(s.parent)), w = lr ? 8 : 72, h = lr ? 72 : 8;
        Object.assign(n, { w, h, draw: (x, y) => `<rect class="mm-st-dot"${sa} x="${r1(x - w / 2)}" y="${r1(y - h / 2)}" width="${w}" height="${h}" rx="2"/>` });
      } else if (s.kind === 'choice') Object.assign(n, { w: 28, h: 28, shape: 'diamond', draw: (x, y) => shapeSvg('diamond', x, y, 28, 28, sst) });
      else {
        const nm = wrap(labelLines(s.label), 220), tw = textW(nm), nh = nm.length * LH;
        const ds = s.desc.length ? wrap(s.desc.flatMap(labelLines), 260) : null, dw = ds ? textW(ds) : 0, dh = ds ? ds.length * LH : 0;
        const w = Math.max(tw, dw) + 30, h = ds ? nh + dh + 26 : nh + 18;
        Object.assign(n, { w: Math.max(w, 50), h, draw: (x, y) => {
          const W = Math.max(w, 50), x0 = x - W / 2, y0 = y - h / 2;
          let g = `<rect class="mm-shape"${sa} x="${r1(x0)}" y="${r1(y0)}" width="${r1(W)}" height="${r1(h)}" rx="8"/>`;
          if (!ds) return g + txt(x, y, nm, 'mm-label', 'middle', tst);
          g += txt(x, y0 + 7 + nh / 2, nm, 'mm-label', 'middle', tst);
          g += `<path class="mm-shape-line"${sa} d="M${r1(x0)},${r1(y0 + nh + 12)}H${r1(x0 + W)}"/>`;
          return g + txt(x, y0 + nh + 19 + dh / 2, ds, 'mm-label', 'middle', tst);
        } });
      }
      nodes.push(n);
    }
    notes.forEach((nt, i) => {
      const ls = wrap(labelLines(nt.text), 220), w = Math.max(textW(ls) + 20, 50), h = ls.length * LH + 14;
      const onSub = nt.to && subs.has(nt.to);
      if (nt.to && !onSub && !states.has(nt.to)) fail(`Unknown state "${nt.to}"`, nt.ln);
      nodes.push({ id: nt.id || `\u0002note${i}`, w, h, shape: 'rect', parent: onSub ? subs.get(nt.to).parent : nt.to ? states.get(nt.to).parent : nt.parent, cls: 'mm-snote',
        attach: nt.to ? { to: nt.to, side: nt.side } : null,
        draw: (x, y) => `<rect class="mm-note" x="${r1(x - w / 2)}" y="${r1(y - h / 2)}" width="${r1(w)}" height="${r1(h)}" rx="3"/>${txt(x, y, ls, 'mm-note-text')}` });
    });
    const depth = c => (c.parent ? depth(c.parent) + 1 : 0);
    return graph({ kind: 'state', title, dir, nodes, edges, subs: [...subs.values()].sort((a, b) => depth(a) - depth(b)), markers: FLOW_MARKERS });
  }

  /* =====================================================================
     Class diagram
     ===================================================================== */
  const CID = String.raw`(?:\x60[^\x60]+\x60|[\p{L}\p{N}_]+(?:[-.](?![-.])[\p{L}\p{N}_]+)*)(?:~[^~\s]*(?:~[^~\s]*~)?[^~\s]*~)?`;
  const C_REL = new RegExp(String.raw`^(${CID})\s*(?:"([^"]*)"\s*)?(<\||\*|o|<|\(\))?(--|\.\.)(\|>|\*|o|>|\(\))?\s*(?:"([^"]*)"\s*)?(${CID})\s*(?::\s*(.*))?$`, 'u');
  // List~int~ → List<int>: a ~ before a word character opens, any other closes.
  const generic = s => s.replace(/~(?=[\p{L}\p{N}_~])|~/gu, (m, i) => (/[\p{L}\p{N}_]/u.test(s[i + 1] || '') ? '<' : '>'));
  const CLASS_MARKERS = {
    ext: { cut: 0, def: `<marker id="${P}-ext" viewBox="0 0 20 20" refX="19" refY="10" markerWidth="20" markerHeight="20" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path class="mm-head-hollow" d="M1,2L19,10L1,18z"/></marker>` },
    comp: { cut: 0, def: `<marker id="${P}-comp" viewBox="0 0 24 14" refX="23" refY="7" markerWidth="24" markerHeight="14" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path class="mm-head" d="M1,7L12,1.5L23,7L12,12.5z"/></marker>` },
    aggr: { cut: 0, def: `<marker id="${P}-aggr" viewBox="0 0 24 14" refX="23" refY="7" markerWidth="24" markerHeight="14" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path class="mm-head-hollow" d="M1,7L12,1.5L23,7L12,12.5z"/></marker>` },
    assoc: { cut: 0, def: `<marker id="${P}-assoc" viewBox="0 0 14 14" refX="13" refY="7" markerWidth="14" markerHeight="14" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path class="mm-head-open" d="M1,1L13,7L1,13"/></marker>` },
    lolli: { cut: 0, def: `<marker id="${P}-lolli" viewBox="0 0 16 16" refX="15" refY="8" markerWidth="16" markerHeight="16" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><circle class="mm-head-hollow" cx="8" cy="8" r="6.5"/></marker>` },
  };
  const C_END = { '<|': 'ext', '|>': 'ext', '*': 'comp', o: 'aggr', '<': 'assoc', '>': 'assoc', '()': 'lolli' };
  function classDiagram(lines, hi, title) {
    const head = lines[hi].trim().match(/^classDiagram(?:-v2)?\s*(.*)$/i);
    if (head && head[1].trim()) fail(`Unexpected "${head[1].trim()}" after classDiagram`, hi);
    let dir = 'TB';
    const classes = new Map(), edges = [], notes = [], classDefs = new Map(), styles = [], spaces = [], stack = [];
    const cname = raw => { const m = raw.match(/^(?:\x60([^\x60]+)\x60|([^~]+))(?:~(.*)~)?$/u); return { id: (m[1] ?? m[2]), generic: m[3] != null ? generic('~' + m[3] + '~') : '' }; };
    const cls = (raw, ln) => {
      const { id, generic: g } = cname(raw);
      let c = classes.get(id);
      if (!c) { c = { id, label: id, generic: '', ann: [], attrs: [], methods: [], classes: [], style: [], parent: stack.length ? stack[stack.length - 1] : null, ln }; classes.set(id, c); }
      if (g) c.generic = g;
      return c;
    };
    const member = (c, raw) => {
      let t = raw.trim();
      if (!t) return;
      const am = t.match(/^<<\s*(.+?)\s*>>$/);
      if (am) { c.ann.push(am[1]); return; }
      let k = '';
      if (/[$*]$/.test(t)) { k = t.endsWith('$') ? 'mm-static' : 'mm-abstract'; t = t.slice(0, -1).trim(); }
      const vis = t[0] === '~' ? '~' : '';    // package visibility, not the start of a generic
      (t.includes('(') ? c.methods : c.attrs).push({ text: vis + generic(t.slice(vis.length)), k });
    };
    for (let ln = hi + 1; ln < lines.length; ln++) {
      const t = lines[ln].trim();
      if (!t || t.startsWith('%%')) continue;
      let m;
      if (/^accDescr\s*\{/.test(t)) { while (ln < lines.length && !lines[ln].includes('}')) ln++; continue; }
      if (/^(accTitle|accDescr|callback)\b/.test(t)) continue;
      if ((m = t.match(/^direction\s+(\S+)$/i))) { const d = DIRS[m[1].toUpperCase()]; if (!d) fail(`Unknown direction "${m[1]}". Use TB, BT, LR or RL.`, ln); dir = d; continue; }
      if ((m = t.match(/^namespace\s+(\S+)\s*\{\s*(\})?$/i))) {
        const ns = { id: 'ns:' + m[1] + ':' + spaces.length, title: m[1], parent: stack.length ? stack[stack.length - 1] : null, style: null, ln };
        spaces.push(ns); if (!m[2]) stack.push(ns);
        continue;
      }
      if (t === '}') { if (!stack.length) fail('"}" without an open namespace or class', ln); stack.pop(); continue; }
      if ((m = t.match(new RegExp(String.raw`^class\s+(${CID})\s*(?:\["([^"]*)"\])?\s*(?::::([\w-]+))?\s*(?:<<\s*(.+?)\s*>>)?\s*(\{)?\s*(.*)$`, 'u')))) {
        const c = cls(m[1], ln);
        if (m[2] != null) c.label = m[2];
        if (m[3]) c.classes.push(m[3]);
        if (m[4]) c.ann.push(m[4]);
        if (m[5]) {   // a body, up to "}" (possibly on this line)
          let rest = m[6], done = false;
          for (;;) {
            const e = rest.indexOf('}');
            if (e >= 0) { member(c, rest.slice(0, e)); if (rest.slice(e + 1).trim()) fail(`Unexpected "${rest.slice(e + 1).trim()}" after "}"`, ln); done = true; break; }
            member(c, rest);
            if (++ln >= lines.length) break;
            rest = lines[ln].trim();
            if (rest.startsWith('%%')) rest = '';
          }
          if (!done) fail(`Class "${c.id}" is missing its "}"`, c.ln);
        } else if (m[6]) fail(`Unexpected "${m[6]}" after the class name`, ln);
        continue;
      }
      if ((m = t.match(new RegExp(String.raw`^<<\s*(.+?)\s*>>\s*(${CID})$`, 'u')))) { cls(m[2], ln).ann.push(m[1]); continue; }
      if ((m = t.match(new RegExp(String.raw`^note\s+for\s+(${CID})\s+"([^"]*)"$`, 'u')))) { notes.push({ to: cname(m[1]).id, text: m[2], ln }); continue; }
      if ((m = t.match(/^note\s+"([^"]*)"$/))) { notes.push({ to: null, text: m[1], ln, parent: stack.length ? stack[stack.length - 1] : null }); continue; }
      if (/^note\b/i.test(t)) fail('Write a note as: note "text" or note for ClassName "text"', ln);
      if ((m = t.match(/^classDef\s+(\S+)\s+(.+)$/i))) { for (const c of m[1].split(',')) classDefs.set(c.trim(), cssOf(m[2])); continue; }
      if ((m = t.match(/^cssClass\s+"([^"]+)"\s+([\w-]+)$/i))) { for (const id of m[1].split(',')) cls(id.trim(), ln).classes.push(m[2]); continue; }
      if ((m = t.match(/^style\s+(\S+)\s+(.+)$/i))) { styles.push([m[1], m[2], ln]); continue; }
      if ((m = t.match(new RegExp(String.raw`^(click\s+(${CID})\s+href|link\s+(${CID}))\s+"([^"]+)"(?:\s+"([^"]*)")?(?:\s+_\w+)?$`, 'u')))) {
        const c = cls(m[2] || m[3], ln); c.href = m[4]; c.tip = m[5] || ''; continue;
      }
      if (/^(click|link)\b/.test(t)) continue;   // callbacks are never run
      if ((m = t.match(C_REL))) {
        const a = cls(m[1], ln), b = cls(m[7], ln);
        edges.push({ from: a.id, to: b.id, len: 1, label: m[8] ?? null, type: m[4] === '..' ? 'dotted' : 'normal', start: C_END[m[3]] || '', end: C_END[m[5]] || '', sl: m[2] ?? null, el: m[6] ?? null, style: null, ln });
        continue;
      }
      if ((m = t.match(new RegExp(String.raw`^(${CID})\s*:\s*(.*)$`, 'u')))) { member(cls(m[1], ln), m[2]); continue; }
      if ((m = t.match(new RegExp(String.raw`^(${CID})$`, 'u')))) { cls(m[1], ln); continue; }
      fail(`Cannot read "${t.length > 40 ? t.slice(0, 40) + '…' : t}"`, ln);
    }
    if (stack.length) fail(`Namespace "${stack[stack.length - 1].title}" is missing its "}"`, stack[stack.length - 1].ln);
    if (!classes.size && !notes.length) fail('Add a class or a relation, e.g. Animal <|-- Duck', hi);
    for (const [id, spec, ln] of styles) cls(id, ln).style.push(spec);
    const defStyle = classDefs.get('default');
    const nodes = [];
    for (const c of classes.values()) {
      const css = { shape: [], text: [] };
      for (const d of [defStyle, ...c.classes.map(k => classDefs.get(k))]) if (d) { css.shape.push(...d.shape); css.text.push(...d.text); }
      for (const st of c.style) { const d = cssOf(st); css.shape.push(...d.shape); css.text.push(...d.text); }
      const sst = css.shape.join(';'), tst = css.text.join(';'), sa = sst ? ` style="${sst}"` : '', ta = tst ? ` style="${tst}"` : '';
      const anns = c.ann.map(a => `«${a}»`), name = c.label + c.generic;
      const abstract = c.ann.some(a => /^abstract$/i.test(a));
      const nameW = measure(name, 600), annW = Math.max(0, ...anns.map(a => measure(a, 400, 12)));
      const memW = Math.max(0, ...[...c.attrs, ...c.methods].map(x => measure(x.text)));
      const w = Math.max(nameW, annW, memW) + 24, h0 = anns.length * 16 + LH + 12;
      const hA = c.attrs.length ? c.attrs.length * LH + 10 : 12, hM = c.methods.length ? c.methods.length * LH + 10 : 12;
      const h = h0 + hA + hM;
      const rows = (list, x, y) => list.map((it, i) => `<text class="mm-cls-member${it.k ? ' ' + it.k : ''}" x="${r1(x)}" y="${r1(y + i * LH + LH / 2)}" dy=".35em"${ta}>${esc(it.text)}</text>`).join('');
      nodes.push({ id: c.id, w, h, shape: 'rect', parent: c.parent, href: c.href, tip: c.tip, cls: 'mm-node mm-class',
        draw: (x, y) => {
          const x0 = x - w / 2, y0 = y - h / 2;
          let g = `<rect class="mm-shape"${sa} x="${r1(x0)}" y="${r1(y0)}" width="${r1(w)}" height="${r1(h)}" rx="3"/>`;
          anns.forEach((a, i) => { g += `<text class="mm-cls-ann" x="${r1(x)}" y="${r1(y0 + 8 + i * 16 + 8)}" dy=".35em" text-anchor="middle">${esc(a)}</text>`; });
          g += `<text class="mm-cls-name${abstract ? ' mm-abstract' : ''}" x="${r1(x)}" y="${r1(y0 + 6 + anns.length * 16 + LH / 2)}" dy=".35em" text-anchor="middle"${ta}>${esc(name)}</text>`;
          g += `<path class="mm-shape-line"${sa} d="M${r1(x0)},${r1(y0 + h0)}H${r1(x0 + w)}M${r1(x0)},${r1(y0 + h0 + hA)}H${r1(x0 + w)}"/>`;
          return g + rows(c.attrs, x0 + 12, y0 + h0 + 5) + rows(c.methods, x0 + 12, y0 + h0 + hA + 5);
        } });
    }
    notes.forEach((nt, i) => {
      const ls = wrap(nt.text.split(/\\n|<br\s*\/?>/i).flatMap(labelLines), 240), w = Math.max(textW(ls) + 20, 50), h = ls.length * LH + 14;
      if (nt.to && !classes.has(nt.to)) fail(`Unknown class "${nt.to}"`, nt.ln);
      nodes.push({ id: `\u0002note${i}`, w, h, shape: 'rect', parent: nt.to ? classes.get(nt.to).parent : nt.parent, cls: 'mm-snote',
        attach: nt.to ? { to: nt.to, side: 1 } : null,
        draw: (x, y) => `<rect class="mm-note" x="${r1(x - w / 2)}" y="${r1(y - h / 2)}" width="${r1(w)}" height="${r1(h)}" rx="3"/>${txt(x, y, ls, 'mm-note-text')}` });
    });
    const subs = spaces.map(ns => ({ ...ns }));
    const sOf = new Map(spaces.map((ns, i) => [ns, subs[i]]));
    for (const sg of subs) sg.parent = sg.parent ? sOf.get(sg.parent) : null;
    for (const n of nodes) n.parent = n.parent ? sOf.get(n.parent) : null;
    return graph({ kind: 'class', title, dir, nodes, edges, subs, markers: CLASS_MARKERS, rankSep: 60, portGap: 28 });
  }

  /* =====================================================================
     Entity relationship diagram
     ===================================================================== */
  const ER_ENT = String.raw`(?:"[^"]+"|[\p{L}\p{N}_]+(?:-[\p{L}\p{N}_]+)*)`;
  const ENT_ALIAS = String.raw`(${ER_ENT})(?:\[\s*(?:"([^"]*)"|([^\]"]*?))\s*\])?(?::::([\w-]+))?`;
  const ER_REL = new RegExp(String.raw`^${ENT_ALIAS}\s*(\|o|\|\||\}o|\}\|)(--|\.\.|\.-|-\.)(o\||\|\||o\{|\|\{)\s*${ENT_ALIAS}\s*(?::\s*(.*))?$`, 'u');
  const ER_WORD = String.raw`one or zero|zero or one|one or more|one or many|many\(1\)|1\+|zero or more|zero or many|many\(0\)|0\+|only one|1`;
  const ER_WORDS = new RegExp(String.raw`^${ENT_ALIAS}\s+(${ER_WORD})\s+(optionally to|to)\s+(${ER_WORD})\s+${ENT_ALIAS}\s*(?::\s*(.*))?$`, 'iu');
  const ER_CARD = { '|o': 'zo', 'o|': 'zo', '||': 'one', '}o': 'zm', 'o{': 'zm', '}|': 'om', '|{': 'om' };
  const erWord = w => { w = w.toLowerCase(); return /^(one or zero|zero or one)$/.test(w) ? 'zo' : /^(one or more|one or many|many\(1\)|1\+)$/.test(w) ? 'om' : /^(zero or more|zero or many|many\(0\)|0\+)$/.test(w) ? 'zm' : 'one'; };
  const crow = (id, body) => `<marker id="${P}-${id}" viewBox="0 0 26 20" refX="26" refY="10" markerWidth="26" markerHeight="20" markerUnits="userSpaceOnUse" orient="auto-start-reverse">${body}</marker>`;
  const ER_MARKERS = {
    one: { cut: 0, def: crow('one', '<path class="mm-crow" d="M15,3V17M20,3V17"/>') },
    zo: { cut: 0, def: crow('zo', '<path class="mm-crow" d="M20,3V17"/><circle class="mm-crow" cx="9" cy="10" r="4.5"/>') },
    om: { cut: 0, def: crow('om', '<path class="mm-crow" d="M13,10L26,3M13,10L26,10M13,10L26,17M9,3V17"/>') },
    zm: { cut: 0, def: crow('zm', '<path class="mm-crow" d="M15,10L26,3M15,10L26,10M15,10L26,17"/><circle class="mm-crow" cx="8.5" cy="10" r="4.5"/>') },
  };
  function erDiagram(lines, hi, title) {
    const head = lines[hi].trim().match(/^erDiagram\s*(.*)$/i);
    if (head && head[1].trim()) fail(`Unexpected "${head[1].trim()}" after erDiagram`, hi);
    let dir = 'TB';
    const ents = new Map(), edges = [], classDefs = new Map(), styles = [];
    const ent = (raw, al1, al2, cls, ln) => {
      const id = raw.replace(/^"(.*)"$/, '$1');
      let e = ents.get(id);
      if (!e) { e = { id, label: id, attrs: [], classes: [], style: [], ln }; ents.set(id, e); }
      const al = al1 ?? al2;
      if (al != null && al !== '') e.label = al;
      if (cls) e.classes.push(cls);
      return e;
    };
    const unq = s => (s ?? '').trim().replace(/^"(.*)"$/, '$1');
    for (let ln = hi + 1; ln < lines.length; ln++) {
      const t = lines[ln].trim();
      if (!t || t.startsWith('%%')) continue;
      let m;
      if (/^accDescr\s*\{/.test(t)) { while (ln < lines.length && !lines[ln].includes('}')) ln++; continue; }
      if (/^(accTitle|accDescr)\b/.test(t)) continue;
      if ((m = t.match(/^direction\s+(\S+)$/i))) { const d = DIRS[m[1].toUpperCase()]; if (!d) fail(`Unknown direction "${m[1]}". Use TB, BT, LR or RL.`, ln); dir = d; continue; }
      if ((m = t.match(/^classDef\s+(\S+)\s+(.+)$/i))) { for (const c of m[1].split(',')) classDefs.set(c.trim(), cssOf(m[2])); continue; }
      if ((m = t.match(/^class\s+(\S+(?:\s*,\s*\S+)*)\s+([\w-]+)$/i))) { for (const id of m[1].split(',')) ent(id.trim(), null, null, m[2], ln); continue; }
      if ((m = t.match(/^style\s+(\S+)\s+(.+)$/i))) { styles.push([m[1], m[2], ln]); continue; }
      if ((m = t.match(ER_REL))) {
        const a = ent(m[1], m[2], m[3], m[4], ln), b = ent(m[8], m[9], m[10], m[11], ln);
        edges.push({ from: a.id, to: b.id, len: 1, label: unq(m[12]), type: m[6] === '--' ? 'normal' : 'dotted', start: ER_CARD[m[5]], end: ER_CARD[m[7]], style: null, ln });
        continue;
      }
      if ((m = t.match(ER_WORDS))) {
        const a = ent(m[1], m[2], m[3], m[4], ln), b = ent(m[8], m[9], m[10], m[11], ln);
        edges.push({ from: a.id, to: b.id, len: 1, label: unq(m[12]), type: /^optionally/i.test(m[6]) ? 'dotted' : 'normal', start: erWord(m[5]), end: erWord(m[7]), style: null, ln });
        continue;
      }
      if ((m = t.match(new RegExp(String.raw`^${ENT_ALIAS}\s*(\{)?\s*(\})?$`, 'u')))) {
        const e = ent(m[1], m[2], m[3], m[4], ln);
        if (!m[5] || m[6]) continue;
        for (ln++; ; ln++) {   // attributes, up to "}"
          if (ln >= lines.length) fail(`Entity "${e.id}" is missing its "}"`, e.ln);
          const a = lines[ln].trim();
          if (!a || a.startsWith('%%')) continue;
          if (a === '}') break;
          const am = a.match(/^([\p{L}_*][\w()[\]<>,.*-]*?)\s+([\p{L}\p{N}_*][\w*()-]*)\s*((?:PK|FK|UK)(?:\s*,\s*(?:PK|FK|UK))*)?\s*(?:"([^"]*)")?$/u);
          if (!am) fail(`Write an attribute as: type name [PK, FK, UK] ["comment"], not "${a.length > 40 ? a.slice(0, 40) + '…' : a}"`, ln);
          e.attrs.push({ type: am[1], name: am[2], keys: (am[3] || '').replace(/\s+/g, ''), cmt: am[4] ?? '' });
        }
        continue;
      }
      if (/\|o|\|\||\}o|\}\||o\||o\{|\|\{/.test(t)) fail('Write a relationship as: A ||--o{ B : label (ends |o, ||, }o, }| and o|, ||, o{, |{)', ln);
      fail(`Cannot read "${t.length > 40 ? t.slice(0, 40) + '…' : t}"`, ln);
    }
    if (!ents.size) fail('Add an entity or a relationship, e.g. CUSTOMER ||--o{ ORDER : places', hi);
    for (const [id, spec, ln] of styles) ent(id, null, null, null, ln).style.push(spec);
    const defStyle = classDefs.get('default');
    const nodes = [];
    for (const e of ents.values()) {
      const css = { shape: [], text: [] };
      for (const d of [defStyle, ...e.classes.map(k => classDefs.get(k))]) if (d) { css.shape.push(...d.shape); css.text.push(...d.text); }
      for (const st of e.style) { const d = cssOf(st); css.shape.push(...d.shape); css.text.push(...d.text); }
      const sst = css.shape.join(';'), tst = css.text.join(';'), sa = sst ? ` style="${sst}"` : '', ta = tst ? ` style="${tst}"` : '';
      const nameW = measure(e.label, 600), RH = LH + 8, PADX = 10;
      // Columns: type, name, keys, comment (only those used).
      const cols = [['type', 'mm-er-type'], ['name', ''], ['keys', 'mm-er-key'], ['cmt', 'mm-er-cmt']].filter(([k]) => e.attrs.some(a => a[k]));
      const cw = cols.map(([k, c]) => Math.max(...e.attrs.map(a => measure(a[k] || '', c === 'mm-er-key' ? 600 : 400))) + 2 * PADX);
      const tableW = cw.reduce((s, x) => s + x, 0);
      const w = Math.max(nameW + 32, tableW, 100), headH = e.attrs.length ? LH + 14 : LH + 30, h = headH + e.attrs.length * RH;
      if (tableW && tableW < w) { const k = w / tableW; for (let i = 0; i < cw.length; i++) cw[i] *= k; }
      nodes.push({ id: e.id, w, h, shape: 'rect', parent: null, cls: 'mm-node mm-entity', draw: (x, y) => {
        const x0 = x - w / 2, y0 = y - h / 2;
        let g = `<rect class="mm-shape"${sa} x="${r1(x0)}" y="${r1(y0)}" width="${r1(w)}" height="${r1(h)}" rx="3"/>`;
        if (e.attrs.length) g += `<rect class="mm-er-head"${sa} x="${r1(x0 + 0.7)}" y="${r1(y0 + 0.7)}" width="${r1(w - 1.4)}" height="${r1(headH - 0.7)}" rx="2.5"/>`;
        g += `<text class="mm-cls-name" x="${r1(x)}" y="${r1(y0 + headH / 2)}" dy=".35em" text-anchor="middle"${ta}>${esc(e.label)}</text>`;
        e.attrs.forEach((a, i) => {
          const ry = y0 + headH + i * RH;
          if (i % 2) g += `<rect class="mm-er-row" x="${r1(x0 + 0.7)}" y="${r1(ry)}" width="${r1(w - 1.4)}" height="${r1(RH)}"/>`;
          let cx = x0;
          cols.forEach(([k, c], j) => {
            if (a[k]) g += `<text class="mm-cls-member${c ? ' ' + c : ''}" x="${r1(cx + PADX)}" y="${r1(ry + RH / 2)}" dy=".35em"${ta}>${esc(a[k])}</text>`;
            cx += cw[j];
          });
        });
        g += `<path class="mm-shape-line"${sa} d="M${r1(x0)},${r1(y0 + headH)}H${r1(x0 + w)}`;
        let cx = x0;
        for (let j = 0; j + 1 < cols.length; j++) { cx += cw[j]; g += `M${r1(cx)},${r1(y0 + headH)}V${r1(y0 + h)}`; }
        return g + '"/>' + `<rect class="mm-shape" style="fill:none${sst ? ';' + sst.replace(/fill:[^;]*;?/g, '') : ''}" x="${r1(x0)}" y="${r1(y0)}" width="${r1(w)}" height="${r1(h)}" rx="3"/>`;
      } });
    }
    return graph({ kind: 'er', title, dir, nodes, edges, subs: [], markers: ER_MARKERS, rankSep: 76, portGap: 36 });
  }

  /* =====================================================================
     Sequence diagram
     ===================================================================== */
  const NAME = String.raw`[^\s:;,+<>()"\-]+(?:(?:-(?![-x)>])|[ \t]+)[^\s:;,+<>()"\-]+)*`;   // spaces allowed inside, as in Mermaid
  const MSG_RE = new RegExp(String.raw`^(${NAME})\s*(<<-->>|<<->>|-->>|->>|--x|-x|--\)|-\)|-->|->)\s*([+-]?)\s*(${NAME})\s*(?::\s*(.*))?$`, 'u');
  const ARROWS = {
    '->': ['solid', '', ''], '-->': ['dotted', '', ''], '->>': ['solid', 'a', ''], '-->>': ['dotted', 'a', ''],
    '-x': ['solid', 'x', ''], '--x': ['dotted', 'x', ''], '-)': ['solid', 'o', ''], '--)': ['dotted', 'o', ''],
    '<<->>': ['solid', 'a', 'a'], '<<-->>': ['dotted', 'a', 'a'],
  };
  function parseBox(s) {
    s = s.trim();
    let m = s.match(/^((?:rgba?|hsla?)\([^)]*\)|#[0-9a-f]{3,8}\b)\s*(.*)$/i);
    if (m) return { color: safeColor(m[1]), title: m[2] };
    const w = s.split(/\s+/)[0];
    if (w && /^[a-z]+$/i.test(w) && safeColor(w)) return { color: w.toLowerCase() === 'transparent' ? null : w, title: s.slice(w.length).trim() };
    return { color: null, title: s };
  }
  const SEQ_TYPES = new Set(['boundary', 'control', 'entity', 'database', 'collections', 'queue']);
  const SEQ_FIG = new Set(['actor', 'boundary', 'control', 'entity', 'database']);   // drawn as a symbol over the name
  function sequence(lines, hi, fmTitle) {
    const parts = [], byId = new Map(), ev = [], boxes = [], stack = [];
    let title = fmTitle;
    const head = lines[hi].trim().match(/^sequenceDiagram\s*;?\s*(.*)$/i);
    if (head && head[1].trim()) fail(`Unexpected "${head[1].trim()}" after sequenceDiagram`, hi);
    const part = (id, ln) => {
      let p = byId.get(id);
      if (!p) {
        p = { id, label: id, type: 'participant', idx: parts.length, ln };
        byId.set(id, p); parts.push(p);
        const bx = stack.find(s => s.type === 'box');
        if (bx) bx.b.parts.push(p);
      }
      return p;
    };
    const addLinks = (p, list) => {
      for (const [name, url] of list) { const u = MD.safeUrl(String(url)); if (u !== '#') (p.links ||= []).push({ name: String(name), url: u }); }
    };
    for (let ln = hi + 1; ln < lines.length; ln++) {
      const t = lines[ln].trim();
      if (!t || t.startsWith('%%')) continue;
      let m;
      if ((m = t.match(/^(create\s+)?(participant|actor)\s+(.+)$/i))) {
        // participant X@{ "type": "database" } (boundary, control, entity, database, collections, queue)
        const cfg = (m[3].match(/@\{([^}]*)\}/) || [])[1] || '', ty = (cfg.match(/["']?type["']?\s*:\s*["']?(\w+)/i) || [])[1];
        const rest = m[3].replace(/@\{[^}]*\}/, '').trim(), am = rest.match(/^(.+?)\s+as\s+(.+)$/i);
        const p = part(am ? am[1].trim() : rest, ln);
        p.type = m[2].toLowerCase() === 'actor' ? 'actor' : SEQ_TYPES.has((ty || '').toLowerCase()) ? ty.toLowerCase() : 'participant';
        if (am) p.label = am[2].trim();
        if (m[1]) {   // drawn where its creating message (the next one to or from it) is
          if (p.create != null) fail(`${p.id} is already created further up`, ln);
          if (ev.some(e => e.from === p || e.to === p || e.p === p || (e.ps && e.ps.includes(p)))) fail(`${p.id} is used before this "create" line`, ln);
          p.create = ln;
          ev.push({ k: 'create', p, ln });
        }
        continue;
      }
      if ((m = t.match(/^destroy\s+(.+)$/i))) { ev.push({ k: 'destroy', p: part(m[1], ln), ln }); continue; }
      if (/^(create|destroy)\b/i.test(t)) fail(`Write this as: ${/^c/i.test(t) ? 'create participant B' : 'destroy B'}`, ln);
      if ((m = t.match(/^box\b(.*)$/i))) {
        if (stack.length) fail('A box cannot be inside another box or block', ln);
        const b = { ...parseBox(m[1]), parts: [], ln };
        boxes.push(b); stack.push({ type: 'box', b, ln });
        continue;
      }
      if ((m = t.match(/^autonumber\b(.*)$/i))) {
        const a = m[1].trim();
        if (/^off$/i.test(a)) ev.push({ k: 'auto', v: null });
        else { const nn = a ? a.split(/\s+/).map(Number) : []; ev.push({ k: 'auto', v: { n: Number.isFinite(nn[0]) ? nn[0] : 1, step: nn[1] > 0 ? nn[1] : 1 } }); }
        continue;
      }
      if ((m = t.match(/^title\s*:?\s*(.*)$/i))) { title = m[1]; continue; }
      if ((m = t.match(/^(activate|deactivate)\s+(.+)$/i))) { ev.push({ k: m[1].toLowerCase(), p: part(m[2].trim(), ln), ln }); continue; }
      if ((m = t.match(/^note\s+(left of|right of|over)\s+([^:]+?)\s*:\s*(.*)$/i))) {
        const ps = m[2].split(',').map(s => part(s.trim(), ln));
        if (ps.length > 2) fail('A note can span at most two participants', ln);
        ev.push({ k: 'note', pos: m[1].toLowerCase().split(' ')[0], ps, text: m[3], ln });
        continue;
      }
      if (/^note\b/i.test(t)) fail('Write a note as: Note right of A: text (or left of, over A,B)', ln);
      if ((m = t.match(/^(loop|alt|opt|par|critical|break|rect)\b\s*(.*)$/i))) {
        const kind = m[1].toLowerCase();
        ev.push({ k: 'start', kind, label: kind === 'rect' ? '' : m[2], color: kind === 'rect' ? safeColor(m[2].trim()) : null, ln });
        stack.push({ type: 'block', kind, ln });
        continue;
      }
      if ((m = t.match(/^(else|and|option)\b\s*(.*)$/i))) {
        const top = stack[stack.length - 1];
        if (!top || top.type !== 'block') fail(`"${m[1]}" is only allowed inside alt, par or critical`, ln);
        ev.push({ k: 'sep', label: m[2], ln });
        continue;
      }
      if (/^end$/i.test(t)) {
        const top = stack.pop();
        if (!top) fail('"end" without an open block', ln);
        if (top.type === 'block') ev.push({ k: 'end', ln });
        continue;
      }
      // Links on a participant: a click on its box opens them (one: the link itself; several: a menu).
      if ((m = t.match(/^link\s+([^:]+?)\s*:\s*(.+?)\s*@\s*(\S+)\s*$/i))) { addLinks(part(m[1], ln), [[m[2], m[3]]]); continue; }
      if ((m = t.match(/^links\s+([^:]+?)\s*:\s*(\{.*\})\s*$/i))) {
        let o; try { o = JSON.parse(m[2]); } catch { fail('Write links as JSON: links A: {"Name": "https://…"}', ln); }
        addLinks(part(m[1], ln), Object.entries(o || {}));
        continue;
      }
      if (/^links?\b/i.test(t)) fail('Write a link as: link A: Name @ https://…', ln);
      if (/^(properties|details|accTitle|accDescr)\b/i.test(t)) continue;
      if ((m = t.match(MSG_RE))) {
        const [line, head2, tail] = ARROWS[m[2]];
        ev.push({ k: 'msg', from: part(m[1], ln), to: part(m[4], ln), line, head: head2, tail, act: m[3], text: m[5] || '', ln });
        continue;
      }
      fail(`Cannot read "${t.length > 40 ? t.slice(0, 40) + '…' : t}"`, ln);
    }
    if (stack.length) { const s = stack[stack.length - 1]; fail(`"${s.type === 'box' ? 'box' : s.kind}" is missing its "end"`, s.ln); }
    if (!parts.length) fail('Add a participant or a message, e.g. Alice->>Bob: Hello', hi);

    // Sizes and horizontal spacing.
    const n = parts.length;
    for (const p of parts) {
      p.lines = labelLines(p.label); p.tw = textW(p.lines);
      p.w = Math.max(96, p.tw + 28);
      p.h = SEQ_FIG.has(p.type) ? 54 + p.lines.length * LH : Math.max(40, p.lines.length * LH + 18) + (p.type === 'collections' ? 5 : 0);
    }
    const headH = Math.max(...parts.map(p => p.h));
    const gap = [];
    for (let i = 0; i + 1 < n; i++) gap[i] = (parts[i].w + parts[i + 1].w) / 2 + 36;
    const need = (i, j, d) => {
      const lo = Math.min(i, j), hi2 = Math.max(i, j);
      if (lo < 0 || lo === hi2 || hi2 >= n) return;
      let s = 0; for (let k = lo; k < hi2; k++) s += gap[k];
      if (s < d) for (let k = lo; k < hi2; k++) gap[k] += (d - s) / (hi2 - lo);
    };
    let auto = false;
    for (const e of ev) {
      if (e.k === 'auto') auto = !!e.v;
      if (e.k === 'msg') {
        e.lines = labelLines(e.text); e.tw = textW(e.lines);
        if (e.from === e.to) need(e.from.idx, e.from.idx + 1, e.tw + 56);
        else need(e.from.idx, e.to.idx, e.tw + 40 + (auto ? 20 : 0) + (e.from.create ? e.from.w / 2 : 0) + (e.to.create ? e.to.w / 2 : 0));
      } else if (e.k === 'note') {
        e.lines = labelLines(e.text); e.w = Math.max(textW(e.lines) + 20, 60); e.h = e.lines.length * LH + 14;
        const i = e.ps[0].idx;
        if (e.pos === 'right') need(i, i + 1, e.w + 30);
        else if (e.pos === 'left') need(i - 1, i, e.w + 30);
      } else if (e.k === 'start' || e.k === 'sep') e.lines = e.label ? labelLines(`[${e.label}]`) : [];
    }
    const X = [0];
    for (let i = 1; i < n; i++) X[i] = X[i - 1] + gap[i - 1];

    // Walk the events down the page.
    const L = { bg: '', life: '', bars: '', frames: '', msgs: '', notes: '', heads: '' };
    const acts = new Map(parts.map(p => [p, []])), open = [];
    let x0 = Infinity, x1 = -Infinity;
    const grow = (a, b) => { x0 = Math.min(x0, a); x1 = Math.max(x1, b); for (const o of open) { o.x0 = Math.min(o.x0, a); o.x1 = Math.max(o.x1, b); } };
    const edgeX = (p, left) => { const l = acts.get(p).length; if (!l) return X[p.idx]; const c = X[p.idx] + (l - 1) * 5; return left ? c - 5 : c + 5; };
    const mk = { a: 'sa', o: 'so', x: 'sx' };
    let y = headH + 22, lastY = y, counter = null;
    const blocks = [];
    for (const e of ev) {
      switch (e.k) {
        case 'auto': counter = e.v ? { ...e.v } : null; break;
        case 'msg': {
          for (const q of [e.from, e.to]) alive(q, e.ln, false);
          const th = e.lines.some(Boolean) ? e.lines.length * LH : 0, yb = y;
          // A participant being created gets its head box centred on this message.
          const cr = e.from.state === 'new' ? e.from : e.to.state === 'new' ? e.to : null;
          y += th + 8;
          if (cr) { y = Math.max(y, yb + cr.h / 2 + 6); cr.topY = y - cr.h / 2; cr.state = 'live'; }
          const cls = `mm-msg mm-${e.line}`, endM = e.head ? ` marker-end="url(#${P}-${mk[e.head]})"` : '', startM = e.tail ? ` marker-start="url(#${P}-${mk[e.tail]})"` : '';
          let xa;
          if (e.from === e.to) {
            const x = edgeX(e.from, false);
            xa = x;
            L.msgs += `<path class="${cls}" d="M${r1(x)},${r1(y)}h34v22h-32"${endM}/>`;
            if (th) L.msgs += txt(x + 8, y - 6 - th / 2, e.lines, 'mm-msg-text', 'start');
            grow(x, x + Math.max(44, e.tw + 12));
            lastY = y; y += 22;
          } else {
            const right = e.from.idx < e.to.idx;
            const half = cr && (SEQ_FIG.has(cr.type) ? 18 : cr.w / 2);
            xa = e.from === cr ? X[cr.idx] + (right ? half : -half) : edgeX(e.from, !right);
            const xb = e.to === cr ? X[cr.idx] + (right ? -half : half) : edgeX(e.to, right);
            L.msgs += `<path class="${cls}" d="M${r1(xa)},${r1(y)}H${r1(xb)}"${endM}${startM}/>`;
            if (th) L.msgs += txt((xa + xb) / 2 + (counter ? (right ? 8 : -8) : 0), y - 6 - th / 2, e.lines, 'mm-msg-text');
            grow(Math.min(xa, xb), Math.max(xa, xb));
            lastY = y;
          }
          if (counter) {
            L.msgs += `<g class="mm-num"><circle cx="${r1(xa)}" cy="${r1(y)}" r="9"/><text class="mm-num-text" x="${r1(xa)}" y="${r1(y)}" dy=".35em" text-anchor="middle">${esc(String(counter.n))}</text></g>`;
            counter.n += counter.step;
          }
          if (e.act === '+') acts.get(e.to).push({ y0: y });
          if (e.act === '-') {
            const s = acts.get(e.from);
            if (!s.length) fail(`${e.from.id} is not active, so it cannot be deactivated`, e.ln);
            const a = s.pop(); L.bars += bar(e.from, s.length, a.y0, y);
          }
          // A participant being destroyed ends its lifeline here, with a cross.
          for (const q of new Set([e.from, e.to])) if (q.state === 'dying') kill(q, y);
          y += 16;
          if (cr) y = Math.max(y, cr.topY + cr.h + 8);
          break;
        }
        case 'create': e.p.state = 'new'; break;
        case 'destroy': alive(e.p, e.ln, true); e.p.state = 'dying'; e.p.dieY = y; break;
        case 'activate': alive(e.p, e.ln, true); acts.get(e.p).push({ y0: lastY }); break;
        case 'deactivate': {
          alive(e.p, e.ln, true);
          const s = acts.get(e.p);
          if (!s.length) fail(`${e.p.id} is not active, so it cannot be deactivated`, e.ln);
          const a = s.pop(); L.bars += bar(e.p, s.length, a.y0, Math.max(lastY, a.y0 + 14));
          break;
        }
        case 'note': {
          for (const q of e.ps) alive(q, e.ln, true);
          y += 4;
          let nx, w = e.w;
          const p = e.ps[0];
          if (e.pos === 'right') nx = edgeX(p, false) + 8;
          else if (e.pos === 'left') nx = edgeX(p, true) - 8 - w;
          else if (e.ps.length === 2) {
            const a = Math.min(X[e.ps[0].idx], X[e.ps[1].idx]), b = Math.max(X[e.ps[0].idx], X[e.ps[1].idx]);
            w = Math.max(w, b - a + 50); nx = (a + b) / 2 - w / 2;
          } else nx = X[p.idx] - w / 2;
          L.notes += `<rect class="mm-note" x="${r1(nx)}" y="${r1(y)}" width="${r1(w)}" height="${r1(e.h)}" rx="3"/>${txt(nx + w / 2, y + e.h / 2, e.lines, 'mm-note-text')}`;
          grow(nx, nx + w);
          y += e.h + 10;
          break;
        }
        case 'start': {
          y += 8;
          const b = { kind: e.kind, lines: e.lines, color: e.color, y0: y, seps: [], x0: Infinity, x1: -Infinity };
          open.push(b); blocks.push(b);
          y += e.kind === 'rect' ? 10 : Math.max(1, e.lines.length) * LH + 18;
          break;
        }
        case 'sep': { const b = open[open.length - 1]; y += 6; b.seps.push({ y, lines: e.lines }); y += Math.max(1, e.lines.length) * LH + 12; break; }
        case 'end': {
          const b = open.pop();
          y += 4; b.y1 = y; y += 12;
          if (!Number.isFinite(b.x0)) { b.x0 = X[0]; b.x1 = X[n - 1]; }
          b.x0 -= 14; b.x1 += 14;
          if (b.kind !== 'rect') {
            b.tabW = measure(b.kind, 700, 12) + 20;
            const minW = b.tabW + textW(b.lines) + 24, sepW = Math.max(0, ...b.seps.map(s => textW(s.lines) + 24));
            const want = Math.max(minW, sepW);
            if (b.x1 - b.x0 < want) { const d = want - (b.x1 - b.x0); b.x0 -= d / 2; b.x1 += d / 2; }
          }
          grow(b.x0, b.x1);
          break;
        }
      }
    }
    // Created with no message to show it, or destroyed with none to end it: right here.
    for (const p of parts) if (p.state === 'new') { p.topY = y + 6; p.state = 'live'; y = p.topY + p.h + 10; }
    for (const p of parts) if (p.state === 'dying') { kill(p, Math.max(y, p.dieY) + 10); y = Math.max(y, p.endY) + 18; }
    for (const p of parts) { const s = acts.get(p); while (s.length) { const a = s.pop(); L.bars += bar(p, s.length, a.y0, Math.max(y, a.y0 + 14)); } }
    function alive(p, ln, strict) {
      if (p.create != null && !p.state) fail(`${p.id} is used before its "create" line`, ln);
      if (p.state === 'dead') fail(`${p.id} was destroyed further up, so it cannot take part any more`, ln);
      if (strict && p.state === 'new') fail(`After "create", the next message must go to or from ${p.id}`, ln);
    }
    function kill(p, at) {
      const s = acts.get(p);
      while (s.length) { const a = s.pop(); L.bars += bar(p, s.length, a.y0, Math.max(at, a.y0 + 14)); }
      p.endY = at; p.state = 'dead';
      const x = X[p.idx];
      L.msgs += `<path class="mm-cross mm-destroy" d="M${r1(x - 9)},${r1(at - 9)}L${r1(x + 9)},${r1(at + 9)}M${r1(x + 9)},${r1(at - 9)}L${r1(x - 9)},${r1(at + 9)}"/>`;
    }
    function bar(p, lvl, a, b) { return `<rect class="mm-act" x="${r1(X[p.idx] - 5 + lvl * 5)}" y="${r1(a)}" width="10" height="${r1(b - a)}"/>`; }
    y += 8;
    const footY = y;
    for (const b of blocks) {
      const w = b.x1 - b.x0, h = b.y1 - b.y0;
      if (b.kind === 'rect') { L.bg += `<rect class="mm-rect"${b.color ? ` style="fill:${b.color}"` : ''} x="${r1(b.x0)}" y="${r1(b.y0)}" width="${r1(w)}" height="${r1(h)}"/>`; continue; }
      const th = 22, tw = b.tabW;
      L.frames += `<rect class="mm-frame" x="${r1(b.x0)}" y="${r1(b.y0)}" width="${r1(w)}" height="${r1(h)}"/>` +
        `<path class="mm-tab" d="M${r1(b.x0)},${r1(b.y0)}h${r1(tw)}v${th - 6}l-6,6h${r1(-tw + 6)}z"/>` +
        `<text class="mm-tab-text" x="${r1(b.x0 + tw / 2 - 3)}" y="${r1(b.y0 + th / 2)}" dy=".35em" text-anchor="middle">${esc(b.kind)}</text>`;
      if (b.lines.length) L.frames += txt((b.x0 + tw + b.x1) / 2, b.y0 + 4 + b.lines.length * LH / 2, b.lines, 'mm-frame-text');
      for (const s of b.seps) {
        L.frames += `<path class="mm-sep" d="M${r1(b.x0)},${r1(s.y)}H${r1(b.x1)}"/>`;
        if (s.lines.length) L.frames += txt((b.x0 + b.x1) / 2, s.y + 6 + s.lines.length * LH / 2, s.lines, 'mm-frame-text');
      }
    }
    // Participants (top and bottom) and lifelines.
    // A participant's head: a figure with its name below (actor and the UML symbols), else a box.
    const fig = (t, x, fy) => {
      const c = (cx, cy) => `<circle cx="${r1(cx)}" cy="${r1(cy)}" r="14"/>`;
      if (t === 'actor') return `<g class="mm-actor-fig"><circle cx="${r1(x)}" cy="${r1(fy + 10)}" r="8"/><path d="M${r1(x)},${r1(fy + 18)}v16M${r1(x - 13)},${r1(fy + 24)}h26M${r1(x)},${r1(fy + 34)}l-10,13M${r1(x)},${r1(fy + 34)}l10,13"/></g>`;
      if (t === 'boundary') return `<g class="mm-actor-fig mm-fig">${c(x + 6, fy + 22)}<path d="M${r1(x - 18)},${r1(fy + 8)}v28M${r1(x - 18)},${r1(fy + 22)}h10"/></g>`;
      if (t === 'control') return `<g class="mm-actor-fig mm-fig">${c(x, fy + 22)}<path d="M${r1(x + 4)},${r1(fy + 3)}l-7,5 7,5"/></g>`;
      if (t === 'entity') return `<g class="mm-actor-fig mm-fig">${c(x, fy + 20)}<path d="M${r1(x - 14)},${r1(fy + 38)}h28"/></g>`;
      // database: a cylinder
      return `<path class="mm-actor" d="M${r1(x - 18)},${r1(fy + 10)}a18,6 0 0 0 36,0a18,6 0 0 0 -36,0v26a18,6 0 0 0 36,0v-26"/>`;
    };
    const head2 = (p, top, hh = headH) => {
      const x = X[p.idx];
      grow(x - p.w / 2, x + p.w / 2);
      let g;
      if (SEQ_FIG.has(p.type)) {
        const fy = top + hh - p.h;
        g = fig(p.type, x, fy) + txt(x, fy + 54 + p.lines.length * LH / 2, p.lines, 'mm-actor-text');
      } else {
        const x0 = x - p.w / 2;
        if (p.type === 'queue') {     // a cylinder on its side
          const rx = Math.min(10, p.w / 4), ry = hh / 2;
          g = `<path class="mm-actor" d="M${r1(x0 + rx)},${r1(top)}h${r1(p.w - 2 * rx)}a${rx},${r1(ry)} 0 0 1 0,${r1(hh)}h${r1(2 * rx - p.w)}a${rx},${r1(ry)} 0 0 1 0,${r1(-hh)}z` +
            `M${r1(x0 + p.w - rx)},${r1(top)}a${rx},${r1(ry)} 0 0 0 0,${r1(hh)}"/>`;
        } else if (p.type === 'collections') {   // a stack of boxes
          g = `<rect class="mm-actor" x="${r1(x0 + 5)}" y="${r1(top)}" width="${r1(p.w)}" height="${r1(hh - 5)}" rx="4"/>` +
            `<rect class="mm-actor" x="${r1(x0)}" y="${r1(top + 5)}" width="${r1(p.w)}" height="${r1(hh - 5)}" rx="4"/>`;
          grow(x0, x0 + p.w + 5);
        } else g = `<rect class="mm-actor" x="${r1(x0)}" y="${r1(top)}" width="${r1(p.w)}" height="${r1(hh)}" rx="4"/>`;
        g += txt(x, top + hh / 2 + (p.type === 'collections' ? 2.5 : 0), p.lines, 'mm-actor-text');
      }
      if (!p.links) return g;
      if (p.links.length === 1) return `<a href="${esc(p.links[0].url)}" target="_blank" rel="noopener noreferrer"><title>${esc(p.links[0].name)}</title>${g}</a>`;
      return `<g class="mm-links" data-mm-links="${esc(JSON.stringify(p.links))}" role="button" tabindex="0" aria-label="${esc(p.label + ': links')}">${g}</g>`;
    };
    for (const p of parts) {
      const made = p.topY != null;
      L.life += `<path class="mm-life" d="M${r1(X[p.idx])},${r1(made ? p.topY + p.h : headH)}V${r1(p.endY ?? footY)}"/>`;
      L.heads += (made ? head2(p, p.topY, p.h) : head2(p, 0)) + (p.endY != null ? '' : head2(p, footY));
    }
    let boxSvg = '', boxTop = 0;
    if (boxes.length) {
      boxTop = boxes.some(b => b.title) ? LH + 14 : 10;
      for (const b of boxes) {
        if (!b.parts.length) continue;
        const bx0 = Math.min(...b.parts.map(p => X[p.idx] - p.w / 2)) - 10, bx1 = Math.max(...b.parts.map(p => X[p.idx] + p.w / 2)) + 10;
        grow(bx0, bx1);
        boxSvg += `<rect class="mm-box"${b.color ? ` style="fill:${b.color}"` : ''} x="${r1(bx0)}" y="${r1(-boxTop)}" width="${r1(bx1 - bx0)}" height="${r1(footY + headH + boxTop + 10)}" rx="4"/>`;
        if (b.title) boxSvg += txt((bx0 + bx1) / 2, -boxTop / 2 - 1, labelLines(b.title), 'mm-box-text');
      }
    }
    const M = 10, dx = M - x0, dy = M + boxTop;
    const body = `<g transform="translate(${r1(dx)},${r1(dy)})">${boxSvg}${L.bg}${L.life}${L.bars}${L.frames}${L.msgs}${L.notes}${L.heads}</g>`;
    const defs =
      `<marker id="${P}-sa" viewBox="0 0 10 10" refX="9.5" refY="5" markerWidth="10" markerHeight="10" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path class="mm-head" d="M0,0.5L10,5L0,9.5z"/></marker>` +
      `<marker id="${P}-so" viewBox="0 0 10 10" refX="9.5" refY="5" markerWidth="10" markerHeight="10" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path class="mm-head-open" d="M1,1L9.5,5L1,9"/></marker>` +
      `<marker id="${P}-sx" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="10" markerHeight="10" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path class="mm-cross" d="M1.5,1.5L8.5,8.5M8.5,1.5L1.5,8.5"/></marker>`;
    return finish('sequence', body, x1 - x0 + 2 * M, footY + headH + boxTop + (boxes.length ? 10 : 0) + 2 * M, title, defs);
  }

  /* =====================================================================
     Pie chart
     ===================================================================== */
  function pie(lines, hi, fmTitle) {
    const head = lines[hi].trim();
    let showData = /\bshowData\b/i.test(head), title = fmTitle, m;
    if ((m = head.match(/\btitle\s+(.+)$/i))) title = m[1].trim();
    else if (!/^pie(\s+showData)?\s*$/i.test(head)) fail(`Unexpected "${head.replace(/^pie\s*/i, '')}" after pie`, hi);
    const items = [];
    for (let ln = hi + 1; ln < lines.length; ln++) {
      const t = lines[ln].trim();
      if (!t || t.startsWith('%%')) continue;
      if ((m = t.match(/^title\s+(.+)$/i))) { title = m[1]; continue; }
      if (/^showData$/i.test(t)) { showData = true; continue; }
      if (/^(accTitle|accDescr)\b/.test(t)) continue;
      if ((m = t.match(/^(["'])(.*?)\1\s*:\s*(\S+)\s*$/))) {
        const v = Number(m[3]);
        if (!Number.isFinite(v)) fail(`"${m[3]}" is not a number`, ln);
        if (v < 0) fail('Pie values cannot be negative', ln);
        if (!items.some(x => x.label === m[2])) items.push({ label: m[2], v });   // a repeated label is ignored, as in Mermaid
        continue;
      }
      fail(`Expected a slice like "Label" : 42, not "${t.length > 40 ? t.slice(0, 40) + '…' : t}"`, ln);
    }
    if (!items.length) fail('Add at least one slice, e.g. "Dogs" : 42', hi);
    const total = items.reduce((s, x) => s + x.v, 0);
    if (!total) fail('All the values are zero', hi);
    const R = 130, cx = R + 6, cy = R + 6;
    let svg = '', a = -Math.PI / 2;
    items.forEach((it, i) => {
      const f = it.v / total, cls = `mm-slice mm-c${i % 10 + 1}`;
      if (!f) return;
      if (f > 0.9999) svg += `<circle class="${cls}" cx="${cx}" cy="${cy}" r="${R}"/>`;
      else {
        const b = a + f * 2 * Math.PI;
        svg += `<path class="${cls}" d="M${cx},${cy}L${r1(cx + R * Math.cos(a))},${r1(cy + R * Math.sin(a))}A${R},${R} 0 ${f > 0.5 ? 1 : 0} 1 ${r1(cx + R * Math.cos(b))},${r1(cy + R * Math.sin(b))}Z"/>`;
      }
      it.mid = a + f * Math.PI; it.f = f; a += f * 2 * Math.PI;
    });
    for (const it of items) {
      if (!(it.f >= 0.035)) continue;
      const pct = it.f * 100, s = (pct < 10 ? pct.toFixed(1).replace(/\.0$/, '') : Math.round(pct)) + '%';
      const rr = it.f > 0.9999 ? 0 : R * 0.66;
      svg += `<text class="mm-pct" x="${r1(cx + rr * Math.cos(it.mid))}" y="${r1(cy + rr * Math.sin(it.mid))}" dy=".35em" text-anchor="middle">${s}</text>`;
    }
    const lx = cx + R + 34, rowH = 24, ly0 = cy - (items.length * rowH) / 2;
    let lw = 0;
    items.forEach((it, i) => {
      const label = it.label + (showData ? ` [${it.v}]` : ''), y = ly0 + i * rowH + rowH / 2;
      lw = Math.max(lw, measure(label));
      svg += `<rect class="mm-c${i % 10 + 1}" x="${lx}" y="${r1(y - 7)}" width="14" height="14" rx="3"/><text class="mm-legend" x="${lx + 22}" y="${r1(y)}" dy=".35em">${esc(label)}</text>`;
    });
    const w = lx + 22 + lw + 10, h = Math.max(2 * cy, ly0 + items.length * rowH + 6) - Math.min(0, ly0 - 6);
    const shift = Math.max(0, 6 - ly0);
    return finish('pie', `<g transform="translate(0,${r1(shift)})">${svg}</g>`, w, h, title, '');
  }

  /* ---------- Entry ---------- */
  function build(src) {
    if (src.length > MAX_SOURCE) tooLarge();
    // Read once: getComputedStyle() forces a style recalc, which after a preview update costs more than
    // the whole layout. The body font is fixed (var(--font-ui) in every theme), like the render cache.
    if (!fam) fam = getComputedStyle(document.body).fontFamily;
    const lines = src.replace(/\r\n?/g, '\n').replace(/\t/g, '    ').split('\n');
    let i = 0, title = '', curve = null;
    // %%{init: {"flowchart": {"curve": "step"}}}%% (or %%{config: …}%%) anywhere in the diagram
    for (const l of lines) { const m = /^\s*%%\{[\s\S]*?["']?curve["']?\s*:\s*["']?(\w+)/.exec(l); if (m) curve = m[1]; }
    const skip = () => { while (i < lines.length && (!lines[i].trim() || /^\s*%%/.test(lines[i]))) i++; };
    skip();
    if (i < lines.length && /^\s*---\s*$/.test(lines[i])) {
      const s = i++, base = lines[s].search(/\S/);   // the whole diagram may be indented
      const path = [];    // the YAML keys above this line, by indent: a curve counts under config
      for (; i < lines.length && !/^\s*---\s*$/.test(lines[i]); i++) {
        const k = lines[i].match(/^(\s*)([\w-]+)\s*:\s*(.*?)\s*$/);
        if (!k) continue;
        const ind = k[1].length;
        if (k[2] === 'title' && ind <= base) title = k[3].replace(/^(["'])(.*)\1$/, '$2');
        while (path.length && path[path.length - 1][0] >= ind) path.pop();
        if (k[2] === 'curve' && path.some(x => x[1] === 'config')) curve = k[3].replace(/^(["'])(.*)\1$/, '$2');
        if (!k[3]) path.push([ind, k[2]]);
      }
      if (i >= lines.length) fail('The front matter is not closed with ---', s);
      i++; skip();
    }
    CURVE = curve ? curveKind(curve) : curveDefault;
    // accTitle: … and accDescr: … or accDescr { … } (any number of lines) name and describe the drawing
    // for screen readers in every diagram type; their lines are blanked, so line numbers stay right.
    ACC = { title: '', descr: '' };
    for (let k = i + 1; k < lines.length; k++) {
      const t = lines[k].trim();
      let m;
      if ((m = t.match(/^accTitle\s*:\s*(.*)$/))) { ACC.title = m[1].trim(); lines[k] = ''; }
      else if ((m = t.match(/^accDescr\s*:\s*(.*)$/))) { ACC.descr = m[1].trim(); lines[k] = ''; }
      else if ((m = t.match(/^accDescr\s*\{(.*)$/))) {
        const s0 = k, out = [];
        let rest = m[1];
        for (;;) {
          const e = rest.indexOf('}');
          if (e >= 0) { out.push(rest.slice(0, e)); lines[k] = ''; break; }
          out.push(rest); lines[k] = '';
          if (++k >= lines.length) fail('accDescr { is missing its closing }', s0);
          rest = lines[k];
        }
        ACC.descr = out.map(x => x.trim()).filter(Boolean).join(' ');
      }
    }
    if (i >= lines.length) fail('Empty diagram: start with flowchart TD, sequenceDiagram, stateDiagram-v2, classDiagram, erDiagram or pie', 0);
    const first = lines[i].trim().split(/[\s;]/)[0];
    if (!/^(graph|flowchart)/i.test(first)) lines[i] = lines[i].replace(/;\s*$/, '');
    if (/^(graph|flowchart|flowchart-elk)$/i.test(first)) return flowchart(lines, i, title);
    if (/^sequenceDiagram$/i.test(first)) return sequence(lines, i, title);
    if (/^stateDiagram(-v2)?$/i.test(first)) return stateDiagram(lines, i, title);
    if (/^classDiagram(-v2)?$/i.test(first)) return classDiagram(lines, i, title);
    if (/^erDiagram$/i.test(first)) return erDiagram(lines, i, title);
    if (/^pie$/i.test(first)) return pie(lines, i, title);
    fail(`"${first}" diagrams are not supported. Use flowchart (or graph), sequenceDiagram, stateDiagram-v2, classDiagram, erDiagram or pie.`, i);
  }
  const cache = new Map();
  function render(src) {
    if (cache.has(src)) { const v = cache.get(src); cache.delete(src); cache.set(src, v); return v; }
    let out;
    try { out = build(src); }
    catch (e) { out = e instanceof MMError ? { error: e.message, line: e.line } : { error: 'Could not draw this diagram (' + (e && e.message || e) + ')', line: null }; }
    cache.set(src, out);
    if (cache.size > 80) cache.delete(cache.keys().next().value);
    return out;
  }
  const TEMPLATES = {
    flowchart: 'flowchart TD\n    A[Start] --> B{Is it working?}\n    B -->|Yes| C[Ship it]\n    B -->|No| D[Debug]\n    D --> B',
    sequence: 'sequenceDiagram\n    participant A as Alice\n    participant B as Bob\n    A ->>+ B: Hello Bob, how are you?\n    B -->>- A: Great, thanks!',
    pie: 'pie title Pets adopted\n    "Dogs" : 386\n    "Cats" : 85\n    "Rabbits" : 15',
    state: 'stateDiagram-v2\n    [*] --> Idle\n    Idle --> Running: start\n    Running --> Idle: stop\n    Running --> Failed: error\n    Failed --> [*]',
    class: 'classDiagram\n    Animal <|-- Duck\n    Animal <|-- Fish\n    Animal : +int age\n    Animal : +isMammal() bool\n    class Duck {\n        +String beakColor\n        +swim()\n    }\n    class Fish {\n        -int sizeInFeet\n        -canEat()\n    }',
    er: 'erDiagram\n    CUSTOMER ||--o{ ORDER : places\n    ORDER ||--|{ LINE-ITEM : contains\n    CUSTOMER {\n        string name\n        string email PK\n    }\n    ORDER {\n        int number PK\n        date placed\n    }',
  };
  // What the editor's suggestions offer comes from here, so they never name syntax the parsers refuse.
  const SYNTAX = { shapes: SHAPES, shapeAlias: SHAPE_ALIAS, seqTypes: [...SEQ_TYPES], props: [...SHAPE_PROPS, ...TEXT_PROPS], curveKey: CURVE_KEY };
  return { render, setCurve, curveOf, withCurve, PREFIX: P, TEMPLATES, SYNTAX };
})();
