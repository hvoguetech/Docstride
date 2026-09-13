import type MarkdownIt from 'markdown-it';
const configured = new WeakSet<MarkdownIt>();

// GFM table cells express a line break as <br>. Recognize that single harmless
// construct with html:false; enabling arbitrary HTML would change literal examples.
export function markdownBreaks(md: MarkdownIt) {
  if (configured.has(md)) return;
  configured.add(md);
  md.inline.ruler.before('html_inline', 'document_line_break', (state, silent) => {
    const match = /^<br\s*\/?\s*>/i.exec(state.src.slice(state.pos));
    if (!match) return false;
    if (!silent) state.push('hardbreak', 'br', 0);
    state.pos += match[0].length;
    return true;
  });
}
