/* Comments on a page, as they are kept in the page's own file: in an HTML comment at its end, which GitHub, GitLab
   and other Markdown tools don't show.

     <!-- comments
     [k3fa] on "We ship on Friday", in Release plan
     Ann, 2027-01-04 10:12 UTC: Is Friday still right?
         A second line of it.
     Bo, 2027-01-04 11:30 UTC: Moved to Monday.
     Resolved by Ann, 2027-01-04 12:00 UTC

     [x91c] on diagram 1, in Release plan
     …
     -->

   A thread names what it is about: words as they are read on the page (`(2)`: the second time they stand under that
   heading), a diagram or picture by its number there, or the page. The text itself carries no marks, so it reads, and
   merges, as if there were no comments. anchors.js finds the words; commentpane.js shows the threads.

   Only the lines of the thread that changed are written again, and what isn't understood is kept. */

import { MD } from './md.js';
import { esc } from './util.js';

const WHEN = '(\\d{4}-\\d\\d-\\d\\d \\d\\d:\\d\\d) UTC';
const RE_HEAD = /^\[([\w-]{1,20})\] on (?:"((?:[^"\\]|\\.)*)"(?: \((\d{1,6})\))?|(diagram|picture) (\d{1,6})|the page)(?:, in (.*))?$/;
const RE_SAID = new RegExp(`^(.{1,200}?), ${WHEN}:(?: (.*))?$`), RE_DONE = new RegExp(`^Resolved by (.{1,200}?), ${WHEN}$`);
// `-->` would end the HTML comment: it is written --\> (and --\> as --\\>, so that either comes back as it was).
const shut = s => s.replace(/--(!?)(\\*)>/g, '--$1$2\\>'), open = s => s.replace(/--(!?)(\\*)\\>/g, '--$1$2>');
const flat = s => s.replace(/\s+/g, ' ').trim();
const split = text => text.split(/\r\n?|\n/), eolOf = text => (/\r\n/.test(text) ? '\r\n' : '\n');

// The threads in `lines` from a to b: {id, kind: 'text', 'diagram', 'picture' or 'page', quote, n, in, said: [{who, when,
// text}], done: {who, when} or null, more: lines not understood, a, b: its lines}
function threadsIn(lines, a, b) {
  const out = [];
  let t = null, gap = 0;
  for (let i = a; i < b; i++) {
    const l = lines[i], h = RE_HEAD.exec(l), s = t && RE_SAID.exec(l), d = t && RE_DONE.exec(l), last = t && t.said[t.said.length - 1];
    if (!l.trim()) { gap++; continue; }
    if (h) {
      const kind = h[2] !== undefined ? 'text' : h[4] || 'page';
      t = { id: h[1], kind, quote: kind === 'text' ? open(h[2]).replace(/\\(.)/g, '$1') : '', n: +(h[3] || h[5] || 1), in: h[6] === undefined ? null : open(h[6]), said: [], done: null, more: [], a: i, b: i + 1 };
      out.push(t);
    } else if (!t) continue;
    else if (/^ {4}/.test(l) && last && !t.done && !t.more.length) last.text += '\n'.repeat(gap + 1) + open(l.slice(4));
    else if (d) t.done = { who: d[1], when: d[2] };
    else if (s) { t.said.push({ who: open(s[1]), when: s[2], text: open(s[3] || '') }); t.done = null; }
    else t.more.push(l);
    gap = 0; t.b = i + 1;
  }
  return out;
}
// Those of each of these blocks. Two threads with one id, as a copy and a merge can leave them, get their own.
function threadsOf(lines, blocks) {
  const had = new Set(), all = blocks.map(c => threadsIn(lines, c.a + 1, c.b));
  for (const t of all.flat()) {
    const id = t.id.slice(0, 14);
    for (let n = 2; had.has(t.id); n++) t.id = `${id}-${n}`;
    had.add(t.id);
  }
  return all;
}
export function readComments(text) {
  if (!text.includes('<!-- comments')) return [];
  const lines = split(text);
  return threadsOf(lines, MD.commentBlocks(lines)).flat();
}

