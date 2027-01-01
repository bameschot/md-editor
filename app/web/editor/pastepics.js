/* The pictures in pasted text. A browser gives a page's pictures as addresses, which stay on their website.
   Word's are files on that computer, out of a page's reach; but the same text comes as RTF too, where browsers
   hand it over, and there the pictures themselves are, in the same order. */
const MAX = 20 << 20;                           // (the server takes no larger picture)
const KINDS = { png: 'image/png', jpeg: 'image/jpeg' };

function bytes(hex) {
  const s = hex.replace(/\s+/g, '');
  if (!s || s.length % 2 || s.length > 2 * MAX || /[^\da-f]/i.test(s)) return null;
  const out = new Uint8Array(s.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(s.slice(2 * i, 2 * i + 2), 16);
  return out;
}
// The group that starts at `at`: where it ends, and the picture it holds, if it is one a page can show.
function group(rtf, at) {
  const re = /[{}]|\\(?:([a-z]+)-?\d* ?|[^a-z])/gi;
  let depth = 0, from = at, hex = '', kind = '', bad = false;
  re.lastIndex = at;
  for (let m; (m = re.exec(rtf));) {
    if (depth === 1) hex += rtf.slice(from, m.index);
    from = re.lastIndex;
    if (m[0] === '{') depth++;
    else if (m[0] === '}') { if (!--depth) break; }
    else if (depth === 1 && /^(png|jpeg)blip$/.test(m[1])) kind = m[1].slice(0, -4);
    else if (m[1] === 'bin') bad = true;       // (not written as text: where it ends can't be told)
  }
  const b = kind && !bad && !depth ? bytes(hex) : null;
  return { end: from, file: b && new File([b], 'image.' + (kind === 'png' ? 'png' : 'jpg'), { type: KINDS[kind] }) };
}
// Every picture in RTF, in order; null for one in a format pages can't show. Not the copies for older programs,
// nor the pictures that are a list's bullets.
export function rtfPictures(rtf) {
  const out = [], re = /\{(?:\\\*)?\\(pict|nonshppict|listpicture)(?![a-z])/g;
  for (let m; (m = re.exec(rtf));) {
    const g = group(rtf, m.index);
    if (m[1] === 'pict') out.push(g.file);
    re.lastIndex = Math.max(g.end, re.lastIndex);
  }
  return out;
}
function dataFile(src) {
  const m = /^data:image\/(png|jpeg|gif|webp|avif|bmp);base64,([\w+/=\s%]+)$/i.exec(src);
  if (!m || m[2].length > 1.4 * MAX) return null;
  try {
    const s = atob(decodeURIComponent(m[2]));
    return new File([Uint8Array.from(s, c => c.charCodeAt(0))], 'image.' + m[1].toLowerCase(), { type: 'image/' + m[1].toLowerCase() });
  } catch { return null; }
}
/* What is in pasted HTML: {doc, pics: [{im, file}], lost, away}, or null without pictures. lost: how many there
   are only the names of; away: how many are on a website. The document is an inert one: nothing in it loads. */
export function picturesOf(html, rtf) {
  if (!html || !/<img\b/i.test(html)) return null;
  const doc = new DOMParser().parseFromString(html, 'text/html'), pics = [];
  const all = [...doc.body.querySelectorAll('img')].map(im => ({ im, src: (im.getAttribute('src') || '').trim() }));
  const local = all.filter(x => /^file:/i.test(x.src)), from = local.length ? rtfPictures(rtf || '') : [];
  let lost = 0, away = 0;
  for (const { im, src } of all) {
    if (/^https?:\/\//i.test(src)) { away++; continue; }
    // (not the same number: which is which can't be told, and a wrong picture is worse than none)
    const file = /^file:/i.test(src) ? from.length === local.length && from[local.findIndex(x => x.im === im)] : dataFile(src);
    if (file) pics.push({ im, file }); else { lost++; im.remove(); }
  }
  return { doc, pics, lost, away };
}
