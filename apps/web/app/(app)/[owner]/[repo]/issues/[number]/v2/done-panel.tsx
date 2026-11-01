'use client';

/**
 * Definition of done — the close gate made visible before anyone tries to close: each condition,
 * whether it holds, and who resolves it (the agent supplies evidence / PRs; a person waives, fixes
 * the spec, answers). Acceptance criteria are listed with their status and evidence.
 */

import { useState } from 'react';
import { Bot, CheckCircle2, ChevronDown, ChevronRight, Circle, User } from 'lucide-react';
import type { NextView } from './types';

const AC_TONE: Record<string, string> = {
  met: 'text-emerald-700 bg-emerald-50 dark:bg-emerald-950/40 dark:text-emerald-300',
  waived: 'text-muted-foreground bg-muted',
  not_met: 'text-amber-800 bg-amber-50 dark:bg-amber-950/40 dark:text-amber-300',
};

export function DonePanel({ done, stage }: { done: NextView['done']; stage: string }) {
  const okCount = done.items.filter((i) => i.ok).length;
  // Expanded when it matters (the hand-off is being reviewed); a one-line summary otherwise.
  const [open, setOpen] = useState(stage === 'handoff');
  const [showAcs, setShowAcs] = useState(false);
  return (
    <section className="overflow-hidden rounded-xl border bg-card">
      <button type="button" onClick={() => setOpen(!open)} className="flex w-full items-center gap-2 px-4 py-2.5 text-left">
        {open ? <ChevronDown className="h-4 w-4 text-muted-foreground" /> : <ChevronRight className="h-4 w-4 text-muted-foreground" />}
        <span className="text-[13px] font-semibold">Definition of done</span>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${done.can_close ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-muted text-muted-foreground'}`}>
          {done.can_close ? 'Ready to close' : `${okCount}/${done.items.length}`}
        </span>
        <span className="ml-auto text-[12px] text-muted-foreground">{done.can_close ? 'Everything holds' : 'What must be true before this can close'}</span>
      </button>
      {open && (
        <ul className="divide-y border-t">
          {done.items.map((i) => (
            <li key={i.key} className="flex items-start gap-2.5 px-4 py-2 text-[13px]">
              {i.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" /> : <Circle className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground/60" />}
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className={i.ok ? 'text-foreground/80' : 'font-medium'}>{i.label}</span>
                  {!i.ok && (
                    <span className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
                      {i.resolves === 'agent' ? <Bot className="h-3 w-3" /> : <User className="h-3 w-3" />}{i.resolves === 'agent' ? 'agent provides' : 'a person decides'}
                    </span>
                  )}
                  {i.key === 'acceptance_criteria' && done.acceptance_criteria.length > 0 && (
                    <button type="button" onClick={() => setShowAcs(!showAcs)} className="ml-auto text-[11px] text-muted-foreground underline hover:text-foreground">
                      {showAcs ? 'hide' : 'show'} criteria
                    </button>
                  )}
                </div>
                {i.detail && <p className="text-[12px] text-muted-foreground">{i.detail}</p>}
                {i.key === 'acceptance_criteria' && showAcs && (
                  <ul className="mt-1.5 space-y-1">
                    {done.acceptance_criteria.map((ac) => (
                      <li key={ac.id} className="flex items-start gap-2 text-[12px]">
                        <span className={`mt-px shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium ${AC_TONE[ac.status] ?? 'bg-muted'}`}>{ac.status.replace('_', ' ')}</span>
                        <span className="min-w-0">
                          {ac.ref && <span className="mr-1 font-mono text-muted-foreground">{ac.ref}</span>}
                          {ac.description}
                          {ac.evidence && <span className="block truncate text-muted-foreground">evidence: {ac.evidence}</span>}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
