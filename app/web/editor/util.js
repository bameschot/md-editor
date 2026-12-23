// Ported from md-editor/md-editor.html (the reference, never edited). See app/web/editor/README.md.
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = s => String(s).replace(/[&<>"']/g, c => ESC_MAP[c]);
