/* The standalone app's stand-in for ../web/editor/git.js: no version control (the Publish button,
   upstream banner and event stream stay hidden). Version history comes from the browser's snapshots. */
export function onServerEvent() {}
export function startGit() {}
export function publish() {}
export function discardPage() {}
export function allChanges() {}
export const published = async path => ({ path, from: null, since: null, text: null });
export const isChanged = () => false;
export const helping = () => null;
export const canAsk = () => false;
