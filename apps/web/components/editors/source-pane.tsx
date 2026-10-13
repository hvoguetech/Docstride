'use client';

import { useRef } from 'react';

/** Monospace source editor with line numbers and an optional highlighted error line. */
export function SourcePane({
  value, onChange, readOnly, errorLine, placeholder,
}: {
  value: string;
  onChange: (v: string) => void;
  readOnly: boolean;
  errorLine?: number | null;
  placeholder?: string;
}) {
  const gutter = useRef<HTMLDivElement>(null);
  const lines = Math.max(1, value.split('\n').length);
  return (
    <div className="flex h-full min-h-0 overflow-hidden rounded-md border bg-muted/20 font-mono text-xs">
      <div ref={gutter} aria-hidden className="select-none overflow-hidden border-r bg-muted/30 px-2 py-2 text-right text-muted-foreground">
        {Array.from({ length: lines }, (_, i) => (
          <div key={i} className={`leading-5 ${errorLine === i + 1 ? 'font-semibold text-red-500' : ''}`}>{i + 1}</div>
        ))}
      </div>
      <textarea
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onScroll={(e) => { if (gutter.current) gutter.current.scrollTop = e.currentTarget.scrollTop; }}
        readOnly={readOnly}
        spellCheck={false}
        wrap="off"
        placeholder={placeholder}
        className="h-full min-h-0 flex-1 resize-none overflow-auto whitespace-pre bg-transparent px-3 py-2 leading-5 outline-none"
        aria-label="Source"
      />
    </div>
  );
}
