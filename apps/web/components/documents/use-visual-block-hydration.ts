'use client';

/**
 * useVisualBlockHydration — upgrades the `<div class="doc-visual" data-visual-block="…">` placeholders
 * that `renderMarkdown` leaves for ```datamodel / ```mockup / ```excalidraw fences into the block's
 * live viewer, on the read / preview surface. The twin of useMermaidHydration.
 *
 * The placeholders live inside React's `dangerouslySetInnerHTML`, so a re-render can re-assert the
 * original markup and drop a viewer we mounted. Like the mermaid hook, the effect runs after EVERY
 * commit and re-mounts whatever isn't current; a per-element key (source + theme) keeps repeat runs a
 * cheap no-op. Each viewer gets its own React root, unmounted when its element goes away.
 */

import { createElement, useEffect, type RefObject } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { BLOCK_KINDS, type BlockKind } from '@/lib/editors/types';
import { useIsDark } from './mermaid-diagram';
import { VisualBlockView } from './visual-block-view';

interface Mounted { root: Root; host: HTMLElement; key: string }

const sourceOf = new WeakMap<HTMLElement, string>();
const mounted = new Map<HTMLElement, Mounted>();

export function useVisualBlockHydration(ref: RefObject<HTMLElement | null>): void {
  const dark = useIsDark();
  useEffect(() => {
    const root = ref.current;
    if (!root) return;
    const nodes = Array.from(root.querySelectorAll<HTMLElement>('.doc-visual[data-visual-block]'));
    for (const el of nodes) {
      const kind = el.dataset.visualBlock as BlockKind;
      if (!(BLOCK_KINDS as string[]).includes(kind)) continue;
      // Capture the fence body from the <pre><code> fallback the first time we see this element.
      let src = sourceOf.get(el);
      if (src == null) {
        src = (el.querySelector('code')?.textContent ?? '').replace(/\n$/, '');
        sourceOf.set(el, src);
      }
      const key = `${dark ? 'd' : 'l'}:${src}`;
      const cur = mounted.get(el);
      if (cur && cur.key === key && cur.host.isConnected && el.contains(cur.host)) continue;
      if (cur) { const r = cur.root; setTimeout(() => r.unmount(), 0); mounted.delete(el); }
      el.innerHTML = '';
      const host = document.createElement('div');
      host.className = 'doc-visual-host';
      el.appendChild(host);
      const r = createRoot(host);
      r.render(createElement(VisualBlockView, { kind, source: src, dark }));
      mounted.set(el, { root: r, host, key });
    }
    // Unmount viewers whose element left the document (navigated away / content replaced).
    for (const [el, m] of mounted) {
      if (!el.isConnected) { mounted.delete(el); setTimeout(() => m.root.unmount(), 0); }
    }
  });

  // Final sweep when the surface unmounts.
  useEffect(() => () => {
    setTimeout(() => {
      for (const [el, m] of mounted) {
        if (!el.isConnected) { mounted.delete(el); m.root.unmount(); }
      }
    }, 0);
  }, []);
}
