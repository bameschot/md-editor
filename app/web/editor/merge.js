/* Resolving an update's conflicts (Q11, Q14): the pages that changed both here and upstream.

   The server worked the merge out without touching anything (git merge-tree) and sent the three
   commits (base, yours, upstream) and the conflicted paths. Each page is merged here by Markdown
   block (diff.js): what changed on one side only is taken, and every block both sides changed is
   shown side by side, rendered, diagrams included, to choose from (yours, upstream's, both, or
   your own edit). Pictures and pages deleted on one side are a choice between the two. Finish
   sends one resolution per page; the server makes the merge commit. Nothing changes before that.

   The same view resolves writes made offline that met a newer version (offline.js): then `data`
   brings the texts itself (`texts`), its own wording (`title`, `sub`, `finish`) and `submit`.

   Texts from the server reach the page through renderMarkdown (MD.parse escapes) or textContent. */
import { api, config } from './api.js';
import { withoutComments } from './comments.js';
import { mergeBlocks } from './diff.js';
import { renderMarkdown } from './render.js';

const CONTEXT = 1;   // unchanged blocks shown around each choice

function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'text') e.textContent = v;
    else if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? '' : String(v));
  }
  e.append(...kids.flat().filter(k => k != null && k !== false));
  return e;
}
// replaceChildren, minus the null and false that conditional parts leave (they would show as text).
const fill = (node, ...kids) => node.replaceChildren(...kids.flat().filter(k => k != null && k !== false));
const dirOf = p => p.slice(0, Math.max(0, p.lastIndexOf('/')));
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;

export function versionUrl(commit, path) {
  return `/api/site/version?path=${encodeURIComponent(path)}&commit=${encodeURIComponent(commit)}`;
}
export async function versionText(commit, path) {
  const r = await fetch(versionUrl(commit, path), { headers: { 'X-Docs-Editor': '1' }, credentials: 'same-origin', cache: 'no-store' });
  if (!r.ok) throw new Error(`Could not read ${path} (${r.status})`);
  return r.text();
}
// Pictures a page links to, as they are in that page's version (no commit: as they are now).
function imageUrlFor(commit, docPath) {
  return rel => {
    let t = rel.split('#')[0].split('?')[0];
    try { t = decodeURIComponent(t); } catch { /* as written */ }
    const parts = [];
    for (const x of ((t.startsWith('/') ? '' : dirOf(docPath)) + '/' + t).split('/')) {
      if (!x || x === '.') continue;
      if (x === '..') { if (!parts.length) return null; parts.pop(); } else parts.push(x);
    }
    return commit ? versionUrl(commit, parts.join('/')) : '/api/site/raw?path=' + encodeURIComponent(parts.join('/'));
  };
}

/* ---------- One page ---------- */
class TextFile {
  constructor(info, data, texts) {
    this.info = info; this.data = data;
    this.texts = texts;   // {base, ours, theirs}: '' when that side has no such page
    this.chunks = mergeBlocks(texts.base, texts.ours, texts.theirs).map(c => (c.conflict ? { ...c, choice: null, edited: null } : c));
    this.edited = null;   // the whole page edited by hand (after all choices)
  }
  get open() { return this.edited == null ? this.chunks.filter(c => c.conflict && c.choice == null).length : 0; }
  get choices() { return this.chunks.filter(c => c.conflict).length; }
  text() {
    if (this.edited != null) return this.edited;
    return this.chunks.map(c => {
      if (c.ok) return c.ok.join('');
      const k = c.conflict;
      return c.choice === 'ours' ? k.ours.join('') : c.choice === 'theirs' ? k.theirs.join('') : c.choice === 'both' ? k.ours.join('') + k.theirs.join('') : c.edited;
    }).join('');
  }
  resolution() { return { content: this.text() }; }
}
class ChoiceFile {   // pictures, and pages one side deleted
  constructor(info) { this.info = info; this.choice = null; }
  get open() { return this.choice == null ? 1 : 0; }
  get choices() { return 1; }
  resolution() { return this.choice === 'delete' ? { delete: true } : { take: this.choice }; }
}

/* ---------- The dialog ---------- */
let dlg = null;

