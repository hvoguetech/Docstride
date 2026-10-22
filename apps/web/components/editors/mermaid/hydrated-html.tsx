'use client';

import { useEffect, useRef } from 'react';
import { ARTIFACT_EDITORS_ENABLED } from '@/lib/editors/feature-flag';
import { useThemeMode } from '../use-theme-mode';
import { hydrateMermaid, pendingMermaidBlocks } from './hydrate';

/** Draw ```mermaid blocks inside `containerRef`, and redraw whenever React replaces its HTML (a
 *  dangerouslySetInnerHTML update swaps every child, dropping the drawn diagrams). */
export function useMermaidHydration(containerRef: React.RefObject<HTMLElement | null>, html: string) {
  const theme = useThemeMode();
  useEffect(() => {
    const el = containerRef.current;
    if (!ARTIFACT_EDITORS_ENABLED || !el) return;
    let cleanup = hydrateMermaid(el, theme);
    const observer = new MutationObserver(() => {
      if (!pendingMermaidBlocks(el).length) return; // our own host insertions land here too
      cleanup();
      cleanup = hydrateMermaid(el, theme);
    });
    observer.observe(el, { childList: true });
    return () => { observer.disconnect(); cleanup(); };
  }, [containerRef, html, theme]);
}

/** A dangerouslySetInnerHTML div that also draws its ```mermaid blocks. */
export function HydratedHtml({ html, className }: { html: string; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useMermaidHydration(ref, html);
  return <div ref={ref} className={className} dangerouslySetInnerHTML={{ __html: html }} />;
}
