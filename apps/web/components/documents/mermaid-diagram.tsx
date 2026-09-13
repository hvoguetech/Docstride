'use client';

/**
 * MermaidDiagram — renders a ```mermaid source string to an SVG, with loading / error / empty states.
 * Shared by the editor's Mermaid node view and the popup editor's live preview (the read/preview
 * surface hydrates its own placeholders with the same `renderMermaid` helper — see
 * `use-mermaid-hydration.ts`). Recolours itself when the app toggles light/dark.
 */

import { useEffect, useRef, useState } from 'react';
import { cn } from '@/lib/utils';
import { renderMermaid } from '@/lib/mermaid';

// Track the app's light/dark mode (next-themes toggles `.dark` on <html>). A MutationObserver rather
// than next-themes' useTheme so this works even outside a ThemeProvider and with the accent-palette
// layer — it only cares whether the `.dark` class is present.
export function useIsDark(): boolean {
  const [dark, setDark] = useState(false);
  useEffect(() => {
    const el = document.documentElement;
    const read = () => setDark(el.classList.contains('dark'));
    read();
    const obs = new MutationObserver(read);
    obs.observe(el, { attributes: true, attributeFilter: ['class'] });
    return () => obs.disconnect();
  }, []);
  return dark;
}

type RenderState =
  | { status: 'loading' }
  | { status: 'empty' }
  | { status: 'ok'; svg: string }
  | { status: 'error'; error: string };

export function MermaidDiagram({
  source,
  className,
  onEmptyClick,
}: {
  source: string;
  className?: string;
  /** When set and the diagram is empty, the placeholder becomes a button (used in the editor). */
  onEmptyClick?: () => void;
}) {
  const dark = useIsDark();
  const [state, setState] = useState<RenderState>({ status: 'loading' });
  // Keep the last good SVG on screen while a new render runs, so editing/theme-toggling doesn't flash
  // an empty frame between renders.
  const lastSvg = useRef<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const text = (source || '').trim();
    if (!text) {
      lastSvg.current = null;
      setState({ status: 'empty' });
      return;
    }
    if (!lastSvg.current) setState({ status: 'loading' });
    renderMermaid(text, { dark }).then((res) => {
      if (cancelled) return;
      if (res.ok) {
        lastSvg.current = res.svg;
        setState({ status: 'ok', svg: res.svg });
      } else {
        setState({ status: 'error', error: res.error });
      }
    });
    return () => { cancelled = true; };
  }, [source, dark]);

  if (state.status === 'empty') {
    const content = (
      <span className="doc-mermaid-empty-text">Empty diagram{onEmptyClick ? ' — click to edit' : ''}</span>
    );
    return onEmptyClick ? (
      <button type="button" className={cn('doc-mermaid-render doc-mermaid-empty', className)} onClick={onEmptyClick}>
        {content}
      </button>
    ) : (
      <div className={cn('doc-mermaid-render doc-mermaid-empty', className)}>{content}</div>
    );
  }

  // Error — but if we have a previously-good render, keep showing it with an unobtrusive error note
  // rather than yanking the picture away on a transient mid-typing syntax error.
  if (state.status === 'error') {
    if (lastSvg.current) {
      return (
        <div className={cn('doc-mermaid-render', className)}>
          <div className="doc-mermaid-svg" dangerouslySetInnerHTML={{ __html: lastSvg.current }} />
          <div className="doc-mermaid-errnote">Syntax error: {state.error}</div>
        </div>
      );
    }
    return (
      <div className={cn('doc-mermaid-render doc-mermaid-error', className)}>
        <div className="doc-mermaid-error-title">Can&apos;t render this diagram</div>
        <div className="doc-mermaid-error-msg">{state.error}</div>
      </div>
    );
  }

  if (state.status === 'ok') {
    return (
      <div className={cn('doc-mermaid-render', className)}>
        <div className="doc-mermaid-svg" dangerouslySetInnerHTML={{ __html: state.svg }} />
      </div>
    );
  }

  // loading
  return (
    <div className={cn('doc-mermaid-render doc-mermaid-loading', className)}>
      <span className="doc-mermaid-loading-text">Rendering diagram…</span>
    </div>
  );
}
