'use client';

/**
 * <MarkdownWorkbench> — a Markdown file the way VS Code shows it: the source in a monospace editor
 * with line numbers and Markdown syntax colours (long lines wrap; the number sits on the line's
 * first row), and a live preview (GitHub-flavoured: tables, task lists, links), where Mermaid
 * diagrams, Prisma data models, HTML mockups and Excalidraw drawings are drawn with the app's own
 * visual editors (see markdown-visuals.tsx). Three views:
 *   source  — the editor only
 *   split   — editor left, preview right; the preview follows the editor's scroll
 *   preview — the rendered file only
 * Fills the height left below it in the window, so the editor and preview scroll on their own.
 */

import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { cn } from '@/lib/utils';
import { ARTIFACT_EDITORS_ENABLED } from '@/lib/editors/feature-flag';
import { VisualBlock, fenceBareVisuals, visualKindOf } from '@/components/editors/markdown-visuals';

export type MarkdownView = 'source' | 'split' | 'preview';

/** Each newline is a line break (as the spec reader shows it), not a space. Code is untouched. */
function remarkLineBreaks() {
  return (tree: any) => {
    const walk = (node: any) => {
      if (!Array.isArray(node.children)) return;
      const out: any[] = [];
      for (const child of node.children) {
        if (child.type === 'text' && typeof child.value === 'string' && child.value.includes('\n')) {
          child.value.split('\n').forEach((part: string, i: number) => {
            if (i > 0) out.push({ type: 'break' });
            if (part) out.push({ type: 'text', value: part });
          });
        } else {
          walk(child);
          out.push(child);
        }
      }
      node.children = out;
    };
    walk(tree);
  };
}

const previewComponents = {
  // Code fences that hold a diagram, data model, mockup or drawing → that editor's viewer.
  pre({ node: _node, children, ...rest }: any) {
    const child: any = Array.isArray(children) ? children[0] : children;
    const lang = (String(child?.props?.className || '').match(/\blanguage-([\w-]+)/) || [])[1] || '';
    const raw = child?.props?.children;
    const code = (Array.isArray(raw) ? raw.join('') : String(raw ?? '')).replace(/\n$/, '');
    const kind = ARTIFACT_EDITORS_ENABLED ? visualKindOf(lang, code) : null;
    if (kind) return <VisualBlock kind={kind} code={code} />;
    return <pre {...rest}>{children}</pre>;
  },
  // Links open in a new tab so the editor stays put.
  a({ node: _node, ...props }: any) {
    return <a {...props} target="_blank" rel="noopener noreferrer" />;
  },
};

/** The rendered Markdown (also used on its own for a read-only file). */
export function MarkdownPreview({ source, className }: { source: string; className?: string }) {
  return (
    <div className={cn('rte-doc text-sm leading-relaxed', className)}>
      {source.trim() ? (
        <ReactMarkdown remarkPlugins={[remarkGfm, remarkLineBreaks]} components={previewComponents}>
          {ARTIFACT_EDITORS_ENABLED ? fenceBareVisuals(source) : source}
        </ReactMarkdown>
      ) : (
        <p className="text-muted-foreground">Nothing to preview yet.</p>
      )}
    </div>
  );
}

// ── Markdown syntax colours for the source (a light, line-based tokenizer, like VS Code's) ─────
const TONE = {
  heading: 'font-semibold text-sky-700 dark:text-sky-400',
  marker: 'text-sky-700 dark:text-sky-400',
  bold: 'font-semibold text-foreground',
  italic: 'italic',
  code: 'text-amber-700 dark:text-amber-300',
  fence: 'text-muted-foreground',
  lang: 'text-violet-700 dark:text-violet-300',
  linkText: 'text-sky-700 dark:text-sky-400',
  linkUrl: 'text-muted-foreground underline',
  list: 'text-primary',
  quote: 'text-emerald-700 dark:text-emerald-400',
  pipe: 'text-muted-foreground',
};
type Seg = { t: string; c?: string };

