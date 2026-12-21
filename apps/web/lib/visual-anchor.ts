/**
 * Anchors for comments on VISUAL parts of a document — the ```mockup / ```mermaid / ```datamodel /
 * ```excalidraw blocks and tables, which aren't lines of text a highlight can sit on.
 *
 * A comment's `anchor_text` is how every comment is located again later, and it's what an agent reads
 * (ros MCP `get_document_review`) to know what a comment is about. For a visual block it is:
 *
 *     [Mockup: Checkout] #9f3a12bc
 *     [Mockup: Checkout] #9f3a12bc › button "Pay now" @body:nth-of-type(1) > main:nth-of-type(1) > button:nth-of-type(2)
 *
 * — the kind and a readable label, a short hash of the block's source, and (for a point-and-comment on
 * a mockup) the element: what it is and its CSS path. The hash ties the comment to that exact version of
 * the block: when an agent rewrites the block the hash changes. The comment then stays with the block
 * that has the same kind and label (or the only block of its kind), marked as made on an earlier
 * version, so a reviewer can check the revision against it.
 */

export type VisualKind = 'mockup' | 'mermaid' | 'datamodel' | 'excalidraw' | 'table';

const KIND_LABEL: Record<VisualKind, string> = {
  mockup: 'Mockup', mermaid: 'Diagram', datamodel: 'Data model', excalidraw: 'Sketch', table: 'Table',
};

/** FNV-1a, 32-bit, as 8 hex chars. Not for security — just a short, stable fingerprint of a block. */
export function blockHash(source: string): string {
  let h = 0x811c9dc5;
  const s = source.replace(/\r\n/g, '\n').trim();
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h.toString(16).padStart(8, '0');
}

const clip = (s: string, n = 48) => {
  const t = s.replace(/\s+/g, ' ').trim();
  return t.length > n ? `${t.slice(0, n - 1)}…` : t;
};
const stripTags = (html: string) => html.replace(/<script[\s\S]*?<\/script>/gi, ' ').replace(/<style[\s\S]*?<\/style>/gi, ' ')
  .replace(/<[^>]+>/g, ' ').replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>');

/** A short human label for a block, from its source. Never empty. */
export function blockLabel(kind: VisualKind, source: string): string {
  const src = source || '';
  if (kind === 'mockup') {
    const pick = src.match(/<title[^>]*>([\s\S]*?)<\/title>/i)?.[1]
      ?? src.match(/<h[1-3][^>]*>([\s\S]*?)<\/h[1-3]>/i)?.[1]
      ?? src.match(/aria-label="([^"]+)"/i)?.[1];
    const text = clip(stripTags(pick ?? src));
    return text || 'screen';
  }
  if (kind === 'datamodel') {
    const models = Array.from(src.matchAll(/^\s*(?:model|enum)\s+(\w+)/gm)).map((m) => m[1]);
    return models.length ? clip(models.slice(0, 3).join(', ') + (models.length > 3 ? '…' : '')) : 'schema';
  }
  if (kind === 'excalidraw') {
    const texts = Array.from(src.matchAll(/"text"\s*:\s*"([^"]{1,60})"/g)).map((m) => m[1]);
    return texts.length ? clip(texts.slice(0, 2).join(' / ')) : 'sketch';
  }
  if (kind === 'mermaid') {
    const lines = src.split('\n').map((l) => l.trim()).filter((l) => l && !l.startsWith('%%'));
    const title = src.match(/^\s*title[:\s]+(.+)$/m)?.[1];
    if (title) return clip(title);
    // The diagram type, plus the first node/participant label we can see.
    const type = lines[0]?.split(/\s+/)[0] ?? 'diagram';
    const label = src.match(/\[([^\]]{2,40})\]|\(([^)]{2,40})\)|participant\s+(\S+)/);
    return clip(label ? `${type}: ${label[1] ?? label[2] ?? label[3]}` : type);
  }
  return 'table';
}

export function visualAnchor(kind: VisualKind, label: string, hash: string): string {
  return `[${KIND_LABEL[kind] ?? 'Block'}: ${label}] #${hash}`;
}

export function elementAnchor(blockAnchor: string, description: string, selector: string): string {
  return `${blockAnchor} › ${description} @${selector}`;
}

/** `head` is the bracketed part ("Mockup: Checkout") — what's left to find the block by once it changed. */
export interface ParsedVisualAnchor { hash: string; head: string; element?: { description: string; selector: string } }

const VISUAL_RE = /^\[([^\]\n]+)\] #([0-9a-f]{8})(?: › (.+?) @(\S[^\n]*))?$/;

/** The block hash (and element, for a point-and-comment) of a visual anchor; null for a text anchor. */
export function parseVisualAnchor(anchor: string | null | undefined): ParsedVisualAnchor | null {
  const m = (anchor ?? '').trim().match(VISUAL_RE);
  if (!m) return null;
  return m[3] && m[4] ? { head: m[1], hash: m[2], element: { description: m[3], selector: m[4] } } : { head: m[1], hash: m[2] };
}

/** Label for a table: its header cells. */
export function tableLabel(table: HTMLTableElement): string {
  // The header row: <thead>'s cells, else the table's first row (not every tbody's first row).
  const row = table.tHead?.rows[0] ?? table.rows[0];
  const head = Array.from(row?.cells ?? []).map((c) => (c.textContent ?? '').trim()).filter(Boolean);
  return clip(head.join(' | ')) || 'table';
}

/** What to show a person for a visual anchor: "Mockup: Checkout › button "Pay now"" (no hash, no path). */
export function describeVisualAnchor(anchor: string): string {
  const m = anchor.trim().match(/^\[([^\]\n]+)\] #[0-9a-f]{8}(?: › (.+?) @\S[^\n]*)?$/);
  if (!m) return anchor;
  return m[2] ? `${m[1]} › ${m[2]}` : m[1];
}

/** DOM event a mockup viewer fires (bubbling) to ask the reading surface to start point-and-comment
 *  on it — used by its full-size view, which covers the block's own comment bar. */
export const MOCKUP_POINT_EVENT = 'docstride:mockup-point';
