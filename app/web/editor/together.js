/* Two versions of one page put together, with what both started from: when a page changed on the server (another
   window, somebody who works on the same draft, another program) while it was being written here.

   The text goes by Markdown block (diff.js). The comments go one by one, as the server does it (app/server/comments.py):
   two people commenting are never in each other's way. */

import { mergeBlocks } from './diff.js';
import { MD } from './md.js';

const HEAD = /^\[([\w-]{1,20})\] on (?:"(?:[^"\\]|\\.)*"(?: \(\d{1,6}\))?|(?:diagram|picture) \d{1,6}|the page)(?:, in .*)?$/;
const SAID = /^.{1,200}?, (\d{4}-\d\d-\d\d \d\d:\d\d) UTC:(?: .*)?$/, DONE = /^Resolved by .{1,200}?, \d{4}-\d\d-\d\d \d\d:\d\d UTC$/;
const same = (x, y) => x === y || (!!x && !!y && x.length === y.length && x.every((l, i) => l === y[i]));
const has = (parts, p) => parts.some(q => same(p, q));
const alike = (x, y) => x === y || (!!x && !!y && x.length === y.length && x.every((p, i) => same(p, y[i])));

/* {text: without comments, tail: the empty space that was before them, threads: Map of id -> its parts}. A part is a
   list of lines: the thread's first line, then each thing said, `Resolved by`, and what isn't understood; what stands
   before the first thread is under ''. */
function parted(text) {
  const lines = text.split('\n'), blocks = text.includes('<!-- comments') ? MD.commentBlocks(lines) : [], threads = new Map();
  if (!blocks.length) { const kept = text.trimEnd(); return { text: kept && kept + '\n', tail: text.slice(kept.length), threads }; }
  for (const { a, b } of blocks) {
    let parts = null;
    for (const line of lines.slice(a + 1, b)) {
      const h = HEAD.exec(line);
      if (h) {
        let key = h[1];
        for (let n = 2; threads.has(key); n++) key = `${h[1].slice(0, 14)}-${n}`;
        threads.set(key, parts = [[line]]);
      } else if (!parts) {
        if (!line.trim()) continue;
        if (!threads.has('')) threads.set('', [[]]);
        parts = threads.get('');
        parts.push([line]);
      } else if (line.startsWith('    ') || !line.trim()) parts[parts.length - 1].push(line);
      else parts.push([line]);
    }
  }
  for (const parts of threads.values()) for (const p of parts) while (p.length > 1 && !p[p.length - 1].trim()) p.pop();
  const last = blocks[blocks.length - 1], own = !lines.slice(last.b + 1).some(l => l.trim());
  for (const { a, b } of blocks.slice().reverse()) lines.splice(a, b - a + 1);
  const body = lines.join('\n'), kept = body.trimEnd(), space = own && blocks.length === 1 ? lines.slice(0, last.a).join('\n').slice(kept.length) + '\n' : '';
  return { text: kept && kept + '\n', tail: space, threads };
}
function joined(text, tail, threads, had = false) {
  const kept = text.trimEnd();
  if (!threads.size) return had ? kept && kept + '\n' : kept + tail;      // (the last one went: and its empty line with it)
  const body = [...threads.keys()].sort((a, b) => !!a - !!b).map(k => threads.get(k).flat().join('\n')).join('\n\n');
  return kept + (kept ? (/\n.*\n/.test(tail) ? tail : '\n\n') : '') + `<!-- comments\n${body}\n-->\n`;
}

function mergeThreads(base, ours, theirs) {
  const out = new Map();
  for (const k of new Set([...ours.keys(), ...theirs.keys()])) {
    const b = base.get(k), o = ours.get(k), t = theirs.get(k);
    let got;
    if (alike(o, t) || (t && alike(t, b)) || !t) got = !t && b && alike(o, b) ? null : o;      // (taken out there, and nothing new here)
    else if ((o && alike(o, b)) || !o) got = !o && b && alike(t, b) ? null : t;
    else got = mergeThread(b || [[]], o, t);
    if (got) out.set(k, got);
  }
  return out;
}
function mergeThread(b, o, t) {
  const said = o.slice(1).filter(p => !(has(b, p) && !has(t, p))), came = t.slice(1).filter(p => !has(b, p) && !has(o, p)), talk = [...said, ...came];
  const words = talk.filter(p => SAID.test(p[0])), when = p => SAID.exec(p[0])[1];
  let done = talk.filter(p => !SAID.test(p[0]) && DONE.test(p[0]));
  const rest = talk.filter(p => !SAID.test(p[0]) && !DONE.test(p[0]));
  words.sort((x, y) => (when(x) < when(y) ? -1 : when(x) > when(y) ? 1 : 0));
  // Somebody wrote in it while the other resolved it: it is open again, or nobody would see that.
  const mine = o.slice(1).filter(p => !has(b, p)), other = t.slice(1).filter(p => !has(b, p));
  for (const [x, y] of [[mine, other], [other, mine]]) if (x.some(p => DONE.test(p[0])) && y.some(p => SAID.test(p[0])) && !y.some(p => DONE.test(p[0]))) done = [];
  return [same(o[0], b[0]) ? t[0] : o[0], ...words, ...done.slice(-1), ...rest];
}

/* The page with what both sides did to it. `clash`: the same part was changed on both, and has what is `ours`. */
export function mergePage(base, ours, theirs) {
  if (theirs === base || theirs === ours) return { text: ours, clash: false };
  if (ours === base) return { text: theirs, clash: false };
  const [b, o, t] = [base, ours, theirs].map(parted), chunks = mergeBlocks(b.text, o.text, t.text);
  return { text: joined(chunks.map(c => (c.ok || c.conflict.ours).join('')).join(''), o.tail, mergeThreads(b.threads, o.threads, t.threads), o.threads.size > 0), clash: chunks.some(c => c.conflict) };
}
/* `text`, as it was chosen, with the comments of both. */
export function withTheirComments(text, base, ours, theirs) {
  const [b, o, t] = [base, ours, theirs].map(parted), x = parted(text);
  return joined(x.text, x.tail, mergeThreads(b.threads, o.threads, t.threads), x.threads.size > 0);
}