// The other side, in words: somebody in the same draft, what is published ("main" in your own checkout), or the server.
const isPublished = d => !d.shared && !d.title && config.mode !== 'local';
const sideOf = d => (d.shared ? `From ${d.upstream}` : isPublished(d) ? 'Published' : `On ${d.upstream}`);
const theirsOf = d => (isPublished(d) ? 'Use the published version' : `Use ${d.upstream}'s`);
export async function openMerge(data, { onDone, toast }) {
  const files = [];
  for (const f of data.files) {
    if (f.text && f.ours && f.theirs) {
      const [base, ours, theirs] = data.texts ? [data.texts[f.path].base, data.texts[f.path].ours, data.texts[f.path].theirs]
        : await Promise.all([f.base ? versionText(data.base, f.path) : '', versionText(data.ours, f.path), versionText(data.theirs, f.path)]).then(x => x.map(withoutComments));      // (the server puts the comments of both sides together)
      files.push(new TextFile(f, data, { base, ours, theirs }));
    } else files.push(new ChoiceFile(f));
  }
  let sel = Math.max(0, files.findIndex(f => f.open));
  dlg?.remove();
  dlg = el('dialog', { class: 'merge-dlg', 'aria-labelledby': 'mergeTitle' });
  const list = el('ul', { class: 'mg-files', role: 'list' });
  const pane = el('section', { class: 'mg-pane', 'aria-live': 'polite' });
  const finish = el('button', { type: 'button', class: 'btn primary', text: data.finish || 'Finish update', onclick: () => submit() });
  const left = el('span', { class: 'mg-left' });
  dlg.append(
    el('header', { class: 'mg-head' },
      el('div', {}, el('h2', { id: 'mergeTitle', text: data.title || (data.shared ? `What ${data.upstream} changed in ${data.of ? `${data.of}’s` : 'your'} draft` : config.mode === 'local' ? `Update from ${data.upstream}` : 'What others published') }),
        el('p', { class: 'mg-sub', text: data.sub || `${data.shared ? `${data.upstream} changed ${plural(files.length, 'file')} in the same places as you did` : `${plural(files.length, 'file')} changed both in your draft and ${config.mode === 'local' ? `on ${data.upstream}` : 'in the published version'}`}. Choose what each should say. Nothing changes until you finish.` })),
      el('div', { class: 'mg-actions' }, left,
        el('button', { type: 'button', class: 'btn', text: 'Not now', onclick: () => dlg.close() }), finish)),
    el('div', { class: 'mg-body' }, el('nav', { class: 'mg-side', 'aria-label': 'Files to resolve' }, list), pane));
  document.body.append(dlg);
  dlg.addEventListener('close', () => { dlg.remove(); dlg = null; });

  function refresh() {
    const open = files.reduce((n, f) => n + f.open, 0);
    finish.disabled = open > 0;
    left.textContent = open ? `${plural(open, 'choice')} left` : 'Ready';
    fill(list, ...files.map((f, i) => el('li', {},
      el('button', { type: 'button', class: 'mg-file' + (i === sel ? ' is-sel' : '') + (f.open ? '' : ' is-done'), 'aria-current': i === sel ? 'true' : null,
        onclick: () => { sel = i; refresh(); showFile(); } },
        el('span', { class: 'mg-file-name', text: f.info.path.slice(f.info.path.lastIndexOf('/') + 1) }),
        el('span', { class: 'mg-file-dir', text: dirOf(f.info.path) || ' ' }),
        el('span', { class: 'mg-file-state', text: f.open ? plural(f.open, 'choice') : 'Done' })))));
  }

  function showFile() {
    const f = files[sel];
    pane.scrollTop = 0;
    if (f instanceof TextFile) showText(f); else showChoice(f);
  }

  // A side of a conflict, rendered (or its source), with its label.
  function side(cls, label, text, commit, path) {
    const body = el('div', { class: 'md mg-md' });
    if (text.trim()) renderMarkdown(body, text, { imageUrl: imageUrlFor(commit, path) });
    else body.append(el('p', { class: 'mg-none', text: 'Nothing here (removed).' }));
    const src = el('pre', { class: 'mg-src', hidden: true, text });
    const tog = el('button', { type: 'button', class: 'mg-tog', text: 'Source', 'aria-pressed': 'false',
      onclick: () => { const on = src.hidden; src.hidden = !on; body.hidden = on; tog.setAttribute('aria-pressed', String(on)); } });
    return el('div', { class: 'mg-col ' + cls }, el('div', { class: 'mg-col-head' }, el('span', { class: 'mg-col-label', text: label }), tog), body, src);
  }

  function showText(f) {
    const d = f.data, path = f.info.path, who = d.upstream, at = sideOf(d);
    const out = [];
    if (f.edited != null) {
      out.push(editor(f.edited, t => { f.edited = t; }, () => { f.edited = null; refresh(); showFile(); }, 'Your edit of the whole page'));
      fill(pane, header(f), ...out);
      return;
    }
    const n = f.chunks.length;
    f.chunks.forEach((c, i) => {
      if (c.ok) {
        // Unchanged (or changed on one side only): a little context around the choices.
        const items = c.ok, keepHead = i > 0 ? CONTEXT : 0, keepTail = i < n - 1 ? CONTEXT : 0;
        if (items.length <= keepHead + keepTail + 1) { out.push(context(items.join(''), d.ours, path)); return; }
        if (keepHead) out.push(context(items.slice(0, keepHead).join(''), d.ours, path));
        out.push(el('p', { class: 'mg-gap', text: `${plural(items.length - keepHead - keepTail, 'more part')} with nothing to choose` }));
        if (keepTail) out.push(context(items.slice(items.length - keepTail).join(''), d.ours, path));
        return;
      }
      const k = c.conflict;
      if (c.choice != null) {
        const chosen = c.choice === 'ours' ? 'Yours' : c.choice === 'theirs' ? (isPublished(d) ? 'The published version' : `From ${who}`) : c.choice === 'both' ? 'Both, yours first' : 'Your edit';
        const text = c.choice === 'ours' ? k.ours.join('') : c.choice === 'theirs' ? k.theirs.join('') : c.choice === 'both' ? k.ours.join('') + k.theirs.join('') : c.edited;
        const body = el('div', { class: 'md mg-md' });
        if (text.trim()) renderMarkdown(body, text, { imageUrl: imageUrlFor(c.choice === 'theirs' ? d.theirs : d.ours, path) });
        else body.append(el('p', { class: 'mg-none', text: 'Removed.' }));
        out.push(el('section', { class: 'mg-conflict is-chosen' },
          el('div', { class: 'mg-chosen-head' }, el('span', { text: chosen }),
            el('button', { type: 'button', class: 'mg-link', text: 'Choose again', onclick: () => { c.choice = null; refresh(); showFile(); } })),
          body));
        return;
      }
      const baseCol = side('mg-base', 'Before both', k.base.join(''), d.base, path);
      baseCol.hidden = true;
      const baseTog = el('button', { type: 'button', class: 'mg-link', text: 'Show the version before both', onclick: () => {
        baseCol.hidden = !baseCol.hidden;
        baseTog.textContent = baseCol.hidden ? 'Show the version before both' : 'Hide the version before both';
      } });
      const pick = choice => () => { c.choice = choice; refresh(); showFile(); };
      const edit = () => {
        c.edited = c.edited ?? k.ours.join('');
        const box = editor(c.edited, t => { c.edited = t; }, () => showFile(), 'Write what this part should say');
        box.append(el('div', { class: 'mg-picks' }, el('button', { type: 'button', class: 'btn primary', text: 'Use this', onclick: () => { c.choice = 'edit'; refresh(); showFile(); } })));
        section.replaceWith(box);
        box.querySelector('textarea').focus();
      };
      const section = el('section', { class: 'mg-conflict', 'aria-label': 'Changed on both sides' },
        el('div', { class: 'mg-cols' }, side('mg-ours', 'Yours', k.ours.join(''), d.ours, path), side('mg-theirs', at, k.theirs.join(''), d.theirs, path), baseCol),
        el('div', { class: 'mg-picks' },
          el('button', { type: 'button', class: 'btn', text: 'Use yours', onclick: pick('ours') }),
          el('button', { type: 'button', class: 'btn', text: theirsOf(d), onclick: pick('theirs') }),
          el('button', { type: 'button', class: 'btn', text: 'Use both', onclick: pick('both') }),
          el('button', { type: 'button', class: 'btn', text: 'Edit…', onclick: edit }),
          el('span', { class: 'mg-spacer' }), baseTog));
      out.push(section);
    });
    if (!f.choices) out.unshift(el('p', { class: 'mg-note', text: `Your changes and ${isPublished(d) ? 'the published ones' : `${who}'s`} fit together in this page: nothing to choose. This is the result.` }));
    fill(pane, header(f), ...out);
  }

  function header(f) {
    const tools = el('div', { class: 'mg-file-tools' });
    if (f instanceof TextFile && f.edited == null) {
      tools.append(el('button', { type: 'button', class: 'mg-link', text: 'Edit the whole page instead', onclick: () => { f.edited = f.open ? f.texts.ours : f.text(); refresh(); showFile(); } }));
    }
    return el('div', { class: 'mg-file-head' }, el('h3', { text: f.info.path }), tools);
  }

  function context(text, commit, path) {
    const box = el('div', { class: 'md mg-md mg-context' });
    renderMarkdown(box, text, { imageUrl: imageUrlFor(commit, path) });
    return box;
  }

  function editor(value, onInput, onBack, label) {
    const ta = el('textarea', { class: 'mg-edit', spellcheck: 'true', 'aria-label': label });
    ta.value = value;
    ta.addEventListener('input', () => { onInput(ta.value); refresh(); });
    const prev = el('div', { class: 'md mg-md' });
    let t = 0;
    const draw = () => renderMarkdown(prev, ta.value, { imageUrl: imageUrlFor(data.ours, files[sel].info.path) });
    ta.addEventListener('input', () => { clearTimeout(t); t = setTimeout(draw, 250); });
    draw();
    return el('section', { class: 'mg-conflict mg-editing' },
      el('div', { class: 'mg-chosen-head' }, el('span', { text: label }), onBack ? el('button', { type: 'button', class: 'mg-link', text: 'Back to choosing', onclick: onBack }) : null),
      el('div', { class: 'mg-cols' }, el('div', { class: 'mg-col' }, ta), el('div', { class: 'mg-col' }, prev)));
  }

  function showChoice(f) {
    const d = data, path = f.info.path, who = d.upstream, pic = !f.info.text, by = d.shared ? `by ${who}` : isPublished(d) ? 'in the published version' : `on ${who}`;
    const col = (cls, label, commit, has) => {
      const body = el('div', { class: 'mg-md' });
      if (!has) body.append(el('p', { class: 'mg-none', text: commit === d.ours ? 'You deleted it.' : `Deleted ${by}.` }));
      else if (pic) body.append(el('img', { src: versionUrl(commit, path), alt: `${label}: ${path}`, class: 'mg-img' }));
      else {
        body.classList.add('md');
        versionText(commit, path).then(t => renderMarkdown(body, t, { imageUrl: imageUrlFor(commit, path) }), e => { body.textContent = e.message; });
      }
      return el('div', { class: 'mg-col ' + cls }, el('div', { class: 'mg-col-head' }, el('span', { class: 'mg-col-label', text: label })), body);
    };
    const set = c => () => { f.choice = c; refresh(); showFile(); };
    const picks = [];
    if (f.info.ours) picks.push(el('button', { type: 'button', class: 'btn' + (f.choice === 'ours' ? ' primary' : ''), text: f.info.theirs ? 'Use yours' : 'Keep it', onclick: set('ours') }));
    if (f.info.theirs) picks.push(el('button', { type: 'button', class: 'btn' + (f.choice === 'theirs' ? ' primary' : ''), text: f.info.ours ? theirsOf(d) : 'Keep it', onclick: set('theirs') }));
    if (!f.info.ours || !f.info.theirs) picks.push(el('button', { type: 'button', class: 'btn' + (f.choice === 'delete' ? ' primary' : ''), text: 'Delete it', onclick: set('delete') }));
    const note = !f.info.ours ? `You deleted this ${pic ? 'picture' : 'page'}, and it was changed ${by}.`
      : !f.info.theirs ? `This ${pic ? 'picture' : 'page'} was deleted ${by}, and you changed it.`
      : `This picture changed on both sides. Pictures can't be combined: choose one.`;
    fill(pane, header(f), el('p', { class: 'mg-note', text: note }),
      el('section', { class: 'mg-conflict' + (f.choice ? ' is-chosen' : '') },
        el('div', { class: 'mg-cols' }, col('mg-ours', 'Yours', d.ours, f.info.ours), col('mg-theirs', sideOf(d), d.theirs, f.info.theirs)),
        el('div', { class: 'mg-picks' }, picks)));
  }

  async function submit() {
    const choices = Object.fromEntries(files.map(f => [f.info.path, f.resolution()]));
    finish.disabled = true;
    left.textContent = 'Merging…';
    try {
      const r = data.submit ? await data.submit(choices) : await api('POST', '/api/git/resolve', { json: { ours: data.ours, theirs: data.theirs, choices } });
      dlg.close();
      onDone(r);
    } catch (e) {
      if (e.status === 409 && e.data && Array.isArray(e.data.conflicts)) {
        dlg.close();
        if (e.data.files && e.data.files.length) { toast(e.message + '.'); openMerge(e.data, { onDone, toast }); }
        else toast('Things changed meanwhile and nothing conflicts any more: use Update now again.');
        return;
      }
      toast(e.message || String(e));
      refresh();
    }
  }

  refresh();
  showFile();
  dlg.showModal();
  return dlg;
}
