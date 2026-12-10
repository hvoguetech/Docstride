/**
 * Lightweight, dependency-free markdown → HTML string renderer.
 *
 * Extracted from the issues detail page so Notes (atlas #173) render through the
 * exact same path instead of forking a second renderer. Returns an HTML string
 * intended for `dangerouslySetInnerHTML` inside a `.prose` container. Input is
 * HTML-escaped first, so the output is safe for the trusted-ish authored content
 * we store (issue/note bodies).
 *
 * Pass `{ mentions: true }` to highlight `@username` handles (the #149/#154
 * mention syntax) as styled spans. Issues keep it off to preserve their existing
 * output; Notes turn it on.
 */

// @handle: mirrors the backend parser (services/mentions.py) — a handle is not
// preceded by a word char or '@' (so emails like a@b.com don't match); starts
// alphanumeric, then [A-Za-z0-9._-], max 39 chars total. We capture the leading
// boundary char in group 1 instead of a lookbehind so the regex parses on every
// browser (Safari only gained lookbehind in 16.4).
const MENTION_RE = /(^|[^\w@])@([A-Za-z0-9][A-Za-z0-9._-]{0,38})/g;

const LINK_RE = /\[([^\]\n]+)\]\(([^)\s]+)\)/g;
const SAFE_URL = /^(\/(?!\/)|#|https?:\/\/|mailto:)/i;

export function renderMarkdown(text: string, opts?: { mentions?: boolean }): string {
  let html = text ?? '';

  // Escape HTML entities
  html = html.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  // Links [text](url) — issue and doc references from the @-menu, and links people write. Only relative
  // paths, #anchors, http(s) and mailto become links; anything else stays as written.
  html = html.replace(LINK_RE, (whole, label: string, url: string) =>
    SAFE_URL.test(url)
      ? `<a href="${url.replace(/"/g, '&quot;')}" class="text-primary underline underline-offset-2 hover:opacity-80"${/^https?:/i.test(url) ? ' target="_blank" rel="noopener noreferrer"' : ''}>${label}</a>`
      : whole);

  // Headers
  html = html.replace(/^### (.+)$/gm, '<h3 class="text-base font-semibold mt-4 mb-2">$1</h3>');
  html = html.replace(/^## (.+)$/gm, '<h2 class="text-lg font-semibold mt-4 mb-2">$1</h2>');
  html = html.replace(/^# (.+)$/gm, '<h1 class="text-xl font-bold mt-4 mb-2">$1</h1>');

  // Bold
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');

  // Italic
  html = html.replace(/\*(.+?)\*/g, '<em>$1</em>');

  // Inline code
  html = html.replace(/`([^`]+)`/g, '<code class="px-1.5 py-0.5 rounded bg-muted text-sm font-mono">$1</code>');

  // Task list items
  html = html.replace(/^- \[x\] (.+)$/gm, '<div class="flex items-center gap-2 my-1"><input type="checkbox" checked disabled class="rounded" /><span>$1</span></div>');
  html = html.replace(/^- \[ \] (.+)$/gm, '<div class="flex items-center gap-2 my-1"><input type="checkbox" disabled class="rounded" /><span>$1</span></div>');

  // Unordered list items
  html = html.replace(/^- (.+)$/gm, '<li class="ml-4 list-disc">$1</li>');

  // Ordered list items
  html = html.replace(/^(\d+)\. (.+)$/gm, '<li class="ml-4 list-decimal">$2</li>');

  // Paragraphs (double newlines)
  html = html.replace(/\n\n/g, '</p><p class="mb-3">');

  // Single newlines
  html = html.replace(/\n/g, '<br/>');

  // @mentions (opt-in) — highlight handles as styled chips. Applied last so the
  // preceding block replacements never split a handle.
  if (opts?.mentions) {
    html = html.replace(MENTION_RE, '$1<span class="font-medium text-primary">@$2</span>');
  }

  return `<p class="mb-3">${html}</p>`;
}