function inlineSegs(text: string, base?: string): Seg[] {
  const out: Seg[] = [];
  const re = /(`[^`]+`)|(\[[^\]]*\]\([^)]*\))|(\*\*[^*]+\*\*|__[^_]+__)|(\*[^*\s][^*]*\*|\b_[^_\s][^_]*_\b)|(\|)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push({ t: text.slice(last, m.index), c: base });
    if (m[1]) out.push({ t: m[1], c: TONE.code });
    else if (m[2]) {
      const mid = m[2].indexOf('](');
      out.push({ t: m[2].slice(0, mid + 1), c: TONE.linkText }, { t: m[2].slice(mid + 1), c: TONE.linkUrl });
    } else if (m[3]) out.push({ t: m[3], c: cn(base, TONE.bold) });
    else if (m[4]) out.push({ t: m[4], c: cn(base, TONE.italic) });
    else if (m[5]) out.push({ t: m[5], c: TONE.pipe });
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push({ t: text.slice(last), c: base });
  return out;
}

/** One list of coloured pieces per line; tracks ``` / ~~~ fences across lines. */
function highlightLines(lines: string[]): Seg[][] {
  let fence: string | null = null;
  return lines.map((line) => {
    const f = line.match(/^(\s*)(`{3,}|~{3,})(.*)$/);
    if (fence) {
      if (f && f[2][0] === fence[0] && f[2].length >= fence.length && !f[3].trim()) {
        fence = null;
        return [{ t: line, c: TONE.fence }];
      }
      return [{ t: line, c: TONE.code }];
    }
    if (f) {
      fence = f[2];
      return [{ t: f[1] + f[2], c: TONE.fence }, { t: f[3], c: TONE.lang }];
    }
    const h = line.match(/^(\s{0,3}#{1,6})(\s.*)?$/);
    if (h) return [{ t: h[1], c: TONE.marker }, ...inlineSegs(h[2] || '', TONE.heading)];
    if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) return [{ t: line, c: TONE.fence }];
    const q = line.match(/^(\s*>+)(.*)$/);
    if (q) return [{ t: q[1], c: TONE.quote }, ...inlineSegs(q[2], TONE.quote)];
    const l = line.match(/^(\s*)([-*+]|\d+[.)])(\s+)(\[[ xX]\]\s)?(.*)$/);
    if (l) {
      return [{ t: l[1] }, { t: l[2], c: TONE.list }, { t: l[3] }, ...(l[4] ? [{ t: l[4], c: TONE.list }] : []), ...inlineSegs(l[5])];
    }
    return inlineSegs(line);
  });
}

const renderSegs = (segs: Seg[]): ReactNode =>
  segs.length === 0 || segs.every((x) => !x.t)
    ? '\u200b'
    : segs.map((x, i) => (x.c ? <span key={i} className={x.c}>{x.t}</span> : x.t));

/** Monospace source editor with line numbers that stay aligned when long lines wrap. The text is
 *  drawn by a coloured layer behind a transparent textarea (which keeps the caret, selection,
 *  undo and typing); the layer doubles as the measure of each line's wrapped height. */
function SourceEditor({
  value,
  onChange,
  readOnly,
  onScrollRatio,
}: {
  value: string;
  onChange: (v: string) => void;
  readOnly: boolean;
  onScrollRatio?: (ratio: number) => void;
}) {
  const ta = useRef<HTMLTextAreaElement>(null);
  const gutter = useRef<HTMLDivElement>(null);
  const mirror = useRef<HTMLDivElement>(null);
  const lines = useMemo(() => value.split('\n'), [value]);
  const coloured = useMemo(() => highlightLines(lines), [lines]);
  const [heights, setHeights] = useState<number[]>([]);
  // The caret's line (its number is drawn brighter, like an editor's current line).
  const [caretLine, setCaretLine] = useState(-1);
  const trackCaret = (el: HTMLTextAreaElement) => setCaretLine(el.value.slice(0, el.selectionStart).split('\n').length - 1);
  // Tab indents inside the editor; Esc then Tab leaves it (so the keyboard is never trapped — WCAG 2.1.2).
  const tabLeaves = useRef(false);
  const hintId = useId();

  // Measure how many rows each line wraps to, from a hidden copy laid out at the editor's width.
  const measure = useCallback(() => {
    const t = ta.current;
    const m = mirror.current;
    if (!t || !m) return;
    m.style.width = `${t.clientWidth}px`;
    setHeights(Array.from(m.children).map((c) => (c as HTMLElement).offsetHeight));
  }, []);
  useLayoutEffect(measure, [lines, measure]);
  useEffect(() => {
    const t = ta.current;
    if (!t || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => measure());
    ro.observe(t);
    return () => ro.disconnect();
  }, [measure]);

  const onScroll = (e: React.UIEvent<HTMLTextAreaElement>) => {
    const el = e.currentTarget;
    if (gutter.current) gutter.current.scrollTop = el.scrollTop;
    if (mirror.current) mirror.current.style.transform = `translateY(${-el.scrollTop}px)`;
    const max = el.scrollHeight - el.clientHeight;
    onScrollRatio?.(max > 0 ? el.scrollTop / max : 0);
  };

  // Tab indents (two spaces) instead of leaving the editor; execCommand keeps undo working.
  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Escape') { tabLeaves.current = true; return; }
    if (e.key === 'Tab' && tabLeaves.current) { tabLeaves.current = false; return; }
    tabLeaves.current = false;
    if (e.key === 'Tab' && !e.shiftKey && !readOnly) {
      e.preventDefault();
      if (!document.execCommand('insertText', false, '  ')) {
        const el = e.currentTarget;
        const { selectionStart: s, selectionEnd: end } = el;
        onChange(value.slice(0, s) + '  ' + value.slice(end));
        requestAnimationFrame(() => { el.selectionStart = el.selectionEnd = s + 2; });
      }
    }
  };

  const text = 'font-mono text-[13px] leading-5';
  return (
    // A 1px ring in the focus colour marks the editor while it has focus (WCAG 2.4.7).
    <div className="relative flex h-full min-h-0 overflow-hidden focus-within:shadow-[inset_0_0_0_1px_hsl(var(--ring))]">
      <div
        ref={gutter}
        aria-hidden
        className={cn('w-12 shrink-0 select-none overflow-hidden py-3 pr-3 text-right text-muted-foreground', text)}
      >
        {lines.map((_, i) => (
          <div key={i} style={{ height: heights[i] || 20 }} className={i === caretLine ? 'text-foreground' : undefined}>{i + 1}</div>
        ))}
        <div className="h-[50vh]" />
      </div>
      {/* The coloured text, under the textarea (same font, padding, width and wrapping). */}
      <div aria-hidden className="pointer-events-none absolute inset-y-0 left-12 right-0 overflow-hidden">
        <div
          ref={mirror}
          className={cn('whitespace-pre-wrap break-words py-3 pl-1 pr-4 text-foreground [tab-size:2]', text)}
        >
          {coloured.map((segs, i) => <div key={i}>{renderSegs(segs)}</div>)}
        </div>
      </div>
      <textarea
        ref={ta}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onScroll={onScroll}
        onKeyDown={onKeyDown}
        onSelect={(e) => trackCaret(e.currentTarget)}
        onFocus={(e) => trackCaret(e.currentTarget)}
        onBlur={() => setCaretLine(-1)}
        readOnly={readOnly}
        spellCheck={false}
        aria-label="Markdown source"
        aria-describedby={hintId}
        className={cn(
          'relative h-full min-h-0 flex-1 resize-none overflow-auto whitespace-pre-wrap break-words bg-transparent py-3 pl-1 pr-4 text-transparent caret-[hsl(var(--foreground))] outline-none selection:bg-primary/25 [tab-size:2]',
          text,
        )}
      />
      <p id={hintId} className="sr-only">
        {readOnly ? 'Read-only.' : 'Tab inserts two spaces. Press Escape, then Tab, to move out of the editor.'}
      </p>
    </div>
  );
}

export function MarkdownWorkbench({
  value,
  onChange,
  readOnly = false,
  view,
  className,
}: {
  value: string;
  onChange: (v: string) => void;
  readOnly?: boolean;
  view: MarkdownView;
  className?: string;
}) {
  // Fill from where this starts down to the bottom of its scrolling pane (or the window), and
  // refit whenever that pane or the window changes size (tabs appearing, window resized).
  const root = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState<number | null>(null);
  useLayoutEffect(() => {
    const el = root.current;
    if (!el) return;
    let pane: HTMLElement | null = el.parentElement;
    while (pane && !/(auto|scroll)/.test(getComputedStyle(pane).overflowY)) pane = pane.parentElement;
    const fit = () => {
      const bottom = Math.min(window.innerHeight, pane ? pane.getBoundingClientRect().bottom : window.innerHeight);
      setHeight(Math.max(320, Math.floor(bottom - el.getBoundingClientRect().top)));
    };
    fit();
    window.addEventListener('resize', fit);
    const ro = pane && typeof ResizeObserver !== 'undefined' ? new ResizeObserver(fit) : null;
    if (ro && pane) ro.observe(pane);
    return () => {
      window.removeEventListener('resize', fit);
      ro?.disconnect();
    };
  }, [view]);

  const preview = useRef<HTMLDivElement>(null);
  const followScroll = (ratio: number) => {
    const p = preview.current;
    if (p) p.scrollTop = ratio * (p.scrollHeight - p.clientHeight);
  };

  return (
    <div ref={root} className={cn('flex min-h-0', className)} style={height ? { height } : undefined}>
      {view !== 'preview' && (
        <div className={cn('min-w-0 bg-muted/60', view === 'split' ? 'w-1/2 border-r' : 'flex-1')}>
          <SourceEditor value={value} onChange={onChange} readOnly={readOnly} onScrollRatio={view === 'split' ? followScroll : undefined} />
        </div>
      )}
      {view !== 'source' && (
        <div
          ref={preview}
          role="region"
          aria-label="Preview"
          // Focusable so keyboard users can scroll it (it holds no controls of its own).
          tabIndex={0}
          className={cn('min-w-0 overflow-y-auto px-8 py-6 outline-none focus-visible:shadow-[inset_0_0_0_1px_hsl(var(--ring))]', view === 'split' ? 'w-1/2' : 'flex-1')}
        >
          {/* Full width in every view, like the source. */}
          <MarkdownPreview source={value} />
        </div>
      )}
    </div>
  );
}
