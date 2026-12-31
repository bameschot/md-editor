/* The fields of a page's front matter, read and changed one at a time. Only the lines of the field that is
   changed are written again; the rest, comments and unknown keys too, stays as it is.

   This knows the simple YAML pages use: `key: value`, quoted or not, lists on one line or one item a line, and
   text over several lines. Anything else is `plain: false`: kept, and not to be edited as a field.

   The server reads the same lines more simply (server/mdindex.py: quotes are taken off but not looked into, and
   lists part at every comma), so what is written here means the same to both. */
import { MD } from './md.js';

const KEY = /^([^\s:#'"[\]{}&*!|>%@`-][^:]*?)[ \t]*:(?:[ \t]+(.*))?$/;
const single = s => s.replace(/\s+/g, ' ').trim();

// One scalar as written: {v, note}: what it says and the comment after it. null: something else.
function scalar(s) {
  s = s.trim();
  let m;
  if (s[0] === '"') {
    m = /^"((?:[^"\\]|\\.)*)"(\s+#.*)?$/.exec(s);
    return m && { v: m[1].replace(/\\(.)/g, (_, c) => (/[ntr]/.test(c) ? ' ' : c)), note: m[2] || '', q: '"' };
  }
  if (s[0] === "'") { m = /^'((?:[^']|'')*)'(\s+#.*)?$/.exec(s); return m && { v: m[1].replace(/''/g, "'"), note: m[2] || '', q: "'" }; }
  m = /^(.*?)((?:^|\s+)#.*)?$/.exec(s);
  if (/^[[\]{}&*!|>%@`]/.test(m[1]) || /:(?:\s|$)/.test(m[1])) return null;
  return { v: /^(?:~|null)$/i.test(m[1]) ? '' : m[1], note: m[2] || '', q: '' };
}
// The items of a list on one line, or null.
function inline(s) {
  const m = /^\[(.*)\](\s+#.*)?$/.exec(s.trim());
  if (!m || /[[\]{}]/.test(m[1])) return null;
  const items = (m[1].match(/(?:"(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^,])+/g) || []).map(x => x.trim()).filter(Boolean).map(scalar);
  return items.every(Boolean) ? { v: items.map(x => x.v), note: m[2] || '' } : null;
}

// {end, fields: [{key, a, b, form, v, note, plain}]}, or null when the text has none. a … b: the field's lines;
// form: 'one' (a value), 'text' (over several lines), 'list' ([a, b]), 'items' (- a); v: a string or strings.
export function readFields(text) {
  if (!text.startsWith('---')) return null;     // (asked with every key)
  const lines = text.split(/\r\n?|\n/), end = MD.frontMatter(lines), fields = [];
  if (end < 0) return null;
  for (let i = 1; i < end; i++) {
    const m = KEY.exec(lines[i]);
    if (!m) continue;
    let b = i + 1;
    for (let j = i + 1; j < end && (!lines[j].trim() || /^\s/.test(lines[j]) || (!m[2] && /^-(?:\s|$)/.test(lines[j]))); j++) if (lines[j].trim()) b = j + 1;
    const val = (m[2] || '').trim(), more = lines.slice(i + 1, b), f = { key: m[1], a: i, b, form: 'one', v: '', note: '', plain: false };
    fields.push(f);
    i = b - 1;
    if (/^[|>][+-]?\d*(\s+#.*)?$/.test(val)) Object.assign(f, { form: 'text', v: single(more.join(' ')), plain: true });
    else if (!val && more.length) {
      const items = more.filter(l => l.trim() && !/^\s*#/.test(l)).map(l => { const x = /^\s*-\s+(.*)$/.exec(l); return x && scalar(x[1]); });
      if (items.length && items.every(Boolean)) Object.assign(f, { form: 'items', v: items.map(x => x.v), plain: true });
    } else if (val[0] === '[') { const x = !more.length && inline(val); if (x) Object.assign(f, { form: 'list', ...x, plain: true }); }
    else {
      const x = scalar(more.length ? single([val, ...more].join(' ')) : val);
      if (x) Object.assign(f, x, { form: more.length ? 'text' : 'one', plain: true });
    }
  }
  return { end, fields };
}
export const findField = (fm, ...names) => (fm ? names.map(n => fm.fields.find(f => f.key.toLowerCase() === n)).find(Boolean) : null) || null;

// A value as YAML that both readers take for this text. `text`: it is one, whatever it looks like.
function put(v, text, q, inList) {
  v = single(v);
  const odd = !v || /^[-?:,[\]{}#&*!|>'"%@`]/.test(v) || /:(?:\s|$)|\s#/.test(v) || (inList && /[,[\]{}]/.test(v)) || (text && /^(?:~|null|true|false|yes|no|on|off|[-+]?[\d.]+)$/i.test(v));
  if (!odd && !q) return v;
  if (q !== "'" && !/["\\]/.test(v)) return `"${v}"`;
  if (!v.includes("'")) return `'${v}'`;
  return !/["\\]/.test(v) ? `"${v}"` : `"${v.replace(/["\\]/g, '\\$&')}"`;
}
// `text` with this field saying v (a string, or strings for a list); an empty one goes, and the front matter with
// its last. `how`: {list: a new one is a list when it has several values, text: it is text, first: a new one stands on top}
export function setField(text, key, v, how = {}) {
  const eol = /\r\n/.test(text) ? '\r\n' : '\n', lines = text.split(/\r\n?|\n/), fm = readFields(text), f = fm && fm.fields.find(x => x.key.toLowerCase() === key.toLowerCase());
  const all = Array.isArray(v) ? v.map(single).filter(Boolean) : null, none = all ? !all.length : !single(v);
  const line = (k, note = '', q = '') => {
    if (none) return `${k}:`;
    if (!all) return `${k}: ${put(v, how.text, q)}${note}`;
    return `${k}: ${all.length === 1 && !how.list ? put(all[0], true) : '[' + all.map(x => put(x, true, '', true)).join(', ') + ']'}${note}`;
  };
  if (!fm) return none ? text : ['---', line(key), '---', ...(text.trim() ? [''] : []), text].join(eol);
  if (!f) {
    if (none) return text;
    lines.splice(how.first ? 1 : fm.end, 0, line(key));
    return lines.join(eol);
  }
  let now;
  if (none) now = [];
  else if (all && f.form === 'items') {
    // (an item that stays keeps its line)
    const old = lines.slice(f.a + 1, f.b), saying = l => { const x = /^\s*-\s+(.*)$/.exec(l), s = x && scalar(x[1]); return s && s.v; }, lead = /^\s*-\s+/.exec(old.find(l => /^\s*-\s/.test(l)))[0];
    const stay = old.filter(l => saying(l) == null || all.includes(saying(l))), had = stay.map(saying).filter(x => x != null), add = all.slice(had.length).map(x => lead + put(x, true));
    now = [lines[f.a], ...(had.every((x, k) => x === all[k]) ? [...stay, ...add] : all.map(x => old.find(l => saying(l) === x) ?? lead + put(x, true)))];
  } else if (all && f.form === 'one' && f.v && !how.list) now = [`${f.key}: ${put(all.join(', '), true, f.q)}${f.note}`];
  else if (all && f.form === 'list') now = [`${f.key}: [${all.map(x => put(x, true, '', true)).join(', ')}]${f.note}`];
  else now = [line(f.key, f.note, f.q)];
  lines.splice(f.a, f.b - f.a, ...now);
  return !now.length && !lines.slice(1, fm.end - (f.b - f.a)).some(l => l.trim()) ? dropFields(lines.join(eol), fm.end - (f.b - f.a)) : lines.join(eol);
}
// `text` without its front matter, which ends in line `end`.
export function dropFields(text, end = (readFields(text) || { end: -1 }).end) {
  if (end < 0) return text;
  const eol = /\r\n/.test(text) ? '\r\n' : '\n', rest = text.split(/\r\n?|\n/).slice(end + 1);
  while (rest.length && !rest[0].trim()) rest.shift();
  return rest.join(eol);
}
