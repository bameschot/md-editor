/* What is copied, as the Markdown it stands for: pasting it here keeps links to pages, callouts, diagrams and
   footnotes, which the HTML of a page doesn't say. The Visual view (visual.js) has the Markdown of what it copies;
   for the preview it is made here, from the blocks that were selected. */
import { MD } from './md.js';
import { elements, write, styleOf } from './mdwrite.js';
import { isEl, isText } from './vstruct.js';

let last = null;                                // {text, md} as last copied (Firefox may not keep the Markdown)
const plain = s => s.replace(/\r\n?/g, '\n');
// Put on the clipboard. `inline`: a piece of one line. opts: what the document is parsed with.
export function putBoard(data, text, md, inline, opts) {
  data.setData('text/plain', text);
  last = md ? { text: plain(text), md } : null;
  if (!md) return;
  const t = document.createElement('template');
  t.innerHTML = MD.parse(md, opts).html;
  for (const x of t.content.querySelectorAll('.cb-bar,.callout-title > svg')) x.remove();
  // (for other programs: a diagram is its source, and an address only means something here isn't a link)
  for (const x of t.content.querySelectorAll('.mmd')) { const p = document.createElement('pre'), c = document.createElement('code'); c.className = 'language-mermaid'; c.textContent = x.dataset.src || ''; p.append(c); x.replaceWith(p); }
  for (const a of t.content.querySelectorAll('a')) if (!/^(?:https?:|mailto:|tel:)/i.test(a.getAttribute('href') || '')) a.replaceWith(...a.childNodes);
  const one = t.content.children.length === 1 && t.content.firstElementChild;
  data.setData('text/markdown', md);
  data.setData('text/html', inline && one && one.tagName === 'P' ? one.innerHTML : t.innerHTML);
}
export const keepBoard = (text, md) => { last = md ? { text: plain(text), md } : null; };
// The Markdown of what is on the clipboard, if it was copied here.
export const boardMd = (text, own) => own || (last && last.text === plain(text) ? last.md : '');

