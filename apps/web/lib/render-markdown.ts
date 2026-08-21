/**
 * Simple, dependency-free Markdown → HTML renderer for read/preview surfaces.
 *
 * Shared by the docs page editor and the Builder Spec tab so both render specs identically —
 * and so DocAnnotationLayer (which anchors span highlights against the rendered HTML) sees the
 * same markup in both places. Escapes HTML first, then applies a fixed set of block/inline rules
 * (incl. [[wiki-link]] spec cross-links resolved client-side by the editor).
 */
export function renderMarkdown(text: string): string {
  let html = (text || '')
    // Escape HTML
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');

  // Reflow run-together spec items (atlas): some drafts jam multiple identified items onto one line
  // ("G-1: … G-2: … G-3: …") which then render as a run-on paragraph. Break before a bold identifier
  // (**FR-2**) OR an "ID-N:" item start that appears MID-line, so each item lands on its own line.
  // References like "(verifies FR-1)" have no trailing colon and aren't bold, so they're untouched.
  html = html.replace(
    /(\S)[ \t]+(\*\*(?:G|NG|FR|NFR|AC)-\d+\*\*|(?:G|NG|FR|NFR|AC)-\d+[ \t]*:)/g,
    '$1\n$2',
  );

  // Code blocks (```)
  html = html.replace(/```(\w*)\n([\s\S]*?)```/g, (_match, _lang, code) => {
    return `<pre class="bg-muted rounded-md p-4 overflow-x-auto my-4 text-sm"><code>${code.trim()}</code></pre>`;
  });

  // Headings
  html = html.replace(/^### (.+)$/gm, '<h3 class="text-lg font-semibold mt-6 mb-2">$1</h3>');
  html = html.replace(/^## (.+)$/gm, '<h2 class="text-xl font-semibold mt-8 mb-3">$1</h2>');
  html = html.replace(/^# (.+)$/gm, '<h1 class="text-2xl font-bold mt-8 mb-4">$1</h1>');

  // Bold and italic
  html = html.replace(/\*\*\*(.+?)\*\*\*/g, '<strong><em>$1</em></strong>');
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/\*(.+?)\*/g, '<em>$1</em>');

  // Inline code
  html = html.replace(/`([^`]+)`/g, '<code class="bg-muted px-1.5 py-0.5 rounded text-sm font-mono">$1</code>');

  // Wiki-style spec cross-links: [[Title]] (or [[Title|alias]]) → a placeholder anchor whose
  // href is resolved (title → doc id) by a client effect in DocumentEditor. Unresolved titles
  // stay as plain (non-clickable) text there.
  html = html.replace(/\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g, (_m, title, alias) => {
    const display = (alias || title).trim();
    const key = title.trim().replace(/"/g, '&quot;');
    return `<a class="text-primary underline" data-spec-link="${key}">${display}</a>`;
  });

  // Images (before links so ![alt](url) isn't consumed by the link rule)
  html = html.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, '<img src="$2" alt="$1" class="max-w-full rounded-md my-4" />');

  // Links
  html = html.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" class="text-primary underline">$1</a>');

  // Autolink bare references so a spec that mentions another spec is clickable even when it's
  // pasted as a raw URL/path rather than a [text](url) link. Matches full http(s) URLs and
  // internal /owner/repo/docs|issues/<id> paths. The leading (^|[\s(]) boundary means URLs
  // already inside an href="…" (preceded by a quote) or link text are never re-wrapped.
  html = html.replace(
    /(^|[\s(])((?:https?:\/\/[^\s<)]+)|(?:\/[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+\/(?:docs|issues)\/[A-Za-z0-9-]+))/g,
    (_m, pre, url) => `${pre}<a href="${url}" class="text-primary underline">${url}</a>`,
  );

  // Unordered lists
  html = html.replace(/^- (.+)$/gm, '<li class="ml-4 list-disc">$1</li>');
  html = html.replace(/(<li class="ml-4 list-disc">[\s\S]*?<\/li>)/g, '<ul class="my-2 space-y-1">$1</ul>');
  // Clean up nested ul tags
  html = html.replace(/<\/ul>\s*<ul class="my-2 space-y-1">/g, '');

  // Ordered lists
  html = html.replace(/^\d+\. (.+)$/gm, '<li class="ml-4 list-decimal">$1</li>');
  html = html.replace(/(<li class="ml-4 list-decimal">[\s\S]*?<\/li>)/g, '<ol class="my-2 space-y-1">$1</ol>');
  html = html.replace(/<\/ol>\s*<ol class="my-2 space-y-1">/g, '');

  // Horizontal rules
  html = html.replace(/^---$/gm, '<hr class="my-6 border-border" />');

  // Blockquotes
  html = html.replace(/^> (.+)$/gm, '<blockquote class="border-l-4 border-border pl-4 my-4 text-muted-foreground italic">$1</blockquote>');

  // Paragraphs (lines not already wrapped)
  html = html.replace(/^(?!<[a-z])((?!^$).+)$/gm, '<p class="my-2 leading-relaxed">$1</p>');

  // Remove empty paragraphs
  html = html.replace(/<p class="my-2 leading-relaxed"><\/p>/g, '');

  // Spec cross-references (atlas): give each item DEFINITION (a bold identifier like **FR-12**) an
  // anchor id, then turn plain references (e.g. "verifies FR-12") into in-page links to it — so a
  // reader can jump straight to the requirement/goal/AC being named. Visible text is unchanged.
  // 1) anchor the definitions (the bold identifiers the renderer already produced).
  html = html.replace(
    /<strong>(G|NG|FR|NFR|AC)-(\d+)<\/strong>/g,
    (_m, kind, n) => `<strong id="${kind.toLowerCase()}-${n}">${kind}-${n}</strong>`,
  );
  // 2) linkify plain references — the leading [^">\w-] boundary skips attribute values (id="fr-1"),
  //    a definition's own text (>FR-1<), and mid-word hits, so we never double-wrap or link the anchor.
  html = html.replace(
    /(^|[^">\w-])((?:G|NG|FR|NFR|AC)-\d+)\b/g,
    (_m, pre, ref) => `${pre}<a href="#${ref.toLowerCase()}" class="text-primary underline">${ref}</a>`,
  );

  return html;
}
