'use client';

/**
 * Reasoning — a streaming, collapsible "thought process" panel (AI-Elements-style, owned locally).
 *
 * Auto-opens while the model is thinking (`active`) and auto-collapses once thinking finishes,
 * until the user clicks — after which their choice sticks. The live summary renders dim + italic
 * with a pulsing brain while active. Fed by `thinking_delta` frames.
 */
import { useState } from 'react';
import { Brain, ChevronDown } from 'lucide-react';

export function Reasoning({ text, active }: { text: string; active: boolean }) {
  // `open` follows `active` until the user toggles, then the manual choice takes over.
  const [override, setOverride] = useState<boolean | null>(null);
  const open = override ?? active;

  if (!text && !active) return null;

  return (
    <div className="rounded-md border bg-muted/40 text-xs">
      <button
        type="button"
        onClick={() => setOverride(!open)}
        className="flex w-full items-center gap-2 px-2 py-1.5 text-muted-foreground"
      >
        <Brain className={`h-3.5 w-3.5 ${active ? 'animate-pulse text-primary' : ''}`} />
        <span>{active ? 'Thinking…' : 'Thought process'}</span>
        <ChevronDown
          className={`ml-auto h-3.5 w-3.5 transition-transform ${open ? '' : '-rotate-90'}`}
        />
      </button>
      {open && text && (
        <p className="max-h-56 overflow-auto whitespace-pre-wrap px-3 pb-2 italic text-muted-foreground">
          {text}
        </p>
      )}
    </div>
  );
}
