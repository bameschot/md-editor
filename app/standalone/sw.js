/* The standalone app's service worker. It makes the app installable and lets it start offline: every
   file of the app is cached when it installs, and each request goes to the network first (`no-cache`:
   GitHub Pages sends max-age=600, which would otherwise start an installed app on the previous version
   for up to ten minutes after an update), falling back to the cache without a connection.
   It never touches requests to other sites, and never caches anything but the app's own files.
   tools/build_standalone.py fills in VERSION (a hash of the files) and ASSETS. */

const VERSION = 'dev';
const ASSETS = ['./', './index.html'];
const CACHE = 'docs-editor-app-' + VERSION;

self.addEventListener('install', event => {
  self.skipWaiting();
  event.waitUntil(caches.open(CACHE).then(c => c.addAll(ASSETS.map(a => new Request(a, { cache: 'no-cache' })))));
});

self.addEventListener('activate', event => {
  event.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k.startsWith('docs-editor-app-') && k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

const own = new Set(ASSETS.map(a => new URL(a, self.location).href));

self.addEventListener('fetch', event => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;            // other sites: never intercepted
  const key = url.origin + url.pathname;
  const isPage = req.mode === 'navigate';
  if (!own.has(key) && !isPage) return;                        // not one of the app's files
  event.respondWith(
    fetch(req, { cache: 'no-cache' })
      .then(res => {
        if (res && res.ok && own.has(key)) { const copy = res.clone(); caches.open(CACHE).then(c => c.put(key, copy)); }
        return res;
      })
      .catch(() => caches.open(CACHE).then(c => c.match(key).then(r => r || (isPage ? c.match(new URL('./', self.location).href) : undefined))))
      .then(r => r || Response.error())
  );
});
