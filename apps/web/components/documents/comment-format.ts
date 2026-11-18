// Markdown formatting helpers for the comment box's toolbar (Bold, Italic, Quote, …).
//
// Pure functions: given the textarea's text and selection, return the new text and the selection the
// caret should end up with. Keeping them free of the DOM makes them easy to test, and the composer
// just applies the result.

export type FormatKind = 'heading' | 'bold' | 'italic' | 'quote' | 'code' | 'link' | 'bullet' | 'numbered' | 'mention';

export interface TextEdit { value: string; selStart: number; selEnd: number }

type LinePrefixKind = 'heading' | 'quote' | 'bullet' | 'numbered';

const PREFIX: Record<LinePrefixKind, (n: number) => string> = {
  heading: () => '### ',
  quote: () => '> ',
  bullet: () => '- ',
  numbered: (n) => `${n + 1}. `,
};
// What counts as "this line already has the prefix", so pressing the button again takes it off.
const HAS_PREFIX: Record<LinePrefixKind, RegExp> = {
  heading: /^#{1,6}\s/,
  quote: /^>\s?/,
  bullet: /^[-*]\s/,
  numbered: /^\d+\.\s/,
};
const stripPrefix = (kind: LinePrefixKind, line: string) => line.replace(HAS_PREFIX[kind], '');
const hasPrefix = (kind: LinePrefixKind, line: string) => HAS_PREFIX[kind].test(line);

// Wrap the selection in `marker` (or take the marker off if it is already there). With nothing
// selected, drop in a placeholder and select it so typing replaces it.
function wrap(value: string, start: number, end: number, marker: string, placeholder: string): TextEdit {
  const m = marker.length;
  const selected = value.slice(start, end);
  if (selected) {
    if (value.slice(start - m, start) === marker && value.slice(end, end + m) === marker) {
      return { value: value.slice(0, start - m) + selected + value.slice(end + m), selStart: start - m, selEnd: end - m };
    }
    if (selected.length >= m * 2 && selected.startsWith(marker) && selected.endsWith(marker)) {
      const inner = selected.slice(m, selected.length - m);
      return { value: value.slice(0, start) + inner + value.slice(end), selStart: start, selEnd: start + inner.length };
    }
    return { value: value.slice(0, start) + marker + selected + marker + value.slice(end), selStart: start + m, selEnd: end + m };
  }
  return {
    value: value.slice(0, start) + marker + placeholder + marker + value.slice(end),
    selStart: start + m,
    selEnd: start + m + placeholder.length,
  };
}

// Add (or remove) a prefix on every non-empty line the selection touches.
function prefixLines(value: string, start: number, end: number, kind: LinePrefixKind): TextEdit {
  // A selection that ends right after a newline doesn't include the next line.
  const effEnd = end > start && value[end - 1] === '\n' ? end - 1 : end;
  const ls = value.lastIndexOf('\n', start - 1) + 1;
  const nl = value.indexOf('\n', effEnd);
  const le = nl === -1 ? value.length : nl;
  const lines = value.slice(ls, le).split('\n');
  let targets = lines.map((l, i) => (l.trim() ? i : -1)).filter((i) => i >= 0);
  if (!targets.length && lines.length === 1) targets = [0];   // caret on an empty line
  const allHave = targets.every((i) => hasPrefix(kind, lines[i]));
  let n = 0;
  const next = lines.map((l, i) => {
    if (!targets.includes(i)) return l;
    return allHave ? stripPrefix(kind, l) : PREFIX[kind](n++) + l;
  });
  const block = next.join('\n');
  const out = value.slice(0, ls) + block + value.slice(le);
  if (start === end) {
    const delta = targets.includes(0) ? next[0].length - lines[0].length : 0;
    const pos = Math.max(ls, start + delta);
    return { value: out, selStart: pos, selEnd: pos };
  }
  return { value: out, selStart: ls, selEnd: ls + block.length };
}

export function applyFormat(kind: FormatKind, value: string, start: number, end: number): TextEdit {
  if (start > end) [start, end] = [end, start];
  switch (kind) {
    case 'bold': return wrap(value, start, end, '**', 'bold text');
    case 'italic': return wrap(value, start, end, '_', 'italic text');
    case 'code': {
      const selected = value.slice(start, end);
      if (selected.includes('\n')) {
        // Several lines → a fenced block.
        const fenced = '```\n' + selected + '\n```';
        return { value: value.slice(0, start) + fenced + value.slice(end), selStart: start + 4, selEnd: start + 4 + selected.length };
      }
      return wrap(value, start, end, '`', 'code');
    }
    case 'link': {
      const selected = value.slice(start, end);
      const text = selected || 'link text';
      const out = value.slice(0, start) + `[${text}](url)` + value.slice(end);
      // Select the "url" so it can be pasted over; with no selection select the link text instead.
      return selected
        ? { value: out, selStart: start + text.length + 3, selEnd: start + text.length + 6 }
        : { value: out, selStart: start + 1, selEnd: start + 1 + text.length };
    }
    case 'mention': {
      const before = value.slice(0, end);
      const pad = before && !/\s$/.test(before) ? ' ' : '';
      const out = before + pad + '@' + value.slice(end);
      const pos = before.length + pad.length + 1;
      return { value: out, selStart: pos, selEnd: pos };
    }
    case 'heading':
    case 'quote':
    case 'bullet':
    case 'numbered':
      return prefixLines(value, start, end, kind);
  }
}
