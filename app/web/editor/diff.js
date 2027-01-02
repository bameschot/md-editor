/* Diffs and three-way merges, written here (no libraries).

   - diff(a, b): Myers' O((N+M)D) shortest edit script between two arrays of strings, as
     [['=', x], ['-', x], ['+', x]] (the format the editor's history view uses).
   - diffLines(a, b): the same on two arrays of lines.
   - blocks(text): a Markdown text cut into blocks (a paragraph, a list, a heading, a whole fenced
     block), each with the blank lines after it, so blocks.join('') is the text again.
   - diff3(base, ours, theirs): a three-way merge of arrays: [{ok: [...]}, {conflict: {base, ours, theirs}}].
     Changed on one side only: that side wins; the same change on both: taken once.
   - mergeBlocks(base, ours, theirs): diff3 on blocks, so every conflict is whole blocks that can be
     rendered on their own (a diagram is never cut in half).
   - follower(was, now): where the caret goes when the text under it is another one. */

const MAX_D = 6000;   // past this many edits a diff is "replace all": slow and unreadable anyway
const MAX_KEPT = 1 << 24;   // and past this many saved frontier entries (64 MB): memory, not time, runs out

export function diff(a, b) {
  let s = 0, e = 0;
  while (s < a.length && s < b.length && a[s] === b[s]) s++;
  while (e < a.length - s && e < b.length - s && a[a.length - 1 - e] === b[b.length - 1 - e]) e++;
  const A = a.slice(s, a.length - e), B = b.slice(s, b.length - e);
  const mid = myers(A, B);
  return [...a.slice(0, s).map(x => ['=', x]), ...mid, ...a.slice(a.length - e).map(x => ['=', x])];
}
export const diffLines = diff;

function myers(A, B) {
  const n = A.length, m = B.length, max = n + m;
  if (!n) return B.map(x => ['+', x]);
  if (!m) return A.map(x => ['-', x]);
  const off = max + 1, V = new Int32Array(2 * max + 3), trace = [];
  let found = -1, kept = 0;
  for (let d = 0; d <= Math.min(max, MAX_D); d++) {
    // Only diagonals -d..d can matter at step d: save that band (index k + d), not all of V.
    kept += 2 * d + 1;
    if (kept > MAX_KEPT) break;
    trace.push(V.slice(off - d, off + d + 1));
    for (let k = -d; k <= d; k += 2) {
      let x = k === -d || (k !== d && V[off + k - 1] < V[off + k + 1]) ? V[off + k + 1] : V[off + k - 1] + 1;
      let y = x - k;
      while (x < n && y < m && A[x] === B[y]) { x++; y++; }
      V[off + k] = x;
      if (x >= n && y >= m) { found = d; break; }
    }
    if (found >= 0) break;
  }
  if (found < 0) return [...A.map(x => ['-', x]), ...B.map(x => ['+', x])];
  // Walk back through the saved frontiers (trace[d][k + d]: the furthest x on diagonal k before step d).
  const out = [];
  let x = n, y = m;
  for (let d = found; d >= 0; d--) {
    const v = trace[d], k = x - y;
    const down = k === -d || (k !== d && v[k - 1 + d] < v[k + 1 + d]);
    const pk = down ? k + 1 : k - 1;
    const px = d === 0 ? 0 : v[pk + d], py = d === 0 ? 0 : px - pk;
    while (x > px && y > py) { out.push(['=', A[x - 1]]); x--; y--; }
    if (d > 0) out.push(down ? ['+', B[y - 1]] : ['-', A[x - 1]]);
    x = px; y = py;
  }
  return out.reverse();
}

// The changes from `base` to `x` as hunks in base positions: replace base[s, e) with items.
function hunks(base, x) {
  const out = [];
  let i = 0, cur = null;
  for (const [op, v] of diff(base, x)) {
    if (op === '=') { if (cur) out.push(cur); cur = null; i++; continue; }
    if (!cur) cur = { s: i, e: i, items: [] };
    if (op === '-') cur.e = ++i; else cur.items.push(v);
  }
  if (cur) out.push(cur);
  return out;
}
// Two changes clash when they touch the same base items, or both add at the same place.
const clash = (x, y) => (x.s < y.e && y.s < x.e) || (x.s === y.s && (x.s === x.e || y.s === y.e));
function apply(base, s, e, hs) {
  const out = [];
  let i = s;
  for (const h of hs) { out.push(...base.slice(i, h.s), ...h.items); i = h.e; }
  out.push(...base.slice(i, e));
  return out;
}
const same = (x, y) => x.length === y.length && x.every((v, i) => v === y[i]);

