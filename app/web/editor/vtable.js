/* Tables in the Visual view (visual.js): finding cells, and adding, moving and removing rows and columns.

   A table is always what Markdown can hold: one header row, the same number of cells in every row, an
   alignment for each column. Whatever row stands first is the header. Rows and columns are counted from 0,
   the header being row 0. */
import { isEl } from './vstruct.js';

export function tables(root, S) {
  const D = root.ownerDocument;
  // The table a node is in (as MD.parse() makes it: a .table-wrap), if it is one that can be typed in.
  function tableOf(n) {
    const t = n && (isEl(n) ? n : n.parentNode).closest('.table-wrap');
    return t && root.contains(t) && !S.locked(t) ? t : null;
  }
  const rowsOf = t => [...t.querySelectorAll('tr')];
  const cellsOf = t => [...t.querySelectorAll('th,td')];
  const cellAt = (t, r, c) => { const x = rowsOf(t)[r]; return (x && x.children[c]) || null; };
  const spotIn = cell => ({ r: rowsOf(tableOf(cell)).indexOf(cell.parentNode), c: [...cell.parentNode.children].indexOf(cell) });
  const alignOf = (t, c) => cellAt(t, 0, c).style.textAlign || '';
  // The rows and columns from one cell to another: {r, R, c, C}, first and last.
  function box(a, z) {
    const p = spotIn(a), q = spotIn(z);
    return { r: Math.min(p.r, q.r), R: Math.max(p.r, q.r), c: Math.min(p.c, q.c), C: Math.max(p.c, q.c) };
  }
  const inBox = (t, b) => rowsOf(t).slice(b.r, b.R + 1).flatMap(x => [...x.children].slice(b.c, b.C + 1));
  const empty = t => cellsOf(t).every(S.blank);

  function make(tag, align = '') {
    const x = D.createElement(tag);
    if (align) x.style.textAlign = align;
    x.append(D.createElement('br'));
    return x;
  }
  function rowLike(row) { const x = D.createElement('tr'); for (const c of row.children) x.append(make('td', c.style.textAlign)); return x; }
  // The rows as they shall stand: the first one the header, in <th>s.
  function order(t, trs) {
    trs.forEach((x, k) => {
      const tag = k ? 'TD' : 'TH';
      for (const c of [...x.children]) if (c.tagName !== tag) { const y = make(tag, c.style.textAlign); y.replaceChildren(...c.childNodes); c.replaceWith(y); }
    });
    t.querySelector('thead').replaceChildren(trs[0]);
    t.querySelector('tbody').replaceChildren(...trs.slice(1));
  }
  function fresh(rows, cols) {
    const t = D.createElement('div');
    t.className = 'table-wrap';
    t.innerHTML = '<table><thead></thead><tbody></tbody></table>';
    order(t, Array.from({ length: rows }, () => { const x = D.createElement('tr'); for (let c = 0; c < cols; c++) x.append(make('td')); return x; }));
    return t;
  }
  // One change to the rows or columns of a box of cells. The place to go on at, {r, c}; null: nothing is
  // left of the table; undefined: nothing to do.
  // `to`: where a dragged row or column shall stand.
  function alter(t, what, b, to) {
    const trs = rowsOf(t), rows = trs.length, cols = trs[0].children.length, n = b.R - b.r + 1, m = b.C - b.c + 1;
    const put = (r, c = b.c) => { order(t, trs); return { r, c }; };
    const addCol = c => { trs.forEach((x, k) => x.insertBefore(make(k ? 'td' : 'th'), x.children[c] || null)); return { r: b.r, c }; };
    switch (what) {
      case 'rowAbove': trs.splice(b.r, 0, rowLike(trs[0])); return put(b.r);
      case 'rowBelow': trs.splice(b.R + 1, 0, rowLike(trs[0])); return put(b.R + 1);
      case 'rowUp': if (!b.r) return undefined; trs.splice(b.r - 1, 0, ...trs.splice(b.r, n)); return put(b.r - 1);
      case 'rowDown': if (b.R === rows - 1) return undefined; trs.splice(b.r + 1, 0, ...trs.splice(b.r, n)); return put(b.r + 1);
      case 'rowDelete': if (n === rows) return null; trs.splice(b.r, n); return put(Math.min(b.r, trs.length - 1));
      case 'colBefore': return addCol(b.c);
      case 'colAfter': return addCol(b.C + 1);
      case 'colLeft': if (!b.c) return undefined; for (const x of trs) x.children[b.C].after(x.children[b.c - 1]); return { r: b.r, c: b.c - 1 };
      case 'colRight': if (b.C === cols - 1) return undefined; for (const x of trs) x.children[b.c].before(x.children[b.C + 1]); return { r: b.r, c: b.c + 1 };
      case 'rowTo': { if (to === b.r) return undefined; trs.splice(to, 0, ...trs.splice(b.r, 1)); return put(to); }
      case 'colTo': if (to === b.c) return undefined; for (const x of trs) x.children[to][to > b.c ? 'after' : 'before'](x.children[b.c]); return { r: b.r, c: to };
      case 'sortUp': case 'sortDown': {                               // (the header stays where it is)
        const at = trs[b.r], body = sorted(trs.slice(1), b.c, what === 'sortDown');
        if (body.every((x, k) => x === trs[k + 1])) return undefined;
        trs.splice(1, body.length, ...body);
        return put(trs.indexOf(at));
      }
      case 'colDelete': if (m === cols) return null; for (const x of trs) for (const y of [...x.children].slice(b.c, b.C + 1)) y.remove(); return { r: b.r, c: Math.min(b.c, cols - m - 1) };
      case 'alignLeft': case 'alignCenter': case 'alignRight': {      // (the same once more: none)
        const to = what.slice(5).toLowerCase(), off = trs[0].children.length && Array.from({ length: m }, (_, k) => alignOf(t, b.c + k)).every(x => x === to);
        for (const x of trs) for (const y of [...x.children].slice(b.c, b.C + 1)) { y.style.textAlign = off ? '' : to; if (off) y.removeAttribute('style'); }
        return { r: b.r, c: b.c };
      }
      case 'tableDelete': return null;
    }
    return undefined;
  }
  // By what a column's cells say: as numbers if all of them are, else as words, with the numbers in them by size.
  // Empty cells come last, equal ones stay in order.
  const PLAIN = /^[-+\u2212]?(?:[$€£¥]\s?)?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s?[%€$£¥])?$/, COMMA = /^[-+\u2212]?(?:[$€£¥]\s?)?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?(?:\s?[%€$£¥])?$/;
  function sorted(rows, c, down) {
    const all = rows.map(x => ({ x, v: S.bare(x.children[c]).trim() })), full = all.filter(y => y.v), is = re => full.every(y => re.test(y.v));
    const read = is(PLAIN) ? s => s.replace(/,/g, '') : is(COMMA) ? s => s.replace(/\./g, '').replace(',', '.') : null;
    const num = s => +read(s).replace(/\u2212/g, '-').replace(/[^\d.-]/g, ''), words = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
    const by = read ? (a, z) => num(a.v) - num(z.v) : (a, z) => words.compare(a.v, z.v);
    full.sort((a, z) => (down ? by(z, a) : by(a, z)));
    return [...full, ...all.filter(y => !y.v)].map(y => y.x);
  }
  // Cells' contents (rows of lists of nodes) put in from a cell on; the table grows to hold them.
  function fill(t, r, c, grid) {
    const need = r + grid.length, wide = c + Math.max(...grid.map(x => x.length));
    while (rowsOf(t)[0].children.length < wide) alter(t, 'colAfter', { r: 0, R: 0, c: 0, C: rowsOf(t)[0].children.length - 1 });
    const trs = rowsOf(t);
    if (trs.length < need) { while (trs.length < need) trs.push(rowLike(trs[0])); order(t, trs); }
    grid.forEach((row, i) => row.forEach((nodes, j) => { const x = trs[r + i].children[c + j]; x.replaceChildren(...nodes); S.tidy(x); }));
    return { r: r + grid.length - 1, c: c + grid[grid.length - 1].length - 1 };
  }
  // A table of only these cells, as a copy.
  function part(t, b) {
    const x = fresh(1, 1);
    order(x, rowsOf(t).slice(b.r, b.R + 1).map(row => { const y = D.createElement('tr'); for (const c of [...row.children].slice(b.c, b.C + 1)) y.append(c.cloneNode(true)); return y; }));
    return x;
  }
  return { tableOf, rowsOf, cellsOf, cellAt, spotIn, alignOf, box, inBox, empty, fresh, alter, fill, part };
}
