'use client';

/**
 * Response — renders streamed model output as markdown (AI-Elements-style, owned locally).
 *
 * Built on Streamdown, whose `parseIncompleteMarkdown` (on by default) keeps *partial* markdown
 * from flickering mid-stream — an unterminated ``` fence or a half-written table renders cleanly
 * as tokens arrive, unlike a raw <pre>. GFM, math, and Shiki code highlighting are built in.
 *
 * Closed ```mermaid fences are split out and rendered as diagrams (Streamdown needs a separate
 * plugin for Mermaid). An unclosed fence that is still streaming stays a code block until it closes.
 */
import { useMemo } from 'react';
import { Streamdown } from 'streamdown';
import 'streamdown/styles.css';
import { MermaidBlock, splitMermaid } from '@/components/editors/mermaid/mermaid-block';
import { ARTIFACT_EDITORS_ENABLED } from '@/lib/editors/feature-flag';

export function Response({ children, className }: { children: string; className?: string }) {
  const cls = className ?? 'text-sm leading-relaxed [&_pre]:text-xs';
  const segments = useMemo(
    () => (ARTIFACT_EDITORS_ENABLED && children.includes('```mermaid') ? splitMermaid(children) : null),
    [children],
  );
  if (!segments || segments.length === 1) {
    return <Streamdown className={cls}>{children}</Streamdown>;
  }
  return (
    <div className={cls}>
      {segments.map((seg, i) =>
        seg.type === 'mermaid'
          ? <MermaidBlock key={i} source={seg.text} />
          : seg.text.trim() ? <Streamdown key={i}>{seg.text}</Streamdown> : null,
      )}
    </div>
  );
}
