/* Publishing the draft (Q10): what goes to main, a summary for the one commit it becomes, and on a
   host with pull requests the choice to leave it open for review.

   The server says what would be published (/api/git/publish/preview) and does it
   (/api/git/publish). When main must be merged in first and the same lines changed, the answer is
   the conflicts: the caller opens the resolution view and then calls submit again.

   Everything from the server reaches the page through textContent; the pull request link is one
   the server checked to be on the upstream's own host. */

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
const plural = (n, one, many = one + 's') => `${n} ${n === 1 ? one : many}`;
function icon(name) {
  const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), use = document.createElementNS(NS, 'use');
  svg.setAttribute('class', 'ic');
  use.setAttribute('href', '#i-' + name);
  svg.append(use);
  return svg;
}
const STATUS = { added: 'New', edited: 'Edited', deleted: 'Deleted', moved: 'Moved', copied: 'Copied' };

export function prLink(pr, text) {
  return pr && pr.url && pr.url.startsWith('https://')
    ? el('a', { href: pr.url, target: '_blank', rel: 'noopener noreferrer', text: text || `Open pull request #${pr.number}` })
    : null;
}

let dlg = null;

/* Opens the dialog. `send(form)` publishes and resolves to true when the dialog may close
   (published, left for review, or handed over to the resolution view); it throws to show an error. */
export function openPublish(p, { send }) {
  dlg?.remove();
  const review = p.strategy === 'pr';
  const n = p.files.length + (p.more_files || 0);
  const title = el('input', { class: 'pub-field', id: 'pubTitle', type: 'text', maxlength: 120, required: true, autocomplete: 'off', value: p.title || '' });
  const desc = el('textarea', { class: 'pub-field pub-desc', id: 'pubDesc', rows: 3, maxlength: 4000, placeholder: 'Why the change, or what reviewers should look at' });
  const keep = review ? el('input', { type: 'checkbox', id: 'pubReview', checked: !!p.review }) : null;
  const err = el('p', { class: 'pub-error', role: 'alert', hidden: true });
  const go = el('button', { type: 'submit', class: 'btn primary', id: 'pubGo' });
  const empty = !p.files.length;
  const label = () => { go.textContent = empty ? 'Close the draft' : keep && keep.checked ? 'Open pull request' : 'Publish'; };
  keep?.addEventListener('change', label);
  label();

  const notes = [
    el('p', { class: 'pub-sub', text: `Your ${plural(p.commits, 'saved change')} become${p.commits === 1 ? 's' : ''} one commit on ${p.base}${review ? ', through a pull request on the host' : ''}.` }),
    p.pr ? el('p', { class: 'pub-note' }, `Pull request #${p.pr.number} is open for review. Publishing tries to merge it now. `, prLink(p.pr, 'Open it on the host')) : null,
    p.behind ? el('p', { class: 'pub-note', text: `${p.base} has ${plural(p.behind, 'new commit')}: ${p.behind === 1 ? 'it is' : 'they are'} merged into your draft first.` }) : null,
  ];
  const list = el('ul', { class: 'pub-files', 'aria-label': 'What is published' },
    p.files.map(f => el('li', {},
      el('span', { class: `pub-st is-${f.status}`, text: STATUS[f.status] || 'Edited' }),
      el('span', { class: 'pub-name' }, el('b', { text: f.title || f.path }),
        el('code', { text: f.from && f.from !== f.path ? `${f.from} → ${f.path}` : f.path })))),
    p.more_files ? el('li', { class: 'pub-more', text: `and ${p.more_files} more` }) : null);

  const form = el('form', { method: 'dialog' },
    el('div', { class: 'dlg-head' },
      el('h2', { id: 'pubHead', text: `Publish to ${p.base}` }),
      el('button', { class: 'icon-btn', type: 'button', 'aria-label': 'Close', onclick: () => dlg.close() }, icon('x'))),
    el('div', { class: 'dlg-body' },
      empty ? el('p', { class: 'pub-sub', text: `Nothing in your draft differs from ${p.base} any more. Closing it takes you back to ${p.base}.` }) : [
        ...notes,
        el('h3', { class: 'pub-h', text: plural(n, 'file') }),
        list,
        el('label', { class: 'pub-label', for: 'pubTitle', text: 'Summary' }), title,
        el('label', { class: 'pub-label', for: 'pubDesc' }, 'Description ', el('span', { class: 'pub-opt', text: '(optional)' })), desc],
      keep && !empty ? el('label', { class: 'pub-check' }, keep,
        el('span', {}, 'Leave the pull request open for review',
          el('small', { text: 'It is merged on the host once approved. Edits you make until then go into the same pull request.' }))) : null,
      err,
      el('div', { class: 'dlg-actions' },
        el('button', { type: 'button', class: 'btn', text: 'Cancel', onclick: () => dlg.close() }), go)));

  form.addEventListener('submit', async e => {
    e.preventDefault();
    if (!empty && !title.value.trim()) { title.focus(); return; }
    go.disabled = true; err.hidden = true;
    go.textContent = keep && keep.checked ? 'Opening…' : 'Publishing…';
    try {
      if (await send({ title: title.value.trim(), description: desc.value, review: !!(keep && keep.checked) })) dlg.close();
    } catch (x) {
      err.textContent = x.message || String(x);
      err.hidden = false;
    } finally {
      go.disabled = false; label();
    }
  });

  dlg = el('dialog', { class: 'pub-dlg', 'aria-labelledby': 'pubHead' }, form);
  document.body.append(dlg);
  dlg.addEventListener('close', () => { dlg.remove(); dlg = null; });
  dlg.showModal();
  if (!empty) title.select();
  return dlg;
}
