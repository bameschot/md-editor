/* The Visual view's tools (visual.js is the page itself): the bar over selected text and over a picture, the
   handles and + buttons of a table, the button that folds a section, and the menu of the right mouse button.

   They stand in the pane, beside the page and not in it. What they do is also in the toolbar, in a bar or
   under a key, so the ones that only show under a pointer are not reached with Tab. */
import { isEl, altGr } from './vstruct.js';

const NEAR = 26;                                // px around a table in which its handles stay

/* h: root, pane: as for createVisual(); vis(): what that returned. text, picture, link: the bars. menu(anchor, items, back):
   show a menu. icon(name), combo(...keys), mac, foldKeys: the keys that fold and unfold. follow(a): open a link. tableCmds(state().table): {row, col}.
   blockItems(): the menu of what a line can be. calloutItems(type, set).
   describe(im), replace(im, at): ask for a picture's description, or another picture. openPart(el). say(text): for a screen reader. comment(): on what is selected.
   images(files): pictures pasted. toast(text). busy(): something else is shown at the caret. */
export function createTools(h) {
  const { root, pane } = h, D = root.ownerDocument, $ = (s, e) => e.querySelector(s);
  const inPane = () => pane.getBoundingClientRect();
  const button = (cls, label, html) => { const b = D.createElement('button'); b.type = 'button'; b.className = cls; b.tabIndex = -1; b.hidden = true; b.title = label; b.setAttribute('aria-label', label); b.innerHTML = html; b.addEventListener('mousedown', e => e.preventDefault()); pane.append(b); return b; };
  const put = (el, x, y) => { const p = inPane(); el.style.left = x - p.left + 'px'; el.style.top = y - p.top + pane.scrollTop + 'px'; };
  const coarse = matchMedia('(pointer: coarse)');
  let kind = 'mouse', down = false, keyAt = -1e4;    // the last pointer; whether it is pressed on the page; when the menu key was
  root.addEventListener('pointerdown', e => { kind = e.pointerType; down = e.button === 0; });
  for (const t of ['pointerup', 'pointercancel']) D.addEventListener(t, () => { if (down) { down = false; setTimeout(bars, 0); } });

  /* ---------- The bars over what is selected ---------- */
  let wait = 0, now = null;
  // Above the selection, below it where that is out of sight or taken (a phone's own menu is above).
  function over(bar, b) {
    const p = inPane(), w = bar.offsetWidth, k = bar.offsetHeight, v = visualViewport, floor = Math.min(p.bottom, v ? v.offsetTop + v.height : p.bottom);
    const x = Math.max(p.left + 8, Math.min((b.left + b.right) / 2 - w / 2, p.left + pane.clientWidth - w - 8)), above = b.top - k - 8, below = b.bottom + (coarse.matches ? 30 : 8);
    const taken = y => [...pane.querySelectorAll('.v-table:not([hidden])')].some(e => { const c = e.getBoundingClientRect(); return c.left < x + w && c.right > x && c.top < y + k && c.bottom > y; });
    const fits = y => y >= p.top + 4 && y + k <= floor - 4;
    const y = [above, below].sort(() => (coarse.matches ? -1 : 0)).find(q => fits(q) && !taken(q)) ?? (fits(above) ? above : fits(below) ? below : Math.max(p.top + 6, Math.min(above, floor - k - 6)));
    put(bar, x, y);
  }
  const mine = () => D.activeElement === root || h.text.contains(D.activeElement) || h.picture.contains(D.activeElement) || !!D.querySelector('.menu');
  function bars() {
    clearTimeout(wait); wait = 0;
    const s = now, r = s && (s.text || s.image) && h.vis().selected(), im = s && s.image && s.image.isConnected ? s.image : null, some = !!(s && s.text && r && !im && !s.part);
    const show = mine() && !down && !h.busy();
    h.picture.hidden = !(show && im); h.text.hidden = !(show && some);
    if (h.text.hidden && h.picture.hidden) return;
    const at = im ? im.getBoundingClientRect() : boxOfText(r), p = inPane();
    if ((at.bottom < p.top || at.top > p.bottom) && !(im ? h.picture : h.text).contains(D.activeElement)) { h.picture.hidden = h.text.hidden = true; return; }        // (scrolled away: until it is back)
    if (im) {
      const a = im.closest('a'), l = $('[data-pic="link"]', h.picture);
      l.setAttribute('aria-pressed', String(!!a)); if (a) { l.setAttribute('aria-haspopup', 'menu'); l.ariaExpanded ??= 'false'; } else { l.removeAttribute('aria-haspopup'); l.removeAttribute('aria-expanded'); }
      over(h.picture, at);
      return;
    }
    for (const b of h.text.querySelectorAll('[data-pick]')) if (!/^(?:type|comment)$/.test(b.dataset.pick)) b.setAttribute('aria-pressed', String(b.dataset.pick === 'link' ? !!s.linked : s.marks.includes(b.dataset.pick)));
    $('[data-pick="type"]', h.text).hidden = s.cells || (/^(?:table|title)$/.test(s.block) && !s.wide);
    $('[data-pick="link"]', h.text).hidden = s.wide;
    over(h.text, at);
  }
  // Around what is selected; of many blocks only the first and the last are measured.
  function boxOfText(r) {
    const a = h.vis().blockOf(r.startContainer), z = h.vis().blockOf(r.endContainer);
    if (!a || !z || a === z || a.nextElementSibling === z) return r.getBoundingClientRect();
    const A = a.getBoundingClientRect(), Z = z.getBoundingClientRect();
    return { top: A.top, bottom: Z.bottom, left: Math.min(A.left, Z.left), right: Math.max(A.right, Z.right) };
  }
  // While a selection grows, the bar waits.
  function update(s) {
    now = s;
    clearTimeout(wait); wait = 0;
    if (s.text && !s.part && !s.image && h.text.hidden && !down) { h.picture.hidden = true; wait = setTimeout(bars, 180); } else bars();
    grips();
    if (kind !== 'touch') { if (!foldBtn.hidden) foldShow(head && head.isConnected && h.vis().foldable(head) ? head : null); } else {                       // (nothing to point with: the arrow of the heading the caret is in)
      const r = /^h/.test(s.block || '') && !s.wide ? h.vis().caretRange() : null, x = r && h.vis().blockOf(r.startContainer);
      foldShow(x && h.vis().foldable(x) ? x : null);
    }
  }
  const cmd = (name, arg) => { h.vis().focus(); h.vis().cmd(name, arg); };
  for (const bar of [h.text, h.picture]) {
    bar.addEventListener('mousedown', e => e.preventDefault());               // what is selected stays selected
    bar.addEventListener('keydown', e => {
      const all = [...bar.querySelectorAll('button:not([hidden])')], k = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (k) { e.preventDefault(); all[(all.indexOf(D.activeElement) + k + all.length) % all.length].focus(); }
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); h.vis().focus(); }
    });
  }
  root.addEventListener('blur', () => setTimeout(() => { if (!mine()) bars(); }, 0));
  h.text.addEventListener('click', e => {
    const b = e.target.closest('[data-pick]');
    if (!b) return;
    if (b.dataset.pick === 'type') h.menu(b, h.blockItems()); else if (b.dataset.pick === 'comment') h.comment(); else cmd(b.dataset.pick);
  });
  h.picture.addEventListener('click', e => {
    const b = e.target.closest('[data-pic]'), im = now && now.image;
    if (!b || !im) return;
    ({ describe: () => h.describe(im), replace: () => h.replace(im, b), link: () => (im.closest('a') ? h.menu(b, linkItems(im.closest('a'))) : cmd('link')), remove: () => { h.vis().focus(); h.vis().setPicture(im, { remove: true }); } })[b.dataset.pic]();
  });

  /* ---------- A table's handles: drag a row or a column, + at the edges ---------- */
  const handle = what => button(`v-grip v-grip-${what}`, '', '<i></i>'), rowGrip = handle('row'), colGrip = handle('col');
  const addRow = button('v-add v-add-row', 'Add a row', h.icon('plus')), addCol = button('v-add v-add-col', 'Add a column', h.icon('plus'));
  const line = D.createElement('div'); line.className = 'v-drop'; line.hidden = true; pane.append(line);
  let over1 = null, drag = null;                // over1: the cell the pointer is at
  const cellOf = n => { const c = isEl(n) && n.closest('#visual td,#visual th'); return c && h.vis().tableOf(c) ? c : null; };
  function grips() {
    const t0 = now && now.table, at = over1 && over1.isConnected && cellOf(over1) ? over1 : t0 && t0.el.isConnected ? h.vis().rowsOf(t0.el)[t0.r].children[t0.c] : null;
    const all = [rowGrip, colGrip, addRow, addCol];
    if (drag) return;
    if (!at || !at.getClientRects().length) { for (const x of all) x.hidden = true; return; }      // (or it is folded)
    const t = h.vis().tableOf(at), { r, c } = h.vis().spotIn(at), w = t.getBoundingClientRect(), tb = $('table', t).getBoundingClientRect(), b = at.getBoundingClientRect(), p = inPane();
    const right = Math.min(tb.right, w.right), mid = (b.left + b.right) / 2;
    for (const x of all) { x._t = t; x._r = r; x._c = c; x.hidden = false; }
    rowGrip.hidden = !r; colGrip.hidden = mid < w.left || mid > right;
    const say = (g, what, n) => { g.title = `Drag to move this ${what}, click for more`; g.setAttribute('aria-label', `${what === 'row' ? 'Row' : 'Column'} ${n + 1}: ${g.title.toLowerCase()}`); };
    say(rowGrip, 'row', r); say(colGrip, 'column', c);
    put(rowGrip, Math.max(p.left + 1, w.left - 15), (b.top + b.bottom) / 2 - 13); put(colGrip, mid - 13, tb.top - 15);
    put(addRow, w.left, tb.bottom + 3); addRow.style.width = right - w.left + 'px';
    put(addCol, Math.min(right + 3, p.left + pane.clientWidth - 17), tb.top); addCol.style.height = tb.height + 'px';
  }
  pane.addEventListener('pointermove', e => {
    if (e.pointerType === 'touch' || drag) return;
    foldAt(e);
    const c = cellOf(e.target);
    if (c) { if (c !== over1) { over1 = c; grips(); } return; }
    if (!over1) return;
    if (e.target.closest('.v-grip,.v-add')) return;
    const b = over1.isConnected && over1.closest('.table-wrap').getBoundingClientRect();
    if (!b || e.clientX < b.left - NEAR || e.clientX > b.right + NEAR || e.clientY < b.top - NEAR || e.clientY > b.bottom + NEAR) { over1 = null; grips(); }
  });
  pane.addEventListener('pointerleave', e => { if (!drag && e.pointerType !== 'touch') { over1 = null; grips(); foldBtn.hidden = true; } });
  root.addEventListener('scroll', () => grips(), { passive: true, capture: true });       // (a wide table, sideways)
  const boxOf = b => ({ r: b._r, R: b._r, c: b._c, C: b._c });
  addRow.addEventListener('click', () => { const n = h.vis().rowsOf(addRow._t).length - 1; h.vis().table('rowBelow', { t: addRow._t, b: { r: n, R: n, c: 0, C: 0 } }); });
  addCol.addEventListener('click', () => { const n = h.vis().rowsOf(addCol._t)[0].children.length - 1; h.vis().table('colAfter', { t: addCol._t, b: { r: 0, R: 0, c: n, C: n } }); });
  for (const g of [rowGrip, colGrip]) {
    const row = g === rowGrip;
    // The gap the pointer is at: before the k-th row or column. (The header stays the first row.)
    function aim() {
      const trs = h.vis().rowsOf(drag.t), all = (row ? trs : [...trs[0].children]).map(x => x.getBoundingClientRect()), w = drag.t.getBoundingClientRect(), tb = $('table', drag.t).getBoundingClientRect();
      const back = !row && getComputedStyle(drag.t).direction === 'rtl', at = row ? drag.y : back ? -drag.x : drag.x, mids = all.map(b => (row ? (b.top + b.bottom) / 2 : (back ? -1 : 1) * (b.left + b.right) / 2));
      const k = Math.max(row ? 1 : 0, mids.filter(m => m < at).length), z = all[k] || all[all.length - 1], edge = row ? (all[k] ? z.top : z.bottom) : (all[k] ? !back : back) ? z.left : z.right;
      drag.to = k > drag.from ? k - 1 : k;
      line.className = 'v-drop ' + (row ? 'v-drop-row' : 'v-drop-col'); line.hidden = drag.to === drag.from;
      if (row) { line.style.width = Math.min(tb.width, w.width) + 'px'; line.style.height = ''; put(line, w.left, edge - 1.5); }
      else { line.style.height = tb.height + 'px'; line.style.width = ''; put(line, Math.max(w.left, Math.min(edge, w.right)) - 1.5, tb.top); }
      put(g, row ? g.getBoundingClientRect().left : drag.x - 13, row ? drag.y - 13 : g.getBoundingClientRect().top);
    }
    // At the edge of what is shown it scrolls on.
    function roll() {
      const p = inPane(), w = drag.t.getBoundingClientRect(), d = (at, a, z) => (at < a + 28 ? -9 : at > z - 28 ? 9 : 0);
      if (!drag.moved) return;
      if (row) pane.scrollTop += d(drag.y, p.top, p.bottom); else drag.t.scrollLeft += d(drag.x, Math.max(w.left, p.left), Math.min(w.right, p.right));
      aim();
    }
    const stop = () => { if (!drag) return null; const was = drag; clearInterval(was.timer); drag = null; line.hidden = true; pane.classList.remove('v-dragging'); D.removeEventListener('keydown', esc, true); return was; };
    const esc = e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); stop(); dragged = true; grips(); } };
    let dragged = false;                        // (the click that ends a drag, or one given up, opens no menu)
    g.addEventListener('pointerdown', e => {
      if (e.button || !e.isPrimary) return;
      e.preventDefault(); dragged = false;
      try { g.setPointerCapture(e.pointerId); } catch {}
      drag = { t: g._t, from: row ? g._r : g._c, to: row ? g._r : g._c, x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, moved: false, timer: setInterval(roll, 30) };
      D.addEventListener('keydown', esc, true);
    });
    g.addEventListener('pointermove', e => {
      if (!drag) return;
      drag.x = e.clientX; drag.y = e.clientY;
      if (!drag.moved && Math.hypot(drag.x - drag.x0, drag.y - drag.y0) < 5) return;
      drag.moved = true; pane.classList.add('v-dragging'); aim();
    });
    g.addEventListener('pointerup', () => {
      const was = stop();
      if (!was || !was.moved) { grips(); return; }
      dragged = true; over1 = null;
      if (was.to !== was.from && was.t.isConnected) h.vis().table(row ? 'rowTo' : 'colTo', { t: was.t, b: boxOf(g), to: was.to });
      grips();
    });
    g.addEventListener('pointercancel', () => { stop(); grips(); });
    // A click, without moving: what else can be done with it.
    g.addEventListener('click', () => {
      if (dragged) { dragged = false; return; }
      const cell = h.vis().rowsOf(g._t)[g._r].children[g._c];
      h.vis().toCell(cell);
      const t = h.vis().state().table;
      if (t) h.menu(g, h.tableCmds(t)[row ? 'row' : 'col'], () => h.vis().focus());
    });
  }

  /* ---------- Folding a section ---------- */
  const foldBtn = button('fold-btn v-foldbtn', '', h.icon('chev'));
  let head = null;
  function foldAt(e) {
    const b = isEl(e.target) && root.contains(e.target) && e.target !== root ? h.vis().blockOf(e.target) : null;
    if (e.target.closest('.v-foldbtn')) return;
    // (beside a heading, in the margin, too)
    const p = !b && (e.target === root || e.target === pane) && root.getBoundingClientRect(), n = p && D.elementFromPoint(p.left + p.width / 2, e.clientY), at = b || (n && n !== root && root.contains(n) ? h.vis().blockOf(n) : null);
    foldShow(at && /^H[1-6]$/.test(at.tagName) && h.vis().foldable(at) ? at : null);
  }
  function foldShow(x) {
    head = x; foldBtn.hidden = !x;
    if (!x) return;
    const b = x.getBoundingClientRect(), is = h.vis().folded(x), label = is ? 'Show this section' : 'Fold this section';
    foldBtn.classList.toggle('folded', is);
    foldBtn.title = `${label} (${h.foldKeys[is ? 1 : 0]})`; foldBtn.setAttribute('aria-label', label);
    const st = getComputedStyle(x), lh = parseFloat(st.lineHeight) || 28;
    put(foldBtn, st.direction === 'rtl' ? b.right + 2 : Math.max(inPane().left + 1, b.left - 22), b.top + parseFloat(st.paddingTop) + (lh - 20) / 2);
  }
  foldBtn.addEventListener('click', () => { if (head && head.isConnected) { told(h.vis().fold(head)); foldShow(head); } });
  pane.addEventListener('scroll', () => { if (kind !== 'touch') foldBtn.hidden = true; if (now && (now.text || now.image) && !wait) bars(); }, { passive: true });
  const told = x => { if (x) h.say(x.on ? `Section folded: ${x.head.textContent}` : `Section shown: ${x.head.textContent}`); return x; };
  root.addEventListener('keydown', e => {
    if ((e.key === 'F10' && e.shiftKey) || e.key === 'ContextMenu') keyAt = performance.now();
    if (!(e.ctrlKey || e.metaKey) || !(e.shiftKey || e.altKey) || !/^Bracket(?:Left|Right)$/.test(e.code) || altGr(e, h.mac)) return;
    e.preventDefault();
    if (e.code === 'BracketLeft') told(h.vis().fold(undefined, undefined)); else told(h.vis().fold(undefined, false));
  }, true);

  /* ---------- The menu of the right mouse button ----------
     With Shift it is the browser's own, which knows how a word is spelled; on a touch screen too. */
  const point = D.createElement('i'); point.className = 'v-at'; point.hidden = true; pane.append(point);
  const linkItems = a => [
    { name: 'linkOpen', label: 'Open link', icon: 'link', action: () => h.follow(a) },
    { name: 'linkEdit', label: 'Edit link…', icon: 'format', action: () => cmd('link') },
    { name: 'linkRemove', label: 'Remove link', icon: 'x', action: () => cmd('unlink') },
  ];
  const exec = name => () => { h.vis().focus(); D.execCommand(name); };
  async function paste() {
    h.vis().focus();
    try {
      const got = { 'text/plain': '', 'text/html': '' };
      for (const it of await navigator.clipboard.read()) {
        const pic = it.types.find(t => /^image\//.test(t));
        for (const t in got) if (it.types.includes(t)) got[t] = await (await it.getType(t)).text();
        if (pic && !got['text/plain'].trim()) { h.images([new File([await it.getType(pic)], 'image.' + pic.slice(6).replace(/\W.*/, ''), { type: pic })]); return; }
      }
      h.vis().focus();
      if (got['text/plain'] || got['text/html']) h.vis().pasteIn(got['text/plain'], got['text/html'], '');
    } catch { h.toast(`This browser doesn’t let the menu paste. Press ${h.combo('mod', 'V')}.`); }
  }
  function items(target) {
    const v = h.vis(), s = v.state(), r = v.selected(), sel = !!r, out = [], add = (...x) => { const some = x.filter(Boolean); if (some.length) out.push(...(out.length ? ['-'] : []), ...some); };
    const own = target && target.closest('.v-notes'), note = target && target.closest(own ? '.footnotes > ol > li' : '.fnref'), a = s.linked, im = s.image || (!target && v.picture(true)), t = s.table;      // (from the keyboard: the one beside the caret too)
    if (note && !note.closest('.embed')) add({ name: 'part', label: 'Edit footnote', icon: 'format', action: () => h.openPart(note) });
    if (own) return out;
    if (s.part && !s.part.matches('.table-wrap')) {
      const p = s.part, plain = p.matches('hr,.toc');
      add(!plain && { name: 'part', label: p.matches('.mmd') ? 'Edit diagram' : p.matches('.embed') ? 'Change embedded page' : 'Edit source', icon: 'format', hint: h.combo('mod', 'Enter'), action: () => h.openPart(p) });
    }
    if (im) add({ name: 'describe', label: 'Description…', icon: 'format', action: () => h.describe(im) }, { name: 'replace', label: 'Replace…', icon: 'image', action: () => h.replace(im, point) },
      ...(im.closest('a') ? linkItems(im.closest('a')) : [{ name: 'link', label: 'Link…', icon: 'link', action: () => { v.focus(); v.pickPicture(im); v.cmd('link'); } }]));
    if (a) add(...linkItems(a));
    const any = sel || !!s.part;
    add(any && { name: 'cut', label: 'Cut', icon: 'collapse', hint: h.combo('mod', 'X'), action: exec('cut') }, any && { name: 'copy', label: 'Copy', icon: 'copy', hint: h.combo('mod', 'C'), action: exec('copy') },
      { name: 'paste', label: 'Paste', icon: 'file', hint: h.combo('mod', 'V'), action: paste });
    if (s.text) add({ name: 'bold', label: 'Bold', icon: 'bold', hint: h.combo('mod', 'B'), action: () => cmd('bold') }, { name: 'italic', label: 'Italic', icon: 'italic', hint: h.combo('mod', 'I'), action: () => cmd('italic') },
      !s.wide && !a && { name: 'link', label: 'Link…', icon: 'link', hint: h.combo('mod', 'K'), action: () => cmd('link') });
    if (t) {
      const c = h.tableCmds(t), pick = (from, ...names) => from.filter(x => x !== '-' && names.includes(x.name));
      add(...pick(c.row, 'rowAbove', 'rowBelow'), ...pick(c.col, 'colBefore', 'colAfter')); add(...pick(c.col, 'sortUp', 'sortDown')); add(...pick(c.row, 'rowDelete'), ...pick(c.col, 'colDelete'), ...c.table);
    }
    if (s.block === 'codeblock') add({ name: 'copyCode', label: 'Copy all code', icon: 'copy', action: () => { const b = v.blockOf(r ? r.startContainer : v.caretRange().startContainer), l = v.caretRange().startContainer; h.copyCode((isEl(l) ? l : l.parentElement).closest('.codeblock') || b); } }, { name: 'text', label: 'Turn into text', icon: 'none', action: () => cmd('p') });
    const line1 = v.caretRange(), el = line1 && (isEl(line1.startContainer) ? line1.startContainer : line1.startContainer.parentElement), hd = !sel && el && v.blockOf(el), box = el && el.closest('.callout');
    if (hd && v.foldable(hd)) add({ name: 'fold', label: v.folded(hd) ? 'Show this section' : 'Fold this section', icon: 'chev', hint: h.foldKeys[v.folded(hd) ? 1 : 0], action: () => { v.focus(); told(v.fold(hd)); } });
    if (s.block && !sel && !t && !/^(?:codeblock|title)$/.test(s.block)) add({ name: 'type', label: 'Turn into…', icon: 'format', action: () => h.menu(point, h.blockItems(), () => v.focus()) });
    if (s.callout && box && !sel) add({ name: 'callout', label: 'Kind of note…', icon: 'note', action: () => h.menu(point, h.calloutItems(s.callout, x => cmd('callout', x)), () => v.focus()) });
    add({ name: 'comment', label: 'Comment', icon: 'comment', hint: h.combo('mod', 'alt', 'M'), action: () => { v.focus(); h.comment(); } });
    if (im || s.part) add({ name: 'remove', label: 'Delete', icon: 'trash', danger: true, action: () => { v.focus(); if (im) v.setPicture(im, { remove: true }); else v.removeSelected(); } });
    return out;
  }
  root.addEventListener('contextmenu', e => {
    const keyed = performance.now() - keyAt < 800;
    if (!keyed && (e.shiftKey || (e.pointerType || kind) === 'touch')) return;
    if (e.target.closest('input,textarea,select') || (!keyed && e.target.closest('.v-notes') && !e.target.closest('.footnotes > ol > li'))) return;
    e.preventDefault();
    let x = e.clientX, y = e.clientY;
    if (keyed) {
      const r = h.vis().caretRange(), b = r && ([...r.getClientRects()].pop() || (isEl(r.startContainer) ? r.startContainer : r.startContainer.parentElement).getBoundingClientRect());
      if (b) { x = b.left; y = b.bottom; }
    } else h.vis().pointTo(x, y, e.target);
    point.hidden = false; put(point, x, y);
    h.menu(point, [...items(keyed ? null : e.target), ...(keyed ? [] : ['-', { note: 'Shift + right-click: spelling, and the browser’s own menu' }])], () => h.vis().focus());
  });

  return { update, told, hide() { now = null; over1 = null; bars(); grips(); foldBtn.hidden = true; } };
}