const WHOLE = '.mmd,.embed,.toc,hr,dl', LINE = 'p,h1,h2,h3,h4,h5,h6,td,th,.callout-title', BLOCKS = 'p,h1,h2,h3,h4,h5,h6,ul,ol,pre,blockquote,table,.callout,' + WHOLE;
const span = (a, b) => { const r = document.createRange(); r.setStart(...a); r.setEnd(...b); return r; };
// Texts and pictures, without what a block only shows (buttons, a diagram's drawing).
function bits(el) {
  const w = document.createTreeWalker(el, 5, n => (isEl(n) && n.matches('.cb-bar,.mmd,svg') ? 2 : isText(n) || n.nodeName === 'IMG' ? 1 : 3)), out = [];
  while (w.nextNode()) out.push(w.currentNode);
  return out;
}
const size = n => (isText(n) ? n.length : 1), count = el => bits(el).reduce((s, n) => s + size(n), 0);
// Place n among them: for a selection's start the later of two that are the same, for its end the earlier.
function placeAt(el, n, end) {
  const all = bits(el);
  for (const x of all) {
    if (end ? n <= size(x) : n < size(x)) return isText(x) ? [x, n] : [x.parentNode, [...x.parentNode.childNodes].indexOf(x) + (n ? 1 : 0)];
    n -= size(x);
  }
  return [el, end ? el.childNodes.length : 0];
}
// A table of the rows that were reached.
function rowsOf(table, q) {
  const rows = [...table.querySelectorAll('tr')].filter(x => q.intersectsNode(x)).map(x => x.cloneNode(true)), t = elements('<div class="table-wrap"><table><thead></thead><tbody></tbody></table></div>')[0];
  rows.forEach((x, k) => {
    if (!k) for (const c of [...x.children]) { const h = document.createElement('th'); for (const a of c.attributes) h.setAttribute(a.name, a.value); h.append(...c.childNodes); c.replaceWith(h); }
    t.querySelector(k ? 'tbody' : 'thead').append(x);
  });
  return t;
}
// The part of `box` (one block in it) that a range holds, as a block. `inline`: it is a piece of one line.
function partOf(box, q) {
  let n = q.commonAncestorContainer, part = q.cloneContents();
  if (!isEl(n)) n = n.parentNode;
  const table = n.closest('.table-wrap'), li = n.closest('li');
  const line = n.closest(LINE) || (li && !part.querySelector(BLOCKS) ? li : null), inline = !!line && box.contains(line);
  if (!inline && table && box.contains(table)) { part = rowsOf(table, q); n = table.parentNode; }
  for (const to = inline ? line : box; n !== to; n = n.parentNode) { const c = n.cloneNode(false); c.append(part); part = c; }
  const d = document.createElement(inline ? 'p' : 'div');
  d.append(part);
  for (const x of d.querySelectorAll('input')) if (inline) x.remove();
  for (const x of d.querySelectorAll('li.task')) if (![...x.children].some(c => c.tagName === 'INPUT')) { const i = document.createElement('input'); i.type = 'checkbox'; i.toggleAttribute('checked', x.classList.contains('done')); x.prepend(i); }
  return { els: inline ? [d] : [...d.children], inline };
}
// What a range in the preview holds, as Markdown: {md, inline}, or null where its text is all there is to it.
// `shown`: the preview's elements, one for each block of `text`.
export function markdownOf(r, shown, text, opts) {
  const n = isEl(r.commonAncestorContainer) ? r.commonAncestorContainer : r.commonAncestorContainer.parentNode, style = styleOf(text);
  if (n.closest('pre,.mmd')) return null;
  const inside = n.closest('.embed,dl,.footnotes');
  if (inside) {                                 // (in something shown from elsewhere: as it is shown)
    const c = inside.cloneNode(true), box = document.createElement('div'), to = [r.startContainer, r.startOffset], z = [r.endContainer, r.endOffset];
    const a = count(span([inside, 0], to).cloneContents()), b = count(span([inside, 0], z).cloneContents());
    box.append(c);
    const { els } = partOf(box, span(placeAt(c, a), placeAt(c, b, true))), all = els.flatMap(x => (x.matches('.embed,.footnotes,dl') ? [...x.children] : [x]));
    for (const x of all) for (const y of x.querySelectorAll('.fnref,.fn-back')) y.remove();
    const lines = all.map(x => { if (/^D[TD]$/.test(x.tagName) || x.matches('.embed-head')) { const p = document.createElement('p'); p.append(...x.childNodes); return p; } return x; });
    return lines.length ? { md: write(lines, style), inline: lines.length === 1 && lines[0].tagName === 'P' } : null;
  }
  const { blocks, defs } = MD.parse(text, { ...opts, edit: true }), out = [];
  let one = false;
  for (let k = 0; k < blocks.length && k < shown.length; k++) {
    const el = shown[k], made = elements(blocks[k].html);
    if (!r.intersectsNode(el) || !made.length) continue;
    const all = count(el), a = el.contains(r.startContainer) ? count(span([el, 0], [r.startContainer, r.startOffset]).cloneContents()) : 0, z = el.contains(r.endContainer) ? count(span([el, 0], [r.endContainer, r.endOffset]).cloneContents()) : all;
    if (made.length > 1 || el.matches(WHOLE) || (!a && z === all && !(el.matches(LINE) && el.contains(n)))) { if (z || el.matches(WHOLE)) out.push(...made.map(x => x.cloneNode(true))); continue; }
    if (z <= a) continue;                       // (only its edge was reached)
    const box = document.createElement('div');
    box.append(made[0].cloneNode(true));
    const { els, inline } = partOf(box, span(placeAt(box, a), placeAt(box, z, true)));
    one = inline && el.contains(n);
    out.push(...els);
  }
  if (!out.length) return null;
  const notes = shown[blocks.length], md = write(out, style);
  return { md: notes && notes.matches('.footnotes') && r.intersectsNode(notes) ? [md, ...notesIn(md, text, defs.notes)].join('\n\n') : md, inline: one };
}
// The definitions of the footnotes that some Markdown names, as they are in the document.
function notesIn(md, text, notes) {
  const lines = text.split('\n'), seen = new Set([...md.matchAll(/\[\^([^\]\s]+)\]/g)].map(m => m[1].toLowerCase()));
  return Object.keys(notes).filter(id => seen.has(id)).map(id => lines.slice(notes[id].line, notes[id].line + notes[id].lines.length).join('\n'));
}
