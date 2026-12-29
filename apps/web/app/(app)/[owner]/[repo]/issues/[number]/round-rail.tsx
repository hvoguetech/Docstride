'use client';

/*
 * Rounds on the issue page (docs/agent-loop-plan.md, step 2 — option A): the round's phases ARE the rail.
 *  - RoundHeader    — the track, "Round 2 · sent back by charlie: “…”" (or the phase list and "not
 *                     started" before work starts), the "customized" marker and Customize phases.
 *  - RoundRail      — each phase of the round with its state and who has it: done ✓, current ●,
 *                     waiting (handed on, nobody has picked it up yet, dashed), pending.
 *  - EarlierRounds  — earlier rounds as chips under the rail ("Round 1 · sent back 2h ago").
 *  - RoundSummaryRow — one line per earlier round (the Work card's footer).
 */

import { ArrowRight, Bot, Check, CheckCircle2, Repeat, Route, SlidersHorizontal, Undo2, User, X, XCircle } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import type { Phase } from '@/lib/phases';
import { ago, type NextView, type RoundStep, type RoundSummary, type RoundView, type RoundWho } from './types';

/** A track name as a small chip (under the title, in Properties, in the flow card). */
export function TrackChip({ label, parent }: { label: string; /** The track it extends: "Mobile › iOS". */ parent?: string | null }) {
  return (
    <span className="inline-flex h-6 shrink-0 items-center gap-1 rounded-full border border-sky-300 bg-sky-50 px-2 text-[12px] font-semibold text-sky-800 dark:border-sky-800 dark:bg-sky-950/50 dark:text-sky-300">
      <Route aria-hidden className="h-3 w-3" /> {parent && <span className="font-medium">{parent} ›</span>}{label}
    </span>
  );
}

const roleText = (role: string | null) => {
  const r = (role || 'agent').replace(/_/g, ' ');
  return `${/^[aeiou]/.test(r) ? 'an' : 'a'} ${r} agent`;
};

const shortAbout = (s: RoundStep) => {
  const a = s.about;
  if (!a) return null;
  if (a.artifact_id) return a.artifact_text ?? 'artifact';
  if (a.commit) return a.commit.slice(0, 7);
  if (a.pr) return `PR #${a.pr}`;
  return null;
};

/** The words under a phase: who did it / has it / is waited for. */
function whoText(s: RoundStep): { text: string; you: boolean; agent: boolean; mono?: string | null } {
  const w: RoundWho = s.who;
  const agent = w.kind === 'agent' || w.kind === 'role';
  if (s.state === 'done') return { text: w.username ?? (w.role ? roleText(w.role) : 'done'), you: false, agent, mono: shortAbout(s) };
  if (s.state === 'failed') return { text: `${w.username ?? 'the check'} · failed`, you: false, agent };
  if (s.state === 'current') return { text: w.kind === 'you' ? 'you · on it' : `${w.username ?? 'someone'} · on it`, you: w.kind === 'you', agent };
  if (s.state === 'waiting') {
    if (w.kind === 'you') return { text: 'your turn', you: true, agent: false };
    if (w.kind === 'role') return { text: `waiting for ${roleText(w.role)}`, you: false, agent: true };
    return { text: w.kind === 'person' ? `${w.username}’s turn` : `waiting for ${w.username}`, you: false, agent };
  }
  if (w.kind === 'role') return { text: `any ${(w.role || 'agent').replace(/_/g, ' ')} agent`, you: false, agent: true };
  return { text: w.kind === 'you' ? 'you' : (w.username ?? 'nobody yet'), you: false, agent };
}

const SR_STATE: Record<RoundStep['state'], string> = { done: 'done', current: 'in progress', waiting: 'waiting to be picked up', pending: 'not started', failed: 'check failed', skipped: 'skipped' };

