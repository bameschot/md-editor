/* What every HTML export shares: the stylesheet (both themes, no web fonts), the overview list and
   the search.

   Search runs in the exported page itself. Its code is two functions here, sectionsOf() and
   searchRuntime(), written out as the page's script with Function.prototype.toString, so the app
   and the exported pages run the same code. Neither may use anything from outside its own body.
   A single-file export carries the script inline, allowed by its hash in the page's policy
   (scriptTag()); it indexes the page it is in. The site export (../site/export.js) ships it as a
   file beside a prebuilt index of every page, loaded on first use. */
import { esc } from './util.js';

// The stylesheet's top-level style rules as written in the source ({sel, text}; @-rules skipped).
// Exports copy this text: Chromium's cssText writes a shorthand holding var() and then partly overridden
// (border: 1px solid var(--border); border-left: …, or font: … var(--font-mono); font-variant-ligatures: …)
// as empty longhands, which lost borders and code fonts in every HTML export.
let cssSrcCache = null;
export function cssSourceRules(src) {
  if (cssSrcCache && cssSrcCache.src === src) return cssSrcCache.rules;
  const rules = [];
  let i = 0, start = 0, depth = 0, open = -1, pre = '';
  while (i < src.length) {
    const c = src[i];
    if (c === '/' && src[i + 1] === '*') { const e = src.indexOf('*/', i + 2); i = e < 0 ? src.length : e + 2; continue; }
    if (c === '"' || c === "'") { let j = i + 1; while (j < src.length && src[j] !== c && src[j] !== '\n') j += src[j] === '\\' ? 2 : 1; i = j + 1; continue; }
    if (c === '{') { if (!depth) { open = i; pre = src.slice(start, i).replace(/\/\*[\s\S]*?\*\//g, '').replace(/\s+/g, ' ').trim(); } depth++; }
    else if (c === '}' && depth) {
      if (!--depth) { if (pre && !pre.startsWith('@')) rules.push({ sel: pre, text: pre + src.slice(open, i + 1).replace(/\/\*[\s\S]*?\*\//g, '') }); start = i + 1; }
    }
    i++;
  }
  cssSrcCache = { src, rules };
  return rules;
}

// The light and dark token blocks of the app's stylesheet (`src`, its source text), as declarations.
export function themeTokens(src) {
  const rules = cssSourceRules(src);
  const body = r => (r ? r.text.slice(r.text.indexOf('{') + 1, r.text.lastIndexOf('}')).replace(/\s*color-scheme:[^;}]*;?/g, '').trim().replace(/;?$/, ';') : '');
  return {
    light: body(rules.find(r => r.sel.split(',').some(x => x.trim() === ':root'))) + '--mdx-moon:block;--mdx-sun:none;color-scheme:light;',
    dark: body(rules.find(r => r.sel.replace(/\s/g, '') === ':root[data-theme="dark"]')) + '--mdx-moon:none;--mdx-sun:block;color-scheme:dark;',
  };
}

/* Exported pages carry both themes and switch without a script: they follow the reader's system,
   and the moon / sun button (a label for the hidden #mdx-dark checkbox) flips that with :has().
   Printing is always light. The light and dark tokens are the source text of the app's own theme
   rules, so new tokens are picked up automatically. */
export function exportCss(src) {
  const { light, dark } = themeTokens(src);
  // Rendered-Markdown rules and code-token colours (not the editor overlay's .hl rules).
  const keep = cssSourceRules(src).filter(r => /(^|[\s,(])\.md\b|(^|,\s*)\.hl-(?!ln\b|in\b)/.test(r.sel)).map(r => r.text);
  return `:root{${light}}
:root:has(#mdx-dark:checked){${dark}}
@media (prefers-color-scheme:dark){:root{${dark}}:root:has(#mdx-dark:checked){${light}}}
*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%;scroll-padding-top:16px}
body{margin:0;background:var(--bg);color:var(--text);font-family:var(--font-ui);-webkit-font-smoothing:antialiased}
${keep.join('\n')}
.md{padding:56px 24px 96px}
.md .wikilink{color:var(--accent-text);text-decoration:none;border-bottom:1px dotted currentColor}
.md .wikilink.missing{color:var(--muted)}
.md li.task > input{cursor:default}
.mdx-dark{position:absolute;opacity:0;pointer-events:none}
.mdx-theme{position:fixed;top:12px;right:12px;z-index:3;display:grid;place-items:center;width:38px;height:38px;border-radius:10px;border:1px solid var(--border);background:var(--panel);color:var(--muted);cursor:pointer}
.mdx-theme:hover{color:var(--text)}
.mdx-dark:focus-visible + .mdx-theme{outline:2px solid var(--accent);outline-offset:2px}
.mdx-theme svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.mdx-theme .moon{display:var(--mdx-moon)}
.mdx-theme .sun{display:var(--mdx-sun)}
.mdx-toc{font-size:14px;line-height:1.45;color:var(--muted)}
.mdx-toc summary{display:flex;align-items:center;gap:8px;cursor:pointer;font-weight:600;color:var(--text);padding:10px 14px;list-style:none;user-select:none}
.mdx-toc summary::-webkit-details-marker{display:none}
.mdx-toc summary::before{content:"";width:7px;height:7px;border:solid currentColor;border-width:0 1.6px 1.6px 0;transform:rotate(-45deg);transition:transform .15s;margin-right:2px}
.mdx-toc[open] summary::before{transform:rotate(45deg)}
.mdx-toc ol{list-style:none;margin:0;padding:0 0 0 14px}
.mdx-toc > nav > ol{padding:2px 12px 16px 14px}
.mdx-toc li{margin:1px 0}
.mdx-toc a{display:block;padding:3px 8px;border-radius:6px;color:inherit;text-decoration:none}
.mdx-toc a:hover{background:var(--hover);color:var(--text)}
.mdx-toc .mdx-doc > a{color:var(--text);font-weight:600;margin-top:6px}
.doc-toc{display:none}
@media (min-width:1100px){
  .mdx-toc{position:fixed;top:0;left:0;bottom:0;z-index:2;width:300px;overflow:auto;background:var(--side);border-right:1px solid var(--border)}
  .mdx-toc:not([open]){bottom:auto;width:auto;border:1px solid var(--border);border-width:0 1px 1px 0;border-radius:0 0 10px 0}
  .mdx-toc summary{padding:14px 16px}
  body:has(.mdx-toc[open]) .md{margin-left:max(330px,calc(50% - 360px + 150px));margin-right:auto}
}
@media (max-width:1099px){
  .mdx-toc{margin:12px 60px 0 12px;border:1px solid var(--border);border-radius:10px;background:var(--side)}
  .mdx-toc + .md{padding-top:28px}
}
@media (max-width:760px){.md{padding:28px 18px 64px}}
@media print{
  :root,:root:has(#mdx-dark:checked){${light}--bg:#fff}
  .mdx-theme,.mdx-toc,.mdx-dark,.mdx-search{display:none!important}
  .doc-toc{display:block}
  body{background:#fff}
  .md,body:has(.mdx-toc[open]) .md{max-width:none;margin:0;padding:0}
  .md a{color:inherit}
  .md h1,.md h2,.md h3,.md h4,.md h5,.md h6{break-after:avoid}
  .md .codeblock,.md table,.md img,.md svg,.md blockquote,.md .callout,.md .mmd{break-inside:avoid}
  .md pre,.md pre code{white-space:pre-wrap;overflow-wrap:anywhere;overflow:visible}
  .md .table-wrap{overflow:visible}
  .md img,.md svg{max-width:100%}
  .md details::details-content{content-visibility:visible;display:block}
  .md details.callout > summary::after{display:none}
  mark.mdx-hit{background:none;color:inherit}
}
${SEARCH_CSS}`;
}

// The overview: [{level, id, text, cls}] as nested lists, levels relative to the highest.
export function navList(items) {
  if (!items.length) return '';
  const st = [];                 // heading level of each open list, outermost first
  let html = '';
  for (const h of items) {
    if (!st.length) { html += '<ol>'; st.push(h.level); }
    else if (h.level > st[st.length - 1]) { html += '<ol>'; st.push(h.level); }   // inside the open item
    else {
      html += '</li>';
      // Close deeper lists while the heading belongs to an outer one (an h2 after h4s under an h3…).
      while (st.length > 1 && h.level < st[st.length - 1] && h.level <= st[st.length - 2]) { html += '</ol></li>'; st.pop(); }
    }
    html += `<li${h.cls ? ` class="${h.cls}"` : ''}><a href="#${esc(h.id)}">${esc(h.text)}</a>`;
  }
  html += '</li>';
  while (st.length > 1) { html += '</ol></li>'; st.pop(); }
  return html + '</ol>';
}

/* ---------- search ---------- */

/* A rendered page as search sections, in reading order: [{id, path, text}]. A section starts at each
   heading with an id; `path` is its trail of headings ("Install", "On macOS"), `text` everything up
   to the next heading. An element with data-mdx-title (one document of a combined export) starts a
   trail of its own, and a heading that only repeats its parent's text is left out of the trail.
   Diagrams, buttons, hidden parts and .mdx-skip are not indexed. Self-contained: see the top. */
export function sectionsOf(root) {
  const BLOCK = /^(p|div|li|ul|ol|pre|blockquote|table|thead|tbody|tr|td|th|dl|dt|dd|section|article|details|summary|figure|figcaption|hr|br|aside|header|footer)$/;
  const out = [], stack = [];
  let cur = { id: '', path: [], text: '' };
  out.push(cur);
  const start = (id, level, text) => {
    while (stack.length && stack[stack.length - 1].level >= level) stack.pop();
    const parent = stack.length ? stack[stack.length - 1].text : '';
    stack.push({ level, text: parent.toLowerCase() === text.toLowerCase() ? '' : text });
    cur = { id, path: stack.map(x => x.text).filter(Boolean), text: '' };
    out.push(cur);
  };
  const walk = n => {
    for (const c of n.childNodes) {
      if (c.nodeType === 3) { cur.text += c.data; continue; }
      if (c.nodeType !== 1) continue;
      const tag = c.tagName.toLowerCase();
      if (tag === 'svg' || tag === 'script' || tag === 'style' || tag === 'button' || tag === 'template' || c.hidden || c.classList.contains('mdx-skip')) continue;
      const title = c.getAttribute('data-mdx-title'), h = /^h([1-6])$/.exec(tag);
      if (title != null && c.id) { stack.length = 0; start(c.id, 0, title.trim()); walk(c); continue; }
      if (h && c.id) { start(c.id, +h[1], c.textContent.replace(/\s+/g, ' ').trim()); continue; }
      const block = BLOCK.test(tag);
      if (block) cur.text += ' ';
      walk(c);
      if (block) cur.text += ' ';
    }
  };
  walk(root);
  for (const s of out) s.text = s.text.replace(/\s+/g, ' ').trim();
  return out.filter(s => s.id || s.text);
}

/* The exported page's search box: results grouped by page, each with the trail of headings it is in
   and the hit in its sentence, words found marked. Opening a result marks the words in that section
   and scrolls to the first. Keys: / or Ctrl/⌘+K to search, arrows through the results, Enter to open,
   Escape to close. Called as (searchRuntime)(sectionsOf) in the page. Self-contained: see the top. */
function searchRuntime(sectionsOf) {
  'use strict';
  const d = document, de = d.documentElement;
  const box = d.getElementById('mdx-search'), q = d.getElementById('mdx-q'), panel = d.getElementById('mdx-panel');
  const list = d.getElementById('mdx-results'), status = d.getElementById('mdx-status');
  const article = d.querySelector('article.md') || d.body;
  const toRoot = de.getAttribute('data-mdx-root') || '';      // site pages: from this page to the top folder
  const here = de.getAttribute('data-mdx-page');              // site pages: this page's address from the top
  const indexUrl = de.getAttribute('data-mdx-index');         // site pages: the index of every page
  const MAX = 60;

  // The theme switch, kept between pages and visits where the browser allows.
  try {
    const dark = d.getElementById('mdx-dark');
    if (dark) {
      if (localStorage.getItem('mdx-theme-flip') === '1') dark.checked = true;
      dark.addEventListener('change', () => localStorage.setItem('mdx-theme-flip', dark.checked ? '1' : '0'));
    }
  } catch (e) { /* storage blocked */ }
  if (!box || !q || !panel || !list) return;
  box.hidden = false;

  // Lower case without accents, one character for one, so positions in folded text are positions in the text.
  const fold = s => s.replace(/[^\x00-\x7f]|[A-Z]/g, c => { const f = c.normalize('NFD')[0].toLowerCase(); return f.length === 1 ? f : c; });
  const count = (h, t) => { let n = 0; for (let i = h.indexOf(t); i >= 0 && n < 99; i = h.indexOf(t, i + t.length)) n++; return n; };

  let data = null, partial = false, loading = null;
  const prepare = secs => { for (const s of secs) { s.fp = s.path.map(fold); s.ft = fold(s.text); } return secs; };
  const fromPage = () => sectionsOf(article).map(s => ({ page: null, id: s.id, path: s.path, text: s.text }));
  function load() {
    if (data) return Promise.resolve(data);
    if (loading) return loading;
    const site = () => window.mdxSite && window.mdxSite.secs ? window.mdxSite : null;
    if (!indexUrl || site()) {
      const s = site();
      data = prepare(s ? s.secs.map(x => ({ page: s.pages[x[0]], id: x[1], path: x[2], text: x[3] })) : fromPage());
      return Promise.resolve(data);
    }
    // The site's index is a script beside this one, loaded the first time someone searches.
    loading = new Promise(done => {
      const el = d.createElement('script');
      el.src = toRoot + indexUrl;
      el.onload = el.onerror = () => {
        const s = site();
        partial = !s;
        data = prepare(s ? s.secs.map(x => ({ page: s.pages[x[0]], id: x[1], path: x[2], text: x[3] })) : fromPage());
        done(data);
      };
      d.head.append(el);
    });
    return loading;
  }

  const termsOf = query => [...new Set(fold(query).split(/\s+/).filter(Boolean))].slice(0, 8);
  function find(secs, query) {
    const terms = termsOf(query), phrase = terms.length > 1 ? fold(query.trim().replace(/\s+/g, ' ')) : '';
    const hits = [];
    if (!terms.length) return { terms, hits };
    secs.forEach((s, k) => {
      let score = 0, n = 0;
      for (const t of terms) {
        const a = s.fp.reduce((m, p) => m + count(p, t), 0), b = count(s.ft, t);
        if (!a && !b) return;
        score += a * 8 + Math.min(b, 12); n += b + a;
      }
      if (phrase && (s.ft.includes(phrase) || s.fp.some(p => p.includes(phrase)))) score += 20;
      hits.push({ s, k, score, n });
    });
    hits.sort((x, y) => y.score - x.score || x.k - y.k);
    return { terms, hits };
  }

  // [start, end) of every term in folded text f between from and to, overlaps merged.
  function ranges(f, terms, from, to) {
    const r = [];
    for (const t of terms) for (let i = f.indexOf(t, from); i >= 0 && i < to; i = f.indexOf(t, i + t.length)) r.push([i, Math.min(i + t.length, to)]);
    r.sort((a, b) => a[0] - b[0]);
    const out = [];
    for (const x of r) { const last = out[out.length - 1]; if (last && x[0] <= last[1]) last[1] = Math.max(last[1], x[1]); else out.push(x); }
    return out;
  }
  // text[from, to) into el, the terms in <mark>.
  function marked(el, text, f, terms, from, to) {
    let at = from;
    for (const [a, b] of ranges(f, terms, from, to)) {
      if (a > at) el.append(text.slice(at, a));
      const m = d.createElement('mark');
      m.textContent = text.slice(a, b);
      el.append(m);
      at = b;
    }
    if (at < to) el.append(text.slice(at, to));
    return el;
  }
  // The hit in its sentence: about 70 characters before the first term found and 150 after, cut at spaces.
  function snippet(s, terms) {
    let at = -1;
    for (const t of terms) { const i = s.ft.indexOf(t); if (i >= 0 && (at < 0 || i < at)) at = i; }
    if (at < 0) return null;
    const text = s.text;
    let a = Math.max(0, at - 70), b = Math.min(text.length, at + 150);
    if (a > 0) { const sp = text.indexOf(' ', a); if (sp >= 0 && sp < at) a = sp + 1; }
    if (b < text.length) { const sp = text.lastIndexOf(' ', b); if (sp > at) b = sp; }
    const el = d.createElement('span');
    el.className = 'mdx-snip';
    if (a > 0) el.append('…');
    marked(el, text, s.ft, terms, a, b);
    if (b < text.length) el.append('…');
    return el;
  }

  const isHere = s => !s.page || s.page[0] === here;
  let lastQuery = '', lastTerms = [], seq = 0;
  async function show(query) {
    const my = ++seq;
    const secs = await load();
    if (my !== seq) return;
    const { terms, hits } = find(secs, query);
    lastQuery = query; lastTerms = terms;
    list.replaceChildren();
    if (!terms.length) { close(false); return; }
    const groups = new Map();
    for (const h of hits.slice(0, MAX)) {
      const key = h.s.page ? h.s.page[0] : '';
      if (!groups.has(key)) groups.set(key, { page: h.s.page, items: [] });
      groups.get(key).items.push(h);
    }
    for (const { page, items } of groups.values()) {
      const li = d.createElement('li'), ol = d.createElement('ol');
      li.className = 'mdx-group';
      if (page) {
        const t = d.createElement('p');
        t.className = 'mdx-page';
        marked(t, page[1], fold(page[1]), terms, 0, page[1].length);
        li.append(t);
      }
      for (const h of items) {
        const s = h.s, a = d.createElement('a'), item = d.createElement('li');
        a.className = 'mdx-hit-link';
        a.href = isHere(s) ? '#' + s.id : toRoot + s.page[0] + '?q=' + encodeURIComponent(query) + (s.id ? '#' + s.id : '');
        if (isHere(s)) a.setAttribute('data-here', s.id);
        const trail = s.path.slice(), ftrail = s.fp.slice();
        if (page && trail.length && ftrail[0] === fold(page[1])) { trail.shift(); ftrail.shift(); }   // the page's own title is above it
        const path = d.createElement('span');
        path.className = 'mdx-path';
        if (!trail.length) { const x = d.createElement('span'); x.textContent = page ? 'Start of the page' : 'Start of the document'; path.append(x); }
        trail.forEach((p, i) => { const x = d.createElement('span'); marked(x, p, ftrail[i], terms, 0, p.length); path.append(x); });
        a.append(path);
        const snip = snippet(s, terms);
        if (snip) a.append(snip);
        if (h.n > 1) { const n = d.createElement('span'); n.className = 'mdx-n'; n.textContent = h.n + ' matches'; a.append(n); }
        item.append(a);
        ol.append(item);
      }
      li.append(ol);
      list.append(li);
    }
    const pages = groups.size, n = hits.length;
    status.textContent = !n ? `Nothing found for “${query.trim()}”.`
      : `${n} ${n === 1 ? 'section' : 'sections'}` + (window.mdxSite && !partial && pages > 1 ? ` on ${new Set(hits.map(h => h.s.page && h.s.page[0])).size} pages` : '')
        + (n > MAX ? `, the best ${MAX} shown` : '') + '.';
    if (partial) status.textContent += ' Only this page was searched: the index of the other pages could not be loaded.';
    panel.hidden = false;
    q.setAttribute('aria-expanded', 'true');
  }
  function close(refocus) {
    panel.hidden = true;
    q.setAttribute('aria-expanded', 'false');
    if (refocus) q.focus();
  }
  const links = () => [...list.querySelectorAll('a.mdx-hit-link')];

  // Mark the words in one section of this page (from its heading to the next) and scroll to the first.
  function clearMarks() {
    for (const m of [...d.querySelectorAll('mark.mdx-hit')]) { const p = m.parentNode; m.replaceWith(...m.childNodes); p.normalize(); }
  }
  function highlight(id, terms) {
    clearMarks();
    const startEl = id ? d.getElementById(id) : null;
    if (id && !startEl) return;
    const w = d.createTreeWalker(article, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode: n => n.nodeType === 1 && /^(svg|script|style|button)$/i.test(n.tagName) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT,
    });
    const texts = [];
    let on = !startEl;
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (n.nodeType === 1) {
        if (n === startEl) { on = true; continue; }
        if (on && ((/^H[1-6]$/.test(n.tagName) && n.id) || n.hasAttribute('data-mdx-title'))) break;   // the next section
        continue;
      }
      if (on) texts.push(n);
    }
    for (const t of texts) {
      const rs = ranges(fold(t.data), terms, 0, t.data.length);
      for (let i = rs.length - 1; i >= 0; i--) {
        const mid = t.splitText(rs[i][0]);
        mid.splitText(rs[i][1] - rs[i][0]);
        const m = d.createElement('mark');
        m.className = 'mdx-hit';
        mid.replaceWith(m);
        m.append(mid);
      }
    }
    const first = d.querySelector('mark.mdx-hit') || startEl;
    if (first) first.scrollIntoView({ block: 'center' });
    else (article.scrollIntoView ? article : d.body).scrollIntoView();
  }

  let timer = 0;
  q.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => show(q.value), 60); });
  q.addEventListener('focus', () => { load(); if (q.value.trim()) show(q.value); });
  q.addEventListener('keydown', e => {
    // Results of what is typed now only: a search still waiting shows its results first.
    const current = q.value === lastQuery && !panel.hidden;
    if (e.key === 'ArrowDown') { e.preventDefault(); if (current) { const l = links(); if (l.length) l[0].focus(); } else { clearTimeout(timer); show(q.value); } }
    else if (e.key === 'Enter') { e.preventDefault(); if (current) { const l = links(); if (l.length) l[0].click(); } else { clearTimeout(timer); show(q.value); } }
    else if (e.key === 'Escape') { if (!panel.hidden) { e.preventDefault(); close(false); } else if (q.value) { e.preventDefault(); q.value = ''; } }
  });
  panel.addEventListener('keydown', e => {
    const l = links(), i = l.indexOf(d.activeElement);
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const j = i + (e.key === 'ArrowDown' ? 1 : -1);
      if (j < 0) q.focus(); else if (l[j]) l[j].focus();
    } else if (e.key === 'Escape') { e.preventDefault(); close(true); }
  });
  list.addEventListener('click', e => {
    const a = e.target.closest('a[data-here]');
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    e.preventDefault();
    const id = a.getAttribute('data-here');
    close(false);
    history.replaceState(null, '', id ? '#' + id : location.pathname + location.search);
    highlight(id, lastTerms);
  });
  d.addEventListener('pointerdown', e => { if (!panel.hidden && !box.contains(e.target)) close(false); });
  d.addEventListener('keydown', e => {
    const t = e.target, inField = t && t.closest && t.closest('input, textarea, select, [contenteditable]');
    if ((e.key === '/' && !inField && !e.ctrlKey && !e.metaKey && !e.altKey) || ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 'k')) {
      e.preventDefault();
      q.focus();
      q.select();
    }
  });

  // Arriving from a result on another page: ?q=words#section.
  const arrived = new URLSearchParams(location.search).get('q');
  if (arrived) {
    q.value = arrived;
    let id = '';
    try { id = decodeURIComponent(location.hash.slice(1)); } catch (e) { id = location.hash.slice(1); }
    const go = () => highlight(id, termsOf(arrived));
    if (d.readyState === 'loading') d.addEventListener('DOMContentLoaded', go); else go();
  }
}

