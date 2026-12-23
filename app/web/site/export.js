/* The whole site as static HTML, in a .zip: one file per page, laid out like the read-mode site
   (nav, breadcrumbs, contents, tags, backlinks, previous and next), folder and tag listings, the
   pictures and files the pages use, and a search over every page.

   It exports what the reader sees in the site: main for viewers, an editor's own working copy
   (drafts included) for editors. One call (/api/site/export) brings the nav and every page's text;
   pages are rendered here with the editor's parser and diagram renderer, in a document of their
   own so nothing loads while they are built. Pictures and files come from /api/site/raw.

   The pages work from a web server and opened from disk. Their policy allows scripts and styles
   only from the export itself and no requests: search.js (htmlexport.js) and the index of every
   page beside it, which it loads the first time someone searches. */
import { renderMarkdown } from '../editor/render.js';
import { api } from '../editor/api.js';
import { esc } from '../editor/util.js';
import { makeZip } from '../editor/zip.js';
import { cssSourceRules, exportCss, searchBox, sectionsOf, SEARCH_JS, themeButton } from '../editor/htmlexport.js';

const MAX_BYTES = 512 << 20;   // pictures and files together: more would not fit one download
const CSP = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; base-uri 'none'; form-action 'none'";
const ICON = d => `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
const LOGO = `<svg class="ic site-logo" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 17V7l4.5 5.5L13 7v10M18.5 7v9.5M15.5 13.5l3 3 3-3"/></svg>`;
const CHEV = `<svg class="ic site-chev" viewBox="0 0 24 24" aria-hidden="true"><path d="m9.5 6 6 6-6 6"/></svg>`;
const SIDEBAR = ICON('<rect x="3" y="4.5" width="18" height="15" rx="2.5"/><path d="M9.5 4.5v15"/>');
const DOWNLOAD = ICON('<path d="M12 4v11M7.5 10.5 12 15l4.5-4.5M5 19.5h14"/>');

