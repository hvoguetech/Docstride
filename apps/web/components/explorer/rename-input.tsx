'use client';

/**
 * <RenameInput> — an inline text box for renaming something in place (explorer row, path bar).
 * Opens focused with the name selected (the part before the extension, like an editor); Enter or
 * leaving the box saves, Esc cancels. If saving fails (onSubmit throws) it stays open to fix.
 */

import { useEffect, useRef, useState } from 'react';
import { cn } from '@/lib/utils';

export function RenameInput({
  value,
  onSubmit,
  onCancel,
  className,
}: {
  value: string;
  onSubmit: (name: string) => Promise<void> | void;
  onCancel: () => void;
  className?: string;
}) {
  const ref = useRef<HTMLInputElement>(null);
  const [text, setText] = useState(value);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const doneRef = useRef(false);

  // Focus after any menu that opened it has closed; select the name without its extension.
  useEffect(() => {
    const raf = requestAnimationFrame(() => {
      const el = ref.current;
      if (!el) return;
      el.focus();
      const dot = value.lastIndexOf('.');
      el.setSelectionRange(0, dot > 0 ? dot : value.length);
    });
    return () => cancelAnimationFrame(raf);
  }, [value]);

  const finish = () => { doneRef.current = true; };
  const submit = async () => {
    if (doneRef.current || busyRef.current) return;
    const name = text.trim();
    if (!name || name === value) { finish(); onCancel(); return; }
    busyRef.current = true;
    setBusy(true);
    try {
      await onSubmit(name);
      finish();
    } catch {
      // Keep the box open so the name can be fixed; the caller shows the error.
      requestAnimationFrame(() => ref.current?.focus());
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  return (
    <input
      ref={ref}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onKeyDown={(e) => {
        e.stopPropagation();
        if (e.key === 'Enter') { e.preventDefault(); void submit(); }
        else if (e.key === 'Escape') { e.preventDefault(); finish(); onCancel(); }
      }}
      onBlur={() => void submit()}
      onClick={(e) => e.stopPropagation()}
      readOnly={busy}
      spellCheck={false}
      aria-label="New name"
      className={cn(
        'h-6 min-w-0 flex-1 rounded border border-primary bg-background px-1.5 text-xs text-foreground outline-none',
        busy && 'opacity-60',
        className,
      )}
    />
  );
}
