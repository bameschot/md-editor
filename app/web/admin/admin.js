/* The admin dashboard: asks for /admin/status every few seconds and shows it. It has nothing to
   change anything with. Everything reaches the page through textContent. */

const EVERY = 5000;
const $ = id => document.getElementById(id);
let data = null, got = 0, failed = '';

const el = (tag, text, cls) => {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
};
const bytes = n => {
  if (n === null || n === undefined) return '–';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (n >= 1000 && i < 4) { n /= 1024; i++; }
  return `${i && n < 10 ? n.toFixed(1) : Math.round(n)} ${units[i]}`;
};
const span = s => (s < 60 ? `${Math.max(0, Math.round(s))} s` : s < 3600 ? `${Math.floor(s / 60)} min` : s < 172800 ? `${Math.floor(s / 3600)} h` : `${Math.floor(s / 86400)} days`);
const ago = t => (!t ? '–' : data.now - t < 5 ? 'just now' : `${span(data.now - t)} ago`);
const cores = n => (n === null || n === undefined ? '–' : `${Math.round(n * 100)}%`);
const some = (n, one, many = one + 's') => `${n} ${n === 1 ? one : many}`;

function table(id, heads, rows, empty) {
  const head = el('thead'), body = el('tbody'), tr = el('tr');
  for (const [text, cls, title] of heads) { const th = el('th', text, cls); th.scope = 'col'; if (title) th.title = title; tr.append(th); }
  head.append(tr);
  for (const cells of rows) {
    const r = el('tr');
    cells.forEach((c, i) => {
      const td = el('td', undefined, heads[i][1]);
      if (c instanceof Node) td.append(c); else td.textContent = c;
      r.append(td);
    });
    body.append(r);
  }
  if (!rows.length) { const r = el('tr'), td = el('td', empty, 'none'); td.colSpan = heads.length; r.append(td); body.append(r); }
  $(id).replaceChildren(head, body);
}

const backupBad = e => e.backup && !e.backup.ok;
const fetchBad = s => s.fetch_tried && (!s.fetched || s.fetch_tried - s.fetched > 5) && data.now - s.fetch_tried > 30;

function attention() {
  const s = data.server, out = [];
  for (const w of data.workers) {
    if (!w.answers) out.push(`Worker ${w.index} does not answer. Its editors are not in the list below.`);
    else if (w.restarted && data.now - w.restarted < 3600) out.push(`Worker ${w.index} ended and was started again ${ago(w.restarted)}. The log says how it ended.`);
    if (w.errors) out.push(`Worker ${w.index} answered ${some(w.errors, 'request')} with an error in the last minute. See the log.`);
  }
  if (fetchBad(s)) out.push('The last try to fetch the repository failed. See the log.');
  const backups = data.editors.filter(backupBad).length, tokens = data.editors.filter(e => e.token === 'rejected').length;
  if (backups) out.push(`The last backup of ${some(backups, 'editor')} failed.`);
  if (tokens) out.push(`The git host refused the token of ${some(tokens, 'editor')}: they have to log in again.`);
  if (s.disk_total && s.disk_free / s.disk_total < 0.1) out.push(`Only ${bytes(s.disk_free)} of disk room is left.`);
  if (s.certificate_ends && s.certificate_ends - data.now < 14 * 86400) out.push(s.certificate_ends > data.now ? `The certificate expires in ${span(s.certificate_ends - data.now)}.` : 'The certificate has expired.');
  if (s.client_secret_ends && s.client_secret_ends - data.now < 30 * 86400) out.push(`The client secret for logins at the git host ${s.client_secret_ends > data.now ? `ends in ${span(s.client_secret_ends - data.now)}` : 'has ended'}: make a new one there.`);
  $('attention').replaceChildren(...out.map(t => el('li', t)));
  $('attention').hidden = !out.length;
}

function server() {
  const s = data.server;
  const facts = [
    ['Running for', span(data.now - s.started)],
    ['People with the editor open', String(data.editors.filter(e => e.pages).length)],
    ['Last fetch', s.fetched ? ago(s.fetched) : '–'],
    ['Disk free', s.disk_total ? `${bytes(s.disk_free)} of ${bytes(s.disk_total)}` : '–'],
    ['Machine', s.load === null ? some(s.cores, 'core') : `load ${s.load} on ${some(s.cores, 'core')}`],
    ['Certificate', s.certificate_ends ? `until ${new Date(s.certificate_ends * 1000).toLocaleDateString()}` : 'at the proxy'],
    ...(s.client_secret_ends ? [['Client secret', `until ${new Date(s.client_secret_ends * 1000).toLocaleDateString()}`]] : []),
    ['Python', s.python + (s.gil ? '' : ', without the GIL')],
    ['Repository', s.kind],
    ['Commits every', span(s.commit_interval)],
    ['Fetches every', span(s.fetch_interval)],
    ['Connections at most', String(s.max_connections)],
    ['Disk room per editor', s.quota ? bytes(s.quota) : 'no limit'],
  ];
  $('server').replaceChildren(...facts.map(([k, v]) => { const d = el('div'); d.append(el('dt', k), el('dd', v)); return d; }));
}

