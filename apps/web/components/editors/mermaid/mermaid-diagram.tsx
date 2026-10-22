'use client';

import { useEffect, useState } from 'react';
import { Loader2, AlertTriangle } from 'lucide-react';
import type { Theme } from '@/lib/editors/types';
import { renderMermaid } from './render';

/**
 * Renders Mermaid source as an inline SVG. Keeps showing the last good diagram while the source
 * has an error (so typing doesn't make the diagram flash away) and reports the error via onError.
 */
export function MermaidDiagram({
  source, theme, debounceMs = 0, onError, onSvg, className,
}: {
  source: string;
  theme: Theme;
  debounceMs?: number;
  onError?: (err: { message: string; line: number | null } | null) => void;
  onSvg?: (svg: string) => void;
  className?: string;
}) {
  const [svg, setSvg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    const t = setTimeout(async () => {
      const res = await renderMermaid(source, theme);
      if (cancelled) return;
      setLoading(false);
      if (res.error === null) {
        setSvg(res.svg);
        setError(null);
        onSvg?.(res.svg);
        onError?.(null);
      } else {
        setError(res.error);
        onError?.({ message: res.error, line: res.line });
      }
    }, debounceMs);
    return () => { cancelled = true; clearTimeout(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [source, theme, debounceMs]);

  if (loading && !svg) {
    return <div className="flex items-center justify-center py-6 text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /></div>;
  }
  if (!svg && error) {
    return (
      <div className="flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-700 dark:text-amber-300">
        <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
        <pre className="whitespace-pre-wrap font-mono">{error}</pre>
      </div>
    );
  }
  return (
    <div
      className={className ?? 'flex justify-center overflow-auto [&_svg]:h-auto [&_svg]:max-w-full'}
      // Mermaid output is generated with securityLevel 'strict' (sanitized, no scripts).
      dangerouslySetInnerHTML={{ __html: svg ?? '' }}
    />
  );
}
