/* The link between the read-mode site (site/site.js) and the editor (editor.js) on the editor's
   page. The editor fills in its side when it starts; the viewers' site page has no editor. */
let markReady;
export const bridge = {
  ready: new Promise(r => { markReady = r; }),   // the editor has read the working copy
  markReady: () => markReady(),
  openPath: null,     // (repo path) -> whether a document was opened
  activePath: null,   // () -> the open document's repo path, or null
  theme: null,        // { get, set }: 'auto', 'light' or 'dark'
  flush: null,        // async () -> what is typed is saved
  hold: null,         // (on) -> nothing can be typed in the editor: another branch is being opened
  taken: null,        // async () -> the editor has what is open now
  unsent: null,       // () -> what to say when a comment there is written and not sent, which is shown; or ''
  unsaved: null,      // async () -> how many changes are in this browser only, after trying to send them
  publish: null,      // (ask) -> the publish window, over whichever of the two is shown; `ask`: at whom to ask for a review
  guest: false,       // somebody else's draft is open to write in (set by the site)
  view: null,         // () -> the editor shows the view that goes with that
  showSite: null,     // (repo path | null) -> back to the site (set by the site)
  edit: null,         // async (repo path) -> that page in the editor (set by the site)
  refresh: null,      // () -> the site shows what is there now (set by the site)
  talk: null,         // async (repo path) -> that page to read, with its comments beside it (set by the site)
  reviews: null,      // (how many drafts wait for you) -> the site's and the editor's Reviews button (set by the site)
  openWork: null,     // async (branch) -> that draft, to write in it (set by the site)
  home: null,         // async () -> your own work is open again, after another branch (set by the site)
  go: null,           // async (address) -> that page of the site (set by the site)
  opened: null,       // (what the server says is open: status.on, its commit) -> the site follows (set by the site)
};