const dirOf = p => p.slice(0, Math.max(0, p.lastIndexOf('/')));
const baseOf = p => p.slice(p.lastIndexOf('/') + 1);
const isLanding = p => /^(readme|index)\.md$/i.test(baseOf(p));
const enc = p => p.split('/').map(encodeURIComponent).join('/');
const upOf = out => '../'.repeat(out.split('/').length - 1);
function resolvePath(fromDoc, target) {
  let t = target.split('#')[0].split('?')[0];
  try { t = decodeURIComponent(t); } catch { /* keep it */ }
  const parts = [];
  for (const s of ((t.startsWith('/') ? '' : dirOf(fromDoc)) + '/' + t).split('/')) {
    if (!s || s === '.') continue;
    if (s === '..') { if (!parts.length) return null; parts.pop(); } else parts.push(s);
  }
  return parts.join('/');
}
const slugify = t => t.toLowerCase().trim().replace(/[^\p{L}\p{N}\s-]/gu, '').replace(/\s+/g, '-');
const tagFile = t => t.replace(/\//g, '~') + '.html';

/* The site's own stylesheet for the export: the shared one (tokens, Markdown, search), the
   read-mode site's layout, and what a page without the app's script needs instead (folders that
   open with <details>, the pages menu and theme switch as labels for hidden checkboxes). */
function siteCss(editorCss, siteCssText) {
  const ic = cssSourceRules(editorCss).find(r => r.sel === '.ic');
  return `${exportCss(editorCss)}
${ic ? ic.text : ''}
a{color:var(--accent-text)}
${siteCssText}
/* ---------- the static export ---------- */
.site-side .mdx-search{position:relative;top:auto;right:auto;width:auto;margin:0 12px 10px;z-index:30}
.site-side .mdx-panel{left:0;right:auto;width:min(560px,calc(100vw - 24px))}
.site-bar .mdx-theme{position:static;width:34px;height:34px;border-radius:8px}
body:has(#mdx-dark:focus-visible) .mdx-theme,body:has(#mdx-nav:focus-visible) .site-navbtn{outline:2px solid var(--accent);outline-offset:2px}
.site-folder > details > summary{list-style:none;cursor:pointer}
.site-folder > details > summary::-webkit-details-marker{display:none}
.site-folder > details[open] > summary .site-chev{transform:rotate(90deg)}
.site-navbtn{cursor:pointer}
.site-dl{display:flex;align-items:center;gap:7px}
@media (max-width:860px){
  body:has(#mdx-nav:checked) .site-side{transform:none}
  body:has(#mdx-nav:checked) .site-scrim{display:block}
}
@media print{.mdx-search,.mdx-theme{display:none!important}}
`;
}

export async function exportSite({ repoName, lang = 'en', onProgress = () => {} }) {
  onProgress('Reading the pages…');
  const [data, editorCss, siteCssText] = await Promise.all([
    api('GET', '/api/site/export'),
    fetch('/static/editor/editor.css', { credentials: 'same-origin' }).then(r => r.text()),
    fetch('/static/site/site.css', { credentials: 'same-origin' }).then(r => r.text()),
  ]);
  const nav = data.nav, texts = data.pages, fileSet = new Set(data.files);
  const paths = Object.keys(texts).filter(p => nav.pages[p]);
  if (!paths.length) throw new Error('There are no pages to export yet.');
  const title = p => nav.pages[p].title;

  // ---- where everything goes --------------------------------------------------------------
  const taken = new Set([...fileSet].map(p => p.toLowerCase()));   // copied files keep their own paths
  const claim = want => {
    let p = want, n = 2;
    while (taken.has(p.toLowerCase())) p = want.replace(/(\.html)$/, `-${n++}$1`);
    taken.add(p.toLowerCase());
    return p;
  };
  let assets = 'site-files';
  for (let n = 2; [...taken, ...paths.map(p => p.toLowerCase())].some(p => p === assets || p.startsWith(assets + '/')); n++) assets = 'site-files-' + n;
  for (const f of ['site.css', 'search.js', 'search-index.js']) taken.add(`${assets}/${f}`);
  const outOf = new Map();
  for (const p of [...paths].sort((a, b) => isLanding(b) - isLanding(a))) {   // a folder's README gets its index.html
    const d = dirOf(p);
    outOf.set(p, claim(isLanding(p) ? (d ? d + '/index.html' : 'index.html') : p.replace(/\.md$/i, '') + '.html'));
  }
  const folders = new Set(['']);
  for (const p of paths) if (nav.pages[p].nav) for (let d = dirOf(p); d; d = dirOf(d)) folders.add(d);
  const landingOf = d => paths.find(p => dirOf(p) === d && isLanding(p));
  const folderOut = new Map();
  for (const d of folders) { const l = landingOf(d); folderOut.set(d, l ? outOf.get(l) : claim(d ? d + '/index.html' : 'index.html')); }
  const allTags = new Map();
  for (const p of paths) for (const t of nav.pages[p].tags) { if (!allTags.has(t)) allTags.set(t, []); allTags.get(t).push(p); }
  const tagOut = new Map([...allTags.keys()].map(t => [t, claim('tags/' + tagFile(t))]));
  const tagsIndex = allTags.size ? claim('tags/index.html') : null;
  const homeOut = folderOut.get('');

  // The reading order (previous / next): the nav from the top, the home page first.
  const order = [];
  const walk = items => { for (const it of items) { if (it.path && outOf.has(it.path)) order.push(it.path); walk(it.children || []); } };
  walk(nav.tree);
  const home = landingOf('');
  if (home && !order.includes(home)) order.unshift(home);

  // ---- rendering ------------------------------------------------------------------------------
  // In a document of its own: pictures and links do not load while the pages are built.
  const inert = document.implementation.createHTMLDocument('export');
  const titleToPath = t => { const low = t.toLowerCase(); let best = null; for (const p of paths) if (title(p).toLowerCase() === low) best = p; return best; };
  const boxes = new Map(), heads = new Map(), copy = new Set();
  let k = 0;
  for (const p of paths) {
    if (++k % 20 === 0) { onProgress(`Rendering pages: ${k} of ${paths.length}…`); await new Promise(r => setTimeout(r)); }
    const up = upOf(outOf.get(p)), box = inert.createElement('div');
    const r = renderMarkdown(box, texts[p].text, {
      imageUrl: rel => {
        const f = resolvePath(p, rel);
        if (f == null || !fileSet.has(f)) return null;
        copy.add(f);
        return up + enc(f);
      },
      wiki: t => !!titleToPath(t),
    });
    if (!box.querySelector('h1')) { const h = inert.createElement('h1'); h.textContent = title(p); box.prepend(h); }
    box.querySelectorAll('.cb-bar,.mmd-bar,button').forEach(el => el.remove());
    box.querySelectorAll('[data-line],[data-ln]').forEach(el => { el.removeAttribute('data-line'); el.removeAttribute('data-ln'); });
    for (const im of box.querySelectorAll('img:not([src])')) im.alt = (im.alt ? im.alt + ' ' : '') + '(picture not found)';
    for (const t of box.querySelectorAll('.tag[data-tag]')) {
      const a = inert.createElement('a');
      a.className = 'tag';
      a.textContent = t.textContent;
      if (tagOut.has(t.dataset.tag)) a.href = up + enc(tagOut.get(t.dataset.tag));
      t.replaceWith(a);
    }
    boxes.set(p, box);
    heads.set(p, r.headings);
  }
  const idIn = (p, frag) => {
    if (!frag) return '';
    let f = frag;
    try { f = decodeURIComponent(frag); } catch { /* keep it */ }
    const box = boxes.get(p);
    if (box.querySelector('#' + CSS.escape(f))) return '#' + f;
    if (box.querySelector('#' + CSS.escape('h-' + f))) return '#h-' + f;
    return '#' + f;
  };
  const headingId = (p, wh) => {
    const low = wh.trim().toLowerCase();
    const h = [...boxes.get(p).querySelectorAll('h1[id],h2[id],h3[id],h4[id],h5[id],h6[id]')].find(x => x.textContent.trim().toLowerCase() === low);
    return h ? '#' + h.id : idIn(p, slugify(wh));
  };
  // Links: pages to their files, folders to their listings, repository files copied, the rest plain text.
  for (const [p, box] of boxes) {
    const up = upOf(outOf.get(p));
    for (const a of box.querySelectorAll('a.wikilink')) {
      const t = titleToPath(a.dataset.wl || '');
      if (t) { a.href = up + enc(outOf.get(t)) + (a.dataset.wh ? headingId(t, a.dataset.wh) : ''); a.classList.remove('missing'); continue; }
      const s = inert.createElement('span');
      s.className = a.className; s.textContent = a.textContent;
      a.replaceWith(s);
    }
    for (const a of box.querySelectorAll('a[href]:not(.wikilink):not(.tag)')) {   // tags already point at their pages
      const href = a.getAttribute('href');
      if (href.startsWith('#')) { a.setAttribute('href', idIn(p, href.slice(1)) || '#'); continue; }
      if (/^[a-z][\w+.-]*:|^\/\//i.test(href)) { a.target = '_blank'; a.rel = 'noopener noreferrer'; continue; }
      const f = resolvePath(p, href), frag = href.includes('#') ? href.slice(href.indexOf('#') + 1) : '';
      a.removeAttribute('target'); a.removeAttribute('rel');
      if (f != null && outOf.has(f)) a.href = up + enc(outOf.get(f)) + idIn(f, frag);
      else if (f != null && folderOut.has(f.replace(/\/$/, ''))) a.href = up + enc(folderOut.get(f.replace(/\/$/, '')));
      else if (f != null && fileSet.has(f)) { copy.add(f); a.href = up + enc(f); a.setAttribute('download', ''); }
      else { a.removeAttribute('href'); a.title = 'Not part of this export'; }
    }
  }
  for (const f of nav.downloads) if (fileSet.has(f)) copy.add(f);

  // ---- pictures and files ----------------------------------------------------------------------
  const files = [], missing = new Set();
  let bytes = 0, done = 0;
  const queue = [...copy];
  const worker = async () => {
    while (queue.length) {
      const f = queue.shift();
      try {
        const r = await fetch('/api/site/raw?path=' + encodeURIComponent(f), { credentials: 'same-origin' });
        if (!r.ok) throw new Error(String(r.status));
        const buf = new Uint8Array(await r.arrayBuffer());
        bytes += buf.length;
        if (bytes > MAX_BYTES) throw Object.assign(new Error(`The pictures and files come to more than ${MAX_BYTES >> 20} MB, too much for one download.`), { fatal: true });
        files.push({ name: f, data: buf, store: /\.(png|jpe?g|gif|webp|avif|zip|gz|pdf|docx|xlsx|pptx)$/i.test(f) });
      } catch (e) {
        if (e.fatal) { queue.length = 0; throw e; }
        missing.add(f);
      }
      if (++done % 10 === 0) onProgress(`Copying pictures and files: ${done} of ${copy.size}…`);
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);
  for (const [p, box] of boxes) {
    const up = upOf(outOf.get(p));
    for (const f of missing) for (const im of box.querySelectorAll(`img[src="${CSS.escape(up + enc(f))}"]`)) {
      im.removeAttribute('src');
      im.alt = (im.alt ? im.alt + ' ' : '') + '(picture not found)';
    }
  }

  // ---- the pages -------------------------------------------------------------------------------
  const navCount = (function n(items) { return items.reduce((s, it) => s + 1 + n(it.children || []), 0); })(nav.tree);
  const fullNav = navCount <= 400;   // bigger sites list only the open branch in each page
  function navHtml(up, here) {
    const open = new Set();
    (function mark(items) {
      let hit = false;
      for (const it of items) {
        const self = (it.path && it.path === here.path) || (it.folder != null && it.folder === here.folder);
        const below = mark(it.children || []);
        if (below || (self && (it.children || []).length)) open.add(it);
        if (self || below) hit = true;
      }
      return hit;
    })(nav.tree);
    const list = (items, depth) => `<ul class="${depth ? 'site-sub' : 'site-list'}">` + items.map(it => {
      const kids = it.children || [];
      const isHere = (it.path && it.path === here.path) || (!it.path && it.folder != null && it.folder === here.folder);
      const href = it.path && outOf.has(it.path) ? outOf.get(it.path) : it.folder != null && folderOut.has(it.folder) ? folderOut.get(it.folder) : null;
      const label = `<span class="site-t">${esc(it.title || 'Untitled')}</span>`;
      const link = href ? `<a class="site-link" href="${esc(up + enc(href))}"${isHere ? ' aria-current="page"' : ''}>${label}</a>` : `<span class="site-link site-part">${label}</span>`;
      if (!kids.length) return `<li>${link}</li>`;
      if (!open.has(it) && !fullNav) return `<li class="site-folder"><div class="site-row"><span class="site-tog">${CHEV}</span>${link}</div></li>`;
      return `<li class="site-folder"><details${open.has(it) ? ' open' : ''}><summary class="site-row"><span class="site-tog">${CHEV}</span>${link}</summary>${list(kids, depth + 1)}</details></li>`;
    }).join('') + '</ul>';
    const dl = nav.downloads.filter(f => fileSet.has(f) && !missing.has(f)).slice(0, 200);
    return (nav.tree.length ? list(nav.tree, 0) : '<p class="site-empty">No pages yet.</p>')
      + (dl.length ? `<div class="site-downloads"><p class="site-dl-head">Files</p><ul class="site-list">${dl.map(f => `<li><a class="site-link site-dl" href="${esc(up + enc(f))}" download title="${esc(f)}">${DOWNLOAD}<span class="site-t">${esc(baseOf(f))}</span></a></li>`).join('')}</ul></div>` : '');
  }
  const when = at => new Date(at * 1000).toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' });
  const exported = `Exported on ${new Date().toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' })}.`;
  const crumb = (up, items) => items.map(([text, href]) => `<li>${href ? `<a href="${esc(up + enc(href))}">${esc(text)}</a>` : `<span aria-current="page">${esc(text)}</span>`}</li>`).join('');
  const pathCrumbs = (up, path, folderOnly) => {
    const parts = path ? path.split('/') : [];
    return crumb(up, [[repoName, homeOut], ...parts.map((part, i) => {
      const last = i === parts.length - 1, sub = parts.slice(0, i + 1).join('/');
      return last && !folderOnly ? [part, null] : [part, folderOut.get(sub) || null];
    })]);
  };
  const layout = ({ out, pageTitle, here, crumbs, body, meta = '', foot = '', toc = '' }) => {
    const up = upOf(out);
    return `<!doctype html>
<html lang="${esc(lang)}" data-mdx-root="${esc(up)}" data-mdx-page="${esc(enc(out))}" data-mdx-index="${esc(enc(assets + '/search-index.js'))}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="Docs editor">
<meta http-equiv="Content-Security-Policy" content="${CSP}">
<meta name="referrer" content="no-referrer">
<title>${esc(pageTitle === repoName ? repoName : `${pageTitle} · ${repoName}`)}</title>
<link rel="stylesheet" href="${esc(up + enc(assets + '/site.css'))}">
<script src="${esc(up + enc(assets + '/search.js'))}" defer></script>
</head>
<body class="mode-site">
<input type="checkbox" id="mdx-dark" class="mdx-dark" aria-label="Switch between light and dark">
<input type="checkbox" id="mdx-nav" class="mdx-dark" aria-label="Show the pages">
<div class="site">
<aside class="site-side">
<a class="site-home" href="${esc(up + enc(homeOut))}">${LOGO}<span>${esc(repoName)}</span></a>
${searchBox('Search the docs')}
<nav class="site-tree" aria-label="Pages">${navHtml(up, here)}</nav>
<div class="site-side-foot"><p class="site-synced">${esc(exported)}</p></div>
</aside>
<label for="mdx-nav" class="site-scrim" aria-hidden="true"></label>
<main class="site-main">
<header class="site-bar"><label for="mdx-nav" class="site-navbtn" title="Pages">${SIDEBAR}</label><ol class="site-crumbs" aria-label="Location in the repository">${crumbs}</ol><span class="site-spacer"></span>${themeButton}</header>
<div class="site-body">
<div class="site-article">
${meta ? `<p class="site-meta">${meta}</p>\n` : ''}<article class="md site-doc">
${body}
</article>
${foot ? `<footer class="site-foot">${foot}</footer>` : ''}
</div>
${toc}
</div>
</main>
</div>
</body>
</html>
`;
  };

  const enc8 = new TextEncoder(), out = [], index = { pages: [], secs: [] };
  k = 0;
  for (const p of paths) {
    if (++k % 20 === 0) { onProgress(`Writing pages: ${k} of ${paths.length}…`); await new Promise(r => setTimeout(r)); }
    const o = outOf.get(p), up = upOf(o), page = texts[p], info = nav.pages[p], box = boxes.get(p);
    const pi = index.pages.push([enc(o), title(p)]) - 1;
    for (const s of sectionsOf(box)) index.secs.push([pi, s.id, s.path, s.text]);
    let meta = '';
    if (info.draft) meta = `<span class="site-draft">Draft</span><span>Not published yet: this export was made from a working copy.</span>`;
    else if (page.updated) meta = `<span>Last changed by ${esc(page.updated.name)} on ${esc(when(page.updated.at))}.</span>`;
    const foot = [];
    if (info.tags.length) foot.push(`<div class="site-tags"><span class="site-foot-head">Tags</span>${info.tags.map(t => `<a class="site-tag" href="${esc(up + enc(tagOut.get(t)))}">#${esc(t)}</a>`).join('')}</div>`);
    const back = page.backlinks.filter(b => outOf.has(b));
    if (back.length) foot.push(`<div class="site-backlinks"><span class="site-foot-head">Pages that link here</span><ul>${back.map(b => `<li><a href="${esc(up + enc(outOf.get(b)))}">${esc(title(b))}</a></li>`).join('')}</ul></div>`);
    const i = order.indexOf(p);
    if (i >= 0) {
      const pn = (q, rel) => q ? `<a class="site-pn ${rel}" href="${esc(up + enc(outOf.get(q)))}" rel="${rel}"><span class="site-pn-dir">${rel === 'prev' ? 'Previous' : 'Next'}</span><span>${esc(title(q))}</span></a>` : '<span></span>';
      foot.push(`<div class="site-pns">${pn(order[i - 1], 'prev')}${pn(order[i + 1], 'next')}</div>`);
    }
    const hs = heads.get(p).filter(h => h.level === 2 || h.level === 3);
    const toc = hs.length > 1 ? `<nav class="site-toc" aria-label="On this page"><p class="site-toc-head">On this page</p><ul>${hs.map(h => `<li class="l${h.level}"><a href="#h-${esc(h.id)}">${esc(h.text)}</a></li>`).join('')}</ul></nav>` : '';
    out.push({ name: o, html: layout({ out: o, pageTitle: title(p), here: { path: p }, crumbs: pathCrumbs(up, p), body: box.innerHTML, meta, foot: foot.join(''), toc }) });
  }
  // Folders without a README of their own: a listing.
  for (const d of folders) {
    if (landingOf(d)) continue;
    const o = folderOut.get(d), up = upOf(o);
    const items = [];
    for (const p of paths) if (nav.pages[p].nav && dirOf(p) === d && !isLanding(p)) items.push([title(p), outOf.get(p)]);
    for (const f of folders) if (f && dirOf(f) === d) { const l = landingOf(f); items.push([l ? title(l) : baseOf(f), folderOut.get(f)]); }
    items.sort((a, b) => a[0].localeCompare(b[0]));
    const dl = nav.downloads.filter(f => dirOf(f) === d && fileSet.has(f) && !missing.has(f));
    const name = d ? baseOf(d) : repoName;
    const body = `<h1>${esc(name)}</h1>` + (items.length ? `<ul class="site-index">${items.map(([t, h]) => `<li><a href="${esc(up + enc(h))}">${esc(t)}</a></li>`).join('')}</ul>` : '<p class="site-empty">This folder has no pages.</p>')
      + (dl.length ? `<ul class="site-index">${dl.map(f => `<li><a href="${esc(up + enc(f))}" download>${esc(baseOf(f))}</a></li>`).join('')}</ul>` : '');
    out.push({ name: o, html: layout({ out: o, pageTitle: name, here: { folder: d }, crumbs: pathCrumbs(up, d, true), body }) });
  }
  // Tags: every tag, and the pages with each.
  if (tagsIndex) {
    const up = upOf(tagsIndex);
    const body = `<h1>Tags</h1><ul class="site-tagcloud">${[...allTags].sort((a, b) => a[0].localeCompare(b[0])).map(([t, ps]) => `<li><a class="site-tag" href="${esc(up + enc(tagOut.get(t)))}">#${esc(t)}</a><span class="site-count">${ps.length}</span></li>`).join('')}</ul>`;
    out.push({ name: tagsIndex, html: layout({ out: tagsIndex, pageTitle: 'Tags', here: {}, crumbs: crumb(up, [[repoName, homeOut], ['Tags', null]]), body }) });
    for (const [t, ps] of allTags) {
      const o = tagOut.get(t), u = upOf(o);
      const list = ps.map(p => [title(p), outOf.get(p)]).sort((a, b) => a[0].localeCompare(b[0]));
      const b = `<h1>#${esc(t)}</h1><ul class="site-index">${list.map(([x, h]) => `<li><a href="${esc(u + enc(h))}">${esc(x)}</a></li>`).join('')}</ul>`;
      out.push({ name: o, html: layout({ out: o, pageTitle: '#' + t, here: {}, crumbs: crumb(u, [[repoName, homeOut], ['Tags', tagsIndex], ['#' + t, null]]), body: b }) });
    }
  }

  onProgress('Packing the .zip…');
  const top = (repoName.replace(/[^\w.-]+/g, '-').replace(/^[.-]+/, '') || 'docs') + '-site';
  const now = Date.now();
  const zip = [
    ...out.map(f => ({ name: `${top}/${f.name}`, data: enc8.encode(f.html), date: now })),
    { name: `${top}/${assets}/site.css`, data: enc8.encode(siteCss(editorCss, siteCssText)), date: now },
    { name: `${top}/${assets}/search.js`, data: enc8.encode(SEARCH_JS), date: now },
    { name: `${top}/${assets}/search-index.js`, data: enc8.encode(`window.mdxSite=${JSON.stringify(index)};\n`), date: now },
    ...files.map(f => ({ ...f, name: `${top}/${f.name}`, date: now })),
  ];
  const blob = await makeZip(zip);
  return { blob, name: `${top}-${new Date().toISOString().slice(0, 10)}.zip`, pages: paths.length, files: files.length, missing: missing.size };
}