function processes() {
  const rows = data.workers.map(w => [
    data.server.supervisor ? `Worker ${w.index}` : 'Server',
    w.answers ? el('span', 'running', 'good') : el('span', 'not answering', 'bad'),
    String(w.restarts), String(w.pid ?? '–'), cores(w.cpu), cores(w.cpu_git), bytes(w.memory),
    ...(w.answers ? [`${w.online} of ${w.editors}`, String(w.pages), String(w.requests_s), w.p95_ms === null ? '–' : `${w.p95_ms} ms`, String(w.errors),
      String(w.in_progress), String(w.git_waiting), String(w.threads)] : Array(8).fill('–')),
  ]);
  const boss = data.server.supervisor;
  if (boss) rows.unshift(['Supervisor', el('span', 'running', 'good'), '–', String(boss.pid), '–', '–', bytes(boss.memory), ...Array(8).fill('–')]);
  table('workers', [['Name'], ['State'], ['Restarts', 'n'], ['Process', 'n', 'Its number on this machine'], ['CPU', 'n', 'Of one core, in the last minute'], ['CPU of git', 'n', 'Of one core, in the last minute'], ['Memory', 'n'],
    ['Editors here', 'n', 'With the editor open, of those that belong to this worker'], ['Open pages', 'n'], ['Requests/s', 'n', 'In the last minute'],
    ['95% within', 'n', '95 of 100 requests of the last minute were answered within this time'], ['Errors', 'n', 'In the last minute'],
    ['In progress', 'n', 'Requests being answered now'], ['Git waiting', 'n', 'Editors whose background work waits or runs'], ['Threads', 'n']], rows, '');
}

function waiting(e) {
  if (e.publishing) return 'publishing';
  if (e.waiting === null) return '–';
  if (e.waiting === 0) return '0';
  const s = el('span', e.waiting === 'some' ? 'some' : some(e.waiting, 'file'));
  if (e.waiting_since) s.append(el('span', `since ${span(data.now - e.waiting_since)}`, 'sub'));
  return s;
}

function editors() {
  const find = $('find').value.trim().toLowerCase();
  const found = data.editors.filter(e => !find || `${e.name} ${e.login} ${e.account}`.toLowerCase().includes(find))
    .sort((a, b) => !!b.pages - !!a.pages || (b.pages ? 0 : (b.seen || 0) - (a.seen || 0)) || (a.name || a.account).localeCompare(b.name || b.account));
  $('count').textContent = find ? `${found.length} of ${data.editors.length}` : String(data.editors.length);
  const hosted = data.server.kind === 'hosted';
  const rows = found.map(e => {
    const who = el('span', e.name || e.login || e.account);
    who.title = [e.name, e.login, e.account].filter(Boolean).join(', ');
    if (e.login && e.login !== e.name) who.append(el('span', e.login, 'sub'));
    return [
      who,
      e.pages ? el('span', `online, ${some(e.pages, 'page')}`, 'good') : el('span', 'away', 'none'),
      e.pages ? 'now' : ago(e.seen),
      waiting(e), ago(e.committed),
      !e.backup ? '–' : e.backup.ok ? ago(e.backup.at) : el('span', 'failed', 'bad'),
      e.pull_request ? `#${e.pull_request}` : '–',
      ...(hosted ? [] : [e.token === 'rejected' ? el('span', 'refused', 'bad') : e.token === 'missing' ? 'none in memory' : e.fetch_failed ? el('span', 'fetch failed', 'bad') : e.token === 'ok' ? 'OK' : '–']),
      bytes(e.disk), String(e.worker),
    ];
  });
  table('editors', [['Editor'], ['State'], ['Last seen', '', 'Since the server started'], ['Not committed yet', '', '–: not known until they open the editor again'], ['Last commit'], ['Last backup'], ['Pull request'],
    ...(hosted ? [] : [['Git host']]), ['Disk', 'n', 'As counted at their last save since the server started'], ['Worker', 'n']], rows, find ? 'Nobody by that name.' : 'Nobody has registered yet.');
}

function git() {
  const names = new Map(data.editors.map(e => [e.account, e.name || e.login || e.account]));
  table('git', [['Command'], ['For'], ['Running for', 'n'], ['Worker', 'n']],
    data.git.map(g => [`git ${g.command}`, g.account ? names.get(g.account) || g.account : 'the server', `${g.seconds} s`, String(g.worker)]), 'Nothing at this moment.');
}

function fresh() {
  const p = $('fresh');
  p.textContent = failed || `Updated ${new Date(got).toLocaleTimeString()}, again every ${EVERY / 1000} s`;
  p.classList.toggle('stale', !!failed);
}

// A worker that hangs still gets its part of the new connections: after 4 seconds (the others are given
// 2 to report) another connection is tried, which most likely arrives at another one. The last try waits longer.
async function ask() {
  for (const wait of [4000, 4000, 4000]) {
    try { return await fetch('/admin/status', { cache: 'no-store', signal: AbortSignal.timeout(wait) }); } catch (e) { if (e.name !== 'TimeoutError') throw e; }
  }
  return fetch('/admin/status', { cache: 'no-store', signal: AbortSignal.timeout(20000) });
}

async function look() {
  try {
    const r = await ask();
    if (!r.ok) throw new Error(r.status === 401 ? 'The password was changed. Reload this page.' : r.status === 404 ? 'The dashboard was turned off.' : `The server answered with status ${r.status}.`);
    data = await r.json();
    got = Date.now();
    failed = '';
    attention(); server(); processes(); editors(); git();
  } catch (e) {
    const why = e instanceof TypeError || e.name === 'TimeoutError' ? 'The server does not answer.' : e.message;
    failed = why + (got ? ` What you see is from ${new Date(got).toLocaleTimeString()}.` : '');
  }
  fresh();
}

$('find').addEventListener('input', () => { if (data) { editors(); $('editors').parentElement.scrollTop = 0; } });
let timer;
async function loop() {
  clearTimeout(timer);
  if (document.visibilityState === 'visible') await look();
  clearTimeout(timer);
  timer = setTimeout(loop, EVERY);
}
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') loop(); });
loop();
