/* What's new (/changes): what was published on main, newest first, and the pages someone follows.

   What you follow, and how far you have read, is kept with an editor's other settings on the server
   (/api/state). The server keeps nothing about viewers, so theirs stays in this browser, under
   their account, for as long as they follow something. Followed: a page's path, a folder ("guide/"), or everything ("/"). */
import { api, session } from '../editor/api.js';
import { byWhom } from '../editor/compare.js';

const KEY = 'site:news';
const SHOWN = 8;             // pages of one change shown before "and … more"
const VISIT = 30 * 60000;    // for this long after opening the page, what was new is still marked
const WORDS = { new: 'New', changed: 'Changed', moved: 'Moved', deleted: 'Deleted', comments: 'Comments' };

export function setupNews({ el, fill, ago, urlOf, folderUrl, isEditor, nav, onCount, onChange }) {
  const local = `docs-site:${session.user.account}`;
  let mine = { follow: [], seen: 0 }, visit = null, latest = null;
  const read = text => {
    let d = null;
    try { d = JSON.parse(text || ''); } catch { /* none yet */ }
    if (!d || !Array.isArray(d.follow)) return;
    mine = { follow: d.follow.filter(x => typeof x === 'string'), seen: Number(d.seen) || 0 };
  };
  const loaded = (async () => {
    if (isEditor) read(((await api('GET', '/api/state')).items || {})[KEY]);
    else read(localStorage.getItem(local));
  })().catch(() => {}).then(() => onChange());
  // One after the other, so an older one never lands last.
  let saving = loaded;
  function save() {
    const text = JSON.stringify(mine);
    saving = saving.then(() => (isEditor ? api('PUT', '/api/state', { json: { set: { [KEY]: text } } }) : mine.follow.length ? localStorage.setItem(local, text) : localStorage.removeItem(local)))
      .catch(e => console.warn('Could not save what you follow:', e.message || e));
  }

  const covers = (f, path) => f === path || f === '/' || (f.endsWith('/') && path.startsWith(f));
  const followed = p => mine.follow.some(f => covers(f, p.path) || (p.from && covers(f, p.from)));
  function count() {
    const pages = new Set();
    for (const c of latest ? latest.changes : []) {
      if (c.at > mine.seen && c.name !== session.user.name) for (const p of c.pages) if (followed(p)) pages.add(p.path);
    }
    onCount(pages.size);
  }
  // A followed page that moved (and was published there) is followed at its new place.
  async function keepUp() {
    const now = nav();
    if (!now) return;
    const there = f => f === '/' || (f.endsWith('/') ? now.folders.has(f.slice(0, -1)) : !!now.pages[f]);
    let any = false;
    for (const f of mine.follow.filter(x => !there(x)).slice(0, 20)) {
      const to = await api('GET', '/api/site/moved?address=' + encodeURIComponent(f)).catch(() => ({}));
      let path = to.path;
      if (!path || (now.pages[path] && now.pages[path].draft)) continue;
      if (f.endsWith('/') && !path.endsWith('/')) path = path.slice(0, path.lastIndexOf('/') + 1) || '/';
      if (path === '/' || path === f || !mine.follow.includes(f)) continue;
      mine.follow = [...new Set(mine.follow.map(x => (x === f ? path : x)))];
      any = true;
    }
    if (any) { save(); onChange(); }
  }

  async function refresh() {
    await loaded;
    if (!mine.follow.length) { latest = null; onCount(0); return; }
    try {
      await keepUp();
      latest = await api('GET', '/api/site/changes');
      count();
    } catch { /* offline: with the next look */ }
  }

  function change(c, only) {
    const pages = only ? c.pages.filter(followed) : c.pages;
    const item = p => el('li', {},
      el('span', { class: 'site-n-kind ' + p.change, text: WORDS[p.change] || 'Changed' }),
      p.url ? el('a', { href: urlOf(p.path), text: p.title }) : el('span', { text: p.title }),
      p.from ? el('span', { class: 'site-v-meta', text: ` from ${p.from.replace(/\.md$/i, '')}` }) : null,
      p.url && p.change !== 'new' ? el('a', { class: 'site-n-hist', href: `${urlOf(p.path)}?history&v=${c.commit}`, 'aria-label': `History of ${p.title}`, text: 'History' }) : null);
    const rest = pages.length - SHOWN, more = (rest > 0 ? rest : 0) + (only ? 0 : c.more);
    return el('li', { class: 'site-n' },
      el('p', { class: 'site-n-head' }, el('strong', { text: c.message }), visit.seen && c.at > visit.seen ? el('span', { class: 'site-n-new', text: 'New' }) : null),
      el('p', { class: 'site-v-meta', text: `${byWhom(c)}, ${ago(c.at)}` }),
      el('ul', { class: 'site-n-pages' }, pages.slice(0, SHOWN).map(item)),
      more ? el('details', {}, el('summary', { text: `and ${more} more` }),
        el('ul', { class: 'site-n-pages' }, pages.slice(SHOWN).map(item), !only && c.more ? el('li', { class: 'site-v-meta', text: `${c.more} pages are not listed.` }) : null)) : null);
  }

  // `entered`: opened now, not looked at again after a while in another window.
  async function page(docEl, only, entered) {
    await loaded;
    let r = await api('GET', '/api/site/changes');
    latest = r;
    const now = Date.now(), newest = r.changes.length ? r.changes[0].at : 0;
    if (!visit || (entered && now - visit.at > VISIT)) visit = { seen: mine.seen, at: now };
    if (newest > mine.seen || !mine.seen) { mine.seen = Math.max(newest, mine.seen) || Math.floor(now / 1000); save(); }
    onCount(0);
    const list = el('ol', { class: 'site-news' }), empty = el('p', { class: 'site-empty' });
    const older = el('button', { type: 'button', class: 'btn', text: 'Show older changes', onclick: async () => {
      older.disabled = true;
      try { r = await api('GET', '/api/site/changes?before=' + r.next); add(); } catch (e) { empty.hidden = false; empty.textContent = 'Older changes could not be loaded: ' + e.message; }
      older.disabled = false;
    } });
    const add = () => {
      list.append(...r.changes.filter(c => !only || c.pages.some(followed)).map(c => change(c, only)));
      older.hidden = !r.next;
      empty.hidden = !!list.childNodes.length;
      empty.textContent = !only ? 'Nothing has been published yet.' : r.next ? 'None of the latest changes are in what you follow.' : 'Nothing you follow has changed.';
    };
    const tab = (href, on, text) => el('a', { href, class: 'site-v-tab', 'aria-pressed': String(on), text });
    const what = f => {
      const x = f.endsWith('/') ? null : nav().pages[f];
      return el('li', {}, el('a', { href: f.endsWith('/') ? folderUrl(f.slice(0, -1)) : urlOf(f), text: f === '/' ? 'Every page' : x ? x.title : f.replace(/\.md$/i, '') }),
        el('button', { type: 'button', class: 'site-n-un', 'aria-label': `Stop following ${f}`, text: 'Stop following', onclick: () => { toggle(f); page(docEl, only, false); } }));
    };
    add();
    fill(docEl, el('h1', { text: 'What’s new' }),
      el('div', { class: 'seg site-v-tabs site-n-tabs', role: 'group', 'aria-label': 'Show' }, tab('/changes', !only, 'All pages'), tab('/changes?show=followed', only, 'What you follow')),
      only && !mine.follow.length ? el('p', { class: 'site-empty', text: 'You follow nothing yet. Use Follow at the top of a page, or of a folder’s own page, to see its changes here.' }) : [
        only ? el('details', { class: 'site-n-follows' }, el('summary', { text: `You follow ${mine.follow.length} ${mine.follow.length === 1 ? 'page or folder' : 'pages and folders'}` }), el('ul', {}, mine.follow.map(what))) : null,
        list, empty, older]);
  }

  function toggle(what) {
    if (what == null) return;
    if (mine.follow.includes(what)) mine.follow = mine.follow.filter(f => f !== what);
    else {
      mine.follow = [...mine.follow, what];
      if (!mine.seen) mine.seen = Math.floor(Date.now() / 1000);   // what came before is not news
    }
    save();
    refresh();
  }
  return { page, refresh, toggle, follows: what => mine.follow.includes(what) };
}