export function diff3(base, ours, theirs) {
  const all = [...hunks(base, ours).map(h => ({ ...h, side: 0 })), ...hunks(base, theirs).map(h => ({ ...h, side: 1 }))]
    .sort((x, y) => x.s - y.s || x.e - y.e || x.side - y.side);
  const out = [];
  const ok = items => { if (!items.length) return; const last = out[out.length - 1]; if (last && last.ok) last.ok.push(...items); else out.push({ ok: [...items] }); };
  let pos = 0;
  for (let i = 0; i < all.length;) {
    const group = [all[i++]];
    let s = group[0].s, e = group[0].e;
    while (i < all.length && clash({ s, e }, all[i])) { const h = all[i++]; group.push(h); e = Math.max(e, h.e); }
    ok(base.slice(pos, s));
    const mine = group.filter(h => h.side === 0), main = group.filter(h => h.side === 1);
    const a = apply(base, s, e, mine), b = apply(base, s, e, main);
    if (!mine.length) ok(b);
    else if (!main.length || same(a, b)) ok(a);
    else out.push({ conflict: { base: base.slice(s, e), ours: a, theirs: b } });
    pos = e;
  }
  ok(base.slice(pos));
  return out;
}

const FENCE = /^ {0,3}(`{3,}|~{3,})/;
export function blocks(text) {
  const lines = text.match(/[^\n]*\n|[^\n]+$/g) || [];
  const out = [];
  let cur = '', fence = null, prevBlank = false;
  for (const l of lines) {
    const body = l.endsWith('\n') ? l.slice(0, -1) : l, blank = !body.trim();
    if (!fence && !blank && prevBlank && cur) { out.push(cur); cur = ''; }   // a new block after blank lines
    cur += l;
    const f = FENCE.exec(body);
    if (fence) { if (f && f[1][0] === fence[0] && f[1].length >= fence.length && !body.slice(f[0].length).trim()) fence = null; }
    else if (f) fence = f[1];
    prevBlank = blank && !fence;
  }
  if (cur) out.push(cur);
  return out;
}

export function mergeBlocks(base, ours, theirs) {
  // Blocks next to each other are one change. Where both sides kept their number, each goes by itself: one
  // paragraph changed on both sides doesn't make a conflict of the next one, which changed on one.
  const out = [], put = (k, v) => { const last = out[out.length - 1]; if (last && last[k]) { if (k === 'ok') last.ok.push(...v); else for (const s in v) last.conflict[s].push(...v[s]); } else out.push({ [k]: v }); };
  for (const c of diff3(blocks(base), blocks(ours), blocks(theirs))) {
    const x = c.conflict;
    if (c.ok) put('ok', [...c.ok]);
    else if (x.base.length !== x.ours.length || x.base.length !== x.theirs.length) out.push(c);
    else x.base.forEach((b, i) => {
      const o = x.ours[i], t = x.theirs[i];
      if (o === t || t === b) put('ok', [o]); else if (o === b) put('ok', [t]); else put('conflict', { base: [b], ours: [o], theirs: [t] });
    });
  }
  return out;
}
/* Where a place in `was` is in `now`: at the same place of the same line, or as near as there is one. */
export function follower(was, now) {
  const a = was.split('\n'), b = now.split('\n'), hs = hunks(a, b), start = [0];
  for (const l of b) start.push(start[start.length - 1] + l.length + 1);
  return pos => {
    const head = was.slice(0, pos), i = head.split('\n').length - 1, col = pos - (head.lastIndexOf('\n') + 1);
    let shift = 0;
    for (const h of hs) {
      if (i < h.s) break;
      if (i >= h.e) { shift += h.items.length - (h.e - h.s); continue; }
      const l = h.s + shift + Math.min(i - h.s, h.items.length - 1);
      if (!h.items.length) return Math.min(start[l + 1], now.length);      // it is gone: where it was
      const x = a[i], y = b[l];
      let p = 0, z = 0;
      while (p < x.length && p < y.length && x[p] === y[p]) p++;
      while (z < x.length - p && z < y.length - p && x[x.length - 1 - z] === y[y.length - 1 - z]) z++;
      return start[l] + (col <= p ? col : col >= x.length - z ? col + y.length - x.length : Math.min(col, y.length - z));
    }
    return start[i + shift] + col;
  };
}
