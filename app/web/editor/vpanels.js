/* The boxes of the Visual view for what isn't typed in the page itself: the source of a diagram, an embedded
   page, a definition list or a footnote (createPart), shown right under it, and the page's front matter as
   fields above the page (createDetails).

   They stand beside the page, not in it: the page keeps room for the box with a margin under the block. What
   is typed goes into the document with every key, so the block above shows it at once, and all that is typed
   until the box closes is one step for Undo. Text that would no longer be that block, or would change what
   follows it, waits in the box until it fits. */
import { readFields, findField, setField, dropFields } from './frontmatter.js';

const make = (html, D = document) => { const t = D.createElement('template'); t.innerHTML = html.trim(); return t.content.firstElementChild; };
const FENCE = /^ {0,3}(`{3,}|~{3,})/;

/* ---------- The text in the box, and the lines it stands for ---------- */
const NAMES = { diagram: 'Diagram', embed: 'Embedded page', dl: 'Definition list', block: 'Source', note: 'Footnote' };
const TROUBLE = {
  diagram: 'Not in the page yet: it would change the text after the diagram.',
  embed: 'Type the name of a document, and #heading for a part of it.',
  dl: 'Not in the page yet: a term, then “: ” and what it means on the next line.',
  block: 'Not in the page yet: it would change the text around it.',
  note: 'Not in the page yet: it would change the text after the footnote.',
};
function reader(p) {
  const same = { show: () => p.raw.join('\n'), put: t => t.split('\n') };
  if (p.kind === 'embed') {
    const m = /^!\[\[([^[\]|\n]*)(\|[^[\]\n]*)?\]\]/.exec(p.raw[0]) || ['', '', ''];
    return { show: () => m[1], put: t => (/^[^[\]|\n]*[^[\]|\n\s][^[\]|\n]*$/.test(t) ? [`![[${t.trim()}${m[2] || ''}]]`] : null) };
  }
  if (p.kind !== 'diagram') return same;
  const f = FENCE.exec(p.raw[0]), ind = /^ */.exec(p.raw[0])[0], own = new RegExp('^ {0,' + ind.length + '}'), last = p.raw[p.raw.length - 1];
  const shut = p.raw.length > 1 && /^ {0,3}(?:`{3,}|~{3,})[ \t]*$/.test(last) && FENCE.exec(last)[1].startsWith(f[1]);
  return {
    show: () => p.raw.slice(1, shut ? -1 : undefined).map(l => l.replace(own, '')).join('\n'),
    put: t => {
      // (a fence in the text needs a longer one around it)
      const body = t.split('\n'), longest = Math.max(0, ...body.map(l => { const m = FENCE.exec(l); return m && m[1][0] === f[1][0] ? m[1].length : 0; }));
      const more = f[1][0].repeat(Math.max(0, longest + 1 - f[1].length));
      return [ind + more + p.raw[0].slice(ind.length).replace(/^[`~]+/, f[1]), ...body.map(l => l && ind + l), more || !shut ? ind + f[1] + more : last];
    },
  };
}

/* h: pane, root, mac; vis(): the Visual view; drawDiagram(el, src, whole, first): draw it, keeping the last good one
   while there is a mistake (whole: with its buttons, the box is closed; first: it was just opened); pages(typed): names to offer;
   openPage(name); guide(): the Mermaid guide; toast(text); typing: suggestions and closing pairs in a diagram's source:
   start(area, box), input(e), key(e): whether it took the key, moved(): the box did, stop(). */
export function createPart(h) {
  const box = make(`<div class="v-part" role="group" hidden>
    <div class="v-part-bar"><span class="v-part-name"></span><span class="v-part-msg" role="status"></span>
      <button type="button" data-part="guide">Guide</button><button type="button" data-part="open">Open</button>
      <button type="button" data-part="delete" aria-label="Delete" title="Delete"><svg class="ic"><use href="#i-trash"/></svg></button><button type="button" class="v-part-done" data-part="done">Done</button></div>
    <textarea spellcheck="false" autocapitalize="off" autocomplete="off"></textarea>
    <input type="text" list="visualPages" spellcheck="false" autocapitalize="off" autocomplete="off"><datalist id="visualPages"></datalist>
    <div class="md v-part-show" aria-hidden="true"></div></div>`);
  h.pane.append(box);
  const q = s => box.querySelector(s), area = q('textarea'), line = q('input'), show = q('.v-part-show'), msg = q('.v-part-msg');
  let p = null, text = null, field = null, anchor = null, waits = false, timer = 0, since = 0;

  function letGo() {
    if (!anchor) return;
    anchor.style.marginBottom = ''; if (!anchor.getAttribute('style')) anchor.removeAttribute('style');
    anchor.classList.remove('v-open'); if (!anchor.className) anchor.removeAttribute('class');
    anchor = null;
  }
  // The box under its block, which keeps the room for it.
  function place() {
    if (!p) return;
    const el = h.vis().partEl(p), to = el && (el.matches('.fnref') ? h.vis().lineEl(el) : el);
    if (!to) return;
    if (to !== anchor) { letGo(); anchor = to; to.classList.add('v-open'); }
    const gap = box.offsetHeight + 28 + 'px';
    if (to.style.marginBottom !== gap) to.style.marginBottom = gap;
    const b = to.getBoundingClientRect(), v = h.pane.getBoundingClientRect(), w = Math.min(Math.max(b.width, 340), h.pane.clientWidth - 16);
    box.style.width = w + 'px';
    box.style.left = Math.max(8, Math.min(b.left - v.left, h.pane.clientWidth - w - 8)) + 'px';
    box.style.top = b.bottom - v.top + h.pane.scrollTop + 13 + 'px';
    h.typing.moved();
  }
  function drawn(first) {
    const el = h.vis().partEl(p);
    if (!el) return;
    if (p.kind === 'diagram') h.drawDiagram(el, text.show(), false, first);
    if (p.kind === 'note') {                     // the text itself stands far below: shown here too
      const li = h.vis().noteEl(p), copy = li && li.cloneNode(true);
      if (copy) for (const x of copy.querySelectorAll('.fn-back')) x.remove();
      show.replaceChildren(...(copy ? copy.childNodes : []));
      show.hidden = el.matches('li') || !show.textContent.trim() && !show.querySelector('img');
    }
    place();
  }
  function grow() { if (field === area) area.rows = Math.max(p.kind === 'note' ? 2 : 4, Math.min(18, area.value.split('\n').length)); }
  function put() {
    clearTimeout(timer); timer = 0;
    if (!p) return;
    const raw = text.put(field.value);
    waits = !raw || (raw.join('\n') !== p.raw.join('\n') && !h.vis().setPart(p, raw));
    msg.textContent = waits ? TROUBLE[p.kind] : '';
    drawn();
  }
  function open(el) {
    close();
    const part = h.vis().partAt(el);
    if (!part) return;
    p = part; text = reader(p); field = p.kind === 'embed' ? line : area; waits = false; since = performance.now();
    h.vis().newStep();
    area.hidden = field !== area; line.hidden = field !== line; show.hidden = true;
    q('.v-part-name').textContent = NAMES[p.kind]; box.setAttribute('aria-label', NAMES[p.kind]); msg.textContent = '';
    if (p.kind === 'diagram') area.setAttribute('aria-autocomplete', 'list'); else area.removeAttribute('aria-autocomplete');
    field.setAttribute('aria-label', { diagram: 'Diagram source (Mermaid)', embed: 'Document to show', note: 'Footnote text' }[p.kind] || 'Markdown source');
    area.classList.toggle('v-text', p.kind === 'note'); area.spellcheck = p.kind === 'note';
    q('[data-part="guide"]').hidden = p.kind !== 'diagram'; q('[data-part="open"]').hidden = p.kind !== 'embed';
    field.value = text.show(); grow(); offer();
    box.hidden = false;
    if (p.kind === 'diagram') h.typing.start(area, box);
    drawn(true);
    field.focus({ preventScroll: true });
    const n = p.kind === 'embed' || p.kind === 'note' ? field.value.length : 0;
    field.setSelectionRange(n, n); area.scrollTop = 0;
    reveal();
  }
  // The box in sight, with as much of its block as there is room for.
  function reveal() {
    const b = box.getBoundingClientRect(), v = h.pane.getBoundingClientRect(), low = Math.min(v.bottom, window.visualViewport ? visualViewport.offsetTop + visualViewport.height : v.bottom);
    if (b.bottom > low - 12) h.pane.scrollTop += Math.min(b.bottom - low + 12, b.top - v.top - 12); else if (b.top < v.top + 12) h.pane.scrollTop -= v.top + 12 - b.top;
  }
  // The block above the box grew while typing in it, or the window got lower (a phone's keyboard came up).
  function follow() { if (p && box.contains(document.activeElement) && box.offsetHeight < h.pane.clientHeight - 24) reveal(); }
  addEventListener('resize', follow);
  // `focus`: back into the page, to the block.
  function close(focus) {
    if (!p) return;
    h.typing.stop();
    if (timer) put();
    if (!waits && /^(?:note|block|dl)$/.test(p.kind) && /\S\s*\n\s*$/.test(field.value)) { field.value = field.value.trimEnd(); put(); }
    const was = p, src = text.show(), lost = waits, gone = was.kind === 'block' && !field.value.trim(), el = h.vis().partEl(was);
    // (what is below the box stays where it is on the screen)
    const v = h.pane.getBoundingClientRect(), up = box.getBoundingClientRect().bottom < v.top + v.height / 2 ? box.getBoundingClientRect().height + 28 : 0, over = box.getBoundingClientRect().bottom < v.top;
    p = null; letGo(); box.hidden = true;
    if (over) h.pane.scrollTop -= up;
    if (el && was.kind === 'diagram') h.drawDiagram(el, src, true);
    if (gone) h.vis().dropPart(was); else if (lost) h.toast('The last change could not be written there, so it was left out.');
    h.vis().newStep();
    if (focus) h.vis().toPart(was);
  }
  // The document changed elsewhere: the box stays if its part is still there as it was. Else it goes, and what
  // it held is in the document's history.
  function again() {
    if (!p) return;
    const now = h.vis().same(p);
    if (now) { Object.assign(p, now); drawn(); return; }
    p = null; letGo(); box.hidden = true; h.typing.stop();
    h.toast('This was changed elsewhere meanwhile, so its box was closed.');
  }
  function offer() { if (field === line) q('datalist').replaceChildren(...h.pages(line.value).map(t => { const o = document.createElement('option'); o.value = t; return o; })); }

  box.addEventListener('input', e => {
    if (!p) return;
    if (e.isComposing) { if (p.kind === 'diagram') h.typing.input(e); return; }
    grow(); offer(); clearTimeout(timer);
    if (h.vis().text().length < 30000) put(); else { place(); timer = setTimeout(() => { put(); follow(); }, 200); }
    follow();
    if (p.kind === 'diagram') h.typing.input(e);
  });
  box.addEventListener('compositionend', () => { if (p) put(); });
  box.addEventListener('keydown', e => {
    if (e.isComposing || !p) return;
    const mod = h.mac ? e.metaKey : e.ctrlKey, run = fn => { e.preventDefault(); e.stopPropagation(); fn(); };
    if (p.kind === 'diagram' && e.target === area && h.typing.key(e)) { e.preventDefault(); e.stopPropagation(); }
    else if (e.key === 'Escape' || (e.key === 'Enter' && (mod || e.target === line))) run(() => close(true));
    else if (e.key === 'Enter' && e.target === area && !e.shiftKey && p.kind !== 'note') {          // a new line begins like the one before
      const s = area.value.slice(0, area.selectionStart), ind = /^[ \t]*/.exec(s.slice(s.lastIndexOf('\n') + 1))[0];
      if (ind) run(() => { if (!document.execCommand('insertText', false, '\n' + ind)) { area.setRangeText('\n' + ind, area.selectionStart, area.selectionEnd, 'end'); grow(); put(); } });
    }
  });
  box.addEventListener('click', e => {
    const b = e.target.closest('[data-part]'), what = b && b.dataset.part;
    if (!what || !p) return;
    if (what === 'done') close(true);
    else if (what === 'guide') h.guide();
    else if (what === 'open') { const to = line.value; close(); h.openPage(to); }
    else if (what === 'delete') { const was = p; waits = false; close(); h.vis().dropPart(was); h.root.focus({ preventScroll: true }); }
  });
  // Elsewhere: a click, once it is done (what is clicked must not move away under it), or Tab.
  let pressed = false;
  document.addEventListener('pointerdown', () => { pressed = true; }, true);
  document.addEventListener('pointerup', () => { setTimeout(() => { pressed = false; }, 0); }, true);
  document.addEventListener('click', e => { if (p && e.timeStamp > since && !e.composedPath().includes(box) && !e.target.closest('dialog')) close(); });
  box.addEventListener('focusout', e => { if (p && !pressed && e.relatedTarget && !box.contains(e.relatedTarget) && !e.relatedTarget.closest('dialog')) close(); });
  // (a frame later: room made for the box gives the page another size, which is watched too)
  let sized = 0;
  const sizes = new ResizeObserver(() => { sized ||= requestAnimationFrame(() => { sized = 0; place(); }); });
  sizes.observe(box); sizes.observe(h.root);
  return { open, close, again, line: () => (p ? p.at : null), flush: () => { if (timer) put(); }, isOpen: () => !!p };
}

/* ---------- The page's details ---------- */
const FIELDS = [
  { key: 'title', name: 'Title', first: true, text: true },
  { key: 'description', name: 'Description', text: true, long: true },
  { key: 'tags', name: 'Tags', list: true, hint: 'separated by commas' },
  { key: 'owner', also: ['owners'], name: 'Owner', names: true, hint: 'who looks after this page' },
  { key: 'review', name: 'Review on', date: true },
  { key: 'reviewed', name: 'Last reviewed', date: true },
  { key: 'order', name: 'Order in the menu', num: true },
];
const isDate = v => /^\d{4}-\d\d-\d\d$/.test(v);
const shown = f => (Array.isArray(f.v) ? f.v.join(', ') : f.v);

/* h: box, the element for them; vis(): the Visual view; focus(): back to the page. */
export function createDetails(h) {
  const box = h.box;
  let was = null, openNow = false, asked = false;
  const id = k => 'vd-' + k.replace(/[^\w-]/g, c => c.codePointAt(0).toString(16));
  function rows(fm) {
    const known = FIELDS.map(d => ({ ...d, f: findField(fm, d.key, ...(d.also || [])) })), used = new Set(known.map(d => d.f));
    const own = (fm ? fm.fields : []).filter(f => !used.has(f)).map(f => ({ key: f.key, name: f.key, own: true, f }));
    return [...known, ...own].map(d => ({ ...d, key: d.f ? d.f.key : d.key }));
  }
  function draw(fm) {
    const list = rows(fm), head = box.querySelector('.v-details-head');
    const title = findField(fm, 'title'), tags = findField(fm, 'tags');
    head.setAttribute('aria-expanded', String(openNow));
    head.querySelector('.v-details-sum').textContent = openNow ? '' : [title && title.plain && shown(title), tags && tags.plain && shown(tags)].filter(Boolean).join(' · ');
    const body = box.querySelector('.v-details-body');
    body.hidden = !openNow;
    const sign = list.map(d => d.key + (d.f && !d.f.plain ? '!' : '') + (d.date && d.f && d.f.v && !isDate(d.f.v) ? '?' : '')).join('\n');
    if (body.dataset.sign !== sign && !(body.contains(document.activeElement) && document.activeElement.dataset.key)) {
      body.dataset.sign = sign;
      body.replaceChildren(...list.map(d => {
        const row = make('<div class="v-details-row"><label></label></div>'), label = row.firstElementChild;
        label.textContent = d.name;
        if (d.f && !d.f.plain) { const s = make('<span class="v-details-kept">Kept as it is. Change it in the Markdown view.</span>'); label.replaceWith(make('<span></span>')); row.firstElementChild.textContent = d.name; row.append(s); return row; }
        const x = make(d.long ? '<textarea rows="2"></textarea>' : '<input type="text">');
        x.id = label.htmlFor = id(d.key); x.dataset.key = d.key; x.placeholder = d.hint || '';
        if (d.date && (!d.f || !d.f.v || isDate(d.f.v))) x.type = 'date';
        if (d.num) x.inputMode = 'decimal';
        x.autocomplete = 'off';
        row.append(x);
        return row;
      }), make('<div class="v-details-foot"><button type="button" class="btn" data-details="remove">Remove details</button></div>'));
    }
    for (const x of body.querySelectorAll('[data-key]')) {
      const d = list.find(y => y.key.toLowerCase() === x.dataset.key.toLowerCase());
      if (d && x !== document.activeElement) x.value = d.f ? shown(d.f) : '';
    }
  }
  // The text changed, or is another one (`fresh`).
  function update(text, fresh) {
    if (fresh) { asked = openNow = false; was = null; }
    const fm = readFields(text), now = fm ? text.split(/\r\n?|\n/).slice(0, fm.end + 1).join('\n') : '';
    box.hidden = !fm && !asked;
    if (now === was && !fresh) return;
    was = now;
    if (!box.hidden) draw(fm);
  }
  // Open, also for a page without any (they are written with the first field filled in).
  function show() {
    asked = openNow = true; was = null;
    update(h.vis().text());
    h.scroll();
    const x = box.querySelector('[data-key]'); if (x) x.focus();
  }
  function write(x) {
    const text = h.vis().text(), d = rows(readFields(text)).find(y => y.key.toLowerCase() === x.dataset.key.toLowerCase());
    if (!d) return;
    let v = x.value.replace(/\s*\n\s*/g, ' ');
    if (d.f && shown(d.f) === v.trim()) return;
    if (d.list) v = v.split(!d.f || d.f.form === 'list' || d.f.form === 'items' ? ',' : /[,\s]+/).map(s => s.trim().replace(/^#/, ''));
    else if (d.names || (d.f && Array.isArray(d.f.v))) v = v.split(',');
    h.vis().setSource(setField(text, d.key, v, { text: d.text || d.own && d.f.q !== '', list: d.list || (d.f && Array.isArray(d.f.v)), first: d.first }));
  }
  box.addEventListener('focusin', e => { if (e.target.dataset.key) h.vis().newStep(); });
  box.addEventListener('focusout', e => { if (e.target.dataset.key) setTimeout(() => { was = null; if (!box.contains(document.activeElement) || !document.activeElement.dataset.key) update(h.vis().text()); }, 0); });
  box.addEventListener('input', e => { if (e.target.dataset.key && !e.isComposing) write(e.target); });
  box.addEventListener('compositionend', e => { if (e.target.dataset.key) write(e.target); });
  box.addEventListener('keydown', e => {
    if (e.isComposing) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); asked = openNow = false; was = null; h.focus(); update(h.vis().text()); }
    else if (e.key === 'Enter' && e.target.dataset.key) e.preventDefault();             // (each is one line)
  });
  box.addEventListener('click', e => {
    if (e.target.closest('.v-details-head')) { asked = openNow = !openNow; was = null; update(h.vis().text()); }
    else if (e.target.closest('[data-details="remove"]')) { asked = openNow = false; h.vis().newStep(); h.vis().setSource(dropFields(h.vis().text())); update(h.vis().text(), true); h.focus(); }
  });
  return { update, show };
}
