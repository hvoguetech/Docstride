'use client';

/**
 * Response — renders streamed model output as markdown (AI-Elements-style, owned locally).
 *
 * Built on Streamdown, whose `parseIncompleteMarkdown` (on by default) keeps *partial* markdown
 * from flickering mid-stream — an unterminated ``` fence or a half-written table renders cleanly
 * as tokens arrive, unlike a raw <pre>. GFM, math, and Shiki code highlighting are built in.
 */
import { Streamdown } from 'streamdown';
import 'streamdown/styles.css';

export function Response({ children, className }: { children: string; className?: string }) {
  return (
    <Streamdown className={className ?? 'text-sm leading-relaxed [&_pre]:text-xs'}>
      {children}
    </Streamdown>
  );
}
