// Helpers that tie a comment to a "line" of the rendered document.
//
// A line here is a block the reader sees: a paragraph, list item, heading, callout or code block.
// The comment stores that block's plain text as its anchor (`anchor_text`), which is how every
// comment on a document is already located again later. Two jobs live here:
//
//   • picking the block under the pointer / selection, and reading its text (DOM side);
//   • painting a highlight over an anchor even when the text is split by inline formatting such as
//     bold or links (HTML-string side).

// ── DOM side ────────────────────────────────────────────────────────────────

const BLOCKS = 'h1,h2,h3,h4,h5,h6,p,li,pre,.doc-callout';
// Not commentable as a line: diagrams and visual blocks (they are widgets), and tables.
const SKIP = '.doc-mermaid,.doc-visual,[data-mermaid],[data-visual-block],table';

/** The plain text of a block, without the text of any list nested inside it, whitespace collapsed. */
export function blockText(el: Element): string {
  const clone = el.cloneNode(true) as Element;
  clone.querySelectorAll('ul,ol').forEach((n) => n.remove());
  return (clone.textContent ?? '').replace(/\s+/g, ' ').trim();
}

/** The block that `target` sits in, or null when it isn't in a commentable block of `root`. */
export function commentableBlock(target: Element | null, root: HTMLElement): HTMLElement | null {
  if (!target || !root.contains(target) || target.closest(SKIP)) return null;
  let el = target.closest(BLOCKS) as HTMLElement | null;
  // A paragraph inside a (loose) list item is part of that item.
  if (el?.tagName === 'P') {
    const li = el.parentElement?.closest('li') as HTMLElement | null;
    if (li && root.contains(li)) el = li;
  }
  if (!el || !root.contains(el) || blockText(el).length < 2) return null;
  return el;
}

/**
 * Where to put a comment box for `target`: straight after its block, or — for something that isn't
 * a block of its own (a table cell, say) — after the top-level element that contains it.
 */
export function boxAnchorFor(target: Element | null, root: HTMLElement): HTMLElement | null {
  if (!target || !root.contains(target) || target === root) return null;
  const block = commentableBlock(target, root);
  if (block) return block;
  let el: Element | null = target;
  // root > one wrapper per chunk of markdown > top-level elements
  while (el && el !== root && el.parentElement?.parentElement !== root) el = el.parentElement;
  return el && el !== root ? (el as HTMLElement) : null;
}

/** Height of a block's own text — for a list item with a nested list, only the part above that list. */
export function ownHeight(el: HTMLElement): number {
  const r = el.getBoundingClientRect();
  const nested = el.querySelector(':scope > ul, :scope > ol');
  return nested ? Math.max(0, nested.getBoundingClientRect().top - r.top) : r.height;
}

// ── HTML-string side ────────────────────────────────────────────────────────

const ENTITY = /^&(?:amp|lt|gt|quot|apos|#39|#x27|#\d+|#x[0-9a-fA-F]+);/;

function decodeEntity(e: string): string {
  switch (e) {
    case '&amp;': return '&';
    case '&lt;': return '<';
    case '&gt;': return '>';
    case '&quot;': return '"';
    case '&apos;': case '&#39;': case '&#x27;': return "'";
  }
  const n = e.startsWith('&#x') ? parseInt(e.slice(3, -1), 16) : parseInt(e.slice(2, -1), 10);
  try { return Number.isFinite(n) ? String.fromCodePoint(n) : e; } catch { return e; }
}

/**
 * Highlight `needle` (plain text) inside `html` even when inline tags split it — `<strong>Docs</strong>
 * like this` for the text "Docs like this". Every run of text the match covers is wrapped on its own
 * (`open` … `close`), so the markup stays well-nested. Returns null when the text isn't in the HTML.
 */
export function markAcrossTags(html: string, needle: string, open: string, close = '</mark>'): string | null {
  const want = needle.replace(/\s+/g, ' ').trim();
  if (!want) return null;

  // The visible text of the HTML, one entry per character, each remembering where it sits in the HTML.
  const chars: string[] = [];
  const starts: number[] = [];
  const ends: number[] = [];
  let i = 0;
  while (i < html.length) {
    if (html[i] === '<') {
      const j = html.indexOf('>', i);
      if (j < 0) break;
      i = j + 1;
      continue;
    }
    let text = html[i];
    let len = 1;
    if (text === '&') {
      const m = ENTITY.exec(html.slice(i, i + 12));
      if (m) { text = decodeEntity(m[0]); len = m[0].length; }
    }
    if (/^\s$/.test(text)) {
      if (chars[chars.length - 1] === ' ') { i += len; continue; }   // a run of whitespace is one space
      text = ' ';
    }
    for (let k = 0; k < text.length; k++) { chars.push(text[k]); starts.push(i); ends.push(i + len); }
    i += len;
  }

  const at = chars.join('').indexOf(want);
  if (at < 0) return null;

  // Group the matched characters into runs that are contiguous in the HTML (no tag in between).
  const runs: { s: number; e: number }[] = [];
  for (let k = at; k < at + want.length; k++) {
    const last = runs[runs.length - 1];
    if (last && (starts[k] === last.e || starts[k] === starts[k - 1])) last.e = ends[k];
    else runs.push({ s: starts[k], e: ends[k] });
  }

  let out = html;
  for (let r = runs.length - 1; r >= 0; r--) {
    const { s, e } = runs[r];
    if (!out.slice(s, e).trim()) continue;
    out = out.slice(0, s) + open + out.slice(s, e) + close + out.slice(e);
  }
  return out;
}
