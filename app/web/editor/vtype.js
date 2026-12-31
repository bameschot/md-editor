/* Markdown typed in the Visual view (visual.js) becomes what it means: `# ` a heading, `**bold**` bold.
   The rules only look at the text of the line before the caret; what they answer, visual.js does. */

// A line's beginning, once the space after it is typed: {len: characters to take away, cmd, arg}.
export function startRule(before) {
  let m;
  if ((m = /^(#{1,6})\s$/.exec(before))) return { len: m[0].length, cmd: 'h' + m[1].length };
  if ((m = /^[-*+]\s$/.exec(before))) return { len: m[0].length, cmd: 'ul' };
  if ((m = /^(\d{1,9})[.)]\s$/.exec(before))) return { len: m[0].length, cmd: 'ol', arg: +m[1] };
  if ((m = /^>\s$/.exec(before))) return { len: m[0].length, cmd: 'quote' };
  if ((m = /^\[([ xX]?)\]\s$/.exec(before))) return { len: m[0].length, cmd: 'task', arg: /x/i.test(m[1]) };
  if ((m = /^\[!(note|tip|important|warning|caution)\]\s$/i.exec(before))) return { len: m[0].length, cmd: 'callout', arg: m[1].toLowerCase() };
  return null;
}
// A whole line, when Enter is pressed at its end.
export function lineRule(line) {
  let m;
  if ((m = /^(?:`{3,}|~{3,})\s*([\w+#.-]*)\s*$/.exec(line))) return { cmd: 'codeblock', arg: m[1] };
  if (/^(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) return { cmd: 'hr' };
  if (/^\[toc\]\s*$/i.test(line)) return { cmd: 'markdown', arg: '[TOC]' };
  if (/^!\[\[[^[\]|\n]+(?:\|[^[\]\n]*)?\]\]\s*$/.test(line)) return { cmd: 'markdown', arg: line.trim() };          // a page shown in this one
  if ((m = /^\[!(note|tip|important|warning|caution)\]\s*$/i.exec(line))) return { cmd: 'callout', arg: m[1].toLowerCase() };
  return null;
}
const MARKS = [
  [/(^|[^*\\])(\*\*\*)([^\s*](?:[^*]*[^\s*])?)\*\*\*$/, 'both'],
  [/(^|[^*\\])(\*\*)([^\s*](?:[^*]*[^\s*])?)\*\*$/, 'bold'],
  [/(^|[^\w\\])(__)([^\s_](?:[^_]*[^\s_])?)__$/, 'bold'],
  [/(^|[^*\\])(\*)([^\s*](?:[^*]*[^\s*])?)\*$/, 'italic'],
  [/(^|[^\w\\])(_)([^\s_](?:[^_]*[^\s_])?)_$/, 'italic'],
  [/(^|[^~\\])(~~)([^\s~](?:[^~]*[^\s~])?)~~$/, 'strike'],
  [/(^|[^=\\])(==)([^\s=](?:[^=]*[^\s=])?)==$/, 'highlight'],
  [/(^|[^`\\])(`)([^`]*[^`\s][^`]*)`$/, 'code'],
];
// What just ended before the caret: {from, to, kind, …} in characters of the line.
// Whether an address names a place: `www.x.org`, `http://localhost:8000`, not only `www.`.
export const SITE = /^https?:\/\/[\p{L}\p{N}]|[^./:]\./iu;
export function inlineRule(before) {
  const z = before.slice(-1), to = before.length;
  let m;
  if (z !== '`' && /^[^`]*(?:`[^`]*`[^`]*)*`[^\s`][^`]*$/.test(before)) return null;       // code begun, not ended yet
  if (z === ')' && (m = /(!?)\[([^[\]\n]*)\]\(([^()\s]+(?:\([^()\s]*\)[^()\s]*)*)\)$/.exec(before)) && (m[2].trim() || m[1])) return { from: m.index, to, kind: m[1] ? 'image' : 'link', text: m[2], href: m[3] };
  if (z === ']' && (m = /\[\[([^[\]|\n]+)(?:\|([^[\]\n]+))?\]\]$/.exec(before)) && before[m.index - 1] !== '!') return { from: m.index, to, kind: 'wiki', page: m[1].trim(), text: (m[2] || '').trim() };
  if (z === ']' && (m = /\[\^([^\]\s]+)\]$/.exec(before))) return { from: m.index, to, kind: 'note', id: m[1] };
  if (z === '>' && (m = /<https?:\/\/[^\s<>]+>$/i.exec(before))) return { from: m.index, to, kind: 'address' };
  if (/\s/.test(z)) {
    if ((m = /(^|[\s(])(#[\p{L}\p{N}_](?:[\p{L}\p{N}_/-]*[\p{L}\p{N}_])?)\s$/u.exec(before)) && !/^#\d+$/.test(m[2])) return { from: m.index + m[1].length, to: to - 1, kind: 'tag', text: m[2] };
    if ((m = /(^|[\s(])((?:https?:\/\/|www\.)[^\s<>()"'|\\]*[^\s<>()"'|\\.,:;!?\]*_~&])[.,:;!?)]*\s$/i.exec(before)) && SITE.test(m[2])) return { from: m.index + m[1].length, to: m.index + m[1].length + m[2].length, kind: 'url', text: m[2] };
    return null;
  }
  for (const [re, kind] of MARKS) if ((m = re.exec(before))) return { from: m.index + m[1].length, to, kind, size: m[2].length };
  return null;
}
