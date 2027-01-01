/* The standalone app's stand-in for ../web/editor/git.js: no version control (the Publish button,
   upstream banner and event stream stay hidden). Version history comes from the browser's snapshots. */
export function onServerEvent() {}
export function startGit() {}
export function publish() {}
export function discardPage() {}
export const isChanged = () => false;
