/* The standalone app's stand-in for ../web/editor/api.js: there is no server to call. */
export { api, config, session } from './backend.js';
export const domError = (name, msg) => new DOMException(msg || name, name);
export const httpError = (status, msg) => domError('NotSupportedError', msg || `No server (${status})`);
export async function call() { throw domError('NotSupportedError', 'There is no server in the standalone app'); }
export async function logoutNow() {}
export const sessions = {};