export const SEARCH_JS = `(${searchRuntime})(${sectionsOf});\n`;

// "'sha256-…'" for a page policy that allows exactly this inline script.
export async function scriptHash(js) {
  const sum = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(js));
  let bin = '';
  for (const b of new Uint8Array(sum)) bin += String.fromCharCode(b);
  return `'sha256-${btoa(bin)}'`;
}

// The box itself: hidden until the script runs, so a page whose script is blocked shows no dead field.
export const searchBox = (label = 'Search this document') => `<div class="mdx-search" id="mdx-search" role="search" hidden>
<svg class="mdx-search-ic" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/></svg>
<input id="mdx-q" type="search" placeholder="${esc(label)}" aria-label="${esc(label)}" autocomplete="off" spellcheck="false" aria-controls="mdx-panel" aria-expanded="false" enterkeyhint="search">
<kbd class="mdx-key" aria-hidden="true">/</kbd>
<div class="mdx-panel" id="mdx-panel" hidden><p class="mdx-status" id="mdx-status" role="status"></p><ol class="mdx-results" id="mdx-results"></ol></div>
</div>`;

export const themeButton = `<label for="mdx-dark" class="mdx-theme" title="Switch between light and dark"><svg class="moon" viewBox="0 0 24 24"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/></svg><svg class="sun" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg></label>`;

