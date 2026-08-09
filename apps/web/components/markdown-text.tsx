'use client';

import { renderMarkdown } from '@/lib/render-markdown';

// Render a stored text body (comment / note) as HTML so inline references drop in via the @-typeahead
// — Markdown links to issues/docs, [[wiki]] doc links, bare URLs — render clickable instead of as raw
// text. renderMarkdown escapes HTML first, so this is safe for user-authored comment text.
export function MarkdownText({ content, className }: { content: string; className?: string }) {
  return <div className={className} dangerouslySetInnerHTML={{ __html: renderMarkdown(content || '') }} />;
}
