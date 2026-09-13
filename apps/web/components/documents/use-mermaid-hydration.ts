'use client';

/**
 * useMermaidHydration — upgrades the `<div class="doc-mermaid" data-mermaid>` placeholders that
 * `renderMarkdown` leaves for ```mermaid fences into rendered SVG, on the read / preview surface.
 *
 * renderMarkdown is a pure string→HTML function (it runs without a DOM), so it can't run mermaid
 * itself; it emits the source as a `<pre><code>` fallback inside the placeholder (so the diagram
 * degrades to its code if JS never runs) and this hook, mounted on the surface's container, swaps in
 * the picture.
 *
 * The placeholders live inside React's `dangerouslySetInnerHTML`, so a re-render can re-assert the
 * original markup and wipe an SVG we injected. Rather than guess React's diffing, the effect runs
 * after EVERY commit and re-hydrates whatever isn't current — a `data-mm-key` (source + theme) guard
 * keeps that a cheap no-op when nothing changed, and a `data-mm-pending` marker stops a second render
 * of the same node while the first is still in flight. It re-renders on a light/dark toggle too.
 */

import { useEffect, type RefObject } from 'react';
import { renderMermaid } from '@/lib/mermaid';
import { useIsDark } from './mermaid-diagram';

const sourceOf = new WeakMap<HTMLElement, string>();
const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

export function useMermaidHydration(ref: RefObject<HTMLElement | null>): void {
  const dark = useIsDark();
  // No dependency array: runs after every commit so a React re-render that re-asserts the placeholder
  // markup is healed on the next paint. The per-node key guard makes repeat runs essentially free.
  useEffect(() => {
    const root = ref.current;
    if (!root) return;
    let cancelled = false;
    const nodes = Array.from(root.querySelectorAll<HTMLElement>('.doc-mermaid[data-mermaid]'));
    for (const el of nodes) {
      // Source is captured the first time we see this element (from the <pre><code> fallback) and
      // cached — after rendering, the fallback is gone, so a later theme re-render reads it here.
      let src = sourceOf.get(el);
      if (src == null) {
        src = el.querySelector('code')?.textContent ?? el.textContent ?? '';
        sourceOf.set(el, src);
      }
      const key = `${dark ? 'd' : 'l'}:${src}`;
      if (el.dataset.mmKey === key || el.dataset.mmPending === key) continue; // current, or already rendering
      const source = src.trim();
      if (!source) { el.dataset.mmKey = key; el.innerHTML = '<div class="doc-mermaid-empty-text">Empty diagram</div>'; continue; }
      el.dataset.mmPending = key;
      renderMermaid(source, { dark }).then((res) => {
        delete el.dataset.mmPending;
        if (cancelled || !el.isConnected) return;
        el.dataset.mmKey = key;
        el.innerHTML = res.ok
          ? `<div class="doc-mermaid-svg">${res.svg}</div>`
          : `<div class="doc-mermaid-error"><div class="doc-mermaid-error-title">Can't render this diagram</div><div class="doc-mermaid-error-msg">${esc(res.error)}</div><pre class="doc-mermaid-error-src">${esc(source)}</pre></div>`;
      });
    }
    return () => { cancelled = true; };
  });
}
