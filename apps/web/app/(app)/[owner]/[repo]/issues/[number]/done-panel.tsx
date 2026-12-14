'use client';

/**
 * Definition of done — the close gate made visible before anyone tries to close: each condition,
 * whether it holds, and who resolves it (the agent supplies evidence / PRs; a person waives, fixes
 * the spec, answers). Acceptance criteria are listed with their status and evidence — and, once checks
 * exist (docs/agent-loop-plan.md, step 3), the check that decided each one and the round a failure opened.
 */

import { useState } from 'react';
import { Bot, Check, CheckCircle2, ChevronDown, ChevronRight, Circle, User, X } from 'lucide-react';
import { ago, type CheckView, type NextView } from './types';

const AC_TONE: Record<string, string> = {
  met: 'text-emerald-700 bg-emerald-50 dark:bg-emerald-950/40 dark:text-emerald-300',
  waived: 'text-muted-foreground bg-muted',
  not_met: 'text-amber-800 bg-amber-50 dark:bg-amber-950/40 dark:text-amber-300',
};

const CHECK_TONE: Record<string, string> = {
  pass: 'bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300',
  fail: 'bg-red-50 text-red-800 dark:bg-red-950/40 dark:text-red-300',
  error: 'bg-amber-50 text-amber-800 dark:bg-amber-950/40 dark:text-amber-300',
  skipped: 'bg-muted text-foreground/75',
};

/** "device test on build #12 · tester-agent · 40m ago · “…” · opened round 3" */
function checkLine(c: CheckView) {
  const parts = [`${c.kind_label}${c.target_text ? ` on ${c.target_text}` : ''}`, c.run_by?.username, ago(c.created_at)].filter(Boolean);
  return (
    <>
      {parts.join(' · ')}
      {c.summary && <> · <q>{c.summary}</q></>}
      {c.opened_round && <> · <span className="font-medium text-primary">opened round {c.opened_round}</span></>}
    </>
  );
}

function CheckChip({ status }: { status: CheckView['status'] | null }) {
  if (!status) return <span className="shrink-0 rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium text-foreground/75">not checked</span>;
  return (
    <span className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${CHECK_TONE[status] ?? 'bg-muted'}`}>
      {status === 'pass' ? <Check aria-hidden className="h-3 w-3" /> : status === 'fail' ? <X aria-hidden className="h-3 w-3" /> : null}{status}
    </span>
  );
}

export function DonePanel({ done, stage, defaultOpen }: { done: NextView['done']; stage: string; defaultOpen?: boolean }) {
  const okCount = done.items.filter((i) => i.ok).length;
  // Expanded when it matters (the hand-off is being reviewed); a one-line summary otherwise.
  const [open, setOpen] = useState(defaultOpen ?? stage === 'handoff');
  const byCheck = done.acceptance_criteria.some((ac) => ac.check);
  const [showAcs, setShowAcs] = useState(byCheck);
  return (
    <section className="overflow-hidden rounded-xl border bg-card">
      <button type="button" onClick={() => setOpen(!open)} className="flex w-full items-center gap-2 px-4 py-2.5 text-left">
        {open ? <ChevronDown className="h-4 w-4 text-muted-foreground" /> : <ChevronRight className="h-4 w-4 text-muted-foreground" />}
        <span className="text-[13px] font-semibold">Definition of done</span>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${done.can_close ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-muted text-foreground/75'}`}>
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
                    <span className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 text-[10px] text-foreground/75">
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
                    {done.acceptance_criteria.map((ac) => byCheck ? (
                      <li key={ac.id} className="grid grid-cols-[44px_minmax(0,1fr)_auto] items-start gap-2.5 text-[12.5px]">
                        <span className="pt-px font-mono text-[11.5px] text-muted-foreground">{ac.ref ?? ''}</span>
                        <span className="min-w-0">
                          {ac.description}
                          <span className="block text-[12px] text-muted-foreground">
                            {ac.check ? checkLine(ac.check) : ac.status === 'waived' ? `waived${ac.evidence ? ` — ${ac.evidence}` : ''}` : (ac.evidence || 'no check yet')}
                          </span>
                        </span>
                        {ac.status === 'waived' ? <span className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium ${AC_TONE.waived}`}>waived</span>
                          : <CheckChip status={ac.check?.status ?? null} />}
                      </li>
                    ) : (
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
