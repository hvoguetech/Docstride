import MarkdownIt from 'markdown-it';
import taskLists from 'markdown-it-task-lists';
import { markdownBreaks } from './markdown-breaks';
import { BLOCK_KINDS } from '@/lib/editors/types';
import { blockHash, blockLabel, type VisualKind } from './visual-anchor';

// Keep editor and preview on the same parser. Raw HTML is text, never executable.
const md = new MarkdownIt({ html: false, linkify: true, breaks: false }).use(taskLists).use(markdownBreaks);
const calloutTypes: Record<string, string> = {
  note: 'note', info: 'info', information: 'info', tip: 'tip', hint: 'tip',
  success: 'success', check: 'success', ok: 'success', warning: 'warning',
  warn: 'warning', caution: 'warning', danger: 'danger', error: 'danger', important: 'danger',
};
md.core.ruler.after('inline', 'document-callouts', (state) => {
  const tokens = state.tokens;
  for (let i = 0; i < tokens.length; i++) {
    if (tokens[i].type !== 'blockquote_open' || tokens[i + 1]?.type !== 'paragraph_open') continue;
    const inline = tokens[i + 2];
    const match = inline?.content.match(/^\[!(\w+)\][ \t]*(?:\n)?/);
    if (!match) continue;
    if (match[1].toLowerCase() === 'details') {
      // Collapsible section: > [!DETAILS] / > Title / > / > body…  →  <details><summary>Title</summary>body</details>
      tokens[i].tag = 'details';
      tokens[i].attrSet('class', 'doc-details');
      let depth = 1;
      for (let j = i + 1; j < tokens.length; j++) {
        if (tokens[j].type === 'blockquote_open') depth++;
        if (tokens[j].type === 'blockquote_close' && --depth === 0) { tokens[j].tag = 'details'; break; }
      }
      tokens[i + 1].tag = 'summary';
      tokens[i + 3].tag = 'summary';
      inline.content = inline.content.slice(match[0].length) || 'Details';
      inline.children = [];
      state.md.inline.parse(inline.content, state.md, state.env, inline.children);
      continue;
    }
    tokens[i].tag = 'div';
    tokens[i].attrSet('class', 'doc-callout');
    tokens[i].attrSet('data-callout', calloutTypes[match[1].toLowerCase()] ?? 'note');
    let depth = 1;
    for (let j = i + 1; j < tokens.length; j++) {
      if (tokens[j].type === 'blockquote_open') depth++;
      if (tokens[j].type === 'blockquote_close' && --depth === 0) { tokens[j].tag = 'div'; break; }
    }
    inline.content = inline.content.slice(match[0].length);
    inline.children = [];
    state.md.inline.parse(inline.content, state.md, state.env, inline.children);
    if (!inline.content) { tokens[i + 1].hidden = true; tokens[i + 3].hidden = true; }
  }
});
const classes: Record<string, string> = {
  paragraph_open: 'my-2 leading-relaxed',
  bullet_list_open: 'my-2 ml-5 list-disc space-y-1',
  ordered_list_open: 'my-2 ml-5 list-decimal space-y-1',
  blockquote_open: 'border-l-4 border-border pl-4 my-4 text-muted-foreground italic',
  table_open: 'w-full border-collapse text-[13.5px]',
  th_open: 'border border-border bg-muted px-3 py-1.5 text-left font-semibold',
  td_open: 'border border-border px-3 py-1.5 align-top',
  link_open: 'text-primary underline',
};
for (const [rule, className] of Object.entries(classes)) {
  md.renderer.rules[rule] = (tokens, idx, options, env, self) => {
    const token = tokens[idx];
    if (token.tag !== 'div' && token.tag !== 'details' && token.tag !== 'summary') token.attrJoin('class', className);
    const rendered = self.renderToken(tokens, idx, options);
    return rule === 'table_open' ? `<div class="my-4 overflow-x-auto">${rendered}` : rendered;
  };
}
md.renderer.rules.table_close = () => '</table></div>\n';
md.renderer.rules.heading_open = (tokens, idx, options, env, self) => {
  const sizes: Record<string, string> = { h1: 'text-2xl font-bold mt-8 mb-4', h2: 'text-xl font-semibold mt-8 mb-3', h3: 'text-lg font-semibold mt-6 mb-2' };
  tokens[idx].attrSet('class', sizes[tokens[idx].tag] ?? 'text-base font-semibold mt-5 mb-2');
  return self.renderToken(tokens, idx, options);
};
md.renderer.rules.fence = (tokens, idx) => {
  const token = tokens[idx];
  const language = token.info.trim().split(/\s+/)[0].toLowerCase();
  const code = md.utils.escapeHtml(token.content);
  const pre = `<pre class="bg-muted rounded-md p-4 overflow-x-auto my-4 text-sm"><code${language ? ` class="language-${md.utils.escapeHtml(language)}"` : ''}>${code}</code></pre>`;
  // Visual blocks carry a fingerprint + label so a comment can be pinned to them (lib/visual-anchor).
  const stamp = (kind: VisualKind) => {
    const src = token.content.replace(/\n$/, '');
    return ` data-block-kind="${kind}" data-block-hash="${blockHash(src)}" data-block-label="${md.utils.escapeHtml(blockLabel(kind, src))}"`;
  };
  if (language === 'mermaid') return `<div class="doc-mermaid" data-mermaid${stamp('mermaid')}>${pre}</div>\n`;
  // Visual blocks (```datamodel / ```mockup / ```excalidraw): a placeholder the read surface hydrates
  // with the block's viewer (useVisualBlockHydration); the <pre> is the no-JS fallback.
  if ((BLOCK_KINDS as string[]).includes(language)) return `<div class="doc-visual" data-visual-block="${language}"${stamp(language as VisualKind)}>${pre}</div>\n`;
  return `${pre}\n`;
};
md.renderer.rules.code_inline = (tokens, idx) => `<code class="rounded bg-muted px-1 py-0.5 text-[0.9em]">${md.utils.escapeHtml(tokens[idx].content)}</code>`;
// Assign spec anchors to definition tokens only, leaving code and attributes alone.
md.renderer.rules.strong_open = (tokens, idx, options, env, self) => {
  const ref = tokens[idx + 1]?.content;
  if (/^(G|NG|FR|NFR|AC)-\d+$/.test(ref ?? '')) tokens[idx].attrSet('id', ref.toLowerCase());
  return self.renderToken(tokens, idx, options);
};
// @handle: mirrors the backend parser (services/mentions.py) — not after a word character or '@'.
const MENTION_RE = /(^|[^\w@])@([A-Za-z0-9][A-Za-z0-9._-]{0,38})/g;
md.renderer.rules.text = (tokens, idx, _options, env) => {
  let text = md.utils.escapeHtml(tokens[idx].content);
  if (env?.mentions) text = text.replace(MENTION_RE, '$1<span class="font-medium text-primary">@$2</span>');
  if (tokens[idx + 1]?.type === 'strong_open' && /^(G|NG|FR|NFR|AC)-\d+$/.test(tokens[idx + 2]?.content ?? '')) text = text.replace(/\s+$/, '\n');
  return text;
};
/** ``mentions``: highlight @username handles (issue comments and descriptions). */
export function renderMarkdown(text: string, opts?: { mentions?: boolean }): string {
  return md.render(text || '', { mentions: !!opts?.mentions });
}
