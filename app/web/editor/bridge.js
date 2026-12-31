/* The link between the read-mode site (site/site.js) and the editor (editor.js) on the editor's
   page. The editor fills in its side when it starts; the viewers' site page has no editor. */
let markReady;
// The Visual view (visual.js) is being built and not offered yet. An address with ?visual turns it on in
// this browser, ?visual=off turns it off again.
function visualOn() {
  try {
    const q = new URLSearchParams(location.search).get('visual');
    if (q === 'off') localStorage.removeItem('md-editor:visual'); else if (q !== null) localStorage.setItem('md-editor:visual', '1');
    return localStorage.getItem('md-editor:visual') === '1';
  } catch { return false; }
}
export const bridge = {
  visual: visualOn(),
  ready: new Promise(r => { markReady = r; }),   // the editor has read the working copy
  markReady: () => markReady(),
  openPath: null,     // (repo path) -> whether a document was opened
  activePath: null,   // () -> the open document's repo path, or null
  flush: null,        // async () -> what is typed is saved
  showSite: null,     // (repo path | null) -> back to the site (set by the site)
};
