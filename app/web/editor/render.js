/* Rendering Markdown outside the editor's own preview: the site and the conflict view.
   MD.parse escapes raw HTML and checks every URL; this adds diagrams, pictures from the repository
   (through `imageUrl`, never another site: remote pictures are not loaded) and read-only checkboxes. */
import { MD } from './md.js';
import { MM } from './mm.js';

let uniq = 0;

export function renderMarkdown(el, text, { imageUrl = null, wiki = null } = {}) {
  const r = MD.parse(text, { relImg: true, wiki: wiki || undefined });
  el.innerHTML = r.html;
  for (const im of el.querySelectorAll('img[data-rel]')) {
    const u = imageUrl ? imageUrl(im.dataset.rel) : null;
    im.removeAttribute('data-rel');
    if (u) { im.src = u; im.loading = 'lazy'; }
  }
  for (const im of el.querySelectorAll('img[data-remote]')) {
    const a = document.createElement('a');
    a.className = 'site-remote';
    a.href = im.getAttribute('data-remote');
    a.target = '_blank'; a.rel = 'noopener noreferrer';
    a.title = 'A picture on another site, not loaded here';
    a.textContent = (im.alt || 'Picture') + ' (on another site)';
    im.replaceWith(a);
  }
  for (const cb of el.querySelectorAll('input[type=checkbox]')) cb.disabled = true;
  diagrams(el);
  return r;
}

// Every ```mermaid block MD.parse left in `el`, drawn (MM escapes all labels), or its source and the error.
// `later`: a page with a great many goes on drawing between the reader's clicks, for as long as it is shown.
export function diagrams(el, later = false) {
  const until = performance.now() + 250;
  for (const m of el.querySelectorAll('.mmd[data-src]')) {
    if (later && performance.now() > until) {
      setTimeout(() => { if (m.isConnected) diagrams(el, true); });
      return;
    }
    const src = m.dataset.src;
    m.removeAttribute('data-src');
    const d = MM.render(src);
    if (d.svg) {
      const c = document.createElement('div');
      c.className = 'mmd-canvas';
      c.innerHTML = d.svg.split(MM.PREFIX).join('r' + (++uniq) + '-');   // ids unique on the page
      m.replaceChildren(c);
    } else {
      const pre = document.createElement('pre'), code = document.createElement('code'), err = document.createElement('div');
      pre.className = 'mmd-src';
      code.innerHTML = MD.highlight(src, 'mermaid');
      pre.append(code);
      err.className = 'mmd-err'; err.setAttribute('role', 'status');
      err.textContent = (d.line != null ? `Line ${d.line + 1}: ` : '') + d.error;
      m.replaceChildren(pre, err);
    }
  }
}
