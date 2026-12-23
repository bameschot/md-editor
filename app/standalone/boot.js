/* Installability, kept apart from the app's modules so nothing in the app can stop it (as in
   md-editor's inline script, which this page's Content-Security-Policy does not allow): register the
   service worker at once, keep the browser's install prompt, and record start-up errors for
   ⋯ → Install status. */
window.mdBoot = { errors: [], sw: 'not supported', installPrompt: null, promptSeen: false };
addEventListener('error', function (e) { mdBoot.errors.push(String(e.message || e.error || 'Unknown error')); });
addEventListener('unhandledrejection', function (e) { mdBoot.errors.push('Unhandled promise: ' + String((e.reason && e.reason.message) || e.reason)); });
addEventListener('beforeinstallprompt', function (e) { e.preventDefault(); mdBoot.installPrompt = e; mdBoot.promptSeen = true; });
addEventListener('appinstalled', function () { mdBoot.installPrompt = null; });
if (!('serviceWorker' in navigator)) mdBoot.sw = 'not supported by this browser';
else if (!/^https?:$/.test(location.protocol)) mdBoot.sw = 'not available when opened as a file';
else {
  mdBoot.sw = 'registering';
  navigator.serviceWorker.register('sw.js').then(function () { mdBoot.sw = 'registered'; },
    function (err) { mdBoot.sw = 'failed: ' + (err && err.message || err); mdBoot.errors.push('Service worker: ' + (err && err.message || err)); });
}
