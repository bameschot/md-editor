/* The git hosts: their names and logos, for the login page (app.js) and for logging in again before
   publishing (editor/relogin.js).

   The logos belong to their owners, and stand here only beside the name of the host a button leads
   to. Their shapes are from Simple Icons (CC0). Git's is by Jason Long (CC BY 3.0). */

// Gitea and Forgejo look alike to the server, so neither name nor logo is guessed: the host's address
// and Git's own logo stand for them.
const HOSTS = {
  github: { name: 'GitHub', logo: 'github' },
  gitlab: { name: 'GitLab', logo: 'gitlab' },
  gitea: { logo: 'git' },
  azure: { name: 'Azure DevOps', logo: 'azure', login: { name: 'Microsoft', logo: 'microsoft' } },
};

const LOGOS = {
  github: [['currentColor', 'M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12']],
  gitlab: [['#fc6d26', 'm23.6004 9.5927-.0337-.0862L20.3.9814a.851.851 0 0 0-.3362-.405.8748.8748 0 0 0-.9997.0539.8748.8748 0 0 0-.29.4399l-2.2055 6.748H7.5375l-2.2057-6.748a.8573.8573 0 0 0-.29-.4412.8748.8748 0 0 0-.9997-.0537.8585.8585 0 0 0-.3362.4049L.4332 9.5015l-.0325.0862a6.0657 6.0657 0 0 0 2.0119 7.0105l.0113.0087.03.0213 4.976 3.7264 2.462 1.8633 1.4995 1.1321a1.0085 1.0085 0 0 0 1.2197 0l1.4995-1.1321 2.4619-1.8633 5.006-3.7489.0125-.01a6.0682 6.0682 0 0 0 2.0094-7.003z']],
  git: [['#f03c2e', 'M13.09 23.549a1.54 1.54 0 0 1-2.18 0L.451 13.089a1.54 1.54 0 0 1 0-2.179l7.191-7.19 2.733 2.733a1.85 1.85 0 0 0 .964 2.326v6.66a1.849 1.849 0 1 0 1.54 0V8.957l2.508 2.508a1.85 1.85 0 1 0 1.09-1.09l-2.634-2.634a1.85 1.85 0 0 0-2.378-2.377L8.73 2.63 10.91.451a1.54 1.54 0 0 1 2.179 0l10.459 10.46a1.54 1.54 0 0 1 0 2.179z']],
  azure: [['#0078d7', 'M0 8.877L2.247 5.91l8.405-3.416V.022l7.37 5.393L2.966 8.338v8.225L0 15.707zm24-4.45v14.651l-5.753 4.9-9.303-3.057v3.056l-5.978-7.416 15.057 1.798V5.415z']],
  microsoft: [['#f25022', 'M0 0h11.4v11.4H0z'], ['#7fba00', 'M12.6 0H24v11.4H12.6z'], ['#00a4ef', 'M0 12.6h11.4V24H0z'], ['#ffb900', 'M12.6 12.6H24V24H12.6z']],
};

// `cfg`: the server's /api/config.
export const hostName = (cfg) => (HOSTS[cfg.kind] || {}).name || (cfg.upstream || '').split('/')[0] || 'the host';
export const hostLogo = (cfg) => logo((HOSTS[cfg.kind] || {}).logo);

// The repository as people know it, without what addresses need ("%20", Azure's "/_git/"); `repoPath`: without the host.
export function repository(cfg) {
  const where = (cfg.upstream || '').replace('/_git/', '/');
  try { return decodeURIComponent(where); } catch { return where; }
}
export const repoPath = (cfg) => repository(cfg).split('/').slice(1).join('/');

// Logging in at the host: who asks there, and the button that leads to it. Microsoft wants these words
// beside its logo.
const at = (cfg) => (HOSTS[cfg.kind] || {}).login || { name: hostName(cfg), logo: (HOSTS[cfg.kind] || {}).logo };
export const loginName = (cfg) => at(cfg).name;
export const loginLogo = (cfg) => logo(at(cfg).logo);
export const loginLabel = (cfg) => (cfg.kind === 'azure' ? 'Sign in with Microsoft' : `Log in with ${loginName(cfg)}`);

// Somebody without the access they need has to ask whoever manages the repository: the words for it.
// `what`: 'read', or 'edit' for somebody who can read already.
export function askForAccess(cfg, login, what) {
  const host = hostName(cfg);
  return `Hello,\n\nCould you give me access to ${repoPath(cfg)}? My ${host} account is ${login}.\n\n`
    + (what === 'edit' ? 'I can read the docs already; to edit them I need write access to the repository.'
      : 'Read access is enough to read the docs. To edit them as well, I need write access.')
    + `\n\nRepository: https://${cfg.upstream}\nDocs: ${location.origin}/\n\nThank you!`;
}
// Whether it is on the clipboard now.
export async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch { return false; }
}

function logo(key) {
  if (!LOGOS[key]) return null;
  const NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg');
  for (const [k, v] of [['viewBox', '0 0 24 24'], ['class', 'host-logo'], ['aria-hidden', 'true'], ['focusable', 'false']]) svg.setAttribute(k, v);
  for (const [fill, d] of LOGOS[key]) {
    const p = document.createElementNS(NS, 'path');
    p.setAttribute('fill', fill);
    p.setAttribute('d', d);
    svg.append(p);
  }
  return svg;
}
