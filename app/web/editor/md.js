// Ported from md-editor/md-editor.html (the reference, never edited). See app/web/editor/README.md.
import { esc } from './util.js';

/* =====================================================================
   Markdown parser (GFM subset, no raw HTML)
   ===================================================================== */
export const MD = (() => {
  const RE = {
    fence: /^( {0,3})(`{3,}|~{3,})(.*)$/,
    atx: /^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$/,
    hr: /^ {0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$/,
    quote: /^ {0,3}> ?/,
    list: /^( *)([-*+]|\d{1,9}[.)])(?:([ \t]+)(.*)|$)/,
    setext1: /^ {0,3}=+[ \t]*$/,
    setext2: /^ {0,3}-+[ \t]*$/,
    tableDelim: /^ *\|? *:?-+:? *(?:\| *:?-+:? *)*\|? *$/,
    refDef: /^ {0,3}\[([^\]]+)\]:[ \t]*<?([^\s>]+)>?(?:[ \t]+(?:"([^"]*)"|'([^']*)'|\(([^)]*)\)))?[ \t]*$/,
    indented: /^(?: {4})/,
  };

  /* ---------- Syntax highlighting ---------- */
  const STR = String.raw`"(?:\\[\s\S]|[^\\"\n])*"|'(?:\\[\s\S]|[^\\'\n])*'`;
  const NUM = String.raw`\b(?:0[xX][\da-fA-F]+|0[bB][01]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)\b`;
  // A name has a largest length where one could begin at many places inside another (a$a$a$…): each
  // of them would be looked at to its end.
  const FN = String.raw`\b[A-Za-z_$][\w$]{0,200}(?=\s*\()`;
  const kw = words => String.raw`\b(?:${words.trim().split(/\s+/).join('|')})\b`;
  const lang = (rules, flags = 'g') => ({
    re: new RegExp(rules.map(r => `(${r[1]})`).join('|'), flags),
    names: rules.map(r => r[0]),
  });
  const LANGS = {
    js: lang([
      ['com', String.raw`\/\/.*|\/\*[\s\S]*?\*\/`],
      ['str', String.raw`\`(?:\\[\s\S]|[^\\\`])*\`|` + STR],
      ['kw', kw(`async await break case catch class const continue debugger default delete do else export extends finally for from function
        get if import in instanceof let new of return set static super switch throw try typeof var void while with yield interface type enum
        implements declare namespace abstract private protected public readonly as keyof satisfies`)],
      ['lit', kw('true false null undefined NaN Infinity this')],
      ['num', NUM], ['fn', FN],
    ]),
    json: lang([
      ['attr', String.raw`"(?:\\[\s\S]|[^\\"\n])*"(?=\s*:)`],
      ['str', String.raw`"(?:\\[\s\S]|[^\\"\n])*"`],
      ['lit', kw('true false null')],
      ['num', String.raw`-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b`],
      ['com', String.raw`\/\/.*|\/\*[\s\S]*?\*\/`],
    ]),
    py: lang([
      ['com', '#.*'],
      ['str', String.raw`(?:\b[rRbBfFuU]{1,2})?(?:"""[\s\S]*?"""|'''[\s\S]*?'''|` + STR + ')'],
      ['kw', kw(`and as assert async await break class continue def del elif else except finally for from global if import in is lambda
        nonlocal not or pass raise return try while with yield match case`)],
      ['lit', kw('True False None self cls')],
      ['fn', String.raw`@[\w.]+|` + FN],
      ['num', NUM],
    ]),
    sh: lang([
      ['com', String.raw`(?<![\w$\{#])#.*`],
      ['str', STR],
      ['lit', String.raw`\$\{[^}\n]*\}|\$[\w@#?$!*-]+`],
      ['kw', kw('if then else elif fi for while until do done case esac in function return local export readonly unset shift exit source alias select')],
      ['fn', kw('echo printf cd ls cat grep sed awk find mkdir rm cp mv chmod chown curl wget git npm npx yarn pnpm node python python3 pip docker sudo apt brew make tar ssh')],
      ['num', String.raw`\b\d+\b`],
    ]),
    css: lang([
      ['com', String.raw`\/\*[\s\S]*?\*\/`],
      ['str', STR],
      ['kw', String.raw`@[\w-]+|!important`],
      ['attr', String.raw`(?<![\w-])--?[a-zA-Z][\w-]*(?=\s*:(?!:)[^{};]*[;}])`],
      ['num', String.raw`#[\da-fA-F]{3,8}\b|-?(?:\b\d+(?:\.\d+)?|\.\d+)(?:px|em|rem|%|vh|vw|vmin|vmax|dvh|ch|ex|s|ms|deg|rad|turn|fr|pt|cm|mm|in)?\b`],
      ['fn', String.raw`\b[a-zA-Z-]{1,200}(?=\()`],
      ['tag', String.raw`[.#][a-zA-Z_][\w-]*|::?[a-zA-Z-]+`],
    ]),
    html: lang([
      ['com', String.raw`<!--[\s\S]*?-->`],
      ['tag', String.raw`<\/?[A-Za-z][\w:.-]*|\/?>|<!doctype[^>]*>`],
      ['attr', String.raw`\b[\w:@.-]{1,200}(?==)`],
      ['str', String.raw`"[^"]*"|'[^']*'`],
    ], 'gi'),
    sql: lang([
      ['com', String.raw`--.*|\/\*[\s\S]*?\*\/`],
      ['str', String.raw`'(?:''|[^'])*'`],
      ['kw', kw(`select from where and or not insert into values update set delete create table alter drop index view join left right inner
        outer full cross on as group by order having limit offset distinct union all case when then else end primary key foreign references
        default null is in like between exists returning with asc desc if begin commit rollback transaction`)],
      ['lit', kw('true false')],
      ['fn', FN], ['num', NUM],
    ], 'gi'),
    clike: lang([
      ['com', String.raw`\/\/.*|\/\*[\s\S]*?\*\/|^[ \t]*#[ \t]*\w+`],
      ['str', String.raw`\`[^\`]*\`|` + STR],
      ['kw', kw(`auto break case catch char class const continue default delete do double else enum extern final float for friend goto if
        implements import include inline int interface long namespace new operator package private protected public register return short
        signed sizeof static struct super switch template throw throws try typedef typename union unsigned using virtual void volatile while
        fn let mut impl trait pub use mod crate match loop move ref where async await dyn func go defer chan map range select var val fun object
        override open data sealed when is in out lateinit companion init guard protocol extension self Self string bool byte rune error`)],
      ['lit', kw('true false null nil nullptr None this NULL')],
      ['num', NUM], ['fn', FN],
    ], 'gm'),
    yaml: lang([
      ['com', '#.*'],
      ['attr', String.raw`(?<![\w.-])[\w.-]+(?=[ \t]*:(?:[ \t]|$))`],   // from a word's start: not anew from each letter
      ['str', STR],
      ['lit', kw('true false null yes no on off')],
      ['num', String.raw`-?\b\d+(?:\.\d+)?\b`],
    ], 'gm'),
    mermaidFlat: lang([      // diagram types without their own rules (see mmTokens)
      ['com', '%%.*'],
      ['str', '"[^"\\n]*"'],
      ['attr', ':::[\\w-]+'],
      ['fn', String.raw`[|}][|o](?:--|\.\.|\.-|-\.)[|o][|{]|(?:<\||\*|o|<|\(\))?(?:--|\.\.)(?:\|>|\*|o\b|>|\(\))|(?:<\||\*|\(\))(?:--|\.\.)|\[\*\]|<<-->>|<<->>|-->>|->>|--[x)]|-[x)]|<?(?:-{2,}|={2,}|-\.+-|~{3,})[>ox]?|->|\|`],
      ['attr', String.raw`<<\s*\w+\s*>>|\[\[\w+\]\]`],
      ['kw', kw(`graph flowchart sequenceDiagram pie subgraph end direction classDef class style linkStyle click href participant actor create
        destroy activate deactivate autonumber loop alt else opt par and critical option break rect box title showData Note note left right of over as
        stateDiagram state classDiagram erDiagram namespace cssClass link callback for hide`)],
      ['lit', String.raw`\b(?:TB|TD|BT|RL|LR|PK|FK|UK)\b`],
      ['num', String.raw`\b\d+(?:\.\d+)?\b`],
    ], 'gm'),
    diff: lang([
      ['kw', '^@@.*'], ['ins', String.raw`^\+.*`], ['del', '^-.*'], ['com', '^(?:diff|index|\\+\\+\\+|---).*'],
    ], 'gm'),
  };
  const ALIAS = {
    javascript: 'js', jsx: 'js', mjs: 'js', cjs: 'js', ts: 'js', typescript: 'js', tsx: 'js', node: 'js',
    jsonc: 'json', json5: 'json', python: 'py', python3: 'py', bash: 'sh', shell: 'sh', zsh: 'sh', console: 'sh', shellscript: 'sh',
    scss: 'css', less: 'css', xml: 'html', svg: 'html', vue: 'html', svelte: 'html', htm: 'html',
    c: 'clike', h: 'clike', cpp: 'clike', 'c++': 'clike', cc: 'clike', hpp: 'clike', java: 'clike', cs: 'clike', csharp: 'clike',
    go: 'clike', golang: 'clike', rust: 'clike', rs: 'clike', swift: 'clike', kotlin: 'clike', kt: 'clike', php: 'clike', dart: 'clike', scala: 'clike',
    yml: 'yaml', patch: 'diff',
  };
  const LONG_CODE = 20000, MAX_COLOURED = 300000;   // (the second: for one page, all its code together)
  // [[tokenClass | null, text], …] covering all of `code`.
  function tokens(code, name) {
    if (name === 'mermaid') {        // line by line, in each line's context
      if (code.length > MAX_COLOURED) return [[null, code]];
      const out = [];
      let ctx = 'pre';
      code.split('\n').forEach((l, i) => { if (i) out.push([null, '\n']); out.push(...mmTokens(l, ctx)); ctx = mmNext(ctx, l); });
      return out;
    }
    const L = LANGS[ALIAS[name] || name];
    if (!L) return [[null, code]];
    // An opening quote without its partner is looked for to the end, for each of them anew: long code
    // goes in pieces, cut where there is an empty line (or a line end), so that the time grows with its length.
    if (code.length > LONG_CODE) {
      const out = [];
      for (let a = 0; a < code.length;) {
        let b = Math.min(a + LONG_CODE / 2, code.length);
        if (b < code.length) {
          const half = a + LONG_CODE / 4, blank = code.lastIndexOf('\n\n', b - 2), end = code.lastIndexOf('\n', b - 1);
          b = blank > half ? blank + 2 : end > half ? end + 1 : b;
        }
        out.push(...tokens(code.slice(a, b), name));
        a = b;
      }
      return out;
    }
    const out = [];
    let last = 0, m;
    L.re.lastIndex = 0;
    while ((m = L.re.exec(code))) {
      if (!m[0]) { L.re.lastIndex++; continue; }
      let k = 1; while (m[k] === undefined) k++;
      if (m.index > last) out.push([null, code.slice(last, m.index)]);
      out.push([L.names[k - 1], m[0]]);
      last = m.index + m[0].length;
    }
    if (last < code.length) out.push([null, code.slice(last)]);
    return out;
  }
  /* ---------- Mermaid source, line by line (editor overlay, code views, completion) ----------
     mmNext(ctx, line) gives the context of the next line: 'pre' (before the header), 'yaml'
     (front matter), then the diagram kind (flow, seq, state, class, er, pie, other), with a
     sub-context after a dot inside multi-line parts: class.body, er.body, state.note.
     mmTokens(line, ctx) colours one line in its context: [[class | null, text], …]. */
  const MM_HEAD = /^\s*(flowchart-elk|flowchart|graph|sequenceDiagram|stateDiagram-v2|stateDiagram|classDiagram-v2|classDiagram|erDiagram|pie)(?![\w-])/;
  const MM_KIND = { flowchart: 'flow', 'flowchart-elk': 'flow', graph: 'flow', sequenceDiagram: 'seq', stateDiagram: 'state', 'stateDiagram-v2': 'state',
    classDiagram: 'class', 'classDiagram-v2': 'class', erDiagram: 'er', pie: 'pie' };
  function mmNext(ctx, line) {
    const t = line.trim(), base = ctx.split('.')[0];
    if (ctx === 'pre') {
      if (!t || t.startsWith('%%')) return 'pre';
      if (/^---$/.test(t)) return 'yaml';
      const m = MM_HEAD.exec(line);
      return m ? MM_KIND[m[1]] : 'other';
    }
    if (ctx === 'yaml') return t === '---' ? 'pre' : 'yaml';
    if (ctx === 'class.body' || ctx === 'er.body') return t.startsWith('}') ? base : ctx;
    if (ctx === 'state.note') return /^end\s+note\b/i.test(t) ? 'state' : ctx;
    if (t.startsWith('%%')) return ctx;
    if (base === 'class' && /^class\s[^{}]*\{$/.test(t)) return 'class.body';
    if (base === 'er' && /^[^{}:"]+\{$/.test(t)) return 'er.body';
    if (base === 'state' && /^note\s+(?:left|right)\s+of\s+[^:]+$/i.test(t)) return 'state.note';
    return ctx;
  }
  // Scan with sticky rules [class | fn(match, push), regex]; text no rule takes is plain.
  function mmScan(s, rules, out = []) {
    let i = 0, plain = '';
    const push = (c, t) => {
      if (!t) return;
      if (!c) { plain += t; return; }
      if (plain) { out.push([null, plain]); plain = ''; }
      out.push([c, t]);
    };
    while (i < s.length) {
      let hit = false;
      for (const [c, re] of rules) {
        re.lastIndex = i;
        const m = re.exec(s);
        if (!m || !m[0]) continue;
        if (typeof c === 'function') c(m, push); else push(c, m[0]);
        i += m[0].length; hit = true;
        break;
      }
      if (!hit) push(null, s[i++]);
    }
    if (plain) out.push([null, plain]);
    return out;
  }
  // A match whose groups cover it in order, each with its class ([class, …] by group).
  const groups = cls => (m, push) => { for (let g = 1; g < m.length; g++) if (m[g]) push(cls[g - 1], m[g]); };
  const ID = String.raw`[\p{L}\p{N}_](?:[\p{L}\p{N}_]|-(?![-.>=ox](?:[^\p{L}\p{N}_]|$))|\.(?![-.]))*`;
  const R = (src, f = '') => new RegExp(src, 'y' + (/\\p\{/.test(src) ? 'u' : '') + f);
  const MM_COM = ['com', R('%%.*')], MM_STR = ['str', R('"[^"\\n]*"?')];
  // fill:#f9f,stroke:#333 — keys, values, separators.
  const MM_PROPS = [MM_STR, [null, R('\\s+')], ['attr', R(String.raw`[\w-]+(?=\s*:)`)], ['pun', R('[:,;]')], ['lit', R('[^,;:"]+')]];
  const props = s => mmScan(s, MM_PROPS);
  // Flowchart node shapes: opener, label (maybe quoted), closer.
  const SHAPES = [['(((', ')))'], ['((', '))'], ['([', '])'], ['[[', ']]'], ['[(', ')]'], ['[/', '/]', '\\]'], ['[\\', '\\]', '/]'], ['{{', '}}'], ['[', ']'], ['(', ')'], ['{', '}'], ['>', ']']];
  function shape(s, i, push) {
    const sh = SHAPES.find(([o]) => s.startsWith(o, i));
    if (!sh) return 0;
    const o = sh[0];
    let j = i + o.length;
    if (s[j] === '"') { const q = s.indexOf('"', j + 1); j = q < 0 ? s.length : q + 1; }
    let end = -1, cl = '';
    for (const c of sh.slice(1)) { const k = s.indexOf(c, j); if (k >= 0 && (end < 0 || k < end)) { end = k; cl = c; } }
    push('pun', o);
    if (end < 0) { push('str', s.slice(i + o.length)); return s.length - i; }
    push('str', s.slice(i + o.length, end)); push('pun', cl);
    return end + cl.length - i;
  }
  const MM_ARROW_FLOW = String.raw`[<ox]?(?:-{2,}|={2,}|-?\.+-)>|[<ox]?(?:-{2,}|={2,}|-?\.+-)[ox](?![\p{L}\p{N}_])|<?(?:-{3,}|={3,}|-?\.+-|~{3,})|--`;
  const flowRules = [
    MM_COM, MM_STR,
    [(m, push) => { push('pun', '@{'); mmScan(m[1], MM_PROPS).forEach(([c, t]) => push(c, t)); if (m[2]) push('pun', m[2]); }, R(String.raw`@\{([^}]*)(\})?`)],
    // A -- text --> B   and   A -. text .-> B
    [groups(['tag', null, 'str', null, 'tag']), R(String.raw`(--|==|-\.)( +)([^\s>|"-](?:.*?[^\s])?)( +)(-{2,}>|-{3,}|={2,}>|={3,}|\.-+>|\.-+|-{2,}[ox]|={2,}[ox])`)],
    ['tag', R(MM_ARROW_FLOW)],
    [(m, push) => { push('pun', '|'); push('str', m[1]); if (m[2]) push('pun', '|'); }, R(String.raw`\|([^|]*)(\|)?`)],
    ['attr', R(String.raw`:::[\w-]+`)],
    ['pun', R('[&;]')],
  ];
  function flowLine(s, out) {
    // ids followed by a shape: run the shape scanner right after each id.
    const idRe = R(ID), oxRe = R(MM_ARROW_FLOW);
    let i = 0, plain = '';
    const push = (c, t) => { if (!t) return; if (!c) { plain += t; return; } if (plain) { out.push([null, plain]); plain = ''; } out.push([c, t]); };
    let afterId = false;
    while (i < s.length) {
      if (afterId) { const n = shape(s, i, push); afterId = false; if (n) { i += n; continue; } }
      if ((s[i] === 'o' || s[i] === 'x') && i && /\s/.test(s[i - 1])) {     // A o--o B: a link, not a node "o-"
        oxRe.lastIndex = i;
        const a = oxRe.exec(s);
        if (a && a[0].length > 2) { push('tag', a[0]); i += a[0].length; continue; }
      }
      idRe.lastIndex = i;
      const m = idRe.exec(s);
      if (m && (i === 0 || !/[\p{L}\p{N}_]/u.test(s[i - 1]))) { push('fn', m[0]); i += m[0].length; afterId = true; continue; }
      let hit = false;
      for (const [c, re] of flowRules) {
        re.lastIndex = i;
        const r = re.exec(s);
        if (!r || !r[0]) continue;
        if (typeof c === 'function') c(r, push); else push(c, r[0]);
        i += r[0].length; hit = true;
        break;
      }
      if (!hit) { const n = shape(s, i, push); if (n) i += n; else push(null, s[i++]); }
    }
    if (plain) out.push([null, plain]);
    return out;
  }
  const kwRe = words => new RegExp(String.raw`^(\s*)(${words})(?![\w-])(.*)$`, 'i');
  const ws = s => /^\s*/.exec(s)[0];
  // classDef / class / style / linkStyle / direction / click: shared by several diagram types.
  function common(line, kinds) {
    let m;
    if ((m = /^(\s*)(direction)(\s+)(\w+)(.*)$/.exec(line))) return [[null, m[1]], ['kw', m[2]], [null, m[3]], ['lit', m[4]], [null, m[5]]];
    if ((m = /^(\s*)(classDef)(\s+)([\w,-]+)(.*)$/.exec(line))) return [[null, m[1]], ['kw', m[2]], [null, m[3]], ...mmScan(m[4], [['pun', R(',')], ['attr', R('[^,]+')]]), ...props(m[5])];
    if ((m = /^(\s*)(style)(\s+)(\S+)(.*)$/.exec(line))) return [[null, m[1]], ['kw', m[2]], [null, m[3]], ['fn', m[4]], ...props(m[5])];
    if ((m = /^(\s*)(linkStyle)(\s+)([\w,]+)(.*)$/.exec(line))) return [[null, m[1]], ['kw', m[2]], [null, m[3]], ...mmScan(m[4], [['lit', R('default')], ['num', R('\\d+')], ['pun', R(',')]]), ...props(m[5])];
    if ((m = /^(\s*)(class)(\s+)(\S+)(\s+)([\w-]+)(\s*;?\s*)$/.exec(line)) && kinds !== 'class')
      return [[null, m[1]], ['kw', m[2]], [null, m[3]], ...mmScan(m[4], [['pun', R(',')], ['fn', R('[^,]+')]]), [null, m[5]], ['attr', m[6]], [null, m[7]]];
    if ((m = /^(\s*)(cssClass)(\s+)("[^"]*"?)(\s*)(.*)$/.exec(line))) return [[null, m[1]], ['kw', m[2]], [null, m[3]], ['str', m[4]], [null, m[5]], ['attr', m[6]]];
    if ((m = /^(\s*)(click|link|callback)(\s+)(\S+)(.*)$/.exec(line)))
      return [[null, m[1]], ['kw', m[2]], [null, m[3]], ['fn', m[4]], ...mmScan(m[5], [MM_STR, ['kw', R('\\b(?:href|call)\\b')], ['lit', R('_(?:blank|self|parent|top)\\b')]])];
    return null;
  }
  const HEAD_REST = [MM_COM, ['lit', R('\\b(?:TB|TD|BT|RL|LR)\\b')], ['kw', R('\\b(?:showData|title)\\b')]];
  function preLine(line) {
    const t = line.trim();
    if (t.startsWith('%%')) return [['com', line]];
    if (t === '---') return [['pun', line]];
    const m = MM_HEAD.exec(line);
    if (!m) return [[null, line]];
    const a = m[0].length - m[1].length;
    const rest = line.slice(m[0].length), ti = rest.search(/\btitle\b/);
    return [[null, line.slice(0, a)], ['kw', m[1]], ...(ti < 0 ? mmScan(rest, HEAD_REST) : [...mmScan(rest.slice(0, ti), HEAD_REST), ['kw', 'title'], ['str', rest.slice(ti + 5)]])];
  }
  const SEQ_ARROW = String.raw`<<-->>|<<->>|-->>|->>|-->|->|--x|-x|--\)|-\)`;
  function seqLine(line) {
    let m;
    if ((m = /^(\s*)((?:create\s+)?)(participant|actor)(\s+)(.+?)(?:(\s+)(as)(\s+)(.*))?$/.exec(line)))
      return [[null, m[1]], ['kw', m[2]], ['kw', m[3]], [null, m[4]], ['fn', m[5]], [null, m[6]], ['kw', m[7]], [null, m[8]], ['str', m[9]]];
    if ((m = /^(\s*)(destroy|activate|deactivate)(\s+)(.*)$/.exec(line))) return [[null, m[1]], ['kw', m[2]], [null, m[3]], ['fn', m[4]]];
    if ((m = /^(\s*)(autonumber)(.*)$/.exec(line))) return [[null, m[1]], ['kw', m[2]], ...mmScan(m[3], [['num', R('\\d+')], ['kw', R('off')]])];
    if ((m = /^(\s*)(note)(\s+)(left of|right of|over)(\s+)([^:]*)(:?)(.*)$/i.exec(line)))
      return [[null, m[1]], ['kw', m[2]], [null, m[3]], ['lit', m[4]], [null, m[5]], ...mmScan(m[6], [['pun', R(',')], ['fn', R('[^,\\s]+')]]), ['pun', m[7]], ['str', m[8]]];
    if ((m = kwRe('loop|alt|else|opt|par|and|critical|option|break|box|title').exec(line))) return [[null, m[1]], ['kw', m[2]], ['str', m[3]]];
    if ((m = kwRe('rect').exec(line))) return [[null, m[1]], ['kw', m[2]], ['lit', m[3]]];
    if ((m = kwRe('end').exec(line)) && !m[3].trim()) return [[null, m[1]], ['kw', m[2]], [null, m[3]]];
    if ((m = new RegExp(String.raw`^(\s*)([^\s:<>-][^:]*?)(\s*)(${SEQ_ARROW})([+-]?)(\s*)([^:]*?)(\s*)(?:(:)(.*))?$`).exec(line)))
      return [[null, m[1]], ['fn', m[2]], [null, m[3]], ['tag', m[4]], ['tag', m[5]], [null, m[6]], ['fn', m[7]], [null, m[8]], ['pun', m[9]], ['str', m[10]]];
    return mmScan(line, [MM_COM, MM_STR]);
  }
  const STATE_RULES = [
    MM_COM, MM_STR,
    ['lit', R(String.raw`\[\*\]`)],
    ['tag', R('-->')],
    ['attr', R(String.raw`:::[\w-]+|<<\s*\w+\s*>>`)],
    [groups(['pun', 'str']), R('(:)(.*)')],
    ['pun', R('[{}]|--')],
    ['fn', R(ID)],
  ];
  function stateLine(line) {
    let m;
    const c = common(line, 'state');
    if (c) return c;
    if ((m = /^(\s*)(state)(\s+)("[^"]*"?)(\s+)(as)(\s+)(.*)$/.exec(line))) return [[null, m[1]], ['kw', m[2]], [null, m[3]], ['str', m[4]], [null, m[5]], ['kw', m[6]], [null, m[7]], ...mmScan(m[8], STATE_RULES)];
    if ((m = /^(\s*)(state)(\s+)(.*)$/.exec(line))) return [[null, m[1]], ['kw', m[2]], [null, m[3]], ...mmScan(m[4], STATE_RULES)];
    if ((m = /^(\s*)(note)(\s+)(left of|right of)(\s+)([^:]*?)(\s*)(?:(:)(.*))?$/i.exec(line)))
      return [[null, m[1]], ['kw', m[2]], [null, m[3]], ['lit', m[4]], [null, m[5]], ['fn', m[6]], [null, m[7]], ['pun', m[8]], ['str', m[9]]];
    if ((m = /^(\s*)(end\s+note)(.*)$/i.exec(line))) return [[null, m[1]], ['kw', m[2]], [null, m[3]]];
    return mmScan(line, STATE_RULES);
  }
  // A class member: visibility, name(params) return type, classifiers, annotations.
  function member(s) {
    const m = /^(\s*)([+\-#~]?)(.*?)(\s*[$*]?\s*)$/s.exec(s);   // `s`: a line may hold U+2028
    const out = [[null, m[1]], ['lit', m[2]]], body = m[3], p = body.indexOf('(');
    if (/^<<.*>>$/.test(body.trim())) out.push(['attr', body]);
    else if (p > 0) {
      const name = /(\S+)$/.exec(body.slice(0, p));
      out.push([null, body.slice(0, p - (name ? name[1].length : 0))], ['mth', name ? name[1] : ''], ...mmScan(body.slice(p), [['pun', R('[(),]')], ['attr', R('~[^~]*~')], ['lit', R('[$*](?=\\s|$)')]]));
    } else out.push(...mmScan(body, [['attr', R('~[^~]*~')]]));
    out.push(['lit', m[4]]);
    return out;
  }
  const CLASS_REL = String.raw`(?:<\||\*|o|<|\(\))?(?:--|\.\.)(?:\|>|\*|o(?![\p{L}\p{N}_])|>|\(\))?`;
  const CLASS_RULES = [MM_COM, MM_STR, ['tag', R(CLASS_REL)], ['attr', R(String.raw`~[^~]*~|:::[\w-]+|<<[^>]*>>`)], [groups(['pun', 'str']), R('(:)(.*)')], ['pun', R('[{}\\[\\]]')], ['fn', R(ID)]];
  function classLine(line, ctx) {
    let m;
    if (ctx === 'class.body') return /^\s*\}/.test(line) ? mmScan(line, [['pun', R('[{}]')]]) : member(line);
    const c = common(line, 'class');
    if (c) return c;
    if ((m = /^(\s*)(class|namespace)(\s+)(.*)$/.exec(line))) return [[null, m[1]], ['kw', m[2]], [null, m[3]], ...mmScan(m[4], CLASS_RULES)];
    if ((m = /^(\s*)(note)(?:(\s+)(for)(\s+)(\S+))?(\s*)("[^"]*"?)(.*)$/.exec(line)))
      return [[null, m[1]], ['kw', m[2]], [null, m[3]], ['kw', m[4]], [null, m[5]], ['fn', m[6]], [null, m[7]], ['str', m[8]], [null, m[9]]];
    if ((m = new RegExp(String.raw`^(\s*)(${ID}(?:~[^~]*~)?)(\s*)(:)(.*)$`, 'u').exec(line)) && !new RegExp(CLASS_REL, 'u').test(m[5].split('"')[0]))
      return [[null, m[1]], ...mmScan(m[2], CLASS_RULES), [null, m[3]], ['pun', m[4]], ...member(m[5])];
    return mmScan(line, CLASS_RULES);
  }
  const ER_REL = String.raw`[|}][|o](?:--|\.\.)[|o][|{]|\b(?:zero or one|zero or more|zero or many|one or more|one or many|many\(\d+\)|only one|optionally to|to|one|many|\d\+?)\b`;
  const ER_RULES = [MM_COM, MM_STR, [groups(['pun', 'str', 'pun']), R('(\\[)([^\\]]*)(\\]?)')], ['tag', R(String.raw`[|}][|o](?:--|\.\.)[|o][|{]`)], ['lit', R(ER_REL)], [groups(['pun', 'str']), R('(:)(.*)')], ['pun', R('[{}\\[\\]]')], ['fn', R(ID)]];
  function erLine(line, ctx) {
    let m;
    if (ctx === 'er.body') {
      if (/^\s*\}/.test(line)) return mmScan(line, [['pun', R('[{}]')]]);
      if ((m = /^(\s*)(\S+)(\s+)(\S+)((?:\s+(?:PK|FK|UK)(?:\s*,\s*(?:PK|FK|UK))*)?)(\s*)("[^"]*"?)?(.*)$/.exec(line)))
        return [[null, m[1]], ['attr', m[2]], [null, m[3]], [null, m[4]], ...mmScan(m[5], [['lit', R('PK|FK|UK')]]), [null, m[6]], ['str', m[7]], [null, m[8]]];
      return mmScan(line, [MM_COM, MM_STR]);
    }
    return common(line, 'er') || mmScan(line, ER_RULES);
  }
  const PIE_RULES = [MM_COM, MM_STR, ['kw', R('\\b(?:title|showData)\\b')], ['pun', R(':')], ['num', R('-?\\d+(?:\\.\\d+)?')]];
  function mmTokens(line, ctx) {
    const base = ctx.split('.')[0];
    let out;
    if (/^\s*%%/.test(line)) out = [['com', line]];
    else if (ctx === 'pre') out = preLine(line);
    else if (ctx === 'yaml') out = line.trim() === '---' ? [['pun', line]] : mmScan(line, [['attr', R(String.raw`[\w-]+(?=\s*:)`)], ['pun', R(':')], ['str', R('.+')]]);
    else if (base === 'flow') {
      let m;
      if ((m = /^(\s*)(subgraph)(?![\w-])(\s*)(.*)$/.exec(line)))
        out = [[null, m[1]], ['kw', m[2]], [null, m[3]], ...(new RegExp('^' + ID + String.raw`\s*[\[(]`, 'u').test(m[4]) ? flowLine(m[4], []) : [['str', m[4]]])];
      else if ((m = /^(\s*)(end)(\s*;?\s*)$/.exec(line))) out = [[null, m[1]], ['kw', m[2]], [null, m[3]]];
      else out = common(line, 'flow') || flowLine(line, []);
    }
    else if (base === 'seq') out = seqLine(line);
    else if (base === 'state') out = ctx === 'state.note' ? (/^\s*end\s+note/i.test(line) ? [[null, ws(line)], ['kw', line.trim()]] : [['str', line]]) : stateLine(line);
    else if (base === 'class') out = classLine(line, ctx);
    else if (base === 'er') out = erLine(line, ctx);
    else if (base === 'pie') out = mmScan(line, PIE_RULES);
    else out = tokens(line, 'mermaidFlat');
    return out.filter(t => t[1]);
  }
  // (long code is coloured again at every key anywhere in the page: the last ones are kept)
  const coloured = new Map();
  function highlight(code, name) {
    if (code.length < 400) return colour(code, name);
    const key = name + '\n' + code, had = coloured.get(key), html = had ?? colour(code, name);
    coloured.delete(key); coloured.set(key, html);
    if (coloured.size > 60) coloured.delete(coloured.keys().next().value);
    return html;
  }
  function colour(code, name) {
    return tokens(code, name).map(([c, t]) => (c ? `<span class="hl-${c}">${esc(t)}</span>` : esc(t))).join('');
  }

  /* ---------- Inline ---------- */
  function safeUrl(u, isImg) {
    u = (u || '').trim();
    const low = u.replace(/[\s\u0000-\u001f]/g, '').toLowerCase();
    if (/^(javascript|vbscript|file):/.test(low)) return '#';
    if (low.startsWith('data:') && !(isImg && /^data:image\/(png|gif|jpe?g|webp|avif|svg\+xml)[;,]/.test(low))) return '#';
    return u;
  }
  function link(href, textHtml, title) {
    const h = safeUrl(href);
    const ext = !h.startsWith('#');
    return `<a href="${esc(h)}"${dropped(href, h)}${title ? ` title="${esc(title)}"` : ''}${ext ? ' target="_blank" rel="noopener noreferrer"' : ''}>${textHtml}</a>`;
  }
  // img:<id> refers to an image stored in IndexedDB; the app fills in its src after rendering.
  // With opts.relImg (a folder workspace) a relative path is resolved by the app too (data-rel).
  // A path from the folder's top ("/images/a.png") counts as relative too; "//host/…" does not.
  let relImg = false;
  // With opts.edit, an address that was not let through is kept as text, for writing the Markdown again.
  let keepUrls = false;
  const dropped = (was, now) => (keepUrls && now === '#' && (was || '').trim() !== '#' ? ` data-dropped="${esc((was || '').trim())}"` : '');
  const image = (src, alt, title, size = '') => {
    const rel = (src || '').trim();
    const rest = `alt="${esc(alt)}"${title ? ` title="${esc(title)}"` : ''}${size} loading="lazy">`;
    if (relImg && rel && !/^(?:[a-z][\w+.-]*:|\/\/|#)/i.test(rel)) return `<img data-rel="${esc(rel)}" ${rest}`;
    const local = /^img:([\w-]+)$/.exec(rel);
    if (local) return `<img data-img="${esc(local[1])}" ${rest}`;
    const u = safeUrl(src, true);
    // A picture on another site is not loaded until the document allows it (resolveImages()).
    return `<img ${isRemote(u) ? 'data-remote' : 'src'}="${esc(u)}"${dropped(src, u)} ${rest}`;
  };
  // Would loading this address reach another site (or something here that is no picture)? Resolved the way the browser will (so `/\host`,
  // tabs and other tricks count), anything but this page's own site, data: and blob: is remote.
  function isRemote(u) {
    if (!u || u === '#') return false;
    let url;
    try { url = new URL(u, location.href); } catch { return true; }
    if (url.protocol === 'data:' || url.protocol === 'blob:') return false;
    if (url.protocol !== location.protocol || url.host !== location.host) return true;
    // This site's own addresses that are no pictures aren't asked for either: a page could have everyone
    // who reads it start an export.
    return !isImgName(url.pathname) && url.pathname !== '/api/site/raw';
  }
  // A file name a picture link or ![[embed]] points at (by extension; HEIC and TIFF too, which most browsers cannot show).
  const IMG_NAME = /\.(?:png|jpe?g|jfif|gif|webp|avif|svg|bmp|ico|apng|tiff?|heic|heif)$/i;
  const isImgName = t => IMG_NAME.test((t || '').trim().split(/[?#]/)[0]);
  // ![[picture.png]], ![[picture.png|300]], ![[picture.png|300x200]], ![[picture.png|alt text|300]] (Obsidian).
  function imgEmbed(t, opts) {
    let alt = '', size = '';
    for (const o of (opts || '').split('|').slice(1).map(x => x.trim()).filter(Boolean)) {
      const m = /^(\d+)(?:\s*x\s*(\d+))?$/i.exec(o);
      if (m) size = ` width="${m[1]}"${m[2] ? ` height="${m[2]}"` : ''}`; else alt = o;
    }
    const name = t.trim();
    return image(name, alt || name.replace(/^.*\//, ''), '', size);
  }

  // <destination> may hold spaces; a bare destination may not, except a picture's file name (RE_IMG_SP).
  const LINK_DEST = String.raw`\(\s*(?:<([^<>\n]*)>|([^\s<>()]*(?:\([^\s()]*\)[^\s<>()]*)*))(?:\s+(?:"([^"]*)"|'([^']*)'))?\s*\)`;
  const RE_IMG = new RegExp(String.raw`!\[([^\]]{0,2000})\]` + LINK_DEST, 'g');
  const RE_IMG_SP = new RegExp(String.raw`!\[([^\]]{0,2000})\]\(\s*([^\s<>()"'][^<>()"'\n]*?\.(?:png|jpe?g|jfif|gif|webp|avif|svg|bmp|ico|apng|tiff?|heic|heif))(?:\s+(?:"([^"]*)"|'([^']*)'))?\s*\)`, 'gi');
  const RE_LINK = new RegExp(String.raw`\[((?:[^\[\]]|\[[^\[\]]*\])*)\]` + LINK_DEST, 'g');
  const RE_REFLINK = /(!?)\[((?:[^\[\]]|\[[^\[\]]*\])*)\]\[([^\]]*)\]/g;
  const RE_SHORTREF = /(!?)\[((?:[^\[\]]|\[[^\[\]]*\])+)\](?![\[(])/g;

  // An address is written once and used any number of times: a long one would make a page of a few KB
  // as large as it likes. Ten times the page is plenty.
  const afford = (ref, ctx) => (ctx.room -= ref.href.length + ref.title.length) > 0;

  // Converts inline Markdown to HTML. Finished fragments are parked in `store` and
  // referenced by \u0000n\u0000 placeholders so later passes never touch them.
  function inl(s, ctx, store) {
    const ph = html => '\u0000' + (store.push(html) - 1) + '\u0000';
    // Addresses, titles, alt texts and the like go into attributes, where a parked fragment's HTML must
    // never end up, and an address is checked as it will be, not with parts still parked (`java\script\:`
    // is a scheme): there, a fragment counts as its text.
    const plain = t => { for (let guard = 0; t && t.includes('\u0000') && guard < 20; guard++) t = t.replace(/\u0000(\d+)\u0000/g, (_, i) => textOf(store[+i])); return t && t.replace(/\u0000/g, ''); };
    const lnk = (href, html, title) => ph(link(plain(href), html, plain(title)));
    const img = (src, alt, title) => ph(image(plain(src), plain(alt), plain(title)));
    // Escapes and code spans in one pass: a backslash before a backtick makes it text, one inside code is text itself.
    s = s.replace(/\\([!"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~])|(`+)([^`]|[^`][\s\S]*?[^`])\2(?!`)/g, (_, e, t, c) => {
      if (e) return ph(esc(e));
      c = c.replace(/\n/g, ' ');
      if (/^ .* $/.test(c) && c.trim()) c = c.slice(1, -1);
      return ph(`<code>${esc(c)}</code>`);
    });
    // [^id] footnote references (only when the note is defined), numbered by first use
    if (ctx.fn && s.includes('[^')) s = s.replace(/\[\^([^\]\s]+)\]/g, (all, id) => {
      const k = id.toLowerCase();
      if (!ctx.fn.defs[k]) return all;
      const n = ctx.fn.num[k] ??= ctx.fn.order.push(k);
      const r = ctx.fn.refs[k] = (ctx.fn.refs[k] || 0) + 1;
      return ph(`<sup class="fnref"${note(ctx, 'fn', id)} id="fnref-${n}${r > 1 ? '-' + r : ''}"><a href="#fn-${n}" aria-label="Footnote ${n}">${n}</a></sup>`);
    });
    // [[Title]] / [[Title|label]] links to other documents, [[Title#Heading]] to a section of one and
    // [[#Heading]] to a section of this one. A ![[embed]] inside other text is shown as a link.
    s = s.replace(/!\[\[([^\[\]|\n]+?)((?:\|[^\[\]|\n]*)*)\]\]/g, (all, t, o) => (isImgName(plain(t)) ? ph(imgEmbed(plain(t), plain(o))) : all));
    s = s.replace(/!?\[\[([^\[\]|\n]+?)(?:\|([^\[\]\n]+?))?\]\]/g, (all, t, label) => {
      const w = wikiTarget(plain(t), ctx.wiki);
      if (!w) return all;
      const { title, head } = w;
      const ok = !title || (ctx.wiki ? ctx.wiki(title, head) : true);
      const show = label ? label.trim() : head ? (title ? `${title} › ${head}` : head) : title;
      const tip = ok ? (head ? `${title || 'This document'} › ${head}` : title) : ctx.wiki && head && ctx.wiki(title) ? `No heading “${head}” in “${title}”` : `Create “${title}”`;
      return ph(`<a class="wikilink${ok ? '' : ' missing'}" href="#" data-wl="${esc(title)}"${head ? ` data-wh="${esc(head)}"` : ''} title="${esc(tip)}">${esc(show)}</a>`);
    });
    s = s.replace(/<((?:https?|mailto|ftp):[^\s<>]+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+)>/gi,
      (_, u) => lnk(/^[a-z]+:/i.test(u) ? u : 'mailto:' + u, esc(u)));
    s = s.replace(RE_IMG, (_, alt, a, b, t1, t2) => img(a ?? b, alt, t1 || t2));
    s = s.replace(RE_IMG_SP, (_, alt, src, t1, t2) => img(src, alt, t1 || t2));
    s = s.replace(RE_LINK, (_, text, a, b, t1, t2) => lnk(a ?? b, inl(text, ctx, store), t1 || t2));
    s = s.replace(RE_REFLINK, (all, bang, text, id) => {
      const ref = ctx.refs[(id || text).toLowerCase().trim().replace(/\s+/g, ' ')];
      if (!ref || !afford(ref, ctx)) return all;
      return bang ? img(ref.href, text, ref.title) : lnk(ref.href, inl(text, ctx, store), ref.title);
    });
    s = s.replace(RE_SHORTREF, (all, bang, text) => {
      const ref = ctx.refs[text.toLowerCase().trim().replace(/\s+/g, ' ')];
      if (!ref || !afford(ref, ctx)) return all;
      return bang ? img(ref.href, text, ref.title) : lnk(ref.href, inl(text, ctx, store), ref.title);
    });
    s = esc(s);
    s = s.replace(/(^|[\s(]|&quot;|&#39;)((?:https?:\/\/|www\.)(?:(?!&(?:quot|#39|lt|gt);)[^\s\u0000])*[^\s\u0000.,:;"'!?\]*_~&])/g, (_, pre, u) => {
      let tail = '';
      for (;;) {
        const c = u[u.length - 1];
        if (c === ')' && (u.match(/\)/g) || []).length > (u.match(/\(/g) || []).length) { tail = c + tail; u = u.slice(0, -1); }
        else if (/[.,:;!?*_~]/.test(c)) { tail = c + tail; u = u.slice(0, -1); }
        else break;
      }
      const raw = u.replace(/&amp;/g, '&');
      return pre + ph(link(raw.startsWith('www.') ? 'https://' + raw : raw, u)) + tail;
    });
    if (!ctx.noTags && s.includes('#')) s = tagsIn(s, ph);
    s = pairs(s, /\*\*\*(?=\S)/g, /\S\*\*\*/g, '<strong><em>', '</em></strong>');
    s = pairs(s, /\*\*(?=\S)/g, /\S\*\*/g, '<strong>', '</strong>');
    s = pairs(s, /(^|[^\w])__(?=\S)/g, /\S__(?!\w)/g, '<strong>', '</strong>');
    s = pairs(s, /\*(?=[^\s*])/g, /[^\s*]\*/g, '<em>', '</em>');
    s = pairs(s, /(^|[^\w])_(?=[^\s_])/g, /[^\s_]_(?!\w)/g, '<em>', '</em>');
    s = pairs(s, /~~(?=\S)/g, /\S~~/g, '<del>', '</del>');
    s = pairs(s, /==(?=[^\s=])/g, /[^\s=]==/g, '<mark>', '</mark>');
    s = s.replace(/(?: {2,}|\\)\n/g, '<br>\n');
    return s;
  }
  // What stands between marks, in tags: `open` is the mark before it (after m[1], if any), `close` its last
  // character and the mark after it. Where no mark closes any more, none that opens later is closed
  // either: thousands of them don't each look through the rest of the text.
  function pairs(s, open, close, before, after) {
    let out = '', at = 0, m;
    while ((m = open.exec(s))) {
      const from = close.lastIndex = open.lastIndex, c = close.exec(s);
      if (!c) break;
      out += s.slice(at, m.index) + (m[1] || '') + before + s.slice(from, c.index + 1) + after;
      at = open.lastIndex = close.lastIndex;
    }
    return at ? out + s.slice(at) : s;
  }
  // #tags (not in headings, code or URLs); need at least one letter so "#1" stays text.
  const RE_TAG = /(^|[\s(])#([\p{L}\p{N}_](?:[\p{L}\p{N}_\/-]*[\p{L}\p{N}_])?)/gu;
  function tagsIn(s, ph) {
    return s.replace(RE_TAG, (all, pre, t) => (/\p{L}/u.test(t)
      ? pre + ph(`<span class="tag" role="button" tabindex="0" data-tag="${esc(t.toLowerCase())}">#${t}</span>`) : all));
  }
  // Text that means the same wherever it stands (no notes, page links or links by reference) is only worked
  // out once: a page is parsed again at every key, and nearly all of it is as it was. Two maps: what isn't
  // asked for while the newer one fills up is forgotten.
  const KEPT = 6000;
  let kept = new Map(), older = new Map();
  const MAX_TEXT = 50000, DATA_URI = /data:image\/[^\s)>"']*/g;
  function inline(src, ctx) {
    // One paragraph of more than 50 KB (pictures written into it aside) is no text anybody wrote: shown as it is.
    if (src.length > MAX_TEXT && src.replace(DATA_URI, '').length > MAX_TEXT) return esc(src);
    const alone = !src.includes('[') || (!src.includes('[^') && !src.includes('[[') && !hasAny(ctx.refs));
    if (!alone || src.length > 5000) return inlineNow(src, ctx);
    const key = (ctx.noTags ? 1 : 0) + (relImg ? 2 : 0) + (keepUrls ? 4 : 0) + src;
    let html = kept.get(key);
    if (html !== undefined) return html;
    html = older.get(key) ?? inlineNow(src, ctx);
    if (kept.size >= KEPT) { older = kept; kept = new Map(); }
    kept.set(key, html);
    return html;
  }
  const hasAny = o => { for (const k in o) return true; return false; };
  function inlineNow(src, ctx) {
    const store = [];
    let s = inl(src, ctx, store);
    for (let guard = 0; s.includes('\u0000') && guard < 20; guard++) s = s.replace(/\u0000(\d+)\u0000/g, (_, i) => store[+i]);
    return s;
  }

  /* ---------- Blocks ---------- */
  // opts.edit (the Visual view): what the HTML would lose and mdwrite.js needs to write the Markdown
  // again, as attributes. Everything else (which of * and _, line breaks, padding) it takes from the source.
  const note = (ctx, name, v) => (ctx.edit ? ` data-${name}="${esc(v)}"` : '');
  const textOf = html => html.replace(/<[^>]+>/g, '').replace(/&(amp|lt|gt|quot|#39);/g, (_, e) => ({ amp: '&', lt: '<', gt: '>', quot: '"', '#39': "'" })[e]);
  // [[…]] text -> { title, head }: the part before the first # names the document (empty: this one),
  // the rest a heading. A title that itself contains # (an existing "C# notes") wins over the split.
  function wikiTarget(t, wiki) {
    const raw = t.trim(), k = raw.indexOf('#');
    if (k < 0 || (k > 0 && wiki && wiki(raw))) return raw ? { title: raw, head: '' } : null;
    const title = raw.slice(0, k).trim(), head = raw.slice(k + 1).trim();
    return title || head ? { title, head } : null;
  }
  function slug(text, ctx) {
    let base = text.toLowerCase().trim().replace(/[^\p{L}\p{N}\s-]/gu, '').replace(/\s+/g, '-') || 'section';
    let s = base, n = ctx.slugs[base] || 1;      // (the number to try next: hundreds may have the same title)
    while (ctx.slugs[s]) s = `${base}-${n++}`;
    ctx.slugs[base] = n; ctx.slugs[s] ||= 1;
    return s;
  }
  function heading(level, text, ctx, ln, attr) {
    ctx.noTags = true;
    const html = inline(text.trim(), ctx);
    ctx.noTags = false;
    const plain = textOf(html.replace(/<sup class="fnref"[\s\S]*?<\/sup>/g, '')).trim();
    const id = slug(plain, ctx);
    ctx.headings.push({ level, text: plain || 'Untitled section', id, line: ln });
    return `<h${level} id="h-${id}"${attr}>${html}</h${level}>\n`;
  }
  function isBlockStart(l) {
    if (RE.atx.test(l) || RE.hr.test(l) || RE.quote.test(l) || RE.fence.test(l)) return true;
    const m = l.match(RE.list);
    return !!(m && m[1].length < 4 && m[4] && m[4].trim() && (!/\d/.test(m[2]) || parseInt(m[2], 10) === 1));
  }
  // Where the cells of a table row are separated: every | but an escaped one or one in a code span.
  function cellBars(s) {
    const out = [];
    for (let k = 0; k < s.length; k++) {
      const c = s[k];
      if (c === '\\' && (s[k + 1] === '|' || s[k + 1] === '`' || (s[k + 1] === '\\' && s[k + 2] !== '|'))) k++;
      else if (c === '`') {
        const run = /^`+/.exec(s.slice(k))[0], m = new RegExp('(?<!`)' + run + '(?!`)').exec(s.slice(k + run.length));
        k += run.length - 1 + (m ? m.index + run.length : 0);     // (a run without its partner is text)
      }
      else if (c === '|') out.push(k);
    }
    return out;
  }
  // The cells' source, still with its escapes.
  function rowCells(row) {
    const s = row.trim(), bars = cellBars(s);
    if (bars[0] !== 0) bars.unshift(-1);
    if (bars[bars.length - 1] !== s.length - 1 || bars.length === 1) bars.push(s.length);
    return bars.slice(1).map((b, k) => s.slice(bars[k] + 1, b).trim());
  }
  const splitRow = row => rowCells(row).map(c => c.replace(/\\\|/g, '|'));

  // Quotes, lists, callouts and notes within each other: past this many (a line of "- - - - …") what is
  // inside is shown as it is written, so that no page can use up the browser's stack.
  const MAX_NEST = 60, MAX_ADDED = 20000;
  function blocks(lines, lns, ctx, top) {
    if (ctx.nest >= MAX_NEST) return `<p>${esc(lines.join('\n').trim())}</p>\n`;
    ctx.nest++;
    try { return blocksIn(lines, lns, ctx, top); } finally { ctx.nest--; }
  }
  function blocksIn(lines, lns, ctx, top) {
    let out = '', i = 0, m;
    const n = lines.length;
    const attr = k => (top ? ` data-line="${lns[k]}"` : '');
    while (i < n) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }
      if (top) { ctx.cuts.push(out.length); ctx.starts.push(i); }   // where each top-level block starts (parse()'s `parts`)

      // Fenced code
      if ((m = line.match(RE.fence)) && !(m[2][0] === '`' && m[3].includes('`'))) {
        const ind = m[1].length, fence = m[2], info = m[3].trim(), start = i, body = [];
        const strip = new RegExp('^ {0,' + ind + '}');
        let closed = false;
        i++;
        while (i < n) {
          const c = lines[i].match(/^ {0,3}(`{3,}|~{3,})[ \t]*$/);
          if (c && c[1][0] === fence[0] && c[1].length >= fence.length) { i++; closed = true; break; }
          body.push(lines[i].replace(strip, ''));
          i++;
        }
        const lng = fenceLang(info);
        // Diagram: the app draws it into this placeholder with renderDiagrams().
        const raw = () => lines.slice(start, i).join('\n') + (closed ? '' : '\n' + fence);
        if (lng === 'mermaid') { out += `<div class="mmd"${attr(start)}${ctx.edit ? note(ctx, 'md', raw()) : ''} data-ln="${lns[start] + 1}" data-src="${esc(body.join('\n'))}"></div>\n`; continue; }
        out += `<div class="codeblock"${attr(start)}${note(ctx, 'info', info)}><div class="cb-bar">${lng ? `<span class="cb-lang">${esc(lng)}</span>` : ''}` +
          `<button type="button" class="cb-copy" data-copy>Copy</button></div><pre><code${lng ? ` class="language-${esc(lng)}"` : ''}>` +
          `${(ctx.code += body.join('\n').length) > MAX_COLOURED ? esc(body.join('\n')) : highlight(body.join('\n'), lng)}</code></pre></div>\n`;
        continue;
      }
      // ATX heading
      if ((m = line.match(RE.atx))) { out += heading(m[1].length, m[2] || '', ctx, lns[i], attr(i)); i++; continue; }
      // Horizontal rule
      if (RE.hr.test(line)) { out += `<hr${attr(i)}>\n`; i++; continue; }
      // Blockquote
      if (RE.quote.test(line)) {
        const start = i, inner = [], innerLn = [];
        while (i < n) {
          const l = lines[i];
          if (RE.quote.test(l)) { inner.push(l.replace(RE.quote, '')); innerLn.push(lns[i]); i++; }
          else if (l.trim() && inner.length && inner[inner.length - 1].trim() && !isBlockStart(l)) { inner.push(l); innerLn.push(lns[i]); i++; }
          else break;
        }
        // GitHub-style callout: > [!NOTE] optional title. As in Obsidian, [!NOTE]- folds (starts closed)
        // and [!NOTE]+ folds starting open: a <details> whose <summary> is the title.
        const co = inner[0].match(/^ {0,3}\[!(note|tip|important|warning|caution)\]([+-]?)[ \t]*(.*)$/i);
        if (co) {
          const kind = co[1].toLowerCase(), title = co[3].trim() ? inline(co[3].trim(), ctx) : kind[0].toUpperCase() + kind.slice(1);
          const body = `<div class="callout-body">${blocks(inner.slice(1), innerLn.slice(1), ctx, false)}</div>`;
          out += co[2]
            ? `<details class="callout callout-${kind}"${attr(start)}${note(ctx, 'fold', co[2])}${co[2] === '+' ? ' open' : ''}><summary class="callout-title">${CALLOUT_ICONS[kind]}<span>${title}</span></summary>${body}</details>\n`
            : `<div class="callout callout-${kind}"${attr(start)}><div class="callout-title">${CALLOUT_ICONS[kind]}<span>${title}</span></div>${body}</div>\n`;
          continue;
        }
        out += `<blockquote${attr(start)}>\n${blocks(inner, innerLn, ctx, false)}</blockquote>\n`;
        continue;
      }
      // Table
      if (line.includes('|') && i + 1 < n && RE.tableDelim.test(lines[i + 1]) && lines[i + 1].includes('-')) {
        const head = splitRow(line), delim = splitRow(lines[i + 1]);
        if (head.length === delim.length) {
          const align = delim.map(d => d.startsWith(':') && d.endsWith(':') ? 'center' : d.endsWith(':') ? 'right' : d.startsWith(':') ? 'left' : '');
          const cell = (tag, c, k) => `<${tag}${align[k] ? ` style="text-align:${align[k]}"` : ''}>${inline(c, ctx)}</${tag}>`;
          const start = i;
          let html = `<div class="table-wrap"${attr(start)}${ctx.edit ? ` data-ln="${lns[start] + 1}"` : ''}><table><thead><tr>${head.map((c, k) => cell('th', c, k)).join('')}</tr></thead><tbody>`;
          i += 2;
          while (i < n && lines[i].trim() && (lines[i].includes('|') || !isBlockStart(lines[i])) && !RE.fence.test(lines[i]) && !RE.quote.test(lines[i])) {
            const row = splitRow(lines[i]);
            if (row.length > head.length) ctx.cut.add(lns[i]);     // cells past the last column are not shown
            // Cells a row leaves out are added, up to a point: a wide table with many short rows would become millions.
            const wide = row.length < head.length && (ctx.cells += head.length - row.length) > MAX_ADDED ? row.length : head.length;
            html += '<tr>' + head.slice(0, wide).map((_, k) => cell('td', row[k] || '', k)).join('') + '</tr>';
            i++;
          }
          out += html + '</tbody></table></div>\n';
          continue;
        }
      }
      // Indented code
      if (RE.indented.test(line)) {
        const start = i, body = [];
        while (i < n && (RE.indented.test(lines[i]) || !lines[i].trim())) { body.push(lines[i].replace(RE.indented, '')); i++; }
        while (body.length && !body[body.length - 1].trim()) body.pop();
        out += `<div class="codeblock"${attr(start)}${note(ctx, 'info', '')}${note(ctx, 'indented', '1')}><div class="cb-bar"><button type="button" class="cb-copy" data-copy>Copy</button></div><pre><code>${esc(body.join('\n'))}</code></pre></div>\n`;
        continue;
      }
      // List
      if (RE.list.test(line)) { const r = list(lines, lns, i, ctx, top); out += r.html; i = r.next; continue; }
      // [TOC]: filled in with the document's headings once they are all known
      if (top && /^ {0,3}\[toc\][ \t]*$/i.test(line)) { out += `<nav class="toc"${attr(i)} aria-label="Contents">\u0002TOC\u0002</nav>\n`; i++; continue; }
      // Definition list: term line(s), then lines starting with ": "
      if (dlAt(lines, i)) { const r = defList(lines, lns, i, ctx, attr(i)); out += r.html; i = r.next; continue; }
      // Paragraph (possibly a setext heading)
      const start = i, para = [];
      let done = false;
      while (i < n) {
        const l = lines[i];
        if (!l.trim()) break;
        if (para.length) {
          if (RE.setext1.test(l) || RE.setext2.test(l)) {
            out += heading(RE.setext1.test(l) ? 1 : 2, para.join(' '), ctx, lns[start], attr(start));
            i++; done = true; break;
          }
          if (isBlockStart(l)) break;
          if (l.includes('|') && i + 1 < n && RE.tableDelim.test(lines[i + 1]) && lines[i + 1].includes('-')) break;
        }
        para.push(l.replace(/^ +/, ''));
        i++;
      }
      const em = !done && para.length === 1 && ctx.embed && /^!\[\[([^\[\]|\n]+?)(?:\|[^\[\]\n]*)?\]\]\s*$/.exec(para[0]);
      const et = em && !isImgName(em[1]) && wikiTarget(em[1], ctx.wiki);
      if (et && et.title) {
        out += `<div class="embed"${attr(start)}${note(ctx, 'md', para[0].trim())}${note(ctx, 'ln', lns[start] + 1)}>${ctx.embed(et.title, et.head)}</div>\n`;
        keepUrls = ctx.edit;                      // (embedding parsed another document)
        continue;
      }
      if (!done && para.length) out += `<p${attr(start)}>${inline(para.join('\n').replace(/[ \t]+$/, ''), ctx)}</p>\n`;
    }
    return out;
  }

  // Definition lists (PHP Markdown Extra / Pandoc): one to three term lines, each definition on a line
  // starting with ": "; a definition goes on over lines that are indented, or that are not followed by
  // another definition (which would make them the next term). A blank line may separate entries.
  const RE_DD = /^ {0,3}:[ \t]+\S/;
  function dlAt(lines, i) {
    if (!lines[i].trim() || RE_DD.test(lines[i]) || isBlockStart(lines[i])) return false;
    for (let j = i + 1; j < lines.length && j <= i + 3; j++) {
      if (RE_DD.test(lines[j])) return true;
      if (!lines[j].trim() || isBlockStart(lines[j])) return false;
    }
    return false;
  }
  function defList(lines, lns, i, ctx, at) {
    const n = lines.length, from = i;
    let html = '';
    for (;;) {
      while (i < n && !RE_DD.test(lines[i])) { html += `<dt>${inline(lines[i].trim(), ctx)}</dt>`; i++; }
      while (i < n && RE_DD.test(lines[i])) {
        const body = [lines[i].replace(/^ {0,3}:[ \t]+/, '')];
        i++;
        while (i < n && lines[i].trim() && !RE_DD.test(lines[i]) && !isBlockStart(lines[i]) && (/^\s{2,}/.test(lines[i]) || !(i + 1 < n && RE_DD.test(lines[i + 1])))) {
          body.push(lines[i].trim()); i++;
        }
        html += `<dd>${inline(body.join('\n'), ctx)}</dd>`;
      }
      let k = i;
      while (k < n && !lines[k].trim()) k++;
      if (k < n && k > i && dlAt(lines, k)) { i = k; continue; }
      if (k < n && k === i && dlAt(lines, k)) continue;
      break;
    }
    return { html: `<dl${at}${ctx.edit ? note(ctx, 'raw', lines.slice(from, i).join('\n')) : ''}${note(ctx, 'ln', lns[from] + 1)}>${html}</dl>\n`, next: i };
  }

  function list(lines, lns, i, ctx, top) {
    const n = lines.length;
    const first = lines[i].match(RE.list);
    const ordered = /\d/.test(first[2]);
    const delim = first[2].slice(-1);
    const baseIndent = first[1].length;
    const sameType = m => (/\d/.test(m[2]) === ordered) && m[2].slice(-1) === delim;
    const items = [];
    let cur = null, prevBlank = false, loose = false;
    const startLine = i;
    while (i < n) {
      const l = lines[i];
      if (!l.trim()) { if (cur) { cur.lines.push(l.slice(cur.contentIndent)); cur.lns.push(lns[i]); } prevBlank = true; i++; continue; }
      const m = l.match(RE.list);
      const ind = l.match(/^ */)[0].length;
      if (cur && (ind >= cur.contentIndent || (m && ind > cur.markerIndent))) {
        if (prevBlank && !m) loose = true;
        cur.lines.push(l.slice(Math.min(ind, cur.contentIndent))); cur.lns.push(lns[i]);
        prevBlank = false; i++; continue;
      }
      if (m && sameType(m) && ind <= baseIndent + 3 && !RE.hr.test(l)) {
        if (cur && prevBlank) loose = true;
        let spaces = m[3] ? m[3].length : 1;
        if (spaces > 4) spaces = 1;
        cur = { mark: m[2] + ' '.repeat(spaces), markerIndent: ind, contentIndent: ind + m[2].length + spaces, lines: [m[4] || ''], lns: [lns[i]] };
        items.push(cur);
        prevBlank = false; i++; continue;
      }
      if (cur && !prevBlank && !isBlockStart(l) && !m) { cur.lines.push(l.trim()); cur.lns.push(lns[i]); i++; continue; }
      break;
    }
    const start = ordered ? parseInt(first[2], 10) : 1;
    const hasTask = items.some(it => /^\[[ xX]\](?:[ \t]|$)/.test(it.lines[0]));
    const tag = ordered ? 'ol' : 'ul';
    const cls = [loose && 'loose', hasTask && 'tasks'].filter(Boolean).join(' ');
    let html = `<${tag}${cls ? ` class="${cls}"` : ''}${ordered && start !== 1 ? ` start="${start}"` : ''}${top ? ` data-line="${lns[startLine]}"` : ''}>\n`;
    for (const it of items) {
      let body = it.lines;
      const tm = body[0].match(/^\[([ xX])\](?:[ \t]+|$)/);
      if (tm) {
        const checked = tm[1] !== ' ';
        body = [body[0].slice(tm[0].length), ...body.slice(1)];
        html += `<li class="task${checked ? ' done' : ''}"${note(ctx, 'mark', it.mark)}><input type="checkbox" data-line="${it.lns[0]}"${checked ? ' checked' : ''} aria-label="Toggle task">` +
          blocks(body, it.lns, ctx, false) + '</li>\n';
      } else {
        html += `<li${note(ctx, 'mark', it.mark)}>` + blocks(body, it.lns, ctx, false) + '</li>\n';
      }
    }
    return { html: html + `</${tag}>\n`, next: i };
  }

  const CALLOUT_ICONS = {
    note: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>',
    tip: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/></svg>',
    important: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-5 4zM12 7v4M12 14h.01"/></svg>',
    warning: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10.3 3.9 2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01"/></svg>',
    caution: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 3h8l5 5v8l-5 5H8l-5-5V8zM12 8v4M12 16h.01"/></svg>',
  };
  // opts.wiki(title) -> whether a [[link]] target exists (missing ones are styled as such).
  // YAML front matter: `---` on the first line, closed by `---` or `...`, whose first line reads as
  // YAML (key:, a list item or a comment), so a document that opens with a divider keeps it.
  // Returns the closing line's index, or -1.
  function frontMatter(lines) {
    if (!/^---[ \t]*$/.test(lines[0] || '')) return -1;
    for (let i = 1; i < lines.length; i++) {
      if (!/^(?:---|\.\.\.)[ \t]*$/.test(lines[i])) continue;
      const first = lines.slice(1, i).find(l => l.trim());
      return first && /^\s*(?:#|- |[^\s:#][^:]*:(?:\s|$))/.test(first) ? i : -1;
    }
    return -1;
  }
  // Comments on the page (comments.js) are kept in the file, in an HTML comment that other tools don't show:
  // from a line `<!-- comments` to a line `-->`, outside of code blocks. [{a, b}], first and last line.
  function commentBlocks(lines) {
    const out = [];
    let fence = null, b = -1;                     // b: the next line that closes one
    if (!lines.some(l => l.startsWith('<!-- comments'))) return out;
    const last = new Map();                       // by kind of fence the last line that closes one
    const closed = () => {
      let k = last.get(fence);
      if (k === undefined) { const re = new RegExp(`^ {0,3}${fence[0]}{${fence.length},}[ \\t]*$`); for (k = lines.length - 1; k >= 0 && !re.test(lines[k]);) k--; last.set(fence, k); }
      return k;
    };
    for (let i = frontMatter(lines) + 1; i < lines.length; i++) {
      const l = lines[i], m = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(l), ends = k => { const c = /^ {0,3}(`{3,}|~{3,})[ \t]*$/.exec(lines[k]); return c && c[1][0] === fence[0] && c[1].length >= fence.length; };
      if (/^<!-- comments[ \t]*$/.test(l)) {
        if (b <= i) for (b = i + 1; b < lines.length && !/^-->[ \t]*$/.test(lines[b]);) b++;
        // (a code block only just begun above them, and not closed below, doesn't make them code)
        if (b < lines.length && !(fence && closed() > i)) { out.push({ a: i, b }); i = b; fence = null; continue; }
      }
      if (fence) { if (ends(i)) fence = null; }
      else if (m && !(m[1][0] === '`' && m[2].includes('`'))) fence = m[1];
    }
    return out;
  }
  // A code block that opens on a list item's first line (`- ```js`): its last line, or -1. It ends with its
  // fence, or with its item. (Its closing fence must not be taken for one that opens.)
  function itemFence(lines, i) {
    const m = /^( {0,3}(?:(?:[-*+]|\d{1,9}[.)]) +)+)(?:\[[ xX]\] +)?(`{3,}(?!.*`)|~{3,})/.exec(lines[i]);
    if (!m) return -1;
    for (let j = i + 1; j < lines.length; j++) {
      const l = lines[j], c = /^ *(`{3,}|~{3,})[ \t]*$/.exec(l);
      if (l.trim() && /^ */.exec(l)[0].length < m[1].length) return j - 1;
      if (c && c[1][0] === m[2][0] && c[1].length >= m[2].length) return j;
    }
    return lines.length - 1;
  }
  // Top-level fenced code blocks, by the same rules as parse(): [{a, b, open, fence, info}] with a the
  // opening line and b the closing one (the last line while unclosed). Front matter is skipped.
  // Everything outside the parser that needs to know what is code (titles, tags, links, Enter, the
  // diagram scanner) uses this, so the editor never disagrees with the preview.
  function fences(lines) {
    const out = [];
    let f = null;
    for (let i = frontMatter(lines) + 1; i < lines.length; i++) {
      const z = f ? -1 : itemFence(lines, i);
      if (z >= 0) { i = z; continue; }
      const m = lines[i].match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
      if (!m) continue;
      if (!f) { if (!(m[1][0] === '`' && m[2].includes('`'))) f = { a: i, fence: m[1], info: m[2] }; }
      else if (m[1][0] === f.fence[0] && m[1].length >= f.fence.length && !m[2].trim()) { f.b = i; out.push(f); f = null; }
    }
    // (the page's comments behind one that isn't closed are not in it)
    if (f) { const c = commentBlocks(lines).find(x => x.a > f.a); f.b = c ? c.a - 1 : lines.length - 1; f.open = true; out.push(f); }
    return out;
  }
  // Per line: true inside a fence (its body and its fence lines), and in the page's comments: neither is its text.
  function codeLines(lines) {
    const code = new Array(lines.length).fill(false);
    for (const f of [...fences(lines), ...commentBlocks(lines)]) code.fill(true, f.a, f.b + 1);
    return code;
  }
  // Headings that are underlined: [{k: the first line, u: the underline, level}], as blocksIn() reads them outside lists and
  // quotes. `stop`: says of a line that nothing goes on over it.
  function underlined(lines, code = codeLines(lines), stop = null) {
    const out = [];
    let s = -1;                                 // where the paragraph that may be one starts; -2: in something else until a blank line
    for (let i = frontMatter(lines) + 1; i < lines.length; i++) {
      const l = lines[i];
      if (!l.trim() || code[i] || (stop && stop(l)) || RE.atx.test(l) || /^ {0,3}\[\^[^\]\s]+\]:/.test(l) || RE.refDef.test(l)) { s = -1; continue; }
      if (s === -2) { if (/^\S/.test(l) && RE.hr.test(l)) s = -1; continue; }
      if (s >= 0 && /^[=-]/.test(l)) {
        const level = RE.setext1.test(l) ? 1 : RE.setext2.test(l) ? 2 : 0;
        if (level) { out.push({ k: s, u: i, level }); s = -1; continue; }
      }
      if (RE.hr.test(l)) { s = -1; continue; }
      const next = lines[i + 1], row = l.includes('|') && next !== undefined && RE.tableDelim.test(next) && next.includes('-');
      if (s < 0 || row) {
        if (/^\s/.test(l) || RE.quote.test(l) || RE.list.test(l) || (row && splitRow(l).length === splitRow(next).length) || dlAt(lines, i)) s = -2;
        else s = /^\[toc\][ \t]*$/i.test(l) ? -1 : i;
      } else if (isBlockStart(l)) s = -2;
    }
    return out;
  }
  // A fence's language: the first word of its info string, lower case, braces dropped (```{js}).
  const fenceLang = info => (info.trim().split(/\s+/)[0] || '').toLowerCase().replace(/^\{|\}$/g, '');
  // opts.at: the document's line that src begins at, to parse one block of it (with opts.defs) as it stands there.
  function parse(src, opts = {}) {
    const from0 = opts.at || 0;
    // NUL and U+0002 mark places in the HTML while it is made (inl(), [TOC]): never the document's own.
    const lines = src.replace(/[\u0000\u0002]/g, '\ufffd').replace(/\r\n?/g, '\n').split('\n').map(l => l.replace(/^\t+/, t => '    '.repeat(t.length)));
    // Front matter is not shown (its lines are blanked, so data-line numbers stay right).
    if (!from0) for (const c of commentBlocks(lines)) {
      if (lines.slice(c.b + 1).some(l => l.trim())) { lines.fill('', c.a, c.b + 1); continue; }
      for (lines.length = c.a; lines.length > 1 && !lines[lines.length - 1].trim();) lines.pop();      // (at the end: no more lines)
    }
    if (!from0) for (let k = frontMatter(lines); k >= 0; k--) lines[k] = '';
    const names = () => Object.create(null);   // keyed by what the document says: `constructor` is a name like any other
    const ctx = { refs: names(), headings: [], slugs: names(), wiki: opts.wiki, embed: opts.embed, fn: { defs: names(), order: [], refs: names(), num: names() }, cuts: [], starts: [], nest: 0, edit: !!opts.edit,
      room: Math.max(1e6, 10 * src.length), code: 0, cells: 0,   // how much references, coloured code and missing cells took
      cut: new Set() };                           // lines holding something no block shows: definitions, too many cells
    // opts.defs: another parse's link and footnote definitions (its `defs`), to render one block of that text alone.
    if (opts.defs) { Object.assign(ctx.refs, opts.defs.refs); Object.assign(ctx.fn.defs, opts.defs.notes); ctx.fn.order = opts.defs.order.slice(); ctx.fn.order.forEach((k, i) => { ctx.fn.num[k] = i + 1; }); }
    relImg = !!opts.relImg;
    keepUrls = !!opts.edit;
    let fence = null;
    for (let i = 0; i < lines.length; i++) {
      const l = lines[i];
      const f = l.match(/^ {0,3}(`{3,}(?!.*`)|~{3,})/);
      if (f) {
        if (!fence) fence = f[1];
        else if (f[1][0] === fence[0] && f[1].length >= fence.length && /^ {0,3}[`~]+[ \t]*$/.test(l)) fence = null;
        continue;
      }
      if (fence) continue;
      const z = itemFence(lines, i);
      if (z >= 0) { i = z; continue; }
      // Footnote definition: [^id]: text, continued by lines indented 4+ spaces
      const fd = l.match(/^ {0,3}\[\^([^\]\s]+)\]:[ \t]?(.*)$/);
      if (fd) {
        const body = [fd[2]], from = i;
        let j = i + 1;
        while (j < lines.length && (/^ {4}/.test(lines[j]) || (!lines[j].trim() && j + 1 < lines.length && /^ {4}\S/.test(lines[j + 1])))) { body.push(lines[j].replace(/^ {4}/, '')); j++; }
        const k = fd[1].toLowerCase();
        if (!ctx.fn.defs[k]) ctx.fn.defs[k] = { lines: body, line: from };
        for (let x = from; x < j; x++) { if (lines[x].trim()) ctx.cut.add(x); lines[x] = ''; }
        i = j - 1;
        continue;
      }
      const m = l.match(RE.refDef);
      if (m) {
        const key = m[1].toLowerCase().trim().replace(/\s+/g, ' ');
        if (!ctx.refs[key]) ctx.refs[key] = { href: m[2], title: m[3] || m[4] || m[5] || '' };
        lines[i] = ''; ctx.cut.add(i);
      }
    }
    let html = blocks(lines, lines.map((_, i) => i + from0), ctx, true), notes = '';
    // opts.parts: the top-level blocks' HTML one by one as well (the preview patches only those that changed).
    const cuts = ctx.cuts;
    let shown = opts.edit ? cuts.map((c, k) => html.slice(c, k + 1 < cuts.length ? cuts[k + 1] : html.length)) : null;
    let parts = opts.parts ? cuts.map((c, k) => html.slice(c, k + 1 < cuts.length ? cuts[k + 1] : html.length)).filter(x => x.trim()) : null;
    // Footnotes in order of first reference (notes may reference further notes).
    if (ctx.fn.order.length && !opts.defs) {
      let items = '';
      for (let k = 0; k < ctx.fn.order.length; k++) {
        const d = ctx.fn.defs[ctx.fn.order[k]], n = k + 1;
        let body = blocks(d.lines, d.lines.map((_, x) => d.line + x), ctx, false);
        const back = `<a href="#fnref-${n}" class="fn-back" aria-label="Back to reference ${n}">↩</a>`;
        body = /<\/p>\n?$/.test(body) ? body.replace(/<\/p>\n?$/, ` ${back}</p>\n`) : body + back;
        items += `<li id="fn-${n}">${body}</li>\n`;
      }
      notes = `<section class="footnotes" aria-label="Footnotes"><ol>\n${items}</ol></section>\n`;
      html += notes;
      if (parts) parts.push(notes);
    }
    if (html.includes('\u0002TOC\u0002')) {
      const hs = ctx.headings, min = hs.length ? Math.min(...hs.map(h => h.level)) : 1;
      const list = hs.length ? '<ul>' + hs.map(h => `<li style="--l:${h.level - min}"><a href="#${esc(h.id)}">${esc(h.text)}</a></li>`).join('') + '</ul>' : '<p class="empty-doc">No headings yet.</p>';
      const all = '<p class="toc-title">Contents</p>' + list;
      const toc = x => { let n = 0; return x.replace(/\u0002TOC\u0002/g, () => (n++ && n * all.length > 1e6 ? '' : all)); };   // (hundreds of them, with hundreds of headings each …)
      html = toc(html);
      if (parts) parts = parts.map(toc);
      if (shown) shown = shown.map(toc);
    }
    if (!opts.edit) return { html, headings: ctx.headings, parts };
    // opts.edit: the top-level blocks with their source lines, [a, b) without the blank lines after them.
    // `hidden`: something among those lines is not shown (a definition, cells past a table's last column).
    const at = ctx.starts.map((a, k) => {
      let b = k + 1 < ctx.starts.length ? ctx.starts[k + 1] : lines.length;
      while (b > a + 1 && !lines[b - 1].trim()) b--;
      let hidden = false;
      for (let x = a; x < b && !hidden; x++) hidden = ctx.cut.has(x);
      return { a: a + from0, b: b + from0, hidden, html: shown[k] };
    });
    return { html, notes, headings: ctx.headings, parts, blocks: at, defs: { refs: ctx.refs, notes: ctx.fn.defs, order: ctx.fn.order } };
  }

  return { parse, highlight, tokens, safeUrl, isRemote, frontMatter, commentBlocks, fences, codeLines, underlined, fenceLang, mmNext, mmTokens, wikiTarget, isImgName, cellBars, rowCells, calloutIcons: CALLOUT_ICONS };
})();