export function RoundRail({ steps, label }: { steps: RoundStep[]; label: string }) {
  return (
    <ol aria-label={label} className="grid items-start" style={{ gridTemplateColumns: `repeat(${steps.length}, minmax(0, 1fr))` }}>
      {steps.map((s, i) => {
        const last = i === steps.length - 1;
        const w = whoText(s);
        const dot =
          s.state === 'done' ? 'border-emerald-600 bg-emerald-600 text-white'
            : s.state === 'failed' ? 'border-red-600 bg-red-600 text-white'
            : s.state === 'skipped' ? 'border-dashed border-amber-500 bg-background text-amber-600 dark:text-amber-400'
            : s.state === 'current' ? 'border-indigo-500 bg-indigo-500 text-white ring-4 ring-indigo-500/20'
              : s.state === 'waiting' ? 'border-2 border-dashed border-indigo-500 bg-background text-indigo-600 dark:text-indigo-300'
                : 'border-border bg-background text-muted-foreground';
        return (
          <li key={s.key} className="flex min-w-0 flex-col items-start">
            <div className="flex w-full items-center">
              <span aria-hidden className={cn('flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full border text-[10.5px] font-semibold', dot)}>
                {s.state === 'done' ? <Check className="h-3 w-3" /> : s.state === 'failed' ? <X className="h-3 w-3" /> : s.state === 'skipped' ? '–' : i + 1}
              </span>
              {!last && <span aria-hidden className={cn('mx-1 h-[1.5px] flex-1', s.state === 'done' ? 'bg-emerald-600' : 'bg-border')} />}
            </div>
            <span className={cn('mt-1.5 max-w-full truncate pr-2 text-[12.5px]',
              s.state === 'current' || s.state === 'waiting' || s.state === 'failed' ? 'font-semibold text-foreground' : s.state === 'done' ? 'text-foreground/80' : 'text-muted-foreground')}>
              {s.label}{s.state === 'skipped' && <span aria-hidden className="ml-1 text-[11px] font-normal text-amber-600 dark:text-amber-400">skipped</span>}<span className="sr-only">: {SR_STATE[s.state]}</span>
            </span>
            <span className={cn('mt-0.5 inline-flex max-w-full items-center gap-1 pr-2 text-[11.5px]',
              w.you ? 'font-semibold text-amber-700 dark:text-amber-400' : 'text-muted-foreground')}>
              {w.agent ? <Bot aria-hidden className="h-3 w-3 shrink-0" /> : <User aria-hidden className="h-3 w-3 shrink-0" />}
              <span className="truncate">{w.text}</span>
              {w.mono && <span className={cn('shrink-0', s.about?.artifact_id ? 'text-[11.5px]' : 'font-mono text-[11px]')}>· {w.mono}</span>}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/** Before any round: the phases as a rail with their owners, nothing started (all done on a closed issue). */
export function phasesAsSteps(next: NextView): RoundStep[] {
  const accountable = next.people.accountable?.username ?? null;
  return (next.phases?.steps ?? []).map((p: Phase) => {
    const o = p.owner;
    const who: RoundWho = o.kind === 'agent_role' ? { kind: 'role', username: null, role: o.role }
      : o.kind === 'agent' ? { kind: 'agent', username: o.username, role: null }
        : { kind: 'person', username: o.username || accountable, role: null };
    return { ...p, state: next.state === 'closed' ? 'done' : 'pending', who, about: null, at: null };
  });
}

function roundLine(round: RoundView) {
  const by = round.opened_by?.username;
  if (round.outcome === 'accepted') return <>· accepted{round.closed_at ? ` ${ago(round.closed_at)}` : ''}</>;
  if (round.trigger === 'send_back')
    return <>· sent back{by ? ` by ${by}` : ''}{round.goal && <>: <q className="text-foreground">{round.goal}</q></>}</>;
  if (round.trigger === 'feedback')
    return <>· sent back{by ? ` by ${by}` : ''} with feedback{round.goal && <>: <q className="text-foreground">{round.goal}</q></>}</>;
  if ((round.trigger === 'check_failed' || round.trigger === 'spec_change') && round.goal) {
    const at = round.goal.indexOf(': ');
    return at > 0 ? <>· {round.goal.slice(0, at).replace(/^./, (c) => c.toLowerCase())}: <q className="text-foreground">{round.goal.slice(at + 2)}</q></> : <>· {round.goal}</>;
  }
  if (round.trigger === 'reopened') return <>· reopened{round.opened_at ? ` ${ago(round.opened_at)}` : ''}</>;
  return <>· started{by ? ` by ${by}` : ''}{round.opened_at ? ` ${ago(round.opened_at)}` : ''}{round.goal && <>: <q className="text-foreground">{round.goal}</q></>}</>;
}

export function RoundHeader({ next, onCustomize, trailing, collapsed }: {
  next: NextView; onCustomize?: () => void;
  /** After Customize phases, at the right end (the open / close toggle). */
  trailing?: React.ReactNode;
  /** Nothing below the header: drop its bottom border. */
  collapsed?: boolean;
}) {
  const round = next.round;
  const phases = next.phases;
  return (
    <div className={cn('flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-1 px-4 py-2 text-[13px]', !collapsed && 'border-b')}>
      {phases?.track && <TrackChip label={phases.track.label} parent={phases.track.parent?.label} />}
      {round ? (
        <>
          <span className="font-semibold">Round {round.number}</span>
          <span className="min-w-0 truncate text-muted-foreground">{roundLine(round)}</span>
        </>
      ) : (
        <>
          <ol aria-label="Phases" className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5">
            {(phases?.steps ?? []).map((p, i) => (
              <li key={p.key} className="inline-flex items-center gap-1.5">
                {i > 0 && <ArrowRight aria-hidden className="h-3 w-3 text-muted-foreground" />}
                <span className="font-medium">{p.label}</span>
              </li>
            ))}
          </ol>
          <span className="text-muted-foreground">· {next.state === 'closed' ? 'closed' : 'not started'}</span>
        </>
      )}
      {phases?.customized && (
        <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800 dark:bg-amber-950/50 dark:text-amber-300">customized</span>
      )}
      {onCustomize && (
        <TooltipProvider delayDuration={150}>
          <Tooltip>
            <TooltipTrigger asChild>
              <button type="button" onClick={onCustomize} aria-label="Customize phases"
                className="ml-auto grid h-7 w-7 shrink-0 place-items-center rounded-md border border-border text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                <SlidersHorizontal aria-hidden className="h-4 w-4" />
              </button>
            </TooltipTrigger>
            <TooltipContent side="top">Customize phases</TooltipContent>
          </Tooltip>
        </TooltipProvider>
      )}
      {trailing && <div className={cn('shrink-0', !onCustomize && 'ml-auto')}>{trailing}</div>}
    </div>
  );
}

const OUTCOME_TEXT: Record<string, string> = { sent_back: 'sent back', check_failed: 'check failed', accepted: 'accepted', superseded: 'replaced', handed_off: 'handed off' };

function OutcomeChip({ r, size = 'md' }: { r: RoundSummary; size?: 'sm' | 'md' }) {
  const tone = r.outcome === 'sent_back'
    ? 'border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-300'
    : r.outcome === 'check_failed'
      ? 'border-red-300 bg-red-50 text-red-800 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300'
    : r.outcome === 'accepted'
      ? 'border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300'
      : 'border-border bg-muted/50 text-foreground/75';
  const Icon = r.outcome === 'sent_back' ? Undo2 : r.outcome === 'check_failed' ? XCircle : r.outcome === 'accepted' ? CheckCircle2 : Repeat;
  return (
    <span className={cn('inline-flex shrink-0 items-center gap-1 rounded-full border font-medium', size === 'sm' ? 'h-5 px-1.5 text-[11px]' : 'h-[22px] px-2 text-[11.5px]', tone)}>
      <Icon aria-hidden className="h-3 w-3" />
      {size === 'sm' ? OUTCOME_TEXT[r.outcome ?? ''] ?? 'closed' : `Round ${r.number} · ${OUTCOME_TEXT[r.outcome ?? ''] ?? 'closed'}${r.closed_at ? ` ${ago(r.closed_at)}` : ''}`}
    </span>
  );
}

export function EarlierRounds({ rounds }: { rounds: RoundSummary[] }) {
  if (!rounds.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 px-4 pb-3 text-[12px] text-muted-foreground">
      <span>Earlier:</span>
      <ul aria-label="Earlier rounds" className="flex flex-wrap items-center gap-1.5">
        {rounds.slice(0, 4).map((r) => (
          <li key={r.id} title={r.reason || r.goal || undefined}><OutcomeChip r={r} /></li>
        ))}
        {rounds.length > 4 && <li>+{rounds.length - 4} more</li>}
      </ul>
    </div>
  );
}

/** The Work card's round header: which round this work belongs to and why it opened. */
export function WorkRoundHeader({ round }: { round: RoundView }) {
  return (
    <div className="flex min-w-0 items-center gap-2 border-b bg-primary/[0.035] px-4 py-2 text-[12.5px]">
      <Repeat aria-hidden className="h-3.5 w-3.5 shrink-0 text-primary" />
      <span className="shrink-0 font-semibold">Round {round.number}</span>
      <span className="min-w-0 truncate text-muted-foreground">{roundLine(round)}</span>
    </div>
  );
}

/** One line per earlier round under the Work card. */
export function RoundSummaryRow({ r }: { r: RoundSummary }) {
  return (
    <li className="flex min-w-0 items-center gap-2 px-4 py-2 text-[12.5px] text-muted-foreground">
      <span className="shrink-0 font-semibold text-foreground">Round {r.number}</span>
      <OutcomeChip r={r} size="sm" />
      {r.chain.length > 0 && (
        <span className="inline-flex min-w-0 items-center gap-1 truncate">
          {r.chain.map((u, i) => (
            <span key={`${u}-${i}`} className="inline-flex items-center gap-1">
              {i > 0 && <ArrowRight aria-hidden className="h-3 w-3" />}{u}
            </span>
          ))}
        </span>
      )}
      {(r.reason || r.goal) && <span className="min-w-0 truncate">· <q className="text-foreground/80">{r.reason || r.goal}</q></span>}
      {r.plan && r.plan.total > 0 && <span className="shrink-0">· plan {r.plan.done} of {r.plan.total}</span>}
      {r.closed_at && <span className="ml-auto shrink-0">{ago(r.closed_at)}</span>}
    </li>
  );
}