const SEARCH_CSS = `.mdx-search{position:fixed;top:12px;right:60px;z-index:4;width:min(340px,calc(100vw - 84px))}
.mdx-search-ic{position:absolute;left:11px;top:19px;transform:translateY(-50%);width:16px;height:16px;fill:none;stroke:var(--faint);stroke-width:1.8;stroke-linecap:round;pointer-events:none}
.mdx-search input{width:100%;height:38px;padding:0 34px 0 34px;border:1px solid var(--border-strong);border-radius:10px;background:var(--panel);color:var(--text);font:14px var(--font-ui);outline:none;-webkit-appearance:none;appearance:none}
.mdx-search input::-webkit-search-cancel-button{display:none}
.mdx-search input:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)}
.mdx-key{position:absolute;right:9px;top:19px;transform:translateY(-50%);min-width:20px;height:20px;display:grid;place-items:center;border:1px solid var(--border-strong);border-radius:5px;color:var(--faint);font:11px var(--font-ui);pointer-events:none}
.mdx-search input:focus ~ .mdx-key,.mdx-search input:not(:placeholder-shown) ~ .mdx-key{display:none}
.mdx-panel{position:absolute;top:44px;right:0;width:min(560px,calc(100vw - 24px));max-height:min(70vh,640px);overflow:auto;border:1px solid var(--border);border-radius:12px;background:var(--panel);box-shadow:var(--shadow);padding:6px 6px 8px;font-family:var(--font-ui);overscroll-behavior:contain}
.mdx-status{margin:6px 10px 6px;font-size:12.5px;color:var(--muted)}
.mdx-results,.mdx-results ol{list-style:none;margin:0;padding:0}
.mdx-group + .mdx-group{margin-top:6px;padding-top:6px;border-top:1px solid var(--border)}
.mdx-page{margin:6px 10px 2px;font-size:13px;font-weight:650;color:var(--text)}
.mdx-hit-link{display:flex;flex-direction:column;gap:3px;padding:8px 10px;border-radius:8px;color:var(--text);text-decoration:none;outline:none}
.mdx-hit-link:hover,.mdx-hit-link:focus-visible{background:var(--hover)}
.mdx-hit-link:focus-visible{box-shadow:inset 0 0 0 2px var(--accent)}
.mdx-path{display:flex;flex-wrap:wrap;align-items:baseline;font-size:12.5px;color:var(--accent-text);font-weight:600;line-height:1.35}
.mdx-path > span + span::before{content:"›";margin:0 6px;color:var(--faint);font-weight:400}
.mdx-snip{font-size:13.5px;line-height:1.5;color:var(--muted)}
.mdx-n{font-size:11.5px;color:var(--faint)}
.mdx-panel mark,mark.mdx-hit{background:var(--mark);color:inherit;border-radius:3px;padding:0 1px}
.mdx-path mark{color:inherit}
@media (max-width:1099px){
  .mdx-search{position:relative;top:auto;right:auto;width:auto;margin:12px 60px 0 12px}
  .mdx-panel{left:0;right:auto;width:min(560px,calc(100vw - 24px))}
}`;

/* A single-file export: the page, its stylesheet and its search inline. The policy allows no script
   but the search (by its hash), no requests, and pictures only as data or from the web. */
export async function exportPage({ title, body, css = '', nav = '', cssSrc, lang = 'en', searchLabel }) {
  const hash = await scriptHash(SEARCH_JS);
  return `<!doctype html>
<html lang="${esc(lang)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="Docs editor">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src ${hash}; style-src 'unsafe-inline'; img-src data: https: http:; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer">
<title>${esc(title)}</title>
<style>
${exportCss(cssSrc)}${css}
</style>
</head>
<body>
<input type="checkbox" id="mdx-dark" class="mdx-dark" aria-label="Switch between light and dark">
${themeButton}
${searchBox(searchLabel)}
${nav ? `<details class="mdx-toc" open><summary>Overview</summary><nav aria-label="Overview">${nav}</nav></details>\n` : ''}<article class="md">
${body}
</article>
<script>${SEARCH_JS}</script>
</body>
</html>
`;
}