export function headOf(t) {
  const on = t.kind === 'text' ? `"${shut(flat(t.quote).replace(/["\\]/g, '\\$&'))}"${t.n > 1 ? ` (${t.n})` : ''}` : t.kind === 'page' ? 'the page' : `${t.kind} ${t.n}`;
  return `[${t.id}] on ${on}${t.in ? `, in ${shut(flat(t.in))}` : ''}`;
}
// (a name that begins like a thread does would be read as one)
const nameOf = s => shut(flat(s).slice(0, 100)).replace(/^\[/, '(') || 'Somebody';
function linesOf(t) {
  return [headOf(t),
    ...t.said.flatMap(m => shut(m.text.replace(/\r\n?/g, '\n').trim()).split('\n').map((l, k) => (k ? (l.trim() ? '    ' + l : '') : `${nameOf(m.who)}, ${m.when} UTC: ${l}`.trimEnd()))),
    ...(t.done ? [`Resolved by ${nameOf(t.done.who)}, ${t.done.when} UTC`] : []), ...t.more];
}

/* The page's text with `change(thread)` for each thread: another one in its place, the same one (left as it is written) or
   null (taken out). The comment goes when no thread is left in it. */
export function mapComments(text, change) {
  const lines = split(text), blocks = MD.commentBlocks(lines), threads = threadsOf(lines, blocks);
  let changed = false;
  for (const [k, c] of [...blocks.entries()].reverse()) {
    const all = threads[k];
    let z = c.b;
    for (const t of all.slice().reverse()) {
      const now = change(t);
      if (now === t) continue;
      changed = true;
      let end = t.b;
      if (!now) while (end < z && !lines[end].trim()) end++;      // (with the empty lines after it)
      const put = now ? linesOf(now) : [];
      lines.splice(t.a, end - t.a, ...put);
      z += put.length - (end - t.a);
    }
    while (z > c.a + 1 && !lines[z - 1].trim()) { if (!changed) break; lines.splice(--z, 1); }
    if (changed && z === c.a + 1) {
      let a = c.a, n = 2;
      while (a > 0 && !lines[a - 1].trim()) { a--; n++; }
      const rest = lines.slice(c.b + 1 - (c.b - z)).some(l => l.trim());
      lines.splice(a, n, ...(rest || a > 0 ? [''] : []));
      if (!rest) { while (lines.length > 1 && !lines[lines.length - 1].trim() && !lines[lines.length - 2].trim()) lines.pop(); }
    }
  }
  return changed ? lines.join(eolOf(text)) : text;
}
/* With another thread, at the end. */
export function addComment(text, t) {
  const lines = split(text), c = MD.commentBlocks(lines).pop(), eol = eolOf(text);
  if (c) {
    let z = c.b;
    while (z > c.a + 1 && !lines[z - 1].trim()) z--;
    lines.splice(z, c.b - z, ...(z > c.a + 1 ? [''] : []), ...linesOf(t));
    return lines.join(eol);
  }
  const kept = text.replace(/\s+$/, '');
  return [...(kept ? [kept, ''] : []), '<!-- comments', ...linesOf(t), '-->', ''].join(eol);
}
/* Without any, or only without the resolved ones. */
export const dropDone = text => mapComments(text, t => (t.done ? null : t));
export function withoutComments(text) {
  const lines = split(text), blocks = text.includes('<!-- comments') ? MD.commentBlocks(lines) : [];
  if (!blocks.length) return text;
  for (const c of blocks.reverse()) lines.splice(c.a, c.b - c.a + 1);
  return lines.join(eolOf(text)).replace(/\s+$/, '') + eolOf(text);
}
/* `text` with the comments that `from` has, and none of its own: an older version of the page, with what was said since. */
export function withCommentsOf(text, from) {
  const lines = split(from), blocks = from.includes('<!-- comments') ? MD.commentBlocks(lines) : [], eol = eolOf(text), body = withoutComments(text);
  if (!blocks.length) return body;
  const kept = body.replace(/\s+$/, '');
  return [...(kept ? [kept, ''] : []), ...blocks.flatMap((c, k) => [...(k ? [''] : []), ...lines.slice(c.a, c.b + 1)]), ''].join(eol);
}

/* As a part of a page that is printed or exported. */
export function commentsHtml(text) {
  const about = t => (t.kind === 'page' ? 'The whole page' : t.kind === 'text' ? `“${t.quote}”` : `${t.kind === 'diagram' ? 'Diagram' : 'Picture'} ${t.n}`) + (t.in ? `, in ${t.in}` : '');
  const br = s => esc(s).replace(/\n/g, '<br>');
  return `<section class="page-comments"><hr><h2>Comments</h2>${readComments(text).map(t => `<blockquote><p><em>${esc(about(t))}</em></p>${
    t.said.map(m => `<p><strong>${esc(m.who)}</strong>, ${esc(m.when)} UTC<br>${br(m.text)}</p>`).join('')}${t.done ? `<p>Resolved by ${esc(t.done.who)}, ${esc(t.done.when)} UTC</p>` : ''}</blockquote>`).join('')}</section>`;
}

export const stamp = (d = new Date()) => d.toISOString().slice(0, 16).replace('T', ' ');
export function newId(threads) {
  const had = new Set(threads.map(t => t.id));
  for (;;) { const id = Array.from(crypto.getRandomValues(new Uint8Array(4)), b => 'abcdefghjkmnpqrstuvwxyz23456789'[b % 31]).join(''); if (!had.has(id)) return id; }
}
